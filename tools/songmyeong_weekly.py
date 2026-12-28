#!/usr/bin/env python3
"""인천송명초 주간학습안내 파서 (1학년 PDF · 4학년 HWPX) — 주간 자동 갱신용.

매주 금요일 새 주차가 올라오면 아래 두 게시판의 최신 글에서 첨부를 내려받아
  pip install pymupdf   (PDF 쪽 파싱에 필요)
  python3 tools/songmyeong_weekly.py 1학년_첨부.pdf 4학년_첨부.hwpx > sm.json
으로 JSON을 뽑고, index.html의 `const SM_WEEK = {...}` 안 grades."1"/grades."4" 를
그대로 갈아 끼우면 된다(형식 동일: classes/schedule/subjects/notice/board).

  · 1학년 주간학습안내: https://ism.icees.kr/boardCnts/list.do?boardID=264293&m=020601&s=ism
  · 4학년 주간학습안내: https://ism.icees.kr/boardCnts/list.do?boardID=264299&m=020604&s=ism
  · 새 주차가 아직 없거나 첨부 형식이 바뀌면 파싱 결과가 비어 나온다 → 그때는 화면을 그대로 두고 보고한다.

원본 형식이 바뀌면(예: 1학년도 HWPX, 4학년도 PDF) 해당 파서만 손보면 된다.
1학년은 1쪽(학년 공통 주간학습안내 표) + 2쪽(반별 시간표) 2장, 4학년은 표 1개(과목·단원·내용·쪽수·차시) +
반별 시간표 8개 + 시수계 표로 되어 있다. 결과 JSON은 index.html의 SM_WEEK와 같은 모양이다.

송명초 1학년: 게시글 첨부 PDF(2쪽)
  - 1쪽: 학년 공통 주간학습안내(교시·요일별 과목/학습내용/쪽수) + 가정통신
  - 2쪽: 반별(1~6반) 교육과정 운영 주간계획 표
송명초 4학년: 게시글 첨부 HWPX
  - 과목/단원/학습내용/쪽수/차시/비고 표(가정통신 포함)
  - 반별 시간표 8개(1~8반)
"""
import json
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

import pymupdf

DAYS = ["월", "화", "수", "목", "금"]
SUBJ_LIST = ["국어", "사회", "도덕", "수학", "과학", "체육", "음악", "미술", "영어", "자율", "창체"]


def norm(s):
    return " ".join(str(s or "").split())


# ---------------------------------------------------------------- 1학년 PDF
def lines_of_page(page):
    words = page.get_text("words")
    words.sort(key=lambda w: (round(w[1], 1), w[0]))
    out = []
    for w in words:
        x0, y0, x1, y1, t = w[0], w[1], w[2], w[3], w[4]
        if out and abs(out[-1]["y"] - y0) < 4.5 and -1.0 < x0 - out[-1]["x1"] < 5:
            out[-1]["text"] += " " + t
            out[-1]["x1"] = x1
        else:
            out.append({"y": y0, "x0": x0, "x1": x1, "text": t})
    return out


def _holiday_of(text):
    """세로 글씨·줄바꿈으로 흩어진 공휴일 이름을 찾는다."""
    t = (text or "").replace(" ", "").replace("\n", "")
    if "겨울방학" in t:
        return "겨울방학"
    if "성탄절" in t or "크리스마스" in t:
        return "성탄절"
    return ""


