"""Nile 单向同步策略。由 Mac 上固定安装的副本调用，绝不检出或执行待同步代码。"""

import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import PurePosixPath

SOURCE = "shiyi-work/nile"
TARGET = "shiyi-log/nile"
IDS = {SOURCE: 1503369818, TARGET: 1515404068}
REVIEW_APP = 6141786
MIRROR = f"repos/{TARGET}"


class Stop(RuntimeError):
    """安全前提不满足，需要检查后再运行。"""


def require(condition, message):
    if not condition:
        raise Stop(message)


def head(api, repo):
    info = api(f"repos/{repo}")
    require(
        info["id"] == IDS[repo] and info["full_name"] == repo
        and info["default_branch"] == "main" and not info["archived"]
        and info["visibility"] == "public" and info["fork"] == (repo == TARGET)
        and (repo == SOURCE or (info.get("parent") or {}).get("id") == IDS[SOURCE]),
        "仓库身份、可见性或 Fork 关系不匹配",
    )
    branch = api(f"repos/{repo}/branches/main")
    sha = branch["commit"]["sha"]
    require(branch["name"] == "main" and branch["protected"]
            and re.fullmatch("[a-f0-9]{40}", sha), "主分支保护或提交异常")
    return sha


def check_text(data):
    # 无法审核的二进制、归档和密钥材料一律停止，日志不回显匹配内容。
    require(len(data) <= 4_000_000 and b"\0" not in data, "存在二进制或过大的对象")
    text = data.decode("utf-8")
    # 钱包示例用 startswith 比较 PEM 头。只忽略这个没有正文的字节串判断。
    text = re.sub(r"""\.startswith\(b(["'])-{5}BEGIN [A-Z ]*PRIVATE KEY-{5}\1\)""", "", text)
    require(not re.search(
        r"-{5}BEGIN [^-\n]*PRIVATE KEY|"
        r"(?im:[\"']?(?:private[_-]?key|mnemonic|seed_phrase)[\"']?[ \t]*[:=][ \t]*[\"']?[a-zA-Z\d+/]{32,})|"
        r"LS0tLS1CRUdJTi[0-9a-zA-Z+/]{18,}|^version https://git-lfs.github.com/spec/",
        text, re.MULTILINE,
    ), "出站内容需要本机人工审查")


def inspect_history(directory, old, new):
    """检查区间中每次提交的消息和对象，包括后来删除的文件。"""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=directory, timeout=60)

    require(git("merge-base", old, new).strip().decode() == old, "个人 main 领先或分叉")
    # 逐提交核对路径，避免已有对象改名时被 rev-list --objects 去重。
    checked = set()
    for commit in git("rev-list", f"{old}..{new}").splitlines():
        check_text(git("cat-file", "commit", commit))
        for row in git("ls-tree", "-r", "-z", commit).split(b"\0"):
            if not row:
                continue
            entry, name = row.split(b"\t", 1)
            mode, kind, oid = entry.split()
            path = PurePosixPath(name.decode().lower())
            require(kind == b"blob" and mode in (b"100644", b"100755")
                    and not re.search(r"\.(pem|key|pfx|p12|enc|session|jks)(\.|$)", path.name)
                    and not set(path.parts).intersection(
                        {".ssh", ".env", "credentials", "wallets", "pem", "id_rsa", "id_ed25519"}
                    ), "含有不可同步的文件类型或路径")
            if oid not in checked:
                check_text(git("cat-file", "blob", oid))
                checked.add(oid)


def inspect_range(old, new):
    with tempfile.TemporaryDirectory() as directory:
        subprocess.run(["git", "init", "--bare", "--quiet", directory], check=True)
        subprocess.run(
            ["git", "-c", "credential.helper=", "fetch", "--quiet", "--no-tags",
             f"https://github.com/{SOURCE}.git", "refs/heads/main"],
            cwd=directory, check=True, timeout=120,
        )
        fetched = subprocess.check_output(["git", "rev-parse", "FETCH_HEAD"], cwd=directory)
        require(fetched.decode().strip() == new, "检查时组织 main 已更新")
        inspect_history(directory, old, new)


def current_review(run, pr, events):
    """同一提交重开 PR 时，不接受归属不明或早于本次 PR 的结果。"""
    if not run.get("started_at") or run["head_sha"] != pr["head"]["sha"]:
        return False
    started = datetime.fromisoformat(run["started_at"])
    if started < datetime.fromisoformat(pr["created_at"]):
        return False
    # GitHub 时间戳只有秒精度，重开同秒的记录也不能证明先后顺序。
    if any(e["event"] in ("reopened", "head_ref_force_pushed", "base_ref_changed")
           and started <= datetime.fromisoformat(e["created_at"]) for e in events):
        return False
    links = run.get("pull_requests") or []
    return any(link["number"] == pr["number"] and link["head"]["sha"] == pr["head"]["sha"]
               for link in links)


