"""只核對第 8 關的驗收鏈與檔案一致性。美術品質仍須獨立目視複審。"""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/vrm-portrait-fit/scripts"
sys.path.insert(0, str(SCRIPTS))
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def directory(path):
    path = Path(path).absolute()
    # macOS exposes its system temp directories under these two aliases.
    if sys.platform == "darwin" and path.parts[1:2] in (("tmp",), ("var",)):
        path = Path("/private", *path.parts[1:])
    resolved = path.resolve(strict=True)
    if resolved != Path(os.path.normpath(path)) or not resolved.is_dir():
        raise ValueError(f"需要實體目錄，路徑不得經過符號連結: {path}")
    return resolved


@contextmanager
def pinned(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW))
    try:
        yield fd
    finally:
        os.close(fd)


def validated_files(root):
    import check_stage
    files = check_stage.validate(root, stage=8)
    if not isinstance(files, dict) or not files:
        raise ValueError("缺少第 8 關的驗收清單")
    seen = set()
    for name, digest in files.items():
        if (not isinstance(name, str) or any(c in name for c in ("\\", ":", "\0"))
                or any(not part or part.endswith((".", " ")) for part in name.split("/"))):
            raise ValueError(f"不安全的相對路徑: {name!r}")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in seen:
            raise ValueError(f"封包路徑衝突: {name}")
        seen.add(key)
        if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError(f"缺少有效 SHA-256: {name}")
    for key in seen:
        if any(parent.as_posix() in seen for parent in Path(key).parents):
            raise ValueError(f"封包路徑衝突: {key}")
    return files.copy()


@contextmanager
def source(root_fd, name):
    # Resolve each component from a held directory, never through a symlink.
    parts = name.split("/")
    parent = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, DIR_FLAGS, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"只接受一般檔案: {name}")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                yield stream, info
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def pack(archive, root_fd, files):
    stamps = {}
    for name, digest in sorted(files.items()):
        with source(root_fd, name) as (stream, info):
            entry = ZipInfo(name)
            entry.file_size = info.st_size
            entry.compress_type = ZIP_DEFLATED
            entry.external_attr = (0o100755 if info.st_mode & 0o111 else 0o100644) << 16
            sha = hashlib.sha256()
            with archive.open(entry, "w") as dest:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    sha.update(block)
                    dest.write(block)
            if sha.hexdigest() != digest or stamp(info) != stamp(os.fstat(stream.fileno())):
                raise ValueError(f"內容與驗收版本不一致: {name}")
            stamps[name] = stamp(info)
    return stamps


@contextmanager
def new_zip(parent_fd, name):
    try:
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise FileExistsError(f"不覆寫現有檔案: {name}")
    tmp = f".release-{secrets.token_hex(16)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent_fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            yield stream
            if not os.path.samestat(os.fstat(stream.fileno()), os.stat(tmp, dir_fd=parent_fd, follow_symlinks=False)):
                raise ValueError("暫存檔已被替換")
        # Same-directory link publishes a complete ZIP and fails if the name was taken.
        os.link(tmp, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd, follow_symlinks=False)
    finally:
        os.unlink(tmp, dir_fd=parent_fd)


def release(root, output):
    root = directory(root)
    output = Path(output)
    parent = directory(output.parent)
    with pinned(root) as root_fd, pinned(parent) as parent_fd:
        with new_zip(parent_fd, output.name) as stream:
            files = validated_files(root)
            with ZipFile(stream, "w") as archive:
                stamps = pack(archive, root_fd, files)
            stream.flush()
            os.fsync(stream.fileno())
            packed = stamp(os.fstat(stream.fileno()))
            if validated_files(root) != files:
                raise ValueError("打包期間驗收清單已變更")
            for name, before in stamps.items():
                with source(root_fd, name) as (_, info):
                    if stamp(info) != before:
                        raise ValueError(f"打包期間檔案已變更: {name}")
            for path, fd in ((root, root_fd), (parent, parent_fd)):
                if directory(path) != path or not os.path.samestat(path.stat(), os.fstat(fd)):
                    raise ValueError(f"打包期間目錄已變更: {path}")
            if packed != stamp(os.fstat(stream.fileno())):
                raise ValueError("打包期間暫存檔已變更")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("character_dir", metavar="CHARACTER_DIR", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="指定現有目錄下的新 ZIP 檔")
    args = parser.parse_args()
    try:
        release(args.character_dir, args.output)
    except Exception as exc:
        parser.exit(1, f"交付中止，{exc}\n")
    print(f"已建立 {args.output}。{__doc__}")


if __name__ == "__main__":
    main()
