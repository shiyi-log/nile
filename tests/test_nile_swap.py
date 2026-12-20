"""用临时加密钱包和模拟 Nile 节点验证真实的本地编码、签名与回执处理。"""

import argparse
import hashlib
import json
import secrets
import time

import pytest
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from tronpy.abi import tron_abi
from tronpy.keys import PrivateKey, Signature, keccak256, to_hex_address
from tronpy.providers import HTTPProvider

from examples import nile_swap as swap, nile_wallet


AMOUNT = 11_250_000
QUOTE = 8_000_000


def event(contract, signature, addresses, value):
    topics = [keccak256(signature.encode()).hex()]
    topics.extend(to_hex_address(address)[2:].rjust(64, "0") for address in addresses)
    return {"address": contract, "topics": topics, "data": f"{value:064x}"}


class NileNode:
    """只替换 SDK 的网络边界，保留合约参数编码、交易构造和签名。"""

    def __init__(self, owner):
        self.owner = owner
        self.allowance = 0
        self.quote = QUOTE
        self.after_approval = QUOTE
        self.swapped = False
        self.sent = []
        self.requests = []

    def view(self, params):
        if params["function_selector"] == "getAmountsOut(uint256,address[])":
            args = tron_abi.decode_abi(["uint256", "address[]"], bytes.fromhex(params["parameter"]))
            assert args == (AMOUNT, (swap.USDT, swap.WTRX))
        kind, value = {
            "decimals()": ("uint8", 6),
            "WETH()": ("address", swap.WTRX),
            "balanceOf(address)": ("uint256", 0 if self.swapped else AMOUNT),
            "allowance(address,address)": ("uint256", self.allowance),
            "getAmountsOut(uint256,address[])": ("uint256[]", [AMOUNT, self.quote]),
        }[params["function_selector"]]
        encoded = tron_abi.encode_abi([kind], [value]).hex()
        return {"result": {"result": True}, "constant_result": [encoded]}

    def receipt(self, txid):
        tx = self.sent[-1]
        assert txid == tx["txID"]
        info = {"id": txid, "receipt": {"result": "SUCCESS"}, "fee": 100_000, "blockNumber": 42}
        if tx["raw_data"]["contract"][0]["parameter"]["value"]["contract_address"] == to_hex_address(swap.USDT):
            self.allowance = AMOUNT
            self.quote = self.after_approval
            approval = event(swap.USDT, "Approval(address,address,uint256)", [self.owner, swap.ROUTER], AMOUNT)
            return dict(info, contract_address=swap.USDT, contractResult=[f"{1:064x}"], log=[approval])
        self.swapped = True
        self.allowance -= AMOUNT
        transfer = "Transfer(address,address,uint256)"
        logs = [
            event(swap.USDT, transfer, [self.owner, swap.PAIR], AMOUNT),
            event(swap.WTRX, transfer, [swap.PAIR, swap.ROUTER], self.quote),
            event(swap.WTRX, "Withdrawal(address,uint256)", [swap.ROUTER], self.quote),
        ]
        payout = {"caller_address": swap.ROUTER, "transferTo_address": self.owner,
                  "callValueInfo": [{"callValue": self.quote}]}
        result = tron_abi.encode_abi(["uint256[]"], [[AMOUNT, self.quote]]).hex()
        return dict(info, contract_address=swap.ROUTER, contractResult=[result], log=logs,
                    internal_transactions=[payout])

    def request(self, method, params):
        self.requests.append((method, params))
        if method == "wallet/getblockbynum" and params["num"] == 0:
            return {"blockID": swap.NILE_GENESIS}
        if method == "wallet/getnodeinfo":
            return {"solidityBlock": "Num:42,ID:" + "ab" * 32}
        if method == "wallet/triggerconstantcontract":
            return self.view(params)
        if method == "wallet/getaccount" and params["address"] == self.owner:
            balance = 300_000_000 + (self.quote if self.swapped else 0) - 100_000 * len(self.sent)
            return {"address": self.owner, "balance": balance}
        if method == "wallet/broadcasttransaction":
            self.sent.append(params)
            return {"result": True, "txid": params["txID"]}
        if method == "walletsolidity/gettransactioninfobyid":
            return self.receipt(params["value"])
        pytest.fail(f"意外的节点请求 {method}")


