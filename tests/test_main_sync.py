"""主分支同步的只读路径和写入前检查。所有仓库数据均来自本地模拟。"""

from unittest.mock import Mock

import pytest

from tools import sync_main as sync


SOURCE = "repos/shiyi-work/nile"
TARGET = "repos/shiyi-log/nile"
OLD = "a" * 40
NEW = "b" * 40


@pytest.fixture
def repositories():
    common = {"default_branch": "main", "archived": False, "visibility": "public"}
    return {
        SOURCE: {
            **common, "id": 1503369818, "full_name": "shiyi-work/nile", "fork": False,
        },
        TARGET: {
            **common, "id": 1515404068, "full_name": "shiyi-log/nile", "fork": True,
            "parent": {"id": 1503369818},
        },
        f"{SOURCE}/branches/main": {"name": "main", "protected": True, "commit": {"sha": NEW}},
        f"{TARGET}/branches/main": {"name": "main", "protected": True, "commit": {"sha": OLD}},
    }


@pytest.fixture
def api(repositories):
    def read(path, method="GET", data=None):
        if method != "GET" or data is not None or path not in repositories:
            pytest.fail(f"不应调用 {method} {path}")
        return repositories[path]

    return read


@pytest.mark.parametrize("apply", [False, True])
def test_already_aligned_needs_no_range_check_or_write(api, repositories, apply):
    repositories[f"{TARGET}/branches/main"]["commit"]["sha"] = NEW
    inspect_range = Mock()
    assert sync.reconcile(api, inspect_range, apply=apply) == NEW
    inspect_range.assert_not_called()


def test_default_preview_only_inspects_target_to_source(api):
    inspect_range = Mock()
    assert sync.reconcile(api, inspect_range) is None
    inspect_range.assert_called_once_with(OLD, NEW)


@pytest.mark.parametrize(("path", "changes"), [
    (SOURCE, {"id": 1}),
    (TARGET, {"id": 1499351603}),  # 原个人仓库已改名，不能作为新镜像写入。
    (SOURCE, {"full_name": "other/nile"}),
    (TARGET, {"full_name": "shiyi-log/nile-backup"}),
    (SOURCE, {"fork": True}),
    (TARGET, {"fork": False}),
    (TARGET, {"parent": {"id": 1}}),
    (TARGET, {"parent": None}),
    (SOURCE, {"visibility": "private"}),
    (TARGET, {"archived": True}),
    (TARGET, {"default_branch": "other"}),
    (f"{SOURCE}/branches/main", {"name": "other"}),
    (f"{SOURCE}/branches/main", {"protected": False}),
    (f"{TARGET}/branches/main", {"protected": False}),
    (f"{TARGET}/branches/main", {"commit": {"sha": OLD[:7]}}),
    (f"{SOURCE}/branches/main", {"commit": {"sha": "z" * 40}}),
])
def test_invalid_repository_or_branch_stops_before_inspection(api, repositories, path, changes):
    repositories[path].update(changes)
    inspect_range = Mock()
    with pytest.raises(sync.Stop):
        sync.reconcile(api, inspect_range, apply=True)
    inspect_range.assert_not_called()


@pytest.mark.parametrize("reason", ["主分支已分叉", "出站材料检查失败"])
def test_rejected_range_stops_before_pr_or_write(api, reason):
    inspect_range = Mock(side_effect=sync.Stop(reason))
    with pytest.raises(sync.Stop):
        sync.reconcile(api, inspect_range, apply=True)
    inspect_range.assert_called_once_with(OLD, NEW)


def mirror_api(repositories, result="success", *, check_sha=NEW, review_app=6141786, race=False,
               started="2026-10-03T12:00:30Z", linked=4, report="", reopened=None):
    writes = []
    pr = {"number": 4, "created_at": "2026-10-03T12:00:00Z",
          "state": "open", "draft": False, "mergeable": True,
          "mergeable_state": "clean",
          "head": {"ref": sync.sync_branch(NEW), "repo": repositories[TARGET], "sha": NEW},
          "base": {"ref": "main", "repo": repositories[TARGET], "sha": OLD}}

    def request(path, method="GET", data=None):
        if method != "GET":
            writes.append((method, path, data))
        if path in repositories:
            return repositories[path]
        if path == f"{TARGET}/git/matching-refs/heads/{sync.sync_branch(NEW)}":
            return []
        if path == f"{TARGET}/issues/4/events?per_page=100&page=1":
            return [{"event": "reopened", "created_at": reopened}] if reopened else []
        if path == f"{TARGET}/git/refs":
            return {"ref": data["ref"], "object": {"sha": data["sha"]}}
        if path.startswith(f"{TARGET}/pulls?"):
            return []
        if path in (f"{TARGET}/pulls", f"{TARGET}/pulls/4"):
            return pr
        if path == f"{TARGET}/commits/{NEW}/check-runs?check_name=PR%20Agent%20-%20Review":
            if race:
                repositories[f"{SOURCE}/branches/main"]["commit"]["sha"] = "c" * 40
            return {"check_runs": [{"app": {"id": review_app}, "head_sha": check_sha,
                                    "started_at": started,
                                    "pull_requests": [{"number": linked, "head": {"sha": NEW}}] if linked else [],
                                    "name": "PR Agent - Review", "id": 12,
                                    "status": "completed", "conclusion": result,
                                    "output": {"annotations_count": 0, "text": report}}]}
        if path == f"{TARGET}/git/refs/heads/main":
            repositories[f"{TARGET}/branches/main"]["commit"]["sha"] = data["sha"]
            pr.update(merged=True, merge_commit_sha=NEW)
            return {}
        pytest.fail(path)

    return request, writes


