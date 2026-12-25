"""Standalone stdlib JSON-RPC 2.0 stdio MCP server runtime (newline-delimited framing).

Designed to run inside minimal Harbor containers using Python 3.12 stdlib only,
and to be directly testable over host subprocess.Popen pipes.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

TOOL_NAME_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")


def positive_int(value: Any, name: str, default: int, *, maximum: int | None = None) -> int:
    """Validate an optional positive integer argument (rejecting bools, zero, and negative values)."""
    if value is None:
        return default
    if type(value) is not int or value < 1 or (maximum is not None and value > maximum):
        bound = f"in 1..{maximum}" if maximum is not None else ">= 1"
        raise ValueError(f"{name} must be an integer {bound}")
    return value


class StdioMcpServer:
    """Minimal newline-delimited JSON-RPC 2.0 stdio MCP server with append-only JSONL audit logging."""

    def __init__(
        self,
        *,
        name: str,
        version: str = "0.1.0",
        audit_log: Path | None = None,
        write_tools: Iterable[str] = (),
    ) -> None:
        self.name = name
        self.version = version
        self.audit_log = Path(audit_log) if audit_log is not None else None
        self.write_tools = frozenset(write_tools)
        self._tools: dict[str, tuple[dict[str, Any], Callable[[dict[str, Any]], Any]]] = {}

    def register_tool(
        self,
        *,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        handler: Callable[[dict[str, Any]], Any],
    ) -> None:
        if not TOOL_NAME_PATTERN.fullmatch(name):
            raise ValueError(f"MCP tool name must match ^[a-z0-9_]{{1,64}}$: {name!r}")
        spec = {"name": name, "description": description, "inputSchema": input_schema}
        self._tools[name] = (spec, handler)

    def _append_audit(self, entry: dict[str, Any]) -> None:
        if self.audit_log is None:
            return
        self.audit_log.parent.mkdir(parents=True, exist_ok=True)
        record = {"ts": dt.datetime.now(dt.UTC).isoformat(), **entry}
        with self.audit_log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            stream.flush()

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        """Process one decoded JSON-RPC message; return None for notifications."""
        if not isinstance(msg, dict):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        msg_id = msg.get("id")
        method = msg.get("method")
        if msg_id is None:
            # JSON-RPC notifications (e.g. notifications/initialized) must never receive a reply.
            return None
        if not isinstance(method, str):
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32600, "message": "Missing method"}}

        raw_params = msg.get("params")
        if raw_params is None:
            params: dict[str, Any] = {}
        elif isinstance(raw_params, dict):
            params = raw_params
        else:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "params must be object"}}
        if method == "initialize":
            req_proto = params.get("protocolVersion")
            proto = req_proto if isinstance(req_proto, str) and req_proto else SUPPORTED_PROTOCOLS[0]
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": proto,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.name, "version": self.version},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
        if method == "tools/list":
            tools = [spec for spec, _ in self._tools.values()]
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": tools}}
        if method == "tools/call":
            if not isinstance(params.get("name"), str):
                return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": "Missing tool name"}}
            tool_name = params["name"]
            raw_arguments = params.get("arguments")
            if raw_arguments is None:
                arguments: dict[str, Any] = {}
            elif isinstance(raw_arguments, dict):
                arguments = raw_arguments
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": "arguments must be object"},
                }
            if tool_name not in self._tools:
                self._append_audit({"tool": tool_name, "arguments": arguments, "ok": False, "error": "unknown_tool"})
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
                }
            _, handler = self._tools[tool_name]
            try:
                output = handler(arguments)
                audit_extra: dict[str, Any] = {}
                payload_out = output
                if isinstance(output, dict) and "_audit" in output:
                    if isinstance(output.get("_audit"), dict):
                        audit_extra = output["_audit"]
                    payload_out = {k: v for k, v in output.items() if k != "_audit"}
                text = (
                    payload_out
                    if isinstance(payload_out, str)
                    else json.dumps(payload_out, ensure_ascii=False, sort_keys=True)
                )
                self._append_audit({"tool": tool_name, "arguments": arguments, "ok": True, **audit_extra})
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {"content": [{"type": "text", "text": text}], "isError": False},
                }
            except Exception as exc:
                failure_entry: dict[str, Any] = {
                    "tool": tool_name,
                    "arguments": arguments,
                    "ok": False,
                    "error": str(exc),
                }
                if tool_name in self.write_tools:
                    failure_entry.update({"write": True, "write_attempted": True, "op": tool_name})
                self._append_audit(failure_entry)
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                        "isError": True,
                    },
                }

        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    def serve_stdio(self, stdin=None, stdout=None) -> None:
        """Read newline-delimited JSON-RPC messages from stdin and write replies to stdout."""
        in_stream = stdin if stdin is not None else sys.stdin
        out_stream = stdout if stdout is not None else sys.stdout
        for raw_line in in_stream:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
                out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out_stream.flush()
                continue
            reply = self.handle_message(msg)
            if reply is not None:
                out_stream.write(json.dumps(reply, ensure_ascii=False) + "\n")
                out_stream.flush()
