"""仅在 Nile 测试网上通过 SunSwap V2 将测试 USDT 兑换为本钱包的原生 TRX。默认只查报价。"""

from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import re
import sys
import time

from cryptography.exceptions import UnsupportedAlgorithm
from httpx2 import HTTPError
from tronpy import Tron
from tronpy.contract import Contract
from tronpy.exceptions import AddressNotFound, ApiError, TransactionNotFound
from tronpy.keys import PrivateKey, keccak256
from tronpy.providers import HTTPProvider
from tronpy.tron import TransactionBuilder

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples import nile_wallet
from scripts.networks import NETWORK_ENDPOINTS, USDT_CONTRACTS
from scripts.tron_readonly import format_base_unit_amount, tron_address_to_hex

NILE_GENESIS = "0000000000000000d698d4192c56cb6be724a558448e2684802de4d6cd8690dc"
USDT = USDT_CONTRACTS["nile"]
WTRX = "TYsbWxNnyTgsZaTFaue9hqpxkU3Fkco94a"
ROUTER = "TYMjxCXfqLpMWW1QToP6hbcjpion7EE25p"
PAIR = "TKioHQsGLkaEWwBwkUB2T4Rm6nwGATtJyh"
FEE_LIMIT_SUN = 50_000_000
CONFIRMATION_TIMEOUT = 120


class SwapError(Exception):
    """可直接展示给用户的错误，不含节点原始响应或签名材料。"""


class Unconfirmed(SwapError):
    """已尝试广播，但还不能确认最终结果。"""


def parse_amount(value: str) -> int:
    if re.fullmatch(r"[0-9]{1,72}(?:\.[0-9]{1,6})?", value):
        whole, _, fraction = value.partition(".")
        units = int(whole + fraction.ljust(6, "0"))
        if 0 < units < 2**256:
            return units
    raise argparse.ArgumentTypeError("金额必须为有效正数，最多六位小数")


def format_amount(units: int) -> str:
    return format_base_unit_amount(units, 6)


def minimum_output(quote: int, slippage_bps: int) -> int:
    # 允许的损失向下取整，避免小额报价因舍入而超过滑点上限。
    return quote - quote * slippage_bps // 10_000


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--amount", required=True, type=parse_amount, help="输入的测试 USDT 数量")
    parser.add_argument("--wallet", help="本机钱包编号 001 至 100，省略时只查公开报价")
    parser.add_argument("--slippage-bps", default="50", help="滑点基点数，0 至 500，默认 50（0.5%%）")
    parser.add_argument("--min-trx", type=parse_amount, default=0, help="扣除资源费前最少收到的 TRX")
    parser.add_argument("--pass-file", type=Path, help="本机加密钱包的口令文件绝对路径")
    parser.add_argument("--execute", action="store_true", help="本机签名并广播授权及兑换交易")
    args = parser.parse_args(argv)
    if args.wallet is not None:
        if not re.fullmatch(r"[0-9]{1,3}", args.wallet) or not 1 <= int(args.wallet) <= 100:
            parser.error("钱包编号必须为 001 至 100")
        args.wallet = int(args.wallet)
    if not re.fullmatch(r"[0-9]{1,3}", args.slippage_bps) or int(args.slippage_bps) > 500:
        parser.error("滑点基点数必须为 0 至 500")
    args.slippage_bps = int(args.slippage_bps)
    if args.execute and (not args.wallet or not args.pass_file or not args.pass_file.is_absolute()):
        parser.error("--execute 必须同时指定 --wallet 和 --pass-file 绝对路径")
    if args.pass_file and not args.execute:
        parser.error("--pass-file 仅供 --execute 使用")
    return args


def _client() -> Tron:
    provider = HTTPProvider(NETWORK_ENDPOINTS["nile"], timeout=10)
    # Nile 无需 API 密钥。关闭 SDK 的默认密钥和限流时的请求重发。
    provider.use_api_key = False
    return Tron(provider=provider, network="nile")


def _method(name: str, inputs: list[str], output: str, *, write: bool = False) -> dict:
    """固定可调用接口，避免按节点返回的 ABI 构造签名数据。"""
    return {
        "type": "function", "name": name, "stateMutability": "nonpayable" if write else "view",
        "inputs": [{"type": kind} for kind in inputs], "outputs": [{"type": output}],
    }


def _contracts(client: Tron) -> tuple[Contract, Contract]:
    token = Contract(USDT, client=client, abi=[
        _method("decimals", [], "uint8"),
        _method("balanceOf", ["address"], "uint256"),
        _method("allowance", ["address", "address"], "uint256"),
        _method("approve", ["address", "uint256"], "bool", write=True),
    ])
    router = Contract(ROUTER, client=client, abi=[
        _method("WETH", [], "address"),
        _method("getAmountsOut", ["uint256", "address[]"], "uint256[]"),
        _method("swapExactTokensForETH", ["uint256", "uint256", "address[]", "address", "uint256"],
                "uint256[]", write=True),
    ])
    if token.functions.decimals() != 6 or router.functions.WETH() != WTRX:
        raise SwapError("Nile 测试 USDT 精度或路由的 WTRX 地址不匹配。")
    return token, router


