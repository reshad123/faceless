"""Vanished-style video: photo pack, script, voice, cue planning, review API. Network and Gemini are replaced by fakes; no video is rendered."""
import importlib.util
import io
import json
import os
import time
import zipfile

import numpy as np
import pytest
from PIL import Image

from vanished import commons, flow, photos as PH, pictures as PIC, planner, project as P, script as SC, voice as V


@pytest.fixture()
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "ROOT", str(tmp_path / "vanished"))
    monkeypatch.setattr(SC, "town_facts", lambda a, b: {"text": "", "sources": []})
    monkeypatch.setattr(commons, "search", lambda q, n=24: [])            # no network in tests
    import agents.gemini_client as gc
    monkeypatch.setattr(gc, "generate", lambda prompt, *a, **k: '{"assign": {}}')
    return tmp_path


def _pack(tmp_path, towns=(("Alpha Town", 7), ("Beta Camp", 5)), intro=2):
    d = tmp_path / "pack"
    for name, n in list(towns) + ([("Intro", intro)] if intro else []):
        (d / name).mkdir(parents=True, exist_ok=True)
        for k in range(1, n + 1):
            Image.new("RGB", (900, 600), (k * 20 % 255, 90, 140)).save(d / name / f"{k}.jpg")
    (d / "Alpha Town" / "credits.txt").write_text("1.jpg | Jane Doe | Wikimedia Commons\n2.jpg - Some Archive\n")
    return str(d)


def _fake(towns_sentences=10):
    def ask(prompt, label):
        if '"county"' in prompt:
            return {"county": "TEST COUNTY", "teaser": "One burned.", "fate": "a boom that ended",
                    "sentences": [{"t": f"Sentence {i} about the town, with plenty of plain words to speak aloud.", "pause": 0.5,
                                   "stamp": "MAY 1, 1862 · GOLD" if i == 2 else None,
                                   "counter": {"from": 0, "to": 3000, "label": "People"} if i == 6 else None,
                                   "slam": "A BIG FIRE" if i == 8 else None} for i in range(towns_sentences)],
                    "card": {"rows": [["FOUNDED", "1862"], ["PEAK", "3,000"]], "label": "FIRST CAPITAL", "years": [1862, 1870, 1950],
                             "year_labels": ["GOLD", "PEAK", "LAST"], "lines": ["HARD ROCK"], "notes": ["a", "b"], "sub": "X", "ticker": "T"},
                    "pronounce": {"Alpha": "Al-fa"}, "uncertain": ["the 1,000 figure"], "shortfall": ""}
        if "Metadata" in label:
            return {"titles": ["Two Ghost Towns"], "description_intro": "Intro.", "tags": ["ghost towns"]}
        return {"sentences": [{"t": f"Hook or outro line {i}, subscribe." if i == 5 else f"Hook or outro line {i}.", "pause": 0.5} for i in range(8)]}
    return ask


def test_credit_parser_formats():
    c = PH.parse_credits("1.jpg | Mark | Wikimedia Commons\nB2.jpg - Archive - Library\n3.jpg: Society\n# comment\n4.jpg;Name;Src\n")
    assert c["1"] == {"name": "Mark", "source": "Wikimedia Commons"}
    assert c["b2"]["source"] == "Library" and c["3"] == {"name": "Society", "source": None} and c["4"]["source"] == "Src"
    c = PH.parse_credits("file,author,source\n1.jpg,Jane,Commons\n2.jpg,Bob,\n")
    assert c["1"]["name"] == "Jane" and "2" not in c or c["2"]["source"] is None


def test_import_pack_zip_and_folder(root):
    d = _pack(root)
    p = P.new_project("Testland")
    s = PH.import_pack(p, d)
    assert s["towns"] == 2 and s["photos"] == 14 and s["credited"] == 2
    p = P.load(p["id"])
    a = p["towns"][0]
    assert a["name"] == "Alpha Town" and a["prefix"] == "A" and a["photos"][0]["name"] == "Jane Doe"
    assert a["photos"][2]["name"] == "" and PH.credit_map(p)["A1"] == ("Jane Doe", "Wikimedia Commons")
    im = Image.open(P.path(p, "photos_up", "Alpha Town", "A1.jpg"))
    assert im.width >= 2880
    assert [ph["code"] for ph in p["intro_photos"]] == ["X1", "X2"]
    # zip with a wrapper folder and a zip-slip member
    zp = str(root / "pack.zip")
    with zipfile.ZipFile(zp, "w") as z:
        for dp, _, fs in os.walk(d):
            for f in fs:
                z.write(os.path.join(dp, f), "wrapper/" + os.path.relpath(os.path.join(dp, f), d))
        z.writestr("../evil.txt", "x")
    q = P.new_project("Testland")
    assert PH.import_pack(q, zp)["towns"] == 2
    assert not (root / "evil.txt").exists()


