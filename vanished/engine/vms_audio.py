import sys, json, math, numpy as np, soundfile as sf
import os
P = os.environ['VMS_PROJECT']; sys.path.insert(0, P)
from scipy.signal import butter, sosfilt, fftconvolve
import vms_build as B
from cues import Z

OUT = P + '/out'
SR = 48000; TOTAL = B.TOTAL + 2
rng = np.random.default_rng(21)

def bp(x, lo, hi, sr=SR, order=2):
    return sosfilt(butter(order, [lo, hi], 'band', fs=sr, output='sos'), x)
def lp(x, f, sr=SR): return sosfilt(butter(2, f, 'low', fs=sr, output='sos'), x)
def hp(x, f, sr=SR): return sosfilt(butter(2, f, 'high', fs=sr, output='sos'), x)
def tt(d): return np.arange(int(d * SR)) / SR

def s_hit(big=True):
    d = 2.6 if big else 1.2; t = tt(d)
    f = 38 + 60 * np.exp(-t * 9); ph = 2 * np.pi * np.cumsum(f) / SR
    sub = np.sin(ph) * np.exp(-t * (1.6 if big else 3.0)) * (1.0 if big else 0.6)
    n = bp(rng.normal(0, 1, len(t)), 80, 2500) * np.exp(-t * 14) * (0.7 if big else 0.35)
    tail = lp(rng.normal(0, 1, len(t)), 400) * np.exp(-t * 2.2) * 0.12
    return (sub + n + tail).astype(np.float32)
def s_sub():
    t = tt(2.8); return (np.sin(2 * np.pi * 46 * t) * np.minimum(1, t / 0.25) * np.exp(-t * 1.3) * 0.8).astype(np.float32)
def s_whoosh(d=0.9):
    t = tt(d); n = rng.normal(0, 1, len(t))
    out = np.zeros_like(n); seg = 12
    for k in range(seg):
        a, b = int(k * len(t) / seg), int((k + 1) * len(t) / seg); c = 250 * (14 ** (k / seg))
        out[a:b] = bp(n[a:b] if b - a > 64 else n[a:a + 64], c, min(c * 2.2, 15000))[:b - a] if b - a > 64 else 0
    env = np.sin(np.pi * np.clip(t / d, 0, 1)) ** 2
    return (out * env * 0.55).astype(np.float32)
def s_riser(d):
    t = tt(d); n = hp(rng.normal(0, 1, len(t)), 1500)
    env = (t / d) ** 2.2
    f = 160 * (9 ** (t / d)); tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.25
    out = (n * 0.5 + tone) * env * 0.7
    out *= np.minimum(1, (d - t) / 0.05)
    return out.astype(np.float32)
def s_type(dur=0.7):
    t = tt(dur + 0.1); out = np.zeros(len(t), np.float32); k = 0.0
    while k < dur:
        i = int(k * SR); L = int(0.012 * SR)
        click = bp(rng.normal(0, 1, L), 1800, 5000) * np.exp(-np.arange(L) / (0.003 * SR)) * 0.5
        thock = np.sin(2 * np.pi * 180 * np.arange(L) / SR) * np.exp(-np.arange(L) / (0.004 * SR)) * 0.3
        out[i:i + L] += (click + thock).astype(np.float32); k += 0.045 + rng.uniform(0, 0.02)
    return out
def s_tick(v=0.5):
    L = int(0.05 * SR); x = np.arange(L) / SR
    return (np.sin(2 * np.pi * 1700 * x) * np.exp(-x * 90) * v * 0.4 + bp(rng.normal(0, 1, L), 2000, 6000) * np.exp(-x * 120) * 0.2).astype(np.float32)
def s_count(dur=1.8):
    t = tt(dur); out = np.zeros(len(t), np.float32); k = 0.0; step = 0.07
    while k < dur:
        i = int(k * SR); tk = s_tick(0.3) * (1 - k / dur * 0.6); out[i:i + len(tk)] += tk[:len(out) - i]; k += step; step *= 1.025
    return out
def s_thump():
    t = tt(0.7); f = 60 + 80 * np.exp(-t * 18); sub = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6) * 0.7
    return (sub + bp(rng.normal(0, 1, len(t)), 200, 1800) * np.exp(-t * 30) * 0.25).astype(np.float32)


def add(buf, t, sig, g=1.0):
    i = int(t * SR)
    if i < 0 or i >= len(buf): return
    e = min(len(buf), i + len(sig)); buf[i:e] += sig[:e - i] * g
def s_paper(d=0.5):
    t = tt(d); n = hp(rng.normal(0, 1, len(t)), 2500) * (np.sin(np.pi * np.clip(t / d, 0, 1)) ** 1.5)
    return (n * 0.5).astype(np.float32)

