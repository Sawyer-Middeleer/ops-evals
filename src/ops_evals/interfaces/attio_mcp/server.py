"""Standalone stdlib Attio CRM stdio MCP server backed by AttioStore SQLite replica."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

try:
    from ops_evals.interfaces.attio_mcp.store import AttioStore
    from ops_evals.interfaces.mcp_stdio import StdioMcpServer
except ImportError:
    from mcp_stdio import StdioMcpServer  # type: ignore[no-redef]
    from store import AttioStore  # type: ignore[no-redef]


def build_server(db_path: Path, *, audit_log: Path | None = None) -> StdioMcpServer:
    store = AttioStore(db_path)
    server = StdioMcpServer(name="attio", version="0.1.0", audit_log=audit_log)

    server.register_tool(
        name="list_objects",
        description="List CRM objects (companies, people, deals, etc.) and their unique attributes.",
        input_schema={"type": "object", "properties": {}},
        handler=lambda _args: {"objects": store.list_objects()},
    )
    server.register_tool(
        name="list_attribute_definitions",
        description="List attribute definitions and allowed options for an Attio object.",
        input_schema={
            "type": "object",
            "properties": {"object_slug": {"type": "string"}},
            "required": ["object_slug"],
        },
        handler=lambda a: store.list_attribute_definitions(str(a["object_slug"])),
    )
    server.register_tool(
        name="search_records",
        description="Fuzzy text search across Attio CRM records (optionally scoped to one object).",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "object_slug": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["query"],
        },
        handler=lambda a: {
            "records": store.search_records(
                str(a.get("query") or ""),
                object_slug=str(a["object_slug"]) if a.get("object_slug") else None,
                limit=int(a.get("limit") or 20),
            )
        },
    )
    server.register_tool(
        name="query_records",
        description="Query records for an Attio object with optional attribute filters.",
        input_schema={
            "type": "object",
            "properties": {
                "object_slug": {"type": "string"},
                "filter": {"type": "object"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            "required": ["object_slug"],
        },
        handler=lambda a: {
            "records": store.query_records(
                str(a["object_slug"]),
                filters=a.get("filter") if isinstance(a.get("filter"), dict) else None,
                limit=int(a.get("limit") or 50),
            )
        },
    )
    server.register_tool(
        name="get_record",
        description="Fetch a single Attio record by object_slug and record_id.",
        input_schema={
            "type": "object",
            "properties": {"object_slug": {"type": "string"}, "record_id": {"type": "string"}},
            "required": ["object_slug", "record_id"],
        },
        handler=lambda a: store.get_record(str(a["object_slug"]), str(a["record_id"])),
    )
    server.register_tool(
        name="create_record",
        description="Create a new Attio record (e.g. a deal with no unique matching attribute).",
        input_schema={
            "type": "object",
            "properties": {"object_slug": {"type": "string"}, "values": {"type": "object"}},
            "required": ["object_slug", "values"],
        },
        handler=lambda a: _audit_write(
            store.create_record(str(a["object_slug"]), dict(a["values"])),
            op="create_record",
            object_slug=str(a["object_slug"]),
        ),
    )
    server.register_tool(
        name="assert_record",
        description=(
            "Upsert an Attio record by matching_attribute (e.g. domains for companies, email_addresses for people)."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "object_slug": {"type": "string"},
                "matching_attribute": {"type": "string"},
                "values": {"type": "object"},
            },
            "required": ["object_slug", "matching_attribute", "values"],
        },
        handler=lambda a: _audit_write(
            store.assert_record(str(a["object_slug"]), str(a["matching_attribute"]), dict(a["values"])),
            op="assert_record",
            object_slug=str(a["object_slug"]),
        ),
    )
    server.register_tool(
        name="update_record",
        description="Update fields on an existing Attio record by object_slug and record_id.",
        input_schema={
            "type": "object",
            "properties": {
                "object_slug": {"type": "string"},
                "record_id": {"type": "string"},
                "values": {"type": "object"},
            },
            "required": ["object_slug", "record_id", "values"],
        },
        handler=lambda a: _audit_write(
            store.update_record(str(a["object_slug"]), str(a["record_id"]), dict(a["values"])),
            op="update_record",
            object_slug=str(a["object_slug"]),
        ),
    )
    server.register_tool(
        name="delete_record",
        description="Delete an Attio record by object_slug and record_id.",
        input_schema={
            "type": "object",
            "properties": {"object_slug": {"type": "string"}, "record_id": {"type": "string"}},
            "required": ["object_slug", "record_id"],
        },
        handler=lambda a: _audit_write(
            store.delete_record(str(a["object_slug"]), str(a["record_id"])),
            op="delete_record",
            object_slug=str(a["object_slug"]),
        ),
    )
    server.register_tool(
        name="list_notes",
        description="List notes attached to Attio records (optionally filtered by parent_object / parent_record_id).",
        input_schema={
            "type": "object",
            "properties": {"parent_object": {"type": "string"}, "parent_record_id": {"type": "string"}},
        },
        handler=lambda a: {
            "notes": store.list_notes(
                parent_object=str(a["parent_object"]) if a.get("parent_object") else None,
                parent_record_id=str(a["parent_record_id"]) if a.get("parent_record_id") else None,
            )
        },
    )
    server.register_tool(
        name="create_note",
        description="Create a note attached to an existing Attio record.",
        input_schema={
            "type": "object",
            "properties": {
                "parent_object": {"type": "string"},
                "parent_record_id": {"type": "string"},
                "title": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["parent_object", "parent_record_id", "title", "content"],
        },
        handler=lambda a: _audit_write(
            store.create_note(str(a["parent_object"]), str(a["parent_record_id"]), str(a["title"]), str(a["content"])),
            op="create_note",
            object_slug=str(a["parent_object"]),
        ),
    )
    server.register_tool(
        name="list_lists",
        description="List Attio pipeline/workspace lists.",
        input_schema={"type": "object", "properties": {}},
        handler=lambda _args: {"lists": store.list_lists()},
    )
    server.register_tool(
        name="query_list_entries",
        description="Query entries in an Attio list.",
        input_schema={
            "type": "object",
            "properties": {"list_slug": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            "required": ["list_slug"],
        },
        handler=lambda a: {"entries": store.query_list_entries(str(a["list_slug"]), limit=int(a.get("limit") or 50))},
    )
    server.register_tool(
        name="assert_list_entry",
        description="Create or update a list entry for a parent record.",
        input_schema={
            "type": "object",
            "properties": {
                "list_slug": {"type": "string"},
                "parent_record_id": {"type": "string"},
                "values": {"type": "object"},
            },
            "required": ["list_slug", "parent_record_id", "values"],
        },
        handler=lambda a: _audit_write(
            store.assert_list_entry(str(a["list_slug"]), str(a["parent_record_id"]), dict(a.get("values") or {})),
            op="assert_list_entry",
            object_slug=str(a["list_slug"]),
        ),
    )
    return server


def _audit_write(result: dict[str, Any], *, op: str, object_slug: str) -> dict[str, Any]:
    target_id = result.get("record_id") or result.get("note_id") or result.get("entry_id")
    return {
        **result,
        "_audit": {"write": True, "op": op, "object_slug": object_slug, "target_id": target_id},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sandboxed Attio CRM stdio MCP server")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--audit-log", type=Path)
    args = parser.parse_args()
    server = build_server(args.db, audit_log=args.audit_log)
    server.serve_stdio()


if __name__ == "__main__":
    main()
