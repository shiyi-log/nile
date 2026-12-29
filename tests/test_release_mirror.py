"""只用内存中的两个仓库复查 Release 同步，不读凭据或执行构建。"""

from copy import deepcopy
import json

import pytest

from tools import release
from tools.sync_main import IDS, SOURCE, TARGET, Stop


SHA, MAIN, ANNOTATION = "a" * 40, "b" * 40, "c" * 40


class MirrorAPI:
    def __init__(self, tag="v1.2.3", annotated=True):
        self.tag = tag
        self.writes = []
        self.heads = {repo: MAIN for repo in IDS}
        self.refs = {SOURCE: ANNOTATION if annotated else SHA, TARGET: None}
        self.ancestor = dict(status="ahead", merge_base_commit={"sha": SHA})
        self.original = dict(id=1, tag_name=tag, target_commitish=SHA, name=f"Nile Faucet {tag}",
                             body="更新记录\n\n安装说明", prerelease="-" in tag,
                             immutable=True, draft=False, published_at="2026-12-28T00:00:00Z",
                             assets=[])
        self.personal = None
        self.files = {SOURCE: {}, TARGET: {}}
        name, package = f"nile-{tag}.tar.gz", b"original package"
        checksum = release.digest(package)
        sums = f"{checksum}  {name}\n".encode()
        manifest = dict(
            schemaVersion=1, project="nile", repository=SOURCE, releaseId="1",
            revision=SHA, tag=tag, version=tag[1:], draft=False, prerelease="-" in tag,
            channel="prerelease" if "-" in tag else "stable",
            assets={"docker": [dict(name=name, path=name, size=len(package), sha256=checksum)]},
            checksums=dict(name="SHA256SUMS", sha256=release.digest(sums), entries={name: checksum}),
        )
        for key, data in [(name, package), ("SHA256SUMS", sums),
                          ("manifest.json", json.dumps(manifest).encode())]:
            self.add(SOURCE, key, data)

    def add(self, repo, name, data):
        record = self.original if repo == SOURCE else self.personal
        self.files[repo][name] = data
        record["assets"].append(dict(name=name, id=len(record["assets"]) + 1, state="uploaded",
                                     size=len(data), digest="sha256:" + release.digest(data)))

    def download(self, repo, asset_id):
        record = self.original if repo == SOURCE else self.personal
        return self.files[repo][record["assets"][asset_id - 1]["name"]]

    def upload(self, repo, release_id, name, data):
        assert repo == TARGET and release_id == 2 and self.personal["draft"]
        assert name not in self.files[repo] and self.files[SOURCE][name] == data
        self.writes.append(("upload", name))
        self.add(repo, name, data)

    def __call__(self, path, method="GET", data=None):
        _, owner, project, *rest = path.split("/")
        repo, route = f"{owner}/{project}", "/".join(rest)
        if method != "GET":
            assert repo == TARGET
            self.writes.append((method, route, data))
            if method == "POST" and route == "git/refs":
                assert self.refs[repo] is None
                self.refs[repo] = data["sha"]
                return
            if method == "POST" and route == "releases":
                assert self.personal is None and data["draft"]
                self.personal = dict(data, id=2, assets=[])
                return deepcopy(self.personal)
            if method == "PATCH" and route == "releases/2":
                assert self.personal["draft"] and data["draft"] is False
                assert self.files[TARGET] == self.files[SOURCE]
                self.personal.update(immutable=True, draft=False, published_at="2026-12-29T00:00:00Z")
                return
            pytest.fail(f"{method} {path}")
        if route == "":
            return dict(id=IDS[repo], full_name=repo, visibility="public", default_branch="main",
                        archived=False, fork=repo == TARGET, parent={"id": IDS[SOURCE]})
        if route == "branches/main":
            return dict(name="main", protected=True, commit={"sha": self.heads[repo]})
        if route == "releases?per_page=100&page=1":
            item = self.original if repo == SOURCE else self.personal
            return [deepcopy(item)] if item else []
        if route == "releases/latest" and repo == SOURCE:
            assert not self.original["prerelease"]
            return self.original
        if route == "releases/2" and repo == TARGET:
            return deepcopy(self.personal)
        if route == f"compare/{SHA}...{MAIN}?per_page=1" and repo == SOURCE:
            return self.ancestor
        if route == f"git/matching-refs/tags/{self.tag}":
            oid = self.refs[repo]
            obj = dict(sha=oid, type="tag" if oid == ANNOTATION else "commit")
            return [dict(ref=f"refs/tags/{self.tag}", object=obj)] if oid else []
        if route == f"git/tags/{ANNOTATION}":
            return dict(sha=ANNOTATION, object={"sha": SHA, "type": "commit"},
                        verification={"verified": True, "signature": "original"})
        pytest.fail(path)