def g1_detail(page):
    """1쪽 학년 공통 주간학습안내 → (교시별 표, 가정통신 문항)

    교시 라벨 위아래 위치가 주마다 달라도 되도록, 라벨 중심 사이의 중간값으로
    교시 블록을 나눈다. 목·금 열에 세로 글씨 공휴일(겨울방학 등)이 있으면 두 열을
    모두 그 공휴일로 채우고, 금요일만 공휴일(성탄절)인 주는 금요일만 채운다."""
    ls = lines_of_page(page)
    heads = [l for l in ls if l["text"].startswith(DAYS[0]) and "(" in l["text"]]
    if len(heads) == 5:
        centers = [(h["x0"] + h["x1"]) / 2 for h in heads]
    else:
        centers = [149.6, 237.8, 326.0, 414.0, 502.0]
    label_y = []
    for l in ls:
        t = l["text"].replace(" ", "")
        if t in ("1교시", "2교시", "3교시", "4교시", "5교시") and l["x0"] < 120:
            label_y.append((int(t[0]), l["y"] + 5))
    label_y.sort()

    top = 152
    bottom = None
    for l in ls:
        if l["y"] > (label_y[-1][1] if label_y else 600) and (
                l["text"].lstrip().startswith("★") or l["text"].startswith("♠")
                or (l["x0"] < 100 and l["text"].replace(" ", "") in ("가정", "통신", "가정통신"))):
            bottom = l["y"] - 2
            break
    if bottom is None:
        bottom = 672

    cuts = [top]
    for k in range(len(label_y) - 1):
        cuts.append((label_y[k][1] + label_y[k + 1][1]) / 2)
    cuts.append(bottom + 1)

    cells = {}
    for l in ls:
        if l["y"] < top or l["y"] > bottom or l["x0"] < 100:
            continue
        day = min(range(5), key=lambda d: abs(centers[d] - (l["x0"] + l["x1"]) / 2))
        period = 5
        for k in range(5):
            if cuts[k] <= l["y"] < cuts[k + 1]:
                period = k + 1
                break
        cells.setdefault((period, day), []).append(l)

    # 가정통신 영역은 좌측 라벨(가정/통신)을 빼고 통째로 읽어 '★' 단위로 나눈다
    box = page.get_textbox(pymupdf.Rect(100, bottom - 4, 560, 815))
    bullets = []
    for chunk in box.split("★"):
        t = norm("".join(chunk.split("\n")))
        t = t.replace("가정", "").replace("통신", "").strip()
        if t:
            bullets.append(t)

    # 목/금 열의 세로 글씨 공휴일(겨울방학 등) 판별
    d3_txt = "".join(x["text"] for (p, d), arr in cells.items() if d == 3 for x in arr)
    d4_txt = "".join(x["text"] for (p, d), arr in cells.items() if d == 4 for x in arr)
    hol3, hol4 = _holiday_of(d3_txt), _holiday_of(d4_txt)
    if not hol3 and _holiday_of(d3_txt + d4_txt) == "겨울방학":
        hol3 = "겨울방학"
    if not hol3 and not hol4 and any(("성탄절" in b and "25일" in b) for b in bullets):
        hol4 = "성탄절"
    hol_days = {}
    if hol3:
        hol_days = {3: hol3, 4: hol3}
    elif hol4:
        hol_days = {4: hol4}

    sched = []
    for p in range(1, 6):
        subj, content, pg = [], [], []
        for d in range(5):
            if d in hol_days:
                subj.append(hol_days[d])
                content.append("")
                pg.append("")
                continue
            items = [x["text"] for x in cells.get((p, d), [])]
            if not items:
                subj.append("")
                content.append("")
                pg.append("")
                continue
            body = items[1:]
            page_txt = ""
            if body and (body[-1].rstrip().endswith("쪽") or body[-1].strip() in ("-", "－")):
                page_txt = body[-1].strip()
                body = body[:-1]
            subj.append(items[0].replace(" ", ""))
            content.append(norm(" ".join(body)))
            pg.append(page_txt)
        sched.append({"p": p, "subj": subj, "content": content, "page": pg})
    return sched, bullets


