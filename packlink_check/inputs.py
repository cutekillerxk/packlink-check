"""Read link metadata without unpacking archives or following child links."""

from __future__ import annotations

import bz2
import gzip
import os
import stat
import tarfile
import zipfile
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from .model import DIRECTORY, FILE, MAX_PATH, InputError, Node, Tree, link, relative_name, rooted

MIB = 1024 * 1024
MAX_ZIP_READ = 64 * MIB
MAX_TAR_READ = MIB
MAX_SHEBANG = 4096
ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x06\x06")


@dataclass(frozen=True, slots=True)
class Limits:
    entries: int = 250_000
    tar_mib: int = 8192


@dataclass(slots=True)
class Snapshot:
    tree: Tree
    kind: str


def _filesystem_node(entry: os.DirEntry[str]) -> Node:
    is_link = entry.is_symlink()
    if os.name == "nt":
        # A junction is not necessarily reported as a symlink by Python.
        info = entry.stat(follow_symlinks=False)
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            if info.st_reparse_tag not in (
                stat.IO_REPARSE_TAG_MOUNT_POINT,
                stat.IO_REPARSE_TAG_SYMLINK,
            ):
                raise InputError(f"unsupported Windows reparse point: {entry.name!r}")
            is_link = True
    if is_link:
        value = os.readlink(entry.path)
        if os.name == "nt" and not rooted(value):
            value = value.replace("\\", "/")
        return link(value)
    if entry.is_dir(follow_symlinks=False):
        return DIRECTORY
    if entry.is_file(follow_symlinks=False):
        return FILE
    raise InputError(f"unsupported special file: {entry.name!r}")


def _directory(root: Path, tree: Tree) -> None:
    todo = [(os.fspath(root), "")]
    while todo:
        folder, prefix = todo.pop()
        with os.scandir(folder) as children:
            for child in children:
                node = _filesystem_node(child)
                name = prefix + child.name
                tree.add(name, node)
                if node is DIRECTORY:
                    todo.append((child.path, name + "/"))


class _ZipSource:
    """Bound the central-directory read performed by zipfile before infolist()."""

    def __init__(self, source: BinaryIO):
        self.source = source
        self.size = source.seek(0, os.SEEK_END)

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        return self.source.seek(offset, whence)

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.source.tell()

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = max(0, self.size - self.tell())
        if size > MAX_ZIP_READ:
            raise InputError("ZIP central directory or metadata read exceeds 64 MiB")
        return self.source.read(size)


def _looks_like_zip(source: BinaryIO, magic: bytes) -> bool:
    """Accept a ZIP at byte zero or immediately after one bounded interpreter line."""
    if magic.startswith(ZIP_SIGNATURES):
        return True
    if not magic.startswith(b"#!"):
        return False
    try:
        line = source.readline(MAX_SHEBANG)
        return line.endswith(b"\n") and b"\0" not in line and source.read(4) in ZIP_SIGNATURES
    finally:
        # Zipfile handles offsets relative to the original file. A tar member
        # name can also begin with '#!', so preserve the fallback reader's origin.
        source.seek(0)


def _zip(source: BinaryIO, tree: Tree) -> None:
    with zipfile.ZipFile(_ZipSource(source)) as archive:
        if len(archive.infolist()) > tree.max_entries:
            raise InputError(f"more than {tree.max_entries} ZIP entries")
        for item in archive.infolist():
            # orig_filename retains NULs and backslashes that ZipInfo can normalize.
            name = item.orig_filename
            unix_type = (
                stat.S_IFMT(item.external_attr >> 16) if item.create_system in (3, 19) else 0
            )
            if unix_type == stat.S_IFLNK:
                if item.file_size > MAX_PATH or item.compress_size > 64 * 1024:
                    raise InputError(f"oversized ZIP link: {name!r}")
                if item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise InputError(f"unsupported ZIP link compression: {name!r}")
                if item.flag_bits & 1:
                    raise InputError(f"encrypted ZIP link: {name!r}")
                with archive.open(item) as stream:
                    value = stream.read(MAX_PATH + 1)
                if len(value) != item.file_size:
                    raise InputError(f"truncated ZIP link: {name!r}")
                node = link(value.decode("utf-8"))
            elif unix_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise InputError(f"unsupported ZIP entry: {name!r}")
            elif item.is_dir() or unix_type == stat.S_IFDIR:
                node = DIRECTORY
            else:
                node = FILE
            tree.add(name, node)


