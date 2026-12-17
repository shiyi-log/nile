"""水龙头多 Telegram 账号的本机加密存储与地址绑定。"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from scripts import testnet_faucet as faucet
from scripts.telegram_secrets import TelegramSecretBox
from scripts.tron_readonly import tron_address_to_hex

PROFILE_FILE = "telegram.enc"
ACCOUNTS_FILE = "telegram-accounts.enc"
KEY_FILE = "telegram.key"
MAX_LABEL = 32
logger = logging.getLogger(__name__)


class _Account(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    id: int = Field(gt=0, lt=2**63)
    api_id: int = Field(gt=0, lt=2**31)
    api_hash: str = Field(pattern=r"^[a-fA-F0-9]{32}$", repr=False)
    user_id: int = Field(gt=0, lt=2**63, repr=False)
    session: str = Field(min_length=1, max_length=4096, repr=False)
    address: str | None = None
    label: str = Field(default="", max_length=MAX_LABEL)

    @model_validator(mode="after")
    def valid_address(self):
        if self.address is not None:
            tron_address_to_hex(self.address)
        return self


class _Registry(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    version: int = Field(ge=1, le=1)
    accounts: list[_Account] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_accounts(self):
        identifiers = [entry.id for entry in self.accounts]
        users = [entry.user_id for entry in self.accounts]
        if len(identifiers) != len(set(identifiers)) or len(users) != len(set(users)):
            raise ValueError("账号记录重复")
        return self


def _paths():
    root = faucet.STATE_DIR
    return root / KEY_FILE, root / PROFILE_FILE, root / ACCOUNTS_FILE


def _box(*, create: bool = False) -> TelegramSecretBox:
    key, legacy, registry = _paths()
    root = faucet.STATE_DIR
    if root.is_symlink() or any(path.is_symlink() for path in (key, legacy, registry)):
        raise ValueError("账号配置路径无效")
    if not key.exists() and (legacy.exists() or registry.exists()) and not create:
        raise ValueError("本机 Telegram 密钥缺失")
    return TelegramSecretBox(key, legacy if legacy.exists() else registry)


def _default_address() -> str | None:
    path = faucet.APP_DIR.parent / "pem" / "nile" / "addresses.txt"
    if not path.is_file() or path.is_symlink():
        return None
    try:
        rows = path.read_text(encoding="utf-8").splitlines()
        if rows:
            tron_address_to_hex(rows[0])
            return rows[0]
    except (OSError, ValueError):
        pass
    return None


def _legacy_account() -> _Account | None:
    key, path, _ = _paths()
    if not path.exists():
        return None
    if not key.is_file():
        raise ValueError("本机 Telegram 密钥缺失")
    payload = json.loads(_box().decrypt(path.read_text(encoding="ascii")))
    if not isinstance(payload, list) or len(payload) != 4:
        raise ValueError("旧版 Telegram 登录格式无效")
    api_id, api_hash, user_id, session_string = payload
    return _Account(
        id=1, api_id=api_id, api_hash=api_hash, user_id=user_id, session=session_string,
        address=_default_address(), label="",
    )


def _migrate_legacy_locked() -> None:
    """调用方持有水龙头锁时，将旧单账号的地址绑定一次性写入新版账号表。"""
    _, legacy, registry = _paths()
    if registry.exists() or not legacy.is_file():
        return
    account = _legacy_account()
    if account is not None:
        _write({1: account})


def migrate_legacy() -> None:
    """首次读取旧单账号登录时，将地址簿当时的首条地址固定写入新版账号表。"""
    _, legacy, registry = _paths()
    if registry.exists() or not legacy.is_file():
        return
    with faucet._locked():
        _migrate_legacy_locked()


def _records() -> dict[int, _Account]:
    _, legacy_path, path = _paths()
    root = faucet.STATE_DIR
    if root.is_symlink() or any(item.is_symlink() for item in (_paths()[0], legacy_path, path)):
        raise ValueError("账号配置路径无效")
    if root.exists() and root.stat().st_uid != os.getuid():
        raise ValueError("账号配置目录属主无效")
    for item in (legacy_path, path):
        if item.exists() and (not item.is_file() or item.stat().st_uid != os.getuid()):
            raise ValueError("账号配置文件属主无效")
    if path.exists():
        payload = json.loads(_box().decrypt(path.read_text(encoding="ascii")))
        registry = _Registry.model_validate(payload)
        records = {entry.id: entry for entry in registry.accounts}
    else:
        records = {}
    if 1 not in records:
        # 新版加密账号表为权威数据。旧 telegram.enc 只在升级迁移时提供 #1 回退。
        legacy = _legacy_account()
        if legacy is not None:
            records[1] = legacy
    return records


def account_cooldown_keys() -> dict[int, str]:
    """一次解密取得当前账号的冷却索引，仅供 API 进程内部计算使用。"""
    try:
        return {account.id: faucet._identity(account.user_id) for account in _records().values()}
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法读取本机 Telegram 账号配置。") from None


def list_accounts() -> list[dict[str, Any]]:
    try:
        records = _records()
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法读取本机 Telegram 账号配置，请检查文件和密钥。") from None
    return [
        {"id": item.id, "label": item.label, "address": item.address}
        for item in sorted(records.values(), key=lambda account: account.id)
    ]


def _id(account_id: int | None) -> int:
    identifier = 1 if account_id is None else account_id
    if type(identifier) is not int or not 0 < identifier < 2**63:
        raise faucet.FaucetError("独立 Telegram 账号编号无效。")
    return identifier


def profile(account_id: int | None = None) -> tuple[int, str, int, str]:
    identifier = _id(account_id)
    try:
        item = _records().get(identifier)
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法读取本机 Telegram 账号配置。") from None
    if item is None:
        raise faucet.FaucetError("请先登录所选独立 Telegram 账号。")
    return item.api_id, item.api_hash, item.user_id, item.session


def account_cooldown_keys() -> dict[int, str]:
    """一次解密取得当前账号的冷却索引，仅供 API 进程内部计算使用。"""
    try:
        return {
            account.id: faucet._identity(account.user_id)
            for account in _records().values()
        }
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法读取本机 Telegram 账号配置。") from None


def _write(records: dict[int, _Account]) -> None:
    faucet.STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if faucet.STATE_DIR.is_symlink() or faucet.STATE_DIR.stat().st_uid != os.getuid():
        raise faucet.FaucetError("请检查水龙头配置目录的归属")
    faucet.STATE_DIR.chmod(0o700)
    if len(records) > 100:
        raise faucet.FaucetError("水龙头最多支持 100 个独立 Telegram 账号。")
    identifiers = [entry.id for entry in records.values()]
    users = [entry.user_id for entry in records.values()]
    if len(identifiers) != len(set(identifiers)) or len(users) != len(set(users)):
        raise faucet.FaucetError("Telegram 账号已绑定到其他编号。")
    registry = _Registry(version=1, accounts=sorted(records.values(), key=lambda item: item.id))
    key, legacy, path = _paths()
    if not key.exists() and (legacy.exists() or path.exists()):
        raise ValueError("本机 Telegram 密钥缺失")
    box = _box(create=True)
    # 继续镜像编号 1 的旧会话文件，让旧版 CLI、已安装脚本和回滚版本可读取。
    primary = records.get(1)
    legacy_encrypted = None
    if primary is not None:
        legacy_encrypted = box.encrypt(json.dumps([
            primary.api_id, primary.api_hash, primary.user_id, primary.session,
        ]))
    faucet._save(path, box.encrypt(registry.model_dump_json()))
    if legacy_encrypted is not None:
        try:
            faucet._save(legacy, legacy_encrypted)
        except OSError:
            # 新版账号表已成功提交，兼容镜像失败不应导致登录流程报告为失败。
            logger.warning("未能更新兼容登录镜像，请核对新版账号配置。")


def save_login(
    credentials: tuple[int, str],
    user_id: int,
    session_string: str,
    *,
    address: str | None,
    label: str = "",
    account_id: int | None = None,
    allow_existing: bool = False,
) -> int:
    try:
        if (type(user_id) is not int or user_id <= 0 or len(credentials) != 2
                or type(credentials[0]) is not int or not session_string):
            raise ValueError("登录资料无效")
        candidate_id = _id(account_id) if account_id is not None else None
        records = _records()
        if account_id is not None:
            old = records.get(candidate_id)
            if old is None:
                raise faucet.FaucetError("找不到要重新登录的 Telegram 账号。")
            if old.user_id != user_id:
                raise faucet.FaucetError("登录身份与选中账号不符，未覆盖原账号。")
            if address is not None and old.address is not None and address != old.address:
                raise faucet.FaucetError("重新登录不会修改账号绑定地址。")
            candidate_id = old.id
            address = old.address or address
            label = old.label or label
        else:
            same = next((old for old in records.values() if old.user_id == user_id), None)
            if same is not None:
                if not allow_existing:
                    raise faucet.FaucetError("该 Telegram 账号已添加，请选择原编号重新登录。")
                if address is not None and same.address is not None and address != same.address:
                    raise faucet.FaucetError("CLI 重新登录不会更改原账号绑定地址。")
                candidate_id = same.id
                address = same.address or address
                label = same.label
            else:
                if records and address is None:
                    raise faucet.FaucetError("新增 Telegram 账号必须绑定固定收款地址。")
                candidate_id = 1 if not records else max(records) + 1
        account = _Account(
            id=candidate_id, api_id=credentials[0], api_hash=credentials[1], user_id=user_id,
            session=session_string, address=address, label=label,
        )
        records[candidate_id] = account
        _write(records)
        return candidate_id
    except faucet.FaucetError:
        raise
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法保存 Telegram 账号，请检查配置和绑定地址。") from None


def bind(account_id: int, address: str, label: str | None = None) -> dict[str, Any]:
    try:
        identifier = _id(account_id)
        tron_address_to_hex(address)
        records = _records()
        old = records.get(identifier)
        if old is None:
            raise faucet.FaucetError("找不到要绑定的 Telegram 账号。")
        next_label = old.label if label is None else label
        if len(next_label) > 32:
            raise faucet.FaucetError("账号名称最多 32 个字符。")
        records[identifier] = old.model_copy(update={"address": address, "label": next_label})
        _write(records)
        return {"id": identifier, "label": next_label, "address": address}
    except faucet.FaucetError:
        raise
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法绑定固定地址，请检查地址及本机配置。") from None


def require_address(account_id: int | None, address: str) -> None:
    identifier = _id(account_id)
    try:
        item = _records().get(identifier)
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法读取独立账号绑定配置，请检查本机文件。") from None
    if item is None:
        raise faucet.FaucetError("请先登录所选独立 Telegram 账号。")
    if item.address is None:
        raise faucet.FaucetError("所选独立账号尚未绑定固定收款地址。")
    if item.address != address:
        raise faucet.FaucetError("接收地址与所选独立账号的绑定不一致。")


def require_address_for_identity(account_key: str, address: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{64}", account_key):
        return
    try:
        # Bot 入口的调用方已经持有水龙头锁，需在同一锁内固定旧账号的首条地址。
        _migrate_legacy_locked()
        records = _records()
    except (OSError, ValueError, TypeError, ValidationError, json.JSONDecodeError):
        raise faucet.FaucetError("无法读取独立账号绑定配置，请检查本机文件。") from None
    for item in records.values():
        if faucet._identity(item.user_id) == account_key:
            require_address(item.id, address)
            return
