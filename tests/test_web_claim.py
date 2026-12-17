"""网页领取流程仅使用模拟子进程和临时配置。"""

from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import time
from threading import Event
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from scripts import web


ORIGIN = "http://localhost:2890"
HEADERS = {"Origin": ORIGIN, "X-Nile-Client": "web"}
FORM = {
    "network": "nile", "address": "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm", "asset": "both",
    "below": None, "botAccount": 7, "confirmed": True,
}
OTHER = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
INCREASED = "观察到余额增加 0.000001 TRX，来源未核实。"
SKIPPED = "余额已达到阈值，跳过申请。"
FAILED = "TRX Telegram 明确拒绝了本次群消息，未确认领币。"


@pytest.fixture
def runner(monkeypatch, tmp_path):
    mock = Mock(return_value=subprocess.CompletedProcess([], 0, SKIPPED))
    monkeypatch.setattr(subprocess, "run", mock)
    monkeypatch.setattr(web.faucet, "STATE_DIR", tmp_path)
    return mock


@pytest.fixture
def client(runner):
    with TestClient(web.app, base_url=ORIGIN, headers=HEADERS) as session:
        yield session


@pytest.mark.parametrize("confirmed", [False, 1, "true", None])
def test_confirmation_requires_explicit_true(client, runner, confirmed):
    body = {**FORM, "confirmed": confirmed}
    if confirmed is None:
        del body["confirmed"]
    response = client.post("/api/claim", json=body)
    assert response.status_code == 422
    assert "确认" in response.json()["detail"]
    runner.assert_not_called()


def test_claim_never_accepts_freeform_arguments(client, runner):
    for changes in [
        {"extra": "--claim"}, {"asset": "both", "below": "1"}, {"address": "--claim"},
        {"network": "mainnet"}, {"botAccount": False},
    ]:
        assert client.post("/api/claim", json=FORM | changes).status_code == 422
    runner.assert_not_called()


@pytest.mark.parametrize("field", ["botAccount", "below"])
def test_claim_does_not_silently_default_account_or_condition(client, runner, field):
    payload = FORM.copy()
    del payload[field]
    assert client.post("/api/claim", json=payload).status_code == 422
    runner.assert_not_called()


def test_standalone_needs_local_configuration(client, runner):
    payload = {**FORM, "botAccount": None, "group": "zh2"}
    assert client.post("/api/claim", json=payload).status_code == 409
    runner.assert_not_called()
    web.telegram_accounts.save_login((12345678, "ab" * 16), 501, "fixture-session", address=FORM["address"])
    response = client.post("/api/claim", json=payload)
    assert response.status_code == 200
    command = runner.call_args.args[0]
    assert "--bot-account" not in command and "private-detail" not in str(command)
    assert command[command.index("--group") + 1] == "zh2"


SCHEDULE = FORM | {"intervalHours": 25}


def test_scheduled_claim_local_only_until_due(client, runner, monkeypatch):
    key = "c" * 64
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value=key))
    stop = int(time.time()) + 120
    (web.faucet.STATE_DIR / "nile-trx.until").write_text(str(stop))
    assert client.get("/api/schedule").json() == {"job": None, "jobs": []}
    assert client.post("/api/schedule", json=SCHEDULE | {"confirmed": False}).status_code == 422
    response = client.post("/api/schedule", json=SCHEDULE | {"group": "zh1"})
    assert response.status_code == 200 and key not in response.text
    job = response.json()["job"]
    assert job["status"] == "pending" and job["botAccount"] == 7 and job["dueAt"] == stop + 60
    assert job["group"] == "zh1"
    assert web.faucet._account_key.call_args.args[0].group == "zh1"
    assert client.post("/api/schedule", json=SCHEDULE).status_code == 409
    assert client.post("/api/schedule/cancel", json={"id": "other"}).status_code == 409
    assert client.get("/api/schedule").json()["job"] == job
    web._run_due()
    runner.assert_not_called()
    monkeypatch.setattr(time, "time", lambda: stop + 61)
    with web.CLAIM_LOCK:
        web._run_due()
    runner.assert_not_called()
    web._run_due()
    web._run_due()
    runner.assert_called_once()
    command = runner.call_args.args[0]
    assert command[-2:] == ["--expected-account-key", key]
    assert command[command.index("--group") + 1] == "zh1"
    state = client.get("/api/schedule")
    assert key not in state.text
    assert state.json()["job"]["result"]["status"] == "skipped"
    assert state.json()["job"]["status"] == "pending"
    assert state.json()["job"]["dueAt"] == job["dueAt"] + 90000
    assert state.json()["job"]["group"] == "zh1"
    history = client.get("/api/history")
    assert key not in history.text
    entry, = history.json()["entries"]
    assert (entry["source"], entry["data"]["group"]) == ("scheduled", "zh1")
    assert entry["id"] != job["id"]
    assert entry["result"] == state.json()["job"]["result"]


