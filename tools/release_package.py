"""从已经检出并测试过的提交及 Vite 产物生成、核验 Nile 发布包。"""

import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
import zlib
from pathlib import Path, PurePosixPath

from tools.sync_main import check_text, require


NOTICES = "THIRD_PARTY_NOTICES.md"
DIST = "frontend/dist/"
EXECUTABLES = {"faucet.sh", "web.sh"}
REQUIRED = EXECUTABLES | {
    "LICENSE", "README.md", "pyproject.toml", "uv.lock", "scripts/web.py",
    "frontend/package.json", "frontend/pnpm-lock.yaml", NOTICES, DIST + "index.html", DIST + "drop.svg",
}
MAX_ARCHIVE = 8 * 1024 * 1024
MAX_TAR = 16 * 1024 * 1024


def _prefix(tag):
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9a-zA-Z.-]+)?", tag), "版本标签无效")
    return f"nile-{tag[1:]}/"


def _mode(name):
    return 0o755 if name in EXECUTABLES else 0o644


def _relative_file(name):
    # 先核对原始路径段，再检查规范形式。不要先折叠路径后再按白名单匹配。
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and "\\" not in name
            and all(part not in ("", ".", "..") for part in name.split("/"))
            and path.as_posix() == name, "发布包目录或文件类型异常")


def _source_name(name):
    _relative_file(name)
    # 限定本项目的源码和配置路径。新的分发文件类型须先经过审查。
    require(re.fullmatch(
        r"\.dockerignore|\.gitignore|\.python-version|Caddyfile|Dockerfile|LICENSE|"
        r"README\.md|CHANGELOG\.md|pyproject\.toml|uv\.lock|(?:web|faucet)\.sh|"
        r"compose(?:\.[\w-]+)?\.yaml|\.github/(?:workflows/)?[\w-]+\.yml|"
        r"(?:examples|scripts|tests|tools)/[\w-]+\.py|docs/[\w-]+\.md|"
        r"frontend/(?:(?:src|public|tests|e2e)/[\w/-]*)?[\w.-]+\.(?:ts|mjs|vue|css|svg|html|json|yaml)",
        name, re.ASCII,
    ) and not re.search(
        r"//|/\.|(?:^|/)(?:credentials|wallets|id_[\w-]+|pem)(?:\.|/|$)|"
        r"\.(?:pem|key|pfx|p12|enc|session|jks)(?:\.|/|$)", name, re.I,
    ), "发布包包含未批准的源码路径")


def _git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], timeout=60)


def _sources(sha):
    require(re.fullmatch("[0-9a-f]{40}", sha) and _git("rev-parse", "HEAD").strip().decode() == sha,
            "检出提交与发布 SHA 不符")
    files = {}
    for row in _git("ls-tree", "-r", "-z", sha).split(b"\0"):
        if row:
            info, path = row.split(b"\t", 1)
            mode, kind, oid = info.split()
            name = path.decode()
            _source_name(name)
            require(kind == b"blob" and int(mode, 8) == (0o100000 | _mode(name)), "Git 文件类型或权限异常")
            files[name] = _git("cat-file", "blob", oid)
    return files, int(_git("show", "-s", "--format=%ct", sha))


def _notices(front):
    notices = (front / "dist/.vite/license.md").read_text(encoding="utf-8").strip()
    modules = front / "node_modules"
    require(not modules.is_symlink(), "依赖目录不应为符号链接")

    def read(path):
        # pnpm 的包链接只能指向当前 node_modules 内的安装内容。
        resolved = (modules / path).resolve(strict=True)
        require(resolved.is_relative_to(modules.resolve()), "许可文件不在依赖目录中")
        return resolved.read_text(encoding="utf-8").strip()

    lucide = read("@lucide/vue/LICENSE")
    require(lucide and lucide in notices, "网页缺少 Lucide 许可")
    for package in ("vue", "vite", "@vitejs/plugin-vue"):
        version = json.loads(read(f"{package}/package.json"))["version"]
        if package == "vite":
            text = read("vite/LICENSE.md").split("# Licenses of bundled dependencies")[0].strip()
        else:
            text = read(f"{package}/LICENSE")
        require("MIT" in text and "Copyright" in text, "前端依赖许可异常")
        if text not in notices:
            notices += f"\n\n## {package} - {version} (MIT)\n\n{text}"
    return (notices + "\n").encode()