def build_sfx():
    L = np.zeros(int(TOTAL * SR), np.float32); R = np.zeros_like(L)
    def put(t, sig, g=1.0, pan=0.5):
        add(L, t, sig, g * (1 - pan) * 1.4); add(R, t, sig, g * pan * 1.4)
    for sc in B.secs:
        i = sc['i']; shots, ovs = B.plan(i)
        if 1 <= i <= B.NT:
            put(sc['start'] + 0.05, s_whoosh(1.2), 0.6); put(sc['start'] + sc['lead'] * 0.7, s_thump(), 0.7); put(sc['start'] + sc['lead'] * 0.45, s_tick(0.8), 0.6)
        for sh in shots:
            tr = sh['tr']; t0 = sc['start'] + sh['b']
            if tr == 'card': put(t0 - 0.05, s_paper(0.7), 0.5)
            elif tr == 'push': put(t0 - 0.05, s_whoosh(0.7), 0.3, rng.uniform(.3, .7))
            elif tr == 'zoom': put(t0 - 0.05, s_whoosh(0.8), 0.4); put(t0 + 0.35, s_thump(), 0.4)
            elif tr == 'wipe': put(t0 - 0.05, s_paper(0.6), 0.55)
            elif tr == 'strips':
                for q in range(6): put(t0 + 0.04 * q, s_tick(0.5), 0.35)
        for (b, dd, kind, kw) in ovs:
            t0 = sc['start'] + b
            if kind == 'slam': put(t0 + 0.05, s_thump(), 0.55)
            elif kind == 'stamp': put(t0 + 0.05, s_type(0.7), 0.5)
            elif kind == 'counter': put(t0 + 0.15, s_count(min(dd * 0.65, 2.6)), 0.55)
        for (sj, o, name) in Z[i].get('sfx', []):
            t0 = sc['start'] + sc['sents'][sj]['start'] + B.off_of(i, sj, o)
            if name == 'hit': put(t0, s_hit(True), 0.95)
            elif name == 'sub': put(t0, s_sub(), 0.9)
            elif name == 'whoosh': put(t0, s_whoosh(), 0.6)
            elif name.startswith('riser'): put(t0, s_riser(float(name.split(':')[1])), 0.8)
    # intro photo stack sound
    ia, isr = sf.read(P + '/intro/a.wav', dtype='float32')
    if ia.ndim > 1: ia = ia.mean(1)
    if isr != SR:
        import scipy.signal as ss; ia = ss.resample_poly(ia, SR, isr).astype(np.float32)
    put(B.title_start, ia, 1.0)
    sf.write(OUT + '/sfx.wav', np.stack([L, R], 1), SR); print('sfx ok')

MSR = 32000
def tension_curve(n):
    A = [(0, 0.35)]; ts = B.title_start; tl = B.secs
    A += [(tl[0]['total'] - 6, 0.5), (tl[0]['total'] - 0.5, 0.95), (ts + 1.0, 0.25)]
    for i in range(1, B.NT + 1):
        s = tl[i]; A += [(s['start'], 0.2), (s['start'] + s['lead'] + 8, 0.3), (s['start'] + s['total'] * 0.7, 0.5), (s['start'] + s['total'] - 9, 0.85), (s['start'] + s['total'] - 1, 0.45)]
    A += [(tl[B.NT + 1]['start'], 0.15), (B.TOTAL, 0.1)]
    A.sort(); xs = [a for a, _ in A]; ys = [b for _, b in A]
    return np.interp(np.arange(n) / MSR, xs, ys).astype(np.float32)

