"""组织发布和个人镜像共用的标签、草稿、附件及校验规则。"""

import hashlib
import json
import re
from dataclasses import dataclass

from tools.release_package import verify_archive
from tools.sync_main import SOURCE, TARGET, Stop, check_text, head, require

NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = re.compile(rf"v({NUMBER}\.{NUMBER}\.{NUMBER})(?:-(alpha|beta|rc)\.({NUMBER}))?")
SHA = re.compile(r"[0-9a-f]{40}")


def version(tag):
    match = VERSION.fullmatch(tag)
    require(match and len(tag) <= 64, "版本应为 vX.Y.Z 或 vX.Y.Z-beta.N 等预发布版本")
    return match.groups()


def digest(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Release:
    tag: str
    sha: str
    title: str
    body: str
    prerelease: bool

    def __post_init__(self):
        _, stage, _ = version(self.tag)
        require(SHA.fullmatch(self.sha) and self.prerelease is bool(stage), "提交或预发布状态无效")
        require(self.title and self.body, "缺少标题或发布说明")
        check_text(self.title.encode())
        check_text(self.body.encode())

    @property
    def package(self):
        return f"nile-{self.tag}.tar.gz"

    @property
    def metadata(self):
        return dict(tag_name=self.tag, target_commitish=self.sha, name=self.title,
                    body=self.body, prerelease=self.prerelease)

    def check(self, record, *, draft):
        require(all(record[k] == v for k, v in self.metadata.items()), "Release 元数据不匹配")
        require(record["draft"] is draft, "Release 状态发生变化")
        if not draft:
            require(record["immutable"] and record["published_at"], "未确认不可变发布")


def releases(api, repo):
    result = {}
    for page in range(1, 101):
        batch = api(f"repos/{repo}/releases?per_page=100&page={page}")
        for record in batch:
            tag = record["tag_name"]
            require(tag not in result, "同名 Release 或草稿冲突")
            result[tag] = record
        if len(batch) < 100:
            return result
    raise Stop("无法完整列出 Release")


def tag_object(api, repo, tag, sha):
    """返回原始对象 ID，保留附注标签的签名及完整对象链。"""
    version(tag)
    refs = api(f"repos/{repo}/git/matching-refs/tags/{tag}")
    matches = [r["object"] for r in refs if r["ref"] == f"refs/tags/{tag}"]
    if not matches:
        return None
    require(len(matches) == 1, "标签引用不唯一")
    obj = matches[0]
    original = obj["sha"]
    for _ in range(8):
        require(SHA.fullmatch(obj["sha"]), "标签对象无效")
        if obj["type"] == "commit":
            require(obj["sha"] == sha, "同名标签指向不同提交")
            return original
        require(obj["type"] == "tag", "不支持的 Git 对象")
        annotated = api(f"repos/{repo}/git/tags/{obj['sha']}")
        require(annotated["sha"] == obj["sha"], "附注标签不匹配")
        check_text(json.dumps(annotated, ensure_ascii=False).encode())
        obj = annotated["object"]
    raise Stop("附注标签层级过深")


def ensure_tag(api, repo, release, oid):
    """只创建缺失引用。轻量标签和指向同一提交的附注标签不可互换。"""
    current = tag_object(api, repo, release.tag, release.sha)
    if current is not None:
        require(current == oid, "标签对象冲突，保留原标签")
        return
    api(f"repos/{repo}/git/refs", method="POST",
        data={"ref": f"refs/tags/{release.tag}", "sha": oid})
    require(tag_object(api, repo, release.tag, release.sha) == oid, "新标签对象不符")


def check_main(api, sha, *, pinned):
    require(SHA.fullmatch(sha), "发布提交应为完整 SHA")
    main = head(api, SOURCE)
    require(main == head(api, TARGET), "两端主分支尚未对齐")
    if main != sha:
        require(pinned, "创建标签前主线已更新")
        diff = api(f"repos/{SOURCE}/compare/{sha}...{main}?per_page=1")
        require(diff["status"] == "ahead" and diff["merge_base_commit"]["sha"] == sha,
                "发布提交不在组织主线")
    return main


def stable_number(tag):
    number, stage, _ = version(tag)
    require(not stage, "最新稳定版标签异常")
    return tuple(map(int, number.split(".")))


def read_assets(api, repo, record, release, *, partial=False):
    wanted = {release.package, "SHA256SUMS", "manifest.json"}
    assets = record["assets"]
    names = {a["name"] for a in assets}
    require(len(names) == len(assets) and names <= wanted and (partial or names == wanted),
            "附件缺失、重复或出现额外文件")
    files = {}
    for asset in assets:
        require(asset["state"] == "uploaded" and 0 < asset["size"] <= 8 * 1024 * 1024,
                "附件未完成上传或大小异常")
        data = api.download(repo, asset["id"])
        require(len(data) == asset["size"] and asset["digest"] == "sha256:" + digest(data),
                "附件大小或 SHA256 不匹配")
        files[asset["name"]] = data
    return files


def check_files(release, files, source_id, *, checkout=False):
    name = release.package
    require(set(files) == {name, "SHA256SUMS", "manifest.json"}, "附件清单不符")
    verify_archive(files[name], release.tag, release.sha if checkout else None)
    checksum = digest(files[name])
    require(files["SHA256SUMS"] == f"{checksum}  {name}\n".encode(), "SHA256SUMS 不符")
    check_text(files["manifest.json"])
    doc = json.loads(files["manifest.json"])
    require(doc["schemaVersion"] == 1 and doc["repository"] == SOURCE and doc["project"] == "nile"
            and doc["releaseId"] == str(source_id) and doc["revision"] == release.sha
            and doc["version"] == release.tag[1:] and doc["tag"] == release.tag
            and doc["draft"] is False and doc["prerelease"] == release.prerelease
            and doc["channel"] == ("prerelease" if release.prerelease else "stable")
            and doc["assets"] == {"docker": [dict(name=name, path=name, size=len(files[name]), sha256=checksum)]}
            and doc["checksums"] == dict(name="SHA256SUMS", sha256=digest(files["SHA256SUMS"]),
                                         entries={name: checksum}), "组织发布清单不匹配")


def stage(api, repo, release, record):
    if not record:
        record = api(f"repos/{repo}/releases", method="POST", data=dict(release.metadata, draft=True))
    release.check(record, draft=True)
    return record


def publish(api, repo, release, draft, files, oid, *, latest, expected_main):
    """只追加缺少的附件。中途失败后重新读取远端，绝不覆盖。"""
    path = f"repos/{repo}/releases/{draft['id']}"
    release.check(draft, draft=True)
    existing = read_assets(api, repo, draft, release, partial=True)
    require(existing.items() <= files.items(), "草稿附件与原件冲突")
    for name, data in files.items():
        if name not in existing:
            api.upload(repo, draft["id"], name, data)
    ready = api(path)
    release.check(ready, draft=True)
    require(read_assets(api, repo, ready, release) == files, "发布前下载复核失败")
    require(tag_object(api, repo, release.tag, release.sha) == oid, "发布前标签发生变化")
    if repo == SOURCE:
        require(tag_object(api, TARGET, release.tag, release.sha) is None, "发布前个人仓库出现同名标签")
        if latest:
            current = api(f"repos/{SOURCE}/releases/latest")["tag_name"]
            latest = stable_number(release.tag) > stable_number(current)
    # 同一次上传必须保持两端主线不变。下次重试可在快进后重新确认祖先关系。
    require(check_main(api, release.sha, pinned=True) == expected_main, "上传期间主分支已变更，保留草稿")
    api(path, method="PATCH", data={"draft": False, "make_latest": "true" if latest else "false"})
    done = api(path)
    release.check(done, draft=False)
    require(tag_object(api, repo, release.tag, release.sha) == oid
            and read_assets(api, repo, done, release) == files, "发布后标签或附件不匹配")
    return done


def source(api, tag, sha, record):
    require(record and not record["draft"], "组织版本尚未正式发布")
    release = Release(tag, sha, record["name"], record["body"], record["prerelease"])
    release.check(record, draft=False)
    oid = tag_object(api, SOURCE, tag, sha)
    require(oid, "缺少组织标签")
    files = read_assets(api, SOURCE, record, release)
    check_files(release, files, record["id"])
    return release, oid, files


def mirror(api, tag, sha, *, apply=False):
    """仅本机 App 可以写入个人仓库。Actions 只等待和验收。"""
    main = check_main(api, sha, pinned=True)
    upstream = releases(api, SOURCE).get(tag)
    release, oid, files = source(api, tag, sha, upstream)
    record = releases(api, TARGET).get(tag)
    current = tag_object(api, TARGET, tag, sha)
    require(current is None or current == oid, "个人标签与原始标签对象不符")
    if record and not record["draft"]:
        release.check(record, draft=False)
        require(current == oid and read_assets(api, TARGET, record, release) == files,
                "个人仓库原始标签或附件不一致")
    elif apply:
        if record:
            release.check(record, draft=True)
            require(read_assets(api, TARGET, record, release, partial=True).items() <= files.items(),
                    "个人草稿附件冲突")
        require(head(api, SOURCE) == main == head(api, TARGET), "写入前主分支已变更")
        ensure_tag(api, TARGET, release, oid)
        draft = stage(api, TARGET, release, record)
        latest = not release.prerelease and api(f"repos/{SOURCE}/releases/latest")["id"] == upstream["id"]
        publish(api, TARGET, release, draft, files, oid, latest=latest, expected_main=main)
    else:
        return False
    print(f"{tag} {sha} 两端标签对象、发布信息及 {len(files)} 个附件一致", flush=True)
    return True
