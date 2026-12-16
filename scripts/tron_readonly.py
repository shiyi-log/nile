"""校验 TRON 公开地址并只读查询测试网余额。"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import re
import socket
from urllib import request
from urllib.error import HTTPError

from scripts.networks import NETWORK_ENDPOINTS


_BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class TronReadonlyError(RuntimeError):
    """节点不可用或响应无效，无法判断余额。"""


def tron_address_to_hex(address: str) -> str:
    """校验 Base58Check 地址并保留 TRON 的 41 前缀。"""
    if not isinstance(address, str) or len(address) != 34 or not address.startswith("T"):
        raise ValueError("无效的 TRON 地址")
    value = 0
    for character in address:
        digit = _BASE58.find(character)
        if digit < 0:
            raise ValueError("无效的 TRON 地址字符")
        value = value * 58 + digit
    raw = value.to_bytes(25, "big")
    payload, checksum = raw[:-4], raw[-4:]
    expected = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    if payload[:1] != b"\x41" or checksum != expected:
        raise ValueError("TRON 地址校验失败")
    return payload.hex()


def format_base_unit_amount(value: int | str, decimals: int) -> str:
    """直接拆分整数的十进制数字，避免大额代币余额发生舍入。"""
    if isinstance(value, str) and re.fullmatch(r"[+-]?[0-9]+", value.strip()):
        value = int(value)
    if type(value) is not int:
        raise ValueError("金额必须为整数最小单位")
    decimals = max(0, min(int(decimals), 36))
    if not decimals:
        return str(value)
    digits = str(abs(value)).zfill(decimals + 1)
    sign = "-" if value < 0 else ""
    return f"{sign}{digits[:-decimals]}.{digits[-decimals:]}".rstrip("0").rstrip(".")


class _NoRedirectHandler(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # 返回空值让 urllib 按 HTTP 错误处理，避免请求被转发到其他节点。
        return None


class _PublicHTTPSConnection(http.client.HTTPSConnection):
    """直连时只连接本次校验过的公网地址，TLS 仍校验原节点域名。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = self._connect_public

    @staticmethod
    def _connect_public(address, timeout, source_address):
        host, port = address
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = dict.fromkeys(record[4][0] for record in records)
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
            raise TronReadonlyError("节点没有可用的公网解析结果")
        for ip in addresses:
            try:
                return socket.create_connection((ip, port), timeout, source_address)
            except OSError:
                continue
        raise TronReadonlyError("无法连接测试网节点")


class _PublicHTTPSHandler(request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPSConnection, req, context=self._context)


def _build_opener():
    # 本地代理可能使用保留地址，仅对直连请求固定公网解析结果。
    proxies = request.getproxies()
    handler = request.HTTPSHandler if proxies.get("https") or proxies.get("http") else _PublicHTTPSHandler
    return request.build_opener(request.ProxyHandler(proxies), _NoRedirectHandler(), handler())


class TronReadonlyClient:
    """只读查询内置测试网的 TRX 和 USDT 余额。"""

    def __init__(self, endpoint: str, timeout: float = 8):
        if endpoint not in NETWORK_ENDPOINTS.values():
            raise ValueError("只允许内置的测试网节点")
        self._endpoint = endpoint
        self._timeout = timeout
        self._opener = _build_opener()

    def close(self) -> None:
        self._opener.close()

    def _query(self, path: str, payload: dict | None = None) -> dict:
        headers = {"Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        req = request.Request(self._endpoint + path, data=body, headers=headers)
        try:
            with self._opener.open(req, timeout=self._timeout) as response:
                if response.status != 200:
                    raise TronReadonlyError("节点未返回完整响应")
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
                length = response.headers.get("Content-Length")
                if len(raw) > _MAX_RESPONSE_BYTES or (length is not None and len(raw) != int(length)):
                    raise TronReadonlyError("节点响应长度异常")
            data = json.loads(raw.decode("utf-8"))
        except HTTPError as error:
            error.close()
            raise TronReadonlyError(f"节点请求失败（HTTP {error.code}）") from None
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            raise TronReadonlyError("无法读取节点响应") from None
        if not isinstance(data, dict) or data.get("success", True) is not True or "Error" in data or "error" in data:
            raise TronReadonlyError("节点返回错误或无效数据")
        return data

    def account_balance_sun(self, address: str) -> int:
        owner = tron_address_to_hex(address)
        response = self._query(f"/v1/accounts/{address}?only_confirmed=true")
        rows = response.get("data")
        if response.get("success") is not True or not isinstance(rows, list):
            raise TronReadonlyError("账户查询未成功")
        # 节点明确返回空列表时，地址尚未激活。缺少字段的错误响应不能当成零余额。
        if not rows:
            return 0
        if len(rows) != 1 or not isinstance(rows[0], dict):
            raise TronReadonlyError("账户响应格式无效")
        account = rows[0]
        if "address" in account and account["address"] not in (address, owner, owner.upper()):
            raise TronReadonlyError("返回的账户与查询地址不一致")
        balance = account.get("balance")
        if isinstance(balance, str) and re.fullmatch(r"[0-9]{1,19}", balance):
            balance = int(balance)
        if type(balance) is not int or not 0 <= balance < 2**63:
            raise TronReadonlyError("账户余额不是有效的非负整数")
        return balance

    def token_balance(self, token_address: str, owner_address: str) -> int:
        owner = tron_address_to_hex(owner_address)
        response = self._query("/wallet/triggerconstantcontract", {
            "owner_address": owner,
            "contract_address": tron_address_to_hex(token_address),
            "function_selector": "balanceOf(address)",
            "parameter": owner[2:].rjust(64, "0"),
            "visible": False,
        })
        result = response.get("result")
        if not isinstance(result, dict) or result.get("result") is not True:
            raise TronReadonlyError("代币余额查询未成功")
        word = response.get("constant_result")
        if isinstance(word, list) and len(word) == 1:
            word = word[0]
        if not isinstance(word, str) or not re.fullmatch(r"(?:0[xX])?[a-fA-F0-9]{64}", word):
            raise TronReadonlyError("代币余额不是有效的 uint256")
        return int(word, 16)
