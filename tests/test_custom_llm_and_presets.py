"""Custom OpenAI-compatible endpoint, provider order and niche presets."""
import pytest

import config
import gui
from agents import gemini_client
from apis import llm
from studio import presets

LOCAL = {"Host": "localhost:7070"}


@pytest.fixture(autouse=True)
def _restore_config():
    names = ["CUSTOM_LLM_URL", "CUSTOM_LLM_MODEL", "CUSTOM_LLM_FIRST", "CUSTOM_LLM_API_KEY",
             "GROQ_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "KEYLESS_LLM_FALLBACK"]
    saved = {k: getattr(config, k) for k in names}
    yield
    for k, v in saved.items():
        setattr(config, k, v)


@pytest.fixture
def restore_settings():
    saved = {k: getattr(config, k) for k in config.USER_SETTINGS}
    yield
    for k, v in saved.items():
        setattr(config, k, v)


def _clean(monkeypatch, **kw):
    base = dict(CUSTOM_LLM_URL="", CUSTOM_LLM_MODEL="auto", CUSTOM_LLM_FIRST=False,
                CUSTOM_LLM_API_KEY="", GROQ_API_KEY="", OPENROUTER_API_KEY="",
                GEMINI_API_KEY="", KEYLESS_LLM_FALLBACK=True)
    base.update(kw)
    for k, v in base.items():
        monkeypatch.setattr(config, k, v, raising=False)


def test_custom_url_gets_chat_completions_appended(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1/")
    assert llm.custom_url() == "https://ai.example.com/v1/chat/completions"
    monkeypatch.setattr(config, "CUSTOM_LLM_URL", "https://ai.example.com/v1/chat/completions")
    assert llm.custom_url() == "https://ai.example.com/v1/chat/completions"


@pytest.mark.parametrize("bad", ["", "  ", "ai.example.com/v1", "ftp://x/y", "javascript:alert(1)"])
def test_bad_custom_url_is_ignored(monkeypatch, bad):
    _clean(monkeypatch, CUSTOM_LLM_URL=bad)
    assert llm.custom_url() == ""
    assert llm.custom_provider() is None
    assert [p[0] for p in llm.providers()] == ["pollinations"]


def test_custom_endpoint_is_first_fallback_by_default(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1", GROQ_API_KEY="gsk_real_key_123")
    names = [p[0] for p in llm.providers()]
    assert names == ["custom", "groq", "pollinations"]


def test_custom_first_removes_it_from_fallbacks(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1", CUSTOM_LLM_FIRST=True)
    assert [p[0] for p in llm.providers()] == ["pollinations"]
    assert llm.custom_provider()[0] == "custom"


def test_custom_key_becomes_bearer_header(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1", CUSTOM_LLM_API_KEY="secret-key-1",
           CUSTOM_LLM_MODEL="my-model")
    name, url, model, headers = llm.custom_provider()
    assert model == "my-model" and headers == {"Authorization": "Bearer secret-key-1"}
    monkeypatch.setattr(config, "CUSTOM_LLM_API_KEY", "")
    assert llm.custom_provider()[3] == {}                 # keyless endpoints work too


def test_chat_posts_openai_format_to_custom_endpoint(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1", CUSTOM_LLM_API_KEY="k1234567")
    seen = {}

    def fake_post(url, payload, timeout, headers):
        seen.update(url=url, payload=payload, headers=headers)
        return {"choices": [{"message": {"content": " hello "}}]}
    monkeypatch.setattr(llm, "post_json", fake_post)
    assert llm.chat("hi", chain=[llm.custom_provider()]) == "hello"
    assert seen["url"] == "https://ai.example.com/v1/chat/completions"
    assert seen["payload"]["messages"] == [{"role": "user", "content": "hi"}]
    assert seen["headers"]["Authorization"] == "Bearer k1234567"


def test_generate_uses_custom_first_then_falls_back(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1", CUSTOM_LLM_FIRST=True)
    calls = []

    def fake_post(url, payload, timeout, headers):
        calls.append(url)
        if "ai.example.com" in url:
            raise RuntimeError("500 boom")
        return {"choices": [{"message": {"content": "from fallback"}}]}
    monkeypatch.setattr(llm, "post_json", fake_post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    assert gemini_client.generate("x") == "from fallback"
    assert calls[0].startswith("https://ai.example.com") and "pollinations" in calls[-1]


def test_generate_returns_custom_answer_without_touching_others(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1", CUSTOM_LLM_FIRST=True)
    calls = []

    def fake_post(url, payload, timeout, headers):
        calls.append(url)
        return {"choices": [{"message": {"content": "custom says hi"}}]}
    monkeypatch.setattr(llm, "post_json", fake_post)
    assert gemini_client.generate("x") == "custom says hi"
    assert len(calls) == 1 and gemini_client.last_provider == "custom"


def test_generate_without_custom_first_still_uses_fallback_chain(monkeypatch):
    _clean(monkeypatch, CUSTOM_LLM_URL="https://ai.example.com/v1")
    monkeypatch.setattr(llm, "post_json",
                        lambda url, payload, timeout, headers: {"choices": [{"message": {"content": "ok"}}]})
    assert gemini_client.generate("x") == "ok"


# ── presets ───────────────────────────────────────────────────────────────────

VOICES_WITH_WORD_SYNC = {"en-US-AndrewNeural", "en-GB-LibbyNeural"}


def test_presets_are_complete_and_valid():
    assert len(presets.PRESETS) >= 5
    ids = [p["id"] for p in presets.PRESETS]
    assert len(ids) == len(set(ids))
    for p in presets.PRESETS:
        assert p["name"] and len(p["description"]) > 80
        assert p["thumb_style"] in {"impact", "cinematic", "split", "studio"}
        assert p["voice_id"] in VOICES_WITH_WORD_SYNC


def test_preset_values_are_accepted_as_settings():
    for p in presets.PRESETS:
        assert config._valid_setting("CHANNEL_DESCRIPTION", p["description"])
        assert config._valid_setting("THUMB_STYLE", p["thumb_style"])
        assert config._valid_setting("VOICE_ID", p["voice_id"])


def test_presets_endpoint_and_html_voice_options():
    got = gui.app.test_client().get("/api/presets", headers=LOCAL).get_json()
    assert [p["id"] for p in got["presets"]] == [p["id"] for p in presets.PRESETS]
    html = open("studio/templates/index.html", encoding="utf-8").read()
    for p in presets.PRESETS:
        assert f'value="{p["voice_id"]}"' in html
        assert f'value="{p["thumb_style"]}"' in html


def test_new_settings_round_trip_through_the_api(tmp_path, monkeypatch, restore_settings):
    monkeypatch.setattr(config, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    env = {}
    monkeypatch.setattr(config, "save_env", env.update)       # never touch the real .env
    c = gui.app.test_client()
    r = c.post("/api/save-settings", headers=LOCAL, json={
        "custom_llm_url": "https://ai.example.com/v1", "custom_llm_model": "m1",
        "custom_llm_first": True, "watermark_text": "mine.com", "custom_llm_key": "abcdef123456"})
    assert r.get_json()["ok"] is True
    got = c.get("/api/settings", headers=LOCAL).get_json()
    assert got["custom_llm_url"] == "https://ai.example.com/v1" and got["custom_llm_first"] is True
    assert got["watermark_text"] == "mine.com"
    assert got["custom_llm_key"].startswith("••••") and "abcdef" not in got["custom_llm_key"]
    assert env == {"CUSTOM_LLM_API_KEY": "abcdef123456"}
    assert "abcdef" not in (tmp_path / "settings.json").read_text()      # secrets never in settings.json


# ── Gemini-only setup ─────────────────────────────────────────────────────────

class _FakeResp:
    def __init__(self, text): self.text = text


class _FakeModels:
    def __init__(self, behaviour): self.behaviour, self.calls = behaviour, []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        out = self.behaviour(model)
        if isinstance(out, Exception):
            raise out
        return _FakeResp(out)


class _FakeClient:
    def __init__(self, behaviour): self.models = _FakeModels(behaviour)


def _gemini_only(monkeypatch, behaviour):
    for k, v in dict(GEMINI_API_KEY="AIza-test-key-1234567", GROQ_API_KEY="", OPENROUTER_API_KEY="",
                     CUSTOM_LLM_URL="", CUSTOM_LLM_FIRST=False, KEYLESS_LLM_FALLBACK=False,
                     GEMINI_MODEL="gemini-3.8-flash").items():
        monkeypatch.setattr(config, k, v, raising=False)
    client = _FakeClient(behaviour)
    monkeypatch.setattr(gemini_client, "_get_client", lambda: client)
    monkeypatch.setattr(gemini_client.time, "sleep", lambda s: None)
    return client


def test_default_model_is_first_free_tier_model_and_in_the_ui():
    assert config.DEFAULTS["GEMINI_MODEL"] == "gemini-3.8-flash"
    assert gemini_client.build_chain(config.DEFAULTS["GEMINI_MODEL"])[0] == "gemini-3.8-flash"
    html = open("studio/templates/index.html", encoding="utf-8").read()
    block = html[html.index('id="s-gemini_model"'):]
    block = block[:block.index("</select>")]
    import re
    for m in re.findall(r'value="([^"]+)"', block):
        assert m in gemini_client._ALL_MODELS


def test_gemini_only_uses_one_call_when_it_works(monkeypatch):
    client = _gemini_only(monkeypatch, lambda m: " script text ")
    assert gemini_client.generate("write") == "script text"
    assert client.models.calls == ["gemini-3.8-flash"] and gemini_client.last_provider == "gemini-3.8-flash"


def test_gemini_only_skips_retired_models(monkeypatch):
    def behaviour(model):
        return Exception("404 NOT_FOUND model") if model in ("gemini-3.8-flash", "gemini-3.6-flash") else "ok"
    client = _gemini_only(monkeypatch, behaviour)
    assert gemini_client.generate("write") == "ok"
    assert client.models.calls == ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def test_gemini_only_moves_on_after_quota_errors(monkeypatch):
    def behaviour(model):
        return Exception("429 RESOURCE_EXHAUSTED") if model == "gemini-3.8-flash" else "ok"
    client = _gemini_only(monkeypatch, behaviour)
    assert gemini_client.generate("write") == "ok"
    assert client.models.calls[:4] == ["gemini-3.8-flash"] * 3 + ["gemini-3.6-flash"]


def test_bad_key_is_reported_not_swallowed(monkeypatch):
    _gemini_only(monkeypatch, lambda m: Exception("400 API_KEY_INVALID"))
    with pytest.raises(Exception, match="API_KEY_INVALID"):
        gemini_client.generate("write")