def _web_name(name):
    _relative_file(name)
    require(re.fullmatch(r"frontend/dist/(index\.html|drop\.svg|assets/[\w-][\w.-]*\.(js|css))",
                         name, re.ASCII), "网页包含未批准的文件")


def _web():
    front = Path("frontend")
    dist = front / "dist"
    require(not front.is_symlink() and not dist.is_symlink(), "网页目录不应为符号链接")
    files = {}
    for path in dist.rglob("*"):
        require(not path.is_symlink(), "网页包含符号链接")
        if path.is_dir():
            continue
        require(path.is_file(), "网页包含特殊文件")
        if path != dist / ".vite/license.md":
            _web_name(path.as_posix())
            files[path.as_posix()] = path.read_bytes()
    files[NOTICES] = _notices(front)
    return files


def _tar(files, prefix, timestamp):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(prefix + name)
            info.mode = _mode(name)
            info.size = len(data)
            info.mtime = timestamp
            archive.addfile(info, io.BytesIO(data))
    return stream.getvalue()


def verify_archive(data: bytes, tag: str, sha: str | None = None) -> None:
    """不落盘、不解压到文件系统。发布时再与锁定的 Git 源码逐字节核对。"""
    prefix = _prefix(tag)
    require(len(data) <= MAX_ARCHIVE and data.startswith(b"\x1f\x8b\x08\0"), "压缩包格式或大小异常")
    decoder = zlib.decompressobj(wbits=31)
    raw = decoder.decompress(data, MAX_TAR + 1)
    require(len(raw) <= MAX_TAR and decoder.eof and not decoder.unconsumed_tail
            and not decoder.unused_data, "压缩包超限、不完整或包含额外数据")
    files = {}
    timestamp = None
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for item in archive:
            if timestamp is None:
                timestamp = item.mtime
            require(item.name.startswith(prefix), "发布包目录不符")
            name = item.name[len(prefix):]
            _relative_file(name)
            require(name not in files
                    and item.type == tarfile.REGTYPE and item.sparse is None
                    and 0 <= item.size <= 4_000_000, "发布包目录、文件类型或大小异常")
            if name.startswith(DIST):
                _web_name(name)
                require(item.size, "网页文件为空")
            elif name != NOTICES:
                _source_name(name)
            files[name] = archive.extractfile(item).read()
            check_text(files[name])
    require(all(files.get(name) for name in REQUIRED), "发布包缺少必需文件")
    require(all(part in files[NOTICES] for part in (b"@lucide/vue", b"@vue/runtime-dom", b"Copyright")),
            "第三方许可不完整")
    assets = re.findall(rb'(?:src|href)="/(assets/[^"]+)"', files[DIST + "index.html"])
    require(all(any(path.endswith(ext) for path in assets) for ext in (b".js", b".css"))
            and all(DIST + path.decode() in files for path in assets), "网页入口资源缺失")
    # 重建标准 tar 排除额外头部、错误权限、时间不一致及末尾夹带的数据。
    if sha is not None:
        sources, timestamp = _sources(sha)
        require(sources == {k: v for k, v in files.items() if k != NOTICES and not k.startswith(DIST)},
                "发布包与锁定提交的源码不一致")
    require(raw == _tar(files, prefix, timestamp), "发布包格式、时间或权限与预期不符")


def build(tag: str, sha: str, output: Path) -> None:
    prefix = _prefix(tag)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    files, timestamp = _sources(sha)
    _git("diff", "--quiet", sha, "--")
    files.update(_web())
    stream = io.BytesIO()
    with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0, compresslevel=9) as gz:
        gz.write(_tar(files, prefix, timestamp))
    data = stream.getvalue()
    verify_archive(data, tag, sha)
    name = f"nile-{tag}.tar.gz"
    checksum = hashlib.sha256(data).hexdigest()
    # 同一文件系统内一次提交整个目录，不暴露只写好一半的发布输出。
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        ready = Path(temp) / "package"
        ready.mkdir()
        (ready / name).write_bytes(data)
        (ready / "SHA256SUMS").write_text(f"{checksum}  {name}\n", encoding="ascii")
        ready.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("sha")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.tag, args.sha, args.output)