class _TarSource:
    """Bound uncompressed offsets and individual metadata requests."""

    def __init__(self, source: BinaryIO, limit: int):
        self.source = source
        self.limit = limit

    def tell(self) -> int:
        return self.source.tell()

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        if whence == os.SEEK_CUR:
            offset += self.tell()
        elif whence != os.SEEK_SET:
            raise InputError("unsupported tar seek")
        if offset < self.tell() or offset > self.limit:
            raise InputError("tar has a backward offset or exceeds --max-tar-mib")
        return self.source.seek(offset)

    def read(self, size: int = -1) -> bytes:
        if size < 0 or size > MAX_TAR_READ:
            raise InputError("tar metadata read exceeds 1 MiB")
        if self.tell() + size > self.limit:
            raise InputError("uncompressed tar exceeds --max-tar-mib")
        return self.source.read(size)


class _StrictInfo(tarfile.TarInfo):
    def _proc_member(self, archive: tarfile.TarFile) -> tarfile.TarInfo:
        # Newer tarfile versions chunk long reads. Enforce the declared size
        # before the parser assembles an extended header on any Python version.
        if (
            self.type
            in (
                tarfile.GNUTYPE_LONGNAME,
                tarfile.GNUTYPE_LONGLINK,
                tarfile.XHDTYPE,
                tarfile.XGLTYPE,
                tarfile.SOLARIS_XHDTYPE,
            )
            and not 0 <= self.size <= MAX_TAR_READ
        ):
            raise InputError("tar metadata read exceeds 1 MiB or has negative size")
        if self.type == tarfile.GNUTYPE_SPARSE:
            raise InputError("sparse tar entries are unsupported")
        return super()._proc_member(archive)

    @classmethod
    def fromtarfile(cls, archive: tarfile.TarFile) -> tarfile.TarInfo:
        # tarfile can treat a malformed second header as end of archive.
        try:
            return super().fromtarfile(archive)
        except tarfile.EOFHeaderError:
            raise
        except tarfile.HeaderError as exc:
            raise InputError(f"invalid tar header: {exc}") from exc


def _hard_link(tree: Tree, item: tarfile.TarInfo, prefix: str | None) -> Node:
    """Resolve a tar hard link in archive order, before selecting the deploy tree."""
    target = relative_name(item.linkname)
    previous = tree.entries.get(target)
    if previous is None or previous.kind not in ("file", "tar-hard-link"):
        raise InputError(f"tar hard link needs a prior regular file: {item.name!r}")
    if prefix is None:
        # Full extraction creates the shared inode before the subtree moves.
        return FILE
    if not target.startswith(prefix):
        # A selective extractor needs this exact earlier name, even when an
        # equivalent file exists elsewhere in the selected subtree.
        return Node("tar-hard-link", target)
    # An earlier in-scope alias may itself depend on an unselected member.
    return previous if previous.kind == "tar-hard-link" else Node("tar-hard-link")


def _tar(source: BinaryIO, tree: Tree, limits: Limits, prefix: str | None) -> None:
    bounded = _TarSource(source, limits.tar_mib * MIB)
    with tarfile.open(fileobj=bounded, mode="r:", tarinfo=_StrictInfo) as archive:
        count = 0
        while (item := archive.next()) is not None:
            # next() normally retains every TarInfo. We only need the path index.
            archive.members.clear()
            count += 1
            if count > limits.entries:
                raise InputError(f"more than {limits.entries} tar entries")
            if item.size < 0 or item.issparse():
                raise InputError(f"negative size or sparse tar entry: {item.name!r}")
            if item.issym():
                node = link(item.linkname)
            elif item.islnk():
                node = _hard_link(tree, item, prefix)
            elif item.isdir():
                node = DIRECTORY
            elif item.isfile():
                node = FILE
            else:
                raise InputError(f"unsupported tar entry: {item.name!r}")
            tree.add(item.name, node)


def scan(path: Path, limits: Limits, *, extract_root: str | None = None) -> Snapshot:
    tree = Tree(limits.entries)
    mode = path.stat().st_mode
    if stat.S_ISDIR(mode):
        _directory(path, tree)
        return Snapshot(tree, "directory")
    if not stat.S_ISREG(mode):
        raise InputError("expected a directory or regular archive file")
    with ExitStack() as stack:
        source = stack.enter_context(path.open("rb"))
        magic = source.read(6)
        source.seek(0)
        if _looks_like_zip(source, magic):
            _zip(source, tree)
            return Snapshot(tree, "zip")
        if magic.startswith(b"\x1f\x8b"):
            source = stack.enter_context(gzip.GzipFile(fileobj=source))
            kind = "tar.gz"
        elif magic.startswith(b"BZh"):
            source = stack.enter_context(bz2.BZ2File(source))
            kind = "tar.bz2"
        elif magic.startswith((b"\xfd7zXZ\x00", b"\x28\xb5\x2f\xfd")):
            raise InputError("unsupported compression: use plain tar, gzip, bzip2 or ZIP")
        else:
            kind = "tar"
        prefix = None
        if extract_root is not None:
            base = relative_name(extract_root, allow_root=True)
            prefix = base + "/" if base else ""
        _tar(source, tree, limits, prefix)
        return Snapshot(tree, kind)