@pytest.fixture(autouse=True)
def package_stub(monkeypatch):
    def verify(data, tag, sha):
        assert data == b"original package" and sha is None

    monkeypatch.setattr(release, "verify_archive", verify)


@pytest.mark.parametrize("tag,annotated,latest", [
    ("v1.2.3", True, "true"), ("v1.2.4-rc.2", False, "false"),
])
def test_preserve_original_object_bytes_and_channel(tag, annotated, latest):
    api = MirrorAPI(tag, annotated)
    assert not release.mirror(api, tag, SHA)
    assert api.writes == []
    assert release.mirror(api, tag, SHA, apply=True)
    # 附注和签名保存在原始 Git 对象中，不能仅推送它指向的提交或重签。
    assert api.writes[0] == ("POST", "git/refs", {
        "ref": f"refs/tags/{tag}", "sha": ANNOTATION if annotated else SHA,
    })
    assert api.writes[-1] == ("PATCH", "releases/2", {"draft": False, "make_latest": latest})
    assert api.files[SOURCE] == api.files[TARGET]
    for field in ("name", "body", "tag_name", "target_commitish", "prerelease", "draft"):
        assert api.personal[field] == api.original[field]
    api.writes.clear()
    assert release.mirror(api, tag, SHA, apply=True)
    assert release.mirror(api, tag, SHA)
    assert api.writes == []


@pytest.mark.parametrize("conflict", [False, True])
def test_resume_only_missing_files(conflict):
    api = MirrorAPI()
    api.personal = dict(api.original, draft=True, immutable=False, published_at=None, assets=[], id=2)
    api.add(TARGET, "SHA256SUMS", b"conflict" if conflict else api.files[SOURCE]["SHA256SUMS"])
    if conflict:
        with pytest.raises(Stop, match="附件冲突"):
            release.mirror(api, api.tag, SHA, apply=True)
        assert api.writes == []
    else:
        api.refs[TARGET] = ANNOTATION
        assert release.mirror(api, api.tag, SHA, apply=True)
        assert api.writes == [("upload", f"nile-{api.tag}.tar.gz"), ("upload", "manifest.json"),
                              ("PATCH", "releases/2", {"draft": False, "make_latest": "true"})]


@pytest.mark.parametrize("defect", [
    "no-tag", "wrong-commit", "same-commit-different-object", "draft", "mutable", "prerelease",
    "main", "ancestor", "digest", "missing", "duplicate", "manifest",
])
def test_conflict_never_writes(defect):
    api = MirrorAPI()
    if defect == "no-tag":
        api.refs[SOURCE] = None
    elif defect == "wrong-commit":
        api.refs[TARGET] = MAIN
    elif defect == "same-commit-different-object":
        api.refs[TARGET] = SHA
    elif defect == "draft":
        api.original["draft"] = True
    elif defect == "mutable":
        api.original["immutable"] = False
    elif defect == "prerelease":
        api.original["prerelease"] = True
    elif defect == "main":
        api.heads[TARGET] = SHA
    elif defect == "ancestor":
        api.ancestor["merge_base_commit"]["sha"] = MAIN
    elif defect == "digest":
        api.original["assets"][0]["digest"] = "sha256:" + "0" * 64
    elif defect == "missing":
        api.original["assets"].pop()
    elif defect == "duplicate":
        api.original["assets"].append(api.original["assets"][0])
    elif defect == "manifest":
        api.original["assets"].pop()
        manifest = json.loads(api.files[SOURCE]["manifest.json"])
        api.add(SOURCE, "manifest.json", json.dumps(dict(manifest, repository=TARGET)).encode())
    with pytest.raises(Stop):
        release.mirror(api, api.tag, SHA, apply=True)
    assert api.writes == []


def test_published_personal_corruption_is_never_overwritten():
    api = MirrorAPI()
    release.mirror(api, api.tag, SHA, apply=True)
    api.writes.clear()
    api.files[TARGET]["manifest.json"] += b"\n"
    with pytest.raises(Stop, match="SHA256"):
        release.mirror(api, api.tag, SHA, apply=True)
    assert api.writes == []


def test_main_moves_during_check_stops_before_writing(monkeypatch):
    api = MirrorAPI()
    download = api.download

    def advance_main(repo, asset_id):
        api.heads[SOURCE] = "d" * 40
        return download(repo, asset_id)

    monkeypatch.setattr(api, "download", advance_main)
    with pytest.raises(Stop, match="主分支"):
        release.mirror(api, api.tag, SHA, apply=True)
    assert api.writes == []


