"""离线验证发布包和镜像收到的原始归档。测试仅使用临时仓库和模拟的 Vite 输出。"""

import gzip
import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from tools import release_package as pkg
from tools.sync_main import Stop


TAG = "v0.4.2-beta.1"
PREFIX = "nile-0.4.2-beta.1/"
NAME = f"nile-{TAG}.tar.gz"


def write(name, text):
    path = Path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def git(*args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
         "-c", "commit.gpgsign=false", *args], text=True,
    ).strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    for name in ("LICENSE", "README.md", "pyproject.toml", "uv.lock", "scripts/web.py",
                 "frontend/package.json", "frontend/pnpm-lock.yaml", "faucet.sh", "web.sh"):
        write(name, name)
    for name in ("web.sh", "faucet.sh"):
        Path(name).chmod(0o755)
    git("add", ".")
    git("commit", "-qm", "fixture")

    write(".env", "local only")
    write("frontend/dist/index.html", '<script src="/assets/a.js"></script><link href="/assets/a.css">')
    for name in ("drop.svg", "assets/a.js", "assets/a.css"):
        write("frontend/dist/" + name, name)
    write("frontend/dist/.vite/license.md", "@lucide/vue\nISC Copyright icons\n@vue/runtime-dom")
    write("frontend/node_modules/@lucide/vue/LICENSE", "ISC Copyright icons")
    for package in ("vue", "vite", "@vitejs/plugin-vue"):
        directory = "frontend/node_modules/" + package
        write(directory + "/package.json", '{"version": "1.0.0"}')
        license_file = "/LICENSE.md" if package == "vite" else "/LICENSE"
        write(directory + license_file, "MIT Copyright " + package)
    return git("rev-parse", "HEAD")


def test_reproducible_package_and_checksum(repo):
    pkg.build(TAG, repo, Path("one"))
    pkg.build(TAG, repo, Path("two"))
    data = (Path("one") / NAME).read_bytes()
    assert data == (Path("two") / NAME).read_bytes()
    assert Path("one/SHA256SUMS").read_text() == f"{hashlib.sha256(data).hexdigest()}  {NAME}\n"
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        assert len(archive.getnames()) == 14
        assert archive.getmember(PREFIX + "web.sh").mode == 0o755
        assert archive.extractfile(PREFIX + "scripts/web.py").read() == b"scripts/web.py"
        assert archive.extractfile(PREFIX + "README.md").read() == b"README.md"
        notices = archive.extractfile(PREFIX + "THIRD_PARTY_NOTICES.md").read()
        assert all(package in notices for package in (b"vue", b"vite", b"@vitejs/plugin-vue"))
    pkg.verify_archive(data, TAG)
    with pytest.raises(FileExistsError):
        pkg.build(TAG, repo, Path("one"))
    with pytest.raises(Stop):
        pkg.verify_archive(data, "v0.4.2")
    with pytest.raises(Stop):
        pkg.verify_archive(data + data, TAG)
    with pytest.raises(Stop):
        pkg.verify_archive(gzip.compress(gzip.decompress(data) + b"hidden"), TAG)


def test_reject_different_commit_and_changed_sources(repo):
    with pytest.raises(Stop):
        pkg.build(TAG, "a" * 40, Path("out"))
    write("README.md", "changed")
    with pytest.raises(subprocess.CalledProcessError):
        pkg.build(TAG, repo, Path("out"))
    assert not Path("out").exists()
    files, timestamp = pkg._sources(repo)
    files.update(pkg._web())
    files["README.md"] = b"changed"
    with pytest.raises(Stop, match="源码"):
        pkg.verify_archive(gzip.compress(pkg._tar(files, PREFIX, timestamp)), TAG, repo)


def test_oversized_valid_gzip_stops_before_parsing():
    raw = pkg._tar({f"docs/file{i}.md": b"a" * 3_000_000 for i in range(6)}, PREFIX, 0)
    assert len(raw) > pkg.MAX_TAR
    with pytest.raises(Stop, match="超限"):
        pkg.verify_archive(gzip.compress(raw), TAG)


