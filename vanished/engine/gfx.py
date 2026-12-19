import os, json, math, subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageOps, ImageChops

W, H, FPS = 1920, 1080, 30
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + '/'   # repo root (fonts/ lives here)
CHAR = (24, 22, 19); CREAM = (240, 232, 214); TAN = (201, 180, 138); RUST = (206, 82, 52); DARK = (14, 12, 10)
ANTON = D + 'fonts/Anton-Regular.ttf'; BEBAS = D + 'fonts/BebasNeue-Regular.ttf'; MONO = D + 'fonts/IBMPlexMono-Medium.ttf'
SERIF_I = '/usr/share/fonts/truetype/freefont/FreeSerifItalic.ttf'
if not os.path.exists(SERIF_I): SERIF_I = D + 'fonts/SourceSerif4-Italic.ttf'  # apt: fonts-freefont-ttf; SERIF_B = '/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf'
_fc = {}
def F(p, s):
    k = (p, s)
    if k not in _fc: _fc[k] = ImageFont.truetype(p, s)
    return _fc[k]

def ease(t): t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 3
def ease5(t): t = max(0.0, min(1.0, t)); return 1 - (1 - t) ** 5
def eio(t): t = max(0.0, min(1.0, t)); return 3 * t * t - 2 * t ** 3
def back(t, s=1.4):
    t = max(0.0, min(1.0, t)) - 1; return t * t * ((s + 1) * t + s) + 1

# ---------------------------------------------------------------- overlay helpers
def blank(): return Image.new('RGBA', (W, H), (0, 0, 0, 0))

def paste_a(base, layer, alpha=1.0):
    if alpha < 1.0:
        a = layer.getchannel('A').point(lambda v: int(v * alpha)); layer = layer.copy(); layer.putalpha(a)
    base.alpha_composite(layer)

def scrim(kind, alpha):
    # soft dark gradient behind text
    a = np.zeros((H, W), np.float32)
    if kind == 'bl':
        y = np.linspace(0, 1, H)[:, None]; x = np.linspace(0, 1, W)[None, :]
        a = np.clip((y - 0.45) / 0.55, 0, 1) ** 1.3 * np.clip(1.25 - x, 0, 1) * 0.9
    elif kind == 'c':
        y, x = np.ogrid[:H, :W]; d = np.sqrt(((x - W / 2) / (W * 0.6)) ** 2 + ((y - H / 2) / (H * 0.5)) ** 2)
        a = np.clip(1.1 - d, 0, 1) * 0.75
    elif kind == 'tl':
        y = np.linspace(0, 1, H)[:, None]; x = np.linspace(0, 1, W)[None, :]
        a = np.clip((0.5 - y) / 0.5, 0, 1) ** 1.3 * np.clip(1.25 - x, 0, 1) * 0.85
    elif kind == 'full':
        a = np.full((H, W), 0.55, np.float32)
    arr = np.zeros((H, W, 4), np.uint8); arr[..., 3] = (a * alpha * 255).astype(np.uint8)
    return Image.fromarray(arr, 'RGBA')

def text_layer(txt, font, fill, spacing=0, shadow=True):
    d0 = ImageDraw.Draw(Image.new('RGBA', (4, 4)))
    ws = [d0.textlength(c, font=font) for c in txt]
    tw = int(sum(ws) + spacing * max(0, len(txt) - 1)) + 40
    asc, desc = font.getmetrics(); th = asc + desc + 30
    im = Image.new('RGBA', (tw, th), (0, 0, 0, 0))
    if shadow:
        sh = Image.new('RGBA', (tw, th), (0, 0, 0, 0)); sd = ImageDraw.Draw(sh)
        x = 20
        for c, w in zip(txt, ws): sd.text((x + 4, 18 + 5), c, font=font, fill=(0, 0, 0, 200)); x += w + spacing
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    d = ImageDraw.Draw(im); x = 20
    for c, w in zip(txt, ws): d.text((x, 15), c, font=font, fill=fill); x += w + spacing
    return im

