#!/bin/sh
# 无参数时只预览首地址。其他操作须明确提供参数，避免误发。
set -eu
umask 077
app=$(CDPATH='' cd -P "$(dirname "$0")" && pwd)
if [ ! -x "$app/.venv/bin/python" ]; then
    printf '缺少本地环境，请在 %s 执行 uv sync --locked\n' "$app" >&2
    exit 1
fi
if [ "$#" -eq 0 ]; then
    address_file="$app/../pem/nile/address.txt"
    if [ ! -r "$address_file" ]; then
        printf '未找到 001 号公开地址，请用 --network、--address 和 --asset 指定预览参数。\n' >&2
        exit 1
    fi
    set -- --network nile --asset both --address "$(cat "$address_file")"
fi
exec "$app/.venv/bin/python" -IB "$app/scripts/testnet_faucet.py" "$@"
