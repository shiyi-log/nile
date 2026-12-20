"""使用内存 HTTP 客户端和模拟节点，验证本地网页的只读接口。"""

import time
from unittest.mock import Mock

import bcrypt
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

from scripts import web, web_auth
from scripts.networks import NETWORK_ENDPOINTS, USDT_CONTRACTS
from scripts.tron_readonly import TronReadonlyError

ORIGIN = "http://127.0.0.1:2890"
HEADERS = {"Origin": ORIGIN, "X-Nile-Client": "web"}
ADDRESS = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"
OTHER = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
TARGET = {"network": "nile", "address": ADDRESS}
FORM = {**TARGET, "asset": "both", "botAccount": 5, "below": None}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "ADDRESS_FILE", tmp_path / "addresses.txt")
    monkeypatch.setattr(web.faucet, "STATE_DIR", tmp_path / "config")
    monkeypatch.setattr(web, "TronReadonlyClient", Mock())
    monkeypatch.setattr(web.faucet, "_bot_request", Mock(return_value=True))
    # 测试不得启动 Bot、领取脚本或真实的网络连接。
    blocked = Mock(side_effect=AssertionError("只读接口触发外部调用"))
    monkeypatch.setattr("subprocess.run", blocked)
    monkeypatch.setattr("socket.create_connection", blocked)
    with TestClient(web.app, base_url=ORIGIN) as session:
        yield session
    blocked.assert_not_called()


def assert_error(response, status):
    assert response.status_code == status
    data = response.json()
    assert set(data) == {"detail"} and isinstance(data["detail"], str)
    assert data["detail"] and "private-detail" not in response.text


@pytest.mark.parametrize("headers", [
    {}, {"Origin": ORIGIN}, {"X-Nile-Client": "web"},
    {**HEADERS, "Origin": "http://127.0.0.1:2891"},
    {**HEADERS, "Origin": "http://localhost:2890"},
    {**HEADERS, "Origin": "null"}, {**HEADERS, "X-Nile-Client": "other"},
])
def test_post_requires_same_origin_and_web_header(client, headers):
    assert_error(client.post("/api/preflight", headers=headers, json=FORM), 403)
    web.faucet._bot_request.assert_not_called()


def test_only_loopback_hosts(client):
    assert_error(client.get("/api/state", headers={"Host": "outside.example"}), 403)
    headers = {**HEADERS, "Host": "localhost:2890", "Origin": "http://localhost:2890"}
    assert client.post("/api/preview", json=FORM, headers=headers).status_code == 200