def reveal(layer, p, feather=60):
    # left-to-right wipe, p in 0..1
    if p >= 1: return layer
    w, h = layer.size
    xs = np.arange(w)[None, :].astype(np.float32); edge = p * (w + feather)
    m = np.clip((edge - xs) / feather, 0, 1)
    a = np.asarray(layer.getchannel('A'), np.float32) * m
    out = layer.copy(); out.putalpha(Image.fromarray(a.astype(np.uint8))); return out

def place(base, layer, x, y, alpha=1.0, scale=1.0):
    if scale != 1.0:
        layer = layer.resize((max(1, int(layer.width * scale)), max(1, int(layer.height * scale))), Image.BILINEAR)
    big = blank(); big.paste(layer, (int(x), int(y)), layer); paste_a(base, big, alpha)

# ---------------------------------------------------------------- overlays (RGBA generators)
def ov_slam(text, dur, sub=None, pos='bl', size=190, color=CREAM, bar=True, hold_out=0.35, scrim_on=True):
    words = text.upper().split(); f = F(ANTON, size)
    layers = [text_layer(w, f, color + (255,), spacing=3) for w in words]
    d0 = ImageDraw.Draw(Image.new('RGBA', (4, 4))); space = int(size * 0.22)
    tot = sum(l.width - 40 for l in layers) + space * (len(words) - 1)
    # wrap into lines if too wide
    maxw = W - 260
    lines = [[]]; cur = 0
    for i, l in enumerate(layers):
        wl = l.width - 40
        if lines[-1] and cur + wl + space > maxw: lines.append([]); cur = 0
        lines[-1].append(i); cur += wl + space
    lh = int(size * 1.02)
    blockh = lh * len(lines)
    if pos == 'bl': x0, y0, sk = 110, H - 150 - blockh - (70 if sub else 0), 'bl'
    elif pos == 'tl': x0, y0, sk = 110, 130 + (60 if sub else 0), 'tl'
    else: x0, y0, sk = None, (H - blockh) // 2 - (20 if sub else 0), 'c'
    n = int(dur * FPS)
    for i in range(n):
        t = i / FPS; out = ease(1 - max(0, (t - (dur - hold_out))) / hold_out) if t > dur - hold_out else 1
        fr = blank()
        if scrim_on: paste_a(fr, scrim(sk, ease(t / 0.4) * out))
        k = 0
        for li, line in enumerate(lines):
            wl = sum(layers[j].width - 40 for j in line) + space * (len(line) - 1)
            x = x0 if x0 is not None else (W - wl) // 2
            for j in line:
                st = 0.06 * k; p = ease5((t - st) / 0.38); sc = 1 + 0.18 * (1 - p)
                if p > 0:
                    lay = layers[j]
                    ox = x - 20 - (lay.width * (sc - 1)) / 2; oy = y0 + li * lh - 10 + (1 - p) * 40 - (lay.height * (sc - 1)) / 2
                    place(fr, lay, ox, oy, alpha=p * out, scale=sc)
                x += layers[j].width - 40 + space; k += 1
        ytxt = y0 + blockh
        if bar:
            bw = int(min(520, tot) * ease5((t - 0.25) / 0.5)); bx = x0 if x0 is not None else (W - min(520, tot)) // 2
            if bw > 0:
                d = ImageDraw.Draw(fr); d.rectangle((bx, ytxt + 12, bx + bw, ytxt + 20), fill=RUST + (int(255 * out),))
        if sub:
            sp = ease((t - 0.5) / 0.5)
            sl = text_layer(sub.upper(), F(BEBAS, 50), TAN + (255,), spacing=5)
            sx = x0 if x0 is not None else (W - (sl.width - 40)) // 2
            place(fr, sl, sx - 20, ytxt + 28 + (1 - sp) * 14, alpha=sp * out)
        yield fr

