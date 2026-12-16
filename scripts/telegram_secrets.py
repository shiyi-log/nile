"""兼容原水龙头的本地 Fernet 会话格式。"""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class TelegramSecretBox:
    """仅使用调用方指定的水龙头密钥和会话文件。"""

    def __init__(self, key_path: Path, profile: Path):
        if key_path.exists():
            raw = key_path.read_bytes().strip()
            key_path.chmod(0o600)
        else:
            # 旧密文依赖原密钥，缺失时不能生成新密钥覆盖已有登录。
            if profile.exists():
                raise ValueError("已有登录文件，请先恢复原密钥")
            raw = Fernet.generate_key()
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw + b"\n")
        self._cipher = Fernet(raw)

    def encrypt(self, value: str) -> str:
        return self._cipher.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        try:
            return self._cipher.decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as error:
            raise ValueError("Telegram 会话密文无效") from error
