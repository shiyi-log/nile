#!/bin/sh
# 保持前端页面和本地接口同源，只绑定回环地址。
set -eu
umask 077
cd -P "$(dirname "$0")"
if [ ! -f frontend/dist/index.html ]; then
    (cd frontend && pnpm install --frozen-lockfile && pnpm build)
fi
uv sync --locked
set -- .venv/bin/python -m uvicorn scripts.web:app --host 127.0.0.1 --port 2250 --no-proxy-headers --no-access-log --workers 1
manager="$HOME/Library/Application Support/LocalPortManager/installation/current/portctl.py"
if [ -f "$manager" ]; then
    # 每台电脑的项目编号不同，单独保存在未跟踪的本地文件中。
    if [ ! -s .portctl-project ]; then
        printf '%s\n' '请先在 LocalPortManager 登记本目录和端口 2250，将项目编号写入 .portctl-project。' >&2
        exit 1
    fi
    exec python3 "$manager" run --project "$(cat .portctl-project)" --ports 2250 -- "$@"
fi
exec "$@"
