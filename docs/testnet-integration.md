# 在其他项目中使用 Nile 测试钱包和测试币

本文以项目克隆到 `$HOME/Documents/nile` 为例，请按实际安装位置修改路径。仓库不提供钱包、地址簿、口令或 Telegram 账号。**选地址、查余额、申请 TRX 和 USDT 都无需解密钱包。** 收款只需公开地址。转出测试币或提交合约交易时，由业务项目的签名端解密付款钱包。水龙头本身不签名、不广播交易。

| 想做的事 | 使用哪个入口 | 对外影响 |
| --- | --- | --- |
| 选钱包、预览指令 | [按编号预览](#按编号预览) | 仅本机读取 |
| 检查余额、申请测试币 | [查余额和申请](#查余额和申请) | 查询会把地址发给节点，申请还会在群里公开账号和地址 |
| 把结果交给程序处理 | [程序接入](#程序接入) | 可调用命令行，也可在本机使用 JSON 接口 |
| 核对密钥和地址是否匹配 | [离线核对钱包](#离线核对钱包) | 仅在本机内存中核对，不发起交易 |
| 用测试 USDT 换 TRX | [在 Nile 兑换测试 USDT](#在-nile-兑换测试-usdt) | 默认联网查报价，执行时由本机脚本签名并广播 |
| 测试充值、转账、合约 | [使用测试币](#使用测试币) | 由业务项目单独签名、广播和核对交易 |

## 按编号预览

如果已经有测试地址，直接设置 `FAUCET="$HOME/Documents/nile/faucet.sh"` 和 `ADDR` 即可跳到[查余额和申请](#查余额和申请)。需要按编号选地址时，先准备下文的 `addresses.json`。下例选用 **002**，只预览两条群指令，不联网、不读口令。首次使用若缺少 `.venv`，在 macOS 或 Linux 上用 uv 执行 `(cd "$HOME/Documents/nile" && uv sync --locked)`。本机项目使用 Python 3.14。

```bash
NILE_DIR="$HOME/Documents/nile"
FAUCET="$NILE_DIR/faucet.sh"
PY="$NILE_DIR/.venv/bin/python"
WALLET_NO=002
ADDR="$("$PY" -IB "$NILE_DIR/examples/nile_wallet.py" "$WALLET_NO")" &&
  "$FAUCET" --network nile --address "$ADDR" --asset both
```

正常会看到 `!nile <公开地址>` 和 `!nile_usdt <公开地址>`。后文命令沿用这些变量。也可直接给 `ADDR` 赋值为调用方自己的测试网公开地址。跨项目始终显式传网络、地址和币种，避免无参数启动时误用 001 的预览。只执行命令行无需启动网页。

### 钱包位置和编号

示例程序从项目相邻的 `../pem/nile/` 读取用户自行准备的文件。下表路径相对于**钱包目录**。调用方通常只需读取一份公开清单，或直接接收选定的公开地址。

| 文件 | 用法 |
| --- | --- |
| `addresses.txt` | 网页可选地址簿，每行一个公开地址，无标题。第 1 行为 001，第 2 行为 002，以此类推。不要排序、去重或跳过空行后重新编号 |
| `addresses.json` | `network` 为 `nile`，`count` 与 `addresses` 字符串数组长度一致，示例程序支持前 100 项。编号 `n` 对应 `addresses[n-1]`，例如 002 取 `addresses[1]` |
| `address.txt` | 仅包含 001，兼容旧入口 |
| `wallet.pem` | 001 的加密钱包。没有 `wallets/001.pem` |
| `wallets/002.pem` 至 `wallets/100.pem` | 其余加密钱包，文件名为三位十进制编号 |

[示例程序](../examples/nile_wallet.py)默认仅从 `addresses.json` 读取一个地址并校验 Base58Check。只需要文本时也可用 `sed -n '2p' "$HOME/Documents/pem/nile/addresses.txt"` 取 002。地址格式无法区分主网和测试网。清单里的编号也不代表已激活、有余额或被某个项目独占。

## 查余额和申请

**先查询。** 如果余额满足本次测试，直接使用已有测试币。以下命令只访问所选网络的节点，无需 Telegram 账号。

```bash
"$FAUCET" --network nile --address "$ADDR" --asset both --check
```

**再选发送账号。** 单 Telegram 账号时，钱包编号决定收款地址，账号决定谁在群里发消息。多独立账号模式下，每个账号必须绑定固定收款地址，网页选择账号时会同步切换地址；后端在预检、预约和发送前都会验证绑定。

- 复用本机 `$HOME/Documents/bot` 时，`--bot-account 1` 指 Bot 后台个人账号记录 1。需要该项目自己的虚拟环境、`request_testnet_tokens` 命令及联网配置 `ENABLE_TELEGRAM_ACCOUNT_NETWORK=1`。下方预检只检查本地记录，不能证明能在群里发言。
- 可从网页的「Telegram 账号」页面添加多个独立账号，分别绑定公开地址。命令行新增账号用 `"$FAUCET" --login --address "$ADDR"`，登录后绑定该地址；以 `--login --account-id ID` 重新登录指定账号时必须使用原 Telegram 身份。使用 `--account-id ID` 做预检或申请，省略时默认为 #1。重新登录、改绑地址都不重置该身份的冷却。独立会话与冷却保存在 `~/.config/heyue-testnet-faucet/`。

```bash
# 示例用个人账号记录 1，为钱包 002 预检单币申请，不发送。
ACCOUNT_ID=1
"$FAUCET" --network nile --address "$ADDR" --bot-account "$ACCOUNT_ID" --asset trx --below 100
```

**选择领取群组。** 默认 `--group en` 发往英文开发者群。中文 1 群用 `--group zh1`，中文 2 群用 `--group zh2`。可从[群组列表](../README.md#申请测试币)手动加入。预览与申请应传相同的选项。使用 Bot 个人账号时，中文群要求相邻 Bot 的领币命令支持 `--group`。

**确认后才发送。** 账号需有公开用户名，已加入所选群组并可发言。核对网络、公开地址、账号、群组、币种和公开范围。下面这条命令会在余额严格低于 100 TRX 且允许申请时尝试向英文群公开发送一次。实际发放量取决于[水龙头规则](https://developers.tron.network/docs/getting-testnet-tokens-on-tron)。

```bash
"$FAUCET" --network nile --address "$ADDR" --bot-account "$ACCOUNT_ID" --asset trx --below 100 --claim
```

- `--below 100` 是申请条件，不能指定发放 100 或补足到 100。阈值必须为正数，最多 6 位小数。查余额时去掉阈值。
- 只需 USDT 可改用 `--asset usdt --below 10`。两种都缺时可改用 `--asset both` 并去掉 `--below`。双币先读取两项余额，再按 TRX、USDT 顺序逐条发送。冷却中的币种会跳过，拒发、限流或发送结果不明时停止后续发送。
- 同一系统用户下，按实际 Telegram 账号、网络和币种计算 24 小时本地冷却。更换群组、收款地址或同一账号的登录入口不会重置。旧版共享记录和 Telegram 限流也可能延长等待。不要清除记录或循环换号重试。
- 收到发送回执后，脚本用约 90 秒观察余额变化。两种币共用观察窗口，整个命令还包括前置查询和发送。退出后可按上面的 `--check` 命令复查。

### 怎么判断结果

| CLI 退出码 | 含义 | 调用方处理 |
| --- | --- | --- |
| `0` | 预览、查询完成，或申请后观察到增加、因阈值或冷却跳过 | 分币种核对余额是否够用，不能据此标记已到账 |
| `1` | 配置或节点异常、锁冲突、拒发、限流等 | 查看提示，双币可能已发出第一条。限流时遵守等待时间 |
| `2` | 参数错误 | 修正网络、地址、币种、阈值等参数 |
| `3` | 发送结果或余额增加未确认 | 保留冷却，先复查余额和群回复，禁止自动重发 |

超时、进程中断、网页断开也按**结果未确认**处理。节点读取失败要记录为未知，不能用零余额代替。余额增加可能来自其他转入。需要确认某笔充值时，应核对链上交易。

## 程序接入

### 通过子进程调用

以下 Python 示例可放在其他项目中，默认离线预览。查询时给 `run_faucet` 传入 `check_balance=True`。使用参数数组直接执行，避免拼接 shell 命令。CLI 输出是中文文本，需要结构化金额时参见下节。

```python
from pathlib import Path
import subprocess

root = Path.home() / "Documents/nile"


def run_faucet(number: int, *, check_balance: bool = False):
    address = subprocess.run(
        [root / ".venv/bin/python", "-IB", root / "examples/nile_wallet.py", str(number)],
        check=True, capture_output=True, text=True, timeout=10,
    ).stdout.strip()
    args = [root / "faucet.sh", "--network", "nile", "--address", address, "--asset", "both"]
    if check_balance:
        args.append("--check")
    return subprocess.run(args, capture_output=True, text=True, timeout=45, check=False)


result = run_faucet(2)
print(result.returncode, result.stdout, result.stderr)
```

接入发送时，把 `--claim` 放在单独的、已获授权的业务操作中，按上表处理返回码和 `subprocess.TimeoutExpired`。不要复用查询的短超时或自动重试策略。

### 同机 JSON 接口

如本机已运行 [水龙头网页](../README.md#独立网页)，可在同一台电脑上调用 `http://127.0.0.1:2250`。服务仅供个人电脑使用，没有网页登录鉴权。不要对外转发、开放跨域或把 Telegram 配置传给其他项目。服务启动后会检查已有预约，单纯预览可直接用 CLI。

以下示例只查余额。返回形如 `{"trx":"1.25","usdt":"0"}`，按十进制字符串处理。示例只传入前面已校验过的公开地址。

```bash
BASE=http://127.0.0.1:2250
curl --fail-with-body --silent --show-error "$BASE/api/check" \
  -H "Origin: $BASE" -H "X-Nile-Client: web" -H "Content-Type: application/json" \
  --data "{\"network\":\"nile\",\"address\":\"$ADDR\"}"
```

POST 请求使用上面的请求头，`Origin` 与实际访问的协议、主机和端口完全一致。由客户端设置 `Content-Length`，正文不超过 2048 字节，不用分块传输。字段严格校验，不能漏传、额外添加或用字符串代替整数和布尔值。

| POST 路径 | JSON 字段 | 响应要点 |
| --- | --- | --- |
| `/api/check` | 仅 `network`、`address` | `trx`、`usdt` 两个余额字符串 |
| `/api/preview` | 上述两项加 `asset`、`below`、`botAccount`，可选 `group` | `commands` 字符串数组，不发送 |
| `/api/preflight` | 与预览相同 | `message`，本地登录配置检查 |
| `/api/cooldown` | 与预览相同 | `trx`、`usdt` 各自的冷却截止时间，Unix 秒，`0` 表示当前没有本地等待 |
| `/api/claim` | 与预览相同，另加 `"confirmed":true` | **尝试公开发送**，返回 `code`、`status`、`lines` 和 `historyId` |

预览请求体示意，使用时替换地址占位符。`botAccount` 是正整数记录号，独立账号用 `null`。`below` 是十进制字符串，无阈值或双币用 `null`。这两个字段都不能省略。

```json
{"network":"nile","address":"<测试网公开地址>","asset":"both","below":null,"botAccount":1,"group":"zh2"}
```

- `/api/claim` 返回 HTTP 200 也要看业务结果。`code=0` 对应 `increased` 或 `skipped`，`1` 对应 `failed`、`restricted`、`username_required` 或 `group_muted`，`3` 对应 `uncertain`。`lines` 保留分币种提示，仍需逐项核对。服务端领取子进程超时为 360 秒，客户端应留出额外时间。
- 失败响应含 `detail`。`403` 检查同源请求，`409` 检查账号、登录或任务占用，`422` 检查字段，`502` 表示余额读取失败。`GET /api/state` 中的冷却只有共享限制，指定账号请用 `/api/cooldown`。
- `GET /api/state` 的 `groups` 返回群组列表，每项含 `id`、`name`、`url`。提交时仅传 `group` 编号（`en`、`zh1` 或 `zh2`），不接受自定义链接。缺省时使用英文群。原有的 `state.group` 保留英文群用户名，供旧版页面使用。
- `GET /api/history` 返回本机最近 50 条申请的 `entries`，包括 `id`、毫秒时间戳 `timestamp`、来源 `source`、公开参数 `data`、结果 `result` 和交易列表 `transactions`。来源为网页 `web`、命令行 `cli`、定时任务 `scheduled` 或已核实的历史补录 `backfill`。补录的交易明细按币种提供 `asset`、`txid`、十进制金额字符串 `amount` 和区块时间 `timestamp`（毫秒）。切勿将空交易列表视为未发送。申请返回 `historyId: null` 表示本机记录未能保存，不要因此重发。
- `POST /api/history/clear` 需要 `confirmed: true` 和当前展示的 `ids` 数组（1 至 50 个编号）。它会删除这些共享记录并返回更新后的 `entries`，不会清空预约或冷却。
- `GET /api/schedule` 返回 `jobs` 数组，执行中和待执行任务排在已结束任务之前。每项有独立 `id`、计划时间 `dueAt`、上轮计划时间 `lastDueAt`、上轮结果 `result`、周期 `intervalHours` 和停止标记 `stopRequested`。旧预约的周期为 `null`，执行后结束。兼容字段 `job` 在查询时为首项或 `null`，在新增和停止时为本次操作的任务。
- `POST /api/schedule` 要求申请表单显式包含 `confirmed: true` 和 `intervalHours: 25`。可追加未来的 Unix 时间戳 `dueAt`（整数秒）。请勿传入 `dueAt: null`。省略字段时要求所选币种仍在冷却，取最晚截止时间加 60 秒。显式指定时也要满足这一限制。确认后每 25 小时向选定的群组公开申请，直到手动停止。旧页面缺少周期时会被拒绝，需要刷新并重新确认。不要把超时或跳过自动转成预约。
- `POST /api/schedule/cancel` 接受 `{"id":"<任务编号>"}`，只停止指定任务。执行中的循环返回 `stopRequested: true`，本轮完成后状态转为 `cancelled`。同轮不会自动重试，已超过 4 小时的轮次不补发。每轮实际申请保留独立的历史编号。

## 离线核对钱包

只领币、收款或监听充值时可跳过本节。测试转出前，可在有权使用该钱包的本机核对加密文件与登记地址是否匹配。**只传口令文件路径，不传口令文本。** 口令目录和钱包目录分开保管。

示例从 `../pem/nile/wallet.pem` 读取 001 的加密钱包，从 `../pem/nile/wallets/NNN.pem` 读取 002 至 100 的加密钱包。口令文件位置由调用者指定。下面使用示意路径，请替换为你自己保管的文件。独立账号的 `telegram.key` 只用于 Telegram 本地配置。

```bash
# 仅在获准核对 002 时执行，不会发送消息、签名、广播或写出私钥。
NILE_DIR="$HOME/Documents/nile"
"$NILE_DIR/.venv/bin/python" -IB "$NILE_DIR/examples/nile_wallet.py" 002 \
  --verify-with "/path/to/your/002.pass"
```

核对其他钱包时，编号与口令文件要同时更换。成功时退出码为 `0`，仅显示编号和匹配结果。失败时停止使用该钱包，核对编号、文件配对、目录权限和地址清单。若环境缺少 `keccak-256`，需使用支持该算法的 Python 和 OpenSSL 组合。

签名端可参考 [verify_wallet](../examples/nile_wallet.py) 的处理方式。

1. 钱包是 **PEM 封装的加密 PKCS#8**。按字节读取对应 `.pass`，只去除末尾换行。在本机进程内调用 [`load_pem_private_key`](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/serialization/#cryptography.hazmat.primitives.serialization.load_pem_private_key)，检查密钥类型为椭圆曲线且曲线为 `secp256k1`。
2. 按 [TRON 地址规则](https://developers.tron.network/docs/account)，取未压缩公钥去掉 `04` 后的 64 字节坐标，计算 Keccak-256，取最后 20 字节并前置 `41`，与公开地址经 Base58Check 校验解码后的 21 字节比较。不能用 SHA3-256 代替 Keccak-256。
3. 仅匹配后，才由调用方已授权的本机签名流程使用密钥对象。示例只验证匹配，退出时不会把解密状态交给下一个进程。不要把私钥、口令、会话放到命令行参数、日志、聊天、代码库或前端。无需生成明文私钥文件。

## 在 Nile 兑换测试 USDT

[兑换脚本](../examples/nile_swap.py)只支持 Nile 测试网的 [SunSwap V2](https://docs.sun.io/protocols/sunswap-v2/reference/functions/)。路由通过 USDT → WTRX 交易对兑换，再将 WTRX 解包为原生 TRX，收款地址固定为付款钱包。无需 Telegram 账号，也无需启动网页或容器。

在项目根目录查询报价。`--amount` 必填，按 USDT 输入正数，最多 6 位小数。第一条命令无需钱包。第二条从[地址簿](#钱包位置和编号)读取 002 的公开地址发给 Nile 节点，查询余额和授权额度。两条命令都不会解密钱包或发送交易。

```bash
uv run --locked --group swap python -IB examples/nile_swap.py --amount 2000
uv run --locked --group swap python -IB examples/nile_swap.py --amount 2000 --wallet 002
```

**执行兑换会广播链上交易。** 先核对付款地址，备好测试 USDT 和支付资源费用的测试 TRX。把下列变量分别设为本次兑换的 USDT 数量、钱包编号（001–100）和对应口令文件的绝对路径。不要把口令文本、私钥或助记词传给命令。

```bash
uv run --locked --group swap python -IB examples/nile_swap.py \
  --amount "${SWAP_USDT:?请设置本次兑换数量}" \
  --wallet "${SWAP_WALLET:?请指定付款钱包编号}" \
  --pass-file "${SWAP_PASS_FILE:?请指定口令文件绝对路径}" \
  --execute
```

- **授权额度**为零时只授权本次输入金额。额度足够时直接复用，非零但不足时停止。授权与兑换是两笔独立交易，授权成功后若兑换中止，额度可能保留。
- **滑点容忍度**由 `--slippage-bps` 指定，范围为 0–500 个基点，默认 50（0.5%）。可加 `--min-trx` 指定扣除资源费前至少要收到的 TRX。执行时脚本会重新报价，取本次执行的初始报价和最新报价各自扣除滑点后的金额、手动下限三者中的最大值。之前单独预览的报价不会锁定。
- **实际所得**看兑换回执中转回本钱包的原生 TRX。钱包净增加额还要扣除授权和兑换的实际资源费用。每笔合约调用的 `fee_limit` 为 50 TRX，带宽费用另计。
- **结果不明时请勿重复执行**。遇到超时，先用交易 ID 在 [Nile Tronscan](https://nile.tronscan.org/) 核对回执、余额及剩余授权。脚本不会自动重播。

退出码 `0` 表示只读查询完成或已核实兑换，`1` 表示预检或执行失败，`2` 表示命令参数错误，`3` 表示广播结果、固化回执或到账事件尚未核实。退出码非零时，已经成功的授权仍可能有效。脚本会在每次广播前打印本地计算的交易 ID。

## 使用测试币

[项目网络配置](../scripts/networks.py) 固定了下列节点和测试 USDT 合约。接入项目的节点、代币合约、区块浏览器和业务监听器都要使用同一[测试网络](https://developers.tron.network/docs/networks)。不要把测试钱包用于主网，节点故障时也不要回退到主网。

| `--network` | 节点 | 本项目查询的 USDT 合约 | 浏览器 |
| --- | --- | --- | --- |
| `nile` | `https://nile.trongrid.io` | `TXYZopYRdj2D9XRtbG411XZZ3kM5VkAeBf` | [Nile Tronscan](https://nile.tronscan.org/) |
| `shasta` | `https://api.shasta.trongrid.io` | `TG3XXyExBkPp9nzdajDZsozEu4BkaSJozs` | [Shasta Tronscan](https://shasta.tronscan.org/) |

- **TRX** 是测试网原生币，可用于激活新地址、测试普通转账，以及在带宽或能量不足时支付费用。`1 TRX = 1,000,000 SUN`。测试 USDT 转出或合约调用前，先核对发送方的 TRX 和[可用资源](https://developers.tron.network/docs/resource-model)。
- **测试 USDT** 通过对应网络的 TRC-20 合约使用。上表两个合约在本项目均按 6 位小数处理，`1.25 USDT` 对应整数 `1250000`。代码里使用整数最小单位或十进制定点数，避免浮点误差。不要只按代币简称匹配。

### 验证一笔 1.25 USDT 测试充值

1. 以 002 为测试付款方，收款方使用业务项目实际分配且正在监听的 **Nile 测试充值地址**。确认双方地址不同，记下收款前余额。收款方只需提供公开地址。
2. 用 `--check` 确认 002 的测试 USDT 不少于 1.25，并查看 TRX 余额。该命令只查余额，带宽和能量另用同网的 [GetAccountResource](https://developers.tron.network/reference/getaccountresource) 查询。若只需测试收款且不限定付款方和金额，也可以直接用业务测试地址领取。
3. 获得本次转账授权后，由业务项目核对付款钱包，调用 Nile 测试 USDT 合约的 [`transfer(to, 1250000)`](https://developers.tron.network/docs/trc20-protocol-interface)。确认收款地址和费用上限后在本机签名，向 Nile 广播一次，保存交易 ID。普通 TRX 转账走原生转账流程。
4. 在同网浏览器或节点核对[已确认的交易回执](https://developers.tron.network/reference/gettransactioninfobyid)。对 USDT 合约调用，确认回执存在、顶层 `result` 未标记 `FAILED` 且 `receipt.result` 为 `SUCCESS`，再核对发出 `Transfer` 事件的合约、付款方、收款方和整数金额。检查业务系统只入账一次并复查余额。仅拿到交易 ID、群回复或余额变化都不足以证明这笔充值完成。