def quote_amount(router: Contract, amount: int) -> int:
    amounts = router.functions.getAmountsOut(amount, [USDT, WTRX])
    if len(amounts) != 2 or amounts[0] != amount or amounts[1] <= 0:
        raise SwapError("没有有效的 Nile USDT → TRX 报价。")
    return amounts[1]


def _signer(number: int, owner: str, pass_file: Path) -> PrivateKey:
    try:
        if not pass_file.is_file():
            raise SwapError("请指定本机口令文件。")
        key = nile_wallet.load_encrypted_key(number, pass_file)
        signer = PrivateKey(key.private_numbers().private_value.to_bytes(32, "big"))
    except UnsupportedAlgorithm:
        raise SwapError("当前环境不支持该加密钱包的密钥算法。") from None
    except (OSError, ValueError, TypeError):
        raise SwapError("无法解密本机钱包，请核对钱包编号和口令文件。") from None
    if signer.public_key.to_base58check_address() != owner:
        raise SwapError("签名公钥与 Nile 地址簿不匹配。")
    return signer


def _receipt_rows(record: dict, field: str) -> list[dict]:
    rows = record.get(field)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise Unconfirmed("节点返回的交易明细不完整，无法核实到账。")
    return rows


def _has_event(info: dict, token: str, signature: str, addresses: list[str], amount: int) -> bool:
    # 回执中的索引地址是补零的 20 字节地址，不含 TRON 的 41 前缀。
    topics = [keccak256(signature.encode()).hex(), *(tron_address_to_hex(a)[2:].zfill(64) for a in addresses)]
    return any(
        log.get("address") == token and log.get("topics") == topics and log.get("data") == f"{amount:064x}"
        for log in _receipt_rows(info, "log")
    )


def verify_approval(info: dict, owner: str, amount: int) -> None:
    if not _has_event(info, USDT, "Approval(address,address,uint256)", [owner, ROUTER], amount):
        raise Unconfirmed("未核实本次授权的金额和对象，已停止兑换。")


def verify_swap(info: dict, owner: str, amount_in: int, amount_out_min: int) -> int:
    """按同一笔交易核对代币转出、路由解包和原生 TRX 到账，避免误计其他转账。"""
    received = [
        value.get("callValue")
        for tx in _receipt_rows(info, "internal_transactions")
        if not tx.get("rejected") and tx.get("caller_address") == ROUTER and tx.get("transferTo_address") == owner
        for value in _receipt_rows(tx, "callValueInfo")
        if not value.get("tokenId") and value.get("callValue")
    ]
    if len(received) != 1 or type(received[0]) is not int or received[0] < amount_out_min:
        raise Unconfirmed("未核实路由转入付款钱包的原生 TRX。")
    amount_out = received[0]
    transfer = "Transfer(address,address,uint256)"
    if not (
        _has_event(info, USDT, transfer, [owner, PAIR], amount_in)
        and _has_event(info, WTRX, transfer, [PAIR, ROUTER], amount_out)
        and _has_event(info, WTRX, "Withdrawal(address,uint256)", [ROUTER], amount_out)
    ):
        raise Unconfirmed("兑换事件与输入金额、交易池或钱包实际到账不一致。")
    return amount_out


def _send(client: Tron, builder: TransactionBuilder, signer: PrivateKey, contract: str, phase: str) -> dict:
    """本地计算交易 ID 和签名。每笔只广播一次，之后只读轮询固化区块。"""
    block = client.get_latest_solid_block_id()
    if not re.fullmatch(r"[0-9a-fA-F]{64}", block):
        raise SwapError("无效的 Nile 固化区块 ID。")
    builder.with_owner(signer.public_key.to_base58check_address()).fee_limit(FEE_LIMIT_SUN)
    tx = builder.build(offline=True, ref_block_id=block).sign(signer)
    print(f"{phase}交易 https://nile.tronscan.org/#/transaction/{tx.txid}", flush=True)
    try:
        response = client.broadcast(tx)
        if response.get("result") is not True or response.get("txid") != tx.txid:
            raise Unconfirmed(f"{phase}广播结果不明。")
        end = time.monotonic() + CONFIRMATION_TIMEOUT
        while time.monotonic() < end:
            try:
                info = client.get_solid_transaction_info(tx.txid)
            except (TransactionNotFound, ApiError, HTTPError, OSError):
                time.sleep(3)
                continue
            if info.get("id") != tx.txid or info.get("contract_address") != contract:
                raise Unconfirmed(f"{phase}回执与本地交易不匹配。")
            status = info.get("receipt", {}).get("result")
            if info.get("result") == "FAILED" or (status and status != "SUCCESS"):
                raise SwapError(f"{phase}交易执行失败，请核对上方交易和已消耗的资源。")
            if status != "SUCCESS" or info.get("result") not in (None, "SUCCESS"):
                raise Unconfirmed(f"{phase}回执状态不明。")
            if type(info.get("fee", 0)) is not int or info.get("fee", 0) < 0:
                raise Unconfirmed(f"{phase}回执费用格式异常。")
            return info
    except SwapError:
        raise
    except (Exception, KeyboardInterrupt):
        # SDK 报错可能含原始交易和签名，不直接打印，也不能据此判断未上链。
        raise Unconfirmed(f"{phase}广播或查询中断。") from None
    raise Unconfirmed(f"{phase}等待固化回执超时。")


