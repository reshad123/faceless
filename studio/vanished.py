"""Vanished blueprint: build a "6 ghost towns of <state>" style video from a photo pack, review everything, then render.

Flow:  new project -> add photo pack (zip or folder) -> write script -> voice -> plan -> REVIEW -> approve -> render.
Everything runs as one background job at a time; the page polls /api/vanished/job.
"""
import os
import re
import threading
import time

from flask import Blueprint, abort, jsonify, request, send_file

from vanished import flow, photos as PH, planner, project as P, render as R, script as SC, voice as V

bp = Blueprint("vanished", __name__)

_job = {"running": False, "id": None, "step": "", "log": [], "error": None, "done": False, "started": 0.0}
_stop = threading.Event()
_lock = threading.Lock()


def _log(msg: str) -> None:
    _job["log"].append(msg)
    del _job["log"][:-200]


def _start(pid: str, step: str, fn):
    """Run fn(progress, stop) in a thread. One job at a time."""
    with _lock:
        if _job["running"]:
            return jsonify({"ok": False, "error": f"Busy: '{_job['step']}' is still running. Wait or press Stop."}), 409
        _stop.clear()
        _job.update(running=True, id=pid, step=step, log=[], error=None, done=False, started=time.time())

    def run():
        try:
            fn(_log, _stop)
            _job["done"] = True
            _log("Done.")
        except InterruptedError:
            _log("Stopped. Everything finished so far is saved.")
        except R.Stopped:
            _log("Stopped. Everything finished so far is saved; start again to resume.")
        except V.QuotaError as e:
            _job["error"] = str(e)
        except Exception as e:                       # shown to the person as is
            _job["error"] = f"{type(e).__name__}: {e}"
        finally:
            _job["running"] = False
    threading.Thread(target=run, daemon=True).start()
    return jsonify({"ok": True})


def _load(pid: str) -> dict:
    try:
        return P.load(pid)
    except Exception:
        abort(404)


def _summary(p: dict) -> dict:
    est = P.est_total_seconds(p) / 60 if all(t.get("sentences") for t in p["towns"]) and p["towns"] and p.get("hook") else None
    return {"id": p["id"], "state": p["state"], "title": p.get("title", ""), "title_options": p.get("title_options", []),
            "target_minutes": p.get("target_minutes", 15), "stage": p.get("stage", {}), "approved": p.get("approved", False),
            "voice": p["voice"], "pronounce": p.get("pronounce", {}), "audio": p.get("audio"), "est_minutes": est,
            "warnings": p.get("warnings", []), "result": p.get("result"), "min_minutes": flow.MIN_MINUTES}


# ------------------------------------------------------------------ projects
@bp.route("/api/vanished/projects")
def projects():
    return jsonify({"ok": True, "projects": P.list_projects(), "job": _public_job()})


@bp.route("/api/vanished/new", methods=["POST"])
def new():
    b = request.get_json(force=True) or {}
    try:
        p = P.new_project(str(b.get("state", "")), str(b.get("title", "")), float(b.get("target_minutes") or 15))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    return jsonify({"ok": True, "id": p["id"]})


def _public_job():
    return {k: _job[k] for k in ("running", "id", "step", "log", "error", "done", "started")}


@bp.route("/api/vanished/job")
def job():
    return jsonify({"ok": True, **_public_job()})


@bp.route("/api/vanished/stop", methods=["POST"])
def stop():
    _stop.set()
    return jsonify({"ok": True})


@bp.route("/api/vanished/<pid>/delete", methods=["POST"])
def delete(pid):
    if _job["running"] and _job["id"] == pid:
        return jsonify({"ok": False, "error": "Stop the running job first."}), 409
    _load(pid)
    P.delete(pid)
    return jsonify({"ok": True})


# ------------------------------------------------------------------ photo pack
@bp.route("/api/vanished/<pid>/upload", methods=["POST"])
def upload(pid):
    """The zip arrives as the raw request body (sent with a JSON content-type, which the local-only guard requires)."""
    p = _load(pid)
    size = request.content_length or 0
    if size > 4 * 1024 ** 3:
        return jsonify({"ok": False, "error": "That zip is over 4 GB."}), 413
    dest = P.path(p, "pack.zip")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        while True:
            chunk = request.stream.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    return _start(pid, "Reading photo pack", lambda pr, st: _import(pid, dest, pr))