def test_import_rejects_empty(root):
    p = P.new_project("Testland")
    (root / "empty").mkdir()
    with pytest.raises(ValueError):
        PH.import_pack(p, str(root / "empty"))


def test_script_generation_and_expansion(root, monkeypatch):
    p = P.new_project("Testland", target_minutes=15)
    PH.import_pack(p, _pack(root))
    p = P.load(p["id"])
    calls = {"expand": 0}
    base = _fake()

    def ask(prompt, label):
        if label.startswith("Expand"):
            calls["expand"] += 1
            return base('"county"', label) | {"sentences": [{"t": f"Longer sentence {i} with several more plain words in it.", "pause": 0.5} for i in range(30)]}
        return base(prompt, label)
    monkeypatch.setattr(SC, "_ask", ask)
    SC.generate_all(p)
    assert calls["expand"] >= 1                          # 10 short sentences are far below the ~2,000-word budget
    assert len(p["hook"]["sentences"]) == 8 and len(p["outro"]["sentences"]) == 8
    assert p["title"] == "Two Ghost Towns" and p["towns"][0]["county"] == "TEST COUNTY"
    assert "Alpha" in p["pronounce"]
    assert all("slam" not in s for s in p["outro"]["sentences"])


def test_script_rejects_thin_answer(root, monkeypatch):
    p = P.new_project("Testland")
    PH.import_pack(p, _pack(root)); p = P.load(p["id"])
    monkeypatch.setattr(SC, "_ask", lambda prompt, label: {"sentences": [{"t": "Only one."}]})
    with pytest.raises(ValueError):
        SC.write_town(p, 0)


def test_voice_cache_resume_and_quota(root, monkeypatch):
    p = P.new_project("Testland"); p["voice"]["engine"] = "gemini"
    sents = [{"t": f"This is line number {i} of the test.", "pause": 0.5} for i in range(6)]
    n = {"c": 0}

    def fake_tts(text, voice, style):
        n["c"] += 1
        if n["c"] == 4:
            raise V.QuotaError("quota")
        return V.draft_wav(text)
    monkeypatch.setattr(V, "gemini_tts", fake_tts)
    with pytest.raises(V.QuotaError):
        V.voice_section(p, 0, sents)
    assert len(os.listdir(P.path(p, "audio", "cache"))) == 3     # the three finished lines are kept
    V.voice_section(p, 0, sents)                                  # resume: only the missing lines are requested
    assert n["c"] == 4 + 3
    assert all(os.path.exists(P.path(p, "audio", f"s0_{j:02d}.wav")) for j in range(6))
    before = n["c"]
    sents[2]["t"] = "A changed line."
    V.voice_section(p, 0, sents)
    assert n["c"] == before + 1                                   # exactly the edited line is re-voiced


def test_voice_chunked_request_splits_or_falls_back(root, monkeypatch):
    p = P.new_project("Testland"); p["voice"].update(engine="gemini", chunk=3)
    sents = [{"t": " ".join(["word"] * 9), "pause": 0.5} for _ in range(6)]
    reqs = []

    def fake_tts(text, voice, style):
        reqs.append(text)
        parts = text.split("\n")
        gap = np.zeros(int(0.45 * V.SR), np.float32)
        out = []
        for k, t in enumerate(parts):
            out += [V.draft_wav(t)] + ([gap] if k < len(parts) - 1 else [])
        return np.concatenate(out)
    monkeypatch.setattr(V, "gemini_tts", fake_tts)
    V.voice_section(p, 0, sents)
    assert len(reqs) == 2 and all(len(r.split("\n")) == 3 for r in reqs)
    # one request with no usable gaps -> falls back to line by line
    p2 = P.new_project("Testland"); p2["voice"].update(engine="gemini", chunk=3)
    reqs2 = []
    monkeypatch.setattr(V, "gemini_tts", lambda t, v, s: (reqs2.append(t), np.concatenate([V.draft_wav(t)] if "\n" in t else [V.draft_wav(t)]))[1])
    monkeypatch.setattr(V, "split_by_silence", lambda a, n, min_gap=0.16: None)
    V.voice_section(p2, 0, sents[:3])
    assert len(reqs2) == 1 + 3


