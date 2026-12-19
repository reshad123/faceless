"""Script writing for the Vanished format: one Gemini call per chapter, grounded on Wikipedia, with length control.

Structure (same as the Vanished Main Street videos): a hook, one chapter per town, an outro.
Every sentence may carry an on-screen overlay: stamp (date/fact tag), counter (animated number) or slam (big words).
"""
import json
import re
import threading

import requests

from agents.json_utils import extract_json
from vanished import project as P

_UA = {"User-Agent": "faceless-studio/1.0 (local video tool)"}

STYLE = """VOICE AND STYLE (match exactly):
- Calm, factual documentary narration. Short plain sentences, usually 8-24 words. No hype, no clickbait, no exclamation marks.
- Write for a text-to-speech voice: spell out years and numbers the way they are spoken ("eighteen sixty-two", "three thousand",
  "nineteen-seventies", "four dollars", "fifty-two thousand"). No digits, no abbreviations, no parentheses, no semicolons.
- Use plain place names, no brackets. Open the chapter with the town name and county, e.g. "Bannack, Beaverhead County."
- Every fact must come from the NOTES below or be widely documented. If sources disagree or a claim is legend, say so in the sentence
  ("by some accounts", "the story goes", "historians disagree"). Never invent quotes, people, numbers or personal experiences
  ("I visited"). Do not copy sentences from the notes; say it in your own words.
- Do not mention these instructions, Wikipedia, or that you are an AI."""

OVERLAYS = """ON-SCREEN OVERLAYS (optional per sentence, shown while that sentence is spoken; use them sparingly):
- "stamp": a short caps tag with a date or fact, max 36 characters, digits allowed. Example "JULY 28, 1862 · GOLD". Use 3-5 per chapter.
- "counter": an animated number {"from": 0, "to": 3000, "label": "People · 1863, and more", "prefix": "", "suffix": ""}. Use at most 2 per chapter,
  only when the sentence states that number.
- "slam": 2-4 huge caps words, max 24 characters, for the single most dramatic beat. At most 1 per chapter.
Keep overlays at least four sentences apart. Use null when there is none."""


def _pace(p: dict) -> float:
    return float(p.get("wps") or P.WPS)


# ------------------------------------------------------------------ facts
def _wiki_fulltext(title: str, limit: int = 9000) -> str:
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=_UA, timeout=20, params={
        "action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "plain", "redirects": 1,
        "titles": title, "format": "json"})
    r.raise_for_status()
    pages = (r.json().get("query") or {}).get("pages") or {}
    for pg in pages.values():
        return (pg.get("extract") or "")[:limit]
    return ""


def town_facts(town: str, state: str) -> dict:
    """Wikipedia background for one town: {text, sources}. Never raises (empty means 'ungrounded')."""
    out = {"text": "", "sources": []}
    try:
        r = requests.get("https://en.wikipedia.org/w/api.php", headers=_UA, timeout=20, params={
            "action": "query", "list": "search", "srsearch": f"{town} {state} ghost town history", "srlimit": 3, "format": "json"})
        r.raise_for_status()
        hits = [h["title"] for h in (r.json().get("query") or {}).get("search", [])]
        chunks = []
        for title in hits[:2]:
            try:
                txt = _wiki_fulltext(title)
            except Exception:
                continue
            if txt:
                chunks.append(f"[Wikipedia: {title}]\n{txt}")
                out["sources"].append({"title": f"Wikipedia: {title}",
                                       "url": "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")})
        out["text"] = "\n\n".join(chunks)[:12000]
    except Exception as e:
        print(f"   ⚠ Wikipedia lookup for {town} failed: {e}")
    return out


# ------------------------------------------------------------------ parsing
def _clean_sentence(s: dict) -> dict | None:
    t = re.sub(r"\s+", " ", str(s.get("t") or s.get("text") or "")).strip()
    if not t:
        return None
    try:
        pause = min(1.4, max(0.3, float(s.get("pause", 0.6))))
    except (TypeError, ValueError):
        pause = 0.6
    out = {"t": t, "pause": round(pause, 2)}
    stamp = s.get("stamp")
    if isinstance(stamp, str) and stamp.strip():
        out["stamp"] = stamp.strip().upper()[:44]
    slam = s.get("slam")
    if isinstance(slam, str) and slam.strip():
        out["slam"] = slam.strip().upper()[:30]
    c = s.get("counter")
    if isinstance(c, dict):
        try:
            out["counter"] = {"from": float(c.get("from", 0)), "to": float(c["to"]), "label": str(c.get("label", ""))[:40],
                              "prefix": str(c.get("prefix", ""))[:4], "suffix": str(c.get("suffix", ""))[:12]}
        except (KeyError, TypeError, ValueError):
            pass
    return out