def test_schedule_cancel_keeps_cooldown(client, runner, monkeypatch):
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value="d" * 64))
    path = web.faucet.STATE_DIR / "nile-usdt.until"
    stop = int(time.time()) + 500
    path.write_text(str(stop))
    job = client.post("/api/schedule", json=SCHEDULE).json()["job"]
    response = client.post("/api/schedule/cancel", json={"id": job["id"]})
    assert response.json()["job"]["status"] == "cancelled"
    assert path.read_text() == str(stop)
    runner.assert_not_called()


def test_bot_schedule_does_not_lock_unrelated_independent_account_address(client, runner, monkeypatch):
    from scripts import telegram_accounts

    key = "c" * 64
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value=key))
    monkeypatch.setattr(telegram_accounts, "require_address_for_identity", Mock())
    (web.faucet.STATE_DIR / "nile-trx.until").write_text(str(int(time.time()) + 3600))
    request = {
        **SCHEDULE, "group": "zh1", "dueAt": int(time.time()) + 3600 + 60,
    }
    response = client.post("/api/schedule", json=request)
    assert response.status_code == 200
    job = response.json()["job"]
    assert job["botAccount"] == 7 and job["accountId"] is None


def test_bot_schedule_for_same_identity_prevents_fixed_address_rebind(client, runner, monkeypatch):
    from scripts import telegram_accounts

    telegram_accounts.save_login((12345678, "ab" * 16), 501, "fixture-account", address=SCHEDULE["address"], label="测试号")
    key = web.faucet._identity(501)
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value=key))
    response = client.post("/api/schedule", json=SCHEDULE | {"dueAt": int(time.time()) + 3600})
    assert response.status_code == 200
    bind = {
        "accountId": 1, "address": OTHER, "label": "改绑",
        "expectedAddress": SCHEDULE["address"], "expectedLabel": "测试号", "confirmed": True,
    }
    assert client.post("/api/telegram/bind", json=bind).status_code == 409
    assert telegram_accounts.list_accounts()[0]["address"] == SCHEDULE["address"]
    runner.assert_not_called()


def test_default_legacy_independent_reservation_prevents_account_one_rebind(client, runner, monkeypatch):
    from scripts import telegram_accounts

    telegram_accounts.save_login(
        (12345678, "ab" * 16), 501, "fixture-account", address=SCHEDULE["address"], label="测试号",
    )
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value=web.faucet._identity(501)))
    request = SCHEDULE | {"botAccount": None, "accountId": None, "dueAt": int(time.time()) + 3600}
    response = client.post("/api/schedule", json=request)
    assert response.status_code == 200
    bind = {
        "accountId": 1, "address": OTHER, "label": "改绑",
        "expectedAddress": SCHEDULE["address"], "expectedLabel": "测试号", "confirmed": True,
    }
    assert client.post("/api/telegram/bind", json=bind).status_code == 409
    assert telegram_accounts.list_accounts()[0]["address"] == SCHEDULE["address"]
    runner.assert_not_called()


@pytest.mark.parametrize("same_identity,expected", [(True, 409), (False, 200)])
def test_pending_bot_schedule_only_locks_accounts_with_same_identity(
    client, runner, monkeypatch, same_identity, expected,
):
    from scripts import telegram_accounts

    telegram_accounts.save_login((12345678, "ab" * 16), 501, "fixture-account", address=SCHEDULE["address"], label="测试号")
    key = web.faucet._identity(501) if same_identity else "f" * 64
    monkeypatch.setattr(web.faucet, "_account_key", Mock(return_value=key))
    response = client.post("/api/schedule", json=SCHEDULE | {"dueAt": int(time.time()) + 3600})
    assert response.status_code == 200
    assert response.json()["job"]["botAccount"] == 7
    bind = {
        "accountId": 1, "address": OTHER, "label": "改绑",
        "expectedAddress": SCHEDULE["address"], "expectedLabel": "测试号", "confirmed": True,
    }
    result = client.post("/api/telegram/bind", json=bind)
    assert result.status_code == expected
    assert telegram_accounts.list_accounts()[0]["address"] == (
        OTHER if expected == 200 else SCHEDULE["address"]
    )
    runner.assert_not_called()