def test_pcm_decoding():
    a = (np.sin(np.linspace(0, 100, 24000)) * 12000).astype("<i2")
    out = V._pcm_to_array(a.tobytes(), "audio/L16;codec=pcm;rate=24000")
    assert len(out) == 24000 and abs(out).max() < 0.4
    out2 = V._pcm_to_array(a.tobytes(), "audio/L16;rate=48000")
    assert abs(len(out2) - 12000) <= 1


def _prepared(root, monkeypatch, sentences=10):
    p = P.new_project("Testland")
    PH.import_pack(p, _pack(root)); p = P.load(p["id"])
    monkeypatch.setattr(SC, "_ask", _fake(sentences))
    p["voice"]["engine"] = "draft"
    return p


def test_flow_prepare_plans_and_warns_when_short(root, monkeypatch):
    p = _prepared(root, monkeypatch)
    flow.prepare(p, progress=lambda m: None)
    assert p["stage"]["plan"] == "done" and p["stage"]["voice"] == "done" and not p["approved"]
    assert p["audio"]["minutes"] < flow.MIN_MINUTES
    assert any("minimum" in w for w in p["warnings"])           # honest about the length instead of padding


def test_flow_expands_until_length_is_met(root, monkeypatch):
    p = _prepared(root, monkeypatch, sentences=40)
    base = _fake(40)

    def ask(prompt, label):
        if label.startswith("Expand"):
            return base('"county"', label) | {"sentences": [{"t": " ".join(["detail"] * 30) + f" {i}.", "pause": 0.4} for i in range(160)]}
        return base(prompt, label)
    monkeypatch.setattr(SC, "_ask", ask)
    flow.prepare(p, progress=lambda m: None)
    assert p["audio"]["minutes"] >= flow.MIN_MINUTES, p["audio"]
    assert not p["warnings"]


def test_planner_files_are_loadable_and_consistent(root, monkeypatch):
    p = _prepared(root, monkeypatch)
    flow.prepare(p, progress=lambda m: None)
    d = P.path(p)
    spec = importlib.util.spec_from_file_location("cues_t", os.path.join(d, "cues.py")); cues = importlib.util.module_from_spec(spec); spec.loader.exec_module(cues)
    spec = importlib.util.spec_from_file_location("narr_t", os.path.join(d, "narr.py")); narr = importlib.util.module_from_spec(spec); spec.loader.exec_module(narr)
    assert len(narr.S) == 4 and len(cues.Z) == 4 and cues.CARD_KEYS[0] is None and cues.CARD_KEYS[1] == "1alphatown"
    for i, z in cues.Z.items():
        n = len(narr.S[i]["sents"])
        for (sj, off, (code, m, l, kw)) in z["shots"]:
            assert 0 <= sj < n and os.path.exists(os.path.join(d, "photos_up", cues.path(code)))
        for (sj, off, dur, kind, kw) in z["ovs"]:
            assert 0 <= sj < n and kind in ("stamp", "slam", "counter", "sub")
        assert z["shots"][0][0] == 0
    assert "A1" in cues.CRED and "A3" not in cues.CRED          # no credit, no SOURCE box
    cards = json.load(open(os.path.join(d, "cards.json")))
    assert list(cards) == ["1alphatown", "2betacamp"] and cards["1alphatown"]["style"] == "vi" and cards["2betacamp"]["style"] == "alt"
    assert cards["1alphatown"]["file"] == "FILE 01 / 02"
    intro = json.load(open(os.path.join(d, "intro.json")))
    assert intro["number"] == "2" and intro["line2"] == "OF TESTLAND"


def test_card_style_falls_back_when_facts_are_thin(root, monkeypatch):
    p = _prepared(root, monkeypatch)
    t = p["towns"][0]; t["county"] = ""; t["card"] = {}
    c = planner._card(p, t, 1, 2)
    assert c["style"] == "news" and c["county"] == "TESTLAND" and c["ticker"].strip()


# ---------------------------------------------------------------- HTTP
@pytest.fixture()
def client(root, monkeypatch):
    from studio import create_app, vanished as VB
    monkeypatch.setattr(SC, "_ask", _fake(10))
    app = create_app()
    return app.test_client(), VB