def test_healthz_does_not_read_application_state(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_configured_public_origin_is_allowed_behind_trusted_proxy(client, monkeypatch):
    monkeypatch.setenv("NILE_ALLOWED_HOSTS", "faucet.example.com")
    monkeypatch.setenv("NILE_PUBLIC_ORIGINS", "https://faucet.example.com")
    monkeypatch.setenv("NILE_TRUST_PROXY", "1")
    password_hash = bcrypt.hashpw(b"fake-password", bcrypt.gensalt(4)).decode()
    auth = web_auth.AdminAuth(required=True, password_hash=password_hash)
    monkeypatch.setattr(web.app, "state", State({"admin_auth": auth}))
    headers = {
        "Host": "faucet.example.com",
        "Origin": "https://faucet.example.com",
        "X-Forwarded-Proto": "https",
        "X-Nile-Client": "web",
    }
    assert client.post("/api/preview", json=FORM, headers=headers).status_code == 401
    login = client.post("/api/auth/login", json={"username": "nile_admin", "password": "fake-password"}, headers=headers)
    assert login.status_code == 200
    headers["Cookie"] = f"{web_auth.COOKIE}={login.cookies[web_auth.COOKIE]}"
    assert client.post("/api/preview", json=FORM, headers=headers).status_code == 200


def test_configured_public_origin_rejects_other_origin(client, monkeypatch):
    monkeypatch.setenv("NILE_ALLOWED_HOSTS", "faucet.example.com")
    monkeypatch.setenv("NILE_PUBLIC_ORIGINS", "https://faucet.example.com")
    monkeypatch.setenv("NILE_TRUST_PROXY", "1")
    headers = {
        "Host": "faucet.example.com",
        "Origin": "https://evil.example.com",
        "X-Forwarded-Proto": "https",
        "X-Nile-Client": "web",
    }
    assert_error(client.post("/api/preview", json=FORM, headers=headers), 403)


def test_accept_only_bounded_json(client):
    assert_error(client.post("/api/check", headers=HEADERS, data=TARGET), 415)
    assert_error(client.post("/api/check", headers=HEADERS, json={"address": "a" * 3000}), 413)
    headers = {**HEADERS, "Content-Type": "application/json"}
    assert_error(client.post("/api/check", headers=headers, content=b"{private-detail"), 422)
    web.TronReadonlyClient.assert_not_called()


def test_state_preserves_address_order_and_combines_limits(client):
    web.ADDRESS_FILE.write_text(f"{OTHER}\n{ADDRESS}\n")
    state = web.faucet.STATE_DIR
    state.mkdir()
    until = int(time.time()) + 600
    (state / "telegram.until").write_text(str(until))
    (state / "nile-trx.until").write_text(str(until + 100))
    (state / "shasta-usdt.until").write_text(str(until - 100))
    (state / "telegram.key").write_text("private-detail")
    assert client.get("/api/state").json() == {
        "addresses": [OTHER, ADDRESS], "standalone": False, "group": web.faucet.GROUP, "accounts": [],
        "groups": [
            {"id": "en", "name": "TRON 英文开发者群", "url": "https://t.me/TronOfficialDevelopersGroupEn"},
            {"id": "zh1", "name": "TRON 中文开发者 1 群", "url": "https://t.me/+C2AxlIxQr5Q0ZjRl"},
            {"id": "zh2", "name": "TRON 中文开发者 2 群", "url": "https://t.me/+ki9p_5GV2dUwYWQ9"},
        ],
        "cooldowns": {
            "nile": {"trx": until + 100, "usdt": until},
            "shasta": {"trx": until, "usdt": until},
        },
    }
    (state / "telegram.enc").write_text("private-detail")
    (state / "telegram.until").write_text("1")
    result = client.get("/api/state")
    assert result.headers["Cache-Control"] == "no-store"
    assert_error(result, 500)
    assert "private-detail" not in result.text


def test_state_does_not_create_or_reorder_wallet_files(client):
    assert client.get("/api/state").json()["addresses"] == []
    assert not web.ADDRESS_FILE.exists()
    assert not web.faucet.STATE_DIR.exists()
    # 损坏的地址行不能被静默跳过，否则后面的编号都会错位。
    web.ADDRESS_FILE.write_text(f"{ADDRESS}\nprivate-detail\n{OTHER}\n")
    assert_error(client.get("/api/state"), 500)


def test_invalid_cooldown_is_not_treated_as_ready(client):
    state = web.faucet.STATE_DIR
    state.mkdir()
    (state / "telegram.until").write_text("private-detail")
    assert_error(client.get("/api/state"), 500)


@pytest.fixture
def account_cooldowns(monkeypatch):
    lookup = Mock()
    monkeypatch.setattr(web.faucet, "account_cooldowns", lookup, raising=False)
    return lookup


@pytest.mark.parametrize("overrides,first_asset", [
    ({}, "trx"),
    ({"network": "shasta", "asset": "usdt", "botAccount": None, "group": "zh2"}, "usdt"),
])
def test_cooldown_only_returns_both_timestamps(client, account_cooldowns, monkeypatch, overrides, first_asset):
    form = FORM | overrides
    bind_check = Mock()
    monkeypatch.setattr(web.telegram_accounts, "require_address", bind_check)
    until = int(time.time()) + 600
    account_cooldowns.return_value = {"trx": until, "usdt": 0, "account": "private-detail"}
    response = client.post("/api/cooldown", headers=HEADERS, json=form)
    assert response.status_code == 200
    assert response.json() == {"trx": until, "usdt": 0}
    assert response.headers["Cache-Control"] == "no-store"
    account_cooldowns.assert_called_once()
    args, = account_cooldowns.call_args.args
    assert (args.network, args.asset, args.bot_account, args.address) == (
        form["network"], first_asset, form["botAccount"], ADDRESS,
    )
    assert args.group == form.get("group", "en")
    if form["botAccount"] is None:
        bind_check.assert_called_once_with(form.get("accountId"), ADDRESS)
    else:
        bind_check.assert_not_called()
    web.faucet._bot_request.assert_not_called()
    web.TronReadonlyClient.assert_not_called()
    assert not web.faucet.STATE_DIR.exists()


def test_only_explicit_valid_cooldown_request_looks_up_account(client, account_cooldowns):
    assert client.get("/api/state").status_code == 200
    assert client.post("/api/preview", headers=HEADERS, json=FORM).status_code == 200
    assert_error(client.post("/api/cooldown", json=FORM), 403)
    for changes in ({"botAccount": 0}, {"address": "private-detail"}, {"confirmed": True}):
        assert_error(client.post("/api/cooldown", headers=HEADERS, json=FORM | changes), 422)
    account_cooldowns.assert_not_called()


@pytest.mark.parametrize("error,status", [
    (web.faucet.FaucetError("private-detail"), 409),
    (OSError("private-detail"), 500),
    (ValueError("private-detail"), 500),
])
def test_cooldown_errors_never_expose_details(client, account_cooldowns, error, status):
    account_cooldowns.side_effect = error
    assert_error(client.post("/api/cooldown", headers=HEADERS, json=FORM), status)


@pytest.mark.parametrize("invalid", [-1, True, "private-detail"])
def test_invalid_account_cooldown_is_not_treated_as_ready(client, account_cooldowns, invalid):
    account_cooldowns.return_value = {"trx": 0, "usdt": invalid}
    assert_error(client.post("/api/cooldown", headers=HEADERS, json=FORM), 500)


@pytest.mark.parametrize("overrides,commands", [
    ({}, ["!nile", "!nile_usdt"]),
    ({"network": "shasta", "asset": "trx", "below": "0.000001", "group": "zh1"}, ["!shasta"]),
    ({"asset": "usdt", "botAccount": None, "group": "zh2"}, ["!nile_usdt"]),
])
def test_preview_never_uses_account_or_provider(client, overrides, commands):
    result = client.post("/api/preview", headers=HEADERS, json=FORM | overrides)
    assert result.json() == {"commands": [f"{command} {ADDRESS}" for command in commands]}
    web.faucet._bot_request.assert_not_called()
    web.TronReadonlyClient.assert_not_called()
    assert not web.faucet.STATE_DIR.exists()


@pytest.mark.parametrize("path", ["preview", "cooldown", "preflight", "claim", "schedule"])
def test_reject_unlisted_groups_before_external_work(client, path):
    form = FORM | ({"confirmed": True} if path in ("claim", "schedule") else {})
    for invalid in ("https://t.me/private-detail", "zh3", "", None, True):
        result = client.post(f"/api/{path}", headers=HEADERS, json=form | {"group": invalid})
        assert_error(result, 422)
        assert "群组" in result.json()["detail"]
    web.faucet._bot_request.assert_not_called()
    web.TronReadonlyClient.assert_not_called()
    assert not web.faucet.STATE_DIR.exists()


@pytest.mark.parametrize("overrides", [
    {"network": "mainnet"}, {"asset": "private-detail"}, {"address": ADDRESS[:-1] + "n"},
    {"botAccount": True}, {"botAccount": 0}, {"botAccount": "1"}, {"botAccount": 2**63},
    {"below": "100"}, {"asset": "trx", "below": "0"}, {"asset": "usdt", "below": "0.0000001"},
    {"asset": "trx", "below": "NaN"}, {"confirmed": True},
])
def test_reject_invalid_form_before_preflight(client, overrides):
    assert_error(client.post("/api/preflight", headers=HEADERS, json=FORM | overrides), 422)
    web.faucet._bot_request.assert_not_called()
    web.TronReadonlyClient.assert_not_called()


@pytest.mark.parametrize("network", ["nile", "shasta"])
def test_check_queries_both_balances_without_rounding(client, network):
    node = web.TronReadonlyClient.return_value
    node.account_balance_sun.return_value = 1
    node.token_balance.return_value = 10**60 + 99
    response = client.post("/api/check", headers=HEADERS, json={**TARGET, "network": network})
    assert response.json() == {"trx": "0.000001", "usdt": "1" + "0" * 54 + ".000099"}
    assert web.TronReadonlyClient.call_args.args[0] == NETWORK_ENDPOINTS[network]
    node.account_balance_sun.assert_called_once_with(ADDRESS)
    node.token_balance.assert_called_once_with(USDT_CONTRACTS[network], ADDRESS)
    node.close.assert_called_once()
    web.faucet._bot_request.assert_not_called()


def test_check_never_reports_a_node_failure_as_zero(client):
    node = web.TronReadonlyClient.return_value
    node.account_balance_sun.side_effect = TronReadonlyError("private-detail")
    assert_error(client.post("/api/check", headers=HEADERS, json=TARGET), 502)
    node.close.assert_called_once()


@pytest.mark.parametrize("changes", [{}, {"group": "zh1"}, {"group": "zh2"}])
def test_bot_preflight_is_local_only(client, changes):
    result = client.post("/api/preflight", headers=HEADERS, json=FORM | changes)
    assert result.status_code == 200 and result.json()["message"]
    request = web.faucet._bot_request
    request.assert_called_once()
    args, = request.call_args.args
    assert (args.bot_account, args.network, args.address, args.asset) == (5, "nile", ADDRESS, "trx")
    assert args.group == changes.get("group", "en")
    assert request.call_args.kwargs.get("cooldown") is None
    request.side_effect = web.faucet.FaucetError("个人账号未登录")
    assert_error(client.post("/api/preflight", headers=HEADERS, json=FORM), 409)
    web.TronReadonlyClient.assert_not_called()
    assert not web.faucet.STATE_DIR.exists()


def test_standalone_preflight_only_checks_files(client):
    form = {**FORM, "botAccount": None}
    assert_error(client.post("/api/preflight", headers=HEADERS, json=form), 409)
    web.telegram_accounts.save_login((12345678, "ab" * 16), 501, "fixture-session", address=ADDRESS)
    response = client.post("/api/preflight", headers=HEADERS, json=form)
    assert response.status_code == 200 and response.json()["message"]
    assert "private-detail" not in response.text
    web.faucet._bot_request.assert_not_called()
    web.TronReadonlyClient.assert_not_called()


@pytest.mark.parametrize("value", [None, 0, -1, True, "1800000000", 1.5, 1_800_000_000_000])
def test_schedule_rejects_malformed_explicit_time_before_account_lookup(client, value):
    form = FORM | {"confirmed": True, "dueAt": value, "intervalHours": 25}
    response = client.post("/api/schedule", headers=HEADERS, json=form)
    assert_error(response, 422)
    assert "预约时间" in response.json()["detail"]
    web.faucet._bot_request.assert_not_called()
    assert not web.faucet.STATE_DIR.exists()


def test_explicit_time_requires_confirmed_schedule_and_is_not_a_claim(client):
    form = FORM | {"dueAt": int(time.time()) + 3600, "intervalHours": 25}
    assert_error(client.post("/api/schedule", headers=HEADERS, json=form), 422)
    assert_error(client.post("/api/schedule", headers=HEADERS, json=form | {"confirmed": False}), 422)
    assert_error(client.post("/api/claim", headers=HEADERS, json=form | {"confirmed": True}), 422)
    for path in ("preview", "preflight", "cooldown"):
        assert_error(client.post(f"/api/{path}", headers=HEADERS, json=form), 422)
    web.faucet._bot_request.assert_not_called()
    assert not web.faucet.STATE_DIR.exists()


def test_custom_schedule_without_cooldown_preserves_time_and_can_be_cancelled(client, monkeypatch):
    key = "a" * 64
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value=key))
    form = FORM | {"group": "zh2", "confirmed": True, "intervalHours": 25}
    now = int(time.time())
    assert_error(client.post("/api/schedule", headers=HEADERS, json=form | {"dueAt": now}), 409)
    assert client.get("/api/schedule").json() == {"job": None, "jobs": []}
    response = client.post("/api/schedule", headers=HEADERS, json=form | {"dueAt": now + 3600})
    assert response.status_code == 200 and key not in response.text
    job = response.json()["job"]
    assert (job["dueAt"], job["group"], job["status"]) == (now + 3600, "zh2", "pending")
    assert client.get("/api/schedule").json()["job"] == job
    response = client.post("/api/schedule/cancel", headers=HEADERS, json={"id": job["id"]})
    assert response.json()["job"]["status"] == "cancelled"
    web.TronReadonlyClient.assert_not_called()