def review_events(api, number):
    events = []
    for page in range(1, 11):
        batch = api(f"{MIRROR}/issues/{number}/events?per_page=100&page={page}")
        events.extend(batch)
        if len(batch) < 100:
            return events
    raise Stop("无法完整核对同步 PR 事件")


def sync_branch(new):
    return f"codex/sync-nile-{new}"


def prepare_branch(api, new):
    # 跨仓来源的检查可能没有关联 PR。用个人仓库内的固定引用保留检查归属。
    branch = sync_branch(new)
    ref = f"refs/heads/{branch}"
    matches = api(f"{MIRROR}/git/matching-refs/heads/{branch}")
    existing = [r for r in matches if r["ref"] == ref]
    created = existing[0] if existing else api(
        f"{MIRROR}/git/refs", method="POST", data={"ref": ref, "sha": new}
    )
    require(created["ref"] == ref and created["object"]["sha"] == new, "临时分支已变更")
    return branch


def accepted_check(api, number, old, new):
    branch = sync_branch(new)

    pr = api(f"{MIRROR}/pulls/{number}")
    require(pr["number"] == number and pr["state"] == "open" and not pr["draft"]
            and all(pr[side]["ref"] == ref and pr[side]["repo"]["id"] == IDS[TARGET]
                    and pr[side]["sha"] == sha
                    for side, ref, sha in (("head", branch, new), ("base", "main", old))),
            "同步 PR 的状态或源、目标发生变化")
    checks = api(f"{MIRROR}/commits/{new}/check-runs?check_name=PR%20Agent%20-%20Review")
    runs = [c for c in checks["check_runs"] if c["app"]["id"] == REVIEW_APP
            and c["name"] == "PR Agent - Review" and c["head_sha"] == new]
    if runs:
        latest = max(runs, key=lambda c: c["id"])
        if latest["status"] == "completed" and current_review(latest, pr, review_events(api, number)):
            report = latest["output"].get("text") or ""
            neutral = (latest["conclusion"] == "neutral" and "未发现重大问题" in report
                       and "未发现安全隐患" in report)
            require((latest["conclusion"] == "success" or neutral)
                    and not re.search(r"changes required|request changes|需要修改|阻断", report, re.I)
                    and latest["output"]["annotations_count"] == 0,
                    "个人 PR Agent 检查未通过")
            if pr["mergeable"] and pr["mergeable_state"] == "clean":
                return latest["id"]
    return None


def review(api, old, new):
    branch = prepare_branch(api, new)
    prs = api(f"{MIRROR}/pulls?state=open&base=main&head=shiyi-log:{branch}")
    require(len(prs) <= 1, "存在多个同步 PR")
    pr = prs[0] if prs else api(f"{MIRROR}/pulls", method="POST", data={
        "head": branch, "base": "main", "maintainer_can_modify": False,
        "title": f"同步组织 main 到个人镜像 {new[:10]}",
        "body": "仅在个人 PR Agent 检查完成后快进到组织原提交。请勿手动合并。",
    })
    number = int(pr["number"])
    print(f"https://github.com/{TARGET}/pull/{number}", flush=True)
    for _ in range(36):
        review_id = accepted_check(api, number, old, new)
        if review_id is not None:
            return number, review_id
        time.sleep(10)
    raise Stop("个人 PR 审查超时")


def reconcile(api, inspect_range, *, apply=False, cleanup=None):
    new, old = head(api, SOURCE), head(api, TARGET)
    if old == new:
        return new
    inspect_range(old, new)
    if not apply:
        return None
    number, review_id = review(api, old, new)
    require(head(api, TARGET) == old and head(api, SOURCE) == new, "审查期间主分支已变更")
    require(accepted_check(api, number, old, new) == review_id, "快进前 PR 或审查已变更")
    api(f"{MIRROR}/git/refs/heads/main", method="PATCH", data={"sha": new, "force": False})
    require(head(api, TARGET) == new and head(api, SOURCE) == new, "快进后两端不一致")
    print(f"镜像 PR #{number} 已快进到 {new}")
    if cleanup:
        for _ in range(6):
            pr = api(f"{MIRROR}/pulls/{number}")
            if pr["merged"] and pr["merge_commit_sha"] == new:
                require(pr["head"]["sha"] == new and pr["head"]["ref"] == sync_branch(new)
                        and pr["head"]["repo"]["id"] == IDS[TARGET], "合并后临时分支发生变化")
                cleanup(new)
                break
            time.sleep(5)
        else:
            raise Stop("未确认 PR 合并记录，保留临时分支")
    return new