def g1_classes(page):
    """2쪽 반별 시간표 → {'1': [[[과목, ''], ...5일], ...5교시]} (글자 좌표 기반).

    같은 줄에 붙어 나오는 이웃 칸 글자(예: '국어'+'창(진)')를 칸 경계로 나누기 위해
    단어가 아니라 글자(rawdict) 단위로 각 요일 칸·교시 칸에 배정한다. 금요일 열이
    '크리스마스'처럼 세로 글씨 공휴일이면 그 열은 '성탄절'로 채운다.
    """
    ws = page.get_text("words")
    ws.sort(key=lambda w: (round(w[1], 1), w[0]))
    raw = page.get_text("rawdict")
    chars = []
    for blk in raw.get("blocks", []):
        for ln in blk.get("lines", []):
            for sp in ln.get("spans", []):
                for ch in sp.get("chars", []):
                    c = ch.get("c", "")
                    if c.strip():
                        x0, y0, x1, y1 = ch["bbox"]
                        chars.append((c, x0, y0, x1, y1))

    blocks = []
    for i, w in enumerate(ws):
        if w[4] == "1학년":
            for w2 in ws[i + 1:i + 3]:
                if abs(w2[1] - w[1]) < 3 and re.match(r"^\d반$", w2[4]):
                    blocks.append({"cls": w2[4][0], "y": w[1], "x": w[0]})
                    break
    out = {}
    for b in blocks:
        heads = [w for w in ws if w[4] in DAYS and abs(w[1] - (b["y"] + 37.2)) < 12
                 and b["x"] - 40 <= w[0] <= b["x"] + 140]
        heads.sort(key=lambda w: w[0])
        if len(heads) < 5:
            continue
        centers = [(w[0] + w[2]) / 2 for w in heads[:5]]
        bounds = [centers[0] - (centers[1] - centers[0]) / 2]
        for k in range(4):
            bounds.append((centers[k] + centers[k + 1]) / 2)
        bounds.append(centers[4] + (centers[4] - centers[3]) / 2)

        rowlab = {}
        for w in ws:
            if re.match(r"^[1-5]$", w[4]) and w[0] < centers[0] - 12 and w[0] > b["x"] - 60 \
                    and b["y"] + 35 < w[1] < b["y"] + 180:
                rowlab.setdefault(int(w[4]), (w[1] + w[3]) / 2)
        if len(rowlab) < 5:
            continue
        rc = [rowlab[k] for k in range(1, 6)]
        rb = [rc[0] - (rc[1] - rc[0]) / 2]
        for k in range(4):
            rb.append((rc[k] + rc[k + 1]) / 2)
        rb.append(rc[4] + (rc[4] - rc[3]) / 2)

        cell = {}
        hol_raw = {3: [], 4: []}
        for (c, x0, y0, x1, y1) in chars:
            xc, yc = (x0 + x1) / 2, (y0 + y1) / 2
            if yc < rb[0] or yc > rb[5]:
                continue
            p = None
            for k in range(5):
                if rb[k] <= yc < rb[k + 1]:
                    p = k + 1
                    break
            if p is None:
                continue
            d = None
            for k in range(5):
                if bounds[k] <= xc < bounds[k + 1]:
                    d = k
                    break
            if d is None:
                continue
            if d in hol_raw:
                hol_raw[d].append(c)
            cell.setdefault((p, d), []).append((c, x0, y0, x1))

        def cell_text(p, d):
            arr = cell.get((p, d), [])
            if not arr:
                return ""
            arr.sort(key=lambda t: (round(t[2] / 3), t[1]))
            lines, cur, cy = [], [], None
            for c, x0, y0, x1 in arr:
                if cy is None or abs(y0 - cy) < 4:
                    cur.append(c)
                    cy = y0 if cy is None else cy
                else:
                    lines.append("".join(cur)); cur = [c]; cy = y0
            if cur:
                lines.append("".join(cur))
            return " ".join(lines).strip()

        h3 = _holiday_of("".join(hol_raw[3]))
        h4 = _holiday_of("".join(hol_raw[4]))
        if not h3 and _holiday_of("".join(hol_raw[3] + hol_raw[4])) == "겨울방학":
            h3 = "겨울방학"
        rows = []
        for p in range(1, 6):
            row = []
            for d in range(5):
                if (h3 and d in (3, 4)) or (not h3 and h4 and d == 4):
                    row.append(None)
                    continue
                t = cell_text(p, d).replace(" ", "")
                if t in ("", "-", "－", "X", "×"):
                    row.append(None)
                else:
                    row.append([t, ""])
            if h3:
                if any(row[k] for k in range(3)):
                    row[3] = [h3, ""]
                    row[4] = [h3, ""]
            elif h4 and any(row[k] for k in range(4)):
                row[4] = [h4, ""]
            rows.append(row)
        out[b["cls"]] = rows
    return out


