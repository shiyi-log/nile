"""使用临时冷却记录和模拟时钟验证单次预约，测试不连接 Telegram 或节点。"""

import json
import time
from unittest.mock import Mock

import pytest

from scripts import scheduled_claim, testnet_faucet as faucet
from scripts.web_claim import ClaimResult, run_claim

NOW = 1_800_000_000
KEY = "a" * 64
FORM = {
    "network": "nile", "address": "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm", "asset": "both",
    "bot_account": 7, "below": None,
}
SKIPPED = ClaimResult(code=0, status="skipped", lines=["余额已达到阈值，跳过申请。"])


@pytest.fixture
def clock(monkeypatch, tmp_path):
    now = Mock(return_value=NOW)
    monkeypatch.setattr(time, "time", now)
    monkeypatch.setattr(faucet, "STATE_DIR", tmp_path / "state")
    faucet.STATE_DIR.mkdir(mode=0o700)
    monkeypatch.setattr(faucet, "_account_key", Mock(return_value=KEY))
    from scripts import telegram_accounts
    monkeypatch.setattr(telegram_accounts, "require_address", Mock())
    monkeypatch.setattr(telegram_accounts, "require_address_for_identity", Mock())
    monkeypatch.setattr(scheduled_claim, "run_claim", Mock(return_value=SKIPPED))
    blocked = Mock(side_effect=AssertionError("不允许启动真实命令或连接网络"))
    monkeypatch.setattr("subprocess.run", blocked)
    monkeypatch.setattr("socket.create_connection", blocked)
    yield now
    blocked.assert_not_called()


def reserve(**changes):
    faucet._cooldown("nile", "trx", KEY).write_text(str(NOW + 300))
    return scheduled_claim.reserve(**(FORM | changes))


def test_needs_a_current_cooldown_on_selected_asset(clock):
    assert scheduled_claim.public_state() is None
    assert scheduled_claim.run_due() is None
    faucet._cooldown("nile", "trx", KEY).write_text(str(NOW - 1))
    faucet._cooldown("nile", "usdt", KEY).write_text(str(NOW + 1000))
    faucet._cooldown("shasta", "trx", KEY).write_text(str(NOW + 1000))
    faucet._cooldown("nile", "trx", "b" * 64).write_text(str(NOW + 1000))
    with pytest.raises(faucet.FaucetError):
        scheduled_claim.reserve(**(FORM | {"asset": "trx"}))
    assert scheduled_claim.public_state() is None
    assert scheduled_claim.reserve(**FORM)["dueAt"] == NOW + 1060
    scheduled_claim.run_claim.assert_not_called()


def test_selected_standalone_account_is_bound_and_restored_for_one_time_job(clock, monkeypatch):
    from scripts import telegram_accounts
    verify = Mock()
    monkeypatch.setattr(telegram_accounts, "require_address", verify)
    job = reserve(account_id=4, bot_account=None, due_at=NOW + 360)
    assert job["accountId"] == 4 and job["botAccount"] is None
    verify.assert_called_once_with(4, FORM["address"])
    clock.return_value = NOW + 360
    scheduled_claim.run_due(job["id"])
    scheduled_claim.run_claim.assert_called_once_with(
        **(FORM | {"bot_account": None}), group="en", expected_account_key=KEY, account_id=4,
    )


def test_claim_subprocess_keeps_selected_independent_account(monkeypatch):
    import subprocess
    from scripts import web_claim

    invoke = Mock(return_value=subprocess.CompletedProcess([], 0, "余额已达到阈值，跳过申请。"))
    monkeypatch.setattr(web_claim.subprocess, "run", invoke)
    result = run_claim(
        network="nile", address=FORM["address"], asset="trx", below="1", bot_account=None,
        group="en", expected_account_key=KEY, account_id=4,
    )
    command = invoke.call_args.args[0]
    assert command[command.index("--account-id") + 1] == "4"
    assert command[command.index("--expected-account-key") + 1] == KEY
    assert "--bot-account" not in command
    assert result.status == "skipped"


@pytest.mark.parametrize("form", [
    {"bot_account": 7, "account_id": 2},
])
def test_reservation_rejects_ambiguous_account_selection(clock, form):
    with pytest.raises(faucet.FaucetError):
        reserve(**form)
    assert scheduled_claim.public_state() is None


