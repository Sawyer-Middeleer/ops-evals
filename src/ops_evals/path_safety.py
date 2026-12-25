"""Parameterized path-safety, secret/VCS exclusion policy, and corpus manifest helpers."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any

_RESERVED_WINDOWS_NAME_RE = re.compile(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?")


def _normalized_parts(path: str) -> list[str]:
    return [part for part in path.replace("\\", "/").casefold().split("/") if part not in ("", ".")]


@dataclass(frozen=True)
class PathPolicy:
    """Immutable exclusion policy for corpus snapshots and workspace traversal."""

    version: int = 1
    excluded_directories: tuple[str, ...] = (".git", ".ssh", ".aws", ".azure", ".gnupg")
    excluded_names: tuple[str, ...] = (
        ".env",
        ".envrc",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".git-credentials",
        "credentials",
        ".secrets",
        "auth.json",
        "token.json",
        "tokens.json",
    )
    excluded_suffixes: tuple[str, ...] = (".pem", ".key", ".p12", ".pfx", ".kdbx")
    excluded_prefixes: tuple[str, ...] = (
        ".env.",
        "id_rsa",
        "id_ed25519",
        "client_secret",
        "service-account",
        "service_account",
    )
    excluded_auth_stems: tuple[str, ...] = ("credentials", "secrets", "secret")
    excluded_paths: tuple[str, ...] = ()
    unsupported: tuple[str, ...] = ("symlinks", "submodules", "casefold-collisions", "unsafe-paths")

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "excluded_directories": list(self.excluded_directories),
            "excluded_names": list(self.excluded_names),
            "excluded_suffixes": list(self.excluded_suffixes),
            "excluded_prefixes": list(self.excluded_prefixes),
            "excluded_auth_stems": list(self.excluded_auth_stems),
            "excluded_paths": list(self.excluded_paths),
            "unsupported": list(self.unsupported),
        }

    def extend(
        self,
        *,
        excluded_directories: tuple[str, ...] = (),
        excluded_names: tuple[str, ...] = (),
        excluded_suffixes: tuple[str, ...] = (),
        excluded_prefixes: tuple[str, ...] = (),
        excluded_auth_stems: tuple[str, ...] = (),
        excluded_paths: tuple[str, ...] = (),
    ) -> PathPolicy:
        """Return a new PathPolicy adding organization-specific exclusions."""
        return PathPolicy(
            version=self.version,
            excluded_directories=tuple(dict.fromkeys((*self.excluded_directories, *excluded_directories))),
            excluded_names=tuple(dict.fromkeys((*self.excluded_names, *excluded_names))),
            excluded_suffixes=tuple(dict.fromkeys((*self.excluded_suffixes, *excluded_suffixes))),
            excluded_prefixes=tuple(dict.fromkeys((*self.excluded_prefixes, *excluded_prefixes))),
            excluded_auth_stems=tuple(dict.fromkeys((*self.excluded_auth_stems, *excluded_auth_stems))),
            excluded_paths=tuple(dict.fromkeys((*self.excluded_paths, *excluded_paths))),
            unsupported=self.unsupported,
        )

    def permits(self, path: str) -> bool:
        """Return True when path violates none of the exclusion rules."""
        parts = _normalized_parts(path)
        if ".." in parts:
            return False
        excluded_dirs = frozenset(entry.casefold() for entry in self.excluded_directories)
        excluded_names = frozenset(entry.casefold() for entry in self.excluded_names)
        excluded_suffixes = tuple(entry.casefold() for entry in self.excluded_suffixes)
        excluded_prefixes = tuple(entry.casefold() for entry in self.excluded_prefixes)
        excluded_stems = frozenset(entry.casefold() for entry in self.excluded_auth_stems)
        excluded_seqs = tuple(seq for entry in self.excluded_paths if (seq := tuple(_normalized_parts(entry))))
        if any(part in excluded_dirs for part in parts):
            return False
        for part in parts:
            if part in excluded_names or part.endswith(excluded_suffixes) or part.startswith(excluded_prefixes):
                return False
            if part.rsplit(".", 1)[0] in excluded_stems and not part.endswith(".md"):
                return False
        for seq in excluded_seqs:
            width = len(seq)
            if len(parts) >= width and any(tuple(parts[i : i + width]) == seq for i in range(len(parts) - width + 1)):
                return False
        return True


DEFAULT_POLICY = PathPolicy()


def relative_path(value: str, *, empty: bool = False) -> str:
    """Accept portable relative paths only, including when running on POSIX."""
    if not isinstance(value, str) or (not value and not empty):
        raise ValueError("A nonempty relative path is required")
    if not value and empty:
        return ""
    if any(c in value for c in '\\<>"|?*') or any(ord(c) < 32 for c in value):
        raise ValueError("Unsafe path characters")
    parts = value.split("/")
    if any(p in {"", ".", ".."} or ":" in p or p.endswith((".", " ")) for p in parts):
        raise ValueError("Unsafe relative path")
    if any(_RESERVED_WINDOWS_NAME_RE.fullmatch(p) or PureWindowsPath(p).is_reserved() for p in parts):
        raise ValueError("Nonportable path")
    return value


def permitted(path: str, *, policy: PathPolicy = DEFAULT_POLICY) -> bool:
    """Return True when a relative or absolute path violates none of policy's rules."""
    return policy.permits(path)