def g1_weekly(pdf):
    doc = pymupdf.open(pdf)
    sched, notice = g1_detail(doc[0])
    classes = g1_classes(doc[1])
    return sched, classes, notice


# --------------------------------------------------------------- 4학년 HWPX
def hwpx_tables(path):
    NS = {"hp": "http://www.hancom.co.kr/hwpml/2011/paragraph"}
    z = zipfile.ZipFile(path)
    root = ET.fromstring(z.read("Contents/section0.xml"))
    tables = []

    def cell_text(tc):
        """셀 안의 문단을 한 줄씩 이어 붙인다(문단 안에서 나뉜 <hp:t> 조각은 붙여 읽는다).
        셀 안에 중첩된 표(tbl)의 글자는 빼고 이 셀의 문단만 읽는다."""
        paras = []

        def collect(e, out):
            for ch in e:
                tag = ch.tag.split("}")[-1]
                if tag == "tbl":
                    continue
                if tag == "t":
                    out.append(ch.text or "")
                else:
                    collect(ch, out)

        def walk_paras(e):
            for ch in e:
                tag = ch.tag.split("}")[-1]
                if tag == "tbl":
                    continue
                if tag == "p":
                    buf = []
                    collect(ch, buf)
                    paras.append("".join(buf))
                else:
                    walk_paras(ch)

        walk_paras(tc)
        return "\n".join(paras)

    def walk(elem):
        for child in elem:
            if child.tag.split("}")[1] == "tbl":
                rows = []
                for tr in child.findall("hp:tr", NS):
                    cells = []
                    for tc in tr.findall("hp:tc", NS):
                        txt = cell_text(tc)
                        span = tc.find("hp:cellSpan", NS)
                        addr = tc.find("hp:cellAddr", NS)
                        cells.append({
                            "t": txt,
                            "col": int(addr.get("colAddr")) if addr is not None else -1,
                            "colspan": int(span.get("colSpan")) if span is not None else 1,
                        })
                    rows.append(cells)
                tables.append(rows)
            walk(child)

    walk(root)
    return tables


def hwpx_class_grids(path):
    """4학년 HWPX의 '교육과정운영 주간계획' 표에서 반별 시간표 중첩 표를 격자로 읽는다.
    rowSpan·colSpan을 펼쳐 병합 칸(예: 금요일 '성탄절')이 모든 행에 들어오게 한다."""
    NS = {"hp": "http://www.hancom.co.kr/hwpml/2011/paragraph"}
    TXT = "{http://www.hancom.co.kr/hwpml/2011/paragraph}t"
    TBL = "{http://www.hancom.co.kr/hwpml/2011/paragraph}tbl"
    z = zipfile.ZipFile(path)
    root = ET.fromstring(z.read("Contents/section0.xml"))

    def grid(tbl):
        g = {}
        for tr in tbl.findall("hp:tr", NS):
            for tc in tr.findall("hp:tc", NS):
                addr = tc.find("hp:cellAddr", NS)
                span = tc.find("hp:cellSpan", NS)
                if addr is None:
                    continue
                r = int(addr.get("rowAddr"))
                c = int(addr.get("colAddr"))
                rs = int(span.get("rowSpan")) if span is not None else 1
                cs = int(span.get("colSpan")) if span is not None else 1
                txt = "\n".join(t.text or "" for t in tc.iter(TXT))
                for dr in range(rs):
                    for dc in range(cs):
                        g[(r + dr, c + dc)] = txt.strip()
        return g

    out = {}
    for tbl in root.iter(TBL):
        trs = tbl.findall("hp:tr", NS)
        if not trs:
            continue
        head = "".join(t.text or "" for t in trs[0].iter(TXT))
        if "교육과정운영" not in head:
            continue
        for ri in range(len(trs) - 1):
            names = {}
            for tc in trs[ri].findall("hp:tc", NS):
                addr = tc.find("hp:cellAddr", NS)
                txt = "".join(t.text or "" for t in tc.iter(TXT)).strip()
                m = re.match(r"^4학년\s*(\d+)반$", txt)
                if m and addr is not None:
                    names[int(addr.get("colAddr"))] = m.group(1)
            if not names:
                continue
            for tc in trs[ri + 1].findall("hp:tc", NS):
                addr = tc.find("hp:cellAddr", NS)
                if addr is None:
                    continue
                col = int(addr.get("colAddr"))
                if col not in names:
                    continue
                nt = tc.find(".//hp:tbl", NS)
                if nt is not None:
                    out[names[col]] = grid(nt)
    return out


