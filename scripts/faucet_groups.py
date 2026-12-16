"""TRON 官方开发者群。网页、预约和命令行只接受这里的固定编号。"""

from dataclasses import dataclass
from typing import Literal

GroupId = Literal["en", "zh1", "zh2"]
DEFAULT_GROUP: GroupId = "en"
EN_USERNAME = "TronOfficialDevelopersGroupEn"
INVITE_INVALID = "目标群邀请链接无效或已过期，未发送。"


@dataclass(frozen=True)
class FaucetGroup:
    id: GroupId
    name: str
    url: str

    @property
    def label(self) -> str:
        return f"@{EN_USERNAME}" if self.id == DEFAULT_GROUP else self.name


# 邀请链接来自 https://cn.developers.tron.network/docs/online-technical-support
GROUPS = {
    group.id: group for group in (
        FaucetGroup("en", "TRON 英文开发者群", f"https://t.me/{EN_USERNAME}"),
        FaucetGroup("zh1", "TRON 中文开发者 1 群", "https://t.me/+C2AxlIxQr5Q0ZjRl"),
        FaucetGroup("zh2", "TRON 中文开发者 2 群", "https://t.me/+ki9p_5GV2dUwYWQ9"),
    )
}