def _wait(c, VB):
    for _ in range(300):
        j = c.get("/api/vanished/job").get_json()
        if not j["running"]:
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_api_full_review_flow(client, root):
    c, VB = client
    pid = c.post("/api/vanished/new", json={"state": "Testland", "target_minutes": 15}).get_json()["id"]
    # a non-JSON write is refused by the local-only guard
    assert c.post(f"/api/vanished/{pid}/edit", data="x", content_type="text/plain").status_code == 415
    # approve is refused before anything is prepared
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "approve"}).status_code == 400
    # zip upload: raw body with a JSON content-type
    zp = root / "u.zip"
    d = _pack(root)
    with zipfile.ZipFile(zp, "w") as z:
        for dp, _, fs in os.walk(d):
            for f in fs:
                z.write(os.path.join(dp, f), os.path.relpath(os.path.join(dp, f), d))
    r = c.post(f"/api/vanished/{pid}/upload", data=zp.read_bytes(), content_type="application/json")
    assert r.get_json()["ok"], r.get_json()
    j = _wait(c, VB); assert not j["error"], j
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert len(proj["towns"]) == 2
    c.post(f"/api/vanished/{pid}/edit", json={"op": "settings", "target_minutes": 15, "voice": {"engine": "draft", "voice": "Charon", "style": "", "chunk": 0}})
    # rendering is refused until approved
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "render"}).status_code == 400
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "prepare"}).get_json()["ok"]
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "prepare"}).status_code in (200, 409)
    j = _wait(c, VB); assert not j["error"], j
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert proj["stage"]["plan"] == "done" and proj["plan"]["sections"] and proj["sections"][1]["audio"][0] is True
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "render"}).status_code == 400
    # edit a credit and a line: both invalidate the approval; approving needs fresh voice + cues
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "approve"}).get_json()["ok"]
    assert c.get(f"/api/vanished/{pid}").get_json()["project"]["approved"] is True
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "credit", "code": "A3", "name": "New Name", "source": "Src"}).get_json()["ok"]
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert proj["approved"] is False and proj["towns"][0]["photos"][2]["name"] == "New Name"
    sents = proj["sections"][1]["sentences"]; sents[0]["t"] = "An edited opening line."
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "sentences", "section": 1, "sentences": sents}).get_json()["ok"]
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "approve"}).status_code == 400     # voice/cues are stale
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "prepare", "steps": ["voice", "plan"]}).get_json()["ok"]
    j = _wait(c, VB); assert not j["error"], j
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "approve"}).get_json()["ok"]
    # bad edits are refused with a message, not a crash
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "credit", "code": "ZZ9", "name": "x"}).status_code == 400
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "sentences", "section": 99, "sentences": [{"t": "x"}]}).status_code == 400
    # files: thumbnails and audio served, traversal refused
    assert c.get(f"/api/vanished/{pid}/file/thumb/Alpha%20Town/A1.jpg").status_code == 200
    assert c.get(f"/api/vanished/{pid}/file/audio/s0_00.wav").status_code == 200
    assert c.get(f"/api/vanished/{pid}/file/audio/..%2Fproject.json").status_code == 404
    assert c.get(f"/api/vanished/{pid}/file/audio/%2e%2e/project.json").status_code == 404
    assert c.get(f"/api/vanished/{pid}/file/secret/x").status_code == 404
    assert c.get("/api/vanished/..%2F..%2Fetc").status_code == 404
    # remote host names are refused
    assert c.get("/api/vanished/projects", headers={"Host": "evil.example"}).status_code == 403


def test_api_new_requires_state(client):
    c, _ = client
    assert c.post("/api/vanished/new", json={"state": "  "}).status_code == 400


# ---------------------------------------------------------------- pictures without a zip
def _jpeg_bytes(color=(120, 90, 60), size=(1600, 1000)):
    b = io.BytesIO(); Image.new("RGB", size, color).save(b, "JPEG"); return b.getvalue()


def _cand(title, author="Jane Doe", cap="Bannack main street"):
    return {"title": title, "thumb": "https://upload.wikimedia.org/x.jpg", "width": 3000, "height": 2000, "author": author, "license": "CC BY-SA 4.0",
            "page": "https://commons.wikimedia.org/wiki/" + title, "caption": cap, "source": "Wikimedia Commons · CC BY-SA 4.0"}


