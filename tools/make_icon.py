#!/usr/bin/env python3
"""'미송 특수학급' 앱 아이콘 생성.

downloads/timetable-2026-12-10/icon-opt3.png 디자인(진한 초록 #1f4d3a 바탕,
#4d826a 안쪽 라운드 프레임, 흰색 '미송', #d9efe2 알약 안의 '#1f4d3a 특수학급')을
720px 설계 좌표로 다시 그린 뒤 축소한다.

iOS는 apple-touch-icon에 자체 squircle 마스크를 씌우고 투명 모서리를 검게 칠하므로,
모서리를 투명하게 두지 않고 배경색으로 꽉 채운 정사각형(full-bleed)으로 만든다.
"""
import sys

from PIL import Image, ImageDraw, ImageFont

GREEN = (31, 77, 58)      # #1f4d3a
FRAME = (77, 130, 106)    # #4d826a
PILL = (217, 239, 226)    # #d9efe2
WHITE = (255, 255, 255)
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf"

DESIGN = 720  # 설계 좌표(opt3 360px 기준 x2)


def ink_mask(text, font, stroke):
    """텍스트의 실제 잉크(획) 영역만 잘라낸 마스크와 그 크기를 돌려준다."""
    pad = stroke + 8
    tmp = Image.new("L", (DESIGN * 2, DESIGN), 0)
    d = ImageDraw.Draw(tmp)
    d.text((pad, pad), text, font=font, fill=255,
           stroke_width=stroke, stroke_fill=255, anchor="la")
    box = tmp.getbbox()
    return tmp.crop(box), box


def fit_font(text, target_w, target_h, stroke_ratio=0.0, weight=0):
    """목표 잉크 크기에 가장 가까운 폰트 크기를 찾는다."""
    best = None
    for size in range(20, 400):
        font = ImageFont.truetype(FONT, size)
        stroke = max(0, round(size * stroke_ratio))
        m, _ = ink_mask(text, font, stroke)
        w, h = m.size
        err = abs(w - target_w) + abs(h - target_h)
        if best is None or err < best[0]:
            best = (err, size, stroke, m)
    return best[1], best[2], best[3]


def make(size_out=180):
    scale = (size_out * 4) / DESIGN           # 설계 → 작업(4배 슈퍼샘플) 픽셀
    n = round(DESIGN * scale)
    img = Image.new("RGB", (n, n), GREEN)
    d = ImageDraw.Draw(img)

    # 안쪽 라운드 프레임: inset 76, 두께 8, 반지름 100 (설계 좌표)
    inset, stroke, radius = 76 * scale, max(1, round(8 * scale)), 100 * scale

    def sc(v):
        return v * scale

    # ---- 미송 (흰색, 살짝 굵게) ----
    main_size, main_stroke, main_mask = fit_font("미송", sc(260), sc(140), stroke_ratio=1.4 / 100)
    main_w, main_h = main_mask.size

    # ---- 알약 + 특수학급 ----
    pill_w, pill_h = sc(384), sc(136)
    sub_size, sub_stroke, sub_mask = fit_font("특수학급", sc(240), sc(64))
    sub_w, sub_h = sub_mask.size

    gap = sc(32)
    total = main_h + gap + pill_h
    top = (n - total) / 2 + sc(16)  # 참조 이미지처럼 살짝 아래쪽에 앉힘

    # 프레임
    d.rounded_rectangle([inset, inset, n - inset, n - inset],
                        radius=radius, outline=FRAME, width=stroke)

    img.paste(WHITE, (round((n - main_w) / 2), round(top)), main_mask)

    px0 = (n - pill_w) / 2
    py0 = top + main_h + gap
    d.rounded_rectangle([px0, py0, px0 + pill_w, py0 + pill_h],
                        radius=pill_h / 2, fill=PILL)
    img.paste(GREEN, (round(px0 + (pill_w - sub_w) / 2),
                      round(py0 + (pill_h - sub_h) / 2)), sub_mask)

    return img.resize((size_out, size_out), Image.LANCZOS)


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    make(180).save(f"{out}/apple-touch-icon.png")
    make(192).save(f"{out}/icon-192.png")
    make(512).save(f"{out}/icon-512.png")
    make(32).save(f"{out}/favicon-32.png")
    print("wrote apple-touch-icon.png(180), icon-192.png, icon-512.png, favicon-32.png")