@pytest.mark.parametrize("existing", [NAME, "SHA256SUMS"])
def test_partial_output_is_never_changed(repo, existing):
    out = Path("out")
    out.mkdir()
    (out / existing).write_bytes(b"original")
    with pytest.raises(FileExistsError):
        pkg.build(TAG, repo, out)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == {existing: b"original"}


def test_failed_checksum_write_leaves_no_partial_directory(repo, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("out of space")

    monkeypatch.setattr(Path, "write_text", fail)
    with pytest.raises(OSError, match="out of space"):
        pkg.build(TAG, repo, Path("out"))
    assert not Path("out").exists()


def test_reject_tracked_web_outputs(repo):
    name = "frontend/dist/extra.js"
    write(name, "dummy")
    git("add", "-f", name)
    git("commit", "-qm", "extra")
    with pytest.raises(Stop):
        pkg.build(TAG, git("rev-parse", "HEAD"), Path("out"))


def test_reject_symlinks(repo):
    link = Path("frontend/dist/assets/extra.js")
    link.symlink_to("a.js")
    with pytest.raises(Stop):
        pkg.build(TAG, repo, Path("out"))
    link.unlink()
    Path("scripts/extra.py").symlink_to("web.py")
    git("add", "scripts/extra.py")
    git("commit", "-qm", "symlink")
    with pytest.raises(Stop):
        pkg.build(TAG, git("rev-parse", "HEAD"), Path("out"))


@pytest.mark.parametrize(("name", "content"), [
    ("frontend/dist/source.map", "source"),
    ("frontend/dist/assets/a.js", "-" * 5 + "BEGIN PRIVATE KEY" + "-" * 5),
    ("frontend/dist/assets/a.css", "binary\0"),
    ("frontend/dist/.vite/license.md", "no license"),
    ("frontend/dist/index.html", '<script src="/assets/absent.js"></script><link href="/assets/a.css">'),
])
def test_reject_invalid_web_before_writing(repo, name, content):
    write(name, content)
    with pytest.raises(Stop):
        pkg.build(TAG, repo, Path("out"))
    assert not Path("out").exists()


@pytest.mark.parametrize(("name", "kind"), [
    ("", tarfile.REGTYPE), ("/absolute", tarfile.REGTYPE), ("scripts//web.py", tarfile.REGTYPE),
    ("frontend/dist/assets/../index.html", tarfile.REGTYPE),
    ("frontend/dist/assets/./chunk.js", tarfile.REGTYPE),
    ("frontend/dist/assets/..\\chunk.js", tarfile.REGTYPE),
    ("../outside", tarfile.REGTYPE), ("web.sh", tarfile.SYMTYPE), ("web.sh", tarfile.LNKTYPE),
    ("web.sh", tarfile.FIFOTYPE), (".env", tarfile.REGTYPE), ("secrets.pem", tarfile.REGTYPE),
    ("docs/key.zip", tarfile.REGTYPE), ("frontend/credentials.json", tarfile.REGTYPE),
])
def test_mirror_rejects_unexpected_archive_members(name, kind):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        member = tarfile.TarInfo(PREFIX + name)
        member.type = kind
        archive.addfile(member)
    with pytest.raises(Stop, match="目录|文件类型|源码路径"):
        pkg.verify_archive(stream.getvalue(), TAG)


def test_reject_mode_change_or_duplicate_member(repo):
    files, timestamp = pkg._sources(repo)
    files.update(pkg._web())
    for duplicate in (False, True):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in sorted(files.items()):
                info = tarfile.TarInfo(PREFIX + name)
                info.size = len(data)
                info.mode = pkg._mode(name)
                info.mtime = timestamp
                if name == "web.sh":
                    if duplicate:
                        archive.addfile(info, io.BytesIO(data))
                    else:
                        info.mode = 0o777
                archive.addfile(info, io.BytesIO(data))
        with pytest.raises(Stop, match="文件类型|权限"):
            pkg.verify_archive(stream.getvalue(), TAG)