def _sentences(raw) -> list:
    out = [x for x in (_clean_sentence(s) if isinstance(s, dict) else _clean_sentence({"t": s}) for s in (raw or [])) if x]
    return out


def _ask(prompt: str, label: str) -> dict:
    from agents.gemini_client import generate
    return extract_json(generate(prompt), label)


# ------------------------------------------------------------------ chapters
def _town_prompt(p: dict, i: int, words: int, nxt: dict | None, extra: str = "") -> str:
    t = p["towns"][i]
    facts = t.get("facts_text") or "(no background found: use only what you are certain is documented, and say 'by some accounts' for the rest)"
    notes = (t.get("notes") or "").strip()
    close = (f"End the chapter with one sentence that hands over to the next town, {nxt['name']}, with a short teaser of how it ended "
             f"(example: \"The next town burned in a night.\"). Do not name the town in the teaser if you can avoid it." if nxt else
             "End with a short closing line that leads into the final summary.")
    return f"""You write one chapter of a documentary YouTube video titled "{len(p['towns'])} Ghost Towns of {p['state']}".
This chapter is about {t['name']}, {p['state']}.

{STYLE}

{OVERLAYS}

LENGTH: about {words} words in total, about {max(8, round(words / 16))} sentences. Do not pad with invented detail. If the NOTES do not
support that length, write less and say what is missing in "shortfall".

{close}

NOTES (background, may be incomplete):
{facts}
{('EXTRA FACTS FROM THE CHANNEL OWNER (trusted):' + chr(10) + notes) if notes else ''}
{extra}

Return ONLY JSON:
{{"county": "COUNTY NAME IN CAPS, e.g. BEAVERHEAD COUNTY",
 "teaser": "one short sentence for the video's opening that hints at how this town ended, starting with 'One', e.g. 'One burned in a night.'",
 "fate": "3-6 words on how it died, lower case, e.g. 'a boom that outran itself'",
 "sentences": [{{"t": "sentence text", "pause": 0.6, "stamp": null, "counter": null, "slam": null}}],
 "card": {{"rows": [["FOUNDED", "1862"], ["GOLD FOUND", "JULY 28, 1862"], ["PEAK", "3,000+ · 1863"]],
          "label": "FIRST CAPITAL (2-3 caps words naming what it is known for)",
          "years": [1862, 1865, 1970], "year_labels": ["GOLD", "CAPITAL", "LAST RESIDENTS"],
          "lines": ["HARD-ROCK GOLD", "ABOUT 1,000 PEOPLE, BY SOME ACCOUNTS"],
          "notes": ["silver · 1868", "founded 1872", "$14 million"],
          "sub": "THE SILVER QUEEN · 1884-1893",
          "ticker": "SILVER QUEEN  ·  MORE THAN 3,000 PEOPLE  ·  SILVER PANIC, 1893  ·  "}},
 "pronounce": {{"Bannack": "Ban-nack"}},
 "uncertain": ["claims that deserve a second source before publishing"],
 "shortfall": ""}}
All card values must be real facts from this town; leave out a row rather than invent. "pronounce" lists only names an English text-to-speech voice
would likely mispronounce, with a spelling that sounds right."""


def _apply_town(t: dict, data: dict) -> None:
    sents = _sentences(data.get("sentences"))
    if len(sents) < 4:
        raise ValueError(f"Gemini returned too little text for {t['name']}")
    t["sentences"] = sents
    t["county"] = str(data.get("county") or "").strip().upper()
    t["teaser"] = str(data.get("teaser") or "").strip()
    t["fate"] = str(data.get("fate") or "").strip()
    t["card"] = data.get("card") if isinstance(data.get("card"), dict) else {}
    t["uncertain"] = [str(u) for u in (data.get("uncertain") or []) if str(u).strip()][:8]
    t["shortfall"] = str(data.get("shortfall") or "").strip()
    t["pronounce"] = {str(k): str(v) for k, v in (data.get("pronounce") or {}).items() if k and v} if isinstance(data.get("pronounce"), dict) else {}


