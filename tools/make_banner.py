"""Generate docs/images/banner.png: an original banner (no game art), 250 headlamps in a cave.

    python3 -I tools/make_banner.py [--fonts-dir DIR]

Needs Pillow. Uses Lato Black / Lato Bold (falls back to Noto Sans, then DejaVu Sans).
Deterministic: the same seed always draws the same banner.
"""
import math
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'docs', 'images', 'banner.png')
W, H = 1600, 500          # final size
S = 2                     # supersampling factor
LAMPS = 250               # one per possible player

FONT_DIRS = ['/usr/share/fonts/lato-fonts', '/usr/share/fonts/google-noto', '/usr/share/fonts/dejavu-sans-fonts',
             '/usr/share/fonts/truetype/lato', '/usr/share/fonts/truetype/dejavu', 'C:/Windows/Fonts']


def font(names, size):
    dirs = FONT_DIRS
    if '--fonts-dir' in sys.argv:
        dirs = [sys.argv[sys.argv.index('--fonts-dir') + 1]] + dirs
    for n in names:
        for d in dirs:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
    sys.exit('none of these fonts found: %s' % ', '.join(names))


def lerp(a, b, t):
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def gradient(w, h, stops):
    img = Image.new('RGB', (w, h))
    px = img.load()
    for y in range(h):
        t = y / (h - 1)
        for i in range(len(stops) - 1):
            (t0, c0), (t1, c1) = stops[i], stops[i + 1]
            if t0 <= t <= t1:
                c = lerp(c0, c1, (t - t0) / (t1 - t0))
                break
        for x in range(w):
            px[x, y] = c
    return img


def rock_edge(rng, w, base, amp, step, top):
    """Jagged silhouette polygon: ceiling (top=True) or floor."""
    pts, x = [], -step
    while x <= w + step:
        y = base + rng.uniform(-amp, amp)
        if top and rng.random() < 0.18:            # stalactite
            pts += [(x - step * 0.3, y), (x, y + amp * rng.uniform(1.5, 3.2)), (x + step * 0.3, y)]
        else:
            pts.append((x, y))
        x += step * rng.uniform(0.6, 1.4)
    return pts + ([(w + step, -10), (-step, -10)] if top else [(w + step, H * S + 10), (-step, H * S + 10)])


def glow(base, layer, radius, boost=2.5):
    """Composite a soft halo of `layer`, then the sharp layer, onto `base`."""
    halo = layer.filter(ImageFilter.GaussianBlur(radius))
    halo.putalpha(halo.getchannel('A').point(lambda v: min(255, int(v * boost))))
    return Image.alpha_composite(Image.alpha_composite(base, halo), layer)