def test_custom_time_without_cooldown_runs_once_for_bound_account(clock):
    job = scheduled_claim.reserve(**FORM, due_at=NOW + 300, group="zh1")
    assert job["dueAt"] == NOW + 300
    assert KEY not in json.dumps(job)
    with pytest.raises(faucet.FaucetError, match="不能覆盖"):
        scheduled_claim.reserve(**FORM, due_at=NOW + 500)
    clock.return_value = NOW + 299
    assert scheduled_claim.run_due(job["id"]) == job
    scheduled_claim.run_claim.assert_not_called()
    clock.return_value += 1
    assert scheduled_claim.run_due(job["id"])["status"] == "finished"
    scheduled_claim.run_due(job["id"])
    scheduled_claim.run_claim.assert_called_once_with(**FORM, group="zh1", expected_account_key=KEY)


@pytest.mark.parametrize("due_at", [NOW - 1, NOW, NOW + 10.5, True, "1800000001", 253402300800])
def test_invalid_custom_time_never_creates_a_job(clock, due_at):
    with pytest.raises(faucet.FaucetError, match="预约时间"):
        scheduled_claim.reserve(**FORM, due_at=due_at)
    assert scheduled_claim.public_state() is None
    scheduled_claim.run_claim.assert_not_called()


def test_custom_time_rechecked_after_local_account_lookup(clock):
    def lookup(item):
        clock.return_value = NOW + 5
        return KEY

    faucet._account_key.side_effect = lookup
    with pytest.raises(faucet.FaucetError, match="当前时间"):
        scheduled_claim.reserve(**FORM, due_at=NOW + 4)
    assert scheduled_claim.public_state() is None
    scheduled_claim.run_claim.assert_not_called()


@pytest.mark.parametrize("asset,offset", [("trx", 300), ("usdt", 500), ("both", 500)])
def test_custom_time_respects_latest_selected_cooldown_and_buffer(clock, asset, offset):
    (faucet.STATE_DIR / "telegram.until").write_text(str(NOW + 200))
    (faucet.STATE_DIR / "nile-usdt.until").write_text(str(NOW + 500))
    faucet._cooldown("nile", "trx", KEY).write_text(str(NOW + 300))
    due_at = NOW + offset + 60
    with pytest.raises(faucet.FaucetError, match="冷却结束"):
        scheduled_claim.reserve(**(FORM | {"asset": asset}), due_at=due_at - 1)
    assert scheduled_claim.public_state() is None
    job = scheduled_claim.reserve(**(FORM | {"asset": asset}), due_at=due_at)
    assert job["dueAt"] == due_at
    assert scheduled_claim.cancel(job["id"])["status"] == "cancelled"
    later = scheduled_claim.reserve(**(FORM | {"asset": asset}), due_at=due_at + 120)
    assert later["dueAt"] == due_at + 120
    scheduled_claim.run_claim.assert_not_called()


@pytest.mark.parametrize("asset,offset", [("trx", 300), ("usdt", 500), ("both", 500)])
def test_due_date_includes_only_relevant_account_and_shared_limits(clock, asset, offset):
    (faucet.STATE_DIR / "telegram.until").write_text(str(NOW + 200))
    (faucet.STATE_DIR / "nile-usdt.until").write_text(str(NOW + 500))
    faucet._cooldown("nile", "usdt", KEY).write_text(str(NOW + 400))
    job = reserve(asset=asset)
    assert job["id"]
    assert job == scheduled_claim.public_state() == {
        "id": job["id"], "network": "nile", "asset": asset, "address": FORM["address"], "group": "en",
        "botAccount": 7, "below": None, "dueAt": NOW + offset + 60, "result": None, "status": "pending",
    }
    assert KEY not in json.dumps(job)
    assert (faucet.STATE_DIR / "scheduled-claim.json").stat().st_mode & 0o777 == 0o600
    scheduled_claim.run_claim.assert_not_called()


