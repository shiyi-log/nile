"""只用临时目录和模拟调用验证本机共享历史。"""

from concurrent.futures import ThreadPoolExecutor
import os
from threading import Event, Thread
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from scripts import claim_history as history, testnet_faucet as faucet, web
from scripts.web_claim import ClaimResult

BASE = "http://127.0.0.1:2250"
DATA = dict(address="T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm", network="nile", asset="both",
            botAccount=None, below=None, group="en")
RESULT = ClaimResult(code=0, status="skipped", lines=["余额已达到阈值，跳过申请。"])
TIME = 1800000000000


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(faucet, "STATE_DIR", tmp_path / "config")
    monkeypatch.delenv("NILE_HISTORY_PARENT", raising=False)
    forbidden = Mock(side_effect=AssertionError("历史记录不得发送消息或联网"))
    monkeypatch.setattr("subprocess.run", forbidden)
    monkeypatch.setattr("socket.create_connection", forbidden)
    monkeypatch.setattr(faucet, "_send", forbidden)
    yield
    forbidden.assert_not_called()


@pytest.fixture
def client():
    return TestClient(web.app, base_url=BASE, headers={"Origin": BASE, "X-Nile-Client": "web"})


def test_cli_preview_check_and_child_do_not_duplicate_history(client, monkeypatch):
    node = Mock()
    node.return_value.account_balance_sun.return_value = 40_000_000
    monkeypatch.setattr(faucet, "TronReadonlyClient", node)
    args = ["--network", "nile", "--address", DATA["address"]]
    assert faucet.main(args) == 0
    assert faucet.main([*args, "--check"]) == 0
    assert client.get("/api/history").json() == {"entries": []}
    assert not faucet.STATE_DIR.exists()
    claim = [*args, "--claim", "--below", "10.500000"]
    assert faucet.main(claim) == 0
    monkeypatch.setenv("NILE_HISTORY_PARENT", "1")
    assert faucet.main(claim) == 0
    entries = client.get("/api/history").json()["entries"]
    assert len(entries) == 1
    row, = entries
    assert row["source"] == "cli" and row["result"]["status"] == "skipped"
    assert row["data"] == DATA | {"asset": "trx", "below": "10.5", "accountId": 1}


def test_backfill_persists_one_row_with_two_receipts(client):
    txs = [history.Transaction(asset=asset, txid=char * 64, timestamp=TIME + 1000, amount="2.5")
           for asset, char in [("trx", "a"), ("usdt", "b")]]
    row = history.Entry(id="c"*32, timestamp=TIME, source="backfill", data=DATA,
                        result=ClaimResult(status="increased", code=0, lines=["private-detail"]),
                        transactions=txs)
    history.store(row)
    history.store(row)
    response = client.get("/api/history")
    assert "private-detail" not in response.text
    assert response.json()["entries"] == [row.model_dump()]
    path, = (faucet.STATE_DIR / "claim-history").glob("*.json")
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(ValueError):
        history.Entry.model_validate(row.model_dump() | {"transactions": [txs[0].model_dump()]})
    with pytest.raises(ValueError):
        history.Entry.model_validate(row.model_dump() | {"source": "web"})


def test_concurrent_writes_keep_latest_fifty_and_clear_only_confirmed_snapshot(client):
    def write(n):
        return history.record("cli", DATA, RESULT, timestamp=TIME + n)

    with ThreadPoolExecutor(max_workers=5) as pool:
        ids = list(pool.map(write, range(60)))
    rows = client.get("/api/history").json()["entries"]
    assert [row["id"] for row in rows] == ids[-50:][::-1]
    assert len(list((faucet.STATE_DIR / "claim-history").glob("*.json"))) == 50
    survivor = write(60)
    until = faucet.STATE_DIR / "nile-trx.until"
    until.write_text("1800000000")
    original = faucet.STATE_DIR / "scheduled-claim.json"
    original.write_text("existing")
    response = client.post("/api/history/clear", json={"ids": ids[-50:], "confirmed": True})
    assert [row["id"] for row in response.json()["entries"]] == [survivor]
    assert until.read_text() == "1800000000" and original.read_text() == "existing"


