"""Subscribe-button overlay (RECONSTRUCTED from the original design, not the original file).
Red SUBSCRIBE pill slides in bottom-left, a cursor clicks it at t>=1.6s, it turns grey
'SUBSCRIBED' and a bell rings, then everything slides out.  Use via gfx.render_overlay(ov_subscribe(n), path).
"""
import math, sys, os
sys.path.insert(0, os.path.dirname(__file__))
from PIL import Image, ImageDraw
import numpy as np
import gfx
from gfx import F, BEBAS, ease, ease5, blank, W, H, FPS

LW, LH, SS = 700, 260, 2          # layer size, supersample factor
CLICK_T = 1.6                     # seconds into the overlay when the cursor clicks

def _bell(d, cx, cy, s, ang, col):
    # simple bell: dome + base bar + clapper, rotated by 'ang' degrees around the top
    L = Image.new('RGBA', (int(120*s), int(120*s)), (0, 0, 0, 0)); g = ImageDraw.Draw(L)
    g.pieslice((20*s, 14*s, 100*s, 94*s), 180, 360, fill=col)
    g.rectangle((20*s, 54*s, 100*s, 84*s), fill=col)
    g.rectangle((10*s, 84*s, 110*s, 94*s), fill=col)
    g.ellipse((50*s, 96*s, 70*s, 116*s), fill=col)
    return L.rotate(ang, center=(60*s, 14*s), resample=Image.BICUBIC)

def _cursor(g, x, y, s, press):
    k = 0.92 if press else 1.0
    pts = [(0, 0), (0, 44), (11, 34), (19, 52), (27, 48), (19, 31), (33, 31)]
    pts = [(x + px*s*k, y + py*s*k) for px, py in pts]
    g.polygon(pts, fill=(255, 255, 255, 255), outline=(10, 10, 10, 255))

def ov_subscribe(dur):
    n = int(dur * FPS)
    for i in range(n):
        t = i / FPS
        sl = ease5(min(1, t / 0.45))                                   # slide in
        out = ease(min(1, max(0, (t - (dur - 0.45)) / 0.45)))          # slide out
        sl = sl * (1 - out)
        done = t >= CLICK_T + 0.12
        press = CLICK_T <= t < CLICK_T + 0.12
        lay = Image.new('RGBA', (LW*SS, LH*SS), (0, 0, 0, 0)); g = ImageDraw.Draw(lay)
        x0, y0, w, h = 10*SS, 70*SS, 380*SS, 100*SS
        col = (96, 96, 96, 255) if done else (230, 30, 30, 255)
        g.rounded_rectangle((x0, y0, x0+w, y0+h), radius=14*SS, fill=col)
        f = F(BEBAS, 70*SS); label = 'SUBSCRIBED' if done else 'SUBSCRIBE'
        g.text((x0 + w/2 - 40*SS, y0 + h/2 + 3*SS), label, font=f, fill=(255, 255, 255, 255), anchor='mm')
        # bell: rings for ~1.2 s after the click
        ang = 0
        if done: tb = t - CLICK_T; ang = 22 * math.sin(tb * 22) * max(0, 1 - tb / 1.2)
        b = _bell(g, 0, 0, SS * 0.62, ang, (255, 255, 255, 255))
        lay.alpha_composite(b, (int(x0 + w - 78*SS), int(y0 + h/2 - 34*SS)))
        # cursor travels in, presses
        cp = ease(min(1, max(0, (t - 0.9) / (CLICK_T - 0.9))))
        cx = (x0 + w*0.78 + (1 - cp) * 120*SS); cy = (y0 + h*0.55 + (1 - cp) * 90*SS)
        if t < CLICK_T + 0.9: _cursor(g, cx, cy, SS * 0.9, press)
        lay = lay.resize((LW, LH), Image.LANCZOS)
        fr = blank(); fr.alpha_composite(lay, (int(60 - (1 - sl) * 500), H - 340))
        yield fr
