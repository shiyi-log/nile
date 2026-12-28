"""管理员登录只使用虚构凭据与隔离状态目录。"""

import os
import time
from unittest.mock import Mock

import bcrypt
from fastapi.testclient import TestClient
import pytest
from starlette.datastructures import State

from scripts import web, web_auth

ORIGIN = "https://faucet.example.com"
HEADERS = {"Origin": ORIGIN, "X-Nile-Client": "web"}
LOGIN = {"username": "nile_admin", "password": "fake-password-for-tests"}
ANONYMOUS = {"required": True, "authenticated": False, "username": None, "expiresAt": None}
PASSWORD_HASH = bcrypt.hashpw(LOGIN["password"].encode(), bcrypt.gensalt(4)).replace(b"$2b$", b"$2y$").decode()


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(web.faucet, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(web, "ADDRESS_FILE", tmp_path / "addresses.txt")
    monkeypatch.setattr(web, "_ADMIN_HASH", None)
    monkeypatch.setattr(web.app, "state", State())
    for name in ("NILE_ALLOWED_HOSTS", "NILE_TRUST_PROXY", "NILE_PUBLIC_ORIGINS", "NILE_ADMIN_PASSWORD_HASH"):
        monkeypatch.delenv(name, raising=False)
    blocked = Mock(side_effect=AssertionError("管理员测试不应访问外部系统"))
    monkeypatch.setattr(web, "run_claim", blocked)
    monkeypatch.setattr(web, "TronReadonlyClient", blocked)
    monkeypatch.setattr(web.web_telegram.login, "send_code", blocked)
    monkeypatch.setattr("subprocess.run", blocked)
    monkeypatch.setattr("socket.create_connection", blocked)
    yield
    blocked.assert_not_called()


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("NILE_ALLOWED_HOSTS", "faucet.example.com,other.example.com,127.0.0.1")
    monkeypatch.setenv("NILE_PUBLIC_ORIGINS", ORIGIN + ",https://other.example.com")
    monkeypatch.setenv("NILE_ADMIN_PASSWORD_HASH", PASSWORD_HASH)
    monkeypatch.setenv("NILE_TRUST_PROXY", "1")


@pytest.fixture
def client(configured):
    with TestClient(web.app, base_url=ORIGIN, headers=HEADERS) as session:
        yield session


def test_local_mode_remains_available_without_sign_in():
    with TestClient(web.app, base_url="http://127.0.0.1:2250") as local:
        assert local.get("/api/auth/session").json() == {**ANONYMOUS, "required": False, "authenticated": True}
        assert local.get("/api/state").status_code == 200
        assert local.get("/healthz").status_code == 200


@pytest.mark.parametrize("setting,value", [
    ("NILE_ALLOWED_HOSTS", "localhost,server.example.com"),
    ("NILE_PUBLIC_ORIGINS", ORIGIN),
    ("NILE_TRUST_PROXY", "1"),
    ("NILE_ADMIN_PASSWORD_HASH", ""),
    ("NILE_ADMIN_PASSWORD_HASH", "private-detail"),
])
def test_invalid_public_config_rejected_before_scheduler(monkeypatch, setting, value):
    monkeypatch.setenv(setting, value)
    scheduled = Mock()
    monkeypatch.setattr(web, "_run_due", scheduled)
    with pytest.raises(RuntimeError, match="bcrypt") as exc:
        with TestClient(web.app):
            pytest.fail("错误配置不应进入服务状态")
    assert "private-detail" not in str(exc.value)
    scheduled.assert_not_called()


@pytest.mark.parametrize("method,path", [
    ("GET", "/healthz"), ("GET", "/api/state"), ("GET", "/api/history"), ("GET", "/api/schedule"),
    ("GET", "/api/telegram/status"), ("GET", "/api/auth/session/"), ("GET", "/api/%73tate"),
    ("GET", "/assets/%2e%2e/api/state"), ("GET", "/api//state"), ("GET", "/api/state/"),
    ("HEAD", "/api/history"), ("POST", "/api/preview"), ("POST", "/api/check"), ("POST", "/api/claim"),
    ("POST", "/api/cooldown"), ("POST", "/api/preflight"), ("POST", "/api/history/clear"),
    ("POST", "/api/schedule"), ("POST", "/api/schedule/cancel"), ("POST", "/api/telegram/settings"),
    ("POST", "/api/telegram/start"), ("POST", "/api/telegram/verify"), ("POST", "/api/telegram/password"),
    ("POST", "/api/telegram/cancel"), ("POST", "/api/telegram/bind"),
])
def test_protected_routes_fail_closed(client, method, path):
    kwargs = {"json": {}} if method == "POST" else {}
    response = client.request(method, path, headers={"Authorization": "Basic dummy"}, **kwargs)
    assert response.status_code == 401
    assert "WWW-Authenticate" not in response.headers
    assert response.headers["Cache-Control"] == "no-store"
    assert not web.faucet.STATE_DIR.exists()


def test_internal_health_only(client):
    headers = {"Host": "127.0.0.1:2250"}
    assert client.get("/healthz", headers=headers).json() == {"status": "ok"}
    assert client.get("/api/state", headers=headers).status_code == 403
    assert client.get("/healthz", headers={"Host": "outside.example"}).status_code == 403


@pytest.mark.skipif(not (web.DIST / "index.html").is_file(), reason="需要先构建前端")
def test_login_shell_and_static_assets_are_public_without_browser_challenge(client):
    for path in ["/login", "/", "/index.html", "/drop.svg"]:
        response = client.get(path)
        assert response.status_code == 200
        assert "WWW-Authenticate" not in response.headers
    for path in (web.DIST / "assets").iterdir():
        if path.suffix in {".css", ".js"}:
            assert client.get("/assets/" + path.name).status_code == 200


def test_new_process_session_store_invalidates_earlier_cookies(configured, monkeypatch):
    with TestClient(web.app, base_url=ORIGIN, headers=HEADERS) as first:
        assert first.post("/api/auth/login", json=LOGIN).status_code == 200
        token = first.cookies[web_auth.COOKIE]
    monkeypatch.setenv("NILE_ADMIN_PASSWORD_HASH", PASSWORD_HASH)
    with TestClient(web.app, base_url=ORIGIN, headers=HEADERS) as restarted:
        response = restarted.get("/api/auth/session", headers={"Cookie": f"{web_auth.COOKIE}={token}"})
        assert response.json() == ANONYMOUS


def test_login_rotate_expire_logout_and_replay(client, monkeypatch):
    assert "NILE_ADMIN_PASSWORD_HASH" not in os.environ
    assert client.get("/api/auth/session").json() == ANONYMOUS
    login = client.post("/api/auth/login", json=LOGIN)
    assert login.status_code == 200
    info = login.json()
    assert info["authenticated"] and info["required"] and info["username"] == LOGIN["username"]
    assert 0 < info["expiresAt"] - time.time() <= web_auth.SESSION_SECONDS
    assert LOGIN["password"] not in login.text and PASSWORD_HASH not in login.text
    cookie = login.headers["set-cookie"].lower()
    assert all(s in cookie for s in ("secure", "httponly", "samesite=strict", "path=/", "max-age="))
    assert "domain=" not in cookie
    first = client.cookies[web_auth.COOKIE]
    assert first not in login.text
    assert client.get("/api/auth/session").json() == info
    assert client.get("/api/state").status_code == 200
    assert client.get("/healthz").status_code == 200
    assert client.get("/api/state", headers={"Host": "other.example.com"}).status_code == 401
    assert client.post("/api/auth/login", json=LOGIN).status_code == 200
    second = client.cookies[web_auth.COOKIE]
    assert first != second
    assert client.get("/api/state", headers={"Cookie": f"{web_auth.COOKIE}={first}"}).status_code == 401
    logout = client.post("/api/auth/logout", json={})
    assert logout.json() == ANONYMOUS
    assert "Max-Age=0" in logout.headers["set-cookie"]
    assert client.get("/api/state", headers={"Cookie": f"{web_auth.COOKIE}={second}"}).status_code == 401
    assert client.post("/api/auth/logout", json={}).json() == ANONYMOUS
    expires = client.post("/api/auth/login", json=LOGIN).json()["expiresAt"]
    third = client.cookies[web_auth.COOKIE]
    monkeypatch.setattr(web_auth.time, "time", lambda: expires)
    assert client.get("/api/auth/session", headers={"Cookie": f"{web_auth.COOKIE}={third}"}).json() == ANONYMOUS


def test_previous_admin_username_rejected_with_correct_password(client):
    response = client.post("/api/auth/login", json=LOGIN | {"username": "admin"})
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    assert client.get("/api/auth/session").json() == ANONYMOUS


@pytest.mark.parametrize("now", [95.3, 78.7])
def test_wrong_credentials_and_rate_limit(client, monkeypatch, now):
    # 两组起点分别覆盖浮点数在整窗加减后向上、向下舍入。
    # 仅替换认证模块中的时钟，保留测试客户端及事件循环的正常调度。
    clock = Mock()
    start_ns = round(now * 1_000_000_000)
    clock.monotonic_ns.return_value = start_ns
    clock.time.side_effect = time.time
    monkeypatch.setattr(web_auth, "time", clock)
    login_path = "/api/auth/login"
    attempts = [
        LOGIN | {"username": "其他人"}, LOGIN | {"password": "private-detail"},
        LOGIN | {"password": "字" * 30}, LOGIN | {"password": ""}, LOGIN | {"username": "another"},
    ]
    messages = []
    for index, payload in enumerate(attempts):
        response = client.post(login_path, headers={"X-Forwarded-For": f"192.0.2.{index}, 192.0.2.150"}, json=payload)
        assert response.status_code == 401
        assert "Set-Cookie" not in response.headers and "WWW-Authenticate" not in response.headers
        assert "private-detail" not in response.text
        messages.append(response.json()["detail"])
    assert len(set(messages)) == 1
    limited = client.post(login_path, headers={"X-Forwarded-For": "192.0.2.150"}, json=LOGIN)
    assert limited.status_code == 429 and limited.headers["Retry-After"] == str(web_auth.WINDOW_SECONDS)
    deadline = start_ns + web_auth.WINDOW_SECONDS * 1_000_000_000
    for remaining, seconds in [(1_000_000_001, "2"), (1_000_000_000, "1"), (1, "1")]:
        clock.monotonic_ns.return_value = deadline - remaining
        response = client.post(login_path, headers={"X-Forwarded-For": "192.0.2.150"}, json=LOGIN)
        assert response.status_code == 429 and response.headers["Retry-After"] == seconds
    clock.monotonic_ns.return_value = deadline
    assert client.post(login_path, headers={"X-Forwarded-For": "192.0.2.150"}, json=LOGIN).status_code == 200


@pytest.mark.parametrize("headers", [
    {"Host": "outside.example.com"}, {"Origin": "null"}, {"Origin": "https://other.example.com"},
    {"Origin": "http://faucet.example.com"}, {"X-Nile-Client": "other"},
    {"X-Forwarded-Proto": "http"}, {"X-Forwarded-Proto": "https,http"},
])
def test_invalid_login_origin_or_headers(client, headers):
    login = client.post("/api/auth/login", json=LOGIN, headers=headers)
    assert login.status_code == 403 and "set-cookie" not in login.headers


def test_untrusted_forwarded_proto_not_used(configured, monkeypatch):
    monkeypatch.setenv("NILE_TRUST_PROXY", "0")
    with TestClient(web.app, base_url="http://faucet.example.com", headers=HEADERS) as client:
        response = client.post("/api/auth/login", json=LOGIN, headers={"X-Forwarded-Proto": "https"})
        assert response.status_code == 403


def test_logout_protected_by_origin(client):
    assert client.post("/api/auth/login", json=LOGIN).status_code == 200
    assert client.post("/api/auth/logout", json={}, headers={"Origin": "https://other.example.com"}).status_code == 403
    assert client.get("/api/state").status_code == 200


def test_auth_invalid_payload_is_private(client):
    response = client.post("/api/auth/login", json={"username": 1, "password": "private-detail"})
    assert response.status_code == 422 and "private-detail" not in response.text
    assert client.get("/api/auth/session").json() == ANONYMOUS