@pytest.mark.parametrize("changes", [{}, {"group": "en"}, {"group": "zh1"}, {"group": "zh2"}])
def test_cli_arguments_and_process_isolation(client, runner, changes):
    payload = {**FORM, "network": "shasta", "asset": "usdt", "below": "0.000001", **changes}
    result = client.post("/api/claim", json=payload)
    report = result.json()
    assert report.pop("historyId") == client.get("/api/history").json()["entries"][0]["id"]
    assert report == {"code": 0, "status": "skipped", "lines": [SKIPPED]}
    runner.assert_called_once()
    assert runner.call_args.args[0] == [
        sys.executable, "-IBu", str(web.faucet.APP_DIR / "scripts/testnet_faucet.py"),
        "--network", "shasta", "--address", FORM["address"], "--asset", "usdt",
        "--group", changes.get("group", "en"), "--claim", "--below", "0.000001", "--bot-account", "7",
    ]
    kwargs = runner.call_args.kwargs
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["env"]["NILE_HISTORY_PARENT"] == "1"
    assert not kwargs.get("shell")
    assert kwargs["cwd"] == web.faucet.APP_DIR


@pytest.mark.parametrize("group,label", [
    ("en", "@TronOfficialDevelopersGroupEn"),
    ("zh1", "TRON 中文开发者 1 群"),
    ("zh2", "TRON 中文开发者 2 群"),
])
def test_group_receipts_and_unknown_group_are_filtered(client, runner, group, label):
    lines = [
        f"TRX 指令已发送至 {label}，等待余额变化。",
        f"USDT 该账号未加入 {label}，未发送。",
        f"USDT 请检查该账号是否已加入 {label} 并具有发言权限。",
    ]
    output = "\n".join([*lines, "TRX 指令已发送至 private-detail，等待余额变化。"])
    runner.return_value = subprocess.CompletedProcess([], 1, output)
    response = client.post("/api/claim", json=FORM | {"group": group})
    data = response.json()
    assert data.pop("historyId")
    assert data == {"code": 1, "status": "failed", "lines": lines}


@pytest.mark.parametrize("exit_code,line,code,status", [
    (0, INCREASED, 0, "increased"),
    (0, "TRX 仍在冷却，还剩 123 秒，本次未发送。", 0, "skipped"),
    (0, "没有匹配到已知的提示", 3, "uncertain"),
    (1, FAILED, 1, "failed"),
    (1, "TRX 目标群邀请链接无效或已过期，未发送。", 1, "failed"),
    (1, "TRX " + web.faucet.GROUP_CHECKS["username_required"], 1, "username_required"),
    (1, "USDT " + web.faucet.GROUP_CHECKS["group_muted"], 1, "group_muted"),
    (1, "TRX Action: Muted", 1, "failed"),
    (1, "TRX " + web.faucet.SEND_DENIALS["user_banned_in_channel"], 1, "restricted"),
    (1, "USDT " + web.faucet.SEND_DENIALS["chat_restricted"], 1, "failed"),
    (1, "USDT " + web.faucet.SEND_DENIALS["chat_send_plain_forbidden"], 1, "failed"),
    (1, "TRX 接收地址与所选独立账号的绑定不一致。", 1, "failed"),
    (1, "USDT 所选独立账号尚未绑定固定收款地址。", 1, "failed"),
    (1, "TRX 请先登录所选独立 Telegram 账号。", 1, "failed"),
    (1, "USDT Telegram 限流，请等待 120 秒。", 1, "failed"),
    (3, "USDT 尚未确认余额增加，请用 --check 复查余额或查看群回复。", 3, "uncertain"),
    (-9, "异常退出", 3, "uncertain"),
])
def test_outcomes_do_not_expose_unexpected_cli_logs(client, runner, exit_code, line, code, status):
    runner.return_value = subprocess.CompletedProcess([], exit_code, f"private-detail\n{line}\nTRX private-detail")
    response = client.post("/api/claim", json=FORM)
    data = response.json()
    assert (data["code"], data["status"]) == (code, status)
    assert "private-detail" not in response.text
    assert data["lines"]
    if line == "TRX Action: Muted":
        assert line not in data["lines"]
    elif exit_code == code and exit_code in (0, 1):
        assert line in data["lines"]


