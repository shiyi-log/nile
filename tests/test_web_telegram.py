"""网页独立登录的离线测试，登录资料和模拟账号全部位于临时目录。"""

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from telethon import errors

from scripts import telegram_account_login as login
from scripts import telegram_accounts, web, web_telegram
from scripts.telegram_secrets import TelegramSecretBox

ORIGIN = "http://127.0.0.1:2890"
API = {"apiId": "12345678", "apiHash": "ab" * 16}
START = {"phone": "+12025550123", "replace": False, "address": "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm", "label": ""}
CODE = "90372"
PASSWORD = "fixture-password"
SIGNED_IN = {"session_string": "fixture-session", "user": SimpleNamespace(id=501, bot=False)}
SECOND = {"session_string": "fixture-second", "user": SimpleNamespace(id=502, bot=False)}
ADDRESS = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"
OTHER = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
BIND = {"accountId": 1, "address": ADDRESS, "label": "主账号",
        "expectedAddress": ADDRESS, "expectedLabel": "主账号", "confirmed": True}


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
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "done", "accountId": 1}
    assert client.get("status").json() == {**status, "loggedIn": True}
    post(client, "verify", {"flow": flow, "code": CODE}, 410)
    login.sign_in_code.assert_awaited_once()
    login.sign_in_password.assert_not_awaited()

    state = web.faucet.STATE_DIR
    for path in (state / "telegram-api.enc", state / "telegram.enc", state / "telegram-accounts.enc", state / "telegram.key"):
        assert path.stat().st_mode & 0o777 == 0o600
        assert_private(path.read_text())
    profile = state / "telegram-accounts.enc"
    box = TelegramSecretBox(state / "telegram.key", profile)
    assert json.loads(box.decrypt(profile.read_text()))["accounts"][0]["user_id"] == 501


def test_reuse_cli_settings_and_preserve_old_profile_until_password_accepted(client):
    state = web.faucet.STATE_DIR
    state.mkdir()
    profile = state / "telegram.enc"
    box = TelegramSecretBox(state / "telegram.key", profile)
    old = box.encrypt(json.dumps([int(API["apiId"]), API["apiHash"], 502, "fixture-old"]))
    profile.write_text(old)
    assert client.get("status").json()["configured"] is True
    flow = post(client, "start", {"phone": START["phone"], "replace": True, "accountId": 1})["flow"]
    login.sign_in_code.return_value = {"requires_password": True, "user": None, "session_string": "fixture-2fa"}
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "password"}
    post(client, "verify", {"flow": flow, "code": CODE}, 409)
    login.sign_in_password.side_effect = [errors.PasswordHashInvalidError(request=None), SECOND]
    payload = {"flow": flow, "password": PASSWORD}
    post(client, "password", payload, 422)
    assert profile.read_text() == old
    assert post(client, "password", payload) == {"step": "done", "accountId": 1}
    assert json.loads(box.decrypt(profile.read_text()))[2:] == [502, "fixture-second"]


@pytest.fixture
def first_account(client, monkeypatch):
    post(client, "settings", API)
    flow = post(client, "start", START | {"address": ADDRESS, "label": "主账号"})["flow"]
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "done", "accountId": 1}
    # 只推进模拟登录时钟。切换账号也要遵守已设置的验证码发送间隔。
    monkeypatch.setattr(web_telegram, "monotonic", Mock(return_value=web_telegram.session.next_start + 1))
    return telegram_accounts.profile(1)


def test_add_second_account_with_two_factor_keeps_first_login(client, first_account):
    data = START | {"phone": "+12025550124", "address": OTHER, "label": "备用"}
    flow = post(client, "start", data)["flow"]
    login.sign_in_code.return_value = {"requires_password": True, "user": None, "session_string": "fixture-2fa"}
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "password"}
    payload = {"flow": flow, "password": PASSWORD}
    login.sign_in_password.side_effect = [errors.PasswordHashInvalidError(request=None), SECOND]
    post(client, "password", payload, 422)
    assert telegram_accounts.list_accounts() == [{"id": 1, "address": ADDRESS, "label": "主账号"}]
    assert post(client, "password", payload) == {"step": "done", "accountId": 2}
    assert telegram_accounts.profile(1) == first_account
    assert telegram_accounts.profile(2)[2:] == (502, "fixture-second")
    assert telegram_accounts.list_accounts() == [
        {"id": 1, "address": ADDRESS, "label": "主账号"},
        {"id": 2, "address": OTHER, "label": "备用"},
    ]
    post(client, "password", payload, 410)
    post(client, "start", data, 429)
    assert login.send_code.await_count == 2


def test_duplicate_identity_cannot_get_second_account_or_change_binding(client, first_account):
    flow = post(client, "start", START | {"address": OTHER, "label": "另一个名称"})["flow"]
    login.sign_in_code.return_value = {**SIGNED_IN, "session_string": "fixture-duplicate"}
    post(client, "verify", {"flow": flow, "code": CODE}, 409)
    assert telegram_accounts.profile(1) == first_account
    assert telegram_accounts.list_accounts() == [{"id": 1, "address": ADDRESS, "label": "主账号"}]


