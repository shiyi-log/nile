"""从其他目录启动时，程序只访问指定的本机路径。"""

from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scripts import testnet_faucet as program


SAMPLE = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"


@pytest.fixture
def launch(tmp_path):
    # 仅使用模拟的公开地址和已安装的代码，不访问用户的钱包或登录资料。
    base = tmp_path / "带空格的路径 nile"
    base.mkdir()
    wrapper = base / "faucet.sh"
    shutil.copy(program.APP_DIR / "faucet.sh", wrapper)
    shutil.copytree(program.APP_DIR / "scripts", base / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    (base / ".venv").symlink_to(sys.prefix, target_is_directory=True)
    wallet = tmp_path / "pem/nile"
    wallet.mkdir(parents=True)
    (wallet / "address.txt").write_text(SAMPLE + "\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "address.txt").write_text("无效的外部地址")
    (elsewhere / "scripts").mkdir()
    (elsewhere / "scripts/__init__.py").write_text('raise RuntimeError("不允许加载外部项目")')

    def run(*args):
        return subprocess.run(
            [str(wrapper), *args], text=True, capture_output=True, cwd=elsewhere, timeout=15,
            env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "PYTHONPATH": str(elsewhere)},
        )

    yield run
    assert not (tmp_path / ".config").exists()


def test_default_only_previews_public_address(launch):
    result = launch()
    assert result.returncode == 0, result.stderr
    assert "离线预览" in result.stdout
    assert result.stdout.splitlines()[1:] == [f"!nile {SAMPLE}", f"!nile_usdt {SAMPLE}"]


def test_explicit_arguments_do_not_inherit_defaults(launch):
    assert launch("--claim").returncode == 2
    result = launch("--network", "shasta", "--address", SAMPLE)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[1:] == [f"!shasta {SAMPLE}"]


def test_existing_state_and_personal_account_paths():
    assert program.STATE_DIR == Path.home() / ".config" / "heyue-testnet-faucet"
    assert program.BOT_DIR == program.APP_DIR.parent / "bot"


def test_missing_default_address_only_affects_default_preview(launch, tmp_path):
    (tmp_path / "pem/nile/address.txt").unlink()
    result = launch()
    assert result.returncode == 1
    assert "公开地址" in result.stderr
    assert launch("--network", "nile", "--address", SAMPLE).returncode == 0