def ov_tag(main, sub, dur, pos='bl'):
    fm = F(BEBAS, 78); fs = F(MONO, 30)
    ml = text_layer(main.upper(), fm, CREAM + (255,), spacing=4, shadow=True)
    n = int(dur * FPS)
    x0 = 100; y0 = H - 200 if pos == 'bl' else 110
    for i in range(n):
        t = i / FPS; out = ease(1 - max(0, t - (dur - 0.35)) / 0.35) if t > dur - 0.35 else 1
        fr = blank()
        paste_a(fr, scrim('bl' if pos == 'bl' else 'tl', ease(t / 0.4) * out * 0.8))
        d = ImageDraw.Draw(fr)
        bh = int(112 * ease5(t / 0.4)); d.rectangle((x0, y0 - 4 + (112 - bh), x0 + 8, y0 - 4 + 112), fill=RUST + (int(255 * out),))
        p = ease5((t - 0.12) / 0.5)
        if p > 0: place(fr, reveal(ml, p, 50), x0 + 22 - 20, y0 - 22 + (1 - p) * 18, alpha=out)
        if sub:
            nch = int(len(sub) * min(1, max(0, (t - 0.45) / 0.7)))
            d.text((x0 + 24, y0 + 72), sub[:nch] + ('_' if (t * 2) % 1 < 0.5 and nch < len(sub) else ''), font=fs, fill=TAN + (int(255 * out),))
        yield fr

def ov_counter(frm, to, dur, label, prefix='', suffix='', pos='bl', fmt=None, sub=None, size=250, hold_out=0.35, count_time=None):
    fmt = fmt or (lambda v: f'{int(round(v)):,}')
    f = F(ANTON, size); n = int(dur * FPS); ct = count_time or min(dur * 0.65, 2.6)
    x0 = 110; y0 = H - 150 - size - 120 if pos == 'bl' else 150
    for i in range(n):
        t = i / FPS; out = ease(1 - max(0, t - (dur - hold_out)) / hold_out) if t > dur - hold_out else 1
        v = frm + (to - frm) * ease5((t - 0.15) / ct)
        fr = blank(); paste_a(fr, scrim('bl' if pos == 'bl' else 'tl', ease(t / 0.4) * out))
        s = prefix + fmt(v) + suffix
        lay = text_layer(s, f, CREAM + (255,), spacing=2)
        a = ease(t / 0.25); place(fr, lay, x0 - 20, y0 + (1 - a) * 30, alpha=a * out)
        d = ImageDraw.Draw(fr)
        bw = int(480 * ease5((t - 0.2) / 0.5)); d.rectangle((x0, y0 + size + 34, x0 + bw, y0 + size + 42), fill=RUST + (int(255 * out),))
        ll = text_layer(label.upper(), F(BEBAS, 56), TAN + (255,), spacing=5)
        lp = ease((t - 0.4) / 0.5); place(fr, ll, x0 - 20, y0 + size + 52 + (1 - lp) * 12, alpha=lp * out)
        if sub:
            sl = text_layer(sub, F(SERIF_I, 40), CREAM + (230,), shadow=True); place(fr, sl, x0 - 20, y0 + size + 118, alpha=ease((t - 0.7) / 0.5) * out)
        yield fr

def ov_stamp(text, dur, pos='tl'):
    f = F(MONO, 44); n = int(dur * FPS)
    for i in range(n):
        t = i / FPS; out = ease(1 - max(0, t - (dur - 0.3)) / 0.3) if t > dur - 0.3 else 1
        nch = int(len(text) * min(1, t / 0.7)); s = text[:nch]
        fr = blank(); d = ImageDraw.Draw(fr)
        wd = d.textlength(text, font=f) + 56; x, y = 100, 90
        d.rectangle((x, y, x + wd, y + 78), fill=RUST + (int(235 * out),))
        d.text((x + 28, y + 39), s + ('█' if (t * 3) % 1 < 0.6 and nch < len(text) else ''), font=f, fill=(255, 245, 230, int(255 * out)), anchor='lm')
        yield fr