def build_music():
    T = B.TOTAL + 3; N = int(T * MSR); tg = np.arange(N) / MSR
    L = np.zeros(N, np.float32); R = np.zeros(N, np.float32)
    def f(m): return 440.0 * 2 ** ((m - 69) / 12)
    def addm(buf, st, sig):
        s = int(st * MSR); e = min(N, s + len(sig))
        if s < N and e > s: buf[s:e] += sig[:e - s]
    CH = [[45, 52, 57, 60, 64], [41, 48, 53, 57, 60, 64], [48, 55, 60, 64, 67], [40, 47, 52, 55, 59, 64], [45, 52, 57, 60, 64], [41, 48, 53, 57, 60, 65], [43, 50, 55, 59, 62], [40, 47, 52, 55, 59, 64]]
    CL = 12.0; i = 0; pos = 0.0
    while pos < T:
        ch = CH[i % len(CH)]; dur = CL + 5; t = np.arange(int(dur * MSR)) / MSR
        env = (np.minimum(1, t / 4.5) * np.minimum(1, (dur - t) / 5.0)) ** 1.5
        for m in ch:
            fr = f(m); amp = 0.05 if m < 50 else 0.032
            for det, pan in ((-0.0012, 0.35), (0.0012, 0.65)):
                ph = rng.uniform(0, 6.28); vib = 1 + 0.0006 * np.sin(2 * np.pi * 0.17 * t + ph); s = np.zeros_like(t)
                for h, a in ((1, 1.0), (2, 0.45), (3, 0.22), (4, 0.1)): s += a * np.sin(2 * np.pi * fr * (1 + det) * h * t * vib + ph * h)
                s = (s * env * amp).astype(np.float32); addm(L, pos, s * (1 - pan)); addm(R, pos, s * pan)
        pos += CL; i += 1
    # plucks
    tp = B.title_start + 3.0
    while tp < T - 6:
        ch = CH[int(tp // CL) % len(CH)]; m = ch[rng.integers(1, len(ch))] + 12 * rng.integers(0, 2) + (12 if rng.random() < 0.3 else 0)
        fr = f(m); t = np.arange(int(5.0 * MSR)) / MSR; e = np.exp(-t * 1.15) * np.minimum(1, t / 0.006)
        s = (np.sin(2 * np.pi * fr * t) + 0.35 * np.sin(2 * np.pi * fr * 2.003 * t) * np.exp(-t * 2.5) + 0.15 * np.sin(2 * np.pi * fr * 3.01 * t) * np.exp(-t * 4)) * e * 0.06
        pan = rng.uniform(0.3, 0.7); addm(L, tp, (s * (1 - pan)).astype(np.float32)); addm(R, tp, (s * pan).astype(np.float32)); tp += rng.choice([3.5, 4.5, 6.0, 7.5, 9.0])
    def ir(seed, dur=3.8):
        r = np.random.default_rng(seed); n = int(dur * MSR); x = r.normal(0, 1, n) * np.exp(-np.arange(n) / MSR * 1.7)
        x = sosfilt(butter(2, 3500, 'low', fs=MSR, output='sos'), x); x[:int(0.02 * MSR)] *= np.linspace(0, 1, int(0.02 * MSR)); return (x / np.sqrt((x ** 2).sum())).astype(np.float32)
    wL = fftconvolve(L, ir(1), mode='full')[:N].astype(np.float32); wR = fftconvolve(R, ir(2), mode='full')[:N].astype(np.float32)
    bedL = 0.55 * L + 0.9 * wL; bedR = 0.55 * R + 0.9 * wR
    pk = max(np.abs(bedL).max(), np.abs(bedR).max()); bedL /= pk; bedR /= pk
    # bed is quiet during the cold open, then enters at the title
    ts = B.title_start; gain = np.interp(tg, [0, ts - 2, ts + 0.5, ts + 4], [0.12, 0.2, 0.5, 1.0]).astype(np.float32)
    tens = tension_curve(N)
    # tension layer: drone cluster + heartbeat
    dr = np.zeros(N, np.float32)
    for fq, a in ((55.0, 0.11), (58.27, 0.09), (82.41, 0.06), (110.0, 0.035)): dr += np.sin(2 * np.pi * fq * tg + rng.uniform(0, 6)) * a
    dr *= (0.35 + tens) * 0.9
    dr = dr * (1 + 0.15 * np.sin(2 * np.pi * 0.11 * tg))
    pulse = np.zeros(N, np.float32); period = 1.12; k = 0.0
    while k < T - 1:
        a = float(np.interp(k, tg[::MSR // 4], tens[::MSR // 4])) ** 1.4
        if a > 0.12:
            for dt, g in ((0, 1.0), (0.24, 0.6)):
                th = np.arange(int(0.45 * MSR)) / MSR; sig = np.sin(2 * np.pi * (46 + 40 * np.exp(-th * 22)) * th) * np.exp(-th * 7) * g * a * 0.55
                addm(pulse, k + dt, sig.astype(np.float32))
        k += period
    oL = bedL * gain * 0.85 + dr + pulse; oR = bedR * gain * 0.85 + dr + pulse
    fade = np.minimum(1, tg / 1.5) * np.minimum(1, (T - tg) / 4)
    out = np.stack([oL * fade, oR * fade], 1).astype(np.float32); out /= max(1e-6, np.abs(out).max()) / 0.85
    sf.write(OUT + '/music.wav', out, MSR); print('music ok')

if __name__ == '__main__':
    if 'sfx' in sys.argv or len(sys.argv) == 1: build_sfx()
    if 'music' in sys.argv or len(sys.argv) == 1: build_music()
