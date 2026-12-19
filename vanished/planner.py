"""Turns the approved script + photos into what the renderer reads: narr.py, cues.py, intro.json, cards.json (+ plan.json for the review page).

The cue sheet is automatic: a new picture about every 4.5 seconds, full-frame and 'card' layouts alternating, six camera moves in rotation,
close-up crops when a town has fewer photos than shots, overlays (stamp / counter / slam) from the script, sound effects on slams.
Nothing here needs the model: change a photo or a credit on the review page and press Plan again.
"""
import json
import os
import re

import numpy as np
import soundfile as sf

from vanished import photos as PH
from vanished import project as P

MOVES = ["in", "out", "r", "l", "up", "down"]
SHOT_SECONDS = 4.5
STYLES = ["vi", "alt", "col", "news"]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower()) or "town"


def _durations(p: dict, i: int, sentences: list) -> list:
    """Seconds each sentence occupies (speech + pause): measured from the voiced files when they exist, else estimated."""
    out = []
    for j, s in enumerate(sentences):
        f = P.path(p, "audio", f"s{i}_{j:02d}.wav")
        pause = float(s.get("pause", 0.6))
        if os.path.exists(f):
            try:
                a, sr = sf.read(f, dtype="float32")
                out.append(len(a) / sr + pause)
                continue
            except Exception:
                pass
        out.append(len(s["t"].split()) / P.WPS + pause)
    return out


def _shot(code, move, layout, k, used_before):
    """kwargs for one picture. A photo seen before gets a close-up crop so it never looks like a repeat."""
    if layout == "card":
        return (code, move, "card", {"scale": 1.05})
    if used_before:
        crops = [dict(fw=0.62, cx=0.3, cy=0.55), dict(fw=0.62, cx=0.7, cy=0.5), dict(fw=0.8, cx=0.5, cy=0.4), dict(fw=0.5, cx=0.35, cy=0.6),
                 dict(fw=0.55, cx=0.65, cy=0.6), dict(fw=0.9, cx=0.5, cy=0.5)]
        return (code, move, "full", crops[(used_before - 1) % len(crops)])
    return (code, move, "full", {})


def _shots_for(codes: list, durs: list, start_k: int = 0, assign: dict | None = None) -> list:
    """[(sentence_index, offset, (code, move, layout, kw))]. A new picture starts at each line the picture editor assigned one to,
    and at least every ~4.5 s otherwise (cycling through the town's pictures)."""
    assign = {int(k): v for k, v in (assign or {}).items() if v in codes}
    shots, used = [], {}
    k = start_k
    elapsed = SHOT_SECONDS
    cur = None
    for j, d in enumerate(durs):
        t = 0.0
        while True:
            want = (j in assign and t == 0 and (elapsed >= 2.0 or j == 0)) or elapsed >= SHOT_SECONDS - 0.4 or (j == 0 and t == 0)
            if want:
                if j in assign and t == 0:
                    code = assign[j]
                else:
                    code = codes[k % len(codes)]
                    for _ in range(len(codes)):               # never repeat the picture that is already on screen when another is free
                        if code != cur or len(codes) == 1:
                            break
                        k += 1; code = codes[k % len(codes)]
                layout = "card" if (k % 3 == 2 and used.get(code, 0) == 0) else "full"
                shots.append((j, round(t, 2), _shot(code, MOVES[k % len(MOVES)], layout, k, used.get(code, 0))))
                used[code] = used.get(code, 0) + 1
                cur = code
                k += 1
                elapsed = 0.0
            step = SHOT_SECONDS - elapsed
            if t + step < d - 0.8:
                t += step
                elapsed = SHOT_SECONDS
                continue
            elapsed += d - t
            break
    return shots


def _slam_size(text: str) -> int:
    n = len(text)
    return 150 if n <= 12 else 130 if n <= 16 else 110 if n <= 22 else 90 if n <= 28 else 76


def _overlays(sentences: list, gap: int = 3):
    ovs, sfx, last = [], [], -99
    for j, s in enumerate(sentences):
        if j - last < gap:
            continue
        if s.get("slam"):
            ovs.append((j, 0.2, None, "slam", dict(text=s["slam"], size=_slam_size(s["slam"]))))
            sfx.append((j, 0.2, "hit")); last = j
        elif s.get("counter"):
            c = s["counter"]
            kw = dict(frm=c["from"], to=c["to"], label=c.get("label", ""))
            if c.get("prefix"): kw["prefix"] = c["prefix"]
            if c.get("suffix"): kw["suffix"] = c["suffix"]
            ovs.append((j, 0.3, None, "counter", kw)); last = j
        elif s.get("stamp"):
            ovs.append((j, 0.3, None, "stamp", dict(text=s["stamp"]))); last = j
    return ovs, sfx