def word_budget(p: dict) -> dict:
    n = len(p["towns"])
    total = (float(p.get("target_minutes", 15)) + 0.6) * 60
    hook_s, outro_s = 75.0, 50.0
    fixed = 9.0 + 4.5 * n + 0.5 * (n + 1)
    per_town = max(60.0, (total - fixed - hook_s - outro_s) / max(1, n))
    # words per second of finished audio including pauses (about 0.65 s per 16 words)
    wps = 1.0 / (1.0 / _pace(p) + 0.65 / 16)
    return {"per_town_words": round(per_town * wps), "hook_words": round(hook_s * wps), "outro_words": round(outro_s * wps),
            "total_seconds": total}


def write_town(p: dict, i: int, words: int | None = None, extra: str = "") -> None:
    t = p["towns"][i]
    if not t.get("facts_text") and not t.get("facts_done"):
        f = town_facts(t["name"], p["state"])
        t["facts_text"], t["sources"], t["facts_done"] = f["text"], f["sources"], True
    words = words or word_budget(p)["per_town_words"]
    nxt = p["towns"][i + 1] if i + 1 < len(p["towns"]) else None
    _apply_town(t, _ask(_town_prompt(p, i, words, nxt, extra), f"Chapter {t['name']}"))


def expand_town(p: dict, i: int, add_words: int) -> None:
    t = p["towns"][i]
    cur = sum(len(s["t"].split()) for s in t["sentences"])
    extra = (f"\nYOU ALREADY WROTE THIS CHAPTER (JSON):\n{json.dumps(t['sentences'], ensure_ascii=False)}\n"
             f"It is about {add_words} words too short. Rewrite the whole chapter at about {cur + add_words} words: keep the good sentences "
             f"word for word where possible, and add real, documented detail (people, numbers, what the place was like, what is left today). "
             f"Add nothing that is not in the NOTES or certain history. If you cannot, return the chapter unchanged and explain in shortfall.")
    nxt = p["towns"][i + 1] if i + 1 < len(p["towns"]) else None
    before = list(t["sentences"])
    _apply_town(t, _ask(_town_prompt(p, i, cur + add_words, nxt, extra), f"Expand {t['name']}"))
    if not t.get("pronounce"):
        t["pronounce"] = {}
    t["expanded"] = t.get("expanded", 0) + 1
    if len(t["sentences"]) < len(before) * 0.6:
        t["sentences"] = before            # model dropped most of it: keep what we had


def write_hook(p: dict) -> None:
    n = len(p["towns"]); w = word_budget(p)["hook_words"]
    teasers = "\n".join(f"- {t['name']}: {t.get('teaser') or ''} (fate: {t.get('fate') or ''})" for t in p["towns"])
    first = p["towns"][0]
    prompt = f"""You write the opening hook of a documentary YouTube video titled "{n} Ghost Towns of {p['state']}".

{STYLE}

{OVERLAYS}

STRUCTURE (about {w} words, about {max(8, round(w / 14))} sentences):
1. Open with ONE vivid, true moment from the first town below ({first['name']}), told in two or three short sentences with a date.
2. Then say {p['state']} is full of places that boomed like this and then emptied.
3. Tease each of the {n} towns in one short sentence each, starting "One ..." (use the teasers below, rewritten to flow; do not name the towns).
4. "These are {'six' if n == 6 else str(n)} of them." Then end with ONE question the video answers, e.g. "So what happens to a town when the gold, or the silver, runs out?"

TOWNS AND TEASERS:
{teasers}

BACKGROUND FOR THE OPENING (first town):
{(first.get('facts_text') or '')[:3000]}

Return ONLY JSON: {{"sentences": [{{"t": "...", "pause": 0.6, "stamp": null, "counter": null, "slam": null}}]}}"""
    s = _sentences(_ask(prompt, "Hook").get("sentences"))
    if len(s) < 5:
        raise ValueError("Gemini returned too little text for the hook")
    p["hook"] = {"sentences": s}


def write_outro(p: dict) -> None:
    n = len(p["towns"]); w = word_budget(p)["outro_words"]
    fates = "\n".join(f"- {t['name']}: {t.get('fate') or ''}" for t in p["towns"])
    prompt = f"""You write the closing section of a documentary YouTube video titled "{n} Ghost Towns of {p['state']}".

{STYLE}

STRUCTURE (about {w} words, about {max(6, round(w / 14))} sentences):
1. "Look at the {n} together." Then one short fragment per town on how it ended (use the fates below, rewritten as parallel fragments, e.g. "A boom that outran itself.").
2. A reflective line: none of them died the same way.
3. Ask which town surprised the viewer most, and which {p['state']} town to cover next, in the comments.
4. Invite them to subscribe: a new forgotten place every week.

FATES:
{fates}

Return ONLY JSON: {{"sentences": [{{"t": "...", "pause": 0.6}}]}}"""
    s = _sentences(_ask(prompt, "Outro").get("sentences"))
    if len(s) < 4:
        raise ValueError("Gemini returned too little text for the outro")
    for x in s:
        x.pop("stamp", None); x.pop("counter", None); x.pop("slam", None)
    p["outro"] = {"sentences": s}


