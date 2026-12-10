#!/usr/bin/env python3
"""'SET' 앱 아이콘 생성 — 업로드한 원본 아트워크(둥근 사각 스퀴클) -> 풀블리드 정사각 PNG.

원본: attachments/2026-12-10/IMG_8532-8d3851ca92c64bdf8f5ce51449cf328c.jpg
(짙은 초록 스퀴클 위에 새싹 + 'SET' + 'MISONG')

문제: 원본은 스퀴클 바깥이 흰색이라, 그대로 apple-touch-icon으로 쓰면
iOS의 스퀴클 마스크가 흰 모서리를 남긴다.

처리:
  1) 스퀴클 경계를 18px 안쪽으로 잘라 바깥 흰 배경/그림자/안티앨리어스를 없앤다.
     (디자인의 새싹·SET·MISONG은 전혀 잘리지 않는다)
  2) 남은 네 모서리 쐐기 영역은 가장 가까운 짙은 초록 테두리 색을 안쪽에서부터
     확장해 채운다. 결과적으로 4모서리 모두 짙은 초록(흰 픽셀 0개)이 된다.
  3) 180(apple-touch-icon)·192·32(favicon) PNG로 축소해 저장한다.

사용법: python3 tools/make_icon.py   (저장소 루트 기준 상대 경로)
"""
import os
from collections import deque

import numpy as np
from PIL import Image, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(os.path.dirname(os.path.dirname(ROOT)),
                   'attachments/2026-12-10/IMG_8532-8d3851ca92c64bdf8f5ce51449cf328c.jpg')
OUT = os.path.join(ROOT, 'assets')
INSET = 18          # 스퀴클 경계에서 안쪽으로 자를 픽셀
ERODE = 5           # 채움 색 기준이 될 짙은 초록 영역(테두리 안쪽)


def erode(mask, n):
    m = mask.copy()
    for _ in range(n):
        e = m.copy()
        e[1:, :] &= m[:-1, :]; e[:-1, :] &= m[1:, :]
        e[:, 1:] &= m[:, :-1]; e[:, :-1] &= m[:, 1:]
        e[0, :] = False; e[-1, :] = False; e[:, 0] = False; e[:, -1] = False
        m = e
    return m


def flood_from_border(seed_region):
    """seed_region(True=바깥) 중 테두리와 연결된 영역만 표시."""
    h, w = seed_region.shape
    seen = np.zeros((h, w), bool)
    dq = deque()
    for x in range(w):
        for y in (0, h - 1):
            if seed_region[y, x] and not seen[y, x]:
                seen[y, x] = True; dq.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if seed_region[y, x] and not seen[y, x]:
                seen[y, x] = True; dq.append((y, x))
    while dq:
        y, x = dq.popleft()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and seed_region[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True; dq.append((ny, nx))
    return seen


def build_master():
    im = Image.open(SRC).convert('RGB')
    a = np.array(im).astype(np.float32)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]

    # 원본 안의 스퀴클 위치/크기 찾기
    strong = (g > r + 10) & (g > b + 10) & (g < 175)
    ys, xs = np.where(strong)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    side = min(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    left, top = int(round(cx - side / 2)), int(round(cy - side / 2))

    cc = a[top + INSET:top + side - INSET, left + INSET:left + side - INSET]
    cr, cg, cb = cc[:, :, 0], cc[:, :, 1], cc[:, :, 2]
    h, w = cg.shape

    core = (cg > cr + 8) & (cg > cb + 8) & (cg < 145)
    d = core.copy()
    d[1:, :] |= core[:-1, :]; d[:-1, :] |= core[1:, :]
    d[:, 1:] |= core[:, :-1]; d[:, :-1] |= core[:, 1:]
    core = d

    outside = flood_from_border(~erode(core, ERODE))

    out = cc.copy()
    known = ~outside
    todo = outside.copy()
    for _ in range(3000):
        if not todo.any():
            break
        acc = np.zeros_like(out)
        cnt = np.zeros((h, w), np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            v = np.zeros_like(out)
            k = np.zeros((h, w), np.float32)
            ys_ = slice(max(dy, 0), h + min(dy, 0)); xs_ = slice(max(dx, 0), w + min(dx, 0))
            ys2 = slice(max(-dy, 0), h + min(-dy, 0)); xs2 = slice(max(-dx, 0), w + min(-dx, 0))
            v[ys2, xs2] = out[ys_, xs_]; k[ys2, xs2] = known[ys_, xs_]
            acc += v * k[..., None]; cnt += k
        newly = todo & (cnt > 0)
        if not newly.any():
            break
        out[newly] = acc[newly] / cnt[newly][:, None]
        known |= newly; todo &= ~newly

    res = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    for y, x in ((0, 0), (0, w - 1), (h - 1, 0), (h - 1, w - 1)):
        assert res[y, x].max() < 200, f'corner still light: {y},{x} {res[y, x]}'
    return Image.fromarray(res)


def main():
    master = build_master()
    for name, size, sharpen in (('apple-touch-icon.png', 180, True),
                                ('icon-192.png', 192, True),
                                ('favicon-32.png', 32, False)):
        img = master.resize((size, size), Image.LANCZOS)
        if sharpen:
            img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=45, threshold=2))
        img.convert('RGB').save(os.path.join(OUT, name), optimize=True)
        print(f'wrote assets/{name} ({size}x{size})')


if __name__ == '__main__':
    main()