def test_confirmed_mirror_only_fast_forwards_original_sha(repositories):
    request, writes = mirror_api(repositories)
    inspect = Mock()
    cleanup = Mock()
    assert sync.reconcile(request, inspect, apply=True, cleanup=cleanup) == NEW
    cleanup.assert_called_once_with(NEW)
    inspect.assert_called_once_with(OLD, NEW)
    assert len(writes) == 3
    assert writes[0] == ("POST", f"{TARGET}/git/refs",
                         {"ref": f"refs/heads/{sync.sync_branch(NEW)}", "sha": NEW})
    assert writes[1][:2] == ("POST", f"{TARGET}/pulls")
    assert writes[1][2]["head"] == sync.sync_branch(NEW)
    assert writes[2] == ("PATCH", f"{TARGET}/git/refs/heads/main", {"sha": NEW, "force": False})


@pytest.mark.parametrize("options", [
    {"reopened": "2026-10-03T12:00:31Z"}, {"reopened": "2026-10-03T12:00:30Z"},
    {"linked": None},
    {"started": "2026-10-03T11:59:58Z", "linked": None}, {"linked": 3}, {"started": None},
    {"result": "neutral", "report": "Changes required 未发现重大问题 未发现安全隐患"},
    {"result": "failure"}, {"result": "skipped"}, {"result": "timed_out"}, {"result": "neutral"},
    {"check_sha": OLD}, {"review_app": 1}, {"race": True},
])
def test_invalid_checks_and_head_changes_block_fast_forward(repositories, monkeypatch, options):
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    request, writes = mirror_api(repositories, **options)
    with pytest.raises(sync.Stop):
        sync.reconcile(request, Mock(), apply=True)
    assert [item[0] for item in writes] == ["POST", "POST"]


def test_reopened_pr_accepts_new_review_only(repositories):
    request, writes = mirror_api(repositories, reopened="2026-10-03T12:00:29Z")
    assert sync.reconcile(request, Mock(), apply=True) == NEW
    assert writes[-1][0] == "PATCH"


def test_second_page_reopen_prevents_reuse(repositories, monkeypatch):
    request, writes = mirror_api(repositories)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)

    def paginated(path, **kwargs):
        if "/events?" in path:
            if path.endswith("page=1"):
                return [{"event": "commented"}] * 100
            return [{"event": "reopened", "created_at": "2026-10-03T12:03:00Z"}]
        return request(path, **kwargs)

    with pytest.raises(sync.Stop):
        sync.reconcile(paginated, Mock(), apply=True)
    assert not any(method == "PATCH" for method, _, _ in writes)


def test_scan_covers_intermediate_commits_and_rejects_reverse_range(tmp_path):
    import subprocess

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
             "-c", "commit.gpgsign=false", *args], cwd=tmp_path, text=True,
        ).strip()

    git("init", "-q")
    git("commit", "-qm", "base", "--allow-empty")
    base = git("rev-parse", "HEAD")
    file = tmp_path / "nested" / "folder" / "example"
    file.parent.mkdir(parents=True)
    file.write_text("plain text")
    git("add", "nested")
    git("commit", "-qm", "safe")
    safe = git("rev-parse", "HEAD")
    sync.inspect_history(tmp_path, base, safe)
    with pytest.raises(sync.Stop):
        sync.inspect_history(tmp_path, safe, base)
    file.write_bytes(b"binary\0fixture")
    git("commit", "-qam", "intermediate")
    git("rm", "-q", "nested/folder/example")
    git("commit", "-qm", "remove")
    with pytest.raises(sync.Stop):
        sync.inspect_history(tmp_path, base, git("rev-parse", "HEAD"))
