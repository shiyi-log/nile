"""专用 Mac 上的独立安装副本。仅处理组织已经发布的不可变版本。"""

import fcntl
import json
import os
from pathlib import Path
import sys
import time


if __name__ == "__main__":
    os.umask(0o077)
    BASE = Path.home() / "Library/Application Support/shiyi-work/nile-main-sync"
    if not sys.flags.isolated or Path(__file__).resolve() != BASE / "tools/sync_release.py":
        sys.exit("只能以隔离模式运行经审查的本机副本")
    sys.path.insert(0, str(BASE))

from tools.release import SOURCE, TARGET, digest, mirror, releases
from tools.release_api import GitHub
from tools.sync_main import Stop, require


def fingerprint(record):
    """忽略下载计数。发布说明可以修改，同样需要触发复查。"""
    if not record:
        return None
    fields = ("id", "name", "body", "target_commitish", "draft", "prerelease", "immutable")
    entries = sorted((a["id"], a["name"], a["size"], a["state"], a["digest"]) for a in record["assets"])
    return digest(json.dumps(([record[k] for k in fields], entries)).encode())


def sync(api, state_file, *, only=None):
    upstream, personal = releases(api, SOURCE), releases(api, TARGET)
    known = json.loads(state_file.read_text()) if state_file.exists() else {}
    if only:
        require(only in upstream and upstream[only]["immutable"], "仅可补跑组织的不可变版本")
    for tag, original in reversed(upstream.items()):
        if original["draft"] or not original["immutable"] or (only and tag != only):
            continue
        other = personal.get(tag)
        stamp = [fingerprint(original), fingerprint(other)]
        if not only and other and other["immutable"] and known.get(tag) == stamp:
            continue
        require(mirror(api, tag, original["target_commitish"], apply=True), "镜像未完成")
        # 记录已经实际下载校验的一对不可变版本。新发布时下一轮再确认并记录。
        if other and other["immutable"]:
            known[tag] = stamp
            temp = state_file.with_suffix(".tmp")
            temp.write_text(json.dumps(known))
            temp.replace(state_file)


def run():
    # 本机现有签名服务仅向此进程签发个人 Fork 的短时内容写权限。
    import worker

    require(len(sys.argv) in (1, 2), "可选参数仅为待补跑的版本标签")
    with (BASE / "release.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        token = worker.get_token(contents_only=True)
        try:
            api = GitHub(token, TARGET)
            sync(api, BASE / "verified-releases.json", only=sys.argv[1] if len(sys.argv) == 2 else None)
        finally:
            worker.request(token, "installation/token", "DELETE")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(time.strftime("%FT%T"), type(exc).__name__, str(exc) if isinstance(exc, Stop) else "",
              flush=True)
        sys.exit(1)
