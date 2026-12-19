"""Photo packs: a zip (or folder) with one folder per town, plus credits.

Accepted layout:
    Bannack/1.jpg 2.jpg ...      one folder per town (any name; shown as the town name)
    Garnet/...
    Intro/...                    optional extra photos for the hook and the intro pile
    credits.txt                  anywhere (root or inside a town folder). One photo per line:
                                   1.jpg | Mark Holloway | Wikimedia Commons
                                   Bannack2.jpg - Scott Akerman - Wikimedia Commons
                                   3.jpg: Montana Historical Society        (no source = name only)
A photo with no credit line gets no SOURCE box. A .csv with the same columns works too.
"""
import csv
import io
import os
import re
import shutil
import zipfile

from PIL import Image, ImageOps

import config
from vanished import project as P

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
CRED_EXT = {".txt", ".csv", ".md"}
MAX_ZIP_MB = 4000


def _natural(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def _safe_extract(zpath: str, dest: str) -> None:
    root = os.path.abspath(dest)
    with zipfile.ZipFile(zpath) as z:
        total = sum(i.file_size for i in z.infolist())
        if total > MAX_ZIP_MB * 1024 * 1024:
            raise ValueError("That zip is too large to unpack.")
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("__MACOSX/") or "/." in "/" + name or name.endswith("/"):
                continue
            target = os.path.abspath(os.path.join(dest, name))
            if not target.startswith(root + os.sep):
                continue        # zip-slip
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def parse_credits(text: str) -> dict:
    """filename-stem (lower) -> {name, source|None}"""
    out = {}
    rows = []
    if "," in text and text.lstrip().lower().startswith(("file", "photo", "image", "filename")):
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text))][1:]
    else:
        for line in text.splitlines():
            line = line.strip().lstrip("-*• ").strip()
            if not line or line.startswith("#"):
                continue
            m = re.match(r"^(\S+?\.(?:jpe?g|png|webp|bmp|tiff?))\s*(?:[|;\t:]|\s-\s|\s–\s|\s—\s)\s*(.+)$", line, re.I)
            if not m:
                m = re.match(r"^(\S+?)\s*(?:[|;\t]|\s-\s|\s–\s|\s—\s)\s*(.+)$", line)
            if not m:
                continue
            rest = re.split(r"\s*[|;\t]\s*|\s[-–—]\s", m.group(2).strip(), maxsplit=1)
            rows.append([m.group(1)] + [r.strip() for r in rest])
    for r in rows:
        if len(r) < 2 or not r[0] or not r[1]:
            continue
        stem = os.path.splitext(os.path.basename(r[0]))[0].lower()
        src = r[2] if len(r) > 2 and r[2] else None
        out[stem] = {"name": r[1], "source": src}
    return out


