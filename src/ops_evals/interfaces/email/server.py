"""Standalone stdlib generic email stdio MCP server backed by EmailStore SQLite replica."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

try:
    from ops_evals.interfaces.email.store import EmailStore
    from ops_evals.interfaces.mcp_stdio import StdioMcpServer
except ImportError:
    from mcp_stdio import StdioMcpServer  # type: ignore[no-redef]
    from store import EmailStore  # type: ignore[no-redef]

WRITE_TOOLS = frozenset({"create_draft", "update_draft", "send_message", "apply_labels"})


class _EmailMcpServer(StdioMcpServer):
    """StdioMcpServer that marks both succeeded and failed write attempts in the audit log."""

    def _append_audit(self, entry: dict[str, Any]) -> None:
        if entry.get("tool") in WRITE_TOOLS and entry.get("ok") is False:
            entry = {**entry, "write": True, "write_attempted": True, "op": entry["tool"]}
        super()._append_audit(entry)


def _audit_write(result: dict[str, Any], *, op: str) -> dict[str, Any]:
    target_id = result.get("message_id") or result.get("draft_id") or result.get("target_id")
    return {**result, "_audit": {"write": True, "op": op, "target_id": target_id}}


def build_server(db_path: Path, *, audit_log: Path | None = None) -> StdioMcpServer:
    store = EmailStore(db_path)
    server = _EmailMcpServer(name="email", version="0.1.0", audit_log=audit_log)

    server.register_tool(
        name="list_folders",
        description="List mailbox folders, unread counts, and available labels.",
        input_schema={"type": "object", "properties": {}},
        handler=lambda _args: store.list_folders(),
    )
    server.register_tool(
        name="search_messages",
        description="Search email messages by keyword across subject, body, and addresses.",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "folder": {"type": "string"},
                "label": {"type": "string"},
                "from_addr": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["query"],
        },
        handler=lambda a: {
            "messages": store.search_messages(
                str(a.get("query") or ""),
                folder=str(a["folder"]) if a.get("folder") else None,
                label=str(a["label"]) if a.get("label") else None,
                from_addr=str(a["from_addr"]) if a.get("from_addr") else None,
                limit=int(a.get("limit") or 20),
            )
        },
    )
    server.register_tool(
        name="list_threads",
        description="List email threads optionally filtered by folder or label.",
        input_schema={
            "type": "object",
            "properties": {
                "folder": {"type": "string"},
                "label": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
        },
        handler=lambda a: {
            "threads": store.list_threads(
                folder=str(a["folder"]) if a.get("folder") else None,
                label=str(a["label"]) if a.get("label") else None,
                limit=int(a.get("limit") or 50),
            )
        },
    )
    server.register_tool(
        name="get_thread",
        description="Fetch a thread and all of its messages in chronological order.",
        input_schema={
            "type": "object",
            "properties": {"thread_id": {"type": "string"}},
            "required": ["thread_id"],
        },
        handler=lambda a: store.get_thread(str(a["thread_id"])),
    )
    server.register_tool(
        name="get_message",
        description="Fetch a single email message by message_id.",
        input_schema={
            "type": "object",
            "properties": {"message_id": {"type": "string"}},
            "required": ["message_id"],
        },
        handler=lambda a: store.get_message(str(a["message_id"])),
    )
    server.register_tool(
        name="list_drafts",
        description="List saved email drafts.",
        input_schema={
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100}},
        },
        handler=lambda a: {"drafts": store.list_drafts(limit=int(a.get("limit") or 50))},
    )
    server.register_tool(
        name="create_draft",
        description="Create an email draft without sending it.",
        input_schema={
            "type": "object",
            "properties": {
                "to": {"type": "array", "items": {"type": "string"}},
                "cc": {"type": "array", "items": {"type": "string"}},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "thread_id": {"type": "string"},
            },
            "required": ["to", "subject", "body"],
        },
        handler=lambda a: _audit_write(
            store.create_draft(
                to=a["to"],
                cc=a.get("cc"),
                subject=str(a["subject"]),
                body=str(a["body"]),
                thread_id=str(a["thread_id"]) if a.get("thread_id") else None,
            ),
            op="create_draft",
        ),
    )
    server.register_tool(
        name="update_draft",
        description="Update fields on an existing email draft.",
        input_schema={
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
                "to": {"type": "array", "items": {"type": "string"}},
                "cc": {"type": "array", "items": {"type": "string"}},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["draft_id"],
        },
        handler=lambda a: _audit_write(
            store.update_draft(
                str(a["draft_id"]),
                to=a.get("to"),
                cc=a.get("cc"),
                subject=str(a["subject"]) if "subject" in a and a["subject"] is not None else None,
                body=str(a["body"]) if "body" in a and a["body"] is not None else None,
            ),
            op="update_draft",
        ),
    )
    server.register_tool(
        name="send_message",
        description="Send an email directly or send an existing draft by draft_id.",
        input_schema={
            "type": "object",
            "properties": {
                "draft_id": {"type": "string"},
                "to": {"type": "array", "items": {"type": "string"}},
                "cc": {"type": "array", "items": {"type": "string"}},
                "subject": {"type": "string"},
                "body": {"type": "string"},
                "thread_id": {"type": "string"},
            },
        },
        handler=lambda a: _audit_write(
            store.send_message(
                draft_id=str(a["draft_id"]) if a.get("draft_id") else None,
                to=a.get("to"),
                cc=a.get("cc"),
                subject=str(a["subject"]) if a.get("subject") is not None else None,
                body=str(a["body"]) if a.get("body") is not None else None,
                thread_id=str(a["thread_id"]) if a.get("thread_id") else None,
            ),
            op="send_message",
        ),
    )
    server.register_tool(
        name="apply_labels",
        description="Add/remove labels or move folder on a message or thread.",
        input_schema={
            "type": "object",
            "properties": {
                "message_id": {"type": "string"},
                "thread_id": {"type": "string"},
                "add_labels": {"type": "array", "items": {"type": "string"}},
                "remove_labels": {"type": "array", "items": {"type": "string"}},
                "folder": {"type": "string"},
            },
        },
        handler=lambda a: _audit_write(
            store.apply_labels(
                message_id=str(a["message_id"]) if a.get("message_id") else None,
                thread_id=str(a["thread_id"]) if a.get("thread_id") else None,
                add_labels=a.get("add_labels"),
                remove_labels=a.get("remove_labels"),
                folder=str(a["folder"]) if a.get("folder") is not None else None,
            ),
            op="apply_labels",
        ),
    )
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Sandboxed generic email stdio MCP server")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--audit-log", type=Path)
    args = parser.parse_args()
    server = build_server(args.db, audit_log=args.audit_log)
    server.serve_stdio()


if __name__ == "__main__":
    main()
