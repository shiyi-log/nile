"""仅在组织受保护的 main 上按指定版本和提交运行。"""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tomllib

from tools.release import (
    SHA, SOURCE, TARGET, Release, check_files, check_main, digest, ensure_tag, mirror, publish,
    releases, source, stage, tag_object, version,
)
from tools.release_api import GitHub
from tools.release_package import verify_archive
from tools.sync_main import IDS, Stop, require

ROOT = f"repos/{SOURCE}"
RUNS = f"https://github.com/{SOURCE}/actions/runs/"


def project(tag, sha):
    number, kind, seq = version(tag)
    suffix = {"alpha": "a", "beta": "b", "rc": "rc"}
    expected = number + (suffix[kind] + seq if kind else "")
    py = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    packages = tomllib.loads(Path("uv.lock").read_text())["package"]
    locked = [p["version"] for p in packages if p["name"] == py["name"]]
    web = json.loads(Path("frontend/package.json").read_text())
    require(py["version"] == expected and locked == [expected] and web["version"] == tag[1:],
            "版本与 pyproject.toml、uv.lock 或前端不符")
    first = Path("CHANGELOG.md").read_text().split("\n## ", 2)
    require(len(first) > 1 and first[1].partition("\n")[0] == tag, "首条更新记录与版本不符")
    body = first[1].partition("\n")[2].strip()
    require(body, "缺少本版更新记录")
    body += (f"\n\n[发布提交](https://github.com/{SOURCE}/commit/{sha}) · "
             f"[安装与部署](https://github.com/{SOURCE}/blob/{tag}/README.md)\n\n"
             f"下载 `nile-{tag}.tar.gz` 和 `SHA256SUMS`，运行 `shasum -a 256 -c SHA256SUMS` 后解压。")
    return Release(tag, sha, "Nile Faucet " + tag, body, bool(kind))


def manifest(release, draft, files, run):
    package = release.package
    data = files[package]
    checksum = digest(data)
    doc = dict(
        schemaVersion=1, project="nile", repository=SOURCE, version=release.tag[1:],
        tag=release.tag, revision=release.sha, releaseId=str(draft["id"]),
        draft=False, prerelease=release.prerelease,
        channel="prerelease" if release.prerelease else "stable",
        assets={"docker": [dict(name=package, path=package, size=len(data), sha256=checksum)]},
        checksums=dict(name="SHA256SUMS", sha256=digest(files["SHA256SUMS"]), entries={package: checksum}),
        verificationSource=RUNS + str(run),
    )
    return (json.dumps(doc, indent=2) + "\n").encode()


def saved_build(api, tag, sha):
    """只复用同仓、同工作流、同一 main 提交已完成全套测试的构建。"""
    name = f"nile-{tag}-{sha}"
    items = api(f"{ROOT}/actions/artifacts?name={name}&per_page=100")
    require(items["total_count"] == len(items["artifacts"]), "同名构建过多，需核查")
    result = None
    for artifact in items["artifacts"]:
        run_id = artifact["workflow_run"]["id"]
        run = api(f"{ROOT}/actions/runs/{run_id}")
        if not (run["head_sha"] == sha and run["head_branch"] == "main"
                and run["head_repository"]["id"] == IDS[SOURCE] and run["event"] == "workflow_dispatch"
                and run["path"] == ".github/workflows/release.yml" and artifact["name"] == name):
            continue
        jobs = api(f"{ROOT}/actions/runs/{run_id}/jobs?filter=latest&per_page=100")["jobs"]
        tests = [j for j in jobs if j["name"].endswith(" / Nile CI")]
        require(result is None and not artifact["expired"] and len(tests) == 1
                and tests[0]["head_sha"] == sha and tests[0]["conclusion"] == "success"
                and tests[0]["steps"] and all(s["conclusion"] == "success" for s in tests[0]["steps"]),
                "已有构建过期、重复或未通过完整验证，请核查原运行")
        result = run_id, artifact["id"]
    return result


