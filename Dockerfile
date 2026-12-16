FROM node:24-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN npm install --global pnpm@10.33.4 && pnpm install --frozen-lockfile
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/public/drop.svg ./public/
COPY frontend/src ./src
# 容器不加载宿主机的 Bot 项目，首次打开和重置时选择独立账号。
RUN VITE_DEFAULT_ACCOUNT=standalone pnpm build

FROM python:3.14-slim AS backend
WORKDIR /srv/nile
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.13.1 \
    && uv sync --locked --no-dev --no-install-project --no-python-downloads --no-cache

FROM python:3.14-slim
ENV HOME=/home/nile \
    PATH="/srv/nile/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /srv/nile
RUN mkdir -p /home/nile/.config/heyue-testnet-faucet /srv/pem/nile
COPY --from=backend /srv/nile/.venv ./.venv
COPY --from=frontend /build/dist ./frontend/dist
COPY scripts/*.py ./scripts/
COPY LICENSE faucet.sh ./
USER 1000:1000
EXPOSE 2250
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from http.client import HTTPConnection; c = HTTPConnection('127.0.0.1', 2250, timeout=3); c.request('GET', '/api/state'); raise SystemExit(c.getresponse().status != 200)"]
CMD ["python", "-m", "uvicorn", "scripts.web:app", "--host", "0.0.0.0", "--port", "2250", "--workers", "1", "--no-proxy-headers", "--no-access-log"]
