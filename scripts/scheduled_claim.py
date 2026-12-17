"""多账号循环领取，兼容已确认的旧预约。只保存时间、公开参数、账号指纹和经过筛选的结果。"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import secrets
import time
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from scripts import claim_history, testnet_faucet as faucet
from scripts.faucet_groups import DEFAULT_GROUP, GroupId
from scripts.web_claim import ClaimResult, run_claim

INTERVAL_HOURS = 25
INTERVAL_SECONDS = INTERVAL_HOURS * 3600
GRACE_SECONDS = 4 * 60 * 60
# 与冷却记录的时间上限一致，拒绝误传的毫秒时间戳。
MAX_DUE_AT = 253402300799
ENDED_RECURRING_LIMIT = 50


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
    dueAt: int = Field(gt=0, le=MAX_DUE_AT)
    # 仅旧文件允许缺少周期，不能扩大升级前确认的发送范围。
    intervalHours: int | None = Field(default=None, ge=INTERVAL_HOURS, le=INTERVAL_HOURS)
    stopRequested: bool = False
    lastDueAt: int | None = Field(default=None, gt=0, le=MAX_DUE_AT)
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
        if self.intervalHours is None:
            if self.stopRequested or self.lastDueAt is not None or (self.status == "finished") != (self.result is not None):
                raise ValueError("旧预约状态和结果不匹配")
        else:
            if self.status in ("finished", "expired") or (self.stopRequested and self.status != "running"):
                raise ValueError("循环任务状态无效")
            if (self.lastDueAt is None) != (self.result is None):
                raise ValueError("上轮时间和结果不匹配")
            if self.lastDueAt is not None and self.dueAt != self.lastDueAt + INTERVAL_SECONDS:
                raise ValueError("循环任务时间不匹配")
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


_RECURRING = TypeAdapter(list[_Job])
_LEGACY_EXCLUDE = {"intervalHours", "stopRequested", "lastDueAt"}


def _read() -> list[_Job]:
    # 新旧文件互不覆盖。原预约到期后仍按原格式保存结果。
    root = faucet.STATE_DIR
    old, current = root / "scheduled-claim.json", root / "scheduled-jobs.json"
    try:
        if root.is_symlink() or old.is_symlink() or current.is_symlink():
            raise ValueError("预约路径无效")
        jobs = _RECURRING.validate_json(current.read_bytes(), strict=True) if current.exists() else []
        if any(job.intervalHours is None for job in jobs):
            raise ValueError("缺少循环周期")
        if old.exists():
            legacy = _Job.model_validate_json(old.read_bytes())
            if legacy.intervalHours is not None:
                raise ValueError("旧预约不能循环")
            jobs.append(legacy)
        if len({job.id for job in jobs}) != len(jobs):
            raise ValueError("任务编号重复")
        return jobs
    except (OSError, ValueError):
        raise faucet.FaucetError("无法读取预约记录，请检查本地配置。") from None


@contextmanager
def _state_lock():
    # 领取子进程可能长时间持有水龙头锁，停止任务只需等待短暂的状态写入。
    root = faucet.STATE_DIR
    try:
        if root.is_symlink() or root.stat().st_uid != os.getuid():
            raise OSError
        fd = os.open(root / "scheduled-state.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield
    except OSError:
        raise faucet.FaucetError("无法更新预约状态，请核实本地记录。") from None


def _store(jobs: list[_Job], job: _Job) -> dict:
    try:
        if job.intervalHours is None:
            faucet._save(faucet.STATE_DIR / "scheduled-claim.json", job.model_dump_json(exclude=_LEGACY_EXCLUDE))
        else:
            recurring = [item for item in jobs if item.intervalHours is not None]
            active = [item for item in recurring if item.status != "cancelled"]
            # 文件里的已停止任务按停止顺序排列，不能用计划时间推断停止时间。
            ended = [item for item in recurring if item.status == "cancelled" and item.id != job.id]
            if job.status == "cancelled":
                ended.append(job)
            recurring = active + ended[-ENDED_RECURRING_LIMIT:]
            faucet._save(faucet.STATE_DIR / "scheduled-jobs.json", _RECURRING.dump_json(recurring).decode())
    except OSError:
        raise faucet.FaucetError("预约状态保存失败，请核实本地记录后再操作。") from None
    return job.public()


def public_jobs() -> list[dict]:
    order = {"running": 0, "pending": 1}
    jobs = sorted(_read(), key=lambda item: (order.get(item.status, 2), item.dueAt))
    return [job.public() for job in jobs]


def public_state() -> dict | None:
    jobs = public_jobs()
    return jobs[0] if jobs else None


def reserve(
    *, network: str, address: str, asset: str, bot_account: int | None, below: str | None,
    group: GroupId = DEFAULT_GROUP, due_at: int | None = None, account_id: int | None = None,
) -> dict:
    with faucet._locked():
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
            if type(due_at) is not int or due_at > MAX_DUE_AT - INTERVAL_SECONDS:
                raise faucet.FaucetError("预约时间无效，请重新选择。")
            if due_at <= now:
                raise faucet.FaucetError("预约时间必须晚于当前时间。")
            if until > now and due_at < until + 60:
                raise faucet.FaucetError("预约时间不能早于所选币种冷却结束后 1 分钟。")
            job = _Job(
                id=secrets.token_hex(16), network=network, address=address, asset=asset, group=group,
                botAccount=bot_account, accountId=account_id if bot_account is None else None,
                below=below, dueAt=due_at, accountKey=key, intervalHours=INTERVAL_HOURS,
            )
        except (OSError, ValueError):
            raise faucet.FaucetError("无法核实预约参数、账号或冷却记录。") from None
        with _state_lock():
            jobs = _read()
            for other in jobs:
                if other.status not in ("pending", "running") or other.accountKey != key or other.network != network:
                    continue
                # 换群不能绕过同一账号同一时刻的重复检查。旧预约不占用之后的轮次。
                delta = other.dueAt - due_at
                if delta % INTERVAL_SECONDS == 0 and (other.intervalHours or delta >= 0):
                    if other.asset == "both" or other.asset in assets:
                        raise faucet.FaucetError("该账号在这个时间已有相同币种的任务，请勿重复添加。")
            jobs.append(job)
            return _store(jobs, job)


def cancel(job_id: str) -> dict:
    with _state_lock():
        jobs = _read()
        job = next((item for item in jobs if item.id == job_id), None)
        if job and job.status == "pending":
            job.status = "cancelled"
        elif job and job.intervalHours and job.status == "running" and not job.stopRequested:
            job.stopRequested = True
        else:
            raise faucet.FaucetError("任务已结束或正在停止，请刷新状态。")
        return _store(jobs, job)


def _eligible(job: _Job) -> bool:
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
            result, timestamp=started or (job.lastDueAt or job.dueAt) * 1000,
            entry_id=None if job.intervalHours else job.id,
        )
    except Exception:
        pass


def _advance(job: _Job, result: ClaimResult) -> None:
    job.result = result
    if job.intervalHours is None:
        job.status = "finished"
        return
    job.lastDueAt = job.dueAt
    job.dueAt += INTERVAL_SECONDS
    job.status = "cancelled" if job.stopRequested else "pending"
    job.stopRequested = False


def _finish(running: _Job, result: ClaimResult, started: int) -> dict:
    with _state_lock():
        # 执行期间可能收到停止请求，或其他任务被修改，不能用执行前的快照覆盖。
        jobs = _read()
        job = next((item for item in jobs if item.id == running.id), None)
        if job is None or job.status != "running" or job.dueAt != running.dueAt:
            raise faucet.FaucetError("执行中的任务状态已改变，请核实记录。")
        _advance(job, result)
        state = _store(jobs, job)
    _record_finished(job, result, started=started)
    return state


def run_due(job_id: str | None = None) -> dict | None:
    """每次最多执行一个到期轮次，指定编号时绝不改为执行其他任务。"""
    previous = public_jobs()
    now = int(time.time())

    def priority(item: dict) -> tuple[int, int]:
        due = item["dueAt"]
        if item["status"] == "running":
            return 0, due
        if item["status"] != "pending":
            return 4, due
        if due > now:
            return 3, due
        # 先处理仍在宽限期内的最早轮次，已过期的记录稍后再更新。
        if item["intervalHours"]:
            due += (now - due) // INTERVAL_SECONDS * INTERVAL_SECONDS
        return (1 if now <= due + GRACE_SECONDS else 2), due

    candidates = (job for job in previous if job_id is None or job["id"] == job_id)
    target = min(candidates, key=priority, default=None)
    if not target:
        return previous[0] if previous else None
    if target["status"] != "running" and (target["status"] != "pending" or time.time() < target["dueAt"]):
        return target

    try:
        fd = os.open(faucet.STATE_DIR / "scheduled-claim.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError:
        raise faucet.FaucetError("无法打开预约执行锁，请检查本地配置。") from None
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return next((j for j in public_jobs() if j["id"] == target["id"]), None)

        with faucet._locked(), _state_lock():
            jobs = _read()
            job = next((item for item in jobs if item.id == target["id"]), None)
            if not job or job.dueAt != target["dueAt"] or not _eligible(job):
                return job.public() if job else None
            recovered = job.status == "running"
            if recovered:
                # 已能获取执行锁，残留的运行状态属于中断轮次，不能重发。
                result = _unknown()
                _advance(job, result)
                state = _store(jobs, job)
            else:
                now = int(time.time())
                if job.intervalHours:
                    # 直接定位最近的计划时间，服务长期离线也不会集中补发。
                    missed = (now - job.dueAt) // INTERVAL_SECONDS
                    if now > job.dueAt + missed * INTERVAL_SECONDS + GRACE_SECONDS:
                        missed += 1
                    if missed:
                        job.dueAt += (missed - 1) * INTERVAL_SECONDS
                        _advance(job, ClaimResult(code=0, status="skipped", lines=[
                            f"已错过 {missed} 轮执行时间，未补发。"
                        ]))
                        if job.dueAt > now:
                            return _store(jobs, job)
                elif now > job.dueAt + GRACE_SECONDS:
                    job.status = "expired"
                    return _store(jobs, job)
                job.status = "running"
                _store(jobs, job)

        if recovered:
            _record_finished(job, result)
            return state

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
            state = _finish(job, result, started)
        return state