def write_meta(p: dict) -> None:
    towns = ", ".join(t["name"] for t in p["towns"])
    prompt = f"""Write YouTube packaging for a documentary video "{len(p['towns'])} Ghost Towns of {p['state']}" covering: {towns}.
Return ONLY JSON: {{"titles": ["5 title options, each under 62 characters, honest, curiosity-driven, mention {p['state']} or ghost towns"],
"description_intro": "2-3 sentences that open the description, plain and honest, no emojis",
"tags": ["12-18 tags, lower case, no hashtags"]}}"""
    d = _ask(prompt, "Metadata")
    titles = [str(x).strip() for x in d.get("titles", []) if str(x).strip()]
    p["title_options"] = titles[:6] or [f"{len(p['towns'])} Ghost Towns of {p['state']}"]
    if not p.get("title"):
        p["title"] = p["title_options"][0]
    p["description_intro"] = str(d.get("description_intro") or "").strip()
    p["tags"] = [str(x).strip().lower() for x in d.get("tags", []) if str(x).strip()][:20]


def generate_all(p: dict, progress=print, stop: threading.Event | None = None) -> dict:
    """Write every chapter, then hook, outro, metadata. Saves after each step so a stop or an error loses nothing."""
    def halt():
        if stop is not None and stop.is_set():
            raise InterruptedError("Stopped")
    budget = word_budget(p)
    n = len(p["towns"])
    if not n:
        raise ValueError("Add the photo pack first: the towns come from its folders.")
    for i, t in enumerate(p["towns"]):
        halt()
        if not t.get("sentences"):
            progress(f"Writing chapter {i + 1}/{n}: {t['name']}…")
            write_town(p, i, budget["per_town_words"])
            P.save(p)
        words = sum(len(s["t"].split()) for s in t["sentences"])
        for _ in range(2):                     # up to two expansion rounds when clearly short
            if words >= budget["per_town_words"] * 0.9 or t.get("shortfall"):
                break
            halt()
            progress(f"{t['name']} is short ({words} of ~{budget['per_town_words']} words): adding documented detail…")
            expand_town(p, i, budget["per_town_words"] - words)
            P.save(p)
            new = sum(len(s["t"].split()) for s in t["sentences"])
            if new <= words:
                break
            words = new
    halt(); progress("Writing the hook…"); write_hook(p); P.save(p)
    halt(); progress("Writing the outro…"); write_outro(p); P.save(p)
    halt(); progress("Writing title and tags…")
    try:
        write_meta(p)
    except Exception as e:
        progress(f"Title ideas failed ({e}); using a plain title.")
        p.setdefault("title_options", [f"{n} Ghost Towns of {p['state']}"]); p.setdefault("title", p["title_options"][0])
    for t in p["towns"]:                       # merge pronunciation hints (user edits win)
        for k, v in (t.get("pronounce") or {}).items():
            p["pronounce"].setdefault(k, v)
    p["stage"]["script"] = "done"; P.save(p)
    return p


def suggest_towns(state: str, n: int = 6, ask=None) -> list:
    """Real, well-documented ghost towns of a state, for the 'suggest towns' button."""
    prompt = f"""List {n} real, well-documented ghost towns (or abandoned towns) in {state}, USA, each with a clearly different story
(a boom, a fire, a disaster, a railroad bypass, a flood...) and several free photographs available on Wikimedia Commons.
Return ONLY JSON: {{"towns": ["Town Name", "..."]}}. Names only, no state, no notes."""
    d = (ask or _ask)(prompt, "Towns") if ask is None else extract_json(ask(prompt), "Towns")
    out = []
    for x in d.get("towns", []):
        x = re.sub(r"\s+", " ", str(x)).strip()
        if x and x.lower() not in [y.lower() for y in out]:
            out.append(x[:60])
    if not out:
        raise ValueError("No towns came back. Type them in yourself.")
    return out[:max(n, 1)]