def _balances(client: Tron, token: Contract, owner: str) -> tuple[int, int]:
    try:
        account = client.get_account(owner)
    except AddressNotFound:
        # 尚未激活的账户也可能持有 TRC-20 代币。
        return token.functions.balanceOf(owner), 0
    if account.get("address") != owner or type(account.get("balance", 0)) is not int:
        raise SwapError("节点返回的付款账户信息异常。")
    return token.functions.balanceOf(owner), account.get("balance", 0)


def _run(client: Tron, args: argparse.Namespace) -> None:
    if client.get_block(0).get("blockID") != NILE_GENESIS:
        raise SwapError("节点的创世区块与 Nile 测试网不匹配。")
    token, router = _contracts(client)
    quote = quote_amount(router, args.amount)
    minimum = max(args.min_trx, minimum_output(quote, args.slippage_bps))
    print(f"Nile 测试网  {format_amount(args.amount)} USDT → 预计 {format_amount(quote)} TRX")
    print(f"滑点上限 {args.slippage_bps / 100:.2f}%，最低到账 {format_amount(minimum)} TRX（扣资源费前）")
    if not args.wallet:
        print("只读报价，未解密钱包，未广播交易。")
        return
    try:
        owner = nile_wallet.public_address(args.wallet)
    except (OSError, KeyError, ValueError, TypeError):
        raise SwapError("无法核对指定钱包的公开地址，请检查本机 Nile 地址簿。") from None
    usdt, trx = _balances(client, token, owner)
    allowance = token.functions.allowance(owner, ROUTER)
    print(f"钱包 {args.wallet:03d}  {owner}")
    print(f"余额 {format_amount(usdt)} USDT、{format_amount(trx)} TRX，已授权 {format_amount(allowance)} USDT")
    if not args.execute:
        print("只读报价，未解密钱包，未广播交易。")
        return
    if quote < minimum:
        raise SwapError("报价低于指定的最低到账量。")
    if usdt < args.amount or trx <= 0:
        raise SwapError("请备足测试 USDT 和支付资源费用的测试 TRX。")
    if 0 < allowance < args.amount:
        raise SwapError("已有非零授权但额度不足，请先在钱包中处理。")
    signer = _signer(args.wallet, owner, args.pass_file)
    fees = 0
    if not allowance:
        approval = _send(client, token.functions.approve(ROUTER, args.amount), signer, USDT, "授权")
        verify_approval(approval, owner, args.amount)
        fees = approval.get("fee", 0)
        print(f"已授权 {format_amount(args.amount)} USDT。若兑换中止，请检查剩余授权。", flush=True)
        if token.functions.allowance(owner, ROUTER) != args.amount:
            raise SwapError("授权确认后额度发生变化或不匹配，已停止兑换，请先核对剩余授权。")

    # 等待授权期间价格可能变化，重新报价只能提高本次执行的最低到账量。
    latest = quote_amount(router, args.amount)
    minimum = max(minimum, minimum_output(latest, args.slippage_bps))
    if latest < minimum:
        raise SwapError("最新报价低于最低到账要求，未发送兑换交易。")
    print(f"最新报价 {format_amount(latest)} TRX，最低到账 {format_amount(minimum)} TRX")
    swap = router.functions.swapExactTokensForETH(args.amount, minimum, [USDT, WTRX], owner, int(time.time()) + 600)
    info = _send(client, swap, signer, ROUTER, "兑换")
    actual = verify_swap(info, owner, args.amount, minimum)
    fees += info.get("fee", 0)
    print(f"兑换成功，收到 {format_amount(actual)} TRX，合计资源费 {format_amount(fees)} TRX，"
          f"本次净变化 {format_amount(actual - fees)} TRX。")
    try:
        after_usdt, after_trx = _balances(client, token, owner)
    except Exception:
        print("兑换回执已核实，余额暂时无法刷新，请勿重复执行。", file=sys.stderr)
        return
    print(f"兑换后余额 {format_amount(after_usdt)} USDT、{format_amount(after_trx)} TRX")
    if after_usdt != usdt - args.amount or after_trx != trx + actual - fees:
        print("余额变化与本次交易不同，请检查其他收支和节点同步情况，请勿重复执行。", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    try:
        with closing(_client()) as client:
            _run(client, args)
    except Unconfirmed as error:
        print(f"{error}请先核对上方交易 ID 和剩余授权，切勿重复执行。", file=sys.stderr)
        return 3
    except SwapError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception:
        print("无法完成操作，请检查 Nile 节点和本地配置。如已显示交易 ID，请先核对链上结果。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