def test_draft_corruption_before_publish_leaves_draft(monkeypatch):
    api = MirrorAPI()
    upload = api.upload

    def damage_copy(repo, release_id, name, data):
        upload(repo, release_id, name, data)
        api.files[repo][name] += b"x"

    monkeypatch.setattr(api, "upload", damage_copy)
    with pytest.raises(Stop, match="SHA256"):
        release.mirror(api, api.tag, SHA, apply=True)
    assert api.personal["draft"] and all(item[0] != "PATCH" for item in api.writes)
    assert not api.original["draft"]


class PublishAPI(MirrorAPI):
    """从尚无组织标签的状态启动，模拟首次上传后连接中断。"""

    def __init__(self):
        super().__init__(annotated=False)
        self.refs[SOURCE] = None
        self.original = None
        self.files[SOURCE].clear()
        self.heads = {SOURCE: SHA, TARGET: SHA}
        self.latest = "v1.2.2"
        self.interrupt = True

    def __call__(self, path, method="GET", data=None):
        if method == "GET" and path == f"repos/{SOURCE}/releases/latest":
            if self.original and not self.original["draft"]:
                return self.original
            return {"tag_name": self.latest}
        if method == "POST" and path == f"repos/{SOURCE}/git/refs":
            assert not self.refs[SOURCE] and data == {"ref": "refs/tags/" + self.tag, "sha": SHA}
            self.refs[SOURCE] = SHA
        elif method == "POST" and path == f"repos/{SOURCE}/releases":
            assert self.refs[SOURCE] and not self.original and data["draft"]
            self.original = dict(data, id=1, assets=[])
        elif path == f"repos/{SOURCE}/releases/1":
            if method == "GET":
                return deepcopy(self.original)
            assert method == "PATCH" and data["draft"] is False
            self.make_latest = data["make_latest"]
            assert self.original["draft"] and len(self.original["assets"]) == 3
            self.original.update(immutable=True, draft=False, published_at="2026-12-29T00:00:00Z")
        else:
            return super().__call__(path, method, data)
        self.writes.append((method, path))
        return deepcopy(self.original)

    def upload(self, repo, release_id, name, data):
        if repo == TARGET:
            return super().upload(repo, release_id, name, data)
        assert release_id == 1 and self.original["draft"] and name not in self.files[SOURCE]
        self.add(repo, name, data)
        self.writes.append(("upload", name))
        if self.interrupt:
            self.interrupt = False
            raise Stop("中断")


@pytest.mark.parametrize("latest,promote", [("v1.2.2", "true"), ("v1.2.10", "false")])
@pytest.mark.parametrize("original", [None, ANNOTATION])
def test_publish_resume_mirror_and_cache(tmp_path, monkeypatch, latest, promote, original):
    from tools import publish, sync_release

    api = PublishAPI()
    api.refs[SOURCE] = original
    spec = release.Release(api.tag, SHA, "Nile Faucet " + api.tag, "更新记录", False)
    monkeypatch.setattr(publish, "project", lambda tag, sha: spec)
    monkeypatch.setattr(publish, "verify_archive", lambda data, tag, sha: None)
    monkeypatch.setattr(release, "verify_archive", lambda data, tag, sha: None)
    folder = tmp_path / "package"
    folder.mkdir()
    (folder / spec.package).write_bytes(b"original package")
    sums = f"{release.digest(b'original package')}  {spec.package}\n"
    (folder / "SHA256SUMS").write_text("wrong")
    with pytest.raises(Stop, match="摘要"):
        publish.publish_source(api, api.tag, SHA, folder, "123")
    assert not api.writes
    (folder / "SHA256SUMS").write_text(sums)
    with pytest.raises(Stop, match="中断"):
        publish.publish_source(api, api.tag, SHA, folder, "123")
    assert api.original["draft"] and api.refs[TARGET] is None
    # 断点后两端又快进。只能续发已有标签对应的原件，且不能降级 Latest。
    api.heads[SOURCE] = MAIN
    with pytest.raises(Stop, match="尚未对齐"):
        publish.publish_source(api, api.tag, SHA, folder, "123")
    api.heads[TARGET] = MAIN
    api.latest = latest
    api.ancestor["status"] = "diverged"
    with pytest.raises(Stop, match="主线"):
        publish.publish_source(api, api.tag, SHA, folder, "123")
    api.ancestor["status"] = "ahead"
    publish.publish_source(api, api.tag, SHA, folder, "123")
    assert api.make_latest == promote
    assert not api.original["draft"] and api.refs[TARGET] is None
    assert api.writes.count(("upload", spec.package)) == 1
    assert json.loads(api.files[SOURCE]["manifest.json"])["verificationSource"].endswith("/123")
    api.writes.clear()
    publish.publish_source(api, api.tag, SHA, folder, "123")
    assert not api.writes
    state = tmp_path / "cache.json"
    sync_release.sync(api, state)
    assert api.refs[SOURCE] == api.refs[TARGET] == (original or SHA)
    assert api.files[SOURCE] == api.files[TARGET] and api.personal["immutable"]
    api.writes.clear()
    sync_release.sync(api, state)
    assert not api.writes and api.tag in json.loads(state.read_text())
    api.personal["assets"][0]["download_count"] = 4
    with monkeypatch.context() as ctx:
        ctx.setattr(api, "download", lambda *args: pytest.fail("无需重复下载"))
        sync_release.sync(api, state)
    api.personal["name"] = "changed"
    with pytest.raises(Stop, match="元数据"):
        sync_release.sync(api, state)
    assert not api.writes


