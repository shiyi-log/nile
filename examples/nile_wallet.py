"""按编号读取一个 Nile 公开地址，按需离线核对加密钱包。"""

import argparse
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
WALLETS = ROOT.parent / "pem" / "nile"
if not __package__:
    sys.path.insert(0, str(ROOT))

from scripts.tron_readonly import tron_address_to_hex


def public_address(number: int) -> str:
    book = json.loads((WALLETS / "addresses.json").read_text(encoding="utf-8"))
    addresses = book["addresses"]
    if book["network"] != "nile" or not isinstance(addresses, list) or book["count"] != len(addresses):
        raise ValueError
    if not 1 <= number <= min(100, len(addresses)):
        raise ValueError
    address = addresses[number - 1]
    tron_address_to_hex(address)
    return address


def load_encrypted_key(number: int, pass_file: Path):
    """只在当前进程内解密指定编号的钱包，调用方还需核对公钥地址。"""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    if not 1 <= number <= 100:
        raise ValueError
    pem = WALLETS / ("wallet.pem" if number == 1 else f"wallets/{number:03d}.pem")
    encrypted = pem.read_bytes()
    if not encrypted.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
        raise ValueError
    password = pass_file.read_bytes().rstrip(b"\r\n")
    if not password:
        raise ValueError
    key = load_pem_private_key(encrypted, password=password)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256K1):
        raise ValueError
    return key


def verify_wallet(number: int, address: str, pass_file: Path) -> None:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    # 部分 Python 链接的 OpenSSL 不提供 Keccak，不能用 SHA3-256 替代。
    try:
        digest = hashlib.new("keccak-256")
    except ValueError:
        raise SystemExit("当前 Python 不支持 Keccak-256，请换用支持该算法的环境。") from None

    key = load_encrypted_key(number, pass_file)

    # 去掉未压缩公钥的 04 前缀，仅对 X、Y 坐标计算哈希。
    public = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    digest.update(public[1:])
    if "41" + digest.digest()[-20:].hex() != tron_address_to_hex(address):
        raise ValueError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("number", help="钱包编号 001 至 100")
    parser.add_argument("--verify-with", type=Path, metavar="PASS_FILE", help="使用指定的口令文件离线核对公钥")
    args = parser.parse_args()
    if not (args.number.isascii() and args.number.isdecimal() and len(args.number) <= 3):
        parser.error("钱包编号应为 001 至 100")
    number = int(args.number)
    if not 1 <= number <= 100:
        parser.error("钱包编号应为 001 至 100")
    try:
        address = public_address(number)
    except (OSError, ValueError, TypeError, KeyError):
        sys.exit("无法读取指定的 Nile 公开地址，请核对地址清单和编号。")
    if args.verify_with is None:
        print(address)
        return 0

    # 不输出原始异常、口令、私钥或可供复制的解密结果。
    from cryptography.exceptions import UnsupportedAlgorithm

    try:
        verify_wallet(number, address, args.verify_with)
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
        sys.exit("离线核对失败，请检查编号、钱包、口令文件和地址清单。")
    print(f"Nile 钱包 {number:03d} 解密成功，公钥与登记地址匹配。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
