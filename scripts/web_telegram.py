"""仅供本机水龙头使用的 Telegram 个人账号配置和登录。"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import json
import secrets
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from telethon import errors

from scripts import telegram_account_login as login
from scripts import telegram_accounts
from scripts import testnet_faucet as faucet
from scripts.telegram_secrets import TelegramSecretBox

router = APIRouter(prefix="/api/telegram")
ACTION_LOCK = Lock()
FLOW_SECONDS = 300
RESEND_SECONDS = 60
API_FILE = "telegram-api.enc"
PROFILE_FILE = "telegram.enc"


class PrivateInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class Settings(PrivateInput):
    api_id: str = Field(alias="apiId", pattern=r"^[1-9][0-9]{0,9}$", repr=False)
    api_hash: str = Field(alias="apiHash", pattern=r"^[a-fA-F0-9]{32}$", repr=False)


class Start(PrivateInput):
    phone: str = Field(max_length=48, repr=False)
    replace: bool
    account_id: int | None = Field(default=None, alias="accountId", gt=0, lt=2**63)
    address: str | None = None
    label: str = Field(default="", max_length=telegram_accounts.MAX_LABEL)

    @field_validator("address")
    @classmethod
    def valid_address(cls, value: str | None) -> str | None:
        if value is not None:
            from scripts.tron_readonly import tron_address_to_hex
            tron_address_to_hex(value)
        return value


class Flow(PrivateInput):
    flow: str = Field(min_length=1, max_length=96, repr=False)


class Verify(Flow):
    code: str = Field(pattern=r"^[0-9]{4,8}$", repr=False)


class Password(Flow):
    password: str = Field(min_length=1, max_length=256, repr=False)


class Status(BaseModel):
    configured: bool
    loggedIn: bool
    apiIdHint: str | None


class BindAccount(PrivateInput):
    account_id: int = Field(alias="accountId", gt=0, lt=2**63)
    address: str
    label: str | None = Field(default=None, max_length=telegram_accounts.MAX_LABEL)
    expected_address: str | None = Field(default=None, alias="expectedAddress")
    expected_label: str = Field(default="", alias="expectedLabel", max_length=telegram_accounts.MAX_LABEL)
    confirmed: bool

    @field_validator("address")
    @classmethod
    def valid_address(cls, value: str) -> str:
        from scripts.tron_readonly import tron_address_to_hex
        tron_address_to_hex(value)
        return value

    @field_validator("confirmed")
    @classmethod
    def explicit_confirmation(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请确认固定地址绑定")
        return value


@dataclass(repr=False)
class Pending:
    token: str
    phone: str
    code_hash: str
    session_string: str
    profile_version: tuple[tuple[int, int] | None, tuple[int, int] | None, tuple[int, int] | None]
    account_id: int | None = None
    new_address: str | None = None
    new_label: str = ""
    modern: bool = False
    step: Literal["code", "password"] = "code"
    failures: int = 0


class LoginSession:
    """单进程只保留一条短期登录流程，空闲时也会自动销毁。"""

    def __init__(self):
        self.pending: Pending | None = None
        self.next_start = 0.0
        self.timer: asyncio.TimerHandle | None = None

    def clear(self) -> None:
        self.pending = None
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def current(self, data: Flow) -> Pending:
        if self.timer is not None and asyncio.get_running_loop().time() >= self.timer.when():
            self.clear()
        if not self.pending or not secrets.compare_digest(self.pending.token.encode(), data.flow.encode()):
            raise HTTPException(410, "本次登录已失效，请重新获取验证码。")
        return self.pending


session = LoginSession()


@contextmanager
def _operation():
    # 同时排斥网页领取与命令行写入，等待用户输入时不长期占用命令行文件锁。
    if not ACTION_LOCK.acquire(blocking=False):
        raise HTTPException(409, "正在领取或处理账号操作，请稍后再试。")
    try:
        with faucet._locked():
            yield
    except faucet.FaucetError:
        raise HTTPException(409, "本机水龙头正在使用或配置目录不可用。") from None
    except (OSError, ValueError):
        session.clear()
        raise HTTPException(500, "无法读写本机 Telegram 配置，请检查文件和密钥。") from None
    finally:
        ACTION_LOCK.release()


def _box() -> TelegramSecretBox:
    root = faucet.STATE_DIR
    key = root / "telegram.key"
    profile = root / PROFILE_FILE
    settings = root / API_FILE
    if any(path.is_symlink() for path in (root, key, profile, settings)):
        raise ValueError("配置文件路径无效")
    account_store = root / telegram_accounts.ACCOUNTS_FILE
    if any(path.is_symlink() for path in (account_store,)):
        raise ValueError("配置文件路径无效")
    if not key.is_file() and (profile.exists() or settings.exists() or account_store.exists()):
        raise ValueError("原密钥缺失")
    return TelegramSecretBox(key, profile)


def _credentials() -> tuple[int, str] | None:
    path = faucet.STATE_DIR / API_FILE
    if path.is_file():
        # 显式保存的应用设置优先，仅用于下一次登录。
        payload = json.loads(_box().decrypt(path.read_text(encoding="ascii")))
        if not isinstance(payload, list) or len(payload) < 2 or type(payload[0]) is not int:
            raise ValueError("应用配置格式无效")
        settings = Settings(apiId=str(payload[0]), apiHash=payload[1])
        return int(settings.api_id), settings.api_hash
    try:
        account = telegram_accounts.profile(1)
    except faucet.FaucetError:
        return None
    return account[:2]


def _version(path) -> tuple[int, int] | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_mtime_ns


def _profile_version():
    root = faucet.STATE_DIR
    legacy, accounts = root / PROFILE_FILE, root / telegram_accounts.ACCOUNTS_FILE
    return _version(legacy), _version(accounts), _version(root / API_FILE)


@router.get("/status")
def status() -> Status:
    try:
        pair = _credentials()
        logged_in = bool(telegram_accounts.list_accounts()) and (faucet.STATE_DIR / "telegram.key").is_file()
    except (ValueError, OSError):
        raise HTTPException(500, "无法读取本机 Telegram 配置，请检查文件和密钥。") from None
    hint = None
    if pair:
        digits = str(pair[0])
        hint = "••••" + (digits[-3:] if len(digits) > 3 else "")
    return Status(configured=pair is not None, loggedIn=logged_in, apiIdHint=hint)


def _require_idle() -> None:
    if session.pending:
        raise HTTPException(409, "已有登录流程，请先完成或取消该次登录。")


@router.post("/settings")
def settings(data: Settings) -> Status:
    with _operation():
        _require_idle()
        value = json.dumps([int(data.api_id), data.api_hash])
        faucet._save(faucet.STATE_DIR / API_FILE, _box().encrypt(value))
        return status()


async def _telegram(call):
    """只返回可操作的固定提示，原始异常及所有登录材料不回显。"""
    try:
        return await call
    except (errors.PhoneCodeInvalidError, errors.PasswordHashInvalidError):
        pending = session.pending
        if pending:
            pending.failures += 1
            if pending.failures < 3:
                raise HTTPException(422, "验证码或两步验证密码不正确，请检查后重试。") from None
        session.clear()
        session.next_start = monotonic() + RESEND_SECONDS
        raise HTTPException(429, "尝试次数已用完，请稍后重新获取验证码。") from None
    except (errors.PhoneCodeExpiredError, errors.PhoneHashExpiredError):
        session.clear()
        raise HTTPException(410, "验证码已过期，请重新登录。") from None
    except (errors.FloodError, errors.PhoneNumberFloodError, errors.PhonePasswordFloodError) as error:
        session.clear()
        wait = max(RESEND_SECONDS, int(getattr(error, "seconds", 0)))
        session.next_start = monotonic() + wait
        raise HTTPException(429, f"Telegram 限制了请求频率，请等待 {wait} 秒。") from None
    except (errors.ApiIdInvalidError, errors.PhoneNumberInvalidError):
        session.clear()
        raise HTTPException(422, "请核对 Telegram 应用设置和国际格式手机号。") from None
    except Exception:
        session.clear()
        raise HTTPException(502, "无法完成 Telegram 登录，请检查连接和应用设置后重新登录。") from None


@router.post("/start")
async def start(data: Start) -> dict[str, str]:
    try:
        phone = login.normalize_telegram_phone(data.phone)
    except ValueError:
        raise HTTPException(422, "请输入包含国家码的国际格式手机号。") from None
    with _operation():
        _require_idle()
        version = _profile_version()
        try:
            accounts = telegram_accounts.list_accounts()
        except faucet.FaucetError as error:
            raise HTTPException(409, str(error)) from None
        target_id = None
        if data.replace:
            target_id = data.account_id or 1
            if not any(item["id"] == target_id for item in accounts):
                raise HTTPException(409, "找不到要重新登录的 Telegram 账号。")
            if data.address is not None:
                current = next(item for item in accounts if item["id"] == target_id)
                if current["address"] is not None and data.address != current["address"]:
                    raise HTTPException(409, "重新登录不会修改账号绑定地址，请使用绑定操作。")
        else:
            if data.account_id is not None:
                raise HTTPException(422, "添加新账号时不能指定已有账号编号。")
            if data.address is None:
                raise HTTPException(422, "添加 Telegram 账号前，请先选择固定收款地址。")
        credentials = _credentials()
        if not credentials:
            raise HTTPException(409, "请先保存 Telegram 应用设置。")
        if session.next_start > monotonic():
            raise HTTPException(429, "请求过于频繁，请稍后再获取验证码。")
        session.next_start = monotonic() + RESEND_SECONDS
        code_hash, temporary = await _telegram(login.send_code(phone, *credentials))
        if not code_hash or not temporary:
            raise HTTPException(502, "未能获取 Telegram 验证码，请稍后重试。")
        token = secrets.token_urlsafe(32)
        session.pending = Pending(
            token, phone, code_hash, temporary, version,
            account_id=target_id, new_address=data.address, new_label=data.label,
            modern=(data.address is not None or data.account_id is not None or bool(data.label)),
        )
        session.timer = asyncio.get_running_loop().call_later(FLOW_SECONDS, session.clear)
        return {"flow": token, "step": "code"}


async def _complete(data: Verify | Password) -> dict[str, str | int]:
    with _operation():
        pending = session.current(data)
        by_code = isinstance(data, Verify)
        if (pending.step == "code") != by_code:
            raise HTTPException(409, "请按当前登录步骤操作。")
        credentials = _credentials()
        # 等待期间命令行可能已登录其他账号，旧确认不能覆盖新配置。
        if pending.profile_version != _profile_version() or not credentials:
            session.clear()
            raise HTTPException(409, "本机账号已变更，请重新确认登录。")
        if pending.account_id is not None:
            try:
                telegram_accounts.profile(pending.account_id)
            except faucet.FaucetError:
                session.clear()
                raise HTTPException(409, "本机账号已变更，请重新确认登录。") from None
        if by_code:
            result = await _telegram(login.sign_in_code(
                pending.session_string, pending.phone, data.code, pending.code_hash, *credentials,
            ))
        else:
            result = await _telegram(login.sign_in_password(pending.session_string, data.password, *credentials))
        # 网络请求可能跨过五分钟有效期。
        session.current(data)
        if by_code and result.get("requires_password") and result.get("session_string"):
            pending.phone = pending.code_hash = ""
            pending.session_string = result["session_string"]
            pending.step = "password"
            pending.failures = 0
            return {"step": "password"}
        session.clear()
        user = result.get("user")
        if not user or getattr(user, "bot", True) or not getattr(user, "id", None) or not result.get("session_string"):
            raise HTTPException(502, "无法确认个人账号，原登录保持不变。")
        try:
            identifier = telegram_accounts.save_login(
                credentials, user.id, result["session_string"], address=pending.new_address,
                label=pending.new_label, account_id=pending.account_id,
            )
        except faucet.FaucetError as error:
            raise HTTPException(409, str(error)) from None
        if pending.modern:
            return {"step": "done", "accountId": identifier}
        return {"step": "done"}


@router.post("/verify")
async def verify(data: Verify) -> dict[str, str | int]:
    return await _complete(data)


@router.post("/password")
async def password(data: Password) -> dict[str, str | int]:
    return await _complete(data)


@router.post("/cancel")
async def cancel(data: Flow) -> dict[str, bool]:
    with _operation():
        session.current(data)
        session.clear()
        return {"ok": True}


@router.post("/bind")
def bind(data: BindAccount) -> dict:
    from scripts import scheduled_claim

    with _operation():
        _require_idle()
        try:
            jobs = scheduled_claim._read()
        except faucet.FaucetError:
            raise HTTPException(409, "无法核对预约状态，暂不能改绑账号。") from None
        # 旧预约没有 accountId 字段，默认始终归属旧默认账号 #1。
        for job in jobs:
            if job.status not in ("pending", "running"):
                continue
            linked = ((job.accountId or 1) == data.account_id if job.botAccount is None else (
                faucet._identity(telegram_accounts.profile(data.account_id)[2]) == job.accountKey
            ))
            if linked:
                raise HTTPException(409, "该账号有待执行或执行中的任务，请先停止任务，等当前轮结束后再改绑。")
        try:
            current = next((item for item in telegram_accounts.list_accounts() if item["id"] == data.account_id), None)
            if current is None:
                raise HTTPException(409, "找不到要绑定的 Telegram 账号。")
            if current["address"] != data.expected_address or current["label"] != data.expected_label:
                raise HTTPException(409, "账号信息已被其他页面修改，请重新核对后确认。")
            return telegram_accounts.bind(data.account_id, data.address, data.label)
        except faucet.FaucetError as error:
            raise HTTPException(409, str(error)) from None
        except OSError:
            raise HTTPException(409, "账号正在修改，请刷新后重试。") from None