@pytest.fixture
def offline(tmp_path, monkeypatch, capsys):
    key = ec.generate_private_key(ec.SECP256K1())
    signer = PrivateKey(key.private_numbers().private_value.to_bytes(32, "big"))
    node = NileNode(signer.public_key.to_base58check_address())
    password = secrets.token_hex(16)
    password_file = tmp_path / "test.pass"
    password_file.write_text(password + "\n")
    (tmp_path / "wallets").mkdir()
    (tmp_path / "wallets/002.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(password.encode()),
    ))
    addresses = [PrivateKey.random().public_key.to_base58check_address(), node.owner]
    (tmp_path / "addresses.json").write_text(json.dumps({"network": "nile", "count": 2, "addresses": addresses}))
    monkeypatch.setattr(nile_wallet, "WALLETS", tmp_path)

    async def fake_request(provider, method, params=None):
        assert provider.endpoint_uri == "https://nile.trongrid.io"
        return node.request(method, params)

    monkeypatch.setattr(HTTPProvider, "make_request", fake_request)
    args = ["--wallet", "002", "--execute", "--amount", "11.25", "--pass-file", str(password_file)]
    yield node, args
    out, err = capsys.readouterr()
    exposed = out + err + json.dumps(node.requests)
    assert password not in exposed and signer.hex() not in exposed


def decode(tx, owner, contract, selector, types):
    raw = tx["raw_data"]
    assert raw["fee_limit"] == swap.FEE_LIMIT_SUN
    assert hashlib.sha256(bytes.fromhex(tx["raw_data_hex"])).hexdigest() == tx["txID"]
    signature = Signature(bytes.fromhex(tx["signature"][0]))
    assert signature.recover_public_key_from_msg_hash(bytes.fromhex(tx["txID"])).to_base58check_address() == owner
    call = raw["contract"][0]["parameter"]["value"]
    assert call["contract_address"] == to_hex_address(contract) and call["owner_address"] == to_hex_address(owner)
    assert call["data"][:8] == selector and not call.get("call_value")
    return tron_abi.decode_abi(types, bytes.fromhex(call["data"][8:]))


