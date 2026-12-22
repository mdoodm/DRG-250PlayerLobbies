"""Generate docs/images/banner.png (plus social-preview.png and modio-logo.png): original art, no game assets.

A giant "250" filled with exactly 250 headlamps, "PLAYER LOBBIES" beside it, a 4 -> 250 lobby-cap
readout, on rough rock with a hazard-stripe band.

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
VARIANTS = [('social-preview.png', (1280, 640)),   # GitHub: Settings -> Social preview
            ('modio-logo.png', (1280, 720))]        # mod.io logo (16:9)
W, H = 1600, 500          # final size
S = 2                     # supersampling factor
LAMPS = 250               # one per possible player

AMBER = (255, 168, 40)
AMBER_HI = (255, 214, 130)
BONE = (238, 230, 214)
MUTED = (150, 140, 128)

FONT_DIRS = ['/usr/share/fonts/lato-fonts', '/usr/share/fonts/google-noto', '/usr/share/fonts/dejavu-sans-fonts',
             '/usr/share/fonts/truetype/lato', '/usr/share/fonts/truetype/dejavu', 'C:/Windows/Fonts']
BLACK = ['Lato-Black.ttf', 'NotoSans-Black.ttf', 'DejaVuSans-Bold.ttf']
BOLD = ['Lato-Bold.ttf', 'NotoSans-SemiBold.ttf', 'DejaVuSans-Bold.ttf']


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


def value_noise(w, h, rng, octaves=((8, 0.5), (24, 0.3), (80, 0.2))):
    """Cheap fractal noise: upscaled random grids, summed. Returns an L image."""
    acc = [0.0] * (w * h)
    for cells, weight in octaves:
        g = Image.new('L', (cells, max(2, cells * h // w)))
        g.putdata([rng.randint(0, 255) for _ in range(g.width * g.height)])
        data = g.resize((w, h), Image.BICUBIC).tobytes()
        acc = [a + v * weight for a, v in zip(acc, data)]
    out = Image.new('L', (w, h))
    out.putdata([max(0, min(255, int(v))) for v in acc])
    return out


def glow(base, layer, radius, boost=2.5):
    """Composite a soft halo of `layer`, then the sharp layer, onto `base`."""
    halo = layer.filter(ImageFilter.GaussianBlur(radius))
    halo.putalpha(halo.getchannel('A').point(lambda v: min(255, int(v * boost))))
    return Image.alpha_composite(Image.alpha_composite(base, halo), layer)


def spaced(dr, f, text, xy, fill, spacing=0, **kw):
    x, y = xy
    for c in text:
        dr.text((x, y), c, font=f, fill=fill, **kw)
        x += f.getlength(c) + spacing
    return x - spacing


def text_width(f, text, spacing=0):
    return sum(f.getlength(c) + spacing for c in text) - spacing


def main():
    rng = random.Random(250)
    w, h = W * S, H * S

    # --- rock background: warm-to-cold gradient modulated by noise ---------------------------------
    noise = value_noise(w // 4, h // 4, rng).resize((w, h), Image.BICUBIC)
    base = Image.new('RGB', (w, h))
    grad = Image.linear_gradient('L').rotate(90).resize((w, h))          # 255 left .. 0 right
    warm, cold = Image.new('RGB', (w, h), (40, 26, 16)), Image.new('RGB', (w, h), (14, 15, 20))
    base = Image.composite(warm, cold, grad.point(lambda v: int(v * 0.85)))
    shade = noise.point(lambda v: max(0, min(255, int(165 + (v - 128) * 1.6))))   # rock texture contrast
    img = Image.composite(base, Image.new('RGB', (w, h), (6, 6, 8)), shade).convert('RGBA')

    # cracks / strata lines
    d = ImageDraw.Draw(img)
    for _ in range(14):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        pts = [(x, y)]
        ang = rng.uniform(-0.5, 0.5) + (0 if rng.random() < 0.7 else math.pi / 2)
        for _ in range(rng.randint(5, 12)):
            ang += rng.uniform(-0.5, 0.5)
            x, y = x + math.cos(ang) * 40 * S, y + math.sin(ang) * 40 * S
            pts.append((x, y))
        d.line(pts, fill=(0, 0, 0, 90), width=S, joint='curve')

    # --- giant 250 filled with 250 lamps ---------------------------------------------------------------
    num_f = font(BLACK, 400 * S)
    num, nsp = '250', -10 * S
    nx, ny = 70 * S, -40 * S
    mask = Image.new('L', (w, h), 0)
    spaced(ImageDraw.Draw(mask), num_f, num, (nx, ny), 255, nsp)
    bbox = mask.getbbox()

    shadow = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    spaced(ImageDraw.Draw(shadow), num_f, num, (nx + 10 * S, ny + 14 * S), (0, 0, 0, 220), nsp)
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(18 * S)))

    # dark metal fill inside the digits
    metal = Image.linear_gradient('L').resize((w, h)).point(lambda v: v)
    metal_rgb = Image.composite(Image.new('RGB', (w, h), (44, 34, 26)), Image.new('RGB', (w, h), (18, 15, 14)), metal)
    img.paste(metal_rgb, (0, 0), mask)

    # 250 lamps scattered inside the digits (Poisson-ish: keep a minimum gap)
    inner = mask.filter(ImageFilter.MinFilter(2 * 7 * S + 1))            # keep lamps off the edges
    ipx = inner.load()
    lamps, gap = [], 17.5 * S
    tries = 0
    while len(lamps) < LAMPS:
        tries += 1
        if tries > 400000:
            gap *= 0.95
            tries = 0
        x, y = rng.uniform(bbox[0], bbox[2] - 1), rng.uniform(bbox[1], bbox[3] - 1)
        if not ipx[int(x), int(y)]:
            continue
        if all((x - a) ** 2 + (y - b) ** 2 >= gap * gap for a, b in lamps):
            lamps.append((x, y))
    lamp_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lamp_layer)
    for x, y in lamps:
        r = rng.uniform(3.6, 5.6) * S
        c = lerp(AMBER, AMBER_HI, rng.random())
        hr = r * 1.9
        ld.pieslice((x - hr, y - hr * 0.45, x + hr, y + hr * 1.5), 180, 360, fill=(8, 7, 7, 255))   # helmet
        ld.ellipse((x - r, y - r, x + r, y + r), fill=c + (255,))
    lamp_glow = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    lamp_glow = glow(lamp_glow, lamp_layer, 7 * S, 2.6)
    lamp_glow.putalpha(Image.composite(lamp_glow.getchannel('A'), Image.new('L', (w, h), 0), mask))
    img = Image.alpha_composite(img, lamp_glow)

    # amber rim + outer glow on the digits
    edge = mask.filter(ImageFilter.MaxFilter(2 * 3 * S + 1))
    rim = Image.new('RGBA', (w, h), AMBER + (0,))
    rim.putalpha(Image.composite(edge, Image.new('L', (w, h), 0), Image.eval(mask, lambda v: 255 - v)))
    img = glow(img, rim, 14 * S, 1.4)

    # --- right column: PLAYER / LOBBIES, readout, tagline --------------------------------------------
    d = ImageDraw.Draw(img)
    col_x = bbox[2] + 64 * S
    big = font(BLACK, 112 * S)
    small = font(BOLD, 24 * S)
    tag = font(BLACK, 18 * S)

    y0 = 96 * S
    spaced(d, tag, 'DEEP ROCK GALACTIC  \u00b7  UNOFFICIAL FAN MOD', (col_x + 4 * S, y0), AMBER, 5 * S)
    d.line((col_x + 4 * S, y0 + 34 * S, col_x + 120 * S, y0 + 34 * S), fill=AMBER, width=3 * S)

    for i, word in enumerate(('PLAYER', 'LOBBIES')):
        y = y0 + 34 * S + i * 108 * S
        sh = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        spaced(ImageDraw.Draw(sh), big, word, (col_x + 4 * S, y + 6 * S), (0, 0, 0, 200), 2 * S)
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(8 * S)))
        d = ImageDraw.Draw(img)
        spaced(d, big, word, (col_x, y), BONE, 2 * S)

    # lobby cap readout: [ 4 ] ----> [ 250 ]
    ry = y0 + 290 * S
    pill_f = font(BLACK, 30 * S)

    def pill(x, text, filled):
        tw = text_width(pill_f, text, 2 * S)
        box = (x, ry, x + tw + 36 * S, ry + 50 * S)
        if filled:
            d.rounded_rectangle(box, radius=10 * S, fill=AMBER)
            spaced(d, pill_f, text, (x + 18 * S, ry + 5 * S), (24, 14, 6), 2 * S)
        else:
            d.rounded_rectangle(box, radius=10 * S, outline=MUTED, width=3 * S)
            spaced(d, pill_f, text, (x + 18 * S, ry + 5 * S), MUTED, 2 * S)
            d.line((box[0] + 8 * S, box[3] - 8 * S, box[2] - 8 * S, box[1] + 8 * S), fill=MUTED, width=3 * S)
        return box[2]

    spaced(d, small, 'LOBBY CAP', (col_x + 4 * S, ry + 11 * S), MUTED, 4 * S)
    x = pill(col_x + 190 * S, '4', False)
    ax0, ax1, ay = x + 18 * S, x + 110 * S, ry + 25 * S
    for i in range(5):                                                   # chevron trail
        cx = ax0 + i * 20 * S
        d.line([(cx, ay - 10 * S), (cx + 10 * S, ay), (cx, ay + 10 * S)],
               fill=lerp(MUTED, AMBER, i / 4), width=4 * S, joint='curve')
    x = pill(ax1 + 14 * S, '250', True)
    spaced(d, small, 'HOST ONLY', (x + 28 * S, ry + 11 * S), MUTED, 4 * S)

    # --- hazard band along the bottom ---------------------------------------------------------------
    band_h = 22 * S
    band = Image.new('RGBA', (w, band_h), (16, 14, 12, 255))
    bd = ImageDraw.Draw(band)
    step = 36 * S
    for x in range(-band_h, w + step, step):
        bd.polygon([(x, band_h), (x + band_h, 0), (x + band_h + step / 2, 0), (x + step / 2, band_h)], fill=AMBER)
    img.alpha_composite(band, (0, h - band_h))
    d = ImageDraw.Draw(img)
    d.line((0, h - band_h - 2 * S, w, h - band_h - 2 * S), fill=(0, 0, 0), width=3 * S)
    d.line((0, 5 * S, w, 5 * S), fill=AMBER + (160,), width=2 * S)

    # --- dust + vignette ------------------------------------------------------------------------------
    dust = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dust)
    for _ in range(220):
        x, y, r = rng.uniform(0, w), rng.uniform(0, h - band_h), rng.uniform(0.6, 1.8) * S
        dd.ellipse((x - r, y - r, x + r, y + r), fill=(255, 210, 150, rng.randint(20, 80)))
    img = Image.alpha_composite(img, dust.filter(ImageFilter.GaussianBlur(0.8 * S)))

    vig = Image.new('L', (w, h), 0)
    ImageDraw.Draw(vig).ellipse((-w * 0.2, -h * 0.6, w * 1.2, h * 1.6), fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(120 * S)).point(lambda v: 90 + v * 165 // 255)
    img = Image.composite(img, Image.new('RGBA', (w, h), (0, 0, 0, 255)), vig)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.convert('RGB').resize((W, H), Image.LANCZOS).save(OUT, optimize=True)
    print('wrote', OUT, '(%d lamps, gap %.1f px)' % (len(lamps), gap / S))
    banner = Image.open(OUT).convert('RGB')
    for name, size in VARIANTS:
        path = os.path.join(os.path.dirname(OUT), name)
        variant(banner, size).save(path, optimize=True)
        print('wrote', path)


def variant(banner, size):
    """Re-frame the banner for another aspect ratio: banner art in the middle, the rock extended
    above and below with a soft fade, and the hazard band moved to the bottom edge."""
    vw, vh = size
    band_src = 24                                     # hazard band + its dark rule, at banner scale
    art = banner.crop((0, 10, W, H - band_src))       # drop the banner's thin top rule
    art = art.resize((vw, round(art.height * vw / W)), Image.LANCZOS)
    band = banner.crop((0, H - band_src, W, H)).resize((vw, round(band_src * vw / W)), Image.LANCZOS)

    # background: the banner's own rock, blurred and stretched, darkened toward the edges
    bg = banner.resize((vw, vh), Image.BICUBIC).filter(ImageFilter.GaussianBlur(40))
    bg = Image.blend(bg, Image.new('RGB', (vw, vh), (8, 8, 10)), 0.55)
    top = (vh - band.height - art.height) // 2
    fade = 36
    mask = Image.new('L', art.size, 255)
    md = ImageDraw.Draw(mask)
    for i in range(fade):
        v = int(255 * i / fade)
        md.line((0, i, art.width, i), fill=v)
        md.line((0, art.height - 1 - i, art.width, art.height - 1 - i), fill=v)
    bg.paste(art, (0, top), mask)
    bg.paste(band, (0, vh - band.height))
    return bg


if __name__ == '__main__':
    main()
