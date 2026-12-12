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


def g1_detail(page):
    """1쪽 학년 공통 주간학습안내 → (교시별 표, 가정통신 문항)"""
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

    cells = {}
    for l in ls:
        if l["y"] < 155 or l["y"] > 672 or l["x0"] < 100:
            continue
        day = min(range(5), key=lambda d: abs(centers[d] - (l["x0"] + l["x1"]) / 2))
        # 교시 라벨 세로 중심에 가장 가까운 교시로 배정(셀 내용은 라벨 중심에 세로 정렬)
        period = min(label_y, key=lambda py: abs(py[1] - (l["y"] + 5)))[0]
        cells.setdefault((period, day), []).append(l)

    sched = []
    for p in range(1, 6):
        subj, content, pg = [], [], []
        for d in range(5):
            items = [x["text"] for x in cells.get((p, d), [])]
            if not items:
                subj.append("")
                content.append("")
                pg.append("")
                continue
            body = items[1:]
            page_txt = ""
            if body and body[-1].rstrip().endswith("쪽"):
                page_txt = body[-1].strip()
                body = body[:-1]
            subj.append(items[0].replace(" ", ""))
            content.append(norm(" ".join(body)))
            pg.append(page_txt)
        sched.append({"p": p, "subj": subj, "content": content, "page": pg})

    # 가정통신 영역은 좌측 라벨(가정/통신)을 빼고 통째로 읽어 '★' 단위로 나눈다
    box = page.get_textbox(pymupdf.Rect(100, 676, 560, 815))
    bullets = []
    for chunk in box.split("★"):
        t = norm("".join(chunk.split("\n")))
        t = t.replace("가정", "").replace("통신", "").strip()
        if t:
            bullets.append(t)
    return sched, bullets


def g1_classes(page):
    """2쪽 반별 시간표 → {'1': [[[과목, ''], ...5일], ...5교시]} (단어 좌표 기반)"""
    ws = page.get_text("words")
    ws.sort(key=lambda w: (round(w[1], 1), w[0]))
    blocks = []
    for i, w in enumerate(ws):
        if w[4] == "1학년":
            for w2 in ws[i + 1:i + 3]:
                if abs(w2[1] - w[1]) < 3 and re.match(r"^\d반$", w2[4]):
                    blocks.append({"cls": w2[4][0], "y": w[1], "x": w[0]})
                    break
    out = {}
    for b in blocks:
        heads = [w for w in ws if w[4] in DAYS and abs(w[1] - (b["y"] + 37.2)) < 10
                 and b["x"] - 35 <= w[0] <= b["x"] + 120]
        heads.sort(key=lambda w: w[0])
        if len(heads) < 5:
            continue
        centers = [(w[0] + w[2]) / 2 for w in heads[:5]]
        row_y = {}
        for w in ws:
            if not (b["y"] + 45 < w[1] < b["y"] + 165):
                continue
            if w[4] in ("1", "2", "3", "4", "5") and w[0] < centers[0] - 12:
                row_y[int(w[4])] = w[1]
        rows = []
        for p in range(1, 6):
            row = [None] * 5
            ry = row_y.get(p)
            if ry is not None:
                for w in ws:
                    if abs(w[1] - ry) < 5 and w[0] > centers[0] - 12:
                        c = (w[0] + w[2]) / 2
                        d = min(range(5), key=lambda i: abs(centers[i] - c))
                        if abs(centers[d] - c) < 16:
                            row[d] = [w[4].replace(" ", ""), ""]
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

    def walk(elem):
        for child in elem:
            if child.tag.split("}")[1] == "tbl":
                rows = []
                for tr in child.findall("hp:tr", NS):
                    cells = []
                    for tc in tr.findall("hp:tc", NS):
                        txt = "\n".join((t.text or "") for t in tc.iter("{%s}t" % NS["hp"]))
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
    detail_rows, class_bodies, notice = None, [], ""
    for rows in tabs:
        head = " ".join(c["t"].replace("\n", "") for r in rows for c in r)
        for r in rows:
            for c in r:
                if c["t"].strip().startswith("♠") and len(c["t"]) > 50:
                    notice = c["t"]
        if "과 목" in head and "학  습  내  용" in head:
            detail_rows = rows
            continue
        txt_all = "\n".join(c["t"] for r in rows for c in r)
        if "교육과정운영" in txt_all:
            for i, r in enumerate(rows):
                names = [c["t"].replace("\n", "").replace(" ", "") for c in r]
                hits = [bool(re.match(r"^4학년\d+반$", n)) for n in names]
                if sum(hits) >= 2:
                    bodies = rows[i + 1]
                    for j, n in enumerate(names):
                        if hits[j] and j < len(bodies):
                            class_bodies.append((n.replace("4학년", "").replace("반", ""), bodies[j]["t"]))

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
    for nm, body in class_bodies:
        classes[nm] = parse_class_body(body)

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
        "week": "12월 19주",
        "range": "12.14(월) ~ 12.18(금)",
        "posted": "2026-12-11",
        "grades": {
            "1": {
                "kind": "class",
                "title": "2026학년도 1학년 2학기 주간학습안내 12월14일-12월18일(19주)",
                "classes": classes1,
                "schedule": sched,
                "notice": notice1,
                "board": {"host": "ism.icees.kr", "id": "264293", "m": "020601", "s": "ism"},
            },
            "4": {
                "kind": "class",
                "title": "4학년 2학기 12월 19주 주간학습안내(12월14일-12월18일)",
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
