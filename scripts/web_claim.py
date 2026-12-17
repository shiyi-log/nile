"""以独立进程调用原脚本，限制可回显到浏览器的执行结果。"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Literal

from pydantic import BaseModel

from scripts.faucet_groups import DEFAULT_GROUP, GROUPS, INVITE_INVALID, GroupId
from scripts.testnet_faucet import APP_DIR, GROUP_CHECKS, SEND_DENIALS


class ClaimResult(BaseModel):
    code: Literal[0, 1, 3]
    lines: list[str]
    status: Literal["skipped", "increased", "failed", "uncertain", "restricted", "username_required", "group_muted"]


# 只保留原脚本的固定提示和有明确格式的金额、等待时间，过滤依赖库日志。
_GROUP_LABEL = "(?:" + "|".join(re.escape(group.label) for group in GROUPS.values()) + ")"
_REPORT_LINE = re.compile(
    r"(?:nile|shasta) 当前余额 [0-9.]+ (?:TRX|USDT)"
    r"|余额已达到阈值，跳过申请。"
    r"|观察到余额增加 [0-9.]+ (?:TRX|USDT)，来源未核实。"
    r"|(?:TRX|USDT) (?:"
    r"仍在冷却，还剩 [0-9]+ 秒，本次未发送。"
    rf"|指令已发送至 {_GROUP_LABEL}，等待余额变化。"
    r"|(?:尚未确认余额增加|测试网余额回读失败)，请用 --check 复查余额或查看群回复。"
    r"|Telegram 限流，请等待 [0-9]+ 秒。"
    rf"|{'|'.join(re.escape(message) for message in (*GROUP_CHECKS.values(), *SEND_DENIALS.values()))}"
    r"|Telegram 在发送前拒绝了访问，未发送。"
    r"|登录已失效或账号不匹配，请重新执行 --login"
    r"|发送账号已更换，已停止预约，本次未发送。"
    r"|无法核实 Bot 账号冷却记录，请检查本机 Bot 领币命令版本。"
    r"|请先单独运行 --login 登录水龙头专用账号"
    r"|目标群身份不匹配，未发送。"
    rf"|{re.escape(INVITE_INVALID)}"
    rf"|该账号未加入 {_GROUP_LABEL}，未发送。"
    rf"|请检查该账号是否已加入 {_GROUP_LABEL} 并具有发言权限。"
    r"|Bot 的 Telegram 个人账号联网开关已关闭。"
    r"|请在 Bot 项目核对账号编号和登录状态。"
    r"|请检查 Bot 的 Telegram 应用设置和账号登录状态。"
    r"|Bot 无法连接 Telegram 或完成发送前检查。"
    r"|未找到相邻 bot 项目的运行环境或领币命令。"
    r"|无法启动 Bot 领币命令。)"
    r"|无法读取测试网余额，本次未发送。请检查节点连接。"
    r"|请先登录所选独立 Telegram 账号。"
    r"|(?:TRX|USDT) 请先登录所选独立 Telegram 账号。?"
    r"|(?:TRX|USDT) 所选独立账号尚未绑定固定收款地址。"
    r"|(?:TRX|USDT) 接收地址与所选独立账号的绑定不一致。"
    r"|另一个水龙头任务正在运行，本次未发送"
)


def _report(code: int, output: str) -> ClaimResult:
    lines = [line for line in output.splitlines() if _REPORT_LINE.fullmatch(line)]
    if code == 0:
        if any(line.startswith("观察到余额增加") for line in lines):
            return ClaimResult(code=0, lines=lines, status="increased")
        if any("仍在冷却" in line or "已达到阈值" in line for line in lines):
            return ClaimResult(code=0, lines=lines, status="skipped")
    if code == 1:
        # 双币模式可能已发出第一条。保留完整余额观察记录，按被拦截的那条提示原因。
        for reason, message in GROUP_CHECKS.items():
            if any(line.endswith(message) for line in lines):
                return ClaimResult(code=1, lines=lines, status=reason)
        if any(line.endswith(SEND_DENIALS["user_banned_in_channel"]) for line in lines):
            return ClaimResult(code=1, lines=lines, status="restricted")
        if not lines or " 当前余额 " in lines[-1]:
            lines.append("领取操作失败，请核实群消息和账号状态。")
        return ClaimResult(code=1, lines=lines, status="failed")
    # 未知退出码、进程中断、余额没有增加，都不能据此断言未发送。
    lines.append("领取结果未确认，请先检查群消息和余额，避免重复发送。")
    return ClaimResult(code=3, lines=lines, status="uncertain")


def run_claim(
    *, network: str, address: str, asset: str, below: str | None, bot_account: int | None,
    group: GroupId = DEFAULT_GROUP, expected_account_key: str | None = None, account_id: int | None = None,
) -> ClaimResult:
    command = [
        sys.executable, "-IBu", str(APP_DIR / "scripts/testnet_faucet.py"),
        "--network", network, "--address", address, "--asset", asset, "--group", group, "--claim",
    ]
    if below is not None:
        command.extend(["--below", below])
    if bot_account is not None:
        command.extend(["--bot-account", str(bot_account)])
    if account_id is not None:
        command.extend(["--account-id", str(account_id)])
    if expected_account_key is not None:
        command.extend(["--expected-account-key", expected_account_key])
    try:
        result = subprocess.run(
            command, cwd=APP_DIR, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            # 网页和预约由父进程记录最终结果，避免子进程再次记为命令行申请。
            env={**os.environ, "NILE_HISTORY_PARENT": "1"},
            stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=360,
        )
    except subprocess.TimeoutExpired:
        return _report(3, "")
    except OSError:
        return ClaimResult(code=1, status="failed", lines=["无法启动本地领币脚本，本次未发送。"])
    return _report(result.returncode, result.stdout)