def ov_list(title, items, dur, big=False):
    n = int(dur * FPS); ft = F(BEBAS, 54); fi = F(BEBAS, 92)
    for i in range(n):
        t = i / FPS; out = ease(1 - max(0, t - (dur - 0.4)) / 0.4) if t > dur - 0.4 else 1
        fr = blank(); paste_a(fr, scrim('bl', ease(t / 0.4) * out))
        y = H - 170 - len(items) * 110 - 70
        place(fr, text_layer(title.upper(), ft, TAN + (255,), spacing=6), 90, y, alpha=ease(t / 0.4) * out)
        for k, it in enumerate(items):
            p = ease5((t - 0.5 - k * 0.55) / 0.5)
            if p > 0:
                d = ImageDraw.Draw(fr)
                d.rectangle((110, y + 94 + k * 110, 124, y + 94 + k * 110 + 70), fill=RUST + (int(255 * p * out),))
                place(fr, reveal(text_layer(it.upper(), fi, CREAM + (255,), spacing=3), p, 60), 140 - 20 + (1 - p) * -20, y + 76 + k * 110, alpha=out)
        yield fr

# ---------------------------------------------------------------- geo graphics
def _load_geo():
    us = json.load(open(D + '../vid/us.json'))['features']
    cs = json.load(open(D + 'counties.json'))['features']
    pa = [c for c in cs if c['properties']['STATE'] == '42']
    return us, pa
_US, _PA = None, None
def geo():
    global _US, _PA
    if _US is None: _US, _PA = _load_geo()
    return _US, _PA

def rings(geom):
    if geom['type'] == 'Polygon': return [geom['coordinates'][0]]
    return [p[0] for p in geom['coordinates']]

COUNTY = {'Pithole': ('121', 'Venango'), 'Austin': ('105', 'Potter'), 'Concrete City': ('079', 'Luzerne'), 'Scotia': ('027', 'Centre'),
          'Rausch Gap': ('075', 'Lebanon'), 'Alvira': ('119', 'Union')}
PIN = {'Pithole': (-79.56, 41.52), 'Austin': (-78.09, 41.63), 'Concrete City': (-75.98, 41.20), 'Scotia': (-77.93, 40.77),
       'Rausch Gap': (-76.50, 40.46), 'Alvira': (-76.88, 41.07)}

def _bg_grid():
    im = Image.new('RGB', (W, H), CHAR)
    a = np.asarray(im, np.float32); y, x = np.ogrid[:H, :W]
    d = np.sqrt(((x - W / 2) / (W * 0.62)) ** 2 + ((y - H / 2) / (H * 0.62)) ** 2)
    a = a * (1.15 - 0.45 * np.clip(d, 0, 1.2)[..., None]); a += np.random.default_rng(5).normal(0, 2.5, (H, W, 1))
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))
_GRID = None
def grid_bg():
    global _GRID
    if _GRID is None: _GRID = _bg_grid()
    return _GRID.copy()

