"""单次预约领取。只保存时间、公开参数、账号指纹和经过筛选的结果。"""

from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import secrets
import time
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from scripts import claim_history, testnet_faucet as faucet
from scripts.faucet_groups import DEFAULT_GROUP, GroupId
from scripts.web_claim import ClaimResult, run_claim

GRACE_SECONDS = 4 * 60 * 60
# 与冷却记录的时间上限一致，拒绝误传的毫秒时间戳。
MAX_DUE_AT = 253402300799


class _Job(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    network: Literal["nile", "shasta"]
    address: str
    asset: Literal["trx", "usdt", "both"]
    # 旧版预约只会发到英文群。新预约保存确认时的群组，执行时不读取页面选择。
    group: GroupId = DEFAULT_GROUP
    botAccount: int | None = Field(gt=0, lt=2**63)
    # 旧预约没有该字段，缺省表示当时的独立账号 1 或 Bot 账号。
    accountId: int | None = Field(default=None, gt=0, lt=2**63)
    below: str | None = Field(max_length=80)
    dueAt: int = Field(gt=0)
    status: Literal["pending", "running", "finished", "cancelled", "expired"] = "pending"
    result: ClaimResult | None = None
    accountKey: str = Field(pattern=r"^[a-f0-9]{64}$", repr=False)

    @model_validator(mode="after")
    def validate_job(self) -> Self:
        # 从磁盘恢复时也核验参数，损坏的记录不能触发领取。
        faucet.tron_address_to_hex(self.address)
        if self.below is not None:
            if self.asset == "both":
                raise ValueError("双币模式不支持阈值")
            try:
                faucet._threshold(self.below)
            except argparse.ArgumentTypeError as error:
                raise ValueError("阈值无效") from error
        if (self.status == "finished") != (self.result is not None):
            raise ValueError("预约状态和结果不匹配")
        if self.botAccount is not None and self.accountId is not None:
            raise ValueError("预约账号类型冲突")
        return self

    def public(self) -> dict:
        data = self.model_dump(mode="json", exclude={"accountKey"})
        if self.accountId is None:
            # 保持旧预约公开结构，旧页面和调用方无需升级即可读取。
            data.pop("accountId", None)
        if self.result and any(self.accountKey in line for line in self.result.lines):
            data["result"] = _unknown().model_dump(mode="json")
        return data


def _path() -> Path:
    return faucet.STATE_DIR / "scheduled-claim.json"


def _read() -> _Job | None:
    try:
        path = _path()
        if faucet.STATE_DIR.is_symlink() or path.is_symlink():
            raise ValueError("预约路径无效")
        return _Job.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise faucet.FaucetError("无法读取预约记录，请检查本地配置。") from None


def _store(job: _Job) -> dict:
    try:
        faucet._save(_path(), job.model_dump_json())
    except OSError:
        raise faucet.FaucetError("预约状态保存失败，请核实本地记录后再操作。") from None
    return job.public()


def public_state() -> dict | None:
    job = _read()
    return job.public() if job else None


def reserve(
    *, network: str, address: str, asset: str, bot_account: int | None, below: str | None,
    group: GroupId = DEFAULT_GROUP, due_at: int | None = None, account_id: int | None = None,
) -> dict:
    with faucet._locked():
        previous = _read()
        if previous and previous.status in ("pending", "running"):
            raise faucet.FaucetError("已有待执行或执行中的预约，不能覆盖。")
        assets = ("trx", "usdt") if asset == "both" else (asset,)
        item = argparse.Namespace(
            network=network, address=address, asset=assets[0], bot_account=bot_account, group=group,
            account_id=account_id,
        )
        try:
            if bot_account is not None and account_id is not None:
                raise faucet.FaucetError("不能同时选择 Bot 账号和独立账号")
            from scripts import telegram_accounts

            if bot_account is None:
                telegram_accounts.require_address(account_id or 1, address)
            key = faucet._account_key(item)
            if bot_account is not None:
                telegram_accounts.require_address_for_identity(key, address)
            until = max(
                max(faucet._until(faucet._cooldown(network, coin, key)), faucet._shared_until(network, coin))
                for coin in assets
            )
            # 在账号和冷却核验完成后再比较时间，绝不自动改动用户确认的指定时间。
            now = time.time()
            if due_at is None:
                if until <= now:
                    raise faucet.FaucetError("所选币种当前没有冷却，无需预约。")
                due_at = until + 60
            if type(due_at) is not int or due_at > MAX_DUE_AT:
                raise faucet.FaucetError("预约时间无效，请重新选择。")
            if due_at <= now:
                raise faucet.FaucetError("预约时间必须晚于当前时间。")
            if until > now and due_at < until + 60:
                raise faucet.FaucetError("预约时间不能早于所选币种冷却结束后 1 分钟。")
            job = _Job(
                id=secrets.token_hex(16), network=network, address=address, asset=asset, group=group,
                botAccount=bot_account, accountId=account_id if bot_account is None else None,
                below=below, dueAt=due_at, accountKey=key,
            )
        except (OSError, ValueError):
            raise faucet.FaucetError("无法核实预约参数、账号或冷却记录。") from None
        return _store(job)


def cancel(job_id: str) -> dict:
    with faucet._locked():
        job = _read()
        if job is None or job.id != job_id or job.status != "pending":
            raise faucet.FaucetError("只能取消当前待执行的预约，请刷新状态。")
        job.status = "cancelled"
        return _store(job)


def _eligible(job: _Job, job_id: str | None) -> bool:
    if job_id is not None and job.id != job_id:
        return False
    return job.status == "running" or (job.status == "pending" and time.time() >= job.dueAt)


def _unknown() -> ClaimResult:
    return ClaimResult(
        code=3, status="uncertain", lines=["预约执行中断，结果未确认。请核实群消息和余额，不会自动重发。"],
    )


def _record_finished(job: _Job, result: ClaimResult, *, started: int | None = None) -> None:
    # 预约状态先落盘，不能因历史写入失败而重发领币命令。
    try:
        data = job.model_dump(mode="json", exclude={"accountKey"})
        claim_history.record(
            "scheduled", {key: data.get(key) for key in claim_history.Selection.model_fields},
            result, timestamp=started or job.dueAt * 1000, entry_id=job.id,
        )
    except Exception:
        pass


def _finish(job: _Job, result: ClaimResult, *, started: int | None = None, write_history: bool = True) -> dict:
    job.status = "finished"
    job.result = result
    state = _store(job)
    if write_history:
        _record_finished(job, result, started=started)
    return state


def run_due(job_id: str | None = None) -> dict | None:
    """由外部调度器轮询，单个预约至多启动一次领取进程。"""
    previous = _read()
    if previous is None or not _eligible(previous, job_id):
        return previous.public() if previous else None

    # 脚本子进程需要自行获取水龙头锁。专用执行锁贯穿整个任务，进程中断后由系统释放。
    try:
        fd = os.open(faucet.STATE_DIR / "scheduled-claim.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError:
        raise faucet.FaucetError("无法打开预约执行锁，请检查本地配置。") from None
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return public_state()

        recovered: tuple[_Job, ClaimResult, dict] | None = None
        with faucet._locked():
            # 上一次读取后，用户可能已经取消了旧任务并创建了另一条预约。
            job = _read()
            if job is None or not _eligible(job, previous.id):
                return job.public() if job else None
            if job.status == "running":
                # 能获取执行锁却残留 running，说明先前执行者已退出，不能再发。
                uncertain = _unknown()
                recovered = (job, uncertain, _finish(job, uncertain, write_history=False))
            if time.time() > job.dueAt + GRACE_SECONDS:
                if recovered is None:
                    job.status = "expired"
                    return _store(job)
            elif recovered is None:
                job.status = "running"
                _store(job)

        if recovered is not None:
            recovered_job, result, state = recovered
            _record_finished(recovered_job, result)
            return state

        # 只有持执行锁的进程能更改 running，领取和登录占用水龙头锁时仍可写回结果。
        started = claim_history.timestamp_ms()
        result = _unknown()
        try:
            claim_args = dict(
                network=job.network, address=job.address, asset=job.asset, bot_account=job.botAccount,
                below=job.below, group=job.group, expected_account_key=job.accountKey,
            )
            if job.accountId is not None:
                claim_args["account_id"] = job.accountId
            report = run_claim(**claim_args)
            result = ClaimResult.model_validate(report)
        except Exception:
            # 不能从异常推断消息未发出，也不向浏览器透传错误详情。
            pass
        finally:
            state = _finish(job, result, started=started)
        return state
