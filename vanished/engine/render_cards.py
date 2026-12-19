"""Render the HTML-canvas chapter cards (cards/index.html) to mp4 (RECONSTRUCTED: the original used
lemo-opuscar's core/render/video.mjs).  The page exposes window.render(t), window.DUR (4.5 s), window.READY.
We step the page clock, grab JPEG screenshots and pipe them to ffmpeg at 30 fps.
Usage: python3 render_cards.py <cards_dir> <card_key> <out.mp4>      e.g. cards bannack out/cards/bannack.mp4
Needs: pip install playwright ; system chrome at /usr/bin/google-chrome (or `playwright install chromium`).
cards_dir must contain index.html, fonts/fonts.css and assets/<card_key>.jpg.
"""
import sys, subprocess, os, http.server, threading, functools
from playwright.sync_api import sync_playwright
d, key, out = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
h = functools.partial(Q, directory=d)
srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), h); threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
with sync_playwright() as p:
    exe = '/usr/bin/google-chrome' if os.path.exists('/usr/bin/google-chrome') else None
    b = p.chromium.launch(executable_path=exe, args=['--no-sandbox']) if exe else p.chromium.launch(args=['--no-sandbox'])
    pg = b.new_page(viewport={'width': 1920, 'height': 1080}); pg.goto(f'http://127.0.0.1:{port}/index.html?card={key}')
    pg.wait_for_function('window.READY===true', timeout=60000); dur = pg.evaluate('window.DUR'); n = round(dur*30)
    tmp = out + '.tmp.mp4'
    ff = subprocess.Popen(['ffmpeg','-y','-loglevel','error','-f','image2pipe','-framerate','30','-i','-','-c:v','libx264','-crf','16',
                           '-preset','veryfast','-pix_fmt','yuv420p',tmp], stdin=subprocess.PIPE)
    for i in range(n):
        pg.evaluate(f'window.render({i/30})'); ff.stdin.write(pg.screenshot(type='jpeg', quality=92))
    ff.stdin.close(); rc = ff.wait(); b.close()
if rc: sys.exit('ffmpeg failed')
os.rename(tmp, out); print('wrote', out, n, 'frames')