def map_chapter(town, idx, total, dur, done=()):
    us, pa = geo(); fips, cname = COUNTY[town]
    k0 = math.cos(math.radians(41))
    def cam(t):
        # t 0..1 : US view -> PA view -> county view
        a = eio(min(1, t / 0.45)); b = eio(max(0, (t - 0.35) / 0.5))
        c0 = (-96, 38.5, 13.0); c1 = (-77.6, 41.0, 85.0)
        px, py = PIN[town]; c2 = (px + 0.95, py - 0.05, 190.0)
        lon = c0[0] + (c1[0] - c0[0]) * a; lat = c0[1] + (c1[1] - c0[1]) * a; sc = math.exp(math.log(c0[2]) + (math.log(c1[2]) - math.log(c0[2])) * a)
        lon += (c2[0] - lon) * b * 0.55; lat += (c2[1] - lat) * b * 0.55; sc = math.exp(math.log(sc) + (math.log(c2[2]) - math.log(sc)) * b * 0.8)
        return lon, lat, sc
    fN = F(ANTON, 200); fK = F(MONO, 34); fC = F(BEBAS, 76)
    pa_county = [c for c in pa if c['properties']['COUNTY'] == fips][0]
    n = int(dur * FPS)
    for i in range(n):
        t = i / FPS; u = t / dur
        lon0, lat0, sc = cam(u)
        def P(lon, lat): return (W / 2 + (lon - lon0) * k0 * sc * 1.0 + 330, H / 2 - (lat - lat0) * sc)
        img = grid_bg(); d = ImageDraw.Draw(img, 'RGBA')
        # faint graticule
        for g in range(-130, -60, 5):
            x = P(g, 0)[0]
            if -50 < x < W + 50: d.line((x, 0, x, H), fill=TAN + (16,), width=1)
        for g in range(20, 55, 5):
            y = P(0, g)[1]
            if -50 < y < H + 50: d.line((0, y, W, y), fill=TAN + (16,), width=1)
        pa_a = ease((u - 0.2) / 0.3)
        for f in us:
            isPA = f['properties']['name'] == 'Pennsylvania'
            for r in rings(f['geometry']):
                pts = [P(*p) for p in r]
                d.polygon(pts, fill=(CREAM + (30,)) if not isPA else (CREAM + (int(30 + 20 * pa_a),)))
                d.line(pts + [pts[0]], fill=(TAN + (150,)) if not isPA else (CREAM + (230,)), width=2 if not isPA else 3)
        # counties
        ca = ease((u - 0.38) / 0.3)
        if ca > 0:
            for c in pa:
                hit = c['properties']['COUNTY'] == fips
                for r in rings(c['geometry']):
                    pts = [P(*p) for p in r]
                    if hit:
                        ha = ease((u - 0.62) / 0.2)
                        d.polygon(pts, fill=RUST + (int(210 * ha),))
                    d.line(pts + [pts[0]], fill=TAN + (int(110 * ca),), width=1)
        # alvira second county (Lycoming) skip; done pins
        for nm in done:
            x, y = P(*PIN[nm]); d.ellipse((x - 6, y - 6, x + 6, y + 6), fill=TAN + (int(150 * ca),))
        # pin
        pt = (u - 0.68) / 0.12
        if pt > 0:
            x, y = P(*PIN[town]); drop = ease5(pt); yy = y - (1 - drop) * 140
            for k in range(2):
                rt = ((t - dur * 0.8 - k * 0.5) % 1.5) / 1.5 if t > dur * 0.8 else 0
                if t > dur * 0.8:
                    r = 10 + rt * 70; d.ellipse((x - r, y - r, x + r, y + r), outline=CREAM + (int(190 * (1 - rt)),), width=3)
            d.ellipse((x - 12, yy - 12, x + 12, yy + 12), fill=CREAM + (255,), outline=RUST + (255,), width=5)
        # text
        tp = (u - 0.45) / 0.18
        if tp > 0:
            a = ease5(tp)
            layer = blank(); ld = ImageDraw.Draw(layer)
            ld.text((120, 400), f'NO. {idx:02d} / {total:02d}', font=fK, fill=TAN + (255,))
            nm = text_layer(town.upper(), fN, CREAM + (255,), spacing=4)
            layer.alpha_composite(reveal(nm, a, 80), (100 - 20 + int((1 - a) * -30), 450))
            c = text_layer(f'{cname.upper()} COUNTY, PENNSYLVANIA', fC, TAN + (255,), spacing=6)
            layer.alpha_composite(reveal(c, ease5((u - 0.52) / 0.18), 60), (100, 690))
            lw = int(360 * ease5((u - 0.5) / 0.2)); ld.rectangle((120, 680, 120 + lw, 686), fill=RUST + (255,))
            img = img.convert('RGBA'); img.alpha_composite(layer); img = img.convert('RGB')
        # whole-frame fade in/out
        f = min(1, t / 0.35, max(0, (dur - t) / 0.3))
        if f < 1: img = Image.blend(Image.new('RGB', (W, H), DARK), img, f)
        yield img

