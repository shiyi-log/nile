"""用临时版本文件和只读 API 验证发布计划，禁止意外重建或复用其他来源的产物。"""

from pathlib import Path
from unittest.mock import Mock

import pytest

from tools import publish
from tools.sync_main import IDS, SOURCE, TARGET, Stop


TAG, SHA, OTHER = "v1.2.3", "a" * 40, "b" * 40
ARTIFACT = f"nile-{TAG}-{SHA}"
LIST = f"{publish.ROOT}/actions/artifacts?name={ARTIFACT}&per_page=100"
RUN = f"{publish.ROOT}/actions/runs/11"
JOBS = f"{RUN}/jobs?filter=latest&per_page=100"
TAGS = f"/git/matching-refs/tags/{TAG}"
RELEASES = "/releases?per_page=100&page=1"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("frontend").mkdir()

    def write(tag=TAG, python="1.2.3"):
        package = f'name = "nile-faucet"\nversion = "{python}"\n'
        Path("pyproject.toml").write_text("[project]\n" + package)
        Path("uv.lock").write_text("[[package]]\n" + package)
        Path("frontend/package.json").write_text('{"version": "' + tag[1:] + '"}')
        Path("CHANGELOG.md").write_text(f"# 更新\n\n## {tag}\n\n本版内容\n\n## v1.2.2\n旧版内容")

    write()
    return write


@pytest.mark.parametrize("tag,python", [
    (TAG, "1.2.3"), ("v1.2.3-alpha.1", "1.2.3a1"),
    ("v1.2.3-beta.2", "1.2.3b2"), ("v1.2.3-rc.3", "1.2.3rc3"),
])
def test_project_maps_versions_and_uses_first_entry(project, tag, python):
    project(tag, python)
    release = publish.project(tag, SHA)
    assert release.prerelease == ("-" in tag)
    assert "本版内容" in release.body and "旧版内容" not in release.body
    assert SHA in release.body and release.package in release.body


@pytest.mark.parametrize("name", ["pyproject.toml", "uv.lock", "frontend/package.json", "CHANGELOG.md"])
def test_version_mismatch(project, name):
    path = Path(name)
    path.write_text(path.read_text().replace("1.2.3", "1.2.4"))
    with pytest.raises(Stop):
        publish.project(TAG, SHA)


def test_empty_first_entry_does_not_use_previous_release(project):
    path = Path("CHANGELOG.md")
    path.write_text(path.read_text().replace("本版内容", ""))
    with pytest.raises(Stop):
        publish.project(TAG, SHA)


@pytest.fixture
def responses(project):
    artifact = dict(id=22, name=ARTIFACT, expired=False, workflow_run={"id": 11})
    job = dict(name="build / Nile CI", head_sha=SHA, conclusion="success", steps=[{"conclusion": "success"}])
    data = {
        LIST: dict(total_count=1, artifacts=[artifact]),
        RUN: dict(head_sha=SHA, head_branch="main", head_repository={"id": IDS[SOURCE]},
                  event="workflow_dispatch", path=".github/workflows/release.yml"),
        JOBS: {"jobs": [job]},
    }
    for repo in (SOURCE, TARGET):
        root = f"repos/{repo}"
        data[root] = dict(id=IDS[repo], full_name=repo, default_branch="main", archived=False,
                          visibility="public", fork=repo == TARGET, parent={"id": IDS[SOURCE]})
        data[root + "/branches/main"] = dict(name="main", protected=True, commit={"sha": SHA})
        data[root + TAGS] = []
        data[root + RELEASES] = []
    return data


@pytest.mark.parametrize("change", [
    {"head_sha": OTHER}, {"head_branch": "dev"}, {"head_repository": {"id": IDS[TARGET]}},
    {"event": "pull_request"}, {"path": ".github/workflows/ci.yml"},
])
def test_exclude_unrelated_artifacts(responses, change):
    responses[RUN].update(change)
    del responses[JOBS]
    assert publish.saved_build(responses.__getitem__, TAG, SHA) is None


