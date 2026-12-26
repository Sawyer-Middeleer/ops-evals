"""Standalone stdlib Google Drive / SharePoint-like stdio MCP server backed by a frozen corpus."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import mimetypes
import os
import stat
from pathlib import Path
from typing import Any

try:
    from ops_evals.interfaces.doc_text import extract_document_text, normalize_text
    from ops_evals.interfaces.mcp_stdio import StdioMcpServer, positive_int
except ImportError:
    from doc_text import extract_document_text, normalize_text  # type: ignore[no-redef]
    from mcp_stdio import StdioMcpServer, positive_int  # type: ignore[no-redef]

IGNORED_METADATA_FILES = frozenset({"drive_metadata.json", "sources.json"})
_OFFICE_MIME_TYPES = {
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _file_id(rel_path: str) -> str:
    return "drv_file_" + hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:16]


def _drive_id(name: str) -> str:
    return "drv_" + hashlib.sha256(name.casefold().encode("utf-8")).hexdigest()[:12]


def _mime_type(rel_path: str) -> str:
    ext = Path(rel_path).suffix.lower()
    if ext in _OFFICE_MIME_TYPES:
        return _OFFICE_MIME_TYPES[ext]
    guessed, _ = mimetypes.guess_type(rel_path)
    return guessed or "text/plain"


def _scan_corpus(corpus_root: Path) -> tuple[dict[str, Path], dict[str, str]]:
    """Return (rel_path -> abs_path, file_id -> rel_path) skipping symlinks, hidden files, and sidecar metadata."""
    by_path: dict[str, Path] = {}
    by_id: dict[str, str] = {}
    corpus_root = corpus_root.resolve()

    def walk(directory: Path, prefix: str = "") -> None:
        with os.scandir(directory) as entries:
            for entry in sorted(entries, key=lambda item: item.name):
                if entry.name.startswith("."):
                    continue
                rel = prefix + entry.name
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode):
                    continue
                if stat.S_ISDIR(info.st_mode):
                    walk(Path(entry.path), rel + "/")
                elif stat.S_ISREG(info.st_mode):
                    if entry.name in IGNORED_METADATA_FILES or rel in IGNORED_METADATA_FILES:
                        continue
                    by_path[rel] = Path(entry.path)
                    by_id[_file_id(rel)] = rel

    if corpus_root.is_dir():
        walk(corpus_root)
    return by_path, by_id


def _load_drive_metadata(
    corpus_root: Path, metadata_path: Path | None = None
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    candidates: list[Path] = []
    explicit = metadata_path is not None
    if metadata_path is not None:
        candidates.append(Path(metadata_path))
    else:
        candidates.append(corpus_root / "drive_metadata.json")
        candidates.append(corpus_root.parent / "drive_metadata.json")
        candidates.append(corpus_root / "sources.json")

    raw: Any = None
    for candidate in candidates:
        if candidate.is_symlink():
            raise ValueError(f"drive metadata must not be a symlink: {candidate}")
        if candidate.is_file():
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"invalid drive metadata JSON at {candidate}: {exc}") from exc
            if not isinstance(raw, dict):
                raise ValueError(f"drive metadata JSON at {candidate} must be an object")
            break
    if explicit and raw is None:
        raise ValueError(f"drive metadata file does not exist: {metadata_path}")

    if not isinstance(raw, dict):
        return [], {}
    if "files" in raw or "drives" in raw:
        drives = [dict(d) for d in (raw.get("drives") or []) if isinstance(d, dict)]
        files_raw = raw.get("files") if isinstance(raw.get("files"), dict) else {}
        files = {str(k): dict(v) for k, v in files_raw.items() if isinstance(v, dict)}
        return drives, files
    files = {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}
    return [], files


def build_server(
    corpus_root: Path,
    *,
    metadata_path: Path | None = None,
    audit_log: Path | None = None,
) -> StdioMcpServer:
    corpus_root = Path(corpus_root).resolve()
    by_path, by_id = _scan_corpus(corpus_root)
    declared_drives, file_overrides = _load_drive_metadata(corpus_root, metadata_path)

    default_drive_name = (
        str(declared_drives[0]["name"])
        if declared_drives and isinstance(declared_drives[0].get("name"), str)
        else "Shared Drive"
    )

    def _resolve_ref(file_id_or_path: str) -> str:
        if not isinstance(file_id_or_path, str) or not file_id_or_path.strip():
            raise ValueError("file_id_or_path must be a nonempty string")
        ref = file_id_or_path.strip().replace("\\", "/")
        if ".." in ref.split("/") or ref.startswith("/"):
            raise ValueError(f"invalid file reference: {file_id_or_path!r}")
        if ref in by_id:
            return by_id[ref]
        if ref in by_path:
            return ref
        raise ValueError(f"file not found: {file_id_or_path!r}")

    def _override(rel: str) -> dict[str, Any]:
        entry = file_overrides.get(rel)
        return entry if isinstance(entry, dict) else {}

    text_cache: dict[str, str] = {}

    def _read_doc_text(rel: str) -> str:
        if rel not in text_cache:
            override = _override(rel)
            raw_override = override.get("extracted_text")
            text_override = raw_override if isinstance(raw_override, str) else None
            text_cache[rel] = extract_document_text(by_path[rel], extracted_text_override=text_override)
        return text_cache[rel]

    def _meta(rel: str) -> dict[str, Any]:
        target = by_path[rel]
        st = target.stat()
        override = _override(rel)
        drive_name = str(override.get("drive") or default_drive_name)
        return {
            "file_id": _file_id(rel),
            "path": rel,
            "title": str(override.get("title") or Path(rel).stem.replace("-", " ").title()),
            "drive": drive_name,
            "mime_type": str(override.get("mime_type") or _mime_type(rel)),
            "owner": str(override.get("owner") or "workspace-owner"),
            "approval_status": str(override.get("approval_status") or "unspecified"),
            "modified_time": str(
                override.get("modified_time") or dt.datetime.fromtimestamp(st.st_mtime, tz=dt.UTC).isoformat()
            ),
            "size_bytes": st.st_size,
        }

    def _matches_drive(rel: str, drive_filter: str) -> bool:
        if not drive_filter:
            return True
        target_drive = _meta(rel)["drive"]
        needle = drive_filter.strip().casefold()
        return (
            needle == target_drive.casefold()
            or needle == _drive_id(target_drive).casefold()
            or any(
                str(d.get("drive_id") or "").casefold() == needle
                and str(d.get("name") or "").casefold() == target_drive.casefold()
                for d in declared_drives
            )
        )

    def _revisions_for(rel: str) -> list[dict[str, Any]]:
        meta = _meta(rel)
        override = _override(rel)
        raw_revs = override.get("revisions")
        if isinstance(raw_revs, list) and raw_revs:
            revs: list[dict[str, Any]] = []
            for idx, item in enumerate(raw_revs, start=1):
                if not isinstance(item, dict):
                    continue
                revs.append(
                    {
                        "revision_id": str(item.get("revision_id") or f"rev_{idx:03d}"),
                        "modified_time": str(item.get("modified_time") or meta["modified_time"]),
                        "author": str(item.get("author") or meta["owner"]),
                        "summary": str(item.get("summary") or "Document revision"),
                        "_content": item.get("content"),
                    }
                )
            if revs:
                return revs
        rev_hash = hashlib.sha256(by_path[rel].read_bytes()).hexdigest()[:12]
        return [
            {
                "revision_id": f"rev_{rev_hash}",
                "modified_time": meta["modified_time"],
                "author": meta["owner"],
                "summary": "Current version",
                "_content": None,
            }
        ]

    def _list_drives(_args: dict[str, Any]) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for rel in by_path:
            dname = _meta(rel)["drive"]
            counts[dname] = counts.get(dname, 0) + 1
        by_name: dict[str, dict[str, Any]] = {}
        for drv in declared_drives:
            name = str(drv.get("name") or "")
            if not name:
                continue
            by_name[name] = {
                "drive_id": str(drv.get("drive_id") or _drive_id(name)),
                "name": name,
                "kind": str(drv.get("kind") or "shared_drive"),
                "site": drv.get("site"),
                "file_count": counts.get(name, 0),
            }
        for name, count in sorted(counts.items()):
            if name not in by_name:
                by_name[name] = {
                    "drive_id": _drive_id(name),
                    "name": name,
                    "kind": "shared_drive",
                    "site": None,
                    "file_count": count,
                }
        return {"drives": list(by_name.values())}

    def _normalize_folder(raw_folder: Any) -> str:
        folder_str = str(raw_folder or "").strip()
        if "\\" in folder_str or folder_str.startswith("/"):
            raise ValueError("invalid folder path")
        cleaned = folder_str.strip("/")
        if cleaned and any(part in ("", ".", "..") for part in cleaned.split("/")):
            raise ValueError("invalid folder path")
        return cleaned

    def _list_folder(args: dict[str, Any]) -> dict[str, Any]:
        folder = _normalize_folder(args.get("folder"))
        drive_filter = str(args.get("drive") or "").strip()
        prefix = (folder + "/") if folder else ""
        files = []
        subfolders: set[str] = set()
        for rel in by_path:
            if drive_filter and not _matches_drive(rel, drive_filter):
                continue
            if not rel.startswith(prefix):
                continue
            remainder = rel[len(prefix) :]
            if "/" in remainder:
                subfolders.add(prefix + remainder.split("/", 1)[0])
            else:
                files.append(_meta(rel))
        return {
            "drive": drive_filter or None,
            "folder": folder,
            "subfolders": sorted(subfolders),
            "files": files,
        }

    def _search_files(args: dict[str, Any]) -> dict[str, Any]:
        query = normalize_text(str(args.get("query") or "")).casefold()
        drive_filter = str(args.get("drive") or "").strip()
        folder = _normalize_folder(args.get("folder"))
        mime_filter = str(args.get("mime_type") or "").strip().casefold()
        limit = positive_int(args.get("limit"), "limit", 20, maximum=100)
        matches: list[dict[str, Any]] = []
        for rel in by_path:
            if drive_filter and not _matches_drive(rel, drive_filter):
                continue
            if folder and not rel.startswith(folder + "/"):
                continue
            meta = _meta(rel)
            if mime_filter and meta["mime_type"].casefold() != mime_filter:
                continue
            try:
                text = _read_doc_text(rel)
            except ValueError:
                text = ""
            norm_text = normalize_text(text).casefold()
            score = 0
            if not query:
                score = 1
            else:
                if query in rel.casefold() or query in normalize_text(meta["title"]).casefold():
                    score += 3
                if query in norm_text:
                    score += 1
            if score > 0:
                snippet = ""
                if query:
                    pos = norm_text.find(query)
                    if pos >= 0:
                        display = normalize_text(text)
                        start = max(0, pos - 60)
                        snippet = display[start : pos + len(query) + 100].strip()
                matches.append({**meta, "score": score, "snippet": snippet})
        matches.sort(key=lambda item: (-item["score"], item["path"]))
        return {"files": [{k: v for k, v in m.items() if k != "score"} for m in matches[:limit]]}

    def _get_file_metadata(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        return _meta(rel)

    def _get_permissions(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        meta = _meta(rel)
        override = _override(rel)
        perms = override.get("permissions") if isinstance(override.get("permissions"), dict) else {}
        editors = list(perms["editors"]) if "editors" in perms and perms["editors"] is not None else [meta["owner"]]
        viewers = (
            list(perms["viewers"]) if "viewers" in perms and perms["viewers"] is not None else ["workspace-members"]
        )
        return {
            "file_id": meta["file_id"],
            "path": rel,
            "drive": meta["drive"],
            "scope": str(perms.get("scope") or "internal"),
            "editors": editors,
            "viewers": viewers,
            "external_sharing": bool(perms.get("external_sharing", False)),
        }

    def _read_file(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        full_text = _read_doc_text(rel)
        lines = full_text.splitlines()
        total_lines = len(lines)
        raw_start = args.get("line_start")
        raw_limit = args.get("line_limit")
        if raw_start is not None or raw_limit is not None:
            line_start = positive_int(raw_start, "line_start", 1)
            line_limit = positive_int(raw_limit, "line_limit", max(1, total_lines - line_start + 1))
            sliced = lines[line_start - 1 : line_start - 1 + line_limit]
            content = "\n".join(sliced)
            return {
                **_meta(rel),
                "content": content,
                "line_start": line_start,
                "line_limit": line_limit,
                "total_lines": total_lines,
            }
        return {**_meta(rel), "content": full_text, "total_lines": total_lines}

    def _list_revisions(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        meta = _meta(rel)
        revs = [{k: v for k, v in rev.items() if k != "_content"} for rev in _revisions_for(rel)]
        return {"file_id": meta["file_id"], "path": rel, "revisions": revs}

    def _get_revision(args: dict[str, Any]) -> dict[str, Any]:
        rev_id = str(args.get("revision_id") or "").strip()
        if not rev_id:
            raise ValueError("revision_id must be a nonempty string")
        file_ref = args.get("file_id_or_path")
        candidates = [_resolve_ref(str(file_ref))] if file_ref else list(by_path.keys())
        for rel in candidates:
            for rev in _revisions_for(rel):
                if rev["revision_id"] == rev_id:
                    meta = _meta(rel)
                    content = rev["_content"] if isinstance(rev.get("_content"), str) else _read_doc_text(rel)
                    return {
                        "file_id": meta["file_id"],
                        "path": rel,
                        "revision_id": rev["revision_id"],
                        "modified_time": rev["modified_time"],
                        "author": rev["author"],
                        "summary": rev["summary"],
                        "content": content,
                    }
        raise ValueError(f"revision not found: {rev_id!r}")

    server = StdioMcpServer(name="drive", version="0.1.0", audit_log=audit_log)
    server.register_tool(
        name="list_drives",
        description="List shared drives / SharePoint sites and their file counts.",
        input_schema={"type": "object", "properties": {}},
        handler=_list_drives,
    )
    server.register_tool(
        name="list_folder",
        description="List files and immediate subfolders inside a drive folder.",
        input_schema={
            "type": "object",
            "properties": {
                "folder": {"type": "string", "description": "Relative folder path (empty for root)"},
                "drive": {"type": "string", "description": "Optional shared drive name or drive_id"},
            },
        },
        handler=_list_folder,
    )
    server.register_tool(
        name="search_files",
        description="Search Drive/SharePoint files by filename, title, or content substring.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query substring (empty lists all files)"},
                "drive": {"type": "string", "description": "Optional shared drive name or drive_id"},
                "folder": {"type": "string", "description": "Optional relative folder path prefix"},
                "mime_type": {"type": "string", "description": "Optional MIME type filter"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["query"],
        },
        handler=_search_files,
    )
    server.register_tool(
        name="get_file_metadata",
        description=(
            "Fetch file metadata (file_id, path, title, drive, mime_type, owner, approval_status, modified_time)."
        ),
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_get_file_metadata,
    )
    server.register_tool(
        name="get_permissions",
        description="Fetch sharing permissions (scope, editors, viewers, external_sharing) for a file.",
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_get_permissions,
    )
    server.register_tool(
        name="read_file",
        description=(
            "Read extracted text content of a Drive file (Markdown, text, PDF, DOCX, PPTX, XLSX, DOC) "
            "by file_id or relative path (supports optional line range)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "file_id_or_path": {"type": "string"},
                "line_start": {"type": "integer", "minimum": 1},
                "line_limit": {"type": "integer", "minimum": 1},
            },
            "required": ["file_id_or_path"],
        },
        handler=_read_file,
    )
    server.register_tool(
        name="list_revisions",
        description="List revision history entries for a Drive file.",
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_list_revisions,
    )
    server.register_tool(
        name="get_revision",
        description="Read metadata and content for a specific revision_id (optionally scoped by file_id_or_path).",
        input_schema={
            "type": "object",
            "properties": {
                "revision_id": {"type": "string"},
                "file_id_or_path": {"type": "string"},
            },
            "required": ["revision_id"],
        },
        handler=_get_revision,
    )
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sandboxed generic Drive / SharePoint stdio MCP server")
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--metadata", type=Path, default=None)
    parser.add_argument("--audit-log", type=Path)
    args = parser.parse_args()
    server = build_server(args.corpus, metadata_path=args.metadata, audit_log=args.audit_log)
    server.serve_stdio()


if __name__ == "__main__":
    main()
