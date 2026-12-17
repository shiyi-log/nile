"""在本机同源提供水龙头界面和受限的单地址操作。"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager, closing, contextmanager
import logging
import os
import re
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from scripts import testnet_faucet as faucet
from scripts import claim_history, scheduled_claim, telegram_accounts, web_auth, web_telegram
from scripts.faucet_groups import DEFAULT_GROUP, GROUPS, FaucetGroup, GroupId
from scripts.networks import NETWORK_ENDPOINTS, USDT_CONTRACTS
from scripts.tron_readonly import (
    TronReadonlyClient, TronReadonlyError, format_base_unit_amount, tron_address_to_hex,
)
from scripts.web_claim import ClaimResult, run_claim

ADDRESS_FILE = faucet.APP_DIR.parent / "pem/nile/addresses.txt"
DIST = faucet.APP_DIR / "frontend/dist"
CLAIM_LOCK = web_telegram.ACTION_LOCK
# 领取脚本会继承进程环境，管理员哈希只供网页进程校验登录。
_ADMIN_HASH = os.environ.pop("NILE_ADMIN_PASSWORD_HASH", None)


def _csv_setting(name: str, default: str = "") -> frozenset[str]:
    """读取逗号分隔的部署配置，并忽略空白项。"""
    value = os.environ.get(name, default)
    return frozenset(item.strip() for item in value.split(",") if item.strip())


def _allowed_hosts() -> frozenset[str]:
    # 默认仍只允许本机访问，生产环境通过环境变量追加反向代理域名。
    return _csv_setting("NILE_ALLOWED_HOSTS", "localhost,127.0.0.1")


def _public_origins() -> frozenset[str]:
    return _csv_setting("NILE_PUBLIC_ORIGINS")


def _requires_auth() -> bool:
    return bool(
        _ADMIN_HASH is not None or "NILE_ADMIN_PASSWORD_HASH" in os.environ
        or _allowed_hosts() - web_auth.LOCAL_HOSTS or _public_origins()
        or os.environ.get("NILE_TRUST_PROXY", "0") != "0"
    )


def _request_origin(request: Request, host: str) -> str:
    scheme = request.url.scheme
    # 只有显式启用可信反向代理时才采信转发协议，避免伪造 Origin 校验结果。
    if os.environ.get("NILE_TRUST_PROXY") == "1":
        forwarded = request.headers.getlist("x-forwarded-proto")
        if forwarded:
            scheme = "https" if forwarded == ["https"] else "http"
    return f"{scheme}://{host}"


def _host_allowed(host: str) -> bool:
    allowed = _allowed_hosts()
    if host in allowed:
        return True
    hostname, separator, port = host.rpartition(":")
    return bool(
        separator and port.isdigit() and len(port) <= 5 and 0 < int(port) <= 65535 and hostname in allowed
    )


def _run_due() -> None:
    if not CLAIM_LOCK.acquire(blocking=False):
        return
    try:
        if not web_telegram.session.pending:
            scheduled_claim.run_due()
    finally:
        CLAIM_LOCK.release()


async def _watch_schedule(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await asyncio.to_thread(_run_due)
        except Exception:
            # 不记录登录资料、原始异常和地址。临时锁冲突或文件不可用时保留任务状态。
            logging.getLogger("uvicorn.error").warning("无法检查本机预约，请检查任务状态。")
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    required = _requires_auth()
    password_hash = os.environ.pop("NILE_ADMIN_PASSWORD_HASH", _ADMIN_HASH)
    _app.state.admin_auth = web_auth.AdminAuth(required=required, password_hash=password_hash or "")
    stop = asyncio.Event()
    worker = asyncio.create_task(_watch_schedule(stop))
    try:
        yield
    finally:
        stop.set()
        await worker


app = FastAPI(openapi_url=None, redirect_slashes=False, lifespan=_lifespan)
app.state.admin_auth = web_auth.AdminAuth(required=False, password_hash="")
app.include_router(web_auth.router)
app.include_router(web_telegram.router)


def _error(status: int, detail: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers=headers)


def _guard(request: Request) -> JSONResponse | None:
    headers = request.headers
    host = headers.get("host", "")
    if len(headers.getlist("host")) != 1 or not _host_allowed(host):
        return _error(403, "当前访问地址未被允许。")
    path = request.scope["path"]
    method = request.method
    auth = request.app.state.admin_auth
    origin = _request_origin(request, host)
    if auth.required:
        if method == "GET" and path == "/healthz" and host.split(":")[0] in web_auth.LOCAL_HOSTS:
            return None
        if not origin.startswith("https://") or (_public_origins() and origin not in _public_origins()):
            return _error(403, "请通过配置的 HTTPS 入口访问。")
    if request.method == "POST":
        if headers.getlist("origin") != [origin]:
            return _error(403, "请从当前水龙头页面发起操作。")
        if headers.getlist("x-nile-client") != ["web"]:
            return _error(403, "请从当前水龙头页面发起操作。")
        if headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            return _error(415, "请使用 JSON 提交参数。")
        # 页面只发送短 JSON，不接收文件或分块上传。
        length = headers.get("content-length", "")
        if "transfer-encoding" in headers or not re.fullmatch("[0-9]{1,4}", length) or int(length) > 2048:
            return _error(413, "请求内容过长或缺少长度。")
    if _requires_auth() and not auth.required:
        return _error(503, "管理员认证未就绪。")
    if not auth.required:
        return None
    # 默认保护所有业务路径。只放行精确的登录入口和单层静态文件名。
    if method in {"GET", "HEAD"} and (
        path in {"/", "/login", "/index.html", "/drop.svg", "/api/auth/session"}
        or re.fullmatch(r"/assets/[A-Za-z0-9_-]+\.[a-zA-Z0-9]+", path)
    ):
        return None
    if method == "POST" and path in {"/api/auth/login", "/api/auth/logout"}:
        return None
    if not auth.session(request).authenticated:
        return _error(401, "请先登录管理后台。")
    return None


@app.middleware("http")
async def protect_web(request: Request, call_next):
    response = _guard(request)
    if response is None:
        response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """提供不读取账号和预约状态的存活检查。"""
    return {"status": "ok"}


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, error: StarletteHTTPException):
    if isinstance(error, HTTPException):
        return _error(error.status_code, error.detail, error.headers)
    default = {400: "请求内容无效。", 404: "找不到该页面或接口。", 405: "请求方法不正确。"}
    return _error(error.status_code, default.get(error.status_code, "请求处理失败。"))


@app.exception_handler(Exception)
async def unexpected_error(request: Request, error: Exception):
    return _error(500, "本地服务出现异常，请核实操作结果。")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    # 不返回校验失败的原始输入，避免误粘贴的私密信息回显。
    if request.url.path.startswith("/api/auth/"):
        return _error(422, "请核对登录请求参数。")
    prompts = {
        "address": "请输入有效的 TRON 测试网公开地址，检查格式及校验和。",
        "network": "请选择 Nile 或 Shasta 测试网。",
        "asset": "请选择 TRX、USDT 或双币。",
        "group": "请选择列表中的领取群组。",
        "below": "余额阈值仅适用于单币，必须是正数，最多六位小数。",
        "botAccount": "请填写有效的个人账号编号。",
        "accountId": "请选择独立账号，不可同时指定 Bot 账号。",
        "label": "请填写不超过 32 个字符的账号备注。",
        "confirmed": "请先确认向 Telegram 群公开发送领取指令。",
        "dueAt": "请选择有效的预约时间。",
        "intervalHours": "请刷新页面并确认每 25 小时循环执行。",
        "apiId": "请输入有效的 Telegram API ID。",
        "apiHash": "Telegram API Hash 应为 32 位十六进制字符。",
        "phone": "请输入包含国家码的国际格式手机号。",
        "replace": "请确认是否替换已登录的独立账号。",
        "code": "请输入 4 至 8 位数字验证码。",
        "password": "请输入两步验证密码。",
        "flow": "请选择有效的登录流程。",
    }
    field = error.errors()[0]["loc"][-1]
    if request.url.path == "/api/history/clear":
        return _error(422, "请确认要清空的申请记录。")
    return _error(422, prompts.get(field, "操作参数有误，请检查后重试。"))


class Wallet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    network: Literal["nile", "shasta"]
    address: str

    @field_validator("address")
    @classmethod
    def valid_address(cls, value: str) -> str:
        tron_address_to_hex(value)
        return value


class Selection(Wallet):
    asset: Literal["trx", "usdt", "both"]
    group: GroupId = DEFAULT_GROUP
    below: str | None = Field(max_length=80)
    # 独立账号需要显式提交 null，避免遗漏字段时意外换号。
    bot_account: int | None = Field(alias="botAccount", gt=0, lt=2**63)
    account_id: int | None = Field(default=None, alias="accountId", gt=0, lt=2**53)

    @field_validator("account_id")
    @classmethod
    def separate_accounts(cls, value: int | None, info: ValidationInfo) -> int | None:
        if value is not None and info.data.get("bot_account") is not None:
            raise ValueError("不能同时选择两种账号")
        return value

    @field_validator("below")
    @classmethod
    def valid_threshold(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is not None:
            if info.data.get("asset") == "both":
                raise ValueError("双币模式不支持阈值")
            try:
                faucet._threshold(value)
            except argparse.ArgumentTypeError as exc:
                raise ValueError("阈值不符合要求") from exc
        return value

    def items(self) -> list[argparse.Namespace]:
        assets = ("trx", "usdt") if self.asset == "both" else (self.asset,)
        return [
            argparse.Namespace(
                network=self.network, address=self.address, bot_account=self.bot_account, asset=asset, group=self.group,
                account_id=self.account_id,
            )
            for asset in assets
        ]


class Claim(Selection):
    confirmed: bool

    @field_validator("confirmed")
    @classmethod
    def explicit_confirmation(cls, value: bool) -> bool:
        if not value:
            raise ValueError("请确认发送")
        return value


class Schedule(Claim):
    due_at: int | None = Field(default=None, alias="dueAt", gt=0, le=scheduled_claim.MAX_DUE_AT)

    # 旧页面仅确认过单次申请，拒绝将缺少周期的请求当作循环授权。
    interval_hours: int = Field(alias="intervalHours", ge=25, le=25)

    @field_validator("due_at")
    @classmethod
    def explicit_time(cls, value: int | None) -> int:
        # 省略时间才表示冷却后预约，显式空值不能悄悄改为自动计算。
        if value is None:
            raise ValueError("预约时间不能为空")
        return value


class AccountCooldowns(BaseModel):
    trx: int = Field(strict=True, ge=0)
    usdt: int = Field(strict=True, ge=0)


class LocalAccount(BaseModel):
    id: int
    label: str
    address: str | None
    cooldowns: dict[str, AccountCooldowns]


class LocalState(BaseModel):
    addresses: list[str]
    cooldowns: dict[str, dict[str, int]]
    # 旧页面仍使用默认英文群的用户名构造链接。
    group: str
    groups: list[FaucetGroup]
    standalone: bool
    accounts: list[LocalAccount]


def _accounts() -> list[LocalAccount]:
    # 仅返回本地编号、备注、公开地址与两个网络的冷却时间。
    telegram_accounts.migrate_legacy()
    records = telegram_accounts.list_accounts()
    cooldown_keys = telegram_accounts.account_cooldown_keys()
    shared = {
        chain: {coin: faucet._shared_until(chain, coin) for coin in ("trx", "usdt")}
        for chain in NETWORK_ENDPOINTS
    }
    return [
        LocalAccount(**account, cooldowns={
            chain: {
                coin: max(until, faucet._until(faucet._cooldown(
                    chain, coin, cooldown_keys[account["id"]],
                )))
                for coin, until in shared[chain].items()
            }
            for chain in NETWORK_ENDPOINTS
        })
        for account in records
    ]


def _addresses() -> list[str]:
    # 不跳过损坏的行，避免原有地址编号整体错位。
    try:
        rows = ADDRESS_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    for address in rows:
        tron_address_to_hex(address)
    return rows


@app.get("/api/state")
def state() -> LocalState:
    try:
        addresses = _addresses()
        accounts = _accounts()
        cooldowns = {
            chain: {coin: faucet._shared_until(chain, coin) for coin in ("trx", "usdt")}
            for chain in NETWORK_ENDPOINTS
        }
    except (OSError, ValueError, faucet.FaucetError):
        raise HTTPException(500, "无法加载本地状态，请检查独立账号、公开地址清单和冷却文件。") from None
    return LocalState(
        addresses=addresses, cooldowns=cooldowns, group=faucet.GROUP, groups=list(GROUPS.values()),
        standalone=bool(accounts), accounts=accounts,
    )


@app.post("/api/preview")
def preview(selection: Selection) -> dict[str, list[str]]:
    return {"commands": [faucet._command(item) for item in selection.items()]}


@app.post("/api/cooldown")
def cooldown(selection: Selection) -> AccountCooldowns:
    try:
        if selection.bot_account is None:
            telegram_accounts.migrate_legacy()
            telegram_accounts.require_address(selection.account_id, selection.address)
        # 两个币种共用一次本机身份检查，冷却规则由领取脚本统一计算。
        return AccountCooldowns.model_validate(faucet.account_cooldowns(selection.items()[0]))
    except faucet.FaucetError:
        raise HTTPException(409, "无法确认当前账号的冷却状态，请检查本机账号配置。") from None
    except (OSError, ValueError):
        raise HTTPException(500, "无法读取冷却记录，请检查本地文件。") from None


@app.post("/api/check")
def check(wallet: Wallet) -> dict[str, str]:
    try:
        with closing(TronReadonlyClient(NETWORK_ENDPOINTS[wallet.network], timeout=8)) as client:
            trx = client.account_balance_sun(wallet.address)
            usdt = client.token_balance(USDT_CONTRACTS[wallet.network], wallet.address)
    except (TronReadonlyError, OSError, ValueError):
        raise HTTPException(502, "无法读取测试网余额，请检查节点连接后重试。") from None
    return {"trx": format_base_unit_amount(trx, 6), "usdt": format_base_unit_amount(usdt, 6)}


def _require_standalone(selection: Selection) -> None:
    try:
        telegram_accounts.migrate_legacy()
        telegram_accounts.require_address(selection.account_id, selection.address)
    except faucet.FaucetError as exc:
        raise HTTPException(409, str(exc)) from None
    except (OSError, ValueError):
        raise HTTPException(409, "独立账号配置不可用，请检查本机账号和地址绑定。") from None


@app.post("/api/preflight")
def preflight(selection: Selection) -> dict[str, str]:
    if selection.bot_account is None:
        _require_standalone(selection)
        return {"message": f"独立账号 #{selection.account_id or 1} 与固定领币地址匹配，尚未联网核验。"}
    try:
        # 不提供冷却参数时，原有 Bot 接口只做本地检查。
        faucet._bot_request(selection.items()[0])
    except faucet.FaucetError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"message": f"个人账号 #{selection.bot_account} 的本地状态为已登录，尚未联网核验。"}


@contextmanager
def _claim_operation():
    # 在脚本原有进程锁之外，覆盖查余额、等待到账的整个网页请求。
    if not CLAIM_LOCK.acquire(blocking=False):
        raise HTTPException(409, "领取或账号操作进行中，请稍后再试。")
    try:
        if web_telegram.session.pending:
            raise HTTPException(409, "请先完成或取消当前的独立账号登录。")
        yield
    except faucet.FaucetError as exc:
        raise HTTPException(409, str(exc)) from None
    except (OSError, ValueError):
        raise HTTPException(500, "无法核对本机账号或预约，请检查本地配置。") from None
    finally:
        CLAIM_LOCK.release()


class Job(Selection):
    id: str
    dueAt: int
    intervalHours: Literal[25] | None
    stopRequested: bool
    lastDueAt: int | None
    status: Literal["pending", "running", "finished", "cancelled", "expired"]
    result: ClaimResult | None


class ScheduleResponse(BaseModel):
    job: Job | None
    jobs: list[Job]


class CancelJob(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=96)


@app.get("/api/schedule")
def schedule() -> ScheduleResponse:
    try:
        jobs = scheduled_claim.public_jobs()
        return ScheduleResponse(job=jobs[0] if jobs else None, jobs=jobs)
    except faucet.FaucetError as exc:
        raise HTTPException(500, str(exc)) from None


@app.post("/api/schedule")
def reserve(selection: Schedule) -> ScheduleResponse:
    if selection.bot_account is None:
        _require_standalone(selection)
    with _claim_operation():
        job = scheduled_claim.reserve(
            network=selection.network, address=selection.address, asset=selection.asset,
            below=selection.below, bot_account=selection.bot_account, group=selection.group,
            due_at=selection.due_at, account_id=selection.account_id,
        )
        return ScheduleResponse(job=job, jobs=scheduled_claim.public_jobs())


@app.post("/api/schedule/cancel")
def cancel(data: CancelJob) -> ScheduleResponse:
    # 正在申请时也可登记停止，当前轮完成后不再继续。
    try:
        return ScheduleResponse(job=scheduled_claim.cancel(data.id), jobs=scheduled_claim.public_jobs())
    except faucet.FaucetError as exc:
        raise HTTPException(409, str(exc)) from None


class ClearHistory(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    confirmed: bool
    ids: list[claim_history.EntryId] = Field(min_length=1, max_length=claim_history.LIMIT)


class ClaimResponse(ClaimResult):
    historyId: claim_history.EntryId | None


@app.get("/api/history")
def history() -> claim_history.History:
    try:
        return claim_history.read_history()
    except (OSError, ValueError):
        raise HTTPException(500, "无法读取本机申请记录，请检查历史目录。") from None


@app.post("/api/history/clear")
def clear_history(payload: ClearHistory) -> claim_history.History:
    if not payload.confirmed:
        raise HTTPException(422, "请确认要清空的申请记录。")
    try:
        return claim_history.clear_history(set(payload.ids))
    except faucet.FaucetError:
        raise HTTPException(409, "水龙头正在处理申请或预约，请稍后再清理历史记录。") from None
    except (OSError, ValueError):
        raise HTTPException(500, "无法清空本机申请记录，请刷新后核对。") from None


@app.post("/api/claim")
def claim(selection: Claim) -> ClaimResponse:
    if selection.bot_account is None:
        _require_standalone(selection)
    with _claim_operation():
        started = claim_history.timestamp_ms()
        result = run_claim(
            network=selection.network, address=selection.address, asset=selection.asset,
            below=selection.below, bot_account=selection.bot_account, group=selection.group,
            account_id=selection.account_id,
        )
        entry_id = claim_history.record(
            "web", selection.model_dump(by_alias=True, exclude={"confirmed"}) | {
                "accountId": (selection.account_id or 1) if selection.bot_account is None else None,
            }, result, timestamp=started,
        )
        return ClaimResponse(**result.model_dump(), historyId=entry_id)


if DIST.is_dir():
    @app.get("/login")
    def login_page() -> FileResponse:
        return FileResponse(DIST / "index.html", media_type="text/html")

    app.frontend("/", directory=DIST)
else:
    @app.get("/")
    def missing_frontend() -> None:
        raise HTTPException(503, "请先构建前端，再启动本地服务。")
