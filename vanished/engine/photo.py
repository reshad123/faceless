import os, hashlib, math
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageOps
import gfx
from gfx import F, MONO, CREAM, TAN, RUST, CHAR

P = os.environ['VMS_PROJECT']
IMG = P + '/photos_up/'
CW, CH = 2880, 1620
ST = P + '/out/stills/'
os.makedirs(ST, exist_ok=True)

def load(src):
    im = Image.open(IMG + src)
    if im.mode in ('I;16', 'I', 'F'): im = im.point(lambda v: v / 256).convert('L')
    return ImageOps.exif_transpose(im).convert('RGB')

def is_bw(im):
    s = im.resize((128, 128)); hsv = np.asarray(s.convert('HSV'), np.float32)
    return hsv[..., 1].mean() < 28

def toned(im):
    if is_bw(im):
        g = ImageOps.autocontrast(im.convert('L'), cutoff=0.6)
        g = ImageEnhance.Contrast(g).enhance(1.12)
        return ImageOps.colorize(g, black=(16, 12, 8), mid=(142, 120, 92), white=(246, 236, 212)).convert('RGB')
    im = ImageEnhance.Color(im).enhance(0.74)
    im = ImageEnhance.Contrast(im).enhance(1.08)
    a = np.asarray(im, np.float32); luma = a.mean(2, keepdims=True) / 255.0
    a += (1 - luma) * np.array([-7, 2, 9], np.float32) + luma * np.array([8, 3, -7], np.float32)
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))

def edge_burn(im, strength=0.45):
    return gfx_vig(im, strength)

_V = {}
def gfx_vig(im, s):
    k = (im.size, s)
    if k not in _V:
        w, h = im.size; y, x = np.ogrid[:h, :w]
        d = np.sqrt(((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2)
        _V[k] = (1 - s * np.clip(d - 0.5, 0, 1) ** 1.5)[..., None].astype(np.float32)
    return Image.fromarray((np.asarray(im, np.float32) * _V[k]).clip(0, 255).astype(np.uint8))

def key(src, kw): return hashlib.md5((src + repr(sorted(kw.items()))).encode()).hexdigest()[:12]

def full_still(src, fw=1.0, cx=0.5, cy=0.5):
    im = load(src); w, h = im.size
    ww, wh = (h * 16 / 9, h) if w / h > 16 / 9 else (w, w * 9 / 16)
    ww *= fw; wh *= fw
    x0 = min(max(cx * w - ww / 2, 0), w - ww); y0 = min(max(cy * h - wh / 2, 0), h - wh)
    c = im.crop((int(x0), int(y0), int(x0 + ww), int(y0 + wh)))
    c = c.resize((CW, CH), Image.LANCZOS)
    if c.width / max(1, ww) > 1.6: c = c.filter(ImageFilter.UnsharpMask(radius=3, percent=60, threshold=2))
    c = toned(c)
    return edge_burn(c, 0.5)

def card_bg(im):
    base = Image.new('RGB', (CW, CH), (22, 19, 16))
    a = np.asarray(base, np.float32); y, x = np.ogrid[:CH, :CW]
    d = np.sqrt(((x - CW / 2) / (CW * 0.6)) ** 2 + ((y - CH / 2) / (CH * 0.6)) ** 2)
    a = a * (1.25 - 0.55 * np.clip(d, 0, 1.2)[..., None]); a += np.random.default_rng(9).normal(0, 3, (CH, CW, 1))
    bg = Image.fromarray(a.clip(0, 255).astype(np.uint8))
    # faint tint from photo
    t = im.resize((48, 27), Image.BILINEAR).resize((CW, CH), Image.BICUBIC).filter(ImageFilter.GaussianBlur(120))
    return Image.blend(bg, ImageEnhance.Brightness(t).enhance(0.35), 0.35)

def _card(im, maxw, maxh, rot, border=14):
    s = min(maxw / im.width, maxh / im.height, 2.0)
    im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
    pad = border
    c = Image.new('RGB', (im.width + 2 * pad, im.height + 2 * pad), (236, 228, 208)); c.paste(im, (pad, pad))
    c = c.convert('RGBA')
    if rot: c = c.rotate(rot, expand=True, resample=Image.BICUBIC)
    return c

def paste_shadow(bg, card, x, y):
    sh = Image.new('L', bg.size, 0); a = card.getchannel('A')
    sh.paste(a.point(lambda v: int(v * 0.85)), (x + 16, y + 34))
    sh = sh.filter(ImageFilter.GaussianBlur(40)); bg.paste(Image.new('RGB', bg.size, (0, 0, 0)), (0, 0), sh)
    bg.paste(card, (x, y), card)

def card_still(src, cap=None, rot=-1.2, src2=None, scale=1.0):
    im = toned(load(src)); bg = card_bg(im)
    if src2:
        im2 = toned(load(src2))
        c1 = _card(im, int(CW * 0.46 * scale), int(CH * 0.62 * scale), -2.2); c2 = _card(im2, int(CW * 0.46 * scale), int(CH * 0.62 * scale), 2.0)
        paste_shadow(bg, c1, int(CW * 0.5 - c1.width * 0.92), int((CH - c1.height) / 2 - 20))
        paste_shadow(bg, c2, int(CW * 0.5 - c2.width * 0.08), int((CH - c2.height) / 2 + 30))
    else:
        c = _card(im, int(CW * 0.66 * scale), int(CH * 0.72 * scale), rot)
        x, y = (CW - c.width) // 2, (CH - c.height) // 2 - 30
        paste_shadow(bg, c, x, y)
        if cap:
            d = ImageDraw.Draw(bg); f = F(MONO, 40)
            d.text((x + 10, y + c.height + 26), cap.upper(), font=f, fill=TAN + (255,) if False else TAN)
    bg = gfx_vig(bg, 0.45)
    return bg

def still(src, l='full', **kw):
    out = ST + key(src, dict(l=l, **kw)) + '.jpg'
    if os.path.exists(out): return out
    if l == 'full': im = full_still(src, kw.get('fw', 1.0), kw.get('cx', 0.5), kw.get('cy', 0.5))
    else: im = card_still(src, kw.get('cap'), kw.get('rot', -1.2), kw.get('src2'), kw.get('scale', 1.0))
    im.save(out, quality=93); return out