@pytest.mark.parametrize("authorized", [False, True])
def test_swap_signed_locally_with_exact_route_and_amount(offline, authorized):
    node, args = offline
    if authorized:
        node.allowance = AMOUNT + 1
    start = int(time.time())
    assert swap.main(args) == 0
    assert len(node.sent) == (1 if authorized else 2)
    if not authorized:
        approval = decode(node.sent[0], node.owner, swap.USDT, "095ea7b3", ["address", "uint256"])
        assert approval == (swap.ROUTER, AMOUNT)
    types = ["uint256", "uint256", "address[]", "address", "uint256"]
    *params, deadline = decode(node.sent[-1], node.owner, swap.ROUTER, "18cbafe5", types)
    assert params == [AMOUNT, QUOTE * 995 // 1000, (swap.USDT, swap.WTRX), node.owner]
    assert start < deadline <= int(time.time()) + 600


def test_stops_on_partial_allowance(offline):
    node, args = offline
    node.allowance = AMOUNT - 1
    assert swap.main(args) != 0
    assert not node.sent


def test_price_drop_after_approval_prevents_swap(offline):
    node, args = offline
    node.after_approval = QUOTE // 2
    assert swap.main(args) != 0
    assert len(node.sent) == 1 and node.allowance == AMOUNT and not node.swapped


def test_amounts_are_exact_including_negative_net_change():
    assert swap.parse_amount("2000") == 2_000_000_000
    assert swap.parse_amount("0.000001") == 1
    assert swap.parse_amount("123456789012345678901234.567891") == 123456789012345678901234567891
    assert swap.format_amount(-100_001) == "-0.100001"
    assert swap.minimum_output(101, 1) == 101
    assert swap.minimum_output(1, 50) == 1


@pytest.mark.parametrize("value", ["0", "0.000000", "-1", "+1", "1e3", "NaN", "1.0000001", "1.", "9" * 100])
def test_invalid_amount(value):
    with pytest.raises(argparse.ArgumentTypeError):
        swap.parse_amount(value)


@pytest.mark.parametrize("args", [
    ["--execute"], ["--execute", "--wallet", "002"], ["--execute", "--pass-file", "/tmp/example"],
    ["--wallet", "002", "--pass-file", "/tmp/example"],
    ["--wallet", "002", "--pass-file", "relative", "--execute"],
    ["--wallet", "0"], ["--wallet", "101"], ["--wallet", "١"], ["--wallet", "1000"],
    ["--slippage-bps", "501"], ["--slippage-bps", "-1"], ["--min-trx", "0"],
    ["--network", "mainnet"], ["--exec"], ["--recipient", "different"],
])
def test_invalid_options_cannot_start_network_or_wallet_access(args):
    with pytest.raises(SystemExit) as error:
        swap._parse(["--amount", "1", *args])
    assert error.value.code == 2


def test_provider_is_fixed_to_nile(monkeypatch):
    monkeypatch.setenv("TRONPY_HTTP_PROVIDER_URI", "https://example.invalid")
    client = swap._client()
    try:
        assert client.provider.endpoint_uri == "https://nile.trongrid.io"
        assert not client.provider.use_api_key
    finally:
        client.close()


@pytest.mark.parametrize("args", [[], ["--wallet", "002"]])
def test_preview_never_unlocks_or_broadcasts(offline, args, monkeypatch):
    node, _ = offline
    monkeypatch.setattr(swap, "_signer", lambda *_: pytest.fail("预览不可解密"))
    if not args:
        monkeypatch.setattr(swap.nile_wallet, "public_address", lambda *_: pytest.fail("公开报价不可读地址簿"))
    assert swap.main(["--amount", "11.25", *args]) == 0
    assert not node.sent
    assert any(path == "wallet/getaccount" for path, _ in node.requests) == bool(args)


def test_wrong_network_stops_before_quote(offline, monkeypatch):
    node, args = offline
    monkeypatch.setattr(swap, "NILE_GENESIS", "wrong")
    monkeypatch.setattr(node, "request", lambda method, params: {"blockID": "different"})
    monkeypatch.setattr(swap, "_signer", lambda *_: pytest.fail("禁止解密"))
    assert swap.main(args) == 1
    assert not node.sent


def test_rejects_mismatched_address_before_signing(offline, monkeypatch, capsys):
    node, args = offline
    monkeypatch.setattr(swap.nile_wallet, "public_address", lambda _: swap.PAIR)
    node.owner = swap.PAIR
    assert swap.main(args) == 1
    assert "签名公钥" in capsys.readouterr().err
    assert not node.sent


def test_empty_and_negative_zero_slippage_are_argument_errors(offline):
    _, args = offline
    for value in ("", "-0"):
        with pytest.raises(SystemExit) as error:
            swap._parse([*args, "--slippage-bps", value])
        assert error.value.code == 2


def test_unsupported_encryption_algorithm_is_clear_and_kept_local(monkeypatch, tmp_path):
    pass_file = tmp_path / "wallet.pass"
    pass_file.write_text("temporary")
    monkeypatch.setattr(swap.nile_wallet, "load_encrypted_key",
                        lambda *_: (_ for _ in ()).throw(UnsupportedAlgorithm("private-marker")))
    with pytest.raises(swap.SwapError, match="不支持") as error:
        swap._signer(2, "T" + "1" * 33, pass_file)
    assert "private-marker" not in str(error.value)


def test_manual_minimum_checked_before_approval(offline):
    node, args = offline
    assert swap.main([*args, "--min-trx", "8.000001"]) == 1
    assert not node.sent


@pytest.mark.parametrize("latest,floor", [(QUOTE - 1, 7_980_000), (9_000_000, 8_955_000)])
def test_minimum_is_stricter_of_manual_floor_and_quotes(offline, latest, floor):
    node, args = offline
    node.after_approval = latest
    assert swap.main([*args, "--min-trx", "7.98"]) == 0
    types = ["uint256", "uint256", "address[]", "address", "uint256"]
    assert decode(node.sent[-1], node.owner, swap.ROUTER, "18cbafe5", types)[1] == floor


def test_pending_receipt_only_retries_reads(offline, monkeypatch, capsys):
    node, args = offline
    original = node.receipt
    pending = set()

    def receipt(txid):
        if txid not in pending:
            pending.add(txid)
            return {}
        return original(txid)

    monkeypatch.setattr(node, "receipt", receipt)
    monkeypatch.setattr(swap.time, "sleep", lambda _: None)
    assert swap.main(args) == 0
    assert len(node.sent) == len(pending) == 2
    assert "本次净变化 7.8 TRX" in capsys.readouterr().out


@pytest.mark.parametrize("scenario", ["timeout", "lost", "wrong_id", "wrong_contract", "bad_event", "null_log", "failed"])
def test_failed_or_uncertain_approval_never_rebroadcasts(offline, scenario, monkeypatch, capsys):
    node, args = offline
    original = node.request

    def request(method, params):
        response = original(method, params)
        if method == "wallet/broadcasttransaction" and scenario == "lost":
            raise OSError("private-error-marker")
        if method == "walletsolidity/gettransactioninfobyid":
            if scenario == "wrong_id":
                response["id"] = "0" * 64
            if scenario == "wrong_contract":
                response["contract_address"] = swap.ROUTER
            if scenario == "bad_event":
                response["log"][0]["data"] = "0" * 64
            if scenario == "null_log":
                response["log"] = None
            if scenario == "failed":
                response["result"] = "FAILED"
        return response

    if scenario == "timeout":
        monkeypatch.setattr(swap, "CONFIRMATION_TIMEOUT", 0)
    monkeypatch.setattr(node, "request", request)
    assert swap.main(args) == (1 if scenario == "failed" else 3)
    assert len(node.sent) == 1 and not node.swapped
    out, err = capsys.readouterr()
    assert node.sent[0]["txID"] in out and "private-error-marker" not in err


def test_changed_allowance_after_approval_stops_before_swap(offline, monkeypatch, capsys):
    node, args = offline
    original = node.receipt

    def receipt(txid):
        info = original(txid)
        node.allowance += 1
        return info

    monkeypatch.setattr(node, "receipt", receipt)
    assert swap.main(args) == 1
    assert len(node.sent) == 1 and node.allowance == 11_250_001 and not node.swapped
    assert "额度发生变化" in capsys.readouterr().err


@pytest.mark.parametrize("scenario", [
    "recipient", "rejected", "wrong_asset", "wrong_pool", "wrong_withdrawal", "amount", "null_internal", "null_value",
])
def test_mismatched_swap_events_are_not_success(offline, scenario, monkeypatch):
    node, args = offline
    node.allowance = 11_250_000
    original = node.receipt

    def receipt(txid):
        info = original(txid)
        payout = info["internal_transactions"][0]
        if scenario == "recipient":
            payout["transferTo_address"] = swap.ROUTER
        if scenario == "rejected":
            payout["rejected"] = True
        if scenario == "wrong_asset":
            payout["callValueInfo"][0]["tokenId"] = "1000001"
        if scenario == "wrong_pool":
            info["log"][0]["topics"][2] = "0" * 64
        if scenario == "wrong_withdrawal":
            info["log"][2]["topics"][1] = "0" * 64
        if scenario == "amount":
            payout["callValueInfo"][0]["callValue"] += 1
        if scenario == "null_internal":
            info["internal_transactions"] = None
        if scenario == "null_value":
            payout["callValueInfo"] = None
        return info

    monkeypatch.setattr(node, "receipt", receipt)
    assert swap.main(args) == 3
    assert len(node.sent) == 1
