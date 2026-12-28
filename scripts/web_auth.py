"""单管理员网页认证。会话和登录频率限制只保存在当前服务进程内。"""

from __future__ import annotations

from collections import deque
from hashlib import sha256
from ipaddress import ip_address
import os
import re
import secrets
from threading import Lock
import time

import bcrypt
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/auth")
ADMIN_USERNAME = "nile_admin"
COOKIE = "__Host-nile_admin"
SESSION_SECONDS = 8 * 3600
MAX_SESSIONS = 32
WINDOW_SECONDS = 60
NS_PER_SECOND = 1_000_000_000
PER_CLIENT = 5
GLOBAL_LIMIT = 60
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})


class Login(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    username: str = Field(max_length=128, repr=False)
    password: str = Field(max_length=256, repr=False)


class Logout(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Session(BaseModel):
    required: bool
    authenticated: bool
    username: str | None = None
    expiresAt: int | None = None


def _client(request: Request) -> str:
    # 仅信任受控代理追加的最后一跳，忽略客户端自行附加的左侧地址。
    if os.getenv("NILE_TRUST_PROXY") == "1":
        forwarded = request.headers.getlist("x-forwarded-for")
        if forwarded:
            try:
                return str(ip_address(forwarded[-1].rsplit(",", 1)[-1].strip()))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


def _cookie_key(request: Request) -> bytes:
    token = request.cookies.get(COOKIE, "")
    return sha256(token.encode()).digest()


class AdminAuth:
    def __init__(self, *, required: bool, password_hash: str):
        if required:
            if not re.fullmatch(r"\$2[aby]\$(0[4-9]|1[0-6])\$[./A-Za-z0-9]{53}", password_hash):
                raise RuntimeError("公网服务需要配置有效的管理员 bcrypt 密码哈希。")
            try:
                # 让 bcrypt 校验盐格式，错误配置必须在调度任务和 HTTP 服务启动前暴露。
                bcrypt.checkpw(b"", password_hash.encode("ascii"))
            except ValueError:
                raise RuntimeError("管理员 bcrypt 密码哈希格式无效。") from None
        self.required = required
        self._password_hash = password_hash.encode("ascii")
        self._sessions: dict[bytes, tuple[str, int]] = {}
        self._attempts: deque[tuple[int, str]] = deque()
        self._lock = Lock()

    def session(self, request: Request) -> Session:
        if not self.required:
            return Session(required=False, authenticated=True)
        key = _cookie_key(request)
        with self._lock:
            row = self._sessions.get(key)
            if row and row[1] <= time.time():
                del self._sessions[key]
                row = None
        if not row or row[0] != request.headers["host"]:
            return Session(required=True, authenticated=False)
        return Session(required=True, authenticated=True, username=ADMIN_USERNAME, expiresAt=row[1])

    def _reserve_attempt(self, client: str) -> None:
        with self._lock:
            now = time.monotonic_ns()
            window = WINDOW_SECONDS * NS_PER_SECOND
            while self._attempts and self._attempts[0][0] + window <= now:
                self._attempts.popleft()
            recent = [stamp for stamp, source in self._attempts if source == client]
            if len(self._attempts) >= GLOBAL_LIMIT or len(recent) >= PER_CLIENT:
                oldest = recent[0] if len(recent) >= PER_CLIENT else self._attempts[0][0]
                # 整数纳秒向上取整，避免浮点钟在整秒边界多报一秒。
                remaining = oldest + window - now
                wait = (remaining + NS_PER_SECOND - 1) // NS_PER_SECOND
                raise HTTPException(429, f"尝试过于频繁，请在 {wait} 秒后重试。", headers={"Retry-After": str(wait)})
            # 计算哈希前占用额度，避免并行请求绕过限制。
            self._attempts.append((now, client))

    def login(self, request: Request, response: Response, data: Login) -> Session:
        if not self.required:
            raise HTTPException(409, "本机模式无需管理员登录。")
        client = _client(request)
        self._reserve_attempt(client)
        password = data.password.encode()
        # bcrypt 的输入上限按字节计算，不截断长密码，不区分账号和密码错误。
        valid = 0 < len(password) <= 72
        matches = bcrypt.checkpw(password if valid else b"", self._password_hash)
        if not valid or not matches or not secrets.compare_digest(data.username.encode(), ADMIN_USERNAME.encode()):
            raise HTTPException(401, "用户名或密码错误，请重试。")
        token = secrets.token_urlsafe(32)
        expires = int(time.time()) + SESSION_SECONDS
        with self._lock:
            self._attempts = deque(item for item in self._attempts if item[1] != client)
            self._sessions.pop(_cookie_key(request), None)
            while len(self._sessions) >= MAX_SESSIONS:
                del self._sessions[next(iter(self._sessions))]
            self._sessions[sha256(token.encode()).digest()] = (request.headers["host"], expires)
        response.set_cookie(COOKIE, token, path="/", max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="strict")
        return Session(required=True, authenticated=True, username=ADMIN_USERNAME, expiresAt=expires)

    def logout(self, request: Request, response: Response) -> Session:
        with self._lock:
            self._sessions.pop(_cookie_key(request), None)
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
        return Session(required=self.required, authenticated=not self.required)


@router.get("/session")
def current_session(request: Request) -> Session:
    return request.app.state.admin_auth.session(request)


@router.post("/login")
def login(data: Login, request: Request, response: Response) -> Session:
    # 同步路由由 FastAPI 工作线程执行，bcrypt 不占用调度循环。
    return request.app.state.admin_auth.login(request, response, data)


@router.post("/logout")
def logout(data: Logout, request: Request, response: Response) -> Session:
    return request.app.state.admin_auth.logout(request, response)
