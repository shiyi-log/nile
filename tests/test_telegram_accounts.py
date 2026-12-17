"""在临时目录中验证多 Telegram 账号加密存储与固定地址绑定。"""

import json

import pytest

from scripts import telegram_accounts as accounts, testnet_faucet as faucet
from scripts.telegram_secrets import TelegramSecretBox

ADDRESS = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"
OTHER = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
CREDENTIALS = (12345678, "ab" * 16)


@pytest.fixture
def state(tmp_path, monkeypatch):
    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(faucet, "STATE_DIR", root)
    addresses = tmp_path / "pem" / "nile" / "addresses.txt"
    addresses.parent.mkdir(parents=True)
    addresses.write_text(ADDRESS + "\n" + OTHER + "\n")
    monkeypatch.setattr(faucet, "APP_DIR", tmp_path / "nile")
    return root


def save(user, *, address=ADDRESS, label="", account_id=None, allow_existing=False, session=None):
    return accounts.save_login(
        CREDENTIALS, user, session or f"private-session-{user}",
        address=address, label=label, account_id=account_id, allow_existing=allow_existing,
    )


def test_add_multiple_encrypt_sessions_and_never_return_credentials(state):
    assert save(101, label="主账号") == 1
    assert save(202, address=OTHER, label="备用") == 2
    assert accounts.profile(1)[2:] == (101, "private-session-101")
    assert accounts.profile(2)[2:] == (202, "private-session-202")
    assert accounts.profile()[2:] == accounts.profile(1)[2:]
    assert accounts.list_accounts() == [
        {"id": 1, "label": "主账号", "address": ADDRESS},
        {"id": 2, "label": "备用", "address": OTHER},
    ]
    path = state / accounts.ACCOUNTS_FILE
    assert path.stat().st_mode & 0o777 == 0o600
    encrypted = path.read_text()
    assert "private-session" not in encrypted and '"user_id"' not in encrypted
    payload = json.loads(TelegramSecretBox(state / accounts.KEY_FILE, path).decrypt(encrypted))
    assert [item["user_id"] for item in payload["accounts"]] == [101, 202]
    # 为旧版 CLI 兼容会额外加密镜像 #1，不含明文会话。
    legacy_path = state / accounts.PROFILE_FILE
    assert legacy_path.stat().st_mode & 0o777 == 0o600
    assert "private-session" not in legacy_path.read_text()


def test_unbound_first_account_cannot_claim_until_bound(state):
    save(101, address=None)
    assert accounts.list_accounts() == [{"id": 1, "label": "", "address": None}]
    with pytest.raises(faucet.FaucetError, match="尚未绑定"):
        accounts.require_address(1, ADDRESS)
    assert accounts.bind(1, ADDRESS, "默认") == {"id": 1, "label": "默认", "address": ADDRESS}
    accounts.require_address(None, ADDRESS)
    with pytest.raises(faucet.FaucetError, match="不一致"):
        accounts.require_address(1, OTHER)


def test_same_account_relogin_preserves_binding_and_label(state):
    save(101, label="主账号")
    assert save(101, address=ADDRESS, label="伪改名", account_id=1, session="private-renewed") == 1
    assert accounts.profile(1)[2:] == (101, "private-renewed")
    assert accounts.list_accounts() == [{"id": 1, "label": "主账号", "address": ADDRESS}]
    with pytest.raises(faucet.FaucetError, match="不会修改"):
        save(101, address=OTHER, label="伪改绑", account_id=1)
    with pytest.raises(faucet.FaucetError, match="不符"):
        save(202, label="顶替", account_id=1)


def test_existing_identity_is_only_reused_for_explicit_cli_compatibility(state):
    save(101, label="主账号")
    with pytest.raises(faucet.FaucetError, match="已添加"):
        save(101, address=ADDRESS, label="重复")
    assert save(101, address=ADDRESS, allow_existing=True, session="private-cli-refresh") == 1
    assert accounts.profile(1)[2:] == (101, "private-cli-refresh")
    assert len(accounts.list_accounts()) == 1