def _holiday_word(t):
    tt = (t or "").replace(" ", "").replace("\n", "")
    if "겨울방학" in tt:
        return "겨울방학"
    if "성탄절" in tt or "크리스마스" in tt:
        return "성탄절"
    return ""


def parse_class_grid(g):
    """반별 시간표 격자 → [[[과목, ''], ...5일], ...] (6교시까지, 빈 칸·'-'는 None)

    짧은 주에는 원문이 요일 열을 줄여 쓰기도 한다(예: 월·화·수·겨울방학).
    요일 이름 대신 공휴일 이름이 적힌 열은 앞선 요일 다음의 남은 요일 모두에
    그 공휴일을 펼쳐 넣는다(겨울방학 → 목·금)."""
    maxr = max(r for r, c in g)
    maxc = max(c for r, c in g)
    hdr = None
    for r in range(maxr + 1):
        if any(DAYS[d] in (g.get((r, d + 1), "") or "") for d in range(5)):
            hdr = r
            break
    if hdr is None:
        return []
    col_days, seen_days = {}, {}
    for c in range(1, maxc + 1):
        h = (g.get((hdr, c), "") or "").replace("\n", "").replace(" ", "")
        for d, name in enumerate(DAYS):
            if h.startswith(name):
                seen_days[name] = d
                col_days[c] = [d]
                break
        else:
            hw = _holiday_word(h)
            if hw:
                used = sorted(seen_days.values())
                start = (used[-1] + 1) if used else 0
                col_days[c] = list(range(start, 5))
                for d in col_days[c]:
                    seen_days[DAYS[d]] = d
    rows = []
    for r in range(hdr + 1, maxr + 1):
        if not re.match(r"^[1-6]$", (g.get((r, 0), "") or "").strip()):
            continue
        row = [None] * 5
        for c in range(1, maxc + 1):
            t = (g.get((r, c), "") or "").strip().replace("\n", "")
            if t in ("", "-", "－", "."):
                continue
            hw = _holiday_word(t)
            if hw:
                for d in col_days.get(c, []):
                    row[d] = [hw, ""]
                continue
            name = re.sub(r"\s+", "", t)
            for d in col_days.get(c, []):
                row[d] = [name, ""]
        rows.append(row)
    # 공휴일(성탄절·겨울방학) 열은 월~목 수업이 있는 행에만 채우고, 빈 6교시 행 등은 그대로 둔다
    for row in rows:
        for d in (3, 4):
            if row[d] and row[d][0] in ("성탄절", "겨울방학") and not any(row[k] for k in range(d)):
                row[d] = None
    return rows