def import_pack(p: dict, source_path: str) -> dict:
    """Unpack a zip / copy a folder into photos_raw/, find towns and credits, prepare photos_up/. Returns a summary."""
    raw = P.path(p, "photos_raw")
    shutil.rmtree(raw, ignore_errors=True)
    os.makedirs(raw)
    if os.path.isdir(source_path):
        shutil.copytree(source_path, raw, dirs_exist_ok=True)
    else:
        _safe_extract(source_path, raw)
    # if everything sits in one wrapper folder, step into it
    while True:
        entries = [e for e in os.listdir(raw) if not e.startswith(".")]
        if len(entries) == 1 and os.path.isdir(os.path.join(raw, entries[0])):
            inner = os.path.join(raw, entries[0])
            for e in os.listdir(inner):
                shutil.move(os.path.join(inner, e), os.path.join(raw, e))
            os.rmdir(inner)
        else:
            break

    credits_all = {}
    folders = {}
    loose = []
    for dirpath, _, files in os.walk(raw):
        rel = os.path.relpath(dirpath, raw)
        top = None if rel == "." else rel.split(os.sep)[0]
        for fn in sorted(files, key=_natural):
            ext = os.path.splitext(fn)[1].lower()
            full = os.path.join(dirpath, fn)
            if ext in IMG_EXT:
                (folders.setdefault(top, []) if top else loose).append(full)
            elif ext in CRED_EXT:
                try:
                    txt = open(full, encoding="utf-8-sig", errors="replace").read()
                except OSError:
                    continue
                for k, v in parse_credits(txt).items():
                    credits_all.setdefault((top or "", k), v)
    if loose:
        folders.setdefault("Intro", []).extend(loose)
    if not folders:
        raise ValueError("No photos found in that pack. Put the photos in one folder per town.")

    up = P.path(p, "photos_up")
    shutil.rmtree(up, ignore_errors=True)
    old = {t["folder"]: t for t in p.get("towns", [])}
    towns, intro = [], []
    names = sorted(folders, key=_natural)
    for fname in names:
        pre = "X" if fname.lower() == "intro" else P._prefix(len(towns))
        photos = []
        for k, full in enumerate(folders[fname], 1):
            code = f"{pre}{k}"
            dst = os.path.join(up, fname, f"{code}.jpg")
            _prepare(full, dst)
            stem = os.path.splitext(os.path.basename(full))[0].lower()
            cred = credits_all.get((fname, stem)) or credits_all.get(("", stem))
            photos.append({"code": code, "file": os.path.basename(full), "name": (cred or {}).get("name", ""),
                           "source": (cred or {}).get("source") or ""})
        if fname.lower() == "intro":
            intro = photos
            continue
        t = old.get(fname, {})
        towns.append({"name": t.get("name") or re.sub(r"[_-]+", " ", fname).strip().title(),
                      "folder": fname, "prefix": pre, "photos": photos,
                      **{k: v for k, v in t.items() if k in ("facts", "sentences", "card")}})
    if not towns:
        raise ValueError("Only an 'Intro' folder was found. Add one folder per town.")
    p["towns"] = towns
    p["intro_photos"] = intro
    p["stage"] = {k: v for k, v in p.get("stage", {}).items() if k not in ("photos",)}
    p["stage"]["photos"] = "done"
    P.save(p)
    return {"towns": len(towns), "photos": sum(len(t["photos"]) for t in towns) + len(intro),
            "credited": sum(1 for t in towns for ph in t["photos"] if ph["name"])}


def _prepare(src: str, dst: str, min_w: int = 2880) -> None:
    """Orient, flatten to RGB and upscale to at least 2880 px wide (the Ken Burns canvas). Lanczos; Real-ESRGAN not required."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    im = Image.open(src)
    if im.mode in ("I;16", "I", "F"):
        im = im.point(lambda v: v / 256).convert("L")
    im = ImageOps.exif_transpose(im).convert("RGB")
    w, h = im.size
    if w < min_w:
        s = min_w / w
        im = im.resize((min_w, round(h * s)), Image.LANCZOS)
    im.save(dst, quality=94)


def codes_of(p: dict) -> dict:
    """code -> 'Folder/code.jpg' for every photo (towns + intro)."""
    out = {}
    for t in p["towns"]:
        for ph in t["photos"]:
            out[ph["code"]] = f"{t['folder']}/{ph['code']}.jpg"
    for ph in p.get("intro_photos", []):
        out[ph["code"]] = f"Intro/{ph['code']}.jpg"
    return out


def credit_map(p: dict) -> dict:
    out = {}
    for t in list(p["towns"]) + [{"photos": p.get("intro_photos", [])}]:
        for ph in t["photos"]:
            if ph.get("name"):
                out[ph["code"]] = (ph["name"], ph.get("source") or None)
    return out


def add_photo(p: dict, town_index: int, src_path: str, name: str = "", source: str = "", caption: str = "") -> dict:
    """Add one picture to a town (from a file on disk). Returns the photo record. Code = town letter + next free number."""
    t = p["towns"][town_index]
    nums = [int(re.sub(r"\D", "", ph["code"]) or 0) for ph in t["photos"]]
    code = f"{t['prefix']}{max(nums + [0]) + 1}"
    dst = os.path.join(P.path(p, "photos_up"), t["folder"], f"{code}.jpg")
    _prepare(src_path, dst)
    ph = {"code": code, "file": os.path.basename(src_path), "name": (name or "").strip()[:120], "source": (source or "").strip()[:120],
          "caption": (caption or "").strip()[:200]}
    t["photos"].append(ph)
    return ph
