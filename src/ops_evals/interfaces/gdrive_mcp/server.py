"""Standalone stdlib Google Drive / Docs stdio MCP server backed by a frozen corpus directory."""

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
    from ops_evals.interfaces.mcp_stdio import StdioMcpServer
except ImportError:
    from mcp_stdio import StdioMcpServer  # type: ignore[no-redef]


def _file_id(rel_path: str) -> str:
    return "gd_" + hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:16]


def _mime_type(rel_path: str) -> str:
    lower = rel_path.lower()
    if lower.endswith(".md"):
        return "application/vnd.google-apps.document"
    guessed, _ = mimetypes.guess_type(rel_path)
    return guessed or "text/plain"


def _scan_corpus(corpus_root: Path) -> tuple[dict[str, Path], dict[str, str]]:
    """Return (rel_path -> abs_path, file_id -> rel_path) skipping symlinks and hidden entries."""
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
                    if rel == "sources.json":
                        continue
                    by_path[rel] = Path(entry.path)
                    by_id[_file_id(rel)] = rel

    if corpus_root.is_dir():
        walk(corpus_root)
    return by_path, by_id


def _load_sources_metadata(corpus_root: Path) -> dict[str, dict[str, Any]]:
    meta_file = corpus_root / "sources.json"
    if not meta_file.is_file():
        return {}
    try:
        raw = json.loads(meta_file.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def build_server(corpus_root: Path, *, audit_log: Path | None = None) -> StdioMcpServer:
    corpus_root = Path(corpus_root).resolve()
    by_path, by_id = _scan_corpus(corpus_root)
    extra_meta = _load_sources_metadata(corpus_root)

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

    def _meta(rel: str) -> dict[str, Any]:
        target = by_path[rel]
        st = target.stat()
        override = extra_meta.get(rel) if isinstance(extra_meta.get(rel), dict) else {}
        return {
            "file_id": _file_id(rel),
            "path": rel,
            "title": override.get("title") or Path(rel).stem.replace("-", " ").title(),
            "mime_type": override.get("mime_type") or _mime_type(rel),
            "owner": override.get("owner") or "workspace-owner",
            "modified_time": override.get("modified_time")
            or dt.datetime.fromtimestamp(st.st_mtime, tz=dt.UTC).isoformat(),
            "size_bytes": st.st_size,
        }

    def _search_files(args: dict[str, Any]) -> dict[str, Any]:
        query = str(args.get("query") or "").strip().casefold()
        folder = str(args.get("folder") or "").strip().strip("/")
        limit = int(args.get("limit") or 20)
        if limit < 1:
            limit = 1
        matches: list[dict[str, Any]] = []
        for rel, target in by_path.items():
            if folder and not rel.startswith(folder + "/"):
                continue
            text = target.read_text(encoding="utf-8", errors="replace")
            score = 0
            if not query:
                score = 1
            else:
                if query in rel.casefold():
                    score += 3
                if query in text.casefold():
                    score += 1
            if score > 0:
                snippet = ""
                if query:
                    pos = text.casefold().find(query)
                    if pos >= 0:
                        start = max(0, pos - 60)
                        snippet = text[start : pos + len(query) + 100].replace("\n", " ").strip()
                matches.append({**_meta(rel), "score": score, "snippet": snippet})
        matches.sort(key=lambda item: (-item["score"], item["path"]))
        return {"files": [{k: v for k, v in m.items() if k != "score"} for m in matches[:limit]]}

    def _list_folder(args: dict[str, Any]) -> dict[str, Any]:
        folder = str(args.get("folder") or "").strip().strip("/")
        if ".." in folder.split("/"):
            raise ValueError("invalid folder path")
        prefix = (folder + "/") if folder else ""
        files = []
        subfolders: set[str] = set()
        for rel in by_path:
            if not rel.startswith(prefix):
                continue
            remainder = rel[len(prefix) :]
            if "/" in remainder:
                subfolders.add(prefix + remainder.split("/", 1)[0])
            else:
                files.append(_meta(rel))
        return {"folder": folder, "subfolders": sorted(subfolders), "files": files}

    def _get_file_metadata(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        return _meta(rel)

    def _read_file_content(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        content = by_path[rel].read_text(encoding="utf-8", errors="replace")
        return {**_meta(rel), "content": content}

    def _get_document(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        body = by_path[rel].read_text(encoding="utf-8", errors="replace")
        meta = _meta(rel)
        return {"file_id": meta["file_id"], "path": rel, "title": meta["title"], "body": body}

    def _list_file_revisions(args: dict[str, Any]) -> dict[str, Any]:
        rel = _resolve_ref(str(args.get("file_id_or_path") or ""))
        meta = _meta(rel)
        rev_hash = hashlib.sha256(by_path[rel].read_bytes()).hexdigest()[:12]
        return {
            "file_id": meta["file_id"],
            "path": rel,
            "revisions": [
                {
                    "revision_id": f"rev_{rev_hash}",
                    "modified_time": meta["modified_time"],
                    "owner": meta["owner"],
                    "size_bytes": meta["size_bytes"],
                }
            ],
        }

    server = StdioMcpServer(name="gdrive", version="0.1.0", audit_log=audit_log)
    server.register_tool(
        name="search_files",
        description="Search Google Drive files by filename or content substring.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query substring (empty lists all files)"},
                "folder": {"type": "string", "description": "Optional relative folder path prefix"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["query"],
        },
        handler=_search_files,
    )
    server.register_tool(
        name="list_folder",
        description="List files and immediate subfolders inside a Google Drive folder.",
        input_schema={
            "type": "object",
            "properties": {"folder": {"type": "string", "description": "Relative folder path (empty for root)"}},
        },
        handler=_list_folder,
    )
    server.register_tool(
        name="get_file_metadata",
        description="Fetch Google Drive metadata (file_id, path, title, mime_type, owner, modified_time) for a file.",
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_get_file_metadata,
    )
    server.register_tool(
        name="read_file_content",
        description="Read full UTF-8 content of a Google Drive file by file_id or relative path.",
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_read_file_content,
    )
    server.register_tool(
        name="get_document",
        description="Read a Google Doc's structured title and body text by file_id or relative path.",
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_get_document,
    )
    server.register_tool(
        name="list_file_revisions",
        description="List recorded revision metadata for a Google Drive file.",
        input_schema={
            "type": "object",
            "properties": {"file_id_or_path": {"type": "string"}},
            "required": ["file_id_or_path"],
        },
        handler=_list_file_revisions,
    )
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sandboxed Google Drive stdio MCP server")
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--audit-log", type=Path)
    args = parser.parse_args()
    server = build_server(args.corpus, audit_log=args.audit_log)
    server.serve_stdio()


if __name__ == "__main__":
    main()