@pytest.mark.parametrize("target", [{"accountId": 1, "address": ADDRESS, "label": "主账号"}, {}])
def test_relogin_rejects_other_identity_even_for_legacy_request(client, first_account, target):
    flow = post(client, "start", START | target | {"replace": True})["flow"]
    login.sign_in_code.return_value = SECOND
    post(client, "verify", {"flow": flow, "code": CODE}, 409)
    assert telegram_accounts.profile(1) == first_account
    assert telegram_accounts.list_accounts() == [{"id": 1, "address": ADDRESS, "label": "主账号"}]
    post(client, "verify", {"flow": flow, "code": CODE}, 410)


def test_relogin_same_identity_preserves_address_and_locks_binding(client, first_account):
    data = START | {"accountId": 1, "address": ADDRESS, "label": "主账号", "replace": True}
    flow = post(client, "start", data)["flow"]
    post(client, "bind", BIND | {"address": OTHER}, 409)
    login.sign_in_code.return_value = {**SIGNED_IN, "session_string": "fixture-renewed"}
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "done", "accountId": 1}
    assert telegram_accounts.profile(1)[2:] == (501, "fixture-renewed")
    assert telegram_accounts.list_accounts() == [{"id": 1, "address": ADDRESS, "label": "主账号"}]


def test_bind_legacy_account_then_rebind_with_confirmation(client):
    post(client, "settings", API)
    telegram_accounts.save_login((int(API["apiId"]), API["apiHash"]), 501, "fixture-unbound", address=None)
    assert telegram_accounts.list_accounts()[0]["address"] is None
    original = telegram_accounts.profile(1)
    assert post(client, "bind", BIND | {"expectedAddress": None, "expectedLabel": ""}) == {"id": 1, "address": ADDRESS, "label": "主账号"}
    post(client, "bind", BIND | {"address": OTHER, "confirmed": False}, 422)
    assert telegram_accounts.list_accounts()[0]["address"] == ADDRESS
    assert post(client, "bind", BIND | {"address": OTHER})["address"] == OTHER
    assert telegram_accounts.profile(1) == original


def test_concurrent_bind_requests_preserve_both_account_changes(client, first_account):
    second_id = telegram_accounts.save_login(
        (int(API["apiId"]), API["apiHash"]), 502, "fixture-second",
        address=OTHER, label="备用",
    )
    assert second_id == 2
    requests = [
        BIND | {"accountId": 1, "address": OTHER, "label": "主账号改址"},
        BIND | {"accountId": 2, "address": ADDRESS, "label": "备用改址",
                "expectedAddress": OTHER, "expectedLabel": "备用"},
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda body: client.post("bind", json=body), requests))
    assert all(response.status_code in (200, 409) for response in responses)
    assert sum(response.status_code == 200 for response in responses) >= 1
    for request, response in zip(requests, responses):
        if response.status_code == 409:
            assert response.json()["detail"] == "正在领取或处理账号操作，请稍后再试。" or (
                "账号信息已被其他页面修改" in response.json()["detail"]
            )
            assert client.post("bind", json=request).status_code == 200
    records = {record["id"]: record for record in telegram_accounts.list_accounts()}
    assert records == {
        1: {"id": 1, "address": OTHER, "label": "主账号改址"},
        2: {"id": 2, "address": ADDRESS, "label": "备用改址"},
    }


def test_stale_binding_confirmation_cannot_overwrite_another_page(client, first_account):
    newer = BIND | {"address": OTHER, "label": "新绑定"}
    assert post(client, "bind", newer) == {"id": 1, "address": OTHER, "label": "新绑定"}
    stale = BIND | {"address": ADDRESS, "label": "旧确认"}
    post(client, "bind", stale, 409)
    assert telegram_accounts.list_accounts()[0] == {"id": 1, "address": OTHER, "label": "新绑定"}


def test_stale_binding_confirmation_keeps_second_page_update(client, first_account):
    newer = BIND | {"address": OTHER, "label": "第二页更改"}
    assert post(client, "bind", newer) == {"id": 1, "address": OTHER, "label": "第二页更改"}
    stale = BIND | {"address": ADDRESS, "label": "旧页面更改"}
    post(client, "bind", stale, 409)
    assert telegram_accounts.list_accounts()[0] == {"id": 1, "address": OTHER, "label": "第二页更改"}


@pytest.mark.parametrize("patch", [
    {"accountId": True}, {"accountId": 0}, {"confirmed": 1}, {"address": ADDRESS[:-1] + "n"},
    {"address": "private-detail"}, {"label": "名" * 33}, {"unknown": "private-detail"},
])
def test_bind_rejects_invalid_parameters(client, patch):
    post(client, "bind", BIND | patch, 422)
    login.send_code.assert_not_awaited()


def test_invalid_address_rejected_before_sending_code(client):
    post(client, "settings", API)
    post(client, "start", START | {"address": "private-detail"}, 422)
    login.send_code.assert_not_awaited()


@pytest.mark.parametrize("endpoint,payload", [
    ("settings", {**API, "apiId": 123}), ("settings", {**API, "apiId": "0"}),
    ("settings", {**API, "apiHash": "private-detail"}), ("settings", {**API, "extra": PASSWORD}),
    ("start", {**START, "phone": "private-detail"}), ("start", {**START, "replace": 1}),
    ("start", {**START, "address": None}),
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
    assert post(client, "verify", {"flow": flow, "code": CODE}) == {"step": "done", "accountId": 1}
