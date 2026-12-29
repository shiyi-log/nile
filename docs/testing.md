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

Vitest 使用 happy-dom 和模拟接口覆盖网页表单、状态展示、领取与定时任务交互。另有一项 Node 环境测试在临时 Vue 组件中分别写入脚本和模板类型错误，验证 TypeScript 能检测到两处错误。

### 前端生产构建

```bash
cd frontend
pnpm build
```

构建会先运行 `pnpm typecheck`，再由 Vite 生成 `dist/`。构建产物由 FastAPI 同源提供，提交前应确认构建成功。

TypeScript 7.1 通过 `tsconfig.json` 的 `contentMappers` 检查 Vue 单文件组件。旧版 `vue-tsc` 依赖的 `typescript/lib/tsc` 入口已不可用。`tsc --runExternalCode --noEmit` 会执行项目配置的映射器，因此将预发布的 `@vue/content-mapper` 固定到精确版本。更新前审查映射器和锁文件，安装时使用 `pnpm install --frozen-lockfile --strict-peer-dependencies`。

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

## 持续集成与依赖更新

组织仓库的 `ci.yml` 在指向 `main` 的 PR 上检出 GitHub 合并候选，只读运行前端单测、类型检查、生产构建、Python 测试和两种视口的 Playwright 测试。修改 PR 后，核对最新提交的 `PR Agent - Review` 与对应候选的 `Nile CI`。分支落后时先更新再重跑。手动运行 CI 可复查主线。

CI 还会用 Dockerfile 中的 Node 和 Python 基础镜像构建生产镜像，在禁用外部网络且不挂载宿主机目录的容器内验证健康检查和网页入口文件。升级基础镜像时要同时核对原生依赖的 Linux wheel。镜像只用于测试，不推送或发布。

Dependabot 每周检查根目录的 uv、Docker 和 GitHub Actions，以及 `frontend/` 的 pnpm 依赖。安全更新由组织仓库的告警和自动安全更新设置单独控制。更新 PR 同样需要审查和 CI，不自动合并。

## 主线同步与恢复

1. 组织受保护的 `main` 更新后，`sync-main.yml` 串行核对组织与个人仓库身份、祖先关系和实际提交，最长等待 20 分钟。这个作业只有读取权限。
2. 专用 Mac 上的 `com.shiyi-work.nile-main-sync` 每 90 秒检查一次。服务使用经审查后独立安装的 `tools/sync_main.py`，不会从待同步分支加载程序。它检查待同步历史，在个人仓库用组织原始提交建立 `codex/sync-nile-<SHA>` 临时分支和同步 PR。检查须关联当前 PR 和提交。两端复查后只做非强制快进，确认合并记录后按原 SHA 清理临时分支。不要对同步 PR 点击合并或变基。
3. 同步 App 仅安装到个人 Nile Fork，授予内容、工作流和 PR 读写以及检查只读权限。签名仅在本机完成，私钥不得进入项目、Actions 或发布包。更新服务时先审查新版本，再在受信任的 Mac 上替换已安装副本。
4. 若 Mac 离线，登录并联网后会补查。可运行 `launchctl kickstart gui/$(id -u)/com.shiyi-work.nile-main-sync` 立即复查，再在组织 Actions 中手动运行 `Verify main mirror`。检查超时、仓库身份变化、出站材料存疑或个人分支领先、分叉时，先检查本机服务日志和同步 PR，确认原因后补跑，禁止强推或降低保护。

## 发布与 Release 镜像

合并不会发版。先通过版本 PR 更新 `pyproject.toml`、`uv.lock`、`frontend/package.json`、`README.md` 和 `CHANGELOG.md`。更新记录首个二级标题写版本标签，正文作为发布说明。稳定版采用 `vX.Y.Z`，预发布支持 `-alpha.N`、`-beta.N`、`-rc.N`。例如标签 `v1.2.3-beta.1` 对应前端 `1.2.3-beta.1` 和 Python `1.2.3b1`。

1. 确认两个仓库主线已对齐，两个仓库的不可变发布保持启用。进入[组织 Release 工作流](https://github.com/shiyi-work/nile/actions/workflows/release.yml)，在受保护的 `main` 选择 `publish`，填入标签及审查通过的完整 40 位主线提交 SHA。打标前主线变化会停止写入。若打标后主线已快进，从原运行重跑失败作业，仅当两端重新对齐且原提交仍是主线祖先时续发，补发旧版保留更新的稳定版为 Latest。
2. 工作流按标签串行运行，复用只读 CI 完成全套测试，生成含预构建网页和许可的安装包及 `SHA256SUMS`。PR 也演练打包，但不上传正式构建。只有组织发布作业具有内容写权限，单独检出原提交，按构建编号下载，校验源码和摘要后才创建标签和草稿。加入 `manifest.json` 后逐件下载校验，再正式发布。正式构建保留 30 天。
3. 发布后显式进入镜像验收。专用 Mac 上的 `com.shiyi-work.nile-release-sync` 每 3 分钟检查组织已发布的不可变版本，离线后自动补查。沿用个人 Fork 的 App，本机签名，仅申请该仓库的短时内容写权限。按组织原始标签对象创建引用，保留附注与签名。原样复制标题、说明、预发布状态和三个附件，校验后才发布个人版本。组织作业只读回查两端标签和所有文件的 SHA256，失败时在 Actions 报错。旧的可变版本保留原状。
4. 首选重跑失败作业。相同标签与 SHA 重新发起时，可复用同仓、同工作流、相同主线提交且测试完整通过的原构建。已有附件逐个比对，只补缺失项。发现同名标签或附件冲突、缺失原构建、主线分叉或权限异常时停止，检查原运行及草稿，禁止强推、覆盖或重新打包已发布版本。镜像失败保留组织发布。回归修复走新 PR 和新版本。

单独复核示例（在组织主线运行，允许主线领先历史标签）：

```bash
gh workflow run release.yml -R shiyi-work/nile --ref main -f operation=mirror \
  -f tag=v0.4.1 -f sha=2412339e80b3e0265cf470a4d95c7d6660927e92
```

若等待超时，在专用 Mac 检查 `~/Library/Application Support/shiyi-work/nile-main-sync/release.log`，排除网络、授权或内容冲突后执行 `launchctl kickstart gui/$(id -u)/com.shiyi-work.nile-release-sync`，再单独运行 `mirror`。它不会重新构建或写组织仓库。已验收的不可变版本按两端元数据和摘要跳过重复下载，工作流每次都对指定版本做完整核验。

Mac 服务使用经审查后从合并提交单独安装的 `tools/{sync_main,release_api,release_package,release,sync_release}.py`，位于上述服务目录的 `tools/` 下。入口为隔离 Python 的 `-IB` 模式和 `sync_release.py` 绝对路径，可追加一个标签强制复核。依赖同目录下现有的本机签名服务 `worker.get_token(contents_only=True)` 和撤销接口。仅在本机更新受控副本，禁止从待同步仓库执行代码或向 Actions 提供签名材料。
