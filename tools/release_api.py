"""仅限 Nile 两仓的 Release API。只重试读取，写入失败后必须重新核对远端。"""

import json
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tools.sync_main import SOURCE, TARGET, Stop, require


LIMIT = 8 * 1024 * 1024
TAG = r"v[0-9][0-9A-Za-z.-]*"
REPOS = (SOURCE, TARGET)


class AssetRedirect(HTTPRedirectHandler):
    """只允许附件下载的一次跳转。新请求不继承 API 凭据和请求头。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        require(code == 302 and urlsplit(req.full_url).netloc == "api.github.com"
                and req.get_method() == "GET"
                and req.get_header("Accept") == "application/octet-stream"
                and url.scheme == "https" and url.netloc in {
                    "release-assets.githubusercontent.com", "objects.githubusercontent.com",
                    "github-releases.githubusercontent.com",
                }, "不允许的 GitHub 跳转")
        return Request(newurl)


class GitHub:
    def __init__(self, token: str, writable: str | None = None):
        require(writable is None or (writable in REPOS and token), "发布写入范围无效")
        self._token = token
        self._writable = writable
        self._client = build_opener(AssetRedirect())

    def __call__(self, path, method="GET", data=None):
        base, _, query = path.partition("?")
        parts = base.split("/")
        repo = "/".join(parts[1:3])
        require(parts[0] == "repos" and repo in REPOS
                and all(p not in (".", "..") and re.fullmatch(r"[a-zA-Z0-9_.+-]+", p)
                        for p in parts[3:])
                and re.fullmatch(r"[a-zA-Z0-9_%.=&+-]*", query), "发布 API 路径无效")
        body = None
        if method == "GET":
            require(data is None, "GET 请求不应携带正文")
        else:
            require(repo == self._writable and path == base and isinstance(data, dict),
                    "超出发布写入范围")
            route = "/".join(parts[3:])
            create_tag = (method == "POST" and route == "git/refs"
                          and set(data) == {"ref", "sha"}
                          and re.fullmatch("refs/tags/" + TAG, data["ref"])
                          and re.fullmatch("[0-9a-f]{40}", data["sha"]))
            draft = (method == "POST" and route == "releases" and data.get("draft") is True
                     and re.fullmatch(TAG, data.get("tag_name", "")))
            publish = (method == "PATCH" and re.fullmatch("releases/[1-9][0-9]*", route)
                       and data.get("draft") is False
                       and set(data) <= {"draft", "prerelease", "make_latest"})
            require(create_tag or draft or publish, "不允许的发布操作")
            body = json.dumps(data).encode()
        return self._request(repo, f"https://api.github.com/{path}", method, body)

    def download(self, repo: str, asset_id: int) -> bytes:
        require(repo in REPOS and type(asset_id) is int and asset_id > 0, "附件引用无效")
        url = f"https://api.github.com/repos/{repo}/releases/assets/{asset_id}"
        return self._request(repo, url, "GET", binary=True)

    def upload(self, repo: str, release_id: int, name: str, data: bytes):
        require(repo == self._writable and repo in REPOS
                and type(release_id) is int and release_id > 0
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name)
                and isinstance(data, bytes) and 0 < len(data) <= LIMIT, "附件上传范围无效")
        url = f"https://uploads.github.com/repos/{repo}/releases/{release_id}/assets?name={name}"
        return self._request(repo, url, "POST", data, upload=True)

    def _request(self, repo, url, method, body=None, *, binary=False, upload=False):
        headers = {
            "User-Agent": "nile-release",
            "X-GitHub-Api-Version": "2022-11-28",
            "Accept": "application/octet-stream" if binary else "application/vnd.github+json",
            "Content-Type": "application/octet-stream" if upload else "application/json",
        }
        token = self._token
        for attempt in range(3):
            request = Request(url, data=body, method=method, headers=headers)
            if token:
                request.add_unredirected_header("Authorization", f"Bearer {token}")
            try:
                with self._client.open(request, timeout=30) as response:
                    result = response.read(LIMIT + 1)
                require(len(result) <= LIMIT, "GitHub 响应过大")
                return result if binary else json.loads(result)
            except HTTPError as exc:
                exc.close()
                # App 只安装在个人仓库，读取另一端公开数据时允许匿名重试。
                if method == "GET" and token and repo != self._writable and exc.code in (403, 404):
                    token = None
                elif exc.code < 500:
                    raise Stop(f"GitHub {method} 返回 HTTP {exc.code}") from None
            except (OSError, HTTPException):
                pass
            except ValueError:
                raise Stop("GitHub 响应格式异常") from None
            if method != "GET" or attempt == 2:
                raise Stop(f"GitHub {method} 未确认成功，请复查远端状态")
            time.sleep(2 ** attempt)
