"""Remote use on a VPS: password login, allowed hosts, busy check for the auto-updater."""
import pytest

import gui
from studio import security

HOST = "studio.example.com"


@pytest.fixture
def client(monkeypatch):
    gui.app.config["TESTING"] = True
    security._fails.clear()
    monkeypatch.setattr(security.time, "sleep", lambda s: None)
    return gui.app.test_client()


def remote(monkeypatch, password="correct-horse-1"):
    monkeypatch.setenv("STUDIO_ALLOWED_HOSTS", HOST)
    if password:
        monkeypatch.setenv("STUDIO_PASSWORD", password)
    else:
        monkeypatch.delenv("STUDIO_PASSWORD", raising=False)


def test_local_install_is_unchanged_without_password(client, monkeypatch):
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
    monkeypatch.delenv("STUDIO_ALLOWED_HOSTS", raising=False)
    assert client.get("/").status_code == 200
    assert client.get("/", headers={"Host": HOST}).status_code == 403      # still localhost-only


def test_remote_hosts_without_password_are_refused(client, monkeypatch):
    remote(monkeypatch, password=None)
    r = client.get("/", headers={"Host": HOST})
    assert r.status_code == 503


def test_page_and_api_need_login(client, monkeypatch):
    remote(monkeypatch)
    h = {"Host": HOST}
    r = client.get("/", headers=h)
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")
    assert client.get("/api/settings", headers=h).status_code == 401
    assert client.get("/video", headers=h).status_code == 401
    assert client.post("/api/save-settings", headers=h, json={}).status_code == 401
    assert b"Sign in" in client.get("/login", headers=h).data
    assert client.get("/static/app.css", headers=h).status_code == 200


def test_other_hosts_still_blocked_in_remote_mode(client, monkeypatch):
    remote(monkeypatch)
    assert client.get("/login", headers={"Host": "evil.example"}).status_code == 403


def test_wrong_password_then_right_password(client, monkeypatch):
    remote(monkeypatch)
    h = {"Host": HOST, "Origin": f"http://{HOST}"}
    assert client.post("/api/login", headers=h, json={"password": "nope"}).status_code == 401
    assert client.get("/api/settings", headers={"Host": HOST}).status_code == 401
    assert client.post("/api/login", headers=h, json={"password": "correct-horse-1"}).get_json()["ok"] is True
    assert client.get("/", headers={"Host": HOST}).status_code == 200
    assert client.get("/api/settings", headers={"Host": HOST}).status_code == 200
    client.post("/api/logout", headers=h, json={})
    assert client.get("/api/settings", headers={"Host": HOST}).status_code == 401


def test_login_from_another_site_is_blocked(client, monkeypatch):
    remote(monkeypatch)
    r = client.post("/api/login", headers={"Host": HOST, "Origin": "https://evil.example"},
                    json={"password": "correct-horse-1"})
    assert r.status_code == 403


def test_too_many_wrong_passwords_lock_the_ip_out(client, monkeypatch):
    remote(monkeypatch)
    h = {"Host": HOST, "Origin": f"http://{HOST}", "X-Forwarded-For": "9.9.9.9"}
    for _ in range(5):
        assert client.post("/api/login", headers=h, json={"password": "bad"}).status_code == 401
    assert client.post("/api/login", headers=h, json={"password": "correct-horse-1"}).status_code == 429
    other = {**h, "X-Forwarded-For": "8.8.8.8"}
    assert client.post("/api/login", headers=other, json={"password": "correct-horse-1"}).status_code == 200


def test_busy_endpoint_is_for_the_local_updater_only(client, monkeypatch):
    remote(monkeypatch)
    from studio.state import state
    monkeypatch.setitem(state, "running", False)
    local = {"Host": "127.0.0.1:7070"}
    assert client.get("/internal/busy", headers=local, environ_base={"REMOTE_ADDR": "127.0.0.1"}).get_json() == {"busy": False}
    monkeypatch.setitem(state, "running", True)
    assert client.get("/internal/busy", headers=local, environ_base={"REMOTE_ADDR": "127.0.0.1"}).get_json() == {"busy": True}
    via_proxy = {**local, "X-Forwarded-For": "1.2.3.4"}
    assert client.get("/internal/busy", headers=via_proxy, environ_base={"REMOTE_ADDR": "127.0.0.1"}).status_code == 403
    assert client.get("/internal/busy", headers=local, environ_base={"REMOTE_ADDR": "5.6.7.8"}).status_code == 403
