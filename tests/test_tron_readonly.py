"""在内存中模拟 TronGrid 响应，验证余额与失败处理，全程不联网。"""

from contextlib import closing
from email.message import Message
from io import BytesIO
import json
from urllib import request, response

import pytest

from scripts.networks import NETWORK_ENDPOINTS, USDT_CONTRACTS
from scripts.tron_readonly import (
    TronReadonlyClient, TronReadonlyError,
    format_base_unit_amount, tron_address_to_hex,
)


# 地址载荷为 0x41 加上 0x00 至 0x13，测试不需要任何钱包。
ADDRESS = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"
HEX = "41000102030405060708090a0b0c0d0e0f10111213"


@pytest.fixture
def provider(monkeypatch):
    class FakeHTTPS(request.HTTPSHandler):
        def __init__(self):
            self.calls = []
            self.status = 200
            self.payload = {"success": True, "data": []}
            self.headers = Message()

        def https_open(self, req):
            self.calls.append(req)
            if isinstance(self.payload, Exception):
                raise self.payload
            body = self.payload if isinstance(self.payload, bytes) else json.dumps(self.payload).encode()
            result = response.addinfourl(BytesIO(body), self.headers, req.full_url, self.status)
            result.msg = "模拟节点响应"
            return result

    fake = FakeHTTPS()
    monkeypatch.setattr(request, "getproxies", lambda: {})
    monkeypatch.setattr("scripts.tron_readonly._PublicHTTPSHandler", lambda: fake)
    return fake


def test_address_conversion_and_exact_amounts():
    assert tron_address_to_hex(ADDRESS) == HEX
    assert format_base_unit_amount(0, 6) == "0"
    assert format_base_unit_amount(-1, 6) == "-0.000001"
    assert format_base_unit_amount("10000000", 6) == "10"
    assert format_base_unit_amount(10**70 + 1, 6) == "1" + "0" * 64 + ".000001"
    with pytest.raises(ValueError):
        format_base_unit_amount(1.1, 6)


@pytest.mark.parametrize("endpoint", [
    "http://nile.trongrid.io", "https://api.trongrid.io", "https://nile.trongrid.io.example.com",
    "https://nile.trongrid.io:123", "https://nile.trongrid.io/path",
])
def test_only_fixed_testnets(endpoint):
    assert set(NETWORK_ENDPOINTS) == set(USDT_CONTRACTS) == {"nile", "shasta"}
    with pytest.raises(ValueError):
        TronReadonlyClient(endpoint)


def test_bad_checksum_never_queried(provider):
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        with pytest.raises(ValueError):
            client.account_balance_sun(ADDRESS[:-1] + "n")
        with pytest.raises(ValueError):
            client.token_balance("T" + "0" * 33, ADDRESS)
    assert not provider.calls


def test_confirmed_balance_and_uninitialized_address(provider):
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        assert client.account_balance_sun(ADDRESS) == 0
        provider.payload["data"] = [{"address": HEX, "balance": "123456789"}]
        assert client.account_balance_sun(ADDRESS) == 123456789
    req = provider.calls[0]
    assert req.get_method() == "GET"
    assert req.full_url == f"https://nile.trongrid.io/v1/accounts/{ADDRESS}?only_confirmed=true"
    assert req.timeout == 8


@pytest.mark.parametrize("payload", [
    {}, {"data": []}, {"success": True}, {"success": False, "data": []},
    {"success": True, "data": [], "Error": "rejected"}, {"success": True, "data": [{}]},
    {"success": True, "data": [{"address": "wrong", "balance": 0}]},
    b"not-json", pytest.param(b"x" * (2 * 1024 * 1024 + 1), id="oversized"), TimeoutError(),
])
def test_invalid_response_never_becomes_zero(provider, payload):
    provider.payload = payload
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["shasta"])) as client:
        with pytest.raises(TronReadonlyError):
            client.account_balance_sun(ADDRESS)
    assert len(provider.calls) == 1


@pytest.mark.parametrize("balance", [True, None, 0.1, -1, "0.0", 2**63])
def test_balance_must_be_integer_sun(provider, balance):
    provider.payload["data"] = [{"balance": balance}]
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        with pytest.raises(TronReadonlyError):
            client.account_balance_sun(ADDRESS)


@pytest.mark.parametrize("status", [302, 307, 429, 503])
def test_no_redirect_or_retry(provider, status):
    provider.status = status
    provider.headers["Location"] = "https://other.example.com/"
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        with pytest.raises(TronReadonlyError):
            client.account_balance_sun(ADDRESS)
    assert len(provider.calls) == 1


@pytest.mark.parametrize("network,contract", [
    ("nile", "41eca9bc828a3005b9a3b909f2cc5c2a54794de05f"),
    ("shasta", "4142a1e39aefa49290f2b3f9ed688d7cecf86cd6e0"),
])
def test_usdt_contract_query(provider, network, contract):
    provider.payload = {"result": {"result": True}, "constant_result": ["f" * 64]}
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS[network])) as client:
        assert client.token_balance(USDT_CONTRACTS[network], ADDRESS) == 2**256 - 1
    req, = provider.calls
    assert req.get_method() == "POST"
    assert req.full_url == NETWORK_ENDPOINTS[network] + "/wallet/triggerconstantcontract"
    assert json.loads(req.data) == {
        "owner_address": HEX, "contract_address": contract, "function_selector": "balanceOf(address)",
        "parameter": HEX[2:].rjust(64, "0"), "visible": False,
    }


@pytest.mark.parametrize("result,word", [
    (False, "0" * 64), (None, "0" * 64), (True, []), (True, ["0" * 64] * 2),
    (True, "a" * 63), (True, "z" * 64),
])
def test_invalid_contract_response(provider, result, word):
    provider.payload = {"result": {"result": result}, "constant_result": word}
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        with pytest.raises(TronReadonlyError):
            client.token_balance(USDT_CONTRACTS["nile"], ADDRESS)


@pytest.mark.parametrize("status,length", [(206, None), (200, "2000"), (200, "invalid")])
def test_incomplete_response_is_not_zero_balance(provider, status, length):
    provider.status = status
    if length is not None:
        provider.headers["Content-Length"] = length
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        with pytest.raises(TronReadonlyError):
            client.account_balance_sun(ADDRESS)


def test_direct_connection_rejects_nonpublic_node(monkeypatch):
    from unittest.mock import Mock

    connect = Mock(side_effect=AssertionError("测试不应连接真实地址"))
    monkeypatch.setattr(request, "getproxies", lambda: {})
    monkeypatch.setattr("socket.getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("127.0.0.1", 443))])
    monkeypatch.setattr("socket.create_connection", connect)
    with closing(TronReadonlyClient(NETWORK_ENDPOINTS["nile"])) as client:
        with pytest.raises(TronReadonlyError, match="公网"):
            client.account_balance_sun(ADDRESS)
    connect.assert_not_called()
