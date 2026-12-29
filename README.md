# Nile Faucet · TRON 测试网水龙头

通过本地网页或命令行，在 **Nile 和 Shasta** 上查询 TRX 和测试 USDT 余额、预览 Telegram 领取指令，或在确认后向开发者群申请测试币。两个入口共用本地冷却记录，支持单币余额阈值和双币申请。网页支持多条定时任务，每 25 小时循环领取，直到手动停止。

本项目是非官方客户端，仅支持测试网。**请只提供钱包公开地址，切勿输入钱包私钥或助记词。** 申请还需使用有群发言权限的 Telegram 个人账号。 测试币由群内水龙头发放，Telegram 发送成功和链上到账需要分别核对。

## 快速开始

在 macOS 或 Linux 上安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)。仓库通过 `.python-version` 选用 Python 3.14。命令行无需 Node.js。

```bash
git clone https://github.com/shiyi-work/nile.git
cd nile
uv sync --locked
# 用合成地址离线预览，未登录也能运行。请勿向示例地址转账。
./faucet.sh --network nile --asset both --address T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm
```

| 操作 | 所需配置 | 对外影响 |
| --- | --- | --- |
| [预览指令](#命令行) | 测试网公开地址 | 离线生成命令 |
| [查询余额](#命令行) | 公开地址和 `--check` | 将地址发给所选测试网节点 |
| [申请测试币](#申请测试币) | 已登录的 Telegram 个人账号、目标群发言权限和 `--claim` | 公开发送账号和收款地址 |
| [定时领取](#定时任务) | 在网页选择首次执行时间并确认 | 每 25 小时尝试在选定群组申请，直到手动停止 |
| [Nile 测试 USDT 换 TRX](#nile-测试-usdt-换-trx) | 报价只需金额，执行需本机加密钱包 | 默认只读报价，显式执行会签名并广播交易 |

其他项目可参考[命令行、HTTP 接口和链上验收说明](docs/testnet-integration.md)。完整的自动化测试命令见[测试与验证](docs/testing.md)。独立使用水龙头无需额外的 Bot 项目或本地钱包文件。

## Nile 测试 USDT 换 TRX

在项目根目录运行以下命令，查询 2,000 测试 USDT 通过 SunSwap V2 可换得多少 TRX。命令只访问 Nile 节点，不读取本地钱包，也不发送交易。

```bash
uv run --locked --group swap python -IB examples/nile_swap.py --amount 2000
```

加上 `--wallet 002` 可按编号查看余额和授权额度。实际兑换时，原生 TRX 返回付款钱包。签名仅由本机独立脚本完成，水龙头网页和 Docker 容器不接触签名材料。详见[钱包准备、执行参数与回执核对](docs/testnet-integration.md#在-nile-兑换测试-usdt)。

## 本机 Docker 部署

在项目根目录使用 Docker Compose，镜像构建时会安装 Python 依赖并编译网页。宿主机无需安装 uv、Node.js 或 pnpm。容器默认使用水龙头独立账号，未接入相邻的 Bot 项目。

启动前先停止原有的网页进程，确认没有正在进行的登录或领取。容器会读写当前用户的 `~/.config/heyue-testnet-faucet`，包括独立账号、冷却与预约。**启动时会检查已确认的预约**。每个状态目录只运行一个实例。

```bash
# 使用当前用户的身份读写已有状态，首次使用时创建私有目录。
(umask 077 && mkdir -p "$HOME/.config/heyue-testnet-faucet")
export NILE_UID="$(id -u)" NILE_GID="$(id -g)"
docker compose config --quiet
docker compose up -d --build --wait web
docker compose ps
```

打开 [本机网页](http://127.0.0.1:2250/)。端口仅发布至宿主机回环地址，容器按 `unless-stopped` 策略重启。用 `docker compose stop web` 停止服务，`docker compose start web` 恢复运行。切回宿主机的 `./web.sh` 前先停止容器。

- 可以把 `NILE_UID` 和 `NILE_GID` 的实际数字写入项目根目录的 `.env`，此后无需每次导出。该文件不会提交或打进镜像。
- 默认可手动输入公开地址。要复用已有的 `../pem/nile/addresses.txt`，在启动前于 `.env` 加入 `COMPOSE_FILE=compose.yaml:compose.address-book.yaml`。仅挂载这一份只读文件，钱包目录保持隔离。
- 本机专用的代理、网络等设置可写到未跟踪的 `compose.local.yaml`，将其追加到 `COMPOSE_FILE` 中，用冒号分隔。更改配置后运行 `docker compose up -d --wait web`。
- macOS 与容器间的文件锁可能彼此独立。Docker 运行期间请将登录、领取及预约操作统一放在容器内，避免和宿主机脚本同时写入。命令行可用 `docker compose exec web ./faucet.sh` 并附上网络、地址、币种等参数。例如离线预览可执行 `docker compose exec web ./faucet.sh --network nile --asset both --address T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm`。

## AWS 云服务器部署

`compose.production.yaml` 适用于单管理员使用的公网入口。它把网页容器放在 Docker 专用网络，由 Caddy 提供 HTTPS，由应用校验管理员密码和会话。生产环境只运行一个 `web` 实例，管理员会话、预约任务和 Telegram 登录流程都依赖单进程状态。

上线前准备以下条件。

- 准备一台已安装 Docker Compose v2 的 AWS EC2，并将域名的 A 或 AAAA 记录指向它。
- 安全组只开放 80、443 和受限的 SSH 来源。应用端口 2250 不应开放。
- 使用全新的 `$HOME/.config/heyue-testnet-faucet`，不要把个人电脑上的 Telegram 会话、预约或历史目录复制到线上。
- 在可信设备上生成 Caddy bcrypt 密码哈希。只把哈希写入服务器配置，不要把明文密码提交到仓库。

在服务器项目目录创建未跟踪的 `.env.production`，内容可参考下面的字段。`NILE_PUBLIC_ORIGINS` 必须包含完整的 HTTPS Origin，不能填路径或末尾斜杠。

```dotenv
NILE_UID=1000
NILE_GID=1000
NILE_DOMAIN=faucet.example.com
NILE_ALLOWED_HOSTS=faucet.example.com
NILE_PUBLIC_ORIGINS=https://faucet.example.com
# 粘贴完整哈希，保留单引号和原始美元符号。
NILE_ADMIN_PASSWORD_HASH='替换为完整的 bcrypt 哈希'
```

可在可信设备执行 `docker run --rm -it caddy:2.10-alpine caddy hash-password --algorithm bcrypt` 生成哈希。环境文件权限设为 `600`，仅传给网页应用。确认域名解析和安全组生效后，在服务器执行以下命令。

```bash
(umask 077 && mkdir -p "$HOME/.config/heyue-testnet-faucet")
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml config --quiet
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml up -d --build --wait
docker compose --env-file .env.production -f compose.yaml -f compose.production.yaml ps
```

Caddy 会自动申请和续期域名证书，并把 HTTP 重定向到 HTTPS。访问 `https://faucet.example.com/login`，使用用户名 `nile_admin` 和生成哈希时对应的密码登录。旧版用户升级后请改用新用户名，原密码保持不变。会话保存在服务端内存，有效期 8 小时，重启网页服务后需重新登录。侧栏「退出登录」会吊销本次登录会话。管理员退出不会删除 Telegram 登录、修改预约或清除申请历史。来自同一来源的连续失败尝试每分钟最多 5 次。

从旧版 Basic Auth 升级时，先把原 bcrypt 哈希交给新版 `web`，验证未登录请求业务接口返回 401、管理员可以登录，再移除 Caddy 对本站的 `basic_auth`。回退到旧应用前先恢复 Caddy 认证，避免出现无保护时段。仅本机使用的默认配置继续免登录。

公网可匿名读取会话状态。业务接口和公网健康检查需登录，容器的回环存活检查保持可用。下列第一条命令查看登录状态，第二条应返回 401。

```bash
curl --fail https://faucet.example.com/api/auth/session
curl --silent --output /dev/null --write-out '%{http_code}\n' https://faucet.example.com/api/state
```

升级前先执行 `docker image tag nile-faucet:local nile-faucet:before-upgrade` 保留当前回退镜像，再停止 `web`，归档 `$HOME/.config/heyue-testnet-faucet`，并确认归档可读。升级失败、版本不符、健康检查失败或关键业务路径异常时，停止继续切换，把 `nile-faucet:before-upgrade` 恢复为 `nile-faucet:local`，再按同一入口验证。当前版本没有数据库迁移，仍需保护预约、冷却和历史文件的一致性。

生产环境不要使用 `compose.local.yaml`、宿主机代理配置或本机 `.env`。没有域名、TLS 证书、目标实例或 SSH 访问条件时，只能完成本地构建和配置检查，不能把服务标记为已上线。

## 独立网页

在项目根目录运行以下命令，然后打开 [Nile Faucet](http://127.0.0.1:2250/)。首次运行需要 uv。从[组织仓库的 v0.4.1 发布页](https://github.com/shiyi-work/nile/releases/tag/v0.4.1)或 [v0.4.1 镜像](https://github.com/shiyi-log/nile/releases/tag/v0.4.1) 下载的 `nile-v0.4.1.tar.gz` 已包含预构建网页。

从 Git 或 GitHub 自动生成的源码包安装时，还需要 Node.js 和 pnpm。推荐使用 Node.js 24 或 26，搭配项目指定的 pnpm 10.33.4。如果使用 Node.js 22，请升级到 22.12 或更高的 22.x 版本。启动脚本会在缺少构建产物时安装前端依赖并构建页面，随后以单进程启动本地服务。使用 Git 从旧版本更新时，请先在 `frontend/` 下执行 `pnpm install --frozen-lockfile && pnpm build`，避免沿用旧页面。按 Ctrl+C 可停止服务。

```bash
./web.sh
```

网页与接口只监听 `127.0.0.1:2250`。服务没有设置网页登录，请只在个人电脑上使用，不要转发到公网或局域网。若已安装 macOS LocalPortManager，请先登记本目录和 2250 端口，把项目编号单独写入根目录的 `.portctl-project`。其他环境直接运行即可。

- **水龙头**可选择独立 Telegram 账号或 Bot 账号、网络、群组和币种。每个独立账号绑定固定公开地址，切换账号会同步切换地址和冷却时间。查询余额会把公开地址发送给所选测试网节点。
- **Telegram 账号**可添加多个独立个人账号，分别设置备注和固定领币地址。新账号须手动选址，未绑定账号不能领取。重登保留绑定；改绑需确认且不能清除冷却。
- **领取群组**可切换至中文 1 群或中文 2 群。点「打开群组」可在 Telegram 中查看所选群，用发送账号手动加入。切换群组不会重置冷却，也不会改变已有预约或历史记录中的群组。重置表单后恢复英文群。
- **地址簿**从 `../pem/nile/addresses.txt` 读取公开地址，每行一个，按文件顺序编号。可以按编号或地址搜索。无清单时可手动输入地址。请勿粘贴私钥或助记词。
- **申请测试币**会先检查本地账号配置。请核对弹窗里的网络、账号、群组和指令。点击「确认发送」会立即调用领取脚本。发送后会公开个人账号与接收地址。群权限和实际额度由 Telegram 与水龙头决定。页面显示的「可申请」只代表本地冷却已结束。
- **[操作记录](http://127.0.0.1:2250/#history)** 展示已结束的定时任务和最近 50 次申请。网页、命令行 `--claim` 和实际执行的定时任务共用 `~/.config/heyue-testnet-faucet/claim-history/`。每次双币申请占一条，预览、查余额、登录、取消或已过期未执行的预约不会产生申请记录。

### 本机申请历史

- 历史按申请时间倒序显示，打开新标签页和重建容器后仍可读取。保留来源、公开参数和经过筛选的结果。旧网页的会话记录及未能保存的请求只在原标签页显示。仅有旧冷却记录无法还原申请过程。
- 已根据链上交易核实的历史补录会显示来源、到账金额、区块时间和交易哈希。普通申请显示发送情况和余额观察结果，余额变化不能单独证明到账来源。
- 清空前请核对弹窗中的条数。清空只删除打开确认框时展示的记录，影响共用同一目录的所有客户端，不改变已有的预约和冷却。若申请后未看到结果，先刷新记录并核实群回复和余额，避免重复提交。

### 定时任务

从首页或侧栏进入[定时任务](http://127.0.0.1:2250/#schedule)。每条任务独立选择账号、网络、群组、固定地址、币种和条件。按浏览器时区填写首次执行时间，点击「添加定时任务」，核对发送账号、指令和循环频率后点击「确认预约」。可以继续添加其他任务。账号、网络和币种重叠且计划时刻相同的任务不能重复添加。

- 首次时间决定后续每一轮。今天 09:00 首次执行，下一轮是明天 10:00（同一时区且没有夏令时切换）。每轮间隔固定为 90,000 秒。双币分别申请 TRX 与 USDT。
- 如果仍在冷却，点「使用最早时间」或首页「冷却后自动领取」即可选择冷却结束后 1 分钟。双币按较晚的冷却时间计算。两个入口创建的都是循环任务。
- 在「定时任务」中查看所有活动任务、下次时间和上轮结果。点对应任务的「停止任务」并确认，只停止这一条。已经开始的申请会完成，之后不再执行。清空申请记录、退出管理员账号或关闭浏览器都不会停止任务。已停止的循环任务保留最近 50 条，活动任务和升级前的旧预约全部保留。
- 网页服务需持续运行并联网。服务约每 5 秒检查一次，按计划时间串行处理。错过超过 4 小时的轮次会跳过。每轮重新核对账号、绑定地址和冷却。发生禁言、失败或中断时不重试该轮，后续仍按计划执行。若结果未确认，请核对群回复及余额，必要时手动停止。
- 新任务保存于 `~/.config/heyue-testnet-faucet/scheduled-jobs.json`，升级前已确认的 `scheduled-claim.json` 仍按原计划执行后结束，不会自动转为循环。升级时请备份整个状态目录。回退旧版本会暂停新循环，恢复新版前应核对任务和冷却，避免在其他实例重复启动。

### 账号登录与 API 设置

首次使用可从 [Telegram 开发者平台](https://my.telegram.org/apps) 获取自己的 API ID 和 API Hash。侧栏的「API 设置」管理水龙头配置，「Telegram 账号」页面添加及管理多个独立个人账号。已接入相邻 Bot 项目的用户仍可在水龙头设置中选择 Bot 记录。

1. 在「API 设置」填写自己的 Telegram API ID 和 API Hash，点「保存设置」。页面仅显示已保存 ID 的掩码。更新后的配置用于下次网页登录，当前登录保持不变。
2. 在「Telegram 账号」页面点击「添加账号」，输入带国家码的手机号、备注并手动选择固定地址，然后获取验证码。在五分钟内完成验证码及可能需要的两步验证。新账号不会覆盖原有账号。旧版单账号会作为账号 #1 继续使用。
3. 登录成功后在账号列表选择「使用此账号」，水龙头会切换到该账号及其固定地址。为已有账号换会话时点击「重新登录」，并使用原 Telegram 身份验证。

API 设置及独立账号均加密保存在 `~/.config/heyue-testnet-faucet/`。账号列表不返回身份标识、手机号、API Hash 或会话。请保护整个目录。验证过程中关闭弹窗可取消本次登录。

每个 Telegram 账号在 Nile 和 Shasta 的 TRX、USDT 冷却分别计算。重登、修改备注或收款地址不会清除冷却。绑定有待执行预约的账号时禁止改绑。多个账号可手动绑定同一公开地址，但系统不会自动轮换或批量发送。申请前请确认侧栏及确认弹窗中的账号和地址。

### 识别发言限制

「指令预览」按 TRX 领取、USDT 领取标出单条指令。双币领取需要两条消息，分别复制时只会复制命令与地址。若发送时遇到 Telegram 明确拒绝，停止后续发送并撤销被拒指令的本地冷却。已发送的另一币种仍按原规则处理。

申请前请给个人账号设置公开用户名（`@username`），只填写昵称无法通过本机发送检查。若看到 Group Help 提示 “please set up a username” 和 “Action: Muted”，请在 Telegram 设置里添加用户名，然后从申请结果或操作记录返回当时的群组，在发给自己的提示下点击「Done」并确认权限已恢复。

独立账号和本机 Bot 账号都在确认发送后、每条指令发出前检查[用户名](https://core.telegram.org/constructor/username)和 Telegram 返回的[本人群权限](https://core.telegram.org/constructor/channel)。检查接受已启用的备用用户名，忽略已过期的禁言、仅限媒体的限制和全群默认权限。脚本不会修改用户名、点击验证按钮或读取群聊记录。它无法预知管理员在发出消息后才采取的动作。

Group Help 的禁言提示和 TronFAQ 的发放回复可能同时出现。即使原消息被删除，已发送的申请仍可能到账。请先「查询余额」，不要仅凭群消息判断成功或重复申请。

| 发送前检查或发送阶段返回值 | 页面提示 |
| --- | --- |
| `username_required` | 需要设置 Telegram 用户名，本条未发送 |
| `group_muted` | 当前群组发言受限，本条未发送，可打开目标群组核对管理员提示 |
| `USER_BANNED_IN_CHANNEL` | 账号公开群发言受限，可在 Telegram 中查看账号限制详情 |
| `CHAT_RESTRICTED` | 账号在当前群组发言受限 |
| `CHAT_SEND_PLAIN_FORBIDDEN` | 当前群组不允许发送文字消息 |
| `CHAT_WRITE_FORBIDDEN` 或旧版 Bot 的 `write_denied` | 普通拒发，无法仅凭该结果判断是否为账号限制 |

参见 [Telegram 发送消息接口](https://core.telegram.org/method/messages.sendMessage)和 [Telegram Desktop 的提示映射](https://github.com/telegramdesktop/tdesktop/blob/dev/Telegram/SourceFiles/apiwrap.cpp#L576-L587)。出现公开群发言限制时，可在结果或操作记录中点击「查看限制详情」打开 Telegram 的 [@SpamBot](https://t.me/SpamBot)。本地预检无法核实群发言权限，出现限制后不会自动重发。使用 Bot 项目时，需要该项目的领币命令返回细分的原因。

### 开发和验证

前端源码在 `frontend/src`，使用 Vue 3、TypeScript 和 Vite。修改前端后需重新构建并刷新页面。FastAPI 从 `frontend/dist` 提供静态资源及同源接口，无需另开前端端口。

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm test
pnpm build
# 浏览器测试使用上一步构建的页面和模拟接口，首次使用时安装 Chromium。
pnpm exec playwright install chromium
pnpm test:e2e
```

浏览器测试会拦截所有业务接口，使用模拟地址和节点响应，覆盖桌面与手机布局，不会实际领币。

## 命令行

通过 `./faucet.sh` 启动 `scripts/testnet_faucet.py`，脚本单次执行后退出，默认只预览。

在项目根目录运行。将下面的占位符替换为自己的测试网公开地址。查询会把地址发送给所选测试网节点，无需登录 Telegram。

```bash
ADDR='<你的测试网公开地址>'
./faucet.sh --network nile --address "$ADDR" --asset both
./faucet.sh --network nile --address "$ADDR" --asset both --check
```

命令行独立账号通过 `--account-id ID` 选择；省略时使用 #1。CLI 添加账号时用 `./faucet.sh --login --address "$ADDR"` 提供固定地址。登录 #2 这样的已有账号时用 `./faucet.sh --login --account-id 2`，并通过原 Telegram 身份验证。原有 CLI #1 登录沿用相邻地址簿的 001 号作为迁移绑定。账号切换和冷却不自动轮换。

无参数调用 `./faucet.sh` 需要自行准备 `../pem/nile/address.txt`，文件中只放一条公开地址，脚本以该地址离线预览双币申请。传入参数后不会读取该文件。也可以用 `.venv/bin/python -m scripts.testnet_faucet` 传入相同参数。

## 使用个人账号

**独立登录**可在交互式终端添加 Telegram 账号。新账号用 `./faucet.sh --login --address "$ADDR"`，按提示登录并将该地址作为固定领币地址。已有账号用 `./faucet.sh --login --account-id 2` 重新登录同一 Telegram 身份，绑定和冷却会保留。独立账号申请或预检时传 `--account-id 2`；省略时默认 #1。账号不能自动轮换，申请前请核对账号与固定地址。请保护好本地配置目录，密钥和加密的会话文件都放在其中。

**可选的 Bot 集成**使用相邻 `../bot` 项目的个人账号记录编号。下例中的 `1` 是示例编号。预检只检查本地记录和配置，不连接 Telegram，也不能确认群发言权限。

```bash
./faucet.sh --bot-account 1 --network nile --address "$ADDR" --asset both
```

该模式需要 `../bot/.venv/bin/python`、Bot 的 `request_testnet_tokens` 管理命令和 Bot 自己的 `ENABLE_TELEGRAM_ACCOUNT_NETWORK=1` 配置。账号和会话由 Bot 项目管理，无需复制到本目录。

## 申请测试币

网页和命令行使用相同的 [TRON 官方开发者群列表](https://cn.developers.tron.network/docs/online-technical-support)。预览与实际申请使用相同的 `--group` 选项。

| 命令行选项 | Telegram 群组 |
| --- | --- |
| `--group en`（默认） | [TRON 英文开发者群](https://t.me/TronOfficialDevelopersGroupEn) |
| `--group zh1` | [TRON 中文开发者 1 群](https://t.me/+C2AxlIxQr5Q0ZjRl) |
| `--group zh2` | [TRON 中文开发者 2 群](https://t.me/+ki9p_5GV2dUwYWQ9) |

**只有加上 `--claim` 才会尝试发送。** 发送后，所选群成员可以看到个人账号和测试地址。请先确认账号已入群、可以发言，并核实地址用途。地址校验无法区分主网和测试网。发送前通过 [Telegram 邀请检查](https://core.telegram.org/method/messages.checkChatInvite)核对中文群成员身份。未加入、邀请无效或已过期时停止，不会自动加群、换群、签名或广播交易。使用 Bot 账号申请中文群时，Bot 项目的领币命令也需支持 `--group`。

```bash
# 用独立账号向英文群申请，先离线预览。
./faucet.sh --network nile --address "$ADDR" --asset both --group en
# 确认后单独执行下行，会公开发送两条申请指令。
./faucet.sh --network nile --address "$ADDR" --asset both --group en --claim
```

- 单币使用 `--asset trx` 或 `--asset usdt`，默认 TRX。加上 `--below 100` 可在该币余额低于 100 时才申请。
- `--asset both` 会先查询两种余额，再按 TRX、USDT 顺序向同一地址分别申请。遇到拒发、限流或发送结果不明时停止后续发送。双币模式不能指定 `--below`。
- 依据 [TRON 官方文档中的 TronFAQBot 规则](https://developers.tron.network/docs/getting-testnet-tokens-on-tron)，每个网络中的各币种分开计额。本机按 Telegram 账号、网络和币种记录 24 小时冷却。同一 Telegram 账号的冷却跨地址及登录入口共享；多个 Telegram 账号各自维护独立冷却。手动在群内申请的记录不会自动同步。明确拒发时撤销该次冷却，结果不明时保留含网络超时余量的冷却，限流遵守 Telegram 返回的等待时间。
- 两种登录方式共用 `~/.config/heyue-testnet-faucet/` 目录中的锁和冷却记录。账号标识以摘要保存。旧版记录缺少账号信息，在到期前继续按原范围生效。Bot 项目需支持 `--cooldown-key` 和 `--expected-account-key`，无法核对账号时不发送。
- 收到消息编号后，脚本在约 90 秒内观察余额变化。余额增加无法证明来源。返回 `3` 时请查看群回复或用 `--check` 复查，避免重复发送。

退出码 `0` 表示操作完成或按条件跳过，`1` 表示运行失败或明确拒发，`2` 表示参数错误，`3` 表示发送结果或余额增加未确认。

## 离线测试

```bash
uv run --locked pytest -q
```

测试使用模拟节点和 Telegram 客户端，在临时目录中验证登录、冷却和双币流程，无需外部账号或钱包文件。

## 许可证

源码采用 [MIT 许可证](LICENSE)。TRON、Tether 和 Telegram 等商标及标识归各自权利人所有。
