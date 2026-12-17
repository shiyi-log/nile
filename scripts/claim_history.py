"""本机各入口共用的申请记录。每次申请单独原子写入，避免跨进程覆盖。"""

from __future__ import annotations

import logging
import os
import fcntl
from contextlib import contextmanager
from pathlib import Path
import re
import secrets
import stat
import time
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from scripts import testnet_faucet as faucet
from scripts.faucet_groups import GroupId
from scripts.tron_readonly import tron_address_to_hex
from scripts.web_claim import ClaimResult, _REPORT_LINE

LIMIT = 50
MAX_ENTRY_BYTES = 1024 * 1024
EntryId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
Source = Literal["web", "cli", "scheduled", "backfill"]
logger = logging.getLogger(__name__)


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class Selection(_Record):
    network: Literal["nile", "shasta"]
    address: str
    asset: Literal["trx", "usdt", "both"]
    group: GroupId
    botAccount: int | None = Field(gt=0, lt=2**63)
    accountId: int | None = Field(default=None, gt=0, lt=2**63)
    below: str | None = Field(max_length=80, pattern=r"^[0-9]+(\.[0-9]{1,6})?$")

    @field_validator("address")
    @classmethod
    def public_address(cls, value: str) -> str:
        tron_address_to_hex(value)
        return value

    @model_validator(mode="after")
    def account_type(self) -> Self:
        if self.botAccount is not None and self.accountId is not None:
            raise ValueError("申请账号类型冲突")
        return self


class Transaction(_Record):
    asset: Literal["trx", "usdt"]
    txid: str = Field(pattern=r"^[a-f0-9]{64}$")
    amount: str = Field(max_length=86, pattern=r"^[0-9]+(\.[0-9]{1,6})?$")
    timestamp: int = Field(gt=0, le=253402300799999)


class Entry(_Record):
    id: EntryId
    timestamp: int = Field(gt=0, le=253402300799999)
    source: Source
    data: Selection
    result: ClaimResult
    transactions: list[Transaction] = Field(default_factory=list, max_length=2)

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        if self.source == "backfill":
            assets = {"trx", "usdt"} if self.data.asset == "both" else {self.data.asset}
            if (self.result.status != "increased" or self.result.code != 0
                    or {tx.asset for tx in self.transactions} != assets
                    or len({tx.txid for tx in self.transactions}) != len(assets)
                    or len(self.transactions) != len(assets)):
                raise ValueError("补录记录与交易明细不一致")
        elif self.transactions:
            raise ValueError("未核验交易的普通申请不能标记为已确认")
        return self

    @field_validator("result")
    @classmethod
    def public_result(cls, result: ClaimResult) -> ClaimResult:
        # 持久化前和读取时均只允许水龙头固定文案，绝不存放原始日志或账号指纹。
        lines = [line for line in result.lines if _REPORT_LINE.fullmatch(line) or line in (
            "领取操作失败，请核实群消息和账号状态。",
            "领取结果未确认，请先检查群消息和余额，避免重复发送。",
            "无法启动本地领币脚本，本次未发送。",
            "预约执行中断，结果未确认。请核实群消息和余额，不会自动重发。",
        )]
        return result.model_copy(update={"lines": lines})


class History(_Record):
    entries: list[Entry]


def _directory(*, create: bool = False) -> Path:
    root = faucet.STATE_DIR
    folder = root / "claim-history"
    if root.is_symlink() or folder.is_symlink():
        raise ValueError("申请记录目录无效")
    if create:
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.exists() and root.stat().st_uid != os.getuid():
        raise ValueError("申请记录目录属主无效")
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.exists() and (not folder.is_dir() or folder.stat().st_uid != os.getuid()):
        raise ValueError("申请记录目录无效")
    return folder


@contextmanager
def _history_lock():
    # 历史记录写入和清理可在申请完成后并发发生，使用专用阻塞锁串行化这些文件操作。
    folder = _directory(create=True)
    path = folder / "history.lock"
    if path.is_symlink():
        raise ValueError("申请记录锁路径无效")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "r+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _paths(folder: Path) -> list[Path]:
    # 文件名前缀为固定长度的毫秒时间，查询和保留上限均以申请时间为准。
    if not folder.exists():
        return []
    files = (p for p in folder.iterdir() if re.fullmatch(r"[0-9]{15}-[a-f0-9]{32}\.json", p.name))
    return sorted(files, reverse=True)


def read_history() -> History:
    entries = []
    for path in _paths(_directory())[:LIMIT]:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            # 另一标签页可能刚刚清空了该条记录。
            continue
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ValueError("申请记录文件无效")
            raw = handle.read(MAX_ENTRY_BYTES + 1)
        if len(raw) > MAX_ENTRY_BYTES:
            raise ValueError("申请记录文件过大")
        entry = Entry.model_validate_json(raw)
        if path.name != _filename(entry):
            raise ValueError("申请记录编号无效")
        entries.append(entry)
    return History(entries=entries)


def clear_history(ids: set[str]) -> History:
    # 只移除用户确认过的记录，并发到达的新申请继续保留。
    with _history_lock():
        for path in _paths(_directory()):
            if path.stem.split("-")[1] in ids:
                path.unlink(missing_ok=True)
        return read_history()


def _filename(entry: Entry) -> str:
    return f"{entry.timestamp:015d}-{entry.id}.json"


def store(entry: Entry) -> None:
    # 写入、保留上限清理和用户确认清理共用同一把跨进程文件锁。
    with _history_lock():
        folder = _directory(create=True)
        path = folder / _filename(entry)
        faucet._save(path, entry.model_dump_json())
        for old in _paths(folder)[LIMIT:]:
            old.unlink(missing_ok=True)


def record(source: Source, data: dict, result: ClaimResult, *, timestamp: int, entry_id: str | None = None) -> str | None:
    """领取结束后尽力保存，写入异常不得改变领取结果、冷却或触发重发。"""
    try:
        entry = Entry(
            id=entry_id or secrets.token_hex(16), timestamp=timestamp, source=source,
            data=Selection.model_validate(data), result=result,
        )
        store(entry)
        return entry.id
    except (OSError, ValueError, faucet.FaucetError):
        logger.warning("未能保存本机申请记录，请核对目录权限。请勿重复提交。")
        return None


def timestamp_ms() -> int:
    return time.time_ns() // 1_000_000