def test_commons_candidate_filtering():
    ok = {"title": "File:Bannack street.jpg", "imageinfo": [{"mime": "image/jpeg", "width": 3000, "height": 2000, "thumburl": "t", "url": "u", "descriptionurl": "d",
          "extmetadata": {"Artist": {"value": "<a href='x'>Mark &amp; Co</a>"}, "LicenseShortName": {"value": "CC BY-SA 4.0"}, "ImageDescription": {"value": "<b>Main</b> street"}}}]}
    c = commons._candidate(ok)
    assert c["author"] == "Mark & Co" and c["source"] == "Wikimedia Commons · CC BY-SA 4.0" and c["caption"] == "Main street"
    import copy
    for mut in (lambda d: d["imageinfo"][0].update(mime="image/svg+xml"), lambda d: d["imageinfo"][0].update(width=800),
                lambda d: d["imageinfo"][0]["extmetadata"].update(LicenseShortName={"value": "Copyrighted"}), lambda d: d.update(title="File:Montana map.jpg")):
        bad = copy.deepcopy(ok); mut(bad)
        assert commons._candidate(bad) is None


def test_url_download_blocks_private_hosts():
    for u in ("http://127.0.0.1/a.jpg", "http://localhost/a.jpg", "file:///etc/passwd", "http://169.254.169.254/x", "ftp://example.com/a.jpg"):
        with pytest.raises(ValueError):
            commons.fetch_url(u)


def test_towns_without_photos_then_find_and_match(root, monkeypatch):
    p = P.new_project("Testland", towns=["Alpha Town", "Beta Camp"])
    assert [t["prefix"] for t in p["towns"]] == ["A", "B"] and all(not t["photos"] for t in p["towns"])
    with pytest.raises(ValueError):
        P.add_town(p, "alpha town")                                     # duplicate
    monkeypatch.setattr(SC, "_ask", _fake())
    p["voice"]["engine"] = "draft"
    # the plan step does not crash with no pictures: it says what is missing
    flow.prepare(p, progress=lambda m: None, steps=("script", "voice", "plan"))
    assert p["stage"]["plan"] == "needs-pictures" and any("no pictures" in w for w in p["warnings"])
    # Commons returns candidates for Alpha only; relevant ones are added with the author as credit
    def fake_search(q, n=24):
        return [_cand("File:Alpha Town church.jpg", cap="Alpha Town church"), _cand("File:Unrelated.jpg", cap="Something else")] if "Alpha" in q else []
    monkeypatch.setattr(commons, "search", fake_search)
    monkeypatch.setattr(commons, "fetch_bytes", lambda title: _jpeg_bytes())
    msgs = []
    PIC.auto_find(p, progress=msgs.append)
    a, b = p["towns"]
    assert [ph["code"] for ph in a["photos"]] == ["A1"] and a["photos"][0]["name"] == "Jane Doe" and a["photos"][0]["source"].startswith("Wikimedia Commons")
    assert b["photos"] == [] and any("none found" in m for m in msgs)
    assert Image.open(P.path(p, "photos_up", a["folder"], "A1.jpg")).width >= 2880
    # adding the same candidate again is reported as already added in the picker
    assert [c["added"] for c in PIC.search_town(p, 0)][0] is True
    # your own picture for Beta (no credit given -> no SOURCE box later)
    f = root / "own.jpg"; f.write_bytes(_jpeg_bytes((10, 90, 200)))
    ph = PH.add_photo(p, 1, str(f), "", "", "")
    assert ph["code"] == "B1" and ph["name"] == ""
    ph2 = PH.add_photo(p, 1, str(f), "Me", "My camera", "church")
    assert ph2["code"] == "B2"


def test_matching_uses_gemini_and_validates_codes(root, monkeypatch):
    p = _prepared(root, monkeypatch)
    flow.prepare(p, progress=lambda m: None, steps=("script",))
    t = p["towns"][0]
    t["photos"][0]["caption"] = "church"; t["photos"][1]["caption"] = "mine"
    answer = {"assign": {"0": "A2", "3": "A1", "5": "NOPE", "99": "A1", "x": "A1"}}
    PIC.suggest_assignments(p, ask=lambda prompt: json.dumps(answer))
    assert t["assign"] == {"0": "A2", "3": "A1"}                       # invented code and out-of-range lines are dropped
    PIC.suggest_assignments(p, ask=lambda prompt: (_ for _ in ()).throw(RuntimeError("quota")))   # failure -> still a usable result
    assert "0" in t["assign"]
    codes = [ph["code"] for ph in t["photos"]]
    durs = [3.0] * 10
    shots = planner._shots_for(codes, durs, assign={"0": "A2", "3": "A1"})
    assert shots[0][2][0] == "A2" and any(sh[0] == 3 and sh[2][0] == "A1" for sh in shots)