def linked(path: Path) -> bool:
    """Reject symlinks and Windows reparse points, including on Python 3.11."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def is_contained_regular_file(folder: Path, file_path: Path) -> bool:
    """Reject symlinks/reparse points under folder or resolved paths escaping folder."""
    try:
        resolved_folder = folder.resolve()
        resolved_file = file_path.resolve()
    except OSError:
        return False
    if linked(folder) or linked(resolved_folder) or linked(file_path) or linked(resolved_file):
        return False
    if resolved_file == resolved_folder or not resolved_file.is_relative_to(resolved_folder):
        return False

    rel = resolved_file.relative_to(resolved_folder)
    cur = resolved_folder
    for part in rel.parts:
        cur = cur / part
        if linked(cur):
            return False

    raw_start = file_path if file_path.is_absolute() else (Path.cwd() / file_path)
    current = raw_start.parent
    while True:
        if linked(current):
            return False
        try:
            if current.resolve() == resolved_folder:
                break
        except OSError:
            return False
        if current == current.parent:
            return False
        current = current.parent

    return resolved_file.is_file()


def local_files(root: Path, *, policy: PathPolicy = DEFAULT_POLICY) -> list[str]:
    """List safe regular files, pruning forbidden directories before descent."""
    root = Path(root)
    if linked(root) or not root.is_dir():
        raise ValueError("Root must be a real directory")
    files: list[str] = []
    seen: set[str] = set()

    def walk(directory: Path, prefix: str = "") -> None:
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                path = prefix + entry.name
                if not policy.permits(path):
                    continue
                relative_path(path)
                if path.casefold() in seen:
                    raise ValueError(f"Casefold path collision: {path}")
                seen.add(path.casefold())
                if linked(Path(entry.path)):
                    raise ValueError(f"Linked path denied: {path}")
                mode = entry.stat(follow_symlinks=False).st_mode
                if stat.S_ISDIR(mode):
                    walk(Path(entry.path), path + "/")
                elif stat.S_ISREG(mode):
                    files.append(path)
                else:
                    raise ValueError(f"Nonregular path denied: {path}")

    walk(root)
    return sorted(files)


def copy_permitted_tree(source: Path, destination: Path, *, policy: PathPolicy = DEFAULT_POLICY) -> None:
    """Replace destination with a fresh copy of every permitted regular file under source."""
    source, destination = Path(source), Path(destination)
    if linked(destination):
        raise ValueError("Copy destination must not be a symlink or reparse point")
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    for rel in local_files(source, policy=policy):
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / rel, target)


def file_manifest(root: Path, *, policy: PathPolicy = DEFAULT_POLICY) -> dict[str, str]:
    """Compute SHA-256 digests for every permitted regular file under root."""
    result: dict[str, str] = {}
    for path in local_files(root, policy=policy):
        with (Path(root) / path).open("rb") as stream:
            result[path] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def diff_manifest(root: Path, before: dict[str, str], *, policy: PathPolicy = DEFAULT_POLICY) -> dict:
    """Compute created, modified, deleted, and Markdown contents relative to before."""
    after = file_manifest(root, policy=policy)
    created = sorted(after.keys() - before.keys())
    modified = sorted(path for path in after.keys() & before.keys() if after[path] != before[path])
    contents: dict[str, str] = {}
    unreadable: list[dict[str, str]] = []
    for path in created + modified:
        if path.lower().endswith(".md"):
            try:
                contents[path] = (Path(root) / path).read_text(encoding="utf-8")
            except (UnicodeError, OSError) as exc:
                unreadable.append({"path": path, "error": str(exc)})
    return {
        "created": created,
        "modified": modified,
        "deleted": sorted(before.keys() - after.keys()),
        "contents": contents,
        "unreadable": unreadable,
    }
