"""Renders the video from an approved project by running the template engine step by step (each step is skipped when its output exists,
so a stopped render resumes). Heavy work runs in subprocesses with VMS_PROJECT pointing at the project folder."""
import json
import os
import shutil
import subprocess
import sys
import threading

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageEnhance

from vanished import photos as PH
from vanished import planner
from vanished import project as P

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "engine")
FONTS = os.path.join(HERE, "fonts")


class Stopped(Exception):
    pass


def _run(cmd, cwd, env_extra, progress, stop, tag=""):
    env = dict(os.environ, VMS_PROJECT=cwd if not env_extra.get("proj") else env_extra["proj"], PYTHONUNBUFFERED="1")
    env.update({k: v for k, v in env_extra.items() if k != "proj"})
    pr = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail = []
    done = threading.Event()

    def watch():
        while not done.is_set():
            if stop is not None and stop.is_set():
                pr.kill(); return
            done.wait(0.5)
    threading.Thread(target=watch, daemon=True).start()
    for line in pr.stdout:
        line = line.rstrip()
        if line:
            tail.append(line); tail[:] = tail[-25:]
            if line.startswith(("render", "TOTAL", "DONE", "wrote")) or "frames" in line:
                progress(f"{tag}{line}")
    rc = pr.wait(); done.set()
    if stop is not None and stop.is_set():
        raise Stopped()
    if rc != 0:
        raise RuntimeError(f"{tag or cmd[1]} failed (exit {rc}). Last output:\n" + "\n".join(tail[-12:]))


def _py(script):
    return [sys.executable, os.path.join(ENGINE, script)]


# ---------------------------------------------------------------- cards
def _cards_dir(p):
    d = P.path(p, "cards")
    fd = os.path.join(d, "fonts")
    os.makedirs(os.path.join(d, "assets"), exist_ok=True)
    os.makedirs(os.path.join(d, "out"), exist_ok=True)
    os.makedirs(fd, exist_ok=True)
    shutil.copy(os.path.join(ENGINE, "cards", "index.html"), d)
    shutil.copy(os.path.join(ENGINE, "cards", "fonts.css"), fd)
    for f in os.listdir(FONTS):
        if f.endswith(".ttf"):
            shutil.copy(os.path.join(FONTS, f), fd)
    return d


def _fallback_card(p, key, card, photo, out):
    """Plain chapter card made with PIL (used only when a headless browser is not available)."""
    W, H, FPS, N = 1920, 1080, 30, 135
    im = ImageOps.grayscale(Image.open(photo).convert("RGB")); im = ImageOps.autocontrast(im, cutoff=1).convert("RGB")
    big = ImageFont.truetype(os.path.join(FONTS, "IBMPlexSansCondensed-Bold.ttf"), 150)
    mono = ImageFont.truetype(os.path.join(FONTS, "IBMPlexMono-Regular.ttf"), 30)
    pr = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    for f in range(N):
        u = f / N; z = 1 + 0.06 * u
        w, h = im.size; s = max(W / w, H / h) * z
        fr = im.resize((int(w * s), int(h * s)), Image.BILINEAR)
        x, y = (fr.width - W) // 2, (fr.height - H) // 2
        fr = ImageEnhance.Brightness(fr.crop((x, y, x + W, y + H))).enhance(0.55)
        d = ImageDraw.Draw(fr)
        a = min(1, u * 4)
        c = int(255 * a)
        d.text((110, 760), card["name"], font=big, fill=(c, c, c))
        d.text((114, 930), f"{card['county']}  ·  {p['state'].upper()}", font=mono, fill=(int(190 * a),) * 3)
        pr.stdin.write(fr.tobytes())
    pr.stdin.close()
    if pr.wait():
        raise RuntimeError("ffmpeg failed while making a fallback chapter card")