def test_legacy_reservation_without_group_uses_original_english_group(clock):
    job = reserve()
    path = faucet.STATE_DIR / "scheduled-claim.json"
    record = json.loads(path.read_text())
    del record["group"]
    path.write_text(json.dumps(record))
    assert scheduled_claim.public_state()["group"] == "en"
    clock.return_value = job["dueAt"]
    assert scheduled_claim.run_due()["group"] == "en"
    scheduled_claim.run_claim.assert_called_once_with(**FORM, group="en", expected_account_key=KEY)


def test_pending_reservation_requires_matching_cancel_and_never_runs_afterward(clock):
    (faucet.STATE_DIR / "telegram.until").write_text(str(NOW + 900))
    job = reserve()
    assert job["dueAt"] == NOW + 960
    with pytest.raises(faucet.FaucetError):
        scheduled_claim.reserve(**FORM)
    with pytest.raises(faucet.FaucetError):
        scheduled_claim.cancel("wrong")
    assert scheduled_claim.public_state() == job
    scheduled_claim.cancel(job["id"])
    with pytest.raises(faucet.FaucetError):
        scheduled_claim.cancel(job["id"])
    clock.return_value = job["dueAt"]
    scheduled_claim.run_due(job["id"])
    assert scheduled_claim.public_state()["status"] == "cancelled"
    scheduled_claim.run_claim.assert_not_called()


def test_due_job_preserves_account_and_runs_once_even_on_reentry(clock):
    job = reserve(asset="trx", below="0.000001", bot_account=None, group="zh2")
    assert job["group"] == "zh2"
    job_id = job["id"]
    clock.return_value = job["dueAt"] - 1
    scheduled_claim.run_due(job_id)
    clock.return_value = job["dueAt"]
    scheduled_claim.run_due("wrong")
    scheduled_claim.run_claim.assert_not_called()
    assert scheduled_claim.public_state() == job

    def while_running(**kwargs):
        # 真正调用 CLI 前应完成状态落盘，并已释放 CLI 将要获取的锁。
        with faucet._locked():
            stored = json.loads((faucet.STATE_DIR / "scheduled-claim.json").read_text())
            assert stored["status"] == "running"
        assert scheduled_claim.public_state() == {**job, "status": "running"}
        with pytest.raises(faucet.FaucetError):
            scheduled_claim.cancel(job_id)
        # 即使出现新冷却，也不能通过再次预约覆盖仍在执行中的记录。
        faucet._cooldown("nile", "usdt", KEY).write_text(str(clock.return_value + 300))
        with pytest.raises(faucet.FaucetError):
            scheduled_claim.reserve(**FORM)
        assert scheduled_claim.run_due(job_id) == {**job, "status": "running"}
        return SKIPPED

    scheduled_claim.run_claim.side_effect = while_running
    result = scheduled_claim.run_due()
    assert result == scheduled_claim.public_state() == {
        **job, "status": "finished", "result": SKIPPED.model_dump(),
    }
    scheduled_claim.run_due(job_id)
    scheduled_claim.run_claim.assert_called_once_with(
        **(FORM | {"asset": "trx", "below": "0.000001", "bot_account": None}), group="zh2", expected_account_key=KEY,
    )


def test_expired_job_not_sent_after_restart(clock):
    job = reserve()
    clock.return_value = job["dueAt"] + 4 * 3600 + 1
    scheduled_claim.run_due()
    scheduled_claim.run_due(job["id"])
    assert scheduled_claim.public_state()["status"] == "expired"
    scheduled_claim.run_claim.assert_not_called()


def test_stale_running_job_after_grace_is_recovered_without_replay(clock):
    job = reserve()
    path = faucet.STATE_DIR / "scheduled-claim.json"
    record = json.loads(path.read_text())
    record["status"] = "running"
    path.write_text(json.dumps(record))
    clock.return_value = job["dueAt"] + scheduled_claim.GRACE_SECONDS + 1
    result = scheduled_claim.run_due(job["id"])
    assert result["status"] == "finished" and result["result"]["status"] == "uncertain"
    assert scheduled_claim.run_claim.call_count == 0
    assert scheduled_claim.run_due(job["id"]) == result
    assert scheduled_claim.run_claim.call_count == 0


