"""网页独立登录的离线测试，登录资料和模拟账号全部位于临时目录。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from telethon import errors

from scripts import telegram_account_login as login
from scripts import web, web_telegram
from scripts.telegram_secrets import TelegramSecretBox

ORIGIN = "http://127.0.0.1:2890"
API = {"apiId": "12345678", "apiHash": "ab" * 16}
START = {"phone": "+12025550123", "replace": False}
CODE = "90372"
PASSWORD = "fixture-password"
SIGNED_IN = {"session_string": "fixture-session", "user": SimpleNamespace(id=501, bot=False)}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web.faucet, "STATE_DIR", tmp_path / "config")
    monkeypatch.setattr(web_telegram, "session", web_telegram.LoginSession())
    blocked = Mock(side_effect=AssertionError("测试不应创建真实客户端或调用 Bot"))
    monkeypatch.setattr(login, "_client", blocked)
    monkeypatch.setattr(web.faucet, "_bot_request", blocked)
    monkeypatch.setattr(login, "send_code", AsyncMock(return_value=("fixture-hash", "fixture-pending")))
    monkeypatch.setattr(login, "sign_in_code", AsyncMock(return_value={**SIGNED_IN, "requires_password": False}))
    monkeypatch.setattr(login, "sign_in_password", AsyncMock(return_value=SIGNED_IN))
    with TestClient(
        web.app, base_url=ORIGIN + "/api/telegram/",
        headers={"Origin": ORIGIN, "X-Nile-Client": "web"},
    ) as session:
        yield session
    blocked.assert_not_called()


def assert_private(text):
    for item in (*API.values(), START["phone"], PASSWORD, CODE, "fixture-", "private-detail"):
        assert item not in text


def post(client, endpoint, payload, status=200):
    response = client.post(endpoint, json=payload)
    assert response.status_code == status
    assert_private(response.text)
    data = response.json()
    if status != 200:
        assert set(data) == {"detail"} and isinstance(data["detail"], str) and data["detail"]
    return data


def start(client):
    post(client, "settings", API)
    result = post(client, "start", START)
    assert set(result) == {"step", "flow"} and result["step"] == "code"
    assert isinstance(result["flow"], str) and result["flow"]
    return result["flow"]


def test_save_settings_and_sign_in(client):
    assert client.get("status").json() == {"configured": False, "loggedIn": False, "apiIdHint": None}
    post(client, "start", START, 409)
    login.send_code.assert_not_awaited()
    flow = start(client)
    status = client.get("status").json()
    assert status["configured"] and not status["loggedIn"]
    assert len(status["apiIdHint"]) == 7 and status["apiIdHint"].endswith("678")
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "done"}
    assert client.get("status").json() == {**status, "loggedIn": True}
    post(client, "verify", {"flow": flow, "code": CODE}, 410)
    login.sign_in_code.assert_awaited_once()
    login.sign_in_password.assert_not_awaited()

    state = web.faucet.STATE_DIR
    for path in (state / "telegram-api.enc", state / "telegram.enc", state / "telegram.key"):
        assert path.stat().st_mode & 0o777 == 0o600
        assert_private(path.read_text())
    profile = state / "telegram.enc"
    box = TelegramSecretBox(state / "telegram.key", profile)
    assert json.loads(box.decrypt(profile.read_text())) == [int(API["apiId"]), API["apiHash"], 501, "fixture-session"]


def test_reuse_cli_settings_and_preserve_old_profile_until_password_accepted(client):
    state = web.faucet.STATE_DIR
    state.mkdir()
    profile = state / "telegram.enc"
    box = TelegramSecretBox(state / "telegram.key", profile)
    old = box.encrypt(json.dumps([int(API["apiId"]), API["apiHash"], 502, "fixture-old"]))
    profile.write_text(old)
    assert client.get("status").json()["configured"] is True
    post(client, "start", START, 409)
    login.send_code.assert_not_awaited()
    flow = post(client, "start", {**START, "replace": True})["flow"]
    login.sign_in_code.return_value = {"requires_password": True, "user": None, "session_string": "fixture-2fa"}
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "password"}
    post(client, "verify", {"flow": flow, "code": CODE}, 409)
    login.sign_in_password.side_effect = [errors.PasswordHashInvalidError(request=None), SIGNED_IN]
    payload = {"flow": flow, "password": PASSWORD}
    post(client, "password", payload, 422)
    assert profile.read_text() == old
    assert post(client, "password", payload) == {"step": "done"}
    assert json.loads(box.decrypt(profile.read_text()))[2:] == [501, "fixture-session"]


@pytest.mark.parametrize("endpoint,payload", [
    ("settings", {**API, "apiId": 123}), ("settings", {**API, "apiId": "0"}),
    ("settings", {**API, "apiHash": "private-detail"}), ("settings", {**API, "extra": PASSWORD}),
    ("start", {**START, "phone": "private-detail"}), ("start", {**START, "replace": 1}),
])
def test_reject_invalid_input_before_connecting(client, endpoint, payload):
    post(client, endpoint, payload, 422)
    login.send_code.assert_not_awaited()


def test_settings_require_same_origin(client):
    response = client.post("settings", json=API, headers={"Origin": "http://localhost:2890"})
    assert response.status_code == 403
    assert_private(response.text)
    assert client.get("status").json()["configured"] is False


def test_cancel_drops_pending_login_and_limits_new_codes(client):
    flow = start(client)
    post(client, "start", START, 409)
    post(client, "password", {"flow": flow, "password": PASSWORD}, 409)
    assert post(client, "cancel", {"flow": flow}) == {"ok": True}
    post(client, "verify", {"flow": flow, "code": CODE}, 410)
    post(client, "start", START, 429)
    login.send_code.assert_awaited_once()
    login.sign_in_code.assert_not_awaited()
    login.sign_in_password.assert_not_awaited()


def test_invalid_code_attempts_are_bounded(client):
    flow = start(client)
    for invalid in ("123", "123456789", "abcd", 12345):
        post(client, "verify", {"flow": flow, "code": invalid}, 422)
    login.sign_in_code.assert_not_awaited()
    login.sign_in_code.side_effect = errors.PhoneCodeInvalidError(request=None)
    for status in (422, 422, 429, 410):
        post(client, "verify", {"flow": flow, "code": CODE}, status)
    assert login.sign_in_code.await_count == 3
    assert not (web.faucet.STATE_DIR / "telegram.enc").exists()


def test_expired_code_ends_flow(client):
    flow = start(client)
    login.sign_in_code.side_effect = errors.PhoneCodeExpiredError(request=None)
    for _ in range(2):
        post(client, "verify", {"flow": flow, "code": CODE}, 410)
    login.sign_in_code.assert_awaited_once()


@pytest.mark.parametrize("error,status", [
    (OSError("private-detail"), 502), (errors.FloodWaitError(request=None, capture=60), 429),
])
def test_send_failure_does_not_expose_details(client, error, status):
    post(client, "settings", API)
    login.send_code.side_effect = error
    post(client, "start", START, status)
    assert not (web.faucet.STATE_DIR / "telegram.enc").exists()


def test_respects_cli_lock(client):
    post(client, "settings", API)
    with web.faucet._locked():
        post(client, "start", START, 409)
    login.send_code.assert_not_awaited()


def test_local_expiry_drops_the_flow(client, monkeypatch):
    monkeypatch.setattr(web_telegram, "FLOW_SECONDS", 0)
    flow = start(client)
    post(client, "verify", {"flow": flow, "code": CODE}, 410)
    login.sign_in_code.assert_not_awaited()


def test_missing_key_preserves_encrypted_settings(client):
    post(client, "settings", API)
    state = web.faucet.STATE_DIR
    encrypted = (state / "telegram-api.enc").read_bytes()
    (state / "telegram.key").unlink()
    post(client, "settings", API, 500)
    assert (state / "telegram-api.enc").read_bytes() == encrypted
    assert not (state / "telegram.key").exists()


def test_cli_login_while_waiting_for_code_takes_priority(client):
    flow = start(client)
    state = web.faucet.STATE_DIR
    profile = state / "telegram.enc"
    box = TelegramSecretBox(state / "telegram.key", profile)
    newer = box.encrypt(json.dumps([int(API["apiId"]), API["apiHash"], 502, "fixture-cli"]))
    profile.write_text(newer)
    post(client, "verify", {"flow": flow, "code": CODE}, 409)
    assert profile.read_text() == newer
    login.sign_in_code.assert_not_awaited()


def test_login_and_claim_share_the_web_lock(client, monkeypatch):
    with web.CLAIM_LOCK:
        post(client, "settings", API, 409)
    flow = start(client)
    with web.CLAIM_LOCK:
        post(client, "verify", {"flow": flow, "code": CODE}, 409)
    login.sign_in_code.assert_not_awaited()
    post(client, "settings", API, 409)
    blocked = Mock(side_effect=AssertionError("等待登录确认时不能发起领取"))
    monkeypatch.setattr(web, "run_claim", blocked)
    payload = {
        "network": "nile", "address": "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm",
        "asset": "trx", "botAccount": 1, "below": None, "confirmed": True,
    }
    assert client.post(ORIGIN + "/api/claim", json=payload).status_code == 409
    blocked.assert_not_called()
    post(client, "cancel", {"flow": flow})


def test_new_settings_leave_current_login_untouched(client):
    flow = start(client)
    post(client, "verify", {"flow": flow, "code": CODE})
    profile = web.faucet.STATE_DIR / "telegram.enc"
    current = profile.read_bytes()
    changed = {"apiId": "23456789", "apiHash": "cd" * 16}
    saved = post(client, "settings", changed)
    assert saved["loggedIn"] and saved["apiIdHint"].endswith("789")
    assert changed["apiHash"] not in json.dumps(saved)
    assert profile.read_bytes() == current


def test_reject_bot_identity_and_discard_flow(client, caplog):
    flow = start(client)
    login.sign_in_code.return_value = {**SIGNED_IN, "user": SimpleNamespace(id=123, bot=True)}
    post(client, "verify", {"flow": flow, "code": CODE}, 502)
    assert not (web.faucet.STATE_DIR / "telegram.enc").exists()
    post(client, "verify", {"flow": flow, "code": CODE}, 410)
    assert_private(caplog.text)
    assert flow not in caplog.text


def test_foreign_flow_cannot_cancel_or_verify(client):
    flow = start(client)
    post(client, "cancel", {"flow": "different"}, 410)
    post(client, "verify", {"flow": "different", "code": CODE}, 410)
    login.sign_in_code.assert_not_awaited()
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "done"}