def dam_graphic(dur):
    for i in range(int(dur * FPS)):
        t = i / FPS; img = grid_bg(); fr = img.convert('RGBA')
        L = blank(); d = ImageDraw.Draw(L)
        place(L, text_layer('THE AUSTIN DAM', F(BEBAS, 60), TAN + (255,), spacing=8), 120, 90, alpha=ease(t / 0.5))
        place(L, text_layer('DESIGNED VS. REPORTED BUILD', F(MONO, 30), CREAM + (200,), shadow=False), 120, 160, alpha=ease((t - 0.2) / 0.5))
        base = 880; sc = 20
        for col, (lab, ft, cx, c) in enumerate([('DESIGNED', 30, 620, TAN), ('REPORTED BUILT', 20, 1200, RUST)]):
            g = ease5((t - 0.7 - col * 1.0) / 1.0); h = ft * sc * g; w = 230
            d.rectangle((cx - w / 2, base - h, cx + w / 2, base), fill=c + (235,))
            d.rectangle((cx - w / 2, base - h, cx + w / 2, base - h + 6), fill=CREAM + (255,))
            if g > .98:
                a = ease((t - 0.7 - col * 1.0 - 1.0) / 0.4)
                place(L, text_layer(f'{ft} FT', F(ANTON, 130), CREAM + (255,), spacing=2), cx - 130, base - h - 190, alpha=a)
            place(L, text_layer(lab, F(BEBAS, 46), TAN + (255,), spacing=6), cx - 100, base + 24, alpha=ease((t - 0.5) / 0.5))
        d.line((380, base, 1600, base), fill=CREAM + (160,), width=3)
        a = ease((t - 4.2) / 0.7)
        if a > 0:
            for k in range(0, 5):
                d.rectangle((1470, base - 22 - k * 0, 1470 + 340 * a, base + 14), outline=CREAM + (int(220 * a),), width=3) if k == 0 else None
            place(L, text_layer('SEEPAGE SLAB', F(ANTON, 76), CREAM + (255,), spacing=2), 1450, base - 190, alpha=a)
            place(L, text_layer('LEFT OUT TO SAVE MONEY', F(BEBAS, 50), RUST + (255,), spacing=5), 1450, base - 110, alpha=ease((t - 4.5) / 0.5))
        fr.alpha_composite(L); f = min(1, t / 0.35, max(0, (dur - t) / 0.3)); img = fr.convert('RGB')
        if f < 1: img = Image.blend(Image.new('RGB', (W, H), DARK), img, f)
        yield img