def test_history_clear_and_writes_respect_shared_faucet_lock(client):
    identifier = history.record("cli", DATA, RESULT, timestamp=TIME)
    acquired = Event()
    release = Event()
    finished = Event()
    response = []

    def hold_faucet_lock():
        with history._history_lock():
            acquired.set()
            assert release.wait(timeout=2)

    worker = Thread(target=hold_faucet_lock)
    worker.start()
    assert acquired.wait(timeout=2)
    clearer = Thread(target=lambda: (response.append(client.post(
        "/api/history/clear", json={"ids": [identifier], "confirmed": True},
    )), finished.set()))
    clearer.start()
    try:
        assert not finished.wait(timeout=0.05)
        assert history.read_history().entries[0].id == identifier
        wrote = Event()
        result = []

        def write_while_locked():
            result.append(history.record("cli", DATA, RESULT, timestamp=TIME + 1))
            wrote.set()

        writer = Thread(target=write_while_locked)
        writer.start()
        assert not wrote.wait(timeout=0.05)
    finally:
        release.set()
        worker.join(timeout=2)
    clearer.join(timeout=2)
    writer.join(timeout=2)
    assert response[0].status_code == 200
    assert result[0]
    # 清理与并发写入串行化，不会删掉清理请求确认后创建的新记录。
    assert {entry.id for entry in history.read_history().entries} == {result[0]}


@pytest.mark.parametrize("changes", [{"ids": ["../file"]}, {"ids": []}, {"confirmed": 1},
                                     {"confirmed": False}, {"ids": ["a" * 32] * 51}])
def test_clear_requires_snapshot_and_confirmation(client, changes):
    identifier = history.record("web", DATA, RESULT, timestamp=TIME)
    response = client.post("/api/history/clear", json={"confirmed": True, "ids": [identifier]} | changes)
    assert response.status_code == 422
    assert history.read_history().entries[0].id == identifier


def test_corrupt_history_is_not_an_empty_response(client):
    history.record("cli", DATA, RESULT, timestamp=TIME)
    path, = (faucet.STATE_DIR / "claim-history").glob("*.json")
    path.write_text("private-detail")
    response = client.get("/api/history")
    assert response.status_code == 500 and "private-detail" not in response.text


def test_history_read_refuses_symlinked_record(client, tmp_path):
    identifier = history.record("cli", DATA, RESULT, timestamp=TIME)
    path, = (faucet.STATE_DIR / "claim-history").glob("*.json")
    target = tmp_path / "outside.json"
    target.write_text(path.read_text())
    path.unlink()
    path.symlink_to(target)
    response = client.get("/api/history")
    assert response.status_code == 500
    assert "private-detail" not in response.text
    assert target.is_file() and identifier


def test_history_read_refuses_fifo_without_blocking_and_releases_write_lock(client, tmp_path):
    folder = faucet.STATE_DIR / "claim-history"
    folder.mkdir(parents=True)
    fifo = folder / f"{TIME + 1:015d}-{'d' * 32}.json"
    os.mkfifo(fifo)
    response = client.get("/api/history")
    assert response.status_code == 500
    assert history.record("cli", DATA, RESULT, timestamp=TIME + 2)


def test_history_snapshot_does_not_wait_for_sender_faucet_lock(client):
    from scripts import web

    history.record("cli", DATA, RESULT, timestamp=TIME)
    started = Event()
    release = Event()

    def hold_faucet_lock():
        with faucet._locked():
            started.set()
            assert release.wait(timeout=2)

    worker = Thread(target=hold_faucet_lock)
    worker.start()
    assert started.wait(timeout=2)
    try:
        # 历史独立锁不能与领取等待的水龙头锁形成环路。
        result = client.get("/api/history")
        assert result.status_code == 200
    finally:
        release.set()
        worker.join(timeout=2)


def test_history_write_failure_does_not_replay_or_replace_claim_result(client, monkeypatch):
    invoke = Mock(return_value=RESULT)
    monkeypatch.setattr(web, "run_claim", invoke)
    monkeypatch.setattr(history, "store", Mock(side_effect=OSError("private-detail")))
    result = client.post("/api/claim", json=DATA | {"botAccount": 1, "confirmed": True})
    assert result.json() == RESULT.model_dump() | {"historyId": None}
    invoke.assert_called_once()


def test_failed_fixed_address_preflight_message_is_kept_in_claim_history(client, monkeypatch):
    message = "TRX 接收地址与所选独立账号的绑定不一致。"
    monkeypatch.setattr(web, "run_claim", Mock(return_value=ClaimResult(code=1, status="failed", lines=[message])))
    result = client.post("/api/claim", json=DATA | {"botAccount": 1, "confirmed": True})
    entry = client.get("/api/history").json()["entries"][0]
    assert entry["result"]["lines"] == [message]
    assert result.json()["status"] == entry["result"]["status"] == "failed"