def parse_class_body(body):
    toks = [t.strip() for t in body.split("\n") if t.strip()]
    vals = []
    for t in toks:
        if t in ("(", ")", "자"):
            if vals:
                vals[-1] += t
            continue
        vals.append(t)
    vals = [v for v in vals if v not in DAYS and not re.match(r"^\d\d/\d\d$", v)]
    # "국" + "어" 처럼 한 글자씩 나뉜 과목명을 합친다(예: 국 어)
    merged = []
    for v in vals:
        if (merged and len(v) == 1 and len(merged[-1]) == 1
                and re.match(r"^[가-힣]$", v) and re.match(r"^[가-힣]$", merged[-1])):
            merged[-1] += v
        else:
            merged.append(v)
    vals = merged
    rows, i = [], 0
    while i < len(vals):
        if vals[i] in ("1", "2", "3", "4", "5", "6"):
            i += 1
            row = vals[i:i + 5]
            i += 5
            row = [None if (v == "-" or v == "－") else [v, ""] for v in row]
            row += [None] * (5 - len(row))
            rows.append(row)
        else:
            i += 1
    return rows


def g4_weekly(path):
    tabs = hwpx_tables(path)
    detail_rows, notice = None, ""
    for rows in tabs:
        head = " ".join(c["t"].replace("\n", "") for r in rows for c in r)
        for r in rows:
            for c in r:
                if c["t"].strip().startswith("♠") and len(c["t"]) > 50:
                    notice = c["t"]
        if "과 목" in head and "학  습  내  용" in head:
            detail_rows = rows
            continue

    # 주간학습안내 상세 (colAddr 0=과목,1=단원,2=학습내용,4=쪽수,5=차시,6=비고)
    grouped, cur = [], None
    for r in detail_rows:
        cols = {}
        for c in r:
            cols[c["col"]] = c["t"]
        subj = norm(cols.get(0, "")).replace(" ", "")
        if subj in ("과 목", "가정통신", "이번주나의다짐:"):
            continue
        if subj in SUBJ_LIST:
            cur = {"subj": subj, "rows": []}
            grouped.append(cur)
        if cur is None:
            continue
        unit = norm(cols.get(1, ""))
        cont = norm(cols.get(2, ""))
        if not (unit or cont):
            continue
        cur["rows"].append({
            "unit": unit,
            "content": cont,
            "page": norm(cols.get(4, "")),
            "cha": norm(cols.get(5, "")),
            "note": norm(cols.get(6, "")),
        })

    classes = {}
    for nm, g in hwpx_class_grids(path).items():
        classes[nm] = parse_class_grid(g)

    # 문항 내 줄바꿈은 '-' 로 시작하는 하위 항목이므로 줄 단위로 살린다
    notice_items = []
    for chunk in notice.split("♠"):
        lines = [norm(line) for line in chunk.split("\n") if norm(line)]
        if lines:
            notice_items.append("\n".join(lines))
    return grouped, classes, notice_items


def main():
    g1_pdf, g4_hwpx = sys.argv[1], sys.argv[2]
    sched, classes1, notice1 = g1_weekly(g1_pdf)
    grouped4, classes4, notice4 = g4_weekly(g4_hwpx)
    data = {
        "week": "12월 21주",
        "range": "12.28(월) ~ 12.30(수)",
        "posted": "2026-12-11",
        "grades": {
            "1": {
                "kind": "class",
                "title": "2026학년도 1학년 2학기 주간학습안내 12월28일-12월30일(21주)",
                "classes": classes1,
                "schedule": sched,
                "notice": notice1,
                "board": {"host": "ism.icees.kr", "id": "264293", "m": "020601", "s": "ism"},
            },
            "4": {
                "kind": "class",
                "title": "4학년 2학기 12월 21주 주간학습안내(12월28일-12월30일)",
                "classes": classes4,
                "subjects": grouped4,
                "notice": notice4,
                "board": {"host": "ism.icees.kr", "id": "264299", "m": "020604", "s": "ism"},
            },
        },
    }
    print(json.dumps(data, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