def test_unexpected_failure_is_uncertain_private_and_never_retried(clock):
    job = reserve()
    clock.return_value = job["dueAt"]
    scheduled_claim.run_claim.side_effect = RuntimeError(f"private-detail {KEY}")
    result = scheduled_claim.run_due(job["id"])
    assert result["status"] == "finished"
    assert result["result"]["status"] == "uncertain" and result["result"]["code"] == 3
    assert result["result"]["lines"]
    assert "private-detail" not in json.dumps(result) and KEY not in json.dumps(result)
    assert "private-detail" not in (faucet.STATE_DIR / "scheduled-claim.json").read_text()
    scheduled_claim.run_due()
    assert scheduled_claim.public_state() == result
    scheduled_claim.run_claim.assert_called_once()


def _run_in_another_process(state_dir, now, started, resume):
    # 子进程不继承父进程的测试替身，必须重新指定临时目录、时钟和模拟执行器。
    from unittest.mock import patch

    def simulated(**kwargs):
        started.set()
        if not resume.wait(timeout=10):
            raise TimeoutError
        return SKIPPED

    with (
        patch.object(faucet, "STATE_DIR", state_dir),
        patch.object(time, "time", return_value=now),
        patch.object(scheduled_claim, "run_claim", side_effect=simulated),
        patch("subprocess.run", side_effect=AssertionError("不应调用外部命令")),
    ):
        assert scheduled_claim.run_due()["result"] == SKIPPED.model_dump()


def test_competing_process_does_not_replace_active_result(clock):
    import multiprocessing

    job = reserve()
    clock.return_value = job["dueAt"]
    context = multiprocessing.get_context("spawn")
    started, resume = context.Event(), context.Event()
    worker = context.Process(
        target=_run_in_another_process, args=(faucet.STATE_DIR, job["dueAt"], started, resume),
    )
    worker.start()
    try:
        assert started.wait(timeout=10)
        assert scheduled_claim.run_due() == {**job, "status": "running"}
        scheduled_claim.run_claim.assert_not_called()
    finally:
        resume.set()
        worker.join(timeout=10)
    assert worker.exitcode == 0
    assert scheduled_claim.public_state()["result"] == SKIPPED.model_dump()


def test_recover_lost_final_write_without_replaying(clock, monkeypatch):
    job = reserve()
    clock.return_value = job["dueAt"]
    save = faucet._save

    def interrupted(path, value):
        if json.loads(value)["status"] == "finished":
            raise OSError("private-detail")
        save(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(faucet, "_save", interrupted)
        with pytest.raises(faucet.FaucetError):
            scheduled_claim.run_due()
    assert scheduled_claim.public_state()["status"] == "running"
    assert scheduled_claim.run_due("wrong")["status"] == "running"
    recovered = scheduled_claim.run_due()
    assert recovered["status"] == "finished"
    assert recovered["result"]["status"] == "uncertain"
    assert scheduled_claim.run_due() == recovered
    scheduled_claim.run_claim.assert_called_once()


def test_four_hour_boundary_is_inclusive(clock):
    job = reserve()
    clock.return_value = job["dueAt"] + 4 * 3600
    assert scheduled_claim.run_due()["status"] == "finished"
    scheduled_claim.run_claim.assert_called_once()


@pytest.mark.parametrize("field", ["address", "group"])
def test_corrupt_record_never_executes_or_leaks_identity(clock, field):
    job = reserve()
    clock.return_value = job["dueAt"]
    path = faucet.STATE_DIR / "scheduled-claim.json"
    record = json.loads(path.read_text())
    record[field] = "private-detail"
    path.write_text(json.dumps(record))
    with pytest.raises(faucet.FaucetError) as error:
        scheduled_claim.run_due()
    assert "private-detail" not in str(error.value) and KEY not in str(error.value)
    scheduled_claim.run_claim.assert_not_called()


def test_result_does_not_reveal_bound_account_key(clock):
    job = reserve()
    clock.return_value = job["dueAt"]
    scheduled_claim.run_claim.return_value = ClaimResult(code=1, status="failed", lines=[KEY])
    assert KEY not in json.dumps(scheduled_claim.run_due())
    assert KEY not in json.dumps(scheduled_claim.public_state())