def plan(api, tag, sha):
    oid = tag_object(api, SOURCE, tag, sha)
    record = releases(api, SOURCE).get(tag)
    if record and not record["draft"]:
        source(api, tag, sha, record)
        return {"mode": "published"}
    release = project(tag, sha)
    # tag_object 已逐层核对最终提交。附注标签的对象 ID 与提交 SHA 不同。
    check_main(api, sha, pinned=oid is not None)
    require(tag_object(api, TARGET, tag, sha) is None and not releases(api, TARGET).get(tag),
            "组织发布前个人仓库已有同名标签或版本")
    if record:
        release.check(record, draft=True)
    previous = saved_build(api, tag, sha)
    if previous:
        return {"mode": "resume", "run": previous[0], "artifact": previous[1]}
    require(not oid and not record, "已有标签或草稿，找不到原构建，禁止重建")
    return {"mode": "build"}


def publish_source(api, tag, sha, folder, run):
    release = project(tag, sha)
    require(run.isdecimal() and int(run) > 0, "无效的构建编号")
    require({p.name for p in folder.iterdir()} == {release.package, "SHA256SUMS"}
            and all(p.is_file() and not p.is_symlink() for p in folder.iterdir()), "构建附件不符")
    files = {name: (folder / name).read_bytes() for name in (release.package, "SHA256SUMS")}
    verify_archive(files[release.package], tag, sha)
    require(files["SHA256SUMS"] == f"{digest(files[release.package])}  {release.package}\n".encode(),
            "构建摘要不符")
    record = releases(api, SOURCE).get(tag)
    if record and not record["draft"]:
        _, _, published = source(api, tag, sha, record)
        require(files.items() <= published.items(), "已发布的版本与本次构建不同")
        return
    if record:
        release.check(record, draft=True)
    oid = tag_object(api, SOURCE, tag, sha)
    main = check_main(api, sha, pinned=oid is not None)
    require(tag_object(api, TARGET, tag, sha) is None, "发布前个人标签已存在")
    original = oid if oid is not None else sha
    ensure_tag(api, SOURCE, release, original)
    draft = stage(api, SOURCE, release, record)
    files["manifest.json"] = manifest(release, draft, files, run)
    check_files(release, files, draft["id"], checkout=True)
    publish(api, SOURCE, release, draft, files, original,
            latest=not release.prerelease, expected_main=main)


def main(command):
    env = os.environ
    tag, sha = env["RELEASE_TAG"], env["RELEASE_SHA"]
    version(tag)
    require(SHA.fullmatch(sha), "必须提供完整提交 SHA")
    require(env["GITHUB_REPOSITORY"] == SOURCE and env["GITHUB_REPOSITORY_ID"] == str(IDS[SOURCE])
            and env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true"
            and subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == env["GITHUB_SHA"],
            "只能从组织受保护的 main 运行")
    api = GitHub(env["GH_TOKEN"], SOURCE if command == "publish" else None)
    if command in ("plan", "publish"):
        require(sha == env["GITHUB_SHA"], "发布 SHA 与本次运行不一致")
        if command == "plan":
            with Path(env["GITHUB_OUTPUT"]).open("a") as outputs:
                for k, v in plan(api, tag, sha).items():
                    print(f"{k}={v}", file=outputs)
        else:
            publish_source(api, tag, sha, Path(env["RUNNER_TEMP"]) / "package", env["BUILD_RUN"])
        return
    require(command == "mirror", "未知发布操作")
    # 独立的 Mac 同步服务消费组织已发布的不可变版本。Actions 无个人仓库写权限。
    for _ in range(30):
        if mirror(api, tag, sha):
            return
        print("等待 Mac 服务同步已发布版本", flush=True)
        time.sleep(30)
    raise Stop("镜像等待超时，请检查 Mac 服务并单独补跑 mirror")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Stop as exc:
        sys.exit(f"::error::{exc}")
