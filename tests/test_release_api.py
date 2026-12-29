"""Release API 的离线请求边界与故障恢复测试。"""

import io
import json
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from tools import release_api as client
from tools.sync_main import SOURCE, TARGET, Stop


BASE = f"repos/{TARGET}"
REF = {"ref": "refs/tags/v1.0.0-beta.1", "sha": "a" * 40}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(client.time, "sleep", lambda _: None)
    monkeypatch.setattr(client, "build_opener", Mock())
    return client.GitHub("test", TARGET)


@pytest.mark.parametrize("path,method,data", [
    ("repos/other/nile", "GET", None),
    (f"{BASE}/../other", "GET", None),
    (f"{BASE}/%2e%2e/other", "GET", None),
    (f"repos/{SOURCE}/git/refs", "POST", REF),
    (f"{BASE}/git/refs?retry=1", "POST", REF),
    (f"{BASE}/git/refs", "POST", dict(REF, ref="refs/heads/main")),
    (f"{BASE}/git/refs", "POST", dict(REF, sha="a" * 7)),
    (f"{BASE}/git/refs", "POST", dict(REF, force=True)),
    (f"{BASE}/releases", "POST", {"tag_name": "v0.4.1", "draft": False}),
    (f"{BASE}/releases/2", "PATCH", {"draft": False, "body": "overwrite"}),
    (f"{BASE}/releases/2", "DELETE", None),
])
def test_reject_before_io(api, path, method, data):
    with pytest.raises(Stop):
        api(path, method, data)
    api._client.open.assert_not_called()


def test_read_only_and_upload_boundaries(api):
    with pytest.raises(Stop):
        client.GitHub("test")(BASE + "/git/refs", "POST", REF)
    with pytest.raises(Stop):
        api.download(TARGET, "1/other")
    for repo, name, data in [(SOURCE, "file", b"f"), (TARGET, "../file", b"f"),
                             (TARGET, "file", bytes(client.LIMIT + 1))]:
        with pytest.raises(Stop):
            api.upload(repo, 1, name, data)
    api._client.open.assert_not_called()


@pytest.mark.parametrize("route,method,data", [
    ("git/refs", "POST", REF),
    ("releases", "POST", {"tag_name": "v0.4.1", "draft": True}),
    ("releases/42", "PATCH", {"draft": False, "make_latest": "true"}),
])
def test_scoped_writes(api, route, method, data):
    api._client.open.return_value = io.BytesIO(b'{"id":42}')
    assert api(f"{BASE}/{route}", method, data) == {"id": 42}
    request = api._client.open.call_args.args[0]
    assert request.get_method() == method and request.host == "api.github.com"
    assert json.loads(request.data) == data


def test_upload_does_not_follow_redirects_or_retry(api):
    api._client.open.side_effect = TimeoutError("sensitive detail")
    with pytest.raises(Stop) as error:
        api.upload(TARGET, 1, "nile-v0.4.1.tar.gz", b"data")
    assert "sensitive" not in str(error.value)
    api._client.open.assert_called_once()
    request = api._client.open.call_args.args[0]
    assert request.host == "uploads.github.com" and request.data == b"data"
    with pytest.raises(Stop):
        client.AssetRedirect().redirect_request(request, None, 302, "", {}, "https://example.com/")


def test_asset_redirect_strips_auth_and_pins_host(api):
    api._client.open.return_value = io.BytesIO(b"data")
    assert api.download(TARGET, 2) == b"data"
    request = api._client.open.call_args.args[0]
    assert request.get_header("Authorization") == "Bearer test"
    redirect = client.AssetRedirect().redirect_request
    for url in ("https://release-assets.githubusercontent.com.attacker.test/download",
                "http://release-assets.githubusercontent.com/download"):
        with pytest.raises(Stop):
            redirect(request, None, 302, "", {}, url)
    url = "https://release-assets.githubusercontent.com/download"
    request.set_proxy("127.0.0.1:8080", "https")
    for code in (301, 303, 307, 308):
        with pytest.raises(Stop):
            redirect(request, None, code, "", {}, url)
    api._client.open.assert_called_once()
    second = redirect(request, None, 302, "", {}, url)
    assert second.full_url == url and not second.has_header("Authorization")
    with pytest.raises(Stop):
        redirect(second, None, 302, "", {}, url)


def test_public_cross_read_only(api):
    api._client.open.side_effect = [
        HTTPError("", 403, "forbidden", {}, None), io.BytesIO(b"[]"),
        HTTPError("", 403, "forbidden", {}, None),
    ]
    assert api(f"repos/{SOURCE}/releases?per_page=100&page=1") == []
    assert not api._client.open.call_args.args[0].has_header("Authorization")
    with pytest.raises(Stop, match="403"):
        api(BASE)
    assert api._client.open.call_count == 3


def test_read_has_limited_retries_and_size(api):
    api._client.open.side_effect = TimeoutError()
    with pytest.raises(Stop):
        api(BASE)
    assert api._client.open.call_count == 3
    api._client.open.side_effect = [io.BytesIO(bytes(client.LIMIT + 1)), io.BytesIO(b"bad")]
    with pytest.raises(Stop, match="过大"):
        api.download(TARGET, 2)
    with pytest.raises(Stop, match="格式"):
        api(BASE)
