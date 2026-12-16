#!/usr/bin/env python3
"""식단 메뉴 듣기용 한국어 원어민 MP3 생성기 (SET v4.6)

SET 은 식단 메뉴의 듣기 버튼(스피커)에서 미리 만들어 둔 한국어 원어민 음성
(edge-tts · ko-KR-InJoonNeural)을 먼저 재생하고, 음성이 없는 새 메뉴는
지금처럼 이 기기(아이폰)의 한국어 음성으로 읽는다.

이 스크립트가 하는 일
  1. 나이스(NEIS)에서 인천미송초(7341291)·인천송명초(7341253) 중식 메뉴를 모으고,
     index.html 에 들어 있는 인천송도꿈유치원 식단(KID_MEAL_KG) 메뉴도 함께 모은다.
  2. 메뉴 이름마다 tts/meal/<hash>.mp3 를 만든다(이미 있는 파일은 건너뛴다).
     파일 이름은 한글 URL 인코딩 문제를 피하려고 이름의 해시(base36)를 쓴다.
  3. tts/meal/map.json 과 index.html 안의 TTS_MEAL_MAP 표(이름 → 파일)를 갱신한다.

매주 금요일 자동 업데이트에서 그대로 다시 돌리면 새 메뉴만 추가된다.

사용법
  python3 tools/gen_meal_tts.py                 # 지난 3주 ~ 앞으로 3주 + 유치원 12월
  python3 tools/gen_meal_tts.py --from 2026-12-01 --to 2026-12-31
  python3 tools/gen_meal_tts.py --dry-run       # 무엇을 만들지 목록만
  python3 tools/gen_meal_tts.py --workers 3 --rate +0%
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import re
import sys
import urllib.request
from pathlib import Path

VOICE = "ko-KR-InJoonNeural"
RATE = "+0%"
ROOT = Path(__file__).resolve().parent.parent          # work/special-timetable-gh
INDEX = ROOT / "index.html"
TTS_DIR = ROOT / "tts" / "meal"
MAP_JSON = TTS_DIR / "map.json"
NEIS = ("https://open.neis.go.kr/hub/mealServiceDietInfo?Type=json&pIndex=1&pSize=5"
        "&ATPT_OFCDC_SC_CODE=E10&SD_SCHUL_CODE={school}&MLSV_YMD={ymd}")
SCHOOLS = {"미송": "7341291", "송명": "7341253"}
BEGIN = "/* TTS_MEAL_MAP:BEGIN */"
END = "/* TTS_MEAL_MAP:END */"


# ---------- 나이스 ----------
def neis_meal(school: str, ymd: str) -> str | None:
    url = NEIS.format(school=school, ymd=ymd)
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            j = json.load(r)
    except Exception as e:  # 네트워크·일시 오류는 그 날만 건너뛴다
        print("  ! NEIS 오류", school, ymd, e, file=sys.stderr)
        return None
    svc = j.get("mealServiceDietInfo")
    if not isinstance(svc, list):
        return None
    for x in svc:
        if x.get("row"):
            return x["row"][0].get("DDISH_NM") or None
    return None


def parse_dishes(raw: str | None) -> list[str]:
    """index.html 의 msmParseDishes 와 같은 규칙: <br> 로 나누고 끝의 (알레르기 번호)를 뺀다."""
    out = []
    for line in re.split(r"<br\s*/?>", raw or ""):
        line = line.replace("&nbsp;", " ").strip()
        if not line:
            continue
        m = re.match(r"^(.*?)\s*\(([\d.\s]+)\)\s*$", line)
        out.append((m.group(1) if m else line).strip())
    return [n for n in out if n]


def meal_name(n) -> str:
    """index.html 의 pvMealName 과 같은 규칙(끝의 숫자·알레르기 번호·점 제거)."""
    raw = "" if n is None else str(n)
    s = re.sub(r"\s*\(?\s*\d+(?:\s*[.,·]\s*\d+)*\s*\.?\s*\)?\s*$", "", raw)
    s = re.sub(r"[\s.·*]+$", "", s).strip()
    return s or raw.strip()


def meal_hash(name: str) -> str:
    """index.html 의 ttsMealHash 와 같은 값(djb2, UTF-8 바이트) → base36."""
    h = 5381
    for b in name.strip().encode("utf-8"):
        h = ((h * 33) ^ b) & 0xFFFFFFFF
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if h == 0:
        return "0"
    s = ""
    while h:
        h, r = divmod(h, 36)
        s = digits[r] + s
    return s


def kid_names() -> list[str]:
    src = INDEX.read_text(encoding="utf-8")
    m = re.search(r"const KID_MEAL_KG = (\{.*?\});\n", src, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    out = []
    for lst in data.values():
        out.extend(lst)
    return [meal_name(x) for x in out]


def collect(start: dt.date, end: dt.date) -> tuple[list[str], dict[str, dict[str, list[str]]]]:
    names: list[str] = []
    byday: dict[str, dict[str, list[str]]] = {}
    d = start
    while d <= end:
        if d.weekday() < 5:
            ymd = d.strftime("%Y%m%d")
            for label, code in SCHOOLS.items():
                raw = neis_meal(code, ymd)
                dishes = [meal_name(x) for x in parse_dishes(raw)]
                if dishes:
                    byday.setdefault(ymd, {})[label] = dishes
                    names.extend(dishes)
        d += dt.timedelta(days=1)
    names.extend(kid_names())
    seen, uniq = set(), []
    for n in names:
        if n and n not in seen:
            seen.add(n)
            uniq.append(n)
    return uniq, byday


# ---------- 음성 ----------
async def make_one(name: str, path: Path, rate: str, workers_sem: asyncio.Semaphore) -> bool:
    import edge_tts
    async with workers_sem:
        for attempt in range(3):
            try:
                tmp = path.with_suffix(".part")
                await edge_tts.Communicate(name, VOICE, rate=rate).save(str(tmp))
                if tmp.stat().st_size > 1000:
                    tmp.replace(path)   # 중간에 끊겨도 반쪽 파일이 남지 않게
                    return True
                tmp.unlink(missing_ok=True)
            except Exception as e:
                print("  ! edge-tts 실패", name, e, file=sys.stderr)
                await asyncio.sleep(1.5 * (attempt + 1))
    return False


async def build(names: list[str], rate: str, workers: int, dry: bool) -> list[str]:
    TTS_DIR.mkdir(parents=True, exist_ok=True)
    todo = []
    for n in names:
        p = TTS_DIR / (meal_hash(n) + ".mp3")
        if not p.exists() or p.stat().st_size < 1000:
            todo.append((n, p))
    print(f"메뉴 {len(names)}개 · 이미 있음 {len(names) - len(todo)}개 · 새로 만들 {len(todo)}개")
    if dry:
        for n, p in todo:
            print("  +", p.name, n)
        return [n for n, _ in todo]
    sem = asyncio.Semaphore(max(1, workers))
    results = await asyncio.gather(*[make_one(n, p, rate, sem) for n, p in todo])
    bad = [n for (n, _), ok in zip(todo, results) if not ok]
    if bad:
        print("  ! 만들지 못한 메뉴:", ", ".join(bad), file=sys.stderr)
    return [n for (n, _), ok in zip(todo, results) if ok]


# ---------- 표 갱신 ----------
def update_map(names: list[str]) -> int:
    """tts/meal/map.json 과 index.html 의 TTS_MEAL_MAP 표를 함께 갱신한다."""
    pairs = {}
    for n in names:
        fn = meal_hash(n) + ".mp3"
        if (TTS_DIR / fn).exists():
            pairs[n] = fn
    pairs = dict(sorted(pairs.items()))
    MAP_JSON.write_text(json.dumps(
        {"voice": VOICE, "rate": RATE, "count": len(pairs),
         "updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "menus": pairs},
        ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    src = INDEX.read_text(encoding="utf-8")
    body = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    block = (BEGIN + "\nconst TTS_MEAL_MAP = " + body + ";\n" + END)
    if BEGIN not in src or END not in src:
        print("  ! index.html 에 TTS_MEAL_MAP 표식이 없어 표를 갱신하지 못했습니다", file=sys.stderr)
        return len(pairs)
    head, rest = src.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    INDEX.write_text(head + block + tail, encoding="utf-8")
    return len(pairs)


def main() -> int:
    ap = argparse.ArgumentParser()
    today = dt.date.today()
    ap.add_argument("--from", dest="start", default=str(today - dt.timedelta(days=21)))
    ap.add_argument("--to", dest="end", default=str(today + dt.timedelta(days=21)))
    ap.add_argument("--rate", default=RATE)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--refresh-index", action="store_true",
                    help="음성은 만들지 않고 index.html·map.json 표만 다시 쓴다")
    a = ap.parse_args()

    start = dt.date.fromisoformat(a.start)
    end = dt.date.fromisoformat(a.end)
    print(f"기간 {start} ~ {end} · {VOICE} · rate {a.rate}")
    names, byday = collect(start, end)
    print("급식일", len(byday), "· 메뉴(중복 제거)", len(names))
    if not a.refresh_index:
        asyncio.run(build(names, a.rate, a.workers, a.dry_run))
    if a.dry_run:
        return 0
    # 표에는 지금 디스크에 있는 모든 음성(지난 주에 만든 것 포함)을 넣는다
    allnames = set(names)
    if MAP_JSON.exists():
        try:
            allnames |= set(json.loads(MAP_JSON.read_text(encoding="utf-8")).get("menus", {}))
        except Exception:
            pass
    cnt = update_map(sorted(allnames))
    print(f"표 갱신 완료 · MP3 {cnt}개 · {MAP_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
