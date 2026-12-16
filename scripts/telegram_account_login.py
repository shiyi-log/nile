"""水龙头个人账号的交互式登录流程。"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from typing import Any


LOGIN_TIMEOUT_SECONDS = 45
LOGIN_REQUEST_RETRIES = 2
LOGIN_CONNECTION_RETRIES = 2


def normalize_telegram_phone(value: Any) -> str:
    """规范化国际手机号。"""

    raw = unicodedata.normalize("NFKC", str(value or "").strip())
    phone = re.sub(r"[\s().-]+", "", raw)
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", phone):
        raise ValueError("手机号必须使用国际格式，例如 +8613800000000")
    return phone


def _client(session: Any, api_id: int, api_hash: str):
    from telethon import TelegramClient

    return TelegramClient(
        session,
        api_id,
        api_hash,
        timeout=10,
        request_retries=LOGIN_REQUEST_RETRIES,
        connection_retries=LOGIN_CONNECTION_RETRIES,
        retry_delay=1,
        receive_updates=False,
    )


async def _wait(awaitable: Any, operation: str) -> Any:
    try:
        return await asyncio.wait_for(awaitable, timeout=LOGIN_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as error:
        raise RuntimeError(f"{operation}超时，请检查 Telegram 网络后重试") from error


async def send_code(phone: str, api_id: int, api_hash: str) -> tuple[str, str]:
    from telethon.sessions import StringSession

    client = _client(StringSession(), api_id, api_hash)
    try:
        await _wait(client.connect(), "连接 Telegram")
        sent = await _wait(client.send_code_request(phone), "发送验证码")
        return str(sent.phone_code_hash), client.session.save()
    finally:
        await client.disconnect()


async def sign_in_code(
    session_string: str,
    phone: str,
    code: str,
    phone_code_hash: str,
    api_id: int,
    api_hash: str,
) -> dict[str, Any]:
    from telethon.errors import SessionPasswordNeededError
    from telethon.sessions import StringSession

    client = _client(StringSession(session_string), api_id, api_hash)
    try:
        await _wait(client.connect(), "连接 Telegram")
        try:
            await _wait(
                client.sign_in(phone=phone, code=code, phone_code_hash=phone_code_hash),
                "验证 Telegram 验证码",
            )
        except SessionPasswordNeededError:
            return {"requires_password": True, "session_string": client.session.save(), "user": None}
        user = await _wait(client.get_me(), "读取 Telegram 账号")
        return {"requires_password": False, "session_string": client.session.save(), "user": user}
    finally:
        await client.disconnect()


async def sign_in_password(session_string: str, password: str, api_id: int, api_hash: str) -> dict[str, Any]:
    from telethon.sessions import StringSession

    client = _client(StringSession(session_string), api_id, api_hash)
    try:
        await _wait(client.connect(), "连接 Telegram")
        await _wait(client.sign_in(password=password), "验证 Telegram 二级密码")
        user = await _wait(client.get_me(), "读取 Telegram 账号")
        return {"session_string": client.session.save(), "user": user}
    finally:
        await client.disconnect()