def build_plan(p: dict) -> dict:
    """Compute the cue sheet for every section and write plan.json."""
    secs = P.section_list(p)
    n = len(p["towns"])
    codes_all = [ph["code"] for t in p["towns"] for ph in t["photos"]]
    intro_codes = [ph["code"] for ph in p.get("intro_photos", [])]
    if not codes_all:
        raise ValueError("Add pictures first: there are no pictures yet.")
    empty = [t["name"] for t in p["towns"] if not t["photos"]]
    if empty:
        raise ValueError("These towns have no pictures yet: " + ", ".join(empty))
    plan = {"sections": [], "warnings": []}
    for i, sec in enumerate(secs):
        durs = _durations(p, i, sec["sentences"])
        if sec["kind"] == "town":
            codes = [ph["code"] for ph in sec["town"]["photos"]]
            if not codes:
                plan["warnings"].append(f"{sec['title'].title()} has no photos.")
                codes = intro_codes or codes_all
            if len(codes) < 6:
                plan["warnings"].append(f"{sec['title'].title()} has only {len(codes)} photos: close-up crops will repeat some of them.")
            shots = _shots_for(codes, durs, assign=sec["town"].get("assign"))
            ovs, sfx = _overlays(sec["sentences"])
            sfx.append((len(durs) - 1, 0.3, "hit"))
            if i in (2, 4) and len(durs) > 8:        # subscribe animation, twice per video, in the middle of two chapters
                ovs.append((len(durs) // 2, 0.4, 4.5, "sub", {}))
            z = dict(shots=shots, ovs=ovs, sfx=sfx)
        elif sec["kind"] == "hook":
            seq, nxt = [], 0
            first = [ph["code"] for ph in p["towns"][0]["photos"]] or codes_all
            for j, s in enumerate(sec["sentences"]):
                if s["t"].startswith("One ") and nxt < n:
                    ph = p["towns"][nxt]["photos"]
                    seq.append((ph[1 % len(ph)]["code"] if len(ph) > 1 else ph[0]["code"]) if ph else codes_all[0]); nxt += 1
                elif j < 4:
                    seq.append(first[j % len(first)])
                else:
                    seq.append((intro_codes or codes_all)[j % len(intro_codes or codes_all)])
            shots, usedc = [], {}
            for j, code in enumerate(seq):
                shots.append((j, 0, _shot(code, MOVES[j % 3], "card" if (j % 4 == 3 and code not in usedc) else "full", j, usedc.get(code, 0))))
                usedc[code] = usedc.get(code, 0) + 1
            ovs, sfx = _overlays(sec["sentences"], gap=1)
            if sec["sentences"]:
                last = len(sec["sentences"]) - 1
                ovs = [o for o in ovs if o[0] != last]
                ovs.append((last, 0, None, "slam", dict(text="WHEN THE " + "MONEY RUNS OUT", pos="c", size=120)))
                sfx += [(last, 0, "sub")]
            z = dict(shots=shots, ovs=ovs, sfx=sfx, cut=False)
        else:                                          # outro: one picture per town, then the subscribe button
            seq = [(t["photos"][0]["code"] if t["photos"] else codes_all[0]) for t in p["towns"]] + (intro_codes[:2] or [])
            per = max(1, len(durs) // max(1, len(seq)))
            shots = [(min(len(durs) - 1, k * per), 0, _shot(code, MOVES[k % 6], "full", k, 0)) for k, code in enumerate(seq)]
            sub_at = next((j for j, s in enumerate(sec["sentences"]) if "subscribe" in s["t"].lower()), max(0, len(durs) - 2))
            z = dict(shots=shots, ovs=[(sub_at, 0.4, 4.5, "sub", {})], sfx=[(sub_at, 0.4, "sub")], cut=False)
        # a photo is shown twice in the same place twice in a row would look like a stall: shots at the same sentence+offset are dropped
        seen, dedup = set(), []
        for sh in z["shots"]:
            key = (sh[0], sh[1])
            if key in seen:
                continue
            seen.add(key); dedup.append(sh)
        z["shots"] = dedup
        plan["sections"].append({"title": sec["title"], "shots": len(z["shots"]), "z": z})
    return plan


def _pyrepr(x):
    return repr(x)


def write_files(p: dict) -> dict:
    """Write narr.py, cues.py, intro.json, cards.json, plan.json into the project folder."""
    secs = P.section_list(p)
    n = len(p["towns"])
    plan = build_plan(p)
    d = P.path(p)
    # narr.py
    lines = ["S = []", "def sec(title, sents): S.append({'title': title, 'sents': sents})"]
    for s in secs:
        lines.append(f"sec({s['title']!r}, [")
        for x in s["sentences"]:
            lines.append(f" ({x['t']!r}, {float(x.get('pause', 0.6))!r}),")
        lines.append("])")
    open(os.path.join(d, "narr.py"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    # cues.py
    towns = {t["prefix"]: t["folder"] for t in p["towns"]}
    towns["X"] = "Intro"
    card_keys = [None] + [f"{k}{_slug(t['name'])}" for k, t in enumerate(p["towns"], 1)] + [None]
    cred = PH.credit_map(p)
    out = ["# generated by planner.py: edit the project on the review page, not this file",
           "def P(code, m='in', l='full', **kw): return (code, m, l, kw)",
           f"TOWN = {towns!r}",
           "def path(code):",
           "    pre=''.join(c for c in code if c.isalpha()); return f'{TOWN[pre]}/{code}.jpg'",
           f"CRED = {cred!r}", f"CARD_KEYS = {card_keys!r}", "Z = {}"]
    for i, sec in enumerate(plan["sections"]):
        z = sec["z"]
        sh = ",\n ".join(f"({j},{o!r},P({c!r},{m!r},{l!r},**{kw!r}))" for (j, o, (c, m, l, kw)) in z["shots"])
        ov = ",\n ".join(f"({j},{o!r},{dd!r},{k!r},{kw!r})" for (j, o, dd, k, kw) in z["ovs"])
        sx = ", ".join(repr(x) for x in z["sfx"])
        cut = f", cut={z['cut']!r}" if "cut" in z else ""
        out.append(f"Z[{i}] = dict(shots=[\n {sh}],\n ovs=[{ov}],\n sfx=[{sx}]{cut})")
    open(os.path.join(d, "cues.py"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    # intro.json
    up = P.path(p, "photos_up")
    sets = {t["name"]: [os.path.join(up, t["folder"], f"{ph['code']}.jpg") for ph in t["photos"][:6]] for t in p["towns"] if t["photos"]}
    if p.get("intro_photos"):
        sets["Intro"] = [os.path.join(up, "Intro", f"{ph['code']}.jpg") for ph in p["intro_photos"][:6]]
    st = p["state"].upper()
    json.dump({"sets": sets, "number": str(n), "line1": "GHOST TOWNS", "line2": "OF " + st, "tagline": p.get("tagline", P.TAGLINE)},
              open(os.path.join(d, "intro.json"), "w"), indent=1)
    # cards.json
    cards = {}
    for k, t in enumerate(p["towns"], 1):
        cards[card_keys[k]] = _card(p, t, k, n)
    json.dump(cards, open(os.path.join(d, "cards.json"), "w"), indent=1, ensure_ascii=False)
    # plan.json (for the review page)
    review = []
    for i, (s, sec) in enumerate(zip(secs, plan["sections"])):
        review.append({"title": sec["title"], "shots": [dict(sentence=j, offset=o if not isinstance(o, str) else 0, code=c, move=m, layout=l)
                                                          for (j, o, (c, m, l, kw)) in sec["z"]["shots"]],
                       "overlays": [dict(sentence=j, kind=k, kw=kw) for (j, o, dd, k, kw) in sec["z"]["ovs"]]})
    plan_out = {"sections": review, "warnings": plan["warnings"], "card_keys": card_keys}
    json.dump(plan_out, open(os.path.join(d, "plan.json"), "w"), indent=1)
    p["stage"]["plan"] = "done"
    P.save(p)
    return plan_out


def _card(p: dict, t: dict, k: int, n: int) -> dict:
    c = t.get("card") or {}
    name = t["name"]
    county = (t.get("county") or "").upper() or p["state"].upper()
    rows = [[str(r[0]).upper()[:18], str(r[1]).upper()[:22]] for r in (c.get("rows") or []) if isinstance(r, (list, tuple)) and len(r) == 2][:3]
    yrs = []
    for y in (c.get("years") or []):
        try: yrs.append(int(y))
        except (TypeError, ValueError): pass
    yl = [str(x).upper()[:16] for x in (c.get("year_labels") or [])]
    lines = [str(x).upper()[:48] for x in (c.get("lines") or []) if str(x).strip()][:3]
    notes = [str(x)[:22] for x in (c.get("notes") or []) if str(x).strip()][:3]
    can = {"vi": len(rows) >= 2 and len(yrs) == 3 and len(yl) == 3 and yrs == sorted(yrs) and yrs[0] < yrs[2],
           "alt": len(lines) >= 1, "col": len(notes) >= 2, "news": True}
    want = STYLES[(k - 1) % 4]
    style = next((s for s in [want] + STYLES if can[s]), "news")
    num = f"{k:02d}"
    label = str(c.get("label") or "").upper()[:34] or "ABANDONED"
    base = {"style": style, "name": name.upper(), "county": county, "state": p["state"], "total": f"{n:02d}",
            "file": num, "label": label, "cat": label}
    if style == "vi":
        base.update(file=f"FILE {num} / {n:02d}", rows=rows, tl=yrs, tln=yl, ring=[0.5, 0.55])
    elif style == "alt":
        base.update(lines=lines, loupe=[0.5, 0.5])
    elif style == "col":
        base.update(name=name, notes=notes)
    else:
        base.update(sub=str(c.get("sub") or label)[:40].upper(),
                    ticker=str(c.get("ticker") or f"{name.upper()}  ·  {county}  ·  {label}  ·  ")[:140])
        if not base["ticker"].endswith(" "):
            base["ticker"] += "  ·  "
    return base