@pytest.mark.parametrize("defect", [
    "expired", "truncated", "missing", "other-sha", "skipped", "failed", "duplicate-job", "duplicate-build",
])
def test_incomplete_verification_blocks_reuse_and_rebuild(responses, defect):
    job = responses[JOBS]["jobs"][0]
    if defect == "expired":
        responses[LIST]["artifacts"][0]["expired"] = True
    elif defect == "truncated":
        responses[LIST]["total_count"] = 2
    elif defect == "missing":
        job["steps"] = []
    elif defect == "other-sha":
        job["head_sha"] = OTHER
    elif defect == "skipped":
        job["steps"].append({"conclusion": "skipped"})
    elif defect == "duplicate-job":
        responses[JOBS]["jobs"].append(dict(job))
    elif defect == "duplicate-build":
        responses[LIST]["total_count"] = 2
        responses[LIST]["artifacts"].append(dict(responses[LIST]["artifacts"][0], id=23))
    else:
        job["conclusion"] = "failure"
    with pytest.raises(Stop):
        publish.plan(responses.__getitem__, TAG, SHA)


def test_only_first_run_can_build(responses):
    api = responses.__getitem__
    original = responses.pop(LIST)
    responses[LIST] = dict(total_count=0, artifacts=[])
    assert publish.plan(api, TAG, SHA) == {"mode": "build"}
    responses[publish.ROOT + TAGS] = [dict(ref=f"refs/tags/{TAG}", object=dict(sha=SHA, type="commit"))]
    with pytest.raises(Stop):
        publish.plan(api, TAG, SHA)
    responses[LIST] = original
    draft = dict(publish.project(TAG, SHA).metadata, draft=True)
    responses[publish.ROOT + RELEASES] = [draft]
    assert publish.plan(api, TAG, SHA) == {"mode": "resume", "run": 11, "artifact": 22}
    draft["body"] = "意外变更"
    with pytest.raises(Stop):
        publish.plan(api, TAG, SHA)


def test_resume_annotated_tag_after_both_branches_advance(responses):
    oid = "c" * 40
    responses[publish.ROOT + TAGS] = [dict(ref=f"refs/tags/{TAG}", object=dict(sha=oid, type="tag"))]
    responses[f"{publish.ROOT}/git/tags/{oid}"] = dict(sha=oid, object=dict(type="commit", sha=SHA))
    responses[f"{publish.ROOT}/compare/{SHA}...{OTHER}?per_page=1"] = dict(
        status="ahead", merge_base_commit={"sha": SHA})
    responses[f"repos/{SOURCE}/branches/main"]["commit"]["sha"] = OTHER
    with pytest.raises(Stop, match="尚未对齐"):
        publish.plan(responses.__getitem__, TAG, SHA)
    responses[f"repos/{TARGET}/branches/main"]["commit"]["sha"] = OTHER
    assert publish.plan(responses.__getitem__, TAG, SHA) == {"mode": "resume", "run": 11, "artifact": 22}
    responses[f"{publish.ROOT}/git/tags/{oid}"]["object"]["sha"] = OTHER
    with pytest.raises(Stop, match="不同提交"):
        publish.plan(responses.__getitem__, TAG, SHA)


@pytest.mark.parametrize("repo", [SOURCE, TARGET])
def test_wrong_main_or_existing_tag_blocks_plan(responses, repo):
    branch = responses[f"repos/{repo}/branches/main"]
    branch["commit"]["sha"] = OTHER
    with pytest.raises(Stop):
        publish.plan(responses.__getitem__, TAG, SHA)
    branch["commit"]["sha"] = SHA
    obj = dict(sha=OTHER if repo == SOURCE else SHA, type="commit")
    responses[f"repos/{repo}" + TAGS] = [dict(ref=f"refs/tags/{TAG}", object=obj)]
    with pytest.raises(Stop):
        publish.plan(responses.__getitem__, TAG, SHA)


def test_published_must_verify_original_and_never_rebuild(responses, monkeypatch):
    record = dict(tag_name=TAG, draft=False)
    responses[publish.ROOT + RELEASES] = [record]
    del responses[LIST]
    api = responses.__getitem__
    verify = Mock()
    monkeypatch.setattr(publish, "source", verify)
    assert publish.plan(api, TAG, SHA) == {"mode": "published"}
    verify.assert_called_once_with(api, TAG, SHA, record)
