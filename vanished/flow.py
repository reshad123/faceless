"""The steps the studio runs for a Vanished project: write the script, voice it, check the real length, plan the cues."""
import threading

from vanished import pictures as PIC
from vanished import planner
from vanished import project as P
from vanished import script as SC
from vanished import voice as V

MIN_MINUTES = 14.0


def _need_script(p: dict) -> bool:
    return not (p.get("hook", {}).get("sentences") and p.get("outro", {}).get("sentences") and all(t.get("sentences") for t in p["towns"]))


def write_script(p: dict, progress=print, stop: threading.Event | None = None) -> None:
    if not p["towns"]:
        raise ValueError("Add the photo pack first: the towns come from its folders.")
    SC.generate_all(p, progress, stop)


def voice_and_fit(p: dict, progress=print, stop: threading.Event | None = None) -> dict:
    """Voice everything, then make sure the real length reaches the minimum by expanding the thinnest chapters (documented detail only)."""
    info = V.voice_all(p, progress, stop)
    target = max(MIN_MINUTES, float(p.get("min_minutes", MIN_MINUTES)))
    p["warnings"] = []
    for rnd in range(3):
        if info["minutes"] >= target:
            break
        n = len(p["towns"])
        per = info["per_section"][1:1 + n]
        budget = SC.word_budget(p)
        order = sorted(range(n), key=lambda i: per[i])        # shortest chapters first
        progress(f"Length is {info['minutes']:.1f} min, the minimum is {target:.0f}. Expanding the shortest chapters (round {rnd + 1})…")
        short_by = (target + 0.4) * 60 - info["seconds"]
        grew = False
        for i in order:
            if short_by <= 0:
                break
            t = p["towns"][i]
            if t.get("shortfall") and t.get("expanded", 0) >= 1:
                continue                                      # the model said it has no more documented material for this one
            if stop is not None and stop.is_set():
                raise InterruptedError("Stopped")
            add_s = max(25.0, short_by / max(1, min(3, n)))
            before = sum(len(s["t"].split()) for s in t["sentences"])
            SC.expand_town(p, i, int(add_s * 2.0))
            after = sum(len(s["t"].split()) for s in t["sentences"])
            if after > before:
                grew = True
                short_by -= (after - before) / 2.0
            P.save(p)
        if not grew:
            break
        info = V.voice_all(p, progress, stop)
    if info["minutes"] < target:
        p["warnings"].append(
            f"The video is {info['minutes']:.1f} minutes, under the {target:.0f}-minute minimum. The sources did not support more without guessing. "
            f"Options: add more towns, add your own facts under a town ('Your facts' box) and press Redo chapter, or accept the shorter length.")
    P.save(p)
    return info


def prepare(p: dict, progress=print, stop: threading.Event | None = None, steps=("script", "voice", "pictures", "plan")) -> dict:
    """script -> voice -> pictures -> plan. Stops before rendering: the person reviews first."""
    if "script" in steps and _need_script(p):
        write_script(p, progress, stop)
    if "voice" in steps:
        voice_and_fit(p, progress, stop)
    if "pictures" in steps:
        PIC.auto_find(p, progress, stop)
        PIC.suggest_assignments(p, progress, stop)
    if "plan" in steps:
        try:
            progress("Planning pictures, overlays and chapter cards…")
            planner.write_files(p)
        except ValueError as e:                       # e.g. a town still has no picture: the review page shows what to add
            p["stage"]["plan"] = "needs-pictures"
            p.setdefault("warnings", []).append(str(e))
            progress(str(e))
    p["approved"] = False
    p["stage"]["review"] = "ready"
    P.save(p)
    return p
