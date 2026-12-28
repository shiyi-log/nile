# 测试与验证

本项目的测试默认使用模拟节点、模拟 Telegram 客户端和临时状态目录，不会登录 Telegram、发送领币指令、签名或广播链上交易。

## 一键运行

在项目根目录执行：

```bash
uv sync --locked
uv run --locked pytest -q

cd frontend
pnpm install --frozen-lockfile
pnpm test
pnpm build
```

后端测试与前端单元测试都必须通过，前端构建通过后，FastAPI 才能提供最新的 `frontend/dist` 页面。

## 测试层次

### 后端测试

```bash
uv run --locked pytest -q
```

测试覆盖命令行参数和启动脚本、Nile 只读节点、领取冷却、申请历史、定时任务、Telegram 账号、网页登录认证、网页 API 以及 USDT/TRX 兑换流程。测试使用 pytest 临时目录隔离本地配置，不需要钱包文件或外部账号。

### 前端测试

```bash
cd frontend
pnpm test
```

Vitest 覆盖网页表单、状态展示、领取与定时任务交互。测试使用 happy-dom 和模拟接口。

### 前端生产构建

```bash
cd frontend
pnpm build
```

构建会先运行 `vue-tsc --noEmit` 检查 TypeScript 类型，再由 Vite 生成 `dist/`。构建产物由 FastAPI 同源提供，提交前应确认构建成功。

### 浏览器端到端测试

首次运行需安装 Chromium：

```bash
cd frontend
pnpm exec playwright install chromium
pnpm test:e2e
```

端到端测试拦截业务接口并使用模拟响应，覆盖桌面和手机布局，不会实际请求水龙头或发送 Telegram 消息。

## 提交流程

代码和正式版本以 [shiyi-work/nile](https://github.com/shiyi-work/nile)（`upstream`）为准。[shiyi-log/nile](https://github.com/shiyi-log/nile)（`origin`）用于开发和镜像。

从最新的 `upstream/main` 创建 `codex/*` 功能分支。本地测试通过后，将功能分支推送到 `origin`，向 `shiyi-work/nile` 的 `main` 创建 Pull Request，并记录实际执行的测试命令及结果。

合并后，将个人仓库和本地的 `main` 快进到组织仓库的同一提交。若分支已分叉，停止同步并核查差异，禁止强推。发布时先在组织仓库发布，再同步原始标签和附件到个人仓库，逐文件核对 SHA256。

测试失败时先保留失败输出和复现命令，不要以跳过测试代替修复。涉及外部服务的手工验收必须单独记录，并与离线自动化测试结果区分。
