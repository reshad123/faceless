"""Old-film dust/grain/scratch loop (RECONSTRUCTED; the original out/dust.mp4 generator was lost).
Produces out/dust.mp4: black background with sparse white dust, hairs and vertical scratches that flicker.
build_mt.py loops it and blends it with 'screen' at opacity 0.55 over the graded photo frames
(per-frame gaussian grain sigma 5.5 is added separately in build_mt.py).
Usage: python3 filmfx.py out/dust.mp4 [seconds=8]
"""
import sys, subprocess, numpy as np
from PIL import Image, ImageDraw
W, H, FPS = 1920, 1080, 30
def frames(sec, seed=3):
    r = np.random.default_rng(seed)
    for i in range(int(sec*FPS)):
        im = Image.new('L', (W, H), 0); d = ImageDraw.Draw(im)
        for _ in range(r.integers(6, 18)):                      # dust specks
            x, y, s = r.integers(0, W), r.integers(0, H), r.integers(1, 4)
            d.ellipse((x, y, x+s, y+s), fill=int(r.integers(90, 200)))
        if r.random() < 0.35:                                   # hair
            x, y = r.integers(0, W), r.integers(0, H); pts = [(x, y)]
            for _ in range(5): x += r.integers(-14, 14); y += r.integers(4, 22); pts.append((x, y))
            d.line(pts, fill=int(r.integers(80, 160)), width=1)
        if r.random() < 0.18:                                   # vertical scratch
            x = r.integers(0, W); d.line((x, 0, x + r.integers(-3, 3), H), fill=int(r.integers(30, 80)), width=1)
        yield np.asarray(im.convert('RGB'))
if __name__ == '__main__':
    out = sys.argv[1]; sec = float(sys.argv[2]) if len(sys.argv) > 2 else 8
    p = subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{W}x{H}','-r',str(FPS),'-i','-',
                          '-c:v','libx264','-crf','16','-preset','veryfast','-pix_fmt','yuv420p',out], stdin=subprocess.PIPE)
    for f in frames(sec): p.stdin.write(f.tobytes())
    p.stdin.close(); sys.exit(p.wait())