def test_suggest_towns(root):
    out = SC.suggest_towns("Montana", 3, ask=lambda prompt: '{"towns": ["Bannack", "bannack", "Garnet", " Elkhorn "]}')
    assert out == ["Bannack", "Garnet", "Elkhorn"]
    with pytest.raises(ValueError):
        SC.suggest_towns("Montana", 3, ask=lambda prompt: '{"towns": []}')


def test_api_pictures_flow(client, root, monkeypatch):
    c, VB = client
    monkeypatch.setattr(commons, "search", lambda q, n=24: [_cand("File:Alpha Town church.jpg", cap="Alpha Town church")])
    monkeypatch.setattr(commons, "fetch_bytes", lambda title: _jpeg_bytes())
    pid = c.post("/api/vanished/new", json={"state": "Testland", "target_minutes": 3, "towns": ["Alpha Town", "Beta Camp", ""]}).get_json()["id"]
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert [t["name"] for t in proj["towns"]] == ["Alpha Town", "Beta Camp"] and proj["target_minutes"] == 14.0   # minimum enforced server-side
    c.post(f"/api/vanished/{pid}/edit", json={"op": "settings", "voice": {"engine": "draft", "voice": "Charon", "style": "", "chunk": 0}})
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "add_town", "name": "Gamma"}).get_json()["ok"]
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "add_town", "name": "Gamma"}).status_code == 400
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "remove_town", "index": 2}).get_json()["ok"]
    # picker: search, add one, add your own (raw body) and one from a link
    res = c.post(f"/api/vanished/{pid}/search", json={"town": 0, "query": ""}).get_json()["results"]
    assert res[0]["title"] == "File:Alpha Town church.jpg"
    r = c.post(f"/api/vanished/{pid}/add-candidate", json={"town": 0, "candidate": res[0]}).get_json()
    assert r["ok"] and r["photo"]["code"] == "A1" and r["photo"]["name"] == "Jane Doe"
    assert c.post(f"/api/vanished/{pid}/add-candidate", json={"town": 0, "candidate": {"title": "http://evil"}}).status_code == 400
    r = c.post(f"/api/vanished/{pid}/image?town=1&name=Me&source=My%20camera", data=_jpeg_bytes(), content_type="application/json").get_json()
    assert r["ok"] and r["photo"]["code"] == "B1" and r["photo"]["source"] == "My camera"
    assert c.post(f"/api/vanished/{pid}/image?town=1", data=b"not an image", content_type="application/json").status_code == 400
    assert c.post(f"/api/vanished/{pid}/image?town=9", data=_jpeg_bytes(), content_type="application/json").status_code == 400
    assert c.post(f"/api/vanished/{pid}/image-url", json={"town": 1, "url": "http://127.0.0.1/a.jpg"}).status_code == 400   # private address refused
    monkeypatch.setattr(commons, "fetch_url", lambda u: _jpeg_bytes())
    r = c.post(f"/api/vanished/{pid}/image-url", json={"town": 1, "url": "https://example.com/a.jpg", "name": "Pat"}).get_json()
    assert r["ok"] and r["photo"]["code"] == "B2"
    # full prepare: script, voice, pictures, plan
    monkeypatch.setattr(SC, "_ask", _fake(10))
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "prepare"}).get_json()["ok"]
    j = _wait(c, VB); assert not j["error"], j
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert proj["stage"]["plan"] == "done" and proj["towns"][0]["assign"]["0"].startswith("A")
    # pick a different picture for a line (both towns have 2+ pictures after the adds? Beta has 2)
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "assign", "town": 1, "line": 3, "code": "B2"}).get_json()["ok"]
    assert c.post(f"/api/vanished/{pid}/edit", json={"op": "assign", "town": 1, "line": 3, "code": "ZZ"}).status_code == 400
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert proj["towns"][1]["assign"]["3"] == "B2" and proj["stage"]["plan"] == "stale" and proj["approved"] is False
    assert c.post(f"/api/vanished/{pid}/step", json={"step": "prepare", "steps": ["pictures", "plan"]}).get_json()["ok"]
    j = _wait(c, VB); assert not j["error"], j
    proj = c.get(f"/api/vanished/{pid}").get_json()["project"]
    assert proj["towns"][1]["assign"]["3"] == "B2"                       # your choice survives re-matching
    cues_src = open(P.path(P.load(pid), "cues.py")).read()
    assert "'B2'" in cues_src
