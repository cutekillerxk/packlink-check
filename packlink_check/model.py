"""A case-sensitive, virtual filesystem. No OS path calls belong in this module."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_PATH = 4096
MAX_PARTS = 256
MAX_NAME_CHARS = 64 * 1024 * 1024
MAX_HOPS = 40
_DRIVE = re.compile(r"^[A-Za-z]:")


class InputError(Exception):
    """The artifact could not be inspected unambiguously."""


def rooted(path: str) -> bool:
    """Absolute POSIX, drive-qualified, UNC, extended or drive-relative paths."""
    return path.startswith(("/", "\\")) or bool(_DRIVE.match(path))


def relative_name(raw: str, *, allow_root: bool = False) -> str:
    """Canonicalize entry *names*. Link *targets* must keep their dot segments."""
    if not raw or len(raw) > MAX_PATH or "\x00" in raw:
        raise InputError("an entry name is empty, too long, or contains NUL")
    if rooted(raw) or "\\" in raw:
        raise InputError(f"expected a portable root-relative path: {raw!r}")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if len(parts) > MAX_PARTS:
        raise InputError(f"more than {MAX_PARTS} path components: {raw!r}")
    if ".." in parts or (parts and rooted(parts[0])) or (not parts and not allow_root):
        raise InputError(f"expected a path inside the artifact: {raw!r}")
    return "/".join(parts)


@dataclass(frozen=True, slots=True)
class Node:
    kind: str
    target: str = ""


DIRECTORY = Node("directory")
FILE = Node("file")


def link(target: str) -> Node:
    if not target or "\x00" in target or len(target) > MAX_PATH:
        raise InputError("a link target is empty, too long, or contains NUL")
    if target.count("/") >= MAX_PARTS:
        raise InputError(f"link target exceeds {MAX_PARTS} path components")
    return Node("link", target)


class Tree:
    """One snapshot including implicit archive directories, without file content."""

    def __init__(self, max_entries: int):
        self.max_entries = max_entries
        self.entries: dict[str, Node] = {"": DIRECTORY}
        self.name_chars = 0
        self._spellings: dict[str, str | None] | None = None

    def _insert(self, path: str, node: Node) -> None:
        if len(self.entries) > self.max_entries:
            raise InputError(f"more than {self.max_entries} entries including implicit directories")
        self.name_chars += len(path) + len(node.target)
        if self.name_chars > MAX_NAME_CHARS:
            raise InputError("entry names and link targets exceed 64 Mi characters")
        self.entries[path] = node
        self._spellings = None

    def add(self, raw: str, node: Node) -> None:
        path = relative_name(raw, allow_root=node is DIRECTORY)
        if node is not DIRECTORY and raw.endswith("/"):
            raise InputError(f"non-directory entry ends in '/': {raw!r}")
        if path in self.entries:
            if node is DIRECTORY and self.entries[path] is DIRECTORY:
                return  # directory entries in an archive can follow their contents
            raise InputError(f"duplicate or conflicting entry: {path!r}")

        parent = path.rpartition("/")[0]
        missing: list[str] = []
        while parent not in self.entries:
            missing.append(parent)
            parent = parent.rpartition("/")[0]
        if self.entries[parent] is not DIRECTORY:
            raise InputError(f"entry {path!r} is nested under a file or link: {parent!r}")
        for directory in reversed(missing):
            self._insert(directory, DIRECTORY)
        self._insert(path, node)

    def subtree(self, raw: str) -> Tree:
        base = relative_name(raw, allow_root=True)
        if not base:
            return self
        if self.entries.get(base) is not DIRECTORY:
            raise InputError(f"--root must identify a real directory: {base!r}")
        result = Tree(self.max_entries)
        prefix = base + "/"
        for name, node in self.entries.items():
            if name.startswith(prefix):
                result._insert(name[len(prefix) :], node)
        return result

    def links(self) -> list[str]:
        return sorted(name for name, node in self.entries.items() if node.kind == "link")

    def spelling(self, missing: str) -> str | None:
        """Find an unambiguous, case-only spelling hint on the first miss."""
        if self._spellings is None:
            self._spellings = {}
            for name in self.entries:
                key = name.casefold()
                self._spellings[key] = name if key not in self._spellings else None
        return self._spellings.get(missing.casefold())


@dataclass(frozen=True, slots=True)
class Step:
    path: str
    target: str


@dataclass(frozen=True, slots=True)
class Finding:
    code: str
    path: str
    at: str
    chain: list[Step]
    suggestion: str | None = None


@dataclass(slots=True)
class _Walk:
    """Resolve one path, expanding symlinks *before* processing later '..'."""

    tree: Tree
    path: str
    chain: list[Step] = field(default_factory=list)
    active: set[str] = field(default_factory=set)
    folders: list[str] = field(default_factory=list)

    def issue(self, code: str, at: str, suggestion: str | None = None) -> Finding:
        return Finding(code, self.path, at, self.chain, suggestion)

    def expand(self, name: str, target: str) -> Node | Finding:
        if len(self.chain) >= MAX_HOPS:
            return self.issue("hop-limit", name)
        absolute = rooted(target)
        self.chain.append(Step(name, "<absolute>" if absolute else target))
        if absolute:
            return self.issue("absolute", name)
        if "\\" in target:
            return self.issue("backslash", name)
        if name in self.active:
            return self.issue("cycle", name)
        # A link can legitimately occur twice in one path, e.g. here/here/file
        # where 'here' points at '.'. Only re-entry during expansion is a loop.
        self.active.add(name)
        result = self.walk(target, owner=name)
        self.active.remove(name)
        return result

    def walk(self, relative: str, owner: str = "") -> Node | Finding:
        parts = relative.split("/")
        node = DIRECTORY
        for index, component in enumerate(parts):
            if component in ("", "."):
                continue
            if component == "..":
                if not self.folders:
                    return self.issue("outside", owner or self.path)
                self.folders.pop()
                continue
            name = "/".join((*self.folders, component))
            if len(name) > MAX_PATH or len(self.folders) >= MAX_PARTS:
                return self.issue("path-limit", name[:MAX_PATH])
            node = self.tree.entries.get(name)
            if node is None:
                spelling = self.tree.spelling(name)
                return self.issue("case-mismatch" if spelling else "missing", name, spelling)
            if node is DIRECTORY:
                self.folders.append(component)
            elif node.kind == "tar-hard-link":
                if node.target:
                    return self.issue("hardlink-outside", node.target)
                node = FILE
            elif node.kind == "link":
                result = self.expand(name, node.target)
                if isinstance(result, Finding):
                    return result
                node = result
            if node is FILE and index < len(parts) - 1:
                # Includes a trailing slash or '/.' which both require a directory.
                return self.issue("not-directory", name)
        return node


def resolve(tree: Tree, name: str, *, directory: bool = False) -> Finding | None:
    result = _Walk(tree, name).walk(name + "/" if directory else name)
    return result if isinstance(result, Finding) else None
