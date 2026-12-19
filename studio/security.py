"""
Local-only guard.

The studio listens on localhost, but any website open in the same browser can
still send it requests: a "simple" text/plain POST needs no CORS preflight, so
without this a malicious page could start a run, change settings or publish to
the user's YouTube channel. DNS rebinding (attacker.com resolving to 127.0.0.1)
would also let that page read responses. Both are stopped here, for every
route present and future.
"""
import hmac
import os
import secrets
import time

from flask import jsonify, request, session, redirect

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


def _extra_hosts() -> set:
    """Extra hostnames allowed for remote use (STUDIO_ALLOWED_HOSTS=studio.example.com,...)."""
    raw = os.getenv("STUDIO_ALLOWED_HOSTS", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def _password() -> str:
    return os.getenv("STUDIO_PASSWORD", "")

_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

def _hostname(netloc: str) -> str:
    """'localhost:7070' → 'localhost', '[::1]:7070' → '[::1]'."""
    netloc = (netloc or "").strip().lower()
    if netloc.startswith("["):
        return netloc.split("]", 1)[0] + "]"
    return netloc.rsplit(":", 1)[0] if netloc.count(":") == 1 else netloc

def _same_origin(url: str) -> bool:
    """True when url (an Origin or Referer) is this studio itself."""
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and parts.netloc.lower() == request.host.lower()

def local_only():
    # DNS rebinding: a browser always sends the name it used in the Host header
    if _hostname(request.host) not in _LOCAL_HOSTS | _extra_hosts():
        return jsonify({"ok": False, "error": "YAAS only accepts requests to localhost."}), 403

    if request.method not in _WRITE_METHODS:
        return None
    # Browsers attach Origin to cross-site writes (Referer as a fallback); tools
    # like curl send neither and are allowed — they can't be driven by a webpage.
    origin = request.headers.get("Origin")
    if origin is not None:
        if not _same_origin(origin):          # includes the opaque "null" origin
            return jsonify({"ok": False, "error": "Cross-site request blocked."}), 403
    else:
        referer = request.headers.get("Referer")
        if referer and not _same_origin(referer):
            return jsonify({"ok": False, "error": "Cross-site request blocked."}), 403
    # A JSON body forces a CORS preflight, which a foreign page can't pass
    if request.method in ("POST", "PUT", "PATCH") and not request.is_json:
        return jsonify({"ok": False, "error": "Send requests as JSON."}), 415
    return None


# ── Remote use: password login ────────────────────────────────────────────────
# Only active when STUDIO_PASSWORD is set (the VPS setup does this). On a normal
# local install nothing changes. If remote hosts are allowed but no password is
# set, everything is refused rather than left open.

_OPEN_PATHS = ("/login", "/api/login", "/api/logout", "/static/", "/internal/busy")
_fails: dict = {}          # ip -> [timestamps of recent failures]
_MAX_FAILS, _WINDOW = 5, 600

LOGIN_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Sign in</title>
<style>body{font-family:system-ui,sans-serif;background:#0b0b14;color:#eee;display:grid;place-items:center;height:100vh;margin:0}
form{background:#15152a;padding:28px;border-radius:14px;width:min(320px,90vw);box-shadow:0 8px 30px #0008}
h1{font-size:18px;margin:0 0 16px}input,button{width:100%;box-sizing:border-box;padding:11px;border-radius:8px;border:1px solid #333;font-size:15px}
input{background:#0b0b14;color:#eee;margin-bottom:12px}button{background:#6366f1;color:#fff;border:0;cursor:pointer}
#e{color:#f87171;font-size:13px;min-height:18px;margin-top:10px}</style></head>
<body><form id="f"><h1>🎬 Faceless Studio</h1>
<input id="p" type="password" placeholder="Password" autofocus autocomplete="current-password">
<button>Sign in</button><div id="e"></div></form>
<script>f.onsubmit=async e=>{e.preventDefault();const r=await fetch("/api/login",{method:"POST",
headers:{"Content-Type":"application/json"},body:JSON.stringify({password:p.value})});
const d=await r.json().catch(()=>({}));if(r.ok&&d.ok)location="/";else e.textContent=d.error||"Failed"}</script></body></html>"""


def _secret_key() -> str:
    env = os.getenv("STUDIO_SECRET_KEY", "")
    if env:
        return env
    import config
    path = os.path.join(config.ROOT_DIR, ".secret_key")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        key = secrets.token_hex(32)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(key)
            os.chmod(path, 0o600)
        except OSError:
            pass
        return key


def _client_ip() -> str:
    # Caddy/nginx on the same machine set X-Forwarded-For; the app only listens on 127.0.0.1
    fwd = request.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() or request.remote_addr or "?")


def _locked(ip: str) -> bool:
    now = time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < _WINDOW]
    _fails[ip] = recent
    return len(recent) >= _MAX_FAILS


def auth_guard():
    pw = _password()
    if _extra_hosts() and not pw:
        return jsonify({"ok": False, "error": "Remote access needs STUDIO_PASSWORD to be set."}), 503
    if not pw or request.path.startswith(_OPEN_PATHS):
        return None
    if session.get("ok") is True:
        return None
    if request.path.startswith("/api/") or request.path in ("/video", "/captions"):
        return jsonify({"ok": False, "error": "Not signed in."}), 401
    return redirect("/login")


def init_app(app):
    app.secret_key = _secret_key()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("STUDIO_HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=30 * 24 * 3600,
    )
    app.before_request(local_only)
    app.before_request(auth_guard)

    @app.route("/login")
    def login_page():
        return LOGIN_PAGE

    @app.route("/api/login", methods=["POST"])
    def api_login():
        pw = _password()
        if not pw:
            return jsonify({"ok": True})          # no password configured: nothing to sign in to
        ip = _client_ip()
        if _locked(ip):
            return jsonify({"ok": False, "error": "Too many attempts. Try again in 10 minutes."}), 429
        given = str((request.get_json(silent=True) or {}).get("password", ""))
        if hmac.compare_digest(given.encode(), pw.encode()):
            _fails.pop(ip, None)
            session.permanent = True
            session["ok"] = True
            return jsonify({"ok": True})
        _fails.setdefault(ip, []).append(time.time())
        time.sleep(1)
        return jsonify({"ok": False, "error": "Wrong password."}), 401

    @app.route("/internal/busy")
    def internal_busy():
        """For the auto-update script on the same machine: is a render or upload running?
        Refused for anything that came through the web proxy (it sets X-Forwarded-For)."""
        if request.remote_addr not in ("127.0.0.1", "::1") or "X-Forwarded-For" in request.headers:
            return jsonify({"ok": False}), 403
        from studio.state import state
        return jsonify({"busy": bool(state.get("running") or state.get("uploading"))})

    @app.route("/api/logout", methods=["POST"])
    def api_logout():
        session.clear()
        return jsonify({"ok": True})
