"""Finding pictures for each town (Wikimedia Commons, credit filled in automatically) and suggesting which picture goes with which line."""
import os
import tempfile
import threading

from vanished import commons
from vanished import photos as PH
from vanished import project as P


def _relevant(town: str, c: dict) -> bool:
    return town.lower() in (c["title"] + " " + c["caption"]).lower()


def search_town(p: dict, i: int, query: str | None = None) -> list:
    """Candidates for the picker (not yet added). Marks ones already in the project."""
    t = p["towns"][i]
    queries = [query] if query else [f"{t['name']} {p['state']}", f"{t['name']} {p['state']} ghost town"]
    seen, out = set(), []
    for q in queries:
        for c in commons.search(q):
            if c["title"] not in seen:
                seen.add(c["title"]); out.append(c)
    have = {ph.get("commons") for t2 in p["towns"] for ph in t2["photos"]}
    for c in out:
        c["added"] = c["title"] in have
        c["relevant"] = _relevant(t["name"], c) if not query else True
    out.sort(key=lambda c: (not c["relevant"], c["added"]))
    return out


def add_candidate(p: dict, i: int, c: dict) -> dict:
    data = commons.fetch_bytes(c["title"])
    with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as f:
        f.write(data); tmp = f.name
    try:
        ph = PH.add_photo(p, i, tmp, c["author"], c["source"], c["caption"])
    finally:
        os.unlink(tmp)
    ph["commons"] = c["title"]; ph["page"] = c.get("page", "")
    return ph


def auto_find(p: dict, progress=print, stop: threading.Event | None = None, per_town: int = 10, only: int | None = None) -> None:
    """For every town with fewer than `per_town` pictures, add the best relevant free pictures from Commons."""
    for i, t in enumerate(p["towns"]):
        if only is not None and i != only:
            continue
        if len(t["photos"]) >= per_town:
            continue
        if stop is not None and stop.is_set():
            raise InterruptedError("Stopped")
        progress(f"Searching Wikimedia Commons for {t['name']}…")
        try:
            cands = [c for c in search_town(p, i) if not c["added"]]
        except Exception as e:
            progress(f"  could not search for {t['name']}: {str(e)[:120]}")
            continue
        picked = [c for c in cands if c["relevant"]][: per_town - len(t["photos"])]
        added = 0
        for c in picked:
            if stop is not None and stop.is_set():
                raise InterruptedError("Stopped")
            try:
                add_candidate(p, i, c); added += 1
            except Exception as e:
                progress(f"  skipped one picture: {str(e)[:100]}")
        P.save(p)
        progress(f"  {t['name']}: added {added} pictures" + ("" if added else " (none found: add your own on the review page)"))


def suggest_assignments(p: dict, progress=print, stop: threading.Event | None = None, ask=None) -> None:
    """Which picture should be on screen at which line. One Gemini call per town (cheap); falls back to simple rotation."""
    from agents.json_utils import extract_json
    if ask is None:
        from agents.gemini_client import generate
        ask = generate
    for i, t in enumerate(p["towns"]):
        if stop is not None and stop.is_set():
            raise InterruptedError("Stopped")
        sents, photos = t.get("sentences") or [], t["photos"]
        if not sents or not photos:
            continue
        keep = {int(k): v for k, v in (t.get("assign_user") or {}).items()}
        progress(f"Matching pictures to lines: {t['name']}…")
        listing = "\n".join(f"{j}: {s['t']}" for j, s in enumerate(sents))
        pics = "\n".join(f"{ph['code']}: {ph.get('caption') or '(no description)'}" for ph in photos)
        prompt = f"""You are the picture editor of a documentary about {t['name']}, {p['state']}.
Match pictures to the narration lines. LINES (index: text):
{listing}

PICTURES (code: description):
{pics}

Rules: choose the picture that best illustrates what the line says (people, buildings, mine, church, graveyard, ruins, landscape...). Start a new picture
about every 3-5 lines; give null for lines that should keep the previous picture. Line 0 must have a picture. Use each picture at most twice. Never invent codes.
Return ONLY JSON: {{"assign": {{"0": "A3", "2": "A1", "5": "A4"}}}}"""
        assign = {}
        try:
            raw = extract_json(ask(prompt), f"Pictures {t['name']}").get("assign") or {}
            codes = {ph["code"] for ph in photos}
            for k, v in raw.items():
                if str(k).isdigit() and int(k) < len(sents) and v in codes:
                    assign[int(k)] = v
        except Exception as e:
            progress(f"  automatic matching failed for {t['name']} ({str(e)[:80]}): using a simple rotation")
        if 0 not in assign:
            assign[0] = photos[0]["code"]
        assign.update(keep)
        t["assign"] = {str(k): v for k, v in sorted(assign.items())}
        P.save(p)
