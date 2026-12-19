"""
LLM fallback chain — used when Gemini has no key or every Gemini model is
out of quota. All of them speak the OpenAI chat-completions format.

  custom        your own OpenAI-compatible endpoint (e.g. a FreeLLMAPI router)
  groq          free key   · very fast Llama models
  openrouter    free key   · ":free" community models
  pollinations  keyless    · last resort so the pipeline never dead-ends

If config.CUSTOM_LLM_FIRST is on, the custom endpoint is tried before Gemini
(see agents/gemini_client.py) and is left out of this fallback chain.
"""
import time

import config
from apis.http import post_json


def _real_key(value: str) -> bool:
    return bool(value) and not value.upper().startswith("YOUR_")


def custom_url() -> str:
    """Full chat-completions URL for CUSTOM_LLM_URL, or "" when not configured."""
    base = (getattr(config, "CUSTOM_LLM_URL", "") or "").strip().rstrip("/")
    if not base:
        return ""
    if not base.startswith(("http://", "https://")):
        return ""
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def custom_provider():
    """(name, url, model, headers) for the custom endpoint, or None."""
    url = custom_url()
    if not url:
        return None
    key = getattr(config, "CUSTOM_LLM_API_KEY", "") or ""
    headers = {"Authorization": f"Bearer {key}"} if _real_key(key) else {}
    model = (getattr(config, "CUSTOM_LLM_MODEL", "") or "auto").strip()
    return ("custom", url, model, headers)


def providers(include_custom: bool = True) -> list:
    """(name, url, model, headers) for each usable fallback, in order."""
    out = []
    custom = custom_provider() if include_custom else None
    if custom and not getattr(config, "CUSTOM_LLM_FIRST", False):
        out.append(custom)
    groq = getattr(config, "GROQ_API_KEY", "")
    if _real_key(groq):
        out.append(("groq", "https://api.groq.com/openai/v1/chat/completions",
                    getattr(config, "GROQ_MODEL", "llama-3.3-70b-versatile"),
                    {"Authorization": f"Bearer {groq}"}))
    orouter = getattr(config, "OPENROUTER_API_KEY", "")
    if _real_key(orouter):
        out.append(("openrouter", "https://openrouter.ai/api/v1/chat/completions",
                    getattr(config, "OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"),
                    {"Authorization": f"Bearer {orouter}",
                     "HTTP-Referer": "https://github.com/raunakpatil/youtube-agentic-ai-studio",
                     "X-Title": "YT Agentic Studio"}))
    if getattr(config, "KEYLESS_LLM_FALLBACK", True):
        out.append(("pollinations", "https://text.pollinations.ai/openai", "openai", {}))
    return out


def chat(prompt: str, temperature: float = 0.9, chain: list | None = None) -> str:
    errors = []
    for name, url, model, headers in (chain if chain is not None else providers()):
        for attempt in range(3):
            try:
                print(f"   → Fallback LLM: {name} ({model})…")
                d = post_json(url, {
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": temperature,
                }, timeout=180, headers=headers)
                text = (d["choices"][0]["message"].get("content") or "").strip()
                if text:
                    return text
                errors.append(f"{name}: empty response")
                break
            except Exception as e:
                msg = str(e)
                # Free tiers rate-limit bursts (Pollinations answers 402/429) — back off and retry
                if attempt < 2 and any(c in msg for c in ("402", "429", "503", "Max retries",
                                                           "NameResolution", "timed out", "Connection")):
                    wait = 20 * (attempt + 1)
                    print(f"   ⚠ {name} is rate-limiting — retrying in {wait}s…")
                    time.sleep(wait)
                    continue
                print(f"   ⚠ {name} failed: {msg[:160]}")
                errors.append(f"{name}: {msg[:160]}")
                break
    raise RuntimeError("All fallback LLMs failed — " + " | ".join(errors or ["none configured"]))
