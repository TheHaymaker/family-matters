"""Redraws celebrate/*.gif, the original art for the celebration windows. Needs Pillow and the DejaVu and
Liberation fonts (paths below are Debian/Ubuntu). Run: python3 celebrate/draw.py celebrate"""
import math, random, sys
from PIL import Image, ImageDraw, ImageFont

OUT = sys.argv[1]
GOLD, OUTLINE, DUSK, LAKE, CREAM = (246, 196, 72), (42, 26, 6), (31, 42, 68), (62, 140, 149), (255, 247, 224)
SERIF_I = "/usr/share/fonts/truetype/liberation/LiberationSerif-BoldItalic.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def gradient(w, h, top, bottom):
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / (h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return im


def title(d, xy, text, font):
    x, y = xy
    d.text((x + 3, y + 4), text, font=font, fill=(10, 14, 26), anchor="mm")           # shadow
    d.text((x, y), text, font=font, fill=GOLD, anchor="mm", stroke_width=3, stroke_fill=OUTLINE)


def did_i_do_that():
    W, H, N = 320, 200, 36
    rng = random.Random(7)
    confetti = [(rng.uniform(0, W), rng.uniform(-H, 0), rng.uniform(1.5, 4), rng.choice([GOLD, CREAM, LAKE, (231, 111, 81)]))
                for _ in range(40)]
    font = ImageFont.truetype(SERIF_I, 38)
    frames = []
    for f in range(N):
        im = gradient(W, H, DUSK, LAKE)
        d = ImageDraw.Draw(im)
        d.rectangle([0, 160, W, H], fill=(24, 60, 70))                                  # the lake
        for i, x in enumerate(range(0, W, 22)):                                          # skyline
            top = 120 + (i * 37) % 30
            d.rectangle([x, top, x + 18, 160], fill=(20, 28, 48))
            for wy in range(top + 6, 156, 10):
                if (wy + x + f // 6) % 3 == 0:
                    d.rectangle([x + 5, wy, x + 8, wy + 3], fill=GOLD)
        # a tower of blocks that wobbles, then topples on the punchline
        tip = 0 if f < 10 else min(1.0, (f - 10) / 8)
        for b in range(4):
            ang = tip * (math.pi / 2.2) * (b + 1) / 4
            bx = 250 + math.sin(ang) * 22 * b + (math.sin(f) * 1.5 if f < 10 else 0)
            by = 150 - 18 * b * math.cos(ang) + tip * 6 * b
            d.rectangle([bx, by, bx + 18, by + 16], fill=[GOLD, CREAM, (231, 111, 81), LAKE][b], outline=OUTLINE, width=2)
        if f >= 12:                                                                      # confetti after the crash
            for (cx, cy, sp, col) in confetti:
                y = cy + sp * (f - 12) * 6
                if 0 <= y < H:
                    d.rectangle([cx, y, cx + 4, y + 3], fill=col)
        scale = 1.0 if f < 12 else 1 + 0.08 * math.sin((f - 12) * 0.9) * max(0, 1 - (f - 12) / 16)
        fnt = font.font_variant(size=int(38 * scale)) if scale != 1.0 else font
        if f >= 4:
            title(d, (W / 2 - 20, 60 + (0 if f >= 8 else (8 - f) * -8)), "Did I do that?", fnt)
        frames.append(im)
    frames[0].save(f"{OUT}/did-i-do-that.gif", save_all=True, append_images=frames[1:], duration=90, loop=0, optimize=True)


def celery_man():
    W = H = 200
    N = 24
    mono = ImageFont.truetype(MONO, 15)
    frames = []
    for f in range(N):
        im = Image.new("RGB", (W, H), (214, 205, 180))                                   # beige monitor
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([10, 10, 190, 160], 14, fill=(60, 56, 48))
        d.rectangle([22, 22, 178, 148], fill=(8, 28, 18))                                 # green-phosphor screen
        for y in range(22, 148, 3):
            d.line([(22, y), (178, y)], fill=(12, 36, 24))                                # scanlines
        sway = math.sin(f / N * 2 * math.pi * 2) * 10
        bob = abs(math.sin(f / N * 2 * math.pi * 2)) * 6
        cx, base = 100 + sway, 132 - bob
        # an original celery stalk with leaves, eyes and a grin, dancing
        d.polygon([(cx - 10, base), (cx + 10, base), (cx + 8 + sway * .3, base - 62), (cx - 8 + sway * .3, base - 62)],
                  fill=(120, 200, 90), outline=(40, 90, 30))
        for k in (-4, 0, 4):
            d.line([(cx + k, base - 4), (cx + k + sway * .3, base - 60)], fill=(80, 160, 60))
        top = (cx + sway * .3, base - 62)
        for a in (-50, -15, 20, 55):
            r = math.radians(a - 90 + sway)
            d.ellipse([top[0] + math.cos(r) * 14 - 9, top[1] + math.sin(r) * 14 - 9,
                       top[0] + math.cos(r) * 14 + 9, top[1] + math.sin(r) * 14 + 9], fill=(150, 220, 100))
        ey = base - 40
        for ex in (-4, 4):
            d.ellipse([cx + ex - 2 + sway * .2, ey - 2, cx + ex + 2 + sway * .2, ey + 2], fill=(10, 20, 10))
        d.arc([cx - 5 + sway * .2, ey + 2, cx + 5 + sway * .2, ey + 9], 0, 180, fill=(10, 20, 10), width=2)
        arm = math.sin(f / N * 2 * math.pi * 4) * 12
        d.line([(cx - 8, base - 28), (cx - 22, base - 38 - arm)], fill=(120, 200, 90), width=3)
        d.line([(cx + 8, base - 28), (cx + 22, base - 38 + arm)], fill=(120, 200, 90), width=3)
        if (f // 4) % 2 == 0:
            d.text((100, 36), "CELERY MAN", font=mono, fill=(120, 255, 140), anchor="mm")
        d.rectangle([70, 160, 130, 175], fill=(190, 180, 150))                            # stand
        d.rectangle([50, 175, 150, 186], fill=(170, 160, 132))
        d.ellipse([168, 165, 176, 173], fill=(120, 255, 140) if f % 2 else (40, 90, 50))  # power light
        frames.append(im)
    frames[0].save(f"{OUT}/celery-man.gif", save_all=True, append_images=frames[1:], duration=80, loop=0, optimize=True)


did_i_do_that()
celery_man()