def main():
    rng = random.Random(250)
    w, h = W * S, H * S

    img = gradient(w, h, [(0, (9, 10, 18)), (0.55, (17, 15, 22)), (1, (34, 22, 14))]).convert('RGBA')

    # distant warm haze where the crowd stands
    haze = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(haze).ellipse((w * 0.08, h * 0.55, w * 0.92, h * 1.25), fill=(255, 150, 60, 46))
    img = Image.alpha_composite(img, haze.filter(ImageFilter.GaussianBlur(120 * S)))

    # rock layers, back to front: ceiling and floor
    d = ImageDraw.Draw(img)
    for i, (shade, cb, fb) in enumerate([((22, 20, 28), 70, 455), ((15, 14, 19), 45, 470), ((8, 8, 11), 22, 488)]):
        d.polygon(rock_edge(rng, w, cb * S, (10 + 6 * i) * S, (46 - 8 * i) * S, True), fill=shade)
        d.polygon(rock_edge(rng, w, fb * S, (6 + 4 * i) * S, (54 - 8 * i) * S, False), fill=shade)

    # crystal clusters on the walls (original shapes, cyan/violet)
    crystals = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(crystals)
    for cx, cy, col, n, up in [(70, 60, (90, 230, 255), 6, False), (1520, 55, (170, 120, 255), 7, False),
                               (150, 470, (90, 230, 255), 5, True), (1460, 468, (90, 230, 255), 6, True),
                               (1320, 40, (90, 230, 255), 4, False), (300, 48, (170, 120, 255), 4, False)]:
        for _ in range(n):
            ang = math.radians(rng.uniform(-35, 35) + (180 if not up else 0))
            ln, wd = rng.uniform(18, 46) * S, rng.uniform(5, 9) * S
            bx, by = (cx + rng.uniform(-24, 24)) * S, cy * S
            tx, ty = bx + math.sin(ang) * ln, by - math.cos(ang) * ln
            px_, py_ = math.cos(ang) * wd, math.sin(ang) * wd
            cd.polygon([(bx - px_, by - py_), (tx, ty), (bx + px_, by + py_)], fill=lerp(col, (20, 30, 60), 0.35) + (240,))
            cd.polygon([(bx, by), (tx, ty), (bx + px_, by + py_)], fill=col + (250,))
            cd.line([(bx, by), (tx, ty)], fill=(235, 252, 255, 255), width=max(1, S))
    img = glow(img, crystals, 16 * S, 1.6)

    # 250 headlamps in perspective: far = small/dim/high, near = big/bright/low
    lamps = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    beams = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ld, bd = ImageDraw.Draw(lamps), ImageDraw.Draw(beams)
    pts = []
    for _ in range(LAMPS):
        z = rng.random() ** 1.6                       # 0 far .. 1 near; most lamps far away
        y = (338 + z * 118 + rng.uniform(-5, 5)) * S
        spread = 0.36 + 0.62 * z
        x = (W / 2 + rng.uniform(-1, 1) * W / 2 * spread) * S
        pts.append((z, x, y))
    for z, x, y in sorted(pts):
        r = (1.1 + 3.6 * z) * S
        a = int(120 + 135 * z)
        warm = lerp((255, 170, 80), (255, 222, 150), z)
        if z > 0.45 and rng.random() < 0.55:          # nearer dwarves cast a beam
            ang = math.radians(rng.uniform(-70, 70) - 90)
            ln, half = (50 + 120 * z) * S, math.radians(7)
            p1 = (x + math.cos(ang - half) * ln, y + math.sin(ang - half) * ln)
            p2 = (x + math.cos(ang + half) * ln, y + math.sin(ang + half) * ln)
            bd.polygon([(x, y), p1, p2], fill=(255, 196, 120, int(10 + 16 * z)))
        hr = r * 2.6                                   # helmet silhouette under the lamp
        ld.pieslice((x - hr, y - hr * 0.55, x + hr, y + hr * 1.45), 180, 360, fill=(6, 6, 9, 255))
        ld.ellipse((x - r, y - r, x + r, y + r), fill=warm + (a,))
    img = Image.alpha_composite(img, beams.filter(ImageFilter.GaussianBlur(10 * S)))
    img = glow(img, lamps, 6 * S, 3.0)

    # floating dust
    dust = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dust)
    for _ in range(260):
        x, y, r = rng.uniform(0, w), rng.uniform(60 * S, 460 * S), rng.uniform(0.6, 1.8) * S
        dd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 220, 170, rng.randint(25, 90)))
    img = Image.alpha_composite(img, dust.filter(ImageFilter.GaussianBlur(0.8 * S)))

    # title
    title_f = font(['Lato-Black.ttf', 'NotoSans-Black.ttf', 'DejaVuSans-Bold.ttf'], 118 * S)
    sub_f = font(['Lato-Bold.ttf', 'NotoSans-SemiBold.ttf', 'DejaVuSans-Bold.ttf'], 27 * S)
    tag_f = font(['Lato-Black.ttf', 'NotoSans-Black.ttf', 'DejaVuSans-Bold.ttf'], 19 * S)
    title, sub = '250 PLAYER LOBBIES', 'BIGGER LOBBIES FOR DEEP ROCK GALACTIC  \u00b7  UP TO 250 DWARVES  \u00b7  HOST ONLY'
    ty = 128 * S

    def centred(f, text, y, spacing=0):
        tw = sum(f.getlength(c) + spacing for c in text) - spacing
        return (w - tw) / 2, y

    def draw_spaced(dr, f, text, xy, fill, spacing=0, **kw):
        x, y = xy
        for c in text:
            dr.text((x, y), c, font=f, fill=fill, **kw)
            x += f.getlength(c) + spacing

    tsp = 4 * S
    tx, _ = centred(title_f, title, ty, tsp)
    shadow = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw_spaced(ImageDraw.Draw(shadow), title_f, title, (tx, ty + 8 * S), (0, 0, 0, 230), tsp)
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(14 * S)))

    mask = Image.new('L', (w, h), 0)
    draw_spaced(ImageDraw.Draw(mask), title_f, title, (tx, ty), 255, tsp)
    fill = gradient(w, h, [(0, (255, 236, 170)), (0.3, (255, 200, 90)), (0.5, (236, 140, 40)), (1, (150, 70, 20))])
    halo = Image.new('RGBA', (w, h), (255, 160, 60, 0))
    halo.putalpha(mask.filter(ImageFilter.GaussianBlur(22 * S)).point(lambda v: v * 0.55))
    img = Image.alpha_composite(img, halo)
    outline = Image.new('L', (w, h), 0)
    draw_spaced(ImageDraw.Draw(outline), title_f, title, (tx, ty), 255, tsp, stroke_width=3 * S)
    img.paste((40, 18, 6), (0, 0), outline)
    img.paste(fill, (0, 0), mask)

    d = ImageDraw.Draw(img)
    ssp = 3 * S
    sx, sy = centred(sub_f, sub, 268 * S, ssp)
    draw_spaced(d, sub_f, sub, (sx, sy + 2 * S), (0, 0, 0, 200), ssp)
    draw_spaced(d, sub_f, sub, (sx, sy), (226, 218, 205), ssp)

    # rule lines either side of the subtitle and a small tag above the title
    sw = sum(sub_f.getlength(c) + ssp for c in sub)
    ly = sy + 18 * S
    for x0, x1 in [(sx - 120 * S, sx - 24 * S), (sx + sw + 18 * S, sx + sw + 114 * S)]:
        d.line((x0, ly, x1, ly), fill=(236, 150, 50), width=2 * S)
    tag, tgsp = 'UNOFFICIAL FAN MOD  \u00b7  ALPHA', 5 * S
    gx, gy = centred(tag_f, tag, 84 * S, tgsp)
    tw = sum(tag_f.getlength(c) + tgsp for c in tag) - tgsp
    d.rounded_rectangle((gx - 16 * S, gy - 6 * S, gx + tw + 16 * S, gy + 30 * S), radius=8 * S,
                        outline=(236, 150, 50), width=2 * S, fill=(20, 14, 10, 200))
    draw_spaced(d, tag_f, tag, (gx, gy), (255, 200, 120), tgsp)

    # vignette
    vig = Image.new('L', (w, h), 0)
    ImageDraw.Draw(vig).ellipse((-w * 0.15, -h * 0.45, w * 1.15, h * 1.45), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(110 * S))
    dark = Image.new('RGBA', (w, h), (0, 0, 0, 255))
    img = Image.composite(img, dark, vig)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.convert('RGB').resize((W, H), Image.LANCZOS).save(OUT, optimize=True)
    print('wrote', OUT)


if __name__ == '__main__':
    main()