def title_seq(dur, bgimg):
    logo = Image.open('/home/claude/logo-preview.png').convert('RGBA').resize((170, 170), Image.LANCZOS)
    f1 = F(ANTON, 260); f2 = F(ANTON, 150)
    for i in range(int(dur * FPS)):
        t = i / FPS; z = 1.0 + 0.07 * t / dur
        b = bgimg.resize((int(W * z), int(H * z)), Image.BILINEAR); l, tp = (b.width - W) // 2, (b.height - H) // 2
        img = ImageEnhance.Brightness(b.crop((l, tp, l + W, tp + H))).enhance(0.3)
        fr = img.convert('RGBA'); L = blank(); d = ImageDraw.Draw(L)
        words = [('GHOST', f1, 330), ('TOWNS', f1, 330)]
        # two words side by side
        wl1 = text_layer('GHOST', f1, CREAM + (255,), 4); wl2 = text_layer('TOWNS', f1, RUST + (255,), 4)
        tw = (wl1.width - 40) + 50 + (wl2.width - 40); x0 = (W - tw) // 2
        p1 = ease5((t - 0.3) / 0.5); p2 = ease5((t - 0.5) / 0.5)
        if p1 > 0: place(L, reveal(wl1, p1, 90), x0 - 20, 250 + (1 - p1) * 60, alpha=p1)
        if p2 > 0: place(L, reveal(wl2, p2, 90), x0 + wl1.width - 40 + 50 - 20, 250 + (1 - p2) * 60, alpha=p2)
        p3 = ease5((t - 0.9) / 0.6)
        wl3 = text_layer('OF PENNSYLVANIA', f2, CREAM + (255,), 14)
        if p3 > 0: place(L, reveal(wl3, p3, 90), (W - (wl3.width - 40)) // 2 - 20, 560 + (1 - p3) * 40, alpha=p3)
        a4 = ease5((t - 1.5) / 0.6); d.rectangle((W / 2 - 300 * a4, 760, W / 2 + 300 * a4, 766), fill=RUST + (255,))
        p5 = ease((t - 2.0) / 0.8)
        tg = text_layer('THE AMERICA THAT DISAPPEARED', F(BEBAS, 60), TAN + (255,), 12)
        place(L, tg, (W - (tg.width - 40)) // 2 - 20, 790 + (1 - p5) * 14, alpha=p5)
        lp = ease((t - 2.6) / 0.8); lg = logo.copy(); place(L, lg, W // 2 - 85, 880, alpha=lp)
        fr.alpha_composite(L); out = fr.convert('RGB')
        # flash on impact at 0.3s
        fl = max(0, 1 - abs(t - 0.32) / 0.12) * 0.55
        if fl > 0: out = Image.blend(out, Image.new('RGB', (W, H), CREAM), fl)
        f = min(1, t / 0.2, max(0, (dur - t) / 0.7))
        if f < 1: out = Image.blend(Image.new('RGB', (W, H), (0, 0, 0)), out, f)
        yield out

def end_card(dur, bgimg):
    for i in range(int(dur * FPS)):
        t = i / FPS; z = 1.0 + 0.04 * t / dur
        b = bgimg.resize((int(W * z), int(H * z)), Image.BILINEAR); l, tp = (b.width - W) // 2, (b.height - H) // 2
        img = ImageEnhance.Brightness(b.crop((l, tp, l + W, tp + H))).enhance(0.28)
        fr = img.convert('RGBA'); L = blank()
        for k, (s, f, c, sp, y) in enumerate([('WHICH ONE SURPRISED YOU MOST?', F(ANTON, 120), CREAM, 4, 380), ('TELL ME IN THE COMMENTS', F(BEBAS, 70), TAN, 10, 560),
                                              ('A NEW FORGOTTEN PLACE EVERY WEEK', F(BEBAS, 56), RUST, 10, 690)]):
            p = ease5((t - 0.3 - k * 0.5) / 0.6); lay = text_layer(s, f, c + (255,), sp)
            if p > 0: place(L, reveal(lay, p, 80), (W - (lay.width - 40)) // 2 - 20, y + (1 - p) * 30, alpha=p)
        fr.alpha_composite(L); out = fr.convert('RGB'); f = min(1, t / 0.5, max(0, (dur - t) / 1.2))
        if f < 1: out = Image.blend(Image.new('RGB', (W, H), (0, 0, 0)), out, f)
        yield out

# ---------------------------------------------------------------- encoders
def render_overlay(gen, out):
    if os.path.exists(out): return out
    tmp = out + '.tmp.mov'
    p = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                          '-c:v', 'qtrle', '-pix_fmt', 'argb', tmp], stdin=subprocess.PIPE)
    for fr in gen: p.stdin.write(fr.tobytes())
    p.stdin.close()
    if p.wait() != 0: raise SystemExit('overlay encode failed ' + out)
    os.rename(tmp, out); return out

def render_clip(gen, out):
    if os.path.exists(out): return out
    tmp = out + '.tmp.mp4'
    p = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
                          '-c:v', 'libx264', '-crf', '14', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', tmp], stdin=subprocess.PIPE)
    for fr in gen: p.stdin.write(fr.convert('RGB').tobytes())
    p.stdin.close()
    if p.wait() != 0: raise SystemExit('clip encode failed ' + out)
    os.rename(tmp, out); return out