def render_cards(p, progress, stop):
    d = _cards_dir(p)
    cards = json.load(open(P.path(p, "cards.json")))
    shutil.copy(P.path(p, "cards.json"), os.path.join(d, "cards.json"))
    up = P.path(p, "photos_up")
    use_browser = True
    keys = list(cards)
    for t, key in zip(p["towns"], keys):
        out = os.path.join(d, "out", key + ".mp4")
        if os.path.exists(out):
            continue
        if stop is not None and stop.is_set():
            raise Stopped()
        src = os.path.join(up, t["folder"], t["photos"][0]["code"] + ".jpg")
        im = Image.open(src).convert("RGB"); im.thumbnail((2400, 2400)); im.save(os.path.join(d, "assets", key + ".jpg"), quality=92)
        progress(f"Chapter card: {t['name']}")
        if use_browser:
            try:
                _run([sys.executable, os.path.join(ENGINE, "render_cards.py"), d, key, out], d, {}, progress, stop, tag="card ")
                continue
            except Stopped:
                raise
            except Exception as e:
                progress("Browser card renderer not available, using plain cards instead. "
                         "(On your Mac run:  playwright install chromium  to get the full animated cards.)  " + str(e).splitlines()[0][:120])
                use_browser = False
        _fallback_card(p, key, cards[key], src, out)


# ---------------------------------------------------------------- the rest
def render_intro(p, progress, stop):
    clip = P.path(p, "out", "clips", "intro.mp4")
    if os.path.exists(clip) and os.path.exists(P.path(p, "intro", "a.wav")):
        return
    d = P.path(p, "intro"); shutil.rmtree(os.path.join(d, "fr"), ignore_errors=True); os.makedirs(os.path.join(d, "fr"), exist_ok=True)
    shutil.copy(P.path(p, "intro.json"), os.path.join(d, "intro.json"))
    progress("Intro: photo stack…")
    _run(_py("intro_build.py"), d, {"proj": P.path(p)}, progress, stop, tag="intro ")
    _run(_py("intro_audio.py"), d, {"proj": P.path(p)}, progress, stop, tag="intro audio ")
    os.makedirs(os.path.dirname(clip), exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "30", "-i", os.path.join(d, "fr", "%04d.jpg"), "-c:v", "libx264", "-crf", "19",
                    "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an", clip], check=True)
    shutil.rmtree(os.path.join(d, "fr"), ignore_errors=True)


def render_sections(p, progress, stop):
    root = P.path(p)
    n = len(p["towns"])
    todo = [i for i in range(n + 2) if not os.path.exists(P.path(p, "out", "clips", f"sec{i}.mp4"))]
    if not os.path.exists(P.path(p, "out", "voice.wav")):
        progress("Preparing the voice track and timeline…")
        _run(_py("vms_build.py") + ["99999"], root, {"proj": root}, progress, stop, tag="timeline ")
    if not todo:
        return
    # two worker processes, alternating sections so the long ones are spread out
    ws = max(1, min(2, os.cpu_count() or 1))
    groups = [todo[k::ws] for k in range(ws)]
    errs, threads = [], []

    def work(g):
        try:
            _run(_py("vms_build.py") + [str(x) for x in g], root, {"proj": root}, progress, stop, tag=f"sections {g}: ")
        except Exception as e:
            errs.append(e)
    for g in groups:
        if g:
            th = threading.Thread(target=work, args=(g,)); th.start(); threads.append(th)
    for th in threads:
        th.join()
    if errs:
        if stop is not None and stop.is_set():
            raise Stopped()
        raise errs[0]