@bp.route("/api/vanished/<pid>/folder", methods=["POST"])
def folder(pid):
    _load(pid)
    path = os.path.expanduser(str((request.get_json(force=True) or {}).get("path", "")).strip().strip('"'))
    if not os.path.exists(path):
        return jsonify({"ok": False, "error": "That path does not exist on the computer running the studio."}), 400
    return _start(pid, "Reading photo pack", lambda pr, st: _import(pid, path, pr))


def _import(pid, src, progress):
    p = P.load(pid)
    progress("Unpacking and preparing photos (upscaling to 2880 px wide)…")
    s = PH.import_pack(p, src)
    progress(f"Found {s['towns']} towns, {s['photos']} photos, {s['credited']} with credits.")
    if os.path.isfile(src):
        try:
            os.remove(src)
        except OSError:
            pass


# ------------------------------------------------------------------ steps
@bp.route("/api/vanished/<pid>/step", methods=["POST"])
def step(pid):
    b = request.get_json(force=True) or {}
    s = b.get("step")
    p = _load(pid)
    if s == "prepare":          # script -> voice -> plan, then stop for review
        steps = tuple(b.get("steps") or ("script", "voice", "plan"))
        return _start(pid, "Preparing (script, voice, cues)", lambda pr, st: flow.prepare(P.load(pid), pr, st, steps))
    if s == "redo":             # rewrite one chapter, re-voice only what changed, re-plan
        i = int(b.get("town", -1))
        if not 0 <= i < len(p["towns"]):
            return jsonify({"ok": False, "error": "Unknown chapter."}), 400

        def go(pr, st):
            q = P.load(pid)
            q["towns"][i]["sentences"] = []
            q["towns"][i]["shortfall"] = ""
            SC.write_town(q, i)
            P.save(q)
            flow.prepare(q, pr, st, ("voice", "plan"))
        return _start(pid, f"Rewriting {p['towns'][i]['name']}", go)
    if s == "render":
        if not p.get("approved"):
            return jsonify({"ok": False, "error": "Review and approve first."}), 400
        if not (p.get("stage", {}).get("plan") == "done" and p.get("stage", {}).get("voice") == "done"):
            return jsonify({"ok": False, "error": "Prepare the script, voice and cues first."}), 400

        def go(pr, st):
            q = P.load(pid)
            q["result"] = R.render_all(q, pr, st)
            P.save(q)
        return _start(pid, "Rendering video", go)
    return jsonify({"ok": False, "error": "Unknown step."}), 400


# ------------------------------------------------------------------ review data + edits
@bp.route("/api/vanished/<pid>")
def get(pid):
    p = _load(pid)
    out = _summary(p)
    out["towns"] = [{"name": t["name"], "folder": t["folder"], "prefix": t["prefix"], "photos": t["photos"], "notes": t.get("notes", ""),
                     "county": t.get("county", ""), "uncertain": t.get("uncertain", []), "shortfall": t.get("shortfall", ""),
                     "sources": t.get("sources", []), "has_script": bool(t.get("sentences"))} for t in p["towns"]]
    out["intro_photos"] = p.get("intro_photos", [])
    out["sections"] = []
    for i, s in enumerate(P.section_list(p)):
        sec = {"index": i, "kind": s["kind"], "title": s["title"], "sentences": s["sentences"], "audio": []}
        for j in range(len(s["sentences"])):
            sec["audio"].append(os.path.exists(P.path(p, "audio", f"s{i}_{j:02d}.wav")))
        out["sections"].append(sec)
    plan = P.path(p, "plan.json")
    if os.path.exists(plan):
        import json
        out["plan"] = json.load(open(plan))
    cj = P.path(p, "cards.json")
    if os.path.exists(cj):
        import json
        out["cards"] = json.load(open(cj))
    return jsonify({"ok": True, "project": out})