def test_legacy_profile_is_default_one_with_address_book_first_entry(state):
    key, legacy, registry = accounts._paths()
    box = TelegramSecretBox(key, legacy)
    faucet._save(legacy, box.encrypt(json.dumps([*CREDENTIALS, 101, "private-legacy"])))
    assert accounts.list_accounts() == [{"id": 1, "label": "", "address": ADDRESS}]
    assert accounts.profile()[2:] == (101, "private-legacy")
    save(202, address=OTHER, label="其他")
    with pytest.raises(faucet.FaucetError, match="不符"):
        save(101, address=OTHER, account_id=2)
    # 同身份 CLI 登录可迁移到新加密表，编号及地址保持不变。
    assert save(101, address=ADDRESS, allow_existing=True, session="private-migrated") == 1
    assert accounts.profile(1)[2:] == (101, "private-migrated")
    assert accounts.list_accounts()[0]["address"] == ADDRESS
    assert legacy.exists() and registry.exists()


def test_legacy_address_binding_is_migrated_once_and_does_not_follow_address_book_edits(state, tmp_path):
    addresses = faucet.APP_DIR.parent / "pem" / "nile" / "addresses.txt"
    key, legacy, registry = accounts._paths()
    box = TelegramSecretBox(key, legacy)
    faucet._save(legacy, box.encrypt(json.dumps([*CREDENTIALS, 101, "legacy-session"])))

    accounts.migrate_legacy()
    assert accounts.list_accounts()[0]["address"] == ADDRESS
    addresses.write_text(OTHER + "\n")
    assert accounts.list_accounts()[0]["address"] == ADDRESS

    addresses.unlink()
    assert accounts.list_accounts()[0]["address"] == ADDRESS
    assert registry.exists()


def test_legacy_without_address_book_stays_unbound_after_address_book_is_added(state, tmp_path):
    addresses = faucet.APP_DIR.parent / "pem" / "nile" / "addresses.txt"
    addresses.unlink()
    key, legacy, registry = accounts._paths()
    box = TelegramSecretBox(key, legacy)
    faucet._save(legacy, box.encrypt(json.dumps([*CREDENTIALS, 101, "legacy-session"])))

    accounts.migrate_legacy()
    assert accounts.list_accounts()[0]["address"] is None
    addresses.write_text(ADDRESS + "\n")
    assert accounts.list_accounts()[0]["address"] is None
    assert registry.exists()


def test_legacy_binding_migrates_once_and_stays_fixed_if_address_book_changes(state, tmp_path):
    address_book = faucet.APP_DIR.parent / "pem" / "nile" / "addresses.txt"
    key, legacy, _ = accounts._paths()
    encrypted = TelegramSecretBox(key, legacy).encrypt(
        json.dumps([*CREDENTIALS, 101, "private-legacy-session"])
    )
    faucet._save(legacy, encrypted)
    with faucet._locked():
        accounts._migrate_legacy_locked()
    address_book.write_text(OTHER + "\n")
    accounts.require_address(1, ADDRESS)
    with pytest.raises(faucet.FaucetError, match="不一致"):
        accounts.require_address(1, OTHER)


def test_manual_rebind_does_not_remove_or_reset_account(state):
    save(101, label="钱包 A")
    save(202, address=ADDRESS, label="钱包 B")
    assert accounts.bind(1, OTHER)["address"] == OTHER
    assert accounts.profile(1)[2] == 101 and accounts.profile(2)[2] == 202
    with pytest.raises(faucet.FaucetError):
        accounts.bind(99, ADDRESS)


def test_corrupt_registry_or_missing_encryption_key_never_overwrites(state):
    save(101)
    path = state / accounts.ACCOUNTS_FILE
    original = path.read_bytes()
    path.write_text("invalid")
    with pytest.raises(faucet.FaucetError):
        save(202, address=OTHER)
    assert path.read_text() == "invalid"
    path.write_bytes(original)
    (state / accounts.KEY_FILE).unlink()
    with pytest.raises(faucet.FaucetError):
        accounts.profile(1)
    assert path.read_bytes() == original