def make_thumbnail(p, path):
    """1280x720: the strongest first photo, darkened, with the number and what the video is about."""
    t = p["towns"][0]
    src = os.path.join(P.path(p, "photos_up"), t["folder"], t["photos"][0]["code"] + ".jpg")
    W, H = 1280, 720
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    s = max(W / im.width, H / im.height); im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    im = im.crop(((im.width - W) // 2, (im.height - H) // 2, (im.width - W) // 2 + W, (im.height - H) // 2 + H))
    im = ImageEnhance.Contrast(ImageOps.grayscale(im).convert("RGB")).enhance(1.25)
    im = ImageEnhance.Brightness(im).enhance(0.62)
    g = Image.new("L", (W, H), 0); gd = ImageDraw.Draw(g)
    for x in range(W):
        gd.line((x, 0, x, H), fill=int(210 * max(0, 1 - x / (W * 0.85))))
    im = Image.composite(Image.new("RGB", (W, H), (8, 8, 10)), im, g)
    d = ImageDraw.Draw(im)
    anton = lambda sz: ImageFont.truetype(os.path.join(FONTS, "Anton-Regular.ttf"), sz)
    n = str(len(p["towns"]))
    d.text((60, 60), n, font=anton(380), fill=(230, 40, 40))
    nw = d.textlength(n, font=anton(380))
    d.text((60 + nw + 30, 120), "GHOST TOWNS", font=anton(125), fill=(245, 243, 236))
    d.text((60 + nw + 30, 262), "OF " + p["state"].upper(), font=anton(125), fill=(245, 243, 236))
    d.rectangle((64, 560, 64 + 560, 566), fill=(230, 40, 40))
    d.text((64, 585), "THE AMERICA THAT DISAPPEARED", font=ImageFont.truetype(os.path.join(FONTS, "IBMPlexMono-SemiBold.ttf"), 34), fill=(190, 194, 200))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, quality=92)


def write_description(p, name):
    fin = P.path(p, "final")
    chapters = open(os.path.join(fin, f"{name}_chapters.txt")).read().strip()
    seen, credits = set(), []
    for t in p["towns"]:
        for ph in t["photos"]:
            if ph.get("name"):
                line = ph["name"] + (f" ({ph['source']})" if ph.get("source") else "")
                if line not in seen:
                    seen.add(line); credits.append(line)
    txt = [p.get("description_intro", "").strip(), "", "CHAPTERS", chapters, "", "PHOTO CREDITS", "; ".join(credits) or "(none listed)", "",
           "Tags: " + ", ".join(p.get("tags", []))]
    open(os.path.join(fin, f"{name}_description.txt"), "w", encoding="utf-8").write("\n".join(txt) + "\n")


def render_all(p, progress=print, stop=None):
    """Plan -> intro -> cards -> sections -> audio -> mix -> thumbnail. Returns the final file paths."""
    name = p["id"]
    root = P.path(p)
    os.makedirs(P.path(p, "out", "clips"), exist_ok=True)
    progress("Planning the cues…")
    planner.write_files(p)
    if not os.path.exists(P.path(p, "out", "dust.mp4")):
        progress("Film dust loop…")
        _run(_py("filmfx.py") + [P.path(p, "out", "dust.mp4"), "8"], root, {"proj": root}, progress, stop, tag="dust ")
    render_intro(p, progress, stop)
    render_cards(p, progress, stop)
    render_sections(p, progress, stop)
    if not os.path.exists(P.path(p, "out", "music.wav")) or not os.path.exists(P.path(p, "out", "sfx.wav")):
        progress("Music and sound effects…")
        _run(_py("vms_audio.py"), root, {"proj": root}, progress, stop, tag="audio ")
    progress("Final mix…")
    _run(_py("vms_mix.py") + [name], root, {"proj": root}, progress, stop, tag="mix ")
    make_thumbnail(p, P.path(p, "final", f"{name}_thumbnail.jpg"))
    write_description(p, name)
    p["stage"]["render"] = "done"
    P.save(p)
    return {"video": f"final/{name}.mp4", "srt": f"final/{name}.srt", "chapters": f"final/{name}_chapters.txt",
            "thumbnail": f"final/{name}_thumbnail.jpg", "description": f"final/{name}_description.txt"}


def reset_render(p):
    """Throw away rendered pieces (after the script/photos change) but keep voice cache and prepared photos."""
    for sub in ("out", "cards", "intro", "final"):
        shutil.rmtree(P.path(p, sub), ignore_errors=True)
    p["stage"].pop("render", None)
    p.pop("result", None)