def test_real_account_binding_failure_line_is_preserved_by_web_report(client, runner):
    reason = "TRX 接收地址与所选独立账号的绑定不一致。"
    web.telegram_accounts.save_login((12345678, "ab" * 16), 507, "fixture-account-1", address=FORM["address"])
    web.telegram_accounts.save_login((12345678, "ab" * 16), 508, "fixture-account-2", address=FORM["address"])
    runner.side_effect = None
    runner.return_value = subprocess.CompletedProcess([], 1, reason)
    response = client.post("/api/claim", json=FORM | {"accountId": 2, "botAccount": None})
    assert response.json()["lines"] == [reason]
    entry = client.get("/api/history").json()["entries"][0]
    assert entry["result"]["lines"] == [reason]


def test_mute_keeps_other_coin_result(client, runner):
    blocked = "USDT " + web.faucet.GROUP_CHECKS["group_muted"]
    runner.return_value = subprocess.CompletedProcess([], 1, f"{blocked}\nprivate-detail\n{INCREASED}")
    result = client.post("/api/claim", json=FORM).json()
    assert result.pop("historyId")
    assert result == {"code": 1, "status": "group_muted", "lines": [blocked, INCREASED]}
    runner.assert_called_once()


@pytest.mark.parametrize("error,status", [
    (subprocess.TimeoutExpired("private-detail", 360), "uncertain"),
    (OSError("private-detail"), "failed"),
])
def test_no_retry_on_process_error(client, runner, error, status):
    runner.side_effect = error
    result = client.post("/api/claim", json=FORM)
    runner.assert_called_once()
    assert result.json()["status"] == status
    assert "private-detail" not in result.text
    assert not web.CLAIM_LOCK.locked()


def test_reject_overlapping_requests_until_first_result(client, runner):
    started = Event()
    release = Event()

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(timeout=5)
        return subprocess.CompletedProcess([], 0, INCREASED)

    runner.side_effect = delayed
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, "/api/claim", json=FORM)
        try:
            assert started.wait(timeout=5)
            assert client.post("/api/claim", json=FORM).status_code == 409
            assert client.post("/api/check", json={}).status_code == 422
        finally:
            release.set()
        assert first.result().json()["status"] == "increased"
    runner.assert_called_once()
    assert not web.CLAIM_LOCK.locked()


@pytest.mark.parametrize("extra", [{}, {"intervalHours": None}, {"intervalHours": False},
                                    {"intervalHours": 24}, {"intervalHours": "25"}, {"repeat": False}])
def test_one_time_form_cannot_authorize_recurring_messages(client, runner, extra):
    response = client.post("/api/schedule", json=FORM | extra)
    assert response.status_code == 422
    assert client.get("/api/schedule").json()["jobs"] == []
    runner.assert_not_called()


def test_multiple_accounts_lock_only_their_own_active_jobs(client, runner):
    from scripts import telegram_accounts

    due = int(time.time()) + 3600
    for number, address in enumerate((FORM["address"], OTHER), 1):
        telegram_accounts.save_login((12345678, "ab" * 16), 500 + number, f"fixture-{number}", address=address)
        response = client.post("/api/schedule", json=SCHEDULE | {
            "address": address, "accountId": number, "botAccount": None, "dueAt": due,
        })
        assert response.status_code == 200 and len(response.json()["jobs"]) == number
    one, two = client.get("/api/schedule").json()["jobs"]
    assert one["accountId"] == 1 and two["accountId"] == 2
    bind = {"accountId": 2, "address": FORM["address"], "label": "",
            "expectedAddress": OTHER, "expectedLabel": "", "confirmed": True}
    assert client.post("/api/telegram/bind", json=bind).status_code == 409
    response = client.post("/api/schedule/cancel", json={"id": two["id"]})
    assert response.json()["jobs"] == [one, two | {"status": "cancelled"}]
    assert client.post("/api/telegram/bind", json=bind).status_code == 200
    runner.assert_not_called()