@bp.route("/api/vanished/<pid>/edit", methods=["POST"])
def edit(pid):
    if _job["running"] and _job["id"] == pid:
        return jsonify({"ok": False, "error": "A job is running on this project. Wait or press Stop."}), 409
    p = _load(pid)
    b = request.get_json(force=True) or {}
    op = b.get("op")
    changed_script = False
    try:
        if op == "title":
            p["title"] = str(b.get("title", "")).strip()[:120]
        elif op == "settings":
            if "target_minutes" in b:
                p["target_minutes"] = min(40.0, max(14.0, float(b["target_minutes"])))
            v = b.get("voice") or {}
            for k in ("engine", "voice", "style"):
                if k in v:
                    p["voice"][k] = str(v[k])[:400]
            if "chunk" in v:
                p["voice"]["chunk"] = max(0, min(12, int(v["chunk"])))
            if p["voice"].get("engine") not in ("gemini", "edge", "draft"):
                p["voice"]["engine"] = "gemini"
            changed_script = True
        elif op == "sentences":
            i = int(b["section"])
            secs = P.section_list(p)
            new = SC._sentences(b.get("sentences"))
            if not new:
                raise ValueError("A section needs at least one sentence.")
            if secs[i]["kind"] == "hook":
                p["hook"]["sentences"] = new
            elif secs[i]["kind"] == "outro":
                p["outro"]["sentences"] = new
            else:
                p["towns"][i - 1]["sentences"] = new
            changed_script = True
        elif op == "credit":
            code = str(b["code"])
            hit = False
            for t in list(p["towns"]) + [{"photos": p.get("intro_photos", [])}]:
                for ph in t["photos"]:
                    if ph["code"] == code:
                        ph["name"] = str(b.get("name", "")).strip()[:120]
                        ph["source"] = str(b.get("source", "")).strip()[:120]
                        hit = True
            if not hit:
                raise ValueError("Unknown photo.")
        elif op == "town":
            t = p["towns"][int(b["index"])]
            if "name" in b and str(b["name"]).strip():
                t["name"] = str(b["name"]).strip()[:60]
            if "notes" in b:
                t["notes"] = str(b["notes"]).strip()[:4000]
        elif op == "move_town":
            i, d = int(b["index"]), int(b["dir"])
            j = i + (1 if d > 0 else -1)
            if 0 <= i < len(p["towns"]) and 0 <= j < len(p["towns"]):
                p["towns"][i], p["towns"][j] = p["towns"][j], p["towns"][i]
                for k in ("hook", "outro"):
                    p[k] = {}
                p["stage"].pop("script", None)
                for t in p["towns"]:
                    t["sentences"] = []           # closers tease the next town, so chapters must be rewritten after a reorder
                p["stage"]["voice"] = "stale"
        elif op == "photo_remove":
            code = str(b["code"])
            for t in p["towns"]:
                if len(t["photos"]) > 1:
                    t["photos"] = [ph for ph in t["photos"] if ph["code"] != code]
            p["intro_photos"] = [ph for ph in p.get("intro_photos", []) if ph["code"] != code]
        elif op == "pronounce":
            tab = b.get("table") or {}
            p["pronounce"] = {str(k).strip(): str(v).strip() for k, v in tab.items() if str(k).strip() and str(v).strip()}
            changed_script = True
        elif op == "approve":
            if p.get("stage", {}).get("plan") != "done":
                raise ValueError("Prepare the script, voice and cues first.")
            p["approved"] = bool(b.get("approved", True))
        else:
            raise ValueError("Unknown edit.")
    except (KeyError, IndexError, ValueError, TypeError) as e:
        return jsonify({"ok": False, "error": f"Could not apply that edit: {e}"}), 400
    if changed_script or op in ("credit", "photo_remove", "town"):
        p["approved"] = False                      # anything changed since the last look must be approved again
        if op in ("sentences", "settings", "pronounce"):
            p["stage"]["voice"] = "stale"
        p["stage"]["plan"] = "stale"
        R.reset_render(p)
    P.save(p)
    return jsonify({"ok": True})


# ------------------------------------------------------------------ files
_OK = re.compile(r"^[A-Za-z0-9_. -]+$")


@bp.route("/api/vanished/<pid>/file/<kind>/<path:rel>")
def file(pid, kind, rel):
    p = _load(pid)
    if kind not in ("photo", "thumb", "audio", "final"):
        abort(404)
    parts = rel.split("/")
    if any(not _OK.match(x) or x in (".", "..") for x in parts):
        abort(404)
    if kind == "photo":
        f = P.path(p, "photos_up", *parts)
    elif kind == "audio":
        f = P.path(p, "audio", *parts)
    elif kind == "final":
        f = P.path(p, "final", *parts)
    else:                                          # small preview, made on first request
        src = P.path(p, "photos_up", *parts)
        f = P.path(p, "photos_thumb", *parts)
        if not os.path.exists(f) and os.path.exists(src):
            from PIL import Image
            os.makedirs(os.path.dirname(f), exist_ok=True)
            im = Image.open(src); im.thumbnail((520, 520)); im.save(f, quality=82)
    if not os.path.isfile(f):
        abort(404)
    return send_file(f, conditional=True)