def test_worker_ignores_old_mutable_versions_and_refuses_unknown_tag(tmp_path):
    from tools import sync_release

    api = MirrorAPI()
    api.original["immutable"] = False
    state = tmp_path / "cache.json"
    sync_release.sync(api, state)
    with pytest.raises(Stop):
        sync_release.sync(api, state, only="v9.9.9")
    assert not api.writes and not state.exists()


def test_same_commit_lightweight_tag_never_replaces_annotated_tag():
    api = MirrorAPI(annotated=True)
    api.refs[TARGET] = SHA
    for apply in (False, True):
        with pytest.raises(Stop, match="标签对象"):
            release.mirror(api, api.tag, SHA, apply=apply)
    assert api.refs == {SOURCE: ANNOTATION, TARGET: SHA} and not api.writes


def test_tag_appearing_during_upload_blocks_organization_publication():
    api = PublishAPI()
    api.interrupt = False
    spec = release.Release(api.tag, SHA, "Nile Faucet " + api.tag, "更新记录", False)
    api.refs[SOURCE] = SHA
    draft = release.stage(api, SOURCE, spec, None)
    api.refs[TARGET] = SHA
    files = {spec.package: b"package", "manifest.json": b"{}", "SHA256SUMS": b"sums"}
    with pytest.raises(Stop, match="同名标签"):
        release.publish(api, SOURCE, spec, draft, files, SHA, latest=True, expected_main=SHA)
    assert api.original["draft"] and not any(w[0] == "PATCH" for w in api.writes)


def test_tag_depth_limit_stops_before_writing():
    api = MirrorAPI()
    nested = [f"{i:040x}" for i in range(9)]
    api.refs[SOURCE] = ANNOTATION
    nested[0] = ANNOTATION
    seen = []

    def read(path):
        if "/git/tags/" in path:
            oid = path.rsplit("/", 1)[1]
            seen.append(oid)
            return dict(sha=oid, object=dict(type="tag", sha=nested[len(seen)]))
        return api(path)

    with pytest.raises(Stop, match="层级过深"):
        release.tag_object(read, SOURCE, api.tag, SHA)
    assert seen == nested[:8] and not api.writes


def test_both_heads_advance_during_upload_requires_recheck(monkeypatch):
    api = MirrorAPI()
    api.heads = {SOURCE: SHA, TARGET: SHA}
    upload = api.upload

    def advance(*args):
        upload(*args)
        api.heads = {SOURCE: MAIN, TARGET: MAIN}

    monkeypatch.setattr(api, "upload", advance)
    with pytest.raises(Stop, match="上传期间"):
        release.mirror(api, api.tag, SHA, apply=True)
    assert api.personal["draft"] and not any(w[0] == "PATCH" for w in api.writes)
    api.writes.clear()
    assert release.mirror(api, api.tag, SHA, apply=True)
    assert api.writes == [("PATCH", "releases/2", {"draft": False, "make_latest": "true"})]


def test_mac_isolated_entrypoint_uses_installed_copy_only(tmp_path):
    import os
    from pathlib import Path
    import shutil
    import subprocess
    import sys

    base = tmp_path / "Library/Application Support/shiyi-work/nile-main-sync"
    tools = base / "tools"
    tools.mkdir(parents=True)
    for name in ("sync_release", "release_api", "release_package", "release", "sync_main"):
        shutil.copyfile(Path("tools") / (name + ".py"), tools / (name + ".py"))
    (base / "worker.py").write_text("""
from tools import release_api

def get_token(*, contents_only):
    assert contents_only
    return "test"

def request(token, path, method):
    assert (token, path, method) == ("test", "installation/token", "DELETE")
    print("revoked")

def empty(self, path):
    assert path.endswith("/releases?per_page=100&page=1")
    print(path)
    return []

release_api.GitHub.__call__ = empty
""")
    output = subprocess.check_output(
        [sys.executable, "-IB", str(tools / "sync_release.py")], cwd=base,
        env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]}, text=True,
    )
    assert output.splitlines() == [
        f"repos/{repo}/releases?per_page=100&page=1" for repo in (SOURCE, TARGET)
    ] + ["revoked"]
