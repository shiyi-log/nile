"""离线验证测试网水龙头的参数、预览和余额判断。"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from scripts import testnet_faucet as faucet


# 用 0x41 和连续的 20 个字节构造 Base58Check 样本，无需钱包或私钥。
ADDRESS = "T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm"
NILE = ["--network", "nile", "--address", ADDRESS]


@pytest.fixture
def provider(monkeypatch, tmp_path):
    factory = Mock()
    connect = AsyncMock(side_effect=AssertionError("此路径不得连接 Telegram"))
    monkeypatch.setattr("telethon.TelegramClient.connect", connect)
    monkeypatch.setattr(faucet, "STATE_DIR", tmp_path / "faucet")
    monkeypatch.setattr(faucet, "TronReadonlyClient", factory)
    yield factory
    connect.assert_not_called()


@pytest.mark.parametrize("network, asset, command", [
    ("nile", [], "!nile"), ("nile", ["--asset", "usdt"], "!nile_usdt"),
    ("shasta", ["--asset", "trx"], "!shasta"), ("shasta", ["--asset", "usdt"], "!shasta_usdt"),
])
def test_preview_is_offline(provider, capsys, network, asset, command):
    assert faucet.main(["--network", network, "--address", ADDRESS, *asset]) == 0
    output = capsys.readouterr().out
    assert "@TronOfficialDevelopersGroupEn" in output
    assert f"{command} {ADDRESS}" in output
    provider.assert_not_called()
    assert not faucet.STATE_DIR.exists()


@pytest.mark.parametrize("argv", [
    ["--network", "mainnet", "--address", ADDRESS, "--claim"],
    [*NILE, "--group", "https://t.me/another", "--claim"],
    ["--login", "--group", "zh1"],
    ["--login"], ["--login", "--label", "only"],
    ["--network", "nile", "--address", ADDRESS[:-1] + "n", "--claim"],
    [*NILE, "--check", "--claim"],
    [*NILE, "--login", "--claim"],
    [*NILE, "--cl"],
    *([*NILE, "--claim", "--below", value] for value in ("0", "-1", "0.0000001", "NaN")),
])
def test_reject_before_network_access(provider, argv):
    with pytest.raises(SystemExit) as error:
        faucet.main(argv)
    assert error.value.code == 2
    provider.assert_not_called()
    assert not faucet.STATE_DIR.exists()


def test_check_reads_only_shasta_usdt(provider):
    client = provider.return_value
    client.token_balance.return_value = 1_000_001
    assert faucet.main(["--network", "shasta", "--asset", "usdt", "--address", ADDRESS, "--check"]) == 0
    client.token_balance.assert_called_once_with("TG3XXyExBkPp9nzdajDZsozEu4BkaSJozs", ADDRESS)
    client.account_balance_sun.assert_not_called()
    assert not faucet.STATE_DIR.exists()


@pytest.mark.parametrize("threshold, balance", [("100", 100_000_000), ("0.000001", 1), ("1.5", 1_500_001)])
def test_balance_at_or_above_threshold_skips_claim(provider, threshold, balance):
    client = provider.return_value
    client.account_balance_sun.return_value = balance
    assert faucet.main([*NILE, "--claim", "--below", threshold]) == 0
    client.account_balance_sun.assert_called_once_with(ADDRESS)
    client.token_balance.assert_not_called()


def test_missing_login_never_uses_service_account(provider, capsys):
    provider.return_value.account_balance_sun.return_value = 0
    assert faucet.main([*NILE, "--claim"]) == 1
    assert "独立 Telegram 账号" in capsys.readouterr().err
    assert not (faucet.STATE_DIR / "telegram.key").exists()


@pytest.fixture
def signed_in(monkeypatch, tmp_path):
    """只模拟外部登录、发送及查询，本机的加密、状态写入与冷却走真实路径。"""
    from scripts import telegram_account_login as login

    monkeypatch.setattr(faucet, "STATE_DIR", tmp_path / "faucet")
    monkeypatch.setattr(faucet.sys.stdin, "isatty", lambda: True)
    answers = ["1234", "a" * 32, "+12025550123", "fixture-code", "fixture-password"]
    monkeypatch.setattr(faucet, "getpass", Mock(side_effect=answers))
    monkeypatch.setattr(login, "send_code", AsyncMock(return_value=("reference", "pending")))
    monkeypatch.setattr(login, "sign_in_code", AsyncMock(return_value={
        "requires_password": True, "session_string": "pending-2fa",
    }))
    user = SimpleNamespace(id=202, bot=False, username="fixture_name")
    monkeypatch.setattr(login, "sign_in_password", AsyncMock(return_value={
        "user": user, "session_string": "fixture-session",
    }))
    telegram = AsyncMock()
    telegram.get_me.return_value = user
    telegram.get_entity.return_value = SimpleNamespace(username=faucet.GROUP, megagroup=True, left=False)
    telegram.send_message.return_value = SimpleNamespace(id=1)
    monkeypatch.setattr("telethon.TelegramClient", Mock(return_value=telegram))
    monkeypatch.setattr("telethon.sessions.StringSession", Mock())
    node = Mock()
    node.account_balance_sun.return_value = 0
    node.token_balance.return_value = 0
    monkeypatch.setattr(faucet, "TronReadonlyClient", Mock(return_value=node))
    assert faucet.main(["--login", "--address", ADDRESS]) == 0
    login.sign_in_password.assert_awaited_once()
    telegram.send_message.assert_not_awaited()
    return telegram, node


def test_login_is_private(signed_in, capsys):
    profile = faucet.STATE_DIR / "telegram-accounts.enc"
    assert profile.stat().st_mode & 0o777 == 0o600
    assert (faucet.STATE_DIR / "telegram.key").stat().st_mode & 0o777 == 0o600
    assert faucet.STATE_DIR.stat().st_mode & 0o777 == 0o700
    output = capsys.readouterr()
    for value in ("a" * 32, "fixture-session", "fixture-code", "fixture-password", "+12025550123"):
        assert value not in profile.read_text() + output.out + output.err
    from scripts.telegram_accounts import list_accounts
    assert list_accounts() == [{"id": 1, "label": "", "address": ADDRESS}]


def test_claim_then_cooldown_and_other_asset(signed_in, monkeypatch, capsys):
    telegram, node = signed_in
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    node.account_balance_sun.side_effect = [0, faucet.TronReadonlyError("临时失败"), 1, 0]
    assert faucet.main([*NILE, "--below", "0.000001", "--claim"]) == 0
    assert "增加 0.000001 TRX，来源未核实" in capsys.readouterr().out
    assert faucet.main([*NILE, "--claim"]) == 0
    assert "冷却" in capsys.readouterr().out
    telegram.get_entity.assert_awaited_once_with("TronOfficialDevelopersGroupEn")
    telegram.send_message.assert_awaited_once_with(
        telegram.get_entity.return_value, f"!nile {ADDRESS}", parse_mode=None, link_preview=False,
    )
    node.token_balance.side_effect = [0, 5_000_000]
    assert faucet.main([*NILE, "--asset", "usdt", "--claim"]) == 0
    assert telegram.send_message.await_args.args[1] == f"!nile_usdt {ADDRESS}"
    node.token_balance.assert_called_with("TXYZopYRdj2D9XRtbG411XZZ3kM5VkAeBf", ADDRESS)


@pytest.mark.parametrize("group_id, invite_hash, name", [
    ("zh1", "C2AxlIxQr5Q0ZjRl", "TRON 中文开发者 1 群"),
    ("zh2", "ki9p_5GV2dUwYWQ9", "TRON 中文开发者 2 群"),
])
def test_chinese_group_check_before_each_send_and_shared_cooldown(
    signed_in, monkeypatch, capsys, group_id, invite_hash, name,
):
    from telethon.tl.functions.messages import CheckChatInviteRequest
    from telethon.tl.types import ChatInviteAlready

    telegram, node = signed_in
    target = SimpleNamespace(megagroup=True, left=False, username=None)
    telegram.return_value = ChatInviteAlready(chat=target)
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    node.account_balance_sun.side_effect = [0, 1, 2]
    node.token_balance.side_effect = [0, 1, 2]
    args = [*BOTH, "--group", group_id]
    assert faucet.main(args) == 0
    assert name in capsys.readouterr().out
    telegram.connect.assert_not_awaited()
    assert faucet.main([*args, "--claim"]) == 0
    assert capsys.readouterr().out.count(f"指令已发送至 {name}") == 2
    assert faucet.main([*BOTH, "--group", "en", "--claim"]) == 0
    assert capsys.readouterr().out.count("仍在冷却") == 2
    telegram.get_entity.assert_not_awaited()
    assert telegram.await_count == 2
    for call in telegram.await_args_list:
        request = call.args[0]
        assert isinstance(request, CheckChatInviteRequest) and request.hash == invite_hash
    assert [call.args for call in telegram.send_message.await_args_list] == [
        (target, f"!nile {ADDRESS}"), (target, f"!nile_usdt {ADDRESS}"),
    ]


@pytest.mark.parametrize("case, message", [
    ("preview", "未加入 TRON 中文开发者 1 群"), ("expired", "邀请链接无效或已过期"),
    ("left", "未加入 TRON 中文开发者 1 群"), ("channel", "目标群身份不匹配"),
    ("muted", "在目标群组无法发言"),
])
def test_chinese_group_refusals_do_not_fall_back_or_start_cooldown(signed_in, capsys, case, message):
    from telethon import errors
    from telethon.tl.types import ChatInviteAlready, ChatInvitePeek

    telegram, _ = signed_in
    target = SimpleNamespace(megagroup=case != "channel", left=case == "left")
    if case == "muted":
        target.banned_rights = SimpleNamespace(send_plain=True, until_date=0)
    if case == "expired":
        telegram.side_effect = errors.InviteHashExpiredError(request=None)
    elif case == "preview":
        telegram.return_value = ChatInvitePeek(chat=target, expires=datetime.now(UTC))
    else:
        telegram.return_value = ChatInviteAlready(chat=target)
    assert faucet.main([*BOTH, "--group", "zh1", "--claim"]) == 1
    assert message in capsys.readouterr().err
    telegram.assert_awaited_once()
    telegram.get_entity.assert_not_awaited()
    telegram.send_message.assert_not_awaited()
    assert not list(faucet.STATE_DIR.glob("*.until"))


@pytest.mark.parametrize("fault", ["not_member", "wrong_group", "bot", "wrong_account", "node", "lock"])
def test_blocked_before_sending(signed_in, fault, capsys):
    telegram, node = signed_in
    if fault == "not_member":
        telegram.get_entity.return_value.left = True
    if fault == "wrong_group":
        telegram.get_entity.return_value.username = "other"
    if fault == "bot":
        telegram.get_me.return_value.bot = True
    if fault == "wrong_account":
        telegram.get_me.return_value.id += 1
    if fault == "node":
        node.account_balance_sun.side_effect = faucet.TronReadonlyError("private-detail")
    if fault == "lock":
        with faucet._locked():
            assert faucet.main([*NILE, "--claim"]) == 1
    else:
        assert faucet.main([*NILE, "--claim"]) == 1
    assert "private-detail" not in capsys.readouterr().err
    telegram.send_message.assert_not_awaited()
    assert not list(faucet.STATE_DIR.glob("*.until"))


def test_timeout_does_not_resend(signed_in, capsys):
    telegram, _ = signed_in
    telegram.send_message.side_effect = TimeoutError("private-detail")
    assert faucet.main([*NILE, "--claim"]) == 3
    error = capsys.readouterr().err
    assert "未确认" in error and "private-detail" not in error
    assert faucet.main([*NILE, "--claim"]) == 0
    telegram.send_message.assert_awaited_once()


def test_fixed_address_blocks_other_addresses_and_cooldown_expires(signed_in, monkeypatch, capsys):
    telegram, _ = signed_in
    telegram.send_message.return_value = None
    clock = Mock()
    clock.time.return_value = 100
    monkeypatch.setattr(faucet, "time", clock)
    assert faucet.main([*NILE, "--claim"]) == 3
    clock.time.return_value += 86399
    other = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
    assert faucet.main(["--network", "nile", "--address", other, "--claim"]) == 1
    assert "绑定不一致" in capsys.readouterr().err
    telegram.send_message.assert_awaited_once()
    clock.time.return_value += 60
    assert faucet.main([*NILE, "--claim"]) == 3
    assert telegram.send_message.await_count == 2


def test_explicit_rejection_and_telegram_rate_limit(signed_in):
    from telethon import errors

    telegram, _ = signed_in
    telegram.send_message.side_effect = errors.ChatWriteForbiddenError(request=None)
    assert faucet.main([*NILE, "--claim"]) == 1
    assert not list(faucet.STATE_DIR.glob("*.until"))
    telegram.send_message.side_effect = errors.SlowModeWaitError(request=None, capture=60)
    assert faucet.main([*NILE, "--claim"]) == 1
    assert not (faucet.STATE_DIR / "nile-trx.until").exists()
    assert faucet.main([*NILE, "--claim", "--asset", "usdt"]) == 0
    assert telegram.send_message.await_count == 2


@pytest.mark.parametrize("response, reason", [(0, "尚未确认余额增加"), (faucet.TronReadonlyError("离线"), "回读失败")])
def test_sending_does_not_confirm_delivery(signed_in, monkeypatch, capsys, response, reason):
    telegram, node = signed_in
    clock = Mock()
    clock.time.return_value = 100
    clock.monotonic.side_effect = [0, 1, 100]
    monkeypatch.setattr(faucet, "time", clock)
    node.account_balance_sun.side_effect = [0, response]
    assert faucet.main([*NILE, "--claim"]) == 3
    assert reason in capsys.readouterr().err
    telegram.send_message.assert_awaited_once()


@pytest.fixture
def bot_project(provider, monkeypatch, tmp_path):
    # 使用空项目和模拟子进程，测试绝不运行真实 Bot 命令。
    root = tmp_path / "bot"
    for name in (".venv/bin/python", "botcore/management/commands/request_testnet_tokens.py"):
        path = root / name
        path.parent.mkdir(parents=True)
        path.touch()
    monkeypatch.setattr(faucet, "BOT_DIR", root)
    monkeypatch.setenv("DATABASE_URL", "fake-database")
    monkeypatch.setenv("TELEGRAM_API_HASH", "fake-application")
    monkeypatch.setenv("ENABLE_TELEGRAM_ACCOUNT_NETWORK", "1")
    run = Mock()
    # 单独计数身份预检，原有发送断言仍只统计实际发送或普通预览。
    run.identify.return_value = SimpleNamespace(
        returncode=0, stdout=f'{{"status":"ready","cooldown_key":"{faucet._identity(202)}"}}'.encode(),
    )
    def dispatch(argv, **kwargs):
        if "--cooldown-key" in argv:
            assert "--send" not in argv
            return run.identify(argv, **kwargs)
        return run(argv, **kwargs)

    monkeypatch.setattr(faucet.subprocess, "run", dispatch)
    run.return_value.returncode = 0
    provider.return_value.account_balance_sun.return_value = 0
    return run


def test_bot_preview_requests_only_local_check(bot_project, provider, capsys):
    bot_project.return_value.stdout = b'{"status":"ready"}'
    assert faucet.main([*NILE, "--bot-account", "5"]) == 0
    assert "Bot 个人账号 #5" in capsys.readouterr().out
    argv = bot_project.call_args.args[0]
    assert "--send" not in argv and "--account-id" in argv
    assert argv[argv.index("--account-id") + 1] == "5"
    env = bot_project.call_args.kwargs["env"]
    assert all(k not in env for k in ("TELEGRAM_API_HASH", "DATABASE_URL", "ENABLE_TELEGRAM_ACCOUNT_NETWORK"))
    assert not faucet.STATE_DIR.exists()
    provider.assert_not_called()


@pytest.mark.parametrize("group_id", ["zh1", "zh2"])
def test_bot_passes_chinese_group_through_all_steps(bot_project, capsys, group_id):
    args = [*NILE, "--bot-account", "5", "--group", group_id]
    bot_project.return_value.stdout = b'{"status":"ready"}'
    assert faucet.main(args) == 0
    bot_project.return_value.stdout = b'{"status":"blocked","reason":"not_member"}'
    assert faucet.main([*args, "--claim"]) == 1
    assert f"未加入 {faucet.GROUPS[group_id].name}" in capsys.readouterr().err
    assert bot_project.call_count == 2 and bot_project.identify.call_count == 1
    for call in [*bot_project.call_args_list, bot_project.identify.call_args]:
        argv = call.args[0]
        assert argv[argv.index("--group") + 1] == group_id
    assert "--send" in bot_project.call_args.args[0]
    assert not list(faucet.STATE_DIR.glob("*.until"))


@pytest.mark.parametrize("extra", [["--login"], ["--bot-account", "0"], ["--bot-account", "-1"]])
def test_reject_invalid_bot_selection(extra, bot_project):
    with pytest.raises(SystemExit):
        faucet.main([*NILE, "--bot-account", "3", *extra])
    bot_project.assert_not_called()


@pytest.mark.parametrize("extra", [
    ["--account-id", "0"], ["--account-id", "-1"], ["--account-id", "1", "--bot-account", "5"],
])
def test_reject_invalid_standalone_account_selection(extra, provider, bot_project):
    with pytest.raises(SystemExit) as error:
        faucet.main([*NILE, *extra])
    assert error.value.code == 2
    provider.assert_not_called()
    bot_project.assert_not_called()


def test_account_id_selects_standalone_for_preview_and_readonly(provider, monkeypatch):
    profile = Mock(return_value=(1, "hash", 202, "session"))
    monkeypatch.setattr("scripts.telegram_accounts.profile", profile)
    preview = faucet._parse([*NILE, "--account-id", "4"])
    assert preview.account_id == 4 and preview.bot_account is None
    assert faucet._account_key(preview) == faucet._identity(202)
    profile.assert_called_once_with(4)
    profile.reset_mock()
    assert faucet.account_cooldowns(preview) == {"trx": 0, "usdt": 0}
    profile.assert_called_once_with(4)


def test_multiple_standalone_accounts_keep_distinct_fixed_addresses_and_cooldowns(
    signed_in, monkeypatch, capsys,
):
    from scripts import telegram_accounts

    telegram, node = signed_in
    other = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
    assert telegram_accounts.save_login(
        (1234, "a" * 32), 303, "fixture-session-2", address=other, label="备用",
    ) == 2
    telegram.get_me.side_effect = [
        SimpleNamespace(id=202, bot=False, username="fixture_name"),
        SimpleNamespace(id=303, bot=False, username="fixture_name"),
    ]
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    node.account_balance_sun.side_effect = [0, 1, 0, 1]

    assert faucet.main([*NILE, "--claim"]) == 0
    assert faucet.main(["--network", "nile", "--address", other, "--account-id", "2", "--claim"]) == 0
    telegram.send_message.assert_awaited()
    assert [call.args[1] for call in telegram.send_message.await_args_list] == [
        f"!nile {ADDRESS}", f"!nile {other}",
    ]
    now = int(faucet.time.time())
    assert faucet.account_cooldowns(faucet._parse(NILE))["trx"] >= now + 86390
    second = faucet._parse(["--network", "nile", "--address", other, "--account-id", "2"])
    assert faucet.account_cooldowns(second)["trx"] >= now + 86390
    assert faucet._cooldown("nile", "trx", faucet._identity(202)).read_text()
    assert faucet._cooldown("nile", "trx", faucet._identity(303)).read_text()
    assert "备用" == next(item["label"] for item in telegram_accounts.list_accounts() if item["id"] == 2)


def test_account_two_cannot_claim_to_another_account_address(signed_in, capsys):
    from scripts import telegram_accounts

    telegram, _ = signed_in
    other = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
    telegram_accounts.save_login((1234, "a" * 32), 303, "fixture-session-2", address=other)
    assert faucet.main([*NILE, "--account-id", "2", "--claim"]) == 1
    assert "绑定不一致" in capsys.readouterr().err
    telegram.connect.assert_not_awaited()
    assert not faucet._cooldown("nile", "trx", faucet._identity(303)).exists()


def test_cli_adds_new_login_and_relogin_preserves_fixed_address(signed_in, monkeypatch, capsys):
    from scripts import telegram_account_login as login
    from scripts import telegram_accounts

    login.sign_in_password.return_value = {
        "user": SimpleNamespace(id=303, bot=False, username="fixture_name"),
        "session_string": "fixture-session-2",
    }
    monkeypatch.setattr(faucet, "getpass", Mock(side_effect=[
        "1234", "a" * 32, "+12025550124", "fixture-code", "fixture-password",
    ]))
    other = "TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q"
    assert faucet.main(["--login", "--address", other, "--label", "备用"]) == 0
    assert [(item["id"], item["address"], item["label"]) for item in telegram_accounts.list_accounts()] == [
        (1, ADDRESS, ""), (2, other, "备用"),
    ]
    # 显式重登目标账号必须由同一 Telegram 用户确认，且不改变已绑定地址。
    login.sign_in_password.return_value["user"].id = 202
    monkeypatch.setattr(faucet, "getpass", Mock(side_effect=[
        "1234", "a" * 32, "+12025550123", "fixture-code", "fixture-password",
    ]))
    assert faucet.main(["--login", "--account-id", "1", "--address", other]) == 1
    assert "不会修改账号绑定地址" in capsys.readouterr().err
    assert telegram_accounts.list_accounts()[0]["address"] == ADDRESS
    assert telegram_accounts.profile(1)[2] == 202


def test_shared_cooldown_skips_without_resolving_sender_identity(provider, bot_project, monkeypatch, capsys):
    until = int(faucet.time.time()) + 600
    faucet.STATE_DIR.mkdir(mode=0o700)
    (faucet.STATE_DIR / "telegram.until").write_text(str(until))
    bot_project.side_effect = AssertionError("共享冷却中不查询 Bot 身份")
    assert faucet.main([*NILE, "--bot-account", "7", "--claim"]) == 0
    assert "冷却" in capsys.readouterr().out
    bot_project.assert_not_called()
    assert not list(faucet.STATE_DIR.glob("account-nile-trx-*.until"))


def test_bot_send_and_shared_cooldown(bot_project, provider, monkeypatch, capsys):
    bot_project.return_value.stdout = b'{"status":"sent"}'
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    provider.return_value.account_balance_sun.side_effect = [0, 1_000_000, 0]
    assert faucet.main([*NILE, "--bot-account", "5", "--claim", "--below", "1"]) == 0
    assert "增加 1 TRX" in capsys.readouterr().out
    argv = bot_project.call_args.args[0]
    assert argv[3:] == [
        "request_testnet_tokens", "--account-id", "5", "--network", "nile",
        "--asset", "trx", "--address", ADDRESS, "--send", "--expected-account-key", faucet._identity(202),
    ]
    assert not (faucet.STATE_DIR / "telegram.key").exists()
    assert not (faucet.STATE_DIR / "telegram.enc").exists()
    assert faucet.main([*NILE, "--bot-account", "5", "--claim"]) == 0
    assert "冷却" in capsys.readouterr().out
    bot_project.assert_called_once()


def test_same_user_across_login_modes_has_one_cooldown(bot_project, signed_in, monkeypatch, capsys):
    telegram, node = signed_in
    bot_project.return_value.stdout = b'{"status":"sent"}'
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    node.account_balance_sun.side_effect = [0, 1, 0, 0, 1]
    assert faucet.main([*NILE, "--bot-account", "5", "--claim"]) == 0
    assert faucet.main([*NILE, "--claim"]) == 0
    telegram.send_message.assert_not_awaited()
    assert "冷却" in capsys.readouterr().out
    # 网络独立。重新登录、切换地址或更换本地记录编号不应重置同一账号的额度。
    assert faucet.main(["--network", "shasta", "--address", ADDRESS, "--claim"]) == 0
    telegram.send_message.assert_awaited_once()
    assert faucet.account_cooldowns(faucet._parse(NILE))["trx"] > 0
    assert faucet.account_cooldowns(faucet._parse([*NILE, "--bot-account", "7"]))["trx"] > 0
    bot_project.assert_called_once()


def test_per_account_separate_coin_timers_and_exact_expiry(bot_project, provider, monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr(faucet.time, "time", lambda: now)
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    bot_project.return_value.stdout = b'{"status":"sent"}'
    provider.return_value.account_balance_sun.side_effect = [0, 1]
    provider.return_value.token_balance.side_effect = [0, 1]
    args = [*NILE, "--bot-account", "5", "--claim"]
    item = faucet._parse(args)
    assert faucet.account_cooldowns(item) == {"trx": 0, "usdt": 0}
    bot_project.identify.assert_not_called()
    assert faucet.main(args) == 0
    assert faucet.account_cooldowns(item) == {"trx": now + 86400, "usdt": 0}
    now += 120
    assert faucet.main([*args, "--asset", "usdt"]) == 0
    assert faucet.account_cooldowns(item) == {"trx": now + 86280, "usdt": now + 86400}
    first = bot_project.identify.return_value
    bot_project.identify.return_value = SimpleNamespace(
        returncode=0, stdout=f'{{"status":"ready","cooldown_key":"{faucet._identity(303)}"}}'.encode(),
    )
    assert faucet.account_cooldowns(item) == {"trx": 0, "usdt": 0}
    bot_project.identify.return_value = first
    now += 86280
    assert faucet.account_cooldowns(item) == {"trx": 0, "usdt": now + 120}
    now += 120
    assert faucet.account_cooldowns(item) == {"trx": 0, "usdt": 0}


@pytest.mark.parametrize("output", [b'{"status":"ready"}', b'{"status":"ready","cooldown_key":"../invalid"}'])
def test_missing_identity_never_sends(bot_project, output):
    bot_project.identify.return_value.stdout = output
    assert faucet.main([*NILE, "--bot-account", "5", "--claim"]) == 1
    bot_project.assert_not_called()
    assert not list(faucet.STATE_DIR.glob("*.until"))


def test_scheduled_claim_refuses_replaced_standalone_login(signed_in, capsys):
    telegram, _ = signed_in
    assert faucet.main([*BOTH, "--claim", "--expected-account-key", faucet._identity(303)]) == 1
    assert "发送账号已更换" in capsys.readouterr().err
    telegram.connect.assert_not_awaited()
    assert not list(faucet.STATE_DIR.glob("*.until"))


def test_scheduled_claim_refuses_changed_bot_login(bot_project, provider):
    provider.return_value.token_balance.return_value = 0
    assert faucet.main([*BOTH, "--bot-account", "5", "--claim", "--expected-account-key", faucet._identity(303)]) == 1
    bot_project.identify.assert_called_once()
    bot_project.assert_not_called()


def test_bot_explicit_rejection_and_limit(bot_project, monkeypatch, capsys):
    monkeypatch.setenv("ENABLE_TELEGRAM_ACCOUNT_NETWORK", "0")
    bot_project.return_value.stdout = b'{"status":"blocked","reason":"account"}'
    bot_project.return_value.stderr = b"private-data"
    args = [*NILE, "--bot-account", "5", "--claim"]
    assert faucet.main(args) == 1
    assert "private-data" not in capsys.readouterr().err
    assert bot_project.call_args.kwargs["env"]["ENABLE_TELEGRAM_ACCOUNT_NETWORK"] == "0"
    assert not (faucet.STATE_DIR / "nile-trx.until").exists()
    bot_project.return_value.stdout = b'{"status":"limited","seconds":60}'
    assert faucet.main(args) == 1
    assert faucet.main(args) == 0
    assert bot_project.call_count == 2


@pytest.mark.parametrize("mode", ["timeout", "bad_json", "unknown", "exit"])
def test_bot_uncertain_result_keeps_cooldown(bot_project, capsys, mode):
    if mode == "timeout":
        bot_project.side_effect = faucet.subprocess.TimeoutExpired("private-data", 1)
    elif mode == "bad_json":
        bot_project.return_value.stdout = b"private-data"
    else:
        bot_project.return_value.stdout = b'{"status":"unknown"}'
        if mode == "exit":
            bot_project.return_value.returncode = 1
    args = [*NILE, "--bot-account", "5", "--claim"]
    assert faucet.main(args) == 3
    assert "private-data" not in capsys.readouterr().err
    assert faucet.main(args) == 0
    bot_project.assert_called_once()


BOTH = [*NILE, "--asset", "both"]


@pytest.mark.parametrize("reason, notice", [
    ("username_required", "请先在 Telegram 设置中添加用户名"),
    ("group_muted", "当前账号在目标群组无法发言"),
    ("group_mismatch", "目标群身份不匹配"),
    ("not_member", "未加入"),
    ("access_denied", "发送前拒绝了访问"),
    ("write_denied", "明确拒绝了本次群消息"),
    ("user_banned_in_channel", "在公开群组发言（USER_BANNED_IN_CHANNEL）"),
    ("chat_restricted", "当前群组发言（CHAT_RESTRICTED）"),
    ("chat_send_plain_forbidden", "禁止发送文字消息（CHAT_SEND_PLAIN_FORBIDDEN）"),
])
def test_bot_reports_group_failure_without_second_message(bot_project, provider, capsys, reason, notice):
    provider.return_value.token_balance.return_value = 0
    bot_project.return_value.stdout = f'{{"status":"blocked","reason":"{reason}"}}'.encode()
    assert faucet.main([*BOTH, "--bot-account", "5", "--claim"]) == 1
    assert notice in capsys.readouterr().err
    bot_project.assert_called_once()
    assert not list(faucet.STATE_DIR.glob("*.until"))


@pytest.mark.parametrize("name, aliases", [
    (None, None), (" ", []), ("", [SimpleNamespace(active=False, username="inactive_alias")]),
    (None, [SimpleNamespace(active=True, username=" ")]),
])
def test_username_required_before_group_lookup(signed_in, capsys, name, aliases):
    telegram, _ = signed_in
    user = telegram.get_me.return_value
    user.username, user.usernames, user.first_name = name, aliases, "private-display-name"
    assert faucet.main([*BOTH, "--claim"]) == 1
    assert capsys.readouterr().err.strip() == "TRX " + faucet.GROUP_CHECKS["username_required"]
    telegram.get_entity.assert_not_awaited()
    telegram.send_message.assert_not_awaited()
    assert not list(faucet.STATE_DIR.glob("*.until"))


@pytest.mark.parametrize("flag, until", [
    ("view_messages", None), ("send_messages", 0), ("send_plain", datetime(1970, 1, 1)),
    ("send_plain", datetime.fromtimestamp(0, UTC)), ("send_messages", datetime.now(UTC) + timedelta(days=1)),
])
def test_active_personal_mute_blocks_sending(signed_in, capsys, flag, until):
    telegram, _ = signed_in
    telegram.get_entity.return_value.banned_rights = SimpleNamespace(until_date=until, **{flag: True})
    assert faucet.main([*BOTH, "--claim"]) == 1
    assert capsys.readouterr().err.strip() == "TRX " + faucet.GROUP_CHECKS["group_muted"]
    telegram.send_message.assert_not_awaited()
    assert not list(faucet.STATE_DIR.glob("*.until"))


@pytest.mark.parametrize("rights", [
    SimpleNamespace(send_media=True, until_date=0),
    SimpleNamespace(send_plain=True, until_date=datetime.now(UTC) - timedelta(days=1)),
    SimpleNamespace(send_messages=True, until_date=100),
])
def test_active_alias_and_no_current_personal_mute(signed_in, monkeypatch, rights):
    telegram, node = signed_in
    user = telegram.get_me.return_value
    user.username = None
    user.usernames = [SimpleNamespace(active=True, username="active_alias")]
    group = telegram.get_entity.return_value
    group.default_banned_rights = SimpleNamespace(send_plain=True, until_date=0)
    group.banned_rights = rights
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    node.account_balance_sun.side_effect = [0, 1]
    assert faucet.main([*NILE, "--claim"]) == 0
    telegram.send_message.assert_awaited_once()


def test_mute_after_trx_preserves_first_cooldown_and_balance_check(signed_in, monkeypatch, capsys):
    telegram, node = signed_in
    group = telegram.get_entity.return_value
    muted = SimpleNamespace(**vars(group), banned_rights=SimpleNamespace(send_plain=True, until_date=0))
    telegram.get_entity.side_effect = [group, muted]
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    node.account_balance_sun.side_effect = [0, 2_000_000_000]
    assert faucet.main([*BOTH, "--claim"]) == 1
    report = capsys.readouterr()
    assert "观察到余额增加 2000 TRX，来源未核实。" in report.out
    assert report.err.strip() == "USDT " + faucet.GROUP_CHECKS["group_muted"]
    telegram.send_message.assert_awaited_once_with(group, f"!nile {ADDRESS}", parse_mode=None, link_preview=False)
    assert faucet._cooldown("nile", "trx", faucet._identity(202)).exists()
    assert not faucet._cooldown("nile", "usdt", faucet._identity(202)).exists()


@pytest.mark.parametrize("error_type,reason", [
    ("UserBannedInChannelError", "user_banned_in_channel"),
    ("ChatRestrictedError", "chat_restricted"),
    ("ChatSendPlainForbiddenError", "chat_send_plain_forbidden"),
    ("ChatWriteForbiddenError", "write_denied"),
])
def test_standalone_send_denial_stops_both(signed_in, capsys, error_type, reason):
    from telethon import errors

    telegram, _ = signed_in
    telegram.send_message.side_effect = getattr(errors, error_type)(request=None)
    assert faucet.main([*BOTH, "--claim"]) == 1
    assert capsys.readouterr().err.strip() == "TRX " + faucet.SEND_DENIALS[reason]
    telegram.send_message.assert_awaited_once()
    assert not list(faucet.STATE_DIR.glob("*.until"))


def test_group_lookup_denial_is_not_a_sending_restriction(signed_in, capsys):
    from telethon import errors

    telegram, _ = signed_in
    telegram.get_entity.side_effect = errors.UserBannedInChannelError(request=None)
    assert faucet.main([*BOTH, "--claim"]) == 1
    assert capsys.readouterr().err.strip() == "TRX Telegram 在发送前拒绝了访问，未发送。"
    telegram.send_message.assert_not_awaited()


def test_both_preview_and_readonly(provider, capsys):
    assert faucet.main(BOTH) == 0
    output = capsys.readouterr().out
    assert f"!nile {ADDRESS}" in output and f"!nile_usdt {ADDRESS}" in output
    provider.assert_not_called()
    node = provider.return_value
    node.account_balance_sun.return_value = 1
    node.token_balance.return_value = 2
    assert faucet.main([*BOTH, "--check"]) == 0
    node.account_balance_sun.assert_called_once_with(ADDRESS)
    node.token_balance.assert_called_once_with("TXYZopYRdj2D9XRtbG411XZZ3kM5VkAeBf", ADDRESS)
    assert not faucet.STATE_DIR.exists()


def test_both_rejects_shared_threshold(provider):
    with pytest.raises(SystemExit) as error:
        faucet.main([*BOTH, "--claim", "--below", "10"])
    assert error.value.code == 2
    provider.assert_not_called()


def test_both_send_before_waiting_for_balances(bot_project, provider, monkeypatch):
    bot_project.return_value.stdout = b'{"status":"sent"}'
    node = provider.return_value

    def balance(*_):
        # 两条指令都已发出才模拟到账，避免先等待 TRX 才申请 USDT。
        return 1_000_000 if bot_project.call_count == 2 else 0

    def advance(seconds):
        assert bot_project.call_count == 2
        clock.monotonic.return_value += seconds

    node.account_balance_sun.side_effect = node.token_balance.side_effect = balance
    clock = Mock()
    clock.time.return_value = 100
    clock.monotonic.return_value = 0
    clock.sleep.side_effect = advance
    monkeypatch.setattr(faucet, "time", clock)
    args = [*BOTH, "--bot-account", "5", "--claim"]
    assert faucet.main(args) == 0
    assert faucet.main(args) == 0
    commands = [call.args[0] for call in bot_project.call_args_list]
    assert [argv[argv.index("--asset") + 1] for argv in commands] == ["trx", "usdt"]
    assert all("--send" in argv and argv[argv.index("--address") + 1] == ADDRESS for argv in commands)
    assert node.account_balance_sun.call_count >= 2 and node.token_balance.call_count >= 2


@pytest.mark.parametrize("reply, code", [
    (b'{"status":"blocked"}', 1), (b'{"status":"limited","seconds":60}', 1), (b'{"status":"unknown"}', 3),
])
def test_both_stops_after_first_failure(bot_project, provider, reply, code):
    provider.return_value.token_balance.return_value = 0
    bot_project.return_value.stdout = reply
    assert faucet.main([*BOTH, "--bot-account", "5", "--claim"]) == code
    bot_project.assert_called_once()
    assert "trx" in bot_project.call_args.args[0]
    assert not (faucet.STATE_DIR / "nile-usdt.until").exists()


def test_both_skips_only_asset_in_cooldown(signed_in, monkeypatch):
    telegram, node = signed_in
    (faucet.STATE_DIR / "nile-trx.until").write_text(str(int(faucet.time.time()) + 3600))
    node.token_balance.side_effect = [0, 1_000_000]
    monkeypatch.setattr(faucet.time, "sleep", lambda _: None)
    assert faucet.main([*BOTH, "--claim"]) == 0
    telegram.send_message.assert_awaited_once_with(
        telegram.get_entity.return_value, f"!nile_usdt {ADDRESS}", parse_mode=None, link_preview=False,
    )
