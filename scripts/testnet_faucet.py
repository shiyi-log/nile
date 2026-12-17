#!/usr/bin/env python3
"""通过 TRON 官方开发者群申请测试币，默认仅在本地预览。"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import closing, contextmanager
from datetime import UTC, datetime
import fcntl
from getpass import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

APP_DIR = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(APP_DIR))

from scripts.faucet_groups import DEFAULT_GROUP, EN_USERNAME as GROUP, GROUPS, INVITE_INVALID, FaucetGroup
from scripts.networks import NETWORK_ENDPOINTS, USDT_CONTRACTS
from scripts.tron_readonly import (
    TronReadonlyClient, TronReadonlyError, format_base_unit_amount, tron_address_to_hex,
)

BOT_DIR = APP_DIR.parent / "bot"
# 沿用旧入口的会话、进程锁和冷却记录，迁移后避免重复申请。
STATE_DIR = Path.home() / ".config" / "heyue-testnet-faucet"
COOLDOWN = 24 * 60 * 60
WAIT_SECONDS = 90
SEND_TIMEOUT = 30

# 群规则与账号公开群限制分开提示。只在确实未发送时使用这些文案。
GROUP_CHECKS = {
    "username_required": "未发送。请先在 Telegram 设置中添加用户名（@username）。如已被 Group Help 禁言，设置后请返回群内点击「Done」。",
    "group_muted": "未发送。当前账号在目标群组无法发言。如 Group Help 提示缺少用户名，请先设置用户名，再回群点击「Done」。",
}

# 只在实际发送时使用 Telegram 的明确拒发原因。旧版 Bot 的 write_denied 不足以判断账号是否受限。
SEND_DENIALS = {
    "user_banned_in_channel": "Telegram 已限制此账号在公开群组发言（USER_BANNED_IN_CHANNEL）。请在 Telegram 中查看账号限制详情。",
    "chat_restricted": "Telegram 已限制此账号在当前群组发言（CHAT_RESTRICTED）。请检查群内权限。",
    "chat_send_plain_forbidden": "当前群组禁止发送文字消息（CHAT_SEND_PLAIN_FORBIDDEN）。",
    "write_denied": "Telegram 明确拒绝了本次群消息，未确认领币。",
}


class FaucetError(Exception):
    """只允许向终端展示固定文案。"""


# -I -u 直接执行脚本时，统一子模块导入下的 FaucetError 和配置常量。
if not __package__:
    sys.modules.setdefault("scripts.testnet_faucet", sys.modules[__name__])


def _threshold(value: str) -> int:
    # TRX 和内置的测试网 USDT 都是六位精度，按整数比较。
    if re.fullmatch(r"[0-9]+(?:\.[0-9]{1,6})?", value):
        whole, _, fraction = value.partition(".")
        units = int(whole + fraction.ljust(6, "0"))
        if units > 0:
            return units
    raise argparse.ArgumentTypeError("阈值必须是正数，最多六位小数")


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--login", action="store_true", help="单独登录本工具的 Telegram 用户账号")
    action.add_argument("--check", action="store_true", help="只读查询测试网余额")
    action.add_argument("--claim", action="store_true", help="将领取指令和地址公开发送到所选开发者群")
    parser.add_argument("--group", choices=tuple(GROUPS), help="领取群组，en 英文群（默认），zh1 中文 1 群，zh2 中文 2 群")
    parser.add_argument("--network", choices=tuple(NETWORK_ENDPOINTS))
    parser.add_argument("--address", help="测试钱包的公开 Base58Check 地址；登录时用来绑定账号")
    parser.add_argument("--asset", type=str.lower, choices=("trx", "usdt", "both"), help="默认 trx，both 对同一地址分别申请两种币")
    parser.add_argument("--below", type=_threshold, help="仅当余额低于此数量时申请")
    parser.add_argument("--bot-account", type=int, metavar="ID", help="由相邻 bot 项目中指定编号的个人账号申请")
    parser.add_argument("--account-id", type=int, metavar="ID", help="水龙头独立 Telegram 账号编号，默认 1")
    parser.add_argument("--label", default="", help="登录时设置独立 Telegram 账号备注")
    parser.add_argument("--expected-account-key", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.expected_account_key is not None and (
        not args.claim or not re.fullmatch("[a-f0-9]{64}", args.expected_account_key)
    ):
        parser.error("预约账号标识不合法")
    if args.bot_account is not None and not 0 < args.bot_account < 2**63:
        parser.error("--bot-account 必须是有效的 Bot 本地账号编号")
    if args.account_id is not None and not 0 < args.account_id < 2**63:
        parser.error("--account-id 必须是有效的独立账号编号")
    if args.bot_account is not None and args.account_id is not None:
        parser.error("--bot-account 不能与 --account-id 同时使用")
    if args.login:
        if any((args.network, args.asset, args.below, args.bot_account, args.group)):
            parser.error("--login 只能附带 --account-id 和 --address")
        if args.account_id is None and args.address is None:
            parser.error("添加独立账号时请手动传入固定地址（--address）")
        if len(args.label) > 32:
            parser.error("账号备注不能超过 32 个字符")
        if args.address is not None:
            try:
                tron_address_to_hex(args.address)
            except ValueError:
                parser.error("固定领币地址格式或校验和错误")
        return args
    if args.label:
        parser.error("--label 仅用于添加或重新登录独立账号")
    if not args.network or not args.address:
        parser.error("请提供 --network 和 --address")
    if args.asset == "both" and args.below:
        parser.error("--below 需要指定单个币种")
    if args.check and args.below:
        parser.error("--check 只查余额，无需 --below")
    try:
        tron_address_to_hex(args.address)
    except ValueError:
        parser.error("测试钱包地址格式或校验和错误")
    args.asset = args.asset or "trx"
    args.group = args.group or DEFAULT_GROUP
    # 独立账号默认为本地编号 1，Bot 账号不读取水龙头的独立账号配置。
    if args.bot_account is None:
        args.account_id = args.account_id or 1
    return args


@contextmanager
def _locked():
    # 同一用户的定时任务与手动运行共用一个锁，避免并发发出指令。
    STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if STATE_DIR.is_symlink() or STATE_DIR.stat().st_uid != os.getuid():
        raise FaucetError("请检查水龙头配置目录的归属")
    STATE_DIR.chmod(0o700)
    with (STATE_DIR / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise FaucetError("另一个水龙头任务正在运行，本次未发送") from None
        yield


def _save(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE_DIR, delete_on_close=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.replace(tmp.name, path)


async def _login(args: argparse.Namespace) -> None:
    from scripts.telegram_account_login import (
        normalize_telegram_phone, send_code, sign_in_code, sign_in_password,
    )

    if not sys.stdin.isatty():
        raise FaucetError("请在交互终端中单独运行 --login")
    api_id = getpass("Telegram API ID: ").strip()
    api_hash = getpass("Telegram API Hash: ").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,9}", api_id) or not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
        raise FaucetError("请检查 Telegram 应用的 API ID 和 API Hash")
    try:
        phone = normalize_telegram_phone(getpass("Telegram 手机号（含国家码）: "))
    except ValueError:
        raise FaucetError("请使用国际格式的手机号") from None
    credentials = (int(api_id), api_hash)
    code_hash, session = await send_code(phone, *credentials)
    result = await sign_in_code(session, phone, getpass("登录验证码: ").strip(), code_hash, *credentials)
    if result["requires_password"]:
        result = await sign_in_password(result["session_string"], getpass("两步验证密码: "), *credentials)
    user = result["user"]
    if not user or user.bot or not result["session_string"]:
        raise FaucetError("登录失败，请使用 Telegram 个人账号")
    # 账号模块负责按编号保存加密会话，并拒绝用新用户覆盖旧账号。
    from scripts import telegram_accounts
    account_id = telegram_accounts.save_login(
        credentials, user.id, result["session_string"], address=args.address, label=args.label,
        account_id=args.account_id, allow_existing=True,
    )
    print(f"登录完成，独立账号 #{account_id} 已保存。请确认已加入所选开发者群，本次未发送领币指令。")


def _defer(path: Path, seconds: int) -> None:
    _save(path, str(math.ceil(time.time()) + seconds))


def _has_username(user) -> bool:
    # 显示名、停用的备用用户名均不能满足群组的用户名要求。
    def has_name(item) -> bool:
        name = getattr(item, "username", None)
        return isinstance(name, str) and bool(name.strip())

    return has_name(user) or any(
        getattr(alias, "active", None) is True and has_name(alias)
        for alias in (getattr(user, "usernames", None) or ())
    )


def _group_muted(group) -> bool:
    # 仅使用当前账号的权限，不将全群默认设置或媒体限制判为个人禁言。
    rights = getattr(group, "banned_rights", None)
    if not any(getattr(rights, flag, None) is True for flag in ("view_messages", "send_messages", "send_plain")):
        return False
    until = getattr(rights, "until_date", None)
    if isinstance(until, datetime):
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        until = until.timestamp()
    # Telethon 将永久限制的零时间戳解析为 Unix 纪元。
    return until is None or until == 0 or until > time.time()


def _bot_request(
    args: argparse.Namespace, *, identify: bool = False, cooldown: Path | None = None, account_key: str | None = None,
) -> bool | str:
    """委托 Bot 在本机完成固定动作。省略冷却文件时只预检，不发送。"""
    python = BOT_DIR / ".venv/bin/python"
    if not python.is_file() or not (BOT_DIR / "botcore/management/commands/request_testnet_tokens.py").is_file():
        raise FaucetError("未找到相邻 bot 项目的运行环境或领币命令。")
    argv = [
        str(python), "-B", "manage.py", "request_testnet_tokens",
        "--account-id", str(args.bot_account), "--network", args.network,
        "--asset", args.asset, "--address", args.address,
    ]
    target = GROUPS[args.group]
    # 旧版 Bot 只支持默认英文群。中文群在预检和发送时都显式指定，绝不回退。
    if target.id != DEFAULT_GROUP:
        argv.extend(["--group", target.id])
    # Bot 自行加载配置，不继承调用方的数据库、应用凭据或联网许可。
    env = {k: os.environ[k] for k in ("HOME", "PATH", "LANG", "TMPDIR", "PYTHON_DOTENV_DISABLED") if k in os.environ}
    if os.environ.get("ENABLE_TELEGRAM_ACCOUNT_NETWORK", "1") != "1":
        env["ENABLE_TELEGRAM_ACCOUNT_NETWORK"] = "0"
    timeout = 75
    if cooldown is not None:
        if not account_key or identify:
            raise FaucetError("无法核实发送账号，本次未发送。")
        _defer(cooldown, COOLDOWN + timeout)
        argv.extend(["--send", "--expected-account-key", account_key])
    elif identify:
        argv.append("--cooldown-key")
        timeout = 12
    try:
        result = subprocess.run(
            argv, cwd=BOT_DIR, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
        )
        report = json.loads(result.stdout) if result.returncode == 0 else {}
    except OSError:
        if cooldown is not None:
            cooldown.unlink()
        raise FaucetError("无法启动 Bot 领币命令。") from None
    except (ValueError, subprocess.TimeoutExpired):
        report = {}
    status = report.get("status") if isinstance(report, dict) else None
    if status == "blocked":
        if cooldown is not None:
            cooldown.unlink()
        reasons = {
            "network_disabled": "Bot 的 Telegram 个人账号联网开关已关闭。",
            "account": "请在 Bot 项目核对账号编号和登录状态。",
            "configuration": "请检查 Bot 的 Telegram 应用设置和账号登录状态。",
            "group": f"请检查该账号是否已加入 {target.label} 并具有发言权限。",
            "group_mismatch": "目标群身份不匹配，未发送。",
            "not_member": f"该账号未加入 {target.label}，未发送。",
            "invite_invalid": INVITE_INVALID,
            "access_denied": "Telegram 在发送前拒绝了访问，未发送。",
            **GROUP_CHECKS,
            **SEND_DENIALS,
            "connection": "Bot 无法连接 Telegram 或完成发送前检查。",
        }
        raise FaucetError(reasons.get(str(report.get("reason")), "Bot 拒绝了领币请求。"))
    if cooldown is None:
        if identify:
            key = report.get("cooldown_key") if status == "ready" else None
            if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
                raise FaucetError("无法核实 Bot 账号冷却记录，请检查本机 Bot 领币命令版本。")
            return key
        if status != "ready":
            raise FaucetError("Bot 本地预检未完成，请检查 Bot 项目的运行环境。")
        print(f"Bot 个人账号 #{args.bot_account} 的本地状态为已登录，尚未联网核验。")
        return True
    if status == "sent":
        return True
    if status == "limited" and type(report.get("seconds")) is int and report["seconds"] > 0:
        _defer(STATE_DIR / "telegram.until", report["seconds"])
        cooldown.unlink()
        raise FaucetError(f"Telegram 限流，请等待 {report['seconds']} 秒。")
    print("Bot 发送结果未确认，保留冷却，请检查群消息。", file=sys.stderr)
    return False


def _profile(account_id: int | None = None) -> tuple[int, str, int, str]:
    from scripts import telegram_accounts
    try:
        return telegram_accounts.profile(account_id)
    except (FaucetError, OSError, ValueError):
        raise FaucetError("请先登录所选独立 Telegram 账号") from None


def _identity(user_id: int) -> str:
    # 与 Bot 本地预检使用相同的标识。同一账号更换入口、用户名或钱包都不重置冷却。
    return hashlib.sha256(f"nile-faucet:v1:{user_id}".encode("ascii")).hexdigest()


def _account_key(item: argparse.Namespace) -> str:
    if item.bot_account is None:
        account_id = getattr(item, "account_id", None) or 1
        return _identity(_profile(account_id)[2])
    key = _bot_request(item, identify=True)
    if not isinstance(key, str):
        raise FaucetError("无法核实发送账号，本次未发送。")
    return key


def _until(path: Path) -> int:
    try:
        value = int(path.read_text(encoding="ascii"))
    except FileNotFoundError:
        return 0
    if not 0 <= value <= 253402300799:
        raise ValueError("冷却时间无效")
    return value if value > time.time() else 0


def _cooldown(network: str, asset: str, key: str) -> Path:
    return STATE_DIR / f"account-{network}-{asset}-{key}.until"


def _shared_until(network: str, asset: str) -> int:
    # 旧记录没有账号信息，保留到原期限为止。Telegram 限流继续独立生效。
    return max(_until(STATE_DIR / "telegram.until"), _until(STATE_DIR / f"{network}-{asset}.until"))


def account_cooldowns(item: argparse.Namespace) -> dict[str, int]:
    values = {asset: _shared_until(item.network, asset) for asset in ("trx", "usdt")}
    # 独立账号编号可以直接定位身份。Bot 入口沿用旧优化，没有账号冷却记录时不必查询身份。
    if item.bot_account is None or any(_until(path) for path in STATE_DIR.glob(f"account-{item.network}-*.until")):
        key = _account_key(item)
        for asset, shared in values.items():
            values[asset] = max(shared, _until(_cooldown(item.network, asset, key)))
    return values


async def _resolve_group(client, target: FaucetGroup):
    from telethon import errors
    from telethon.tl.functions.messages import CheckChatInviteRequest
    from telethon.tl.types import ChatInviteAlready

    not_member = f"该账号未加入 {target.label}，未发送。"
    if target.id == DEFAULT_GROUP:
        group = await client.get_entity(GROUP)
        if (getattr(group, "username", None) or "").casefold() != GROUP.casefold():
            raise FaucetError("目标群身份不匹配，未发送。")
    else:
        # 只检查官方邀请。能预览聊天不代表账号已入群，不能据此发送。
        try:
            invite = await client(CheckChatInviteRequest(target.url.removeprefix("https://t.me/+")))
        except (errors.InviteHashInvalidError, errors.InviteHashExpiredError, errors.InviteHashEmptyError):
            raise FaucetError(INVITE_INVALID) from None
        if not isinstance(invite, ChatInviteAlready):
            raise FaucetError(not_member)
        group = invite.chat
    if not getattr(group, "megagroup", False):
        raise FaucetError("目标群身份不匹配，未发送。")
    if group.left:
        raise FaucetError(not_member)
    if _group_muted(group):
        raise FaucetError(GROUP_CHECKS["group_muted"])
    return group


async def _send(command: str, cooldown: Path, account_key: str, target: FaucetGroup, account_id: int = 1, address: str | None = None) -> bool:
    from telethon import TelegramClient, errors
    from telethon.sessions import StringSession

    api_id, api_hash, user_id, session = _profile(account_id)
    if _identity(user_id) != account_key:
        raise FaucetError("登录已失效或账号不匹配，请重新执行 --login")
    client = TelegramClient(
        StringSession(session), api_id, api_hash, receive_updates=False,
        request_retries=0, auto_reconnect=False, flood_sleep_threshold=0,
    )
    sending = False
    try:
        async with asyncio.timeout(30):
            await client.connect()
            user = await client.get_me()
            if not user or user.bot or user.id != user_id:
                raise FaucetError("登录已失效或账号不匹配，请重新执行 --login")
            if not _has_username(user):
                raise FaucetError(GROUP_CHECKS["username_required"])
            if address is not None:
                from scripts import telegram_accounts
                telegram_accounts.require_address(account_id, address)
            group = await _resolve_group(client, target)
        # 网络超时可能发生在服务器收到消息之后。先持久化冷却，结果未知时也不重发。
        _defer(cooldown, COOLDOWN + SEND_TIMEOUT)
        sending = True
        async with asyncio.timeout(SEND_TIMEOUT):
            message = await client.send_message(group, command, parse_mode=None, link_preview=False)
        if not message or not message.id:
            print("未获得消息编号，保留冷却，请检查群消息。", file=sys.stderr)
            return False
        return True
    except (
        errors.ChatWriteForbiddenError, errors.ChatRestrictedError,
        errors.ChatSendPlainForbiddenError, errors.UserBannedInChannelError,
    ) as error:
        cooldown.unlink(missing_ok=True)
        if not sending:
            raise FaucetError("Telegram 在发送前拒绝了访问，未发送。") from None
        reason = {
            errors.UserBannedInChannelError: "user_banned_in_channel",
            errors.ChatRestrictedError: "chat_restricted",
            errors.ChatSendPlainForbiddenError: "chat_send_plain_forbidden",
        }.get(type(error), "write_denied")
        raise FaucetError(SEND_DENIALS[reason]) from None
    except (errors.FloodWaitError, errors.FloodPremiumWaitError, errors.SlowModeWaitError) as error:
        _defer(STATE_DIR / "telegram.until", error.seconds)
        cooldown.unlink(missing_ok=True)
        raise FaucetError(f"Telegram 限流，请等待 {error.seconds} 秒。") from None
    except Exception as error:
        if not sending:
            raise
        print(f"发送结果未确认（{type(error).__name__}），保留冷却，请检查群消息。", file=sys.stderr)
        return False
    finally:
        await client.disconnect()


def _command(args: argparse.Namespace) -> str:
    suffix = "_usdt" if args.asset == "usdt" else ""
    return f"!{args.network}{suffix} {args.address}"


def _balance(client: TronReadonlyClient, args: argparse.Namespace) -> int:
    if args.asset == "trx":
        return client.account_balance_sun(args.address)
    return client.token_balance(USDT_CONTRACTS[args.network], args.address)


def _announce(item: argparse.Namespace, line: str, *, error: bool = False, flush: bool = False) -> None:
    # 仅收集程序主动输出的申请结果，不截取第三方日志、登录提示或其他线程的输出。
    item.report_lines.append(line)
    print(line, file=sys.stderr if error else sys.stdout, flush=flush)


def _wait_for_increases(client: TronReadonlyClient, pending: dict[str, tuple[argparse.Namespace, int]]) -> int:
    # 共用一个观察窗口，某个币种未到账不会阻塞另一种的余额回读。
    deadline = time.monotonic() + WAIT_SECONDS
    observed = set()
    while pending and (remaining := deadline - time.monotonic()) > 0:
        time.sleep(min(5, remaining))
        for asset, (item, before) in list(pending.items()):
            try:
                after = _balance(client, item)
            except TronReadonlyError:
                continue
            observed.add(asset)
            if after > before:
                _announce(item, f"观察到余额增加 {format_base_unit_amount(after - before, 6)} {asset.upper()}，来源未核实。")
                del pending[asset]
    for asset, (item, _) in pending.items():
        reason = "尚未确认余额增加" if asset in observed else "测试网余额回读失败"
        _announce(item, f"{asset.upper()} {reason}，请用 --check 复查余额或查看群回复。", error=True)
    return 3 if pending else 0


def _run(items: list[argparse.Namespace], client: TronReadonlyClient) -> int:
    # 全部前置读取通过后才发第一条消息。双币模式始终使用同一个地址。
    balances = {item.asset: _balance(client, item) for item in items}
    for item in items:
        amount = format_base_unit_amount(balances[item.asset], 6)
        _announce(item, f"{item.network} 当前余额 {amount} {item.asset.upper()}")
    if items[0].check:
        return 0
    if items[0].below is not None and balances[items[0].asset] >= items[0].below:
        _announce(items[0], "余额已达到阈值，跳过申请。")
        return 0
    pending = {}
    status = 0
    with _locked():
        account_key = None
        for item in items:
            try:
                # 旧版共享冷却仍优先生效，跳过时不需要读取当前账号或预检 Bot。
                until = _shared_until(item.network, item.asset)
                if until:
                    _announce(item, f"{item.asset.upper()} 仍在冷却，还剩 {max(1, until - int(time.time()))} 秒，本次未发送。")
                    continue
                account_key = account_key or _account_key(item)
                if item.expected_account_key is not None and account_key != item.expected_account_key:
                    raise FaucetError("发送账号已更换，已停止预约，本次未发送。")
                if item.bot_account is None:
                    from scripts import telegram_accounts
                    telegram_accounts.require_address(getattr(item, "account_id", None) or 1, item.address)
                else:
                    # 若 Bot 和独立账号身份相同，也沿用其已设置的固定地址。
                    from scripts import telegram_accounts
                    telegram_accounts.require_address_for_identity(account_key, item.address)
                cooldown = _cooldown(item.network, item.asset, account_key)
                until = _until(cooldown)
                if until:
                    _announce(item, f"{item.asset.upper()} 仍在冷却，还剩 {max(1, until - int(time.time()))} 秒，本次未发送。")
                    continue
                if item.bot_account:
                    sent = _bot_request(item, cooldown=cooldown, account_key=account_key)
                else:
                    sent = asyncio.run(_send(
                        _command(item), cooldown, account_key, GROUPS[item.group],
                        getattr(item, "account_id", None) or 1, item.address,
                    ))
            except FaucetError as error:
                _announce(item, f"{item.asset.upper()} {error}", error=True)
                status = 1
                break
            if not sent:
                status = 3
                break
            # 有发送回执后，从回执时刻算 24 小时。结果不明时保留含超时余量的预留记录。
            _defer(cooldown, COOLDOWN)
            _announce(item, f"{item.asset.upper()} 指令已发送至 {GROUPS[item.group].label}，等待余额变化。", flush=True)
            pending[item.asset] = (item, balances[item.asset])
    if pending:
        observed = _wait_for_increases(client, pending)
        return status or observed
    return status


def _execute(args: argparse.Namespace) -> int:
    try:
        if args.login:
            with _locked():
                asyncio.run(_login(args))
            return 0
        if args.claim and args.bot_account is None:
            from scripts import telegram_accounts
            telegram_accounts.migrate_legacy()
        assets = ("trx", "usdt") if args.asset == "both" else (args.asset,)
        items = [argparse.Namespace(**(vars(args) | {"asset": asset})) for asset in assets]
        if not args.claim and not args.check:
            if args.bot_account:
                _bot_request(items[0])
            print(f"离线预览，未发送。加 --claim 会在 {GROUPS[args.group].label} 公开发送以下内容")
            for item in items:
                print(_command(item))
            if args.below:
                print(f"仅当余额低于 {format_base_unit_amount(args.below, 6)} {args.asset.upper()} 时发送。")
            return 0
        with closing(TronReadonlyClient(NETWORK_ENDPOINTS[args.network], timeout=8)) as client:
            return _run(items, client)
    except FaucetError as error:
        _announce(args, str(error), error=True)
    except TronReadonlyError:
        _announce(args, "无法读取测试网余额，本次未发送。请检查节点连接。", error=True)
    except Exception as error:
        print(f"操作异常（{type(error).__name__}），请核实状态后再操作。", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    args.report_lines = []
    if not args.claim or os.environ.get("NILE_HISTORY_PARENT") == "1":
        return _execute(args)

    from scripts import claim_history
    from scripts.web_claim import _report

    started = claim_history.timestamp_ms()
    code = _execute(args)
    data = {
        "network": args.network, "address": args.address, "asset": args.asset, "group": args.group,
        "botAccount": args.bot_account,
        "accountId": args.account_id if args.bot_account is None else None,
        "below": format_base_unit_amount(args.below, 6) if args.below is not None else None,
    }
    claim_history.record("cli", data, _report(code, "\n".join(args.report_lines)), timestamp=started)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
