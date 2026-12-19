"""A Vanished-style project: one folder per video under output/vanished/<id>/.

project.json holds everything the review page shows and every step reads:
  state, title, target_minutes, towns[ {name, folder, prefix, photos[], facts{}, sentences[], card{}} ],
  hook{sentences[]}, outro{sentences[]}, voice{engine, voice, style, chunk}, pronounce{word: respelling}
Folders: photos_raw/ (as uploaded), photos_up/ (prepared), audio/ (one wav per sentence), out/ (render), final/ (result).
"""
import json
import os
import re
import time

import config

ROOT = os.path.abspath(os.path.join(getattr(config, "OUTPUT_DIR", "output"), "vanished"))

DEFAULT_VOICE = {"engine": "gemini", "voice": "Charon",
                 "style": "Read this as a calm, measured documentary narrator. Warm, steady, unhurried, with natural pauses",
                 "chunk": 0}          # sentences per voice request; 0 = a whole section in one request
TAGLINE = "THE AMERICA THAT DISAPPEARED"


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "project"


def dir_of(pid: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", pid or ""):
        raise ValueError("bad project id")
    return os.path.join(ROOT, pid)


def _prefix(i: int) -> str:
    """Photo-code prefix for the i-th town: A, B, ... Z, AA ... (letters only: cues.path strips digits)."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def new_project(state_name: str, title: str = "", target_minutes: float = 15.0) -> dict:
    state_name = (state_name or "").strip()
    if not state_name:
        raise ValueError("Type the US state (or place) the towns are in.")
    base = slugify(f"ghost-towns-{state_name}")
    pid, n = base, 2
    while os.path.exists(dir_of(pid)):
        pid = f"{base}-{n}"; n += 1
    p = {
        "id": pid, "state": state_name, "title": title or "",
        "target_minutes": float(target_minutes), "created": int(time.time()),
        "tagline": TAGLINE, "towns": [], "hook": {}, "outro": {},
        "voice": dict(DEFAULT_VOICE), "pronounce": {}, "stage": {},
    }
    os.makedirs(dir_of(pid), exist_ok=True)
    save(p)
    return p


def path(p: dict, *parts: str) -> str:
    return os.path.join(dir_of(p["id"]), *parts)


def save(p: dict) -> None:
    d = dir_of(p["id"])
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "project.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=1, ensure_ascii=False)
    os.replace(tmp, os.path.join(d, "project.json"))


def load(pid: str) -> dict:
    with open(os.path.join(dir_of(pid), "project.json"), encoding="utf-8") as f:
        p = json.load(f)
    p.setdefault("stage", {}); p.setdefault("pronounce", {}); p.setdefault("voice", dict(DEFAULT_VOICE))
    return p


def list_projects() -> list:
    out = []
    if not os.path.isdir(ROOT):
        return out
    for pid in sorted(os.listdir(ROOT)):
        try:
            p = load(pid)
        except Exception:
            continue
        out.append({"id": p["id"], "state": p["state"], "title": p.get("title", ""), "created": p.get("created", 0),
                    "towns": len(p.get("towns", [])), "stage": p.get("stage", {})})
    out.sort(key=lambda x: -x["created"])
    return out


def delete(pid: str) -> None:
    import shutil
    shutil.rmtree(dir_of(pid), ignore_errors=True)


def section_list(p: dict) -> list:
    """The sections in video order: hook, each town, outro. Each is {kind, title, sentences[{t,pause,...}]}."""
    secs = [{"kind": "hook", "title": "HOOK", "sentences": (p.get("hook") or {}).get("sentences", [])}]
    for t in p["towns"]:
        secs.append({"kind": "town", "title": t["name"].upper(), "sentences": t.get("sentences", []), "town": t})
    secs.append({"kind": "outro", "title": "OUTRO", "sentences": (p.get("outro") or {}).get("sentences", [])})
    return secs


# Words per second of calm narration, used only for the rough length estimates before any audio exists.
WPS = 2.45

def est_seconds(sentences: list) -> float:
    return sum(len(s["t"].split()) / WPS + float(s.get("pause", 0.6)) for s in sentences)

def est_total_seconds(p: dict) -> float:
    n = len(p["towns"])
    return sum(est_seconds(s["sentences"]) for s in section_list(p)) + 9.0 + 4.5 * n + 0.5 * (n + 1)
