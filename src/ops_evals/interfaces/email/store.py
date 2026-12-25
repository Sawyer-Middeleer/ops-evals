"""Standalone stdlib SQLite replica engine for sandboxed generic email workspaces."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

_SECRET_MARKERS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL", "PRIVATE_KEY", "AUTH_HEADER")
DEFAULT_FOLDERS = ("inbox", "sent", "drafts", "archive")


def _reject_secrets(value: Any, path: str = "snapshot") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            upper = str(key).upper()
            if any(marker in upper for marker in _SECRET_MARKERS):
                raise ValueError(f"Email snapshot must not embed secret-bearing key {key!r} at {path}")
            _reject_secrets(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _reject_secrets(item, f"{path}[{idx}]")


def _norm_addr_list(value: Any, *, field: str = "addresses") -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        return [stripped] if stripped else []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{field} entries must be nonempty strings")
            out.append(item.strip())
        return out
    raise ValueError(f"{field} must be a string or list of strings")


def _norm_labels(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("labels must be a list of strings")
    seen: list[str] = []
    for item in value:
        label = str(item).strip()
        if label and label not in seen:
            seen.append(label)
    return seen


def normalize_email_snapshot(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate an email mailbox snapshot into canonical schema v1."""
    if not isinstance(raw, dict):
        raise ValueError("Email snapshot must be a JSON object")
    _reject_secrets(raw)

    raw_mailbox = raw.get("mailbox") if isinstance(raw.get("mailbox"), dict) else {}
    mailbox = {
        "address": str(raw_mailbox.get("address") or "ops@company.example"),
        "display_name": str(raw_mailbox.get("display_name") or "Operations Mailbox"),
        "folders": list(raw_mailbox.get("folders") or DEFAULT_FOLDERS),
    }

    raw_threads = raw.get("threads")
    raw_messages = raw.get("messages")
    raw_drafts = raw.get("drafts")
    if raw_threads is not None and not isinstance(raw_threads, list):
        raise ValueError("Email snapshot 'threads' must be a list")
    if raw_messages is not None and not isinstance(raw_messages, list):
        raise ValueError("Email snapshot 'messages' must be a list")
    if raw_drafts is not None and not isinstance(raw_drafts, list):
        raise ValueError("Email snapshot 'drafts' must be a list")

    threads: list[dict[str, Any]] = []
    thread_ids: set[str] = set()
    for item in raw_threads or []:
        if not isinstance(item, dict) or not isinstance(item.get("thread_id"), str) or not item["thread_id"].strip():
            raise ValueError("Each thread requires a nonempty thread_id")
        tid = item["thread_id"].strip()
        if tid in thread_ids:
            raise ValueError(f"duplicate thread_id: {tid!r}")
        thread_ids.add(tid)
        threads.append(
            {
                "thread_id": tid,
                "subject": str(item.get("subject") or ""),
                "participants": _norm_addr_list(item.get("participants"), field="participants"),
                "labels": _norm_labels(item.get("labels")),
                "folder": str(item.get("folder") or "inbox"),
                "updated_at": str(item.get("updated_at") or "2026-01-01T00:00:00Z"),
            }
        )

    messages: list[dict[str, Any]] = []
    msg_ids: set[str] = set()
    for item in raw_messages or []:
        if not isinstance(item, dict) or not isinstance(item.get("message_id"), str) or not item["message_id"].strip():
            raise ValueError("Each message requires a nonempty message_id")
        mid = item["message_id"].strip()
        if mid in msg_ids:
            raise ValueError(f"duplicate message_id: {mid!r}")
        msg_ids.add(mid)
        tid = str(item.get("thread_id") or "").strip()
        if not tid:
            raise ValueError(f"message {mid!r} missing thread_id")
        from_addr = str(item.get("from") or "").strip()
        if not from_addr:
            raise ValueError(f"message {mid!r} missing 'from'")
        to_addrs = _norm_addr_list(item.get("to"), field="to")
        if raw_threads is not None and tid not in thread_ids:
            raise ValueError(f"message {mid!r} references missing thread_id {tid!r}")
        if tid not in thread_ids:
            thread_ids.add(tid)
            threads.append(
                {
                    "thread_id": tid,
                    "subject": str(item.get("subject") or ""),
                    "participants": list(dict.fromkeys([from_addr, *to_addrs])),
                    "labels": _norm_labels(item.get("labels") or [item.get("folder") or "inbox"]),
                    "folder": str(item.get("folder") or "inbox"),
                    "updated_at": str(item.get("sent_at") or "2026-01-01T00:00:00Z"),
                }
            )
        messages.append(
            {
                "message_id": mid,
                "thread_id": tid,
                "folder": str(item.get("folder") or "inbox"),
                "from": from_addr,
                "to": to_addrs,
                "cc": _norm_addr_list(item.get("cc"), field="cc"),
                "subject": str(item.get("subject") or ""),
                "body": str(item.get("body") or ""),
                "sent_at": str(item.get("sent_at") or "2026-01-01T00:00:00Z"),
                "labels": _norm_labels(item.get("labels")),
                "is_read": bool(item.get("is_read", False)),
            }
        )

    drafts: list[dict[str, Any]] = []
    draft_ids: set[str] = set()
    for item in raw_drafts or []:
        if not isinstance(item, dict) or not isinstance(item.get("draft_id"), str) or not item["draft_id"].strip():
            raise ValueError("Each draft requires a nonempty draft_id")
        did = item["draft_id"].strip()
        if did in draft_ids:
            raise ValueError(f"duplicate draft_id: {did!r}")
        draft_ids.add(did)
        tid = item.get("thread_id")
        if tid is not None:
            tid = str(tid).strip() or None
            if tid is not None and tid not in thread_ids:
                raise ValueError(f"draft {did!r} references missing thread_id {tid!r}")
        drafts.append(
            {
                "draft_id": did,
                "thread_id": tid,
                "to": _norm_addr_list(item.get("to"), field="to"),
                "cc": _norm_addr_list(item.get("cc"), field="cc"),
                "subject": str(item.get("subject") or ""),
                "body": str(item.get("body") or ""),
                "updated_at": str(item.get("updated_at") or "2026-01-01T00:00:00Z"),
            }
        )

    return {
        "schema_version": 1,
        "mailbox": mailbox,
        "threads": threads,
        "messages": messages,
        "drafts": drafts,
    }


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA synchronous=FULL;")
    return conn


def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS threads (
            thread_id TEXT PRIMARY KEY,
            subject TEXT NOT NULL,
            participants_json TEXT NOT NULL,
            labels_json TEXT NOT NULL,
            folder TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            message_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            folder TEXT NOT NULL,
            from_addr TEXT NOT NULL,
            to_json TEXT NOT NULL,
            cc_json TEXT NOT NULL,
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            sent_at TEXT NOT NULL,
            labels_json TEXT NOT NULL,
            is_read INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS drafts (
            draft_id TEXT PRIMARY KEY,
            thread_id TEXT,
            to_json TEXT NOT NULL,
            cc_json TEXT NOT NULL,
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )


def init_db(snapshot_path: Path, db_path: Path) -> None:
    """Seed a fresh SQLite replica from a canonical email snapshot.json."""
    raw = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
    snapshot = normalize_email_snapshot(raw)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.parent / f".{db_path.name}.tmp.{os.getpid()}"
    if tmp_path.exists():
        tmp_path.unlink()
    conn = _connect(tmp_path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE;")
        _ensure_tables(conn)
        conn.execute(
            "INSERT INTO meta(key, value_json) VALUES (?, ?)",
            ("schema_version", json.dumps(snapshot["schema_version"])),
        )
        conn.execute(
            "INSERT INTO meta(key, value_json) VALUES (?, ?)",
            ("mailbox", json.dumps(snapshot["mailbox"], sort_keys=True)),
        )
        conn.execute("INSERT INTO meta(key, value_json) VALUES (?, ?)", ("seq", json.dumps(0)))
        for thr in snapshot["threads"]:
            conn.execute(
                "INSERT INTO threads(thread_id, subject, participants_json, labels_json, folder, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    thr["thread_id"],
                    thr["subject"],
                    json.dumps(thr["participants"]),
                    json.dumps(thr["labels"]),
                    thr["folder"],
                    thr["updated_at"],
                ),
            )
        for msg in snapshot["messages"]:
            conn.execute(
                "INSERT INTO messages(message_id, thread_id, folder, from_addr, to_json, cc_json, "
                "subject, body, sent_at, labels_json, is_read) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    msg["message_id"],
                    msg["thread_id"],
                    msg["folder"],
                    msg["from"],
                    json.dumps(msg["to"]),
                    json.dumps(msg["cc"]),
                    msg["subject"],
                    msg["body"],
                    msg["sent_at"],
                    json.dumps(msg["labels"]),
                    1 if msg["is_read"] else 0,
                ),
            )
        for drf in snapshot["drafts"]:
            conn.execute(
                "INSERT INTO drafts(draft_id, thread_id, to_json, cc_json, subject, body, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    drf["draft_id"],
                    drf["thread_id"],
                    json.dumps(drf["to"]),
                    json.dumps(drf["cc"]),
                    drf["subject"],
                    drf["body"],
                    drf["updated_at"],
                ),
            )
        conn.commit()
    except Exception:
        conn.close()
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    conn.close()
    os.replace(tmp_path, db_path)


def export_state(db_path: Path) -> dict[str, Any]:
    """Export complete email SQLite replica state into canonical snapshot JSON shape."""
    conn = _connect(db_path)
    try:
        meta = {row[0]: json.loads(row[1]) for row in conn.execute("SELECT key, value_json FROM meta")}
        threads = [
            {
                "thread_id": r[0],
                "subject": r[1],
                "participants": json.loads(r[2]),
                "labels": json.loads(r[3]),
                "folder": r[4],
                "updated_at": r[5],
            }
            for r in conn.execute(
                "SELECT thread_id, subject, participants_json, labels_json, folder, updated_at "
                "FROM threads ORDER BY thread_id"
            )
        ]
        messages = [
            {
                "message_id": r[0],
                "thread_id": r[1],
                "folder": r[2],
                "from": r[3],
                "to": json.loads(r[4]),
                "cc": json.loads(r[5]),
                "subject": r[6],
                "body": r[7],
                "sent_at": r[8],
                "labels": json.loads(r[9]),
                "is_read": bool(r[10]),
            }
            for r in conn.execute(
                "SELECT message_id, thread_id, folder, from_addr, to_json, cc_json, subject, body, "
                "sent_at, labels_json, is_read FROM messages ORDER BY message_id"
            )
        ]
        drafts = [
            {
                "draft_id": r[0],
                "thread_id": r[1],
                "to": json.loads(r[2]),
                "cc": json.loads(r[3]),
                "subject": r[4],
                "body": r[5],
                "updated_at": r[6],
            }
            for r in conn.execute(
                "SELECT draft_id, thread_id, to_json, cc_json, subject, body, updated_at FROM drafts ORDER BY draft_id"
            )
        ]
        return {
            "schema_version": meta.get("schema_version", 1),
            "mailbox": meta.get("mailbox") or {},
            "threads": threads,
            "messages": messages,
            "drafts": drafts,
        }
    finally:
        conn.close()


class EmailStore:
    """Stateful generic email SQLite replica supporting read/write operations."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _next_id(self, conn: sqlite3.Connection, prefix: str) -> str:
        row = conn.execute("SELECT value_json FROM meta WHERE key = 'seq'").fetchone()
        seq = int(json.loads(row[0])) + 1 if row else 1
        conn.execute("INSERT OR REPLACE INTO meta(key, value_json) VALUES ('seq', ?)", (json.dumps(seq),))
        return f"{prefix}_{seq:04d}"

    def _mailbox(self, conn: sqlite3.Connection) -> dict[str, Any]:
        row = conn.execute("SELECT value_json FROM meta WHERE key = 'mailbox'").fetchone()
        return json.loads(row[0]) if row else {"address": "ops@company.example", "folders": list(DEFAULT_FOLDERS)}

    @staticmethod
    def _row_to_message(row: tuple[Any, ...]) -> dict[str, Any]:
        return {
            "message_id": row[0],
            "thread_id": row[1],
            "folder": row[2],
            "from": row[3],
            "to": json.loads(row[4]),
            "cc": json.loads(row[5]),
            "subject": row[6],
            "body": row[7],
            "sent_at": row[8],
            "labels": json.loads(row[9]),
            "is_read": bool(row[10]),
        }

    @staticmethod
    def _row_to_draft(row: tuple[Any, ...]) -> dict[str, Any]:
        return {
            "draft_id": row[0],
            "thread_id": row[1],
            "to": json.loads(row[2]),
            "cc": json.loads(row[3]),
            "subject": row[4],
            "body": row[5],
            "updated_at": row[6],
        }

    def list_folders(self) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            mailbox = self._mailbox(conn)
            folder_names: list[str] = list(mailbox.get("folders") or DEFAULT_FOLDERS)
            msg_counts: dict[str, int] = {}
            unread_counts: dict[str, int] = {}
            labels: set[str] = set()
            for folder, labels_json, is_read in conn.execute("SELECT folder, labels_json, is_read FROM messages"):
                if folder not in folder_names:
                    folder_names.append(folder)
                msg_counts[folder] = msg_counts.get(folder, 0) + 1
                if not is_read:
                    unread_counts[folder] = unread_counts.get(folder, 0) + 1
                labels.update(json.loads(labels_json))
            draft_count = conn.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]
            folders = [
                {
                    "name": name,
                    "message_count": draft_count if name == "drafts" else msg_counts.get(name, 0),
                    "unread_count": unread_counts.get(name, 0),
                }
                for name in folder_names
            ]
            return {"mailbox": mailbox, "folders": folders, "labels": sorted(labels)}
        finally:
            conn.close()

    def search_messages(
        self,
        query: str,
        *,
        folder: str | None = None,
        label: str | None = None,
        from_addr: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        needle = str(query or "").strip().casefold()
        conn = _connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT message_id, thread_id, folder, from_addr, to_json, cc_json, subject, body, "
                "sent_at, labels_json, is_read FROM messages ORDER BY sent_at DESC, message_id ASC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                msg = self._row_to_message(row)
                if folder and msg["folder"].casefold() != folder.strip().casefold():
                    continue
                if label and label.strip().casefold() not in {lbl.casefold() for lbl in msg["labels"]}:
                    continue
                if from_addr and from_addr.strip().casefold() not in msg["from"].casefold():
                    continue
                haystack = " ".join([msg["subject"], msg["body"], msg["from"], " ".join(msg["to"])]).casefold()
                if not needle or needle in haystack:
                    out.append(msg)
            return out[: max(1, int(limit))]
        finally:
            conn.close()

    def list_threads(
        self, *, folder: str | None = None, label: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT thread_id, subject, participants_json, labels_json, folder, updated_at "
                "FROM threads ORDER BY updated_at DESC, thread_id ASC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                tid, subject, part_json, lbl_json, thr_folder, updated_at = row
                labels = json.loads(lbl_json)
                if folder and thr_folder.casefold() != folder.strip().casefold():
                    continue
                if label and label.strip().casefold() not in {lbl.casefold() for lbl in labels}:
                    continue
                msg_count, latest_sent = conn.execute(
                    "SELECT COUNT(*), MAX(sent_at) FROM messages WHERE thread_id = ?", (tid,)
                ).fetchone()
                out.append(
                    {
                        "thread_id": tid,
                        "subject": subject,
                        "participants": json.loads(part_json),
                        "labels": labels,
                        "folder": thr_folder,
                        "updated_at": updated_at,
                        "message_count": msg_count,
                        "latest_sent_at": latest_sent,
                    }
                )
            return out[: max(1, int(limit))]
        finally:
            conn.close()

    def get_thread(self, thread_id: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT thread_id, subject, participants_json, labels_json, folder, updated_at "
                "FROM threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"thread {thread_id!r} not found")
            msg_rows = conn.execute(
                "SELECT message_id, thread_id, folder, from_addr, to_json, cc_json, subject, body, "
                "sent_at, labels_json, is_read FROM messages WHERE thread_id = ? ORDER BY sent_at ASC, message_id ASC",
                (thread_id,),
            ).fetchall()
            return {
                "thread": {
                    "thread_id": row[0],
                    "subject": row[1],
                    "participants": json.loads(row[2]),
                    "labels": json.loads(row[3]),
                    "folder": row[4],
                    "updated_at": row[5],
                },
                "messages": [self._row_to_message(m) for m in msg_rows],
            }
        finally:
            conn.close()

    def get_message(self, message_id: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT message_id, thread_id, folder, from_addr, to_json, cc_json, subject, body, "
                "sent_at, labels_json, is_read FROM messages WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"message {message_id!r} not found")
            return self._row_to_message(row)
        finally:
            conn.close()

    def list_drafts(self, *, limit: int = 50) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT draft_id, thread_id, to_json, cc_json, subject, body, updated_at "
                "FROM drafts ORDER BY updated_at DESC, draft_id ASC"
            ).fetchall()
            return [self._row_to_draft(row) for row in rows[: max(1, int(limit))]]
        finally:
            conn.close()

    def create_draft(
        self,
        *,
        to: list[str] | str,
        subject: str,
        body: str,
        cc: list[str] | str | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        to_list = _norm_addr_list(to, field="to")
        if not to_list:
            raise ValueError("draft requires at least one 'to' recipient")
        cc_list = _norm_addr_list(cc, field="cc")
        conn = _connect(self.db_path)
        try:
            if thread_id is not None:
                exists = conn.execute("SELECT 1 FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
                if exists is None:
                    raise ValueError(f"thread {thread_id!r} not found")
            draft_id = self._next_id(conn, "drf")
            now = dt.datetime.now(dt.UTC).isoformat()
            conn.execute(
                "INSERT INTO drafts(draft_id, thread_id, to_json, cc_json, subject, body, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (draft_id, thread_id, json.dumps(to_list), json.dumps(cc_list), str(subject), str(body), now),
            )
            conn.commit()
            return {
                "draft_id": draft_id,
                "thread_id": thread_id,
                "to": to_list,
                "cc": cc_list,
                "subject": str(subject),
                "body": str(body),
                "updated_at": now,
            }
        finally:
            conn.close()

    def update_draft(
        self,
        draft_id: str,
        *,
        to: list[str] | str | None = None,
        cc: list[str] | str | None = None,
        subject: str | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT draft_id, thread_id, to_json, cc_json, subject, body, updated_at "
                "FROM drafts WHERE draft_id = ?",
                (draft_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"draft {draft_id!r} not found")
            cur = self._row_to_draft(row)
            new_to = _norm_addr_list(to, field="to") if to is not None else cur["to"]
            if not new_to:
                raise ValueError("draft requires at least one 'to' recipient")
            new_cc = _norm_addr_list(cc, field="cc") if cc is not None else cur["cc"]
            new_subject = str(subject) if subject is not None else cur["subject"]
            new_body = str(body) if body is not None else cur["body"]
            now = dt.datetime.now(dt.UTC).isoformat()
            conn.execute(
                "UPDATE drafts SET to_json = ?, cc_json = ?, subject = ?, body = ?, updated_at = ? WHERE draft_id = ?",
                (json.dumps(new_to), json.dumps(new_cc), new_subject, new_body, now, draft_id),
            )
            conn.commit()
            return {
                "draft_id": draft_id,
                "thread_id": cur["thread_id"],
                "to": new_to,
                "cc": new_cc,
                "subject": new_subject,
                "body": new_body,
                "updated_at": now,
            }
        finally:
            conn.close()

    def send_message(
        self,
        *,
        draft_id: str | None = None,
        to: list[str] | str | None = None,
        cc: list[str] | str | None = None,
        subject: str | None = None,
        body: str | None = None,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            mailbox = self._mailbox(conn)
            from_addr = str(mailbox.get("address") or "ops@company.example")
            if draft_id is not None:
                row = conn.execute(
                    "SELECT draft_id, thread_id, to_json, cc_json, subject, body, updated_at "
                    "FROM drafts WHERE draft_id = ?",
                    (draft_id,),
                ).fetchone()
                if row is None:
                    raise ValueError(f"draft {draft_id!r} not found")
                drf = self._row_to_draft(row)
                to_list = _norm_addr_list(to, field="to") if to is not None else drf["to"]
                cc_list = _norm_addr_list(cc, field="cc") if cc is not None else drf["cc"]
                msg_subject = str(subject) if subject is not None else drf["subject"]
                msg_body = str(body) if body is not None else drf["body"]
                target_thread_id = thread_id if thread_id is not None else drf["thread_id"]
            else:
                to_list = _norm_addr_list(to, field="to")
                cc_list = _norm_addr_list(cc, field="cc")
                msg_subject = str(subject or "")
                msg_body = str(body or "")
                target_thread_id = thread_id

            if not to_list:
                raise ValueError("send_message requires at least one 'to' recipient")
            if not msg_subject.strip():
                raise ValueError("send_message requires a nonempty subject")

            now = dt.datetime.now(dt.UTC).isoformat()
            if target_thread_id is not None:
                thr_row = conn.execute(
                    "SELECT participants_json, labels_json, folder FROM threads WHERE thread_id = ?",
                    (target_thread_id,),
                ).fetchone()
                if thr_row is None:
                    raise ValueError(f"thread {target_thread_id!r} not found")
                participants = list(dict.fromkeys([*json.loads(thr_row[0]), from_addr, *to_list, *cc_list]))
                thr_labels = list(dict.fromkeys([*json.loads(thr_row[1]), "sent"]))
                conn.execute(
                    "UPDATE threads SET participants_json = ?, labels_json = ?, updated_at = ? WHERE thread_id = ?",
                    (json.dumps(participants), json.dumps(thr_labels), now, target_thread_id),
                )
            else:
                target_thread_id = self._next_id(conn, "thr")
                participants = list(dict.fromkeys([from_addr, *to_list, *cc_list]))
                conn.execute(
                    "INSERT INTO threads(thread_id, subject, participants_json, labels_json, folder, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (target_thread_id, msg_subject, json.dumps(participants), json.dumps(["sent"]), "sent", now),
                )

            message_id = self._next_id(conn, "msg")
            conn.execute(
                "INSERT INTO messages(message_id, thread_id, folder, from_addr, to_json, cc_json, "
                "subject, body, sent_at, labels_json, is_read) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    message_id,
                    target_thread_id,
                    "sent",
                    from_addr,
                    json.dumps(to_list),
                    json.dumps(cc_list),
                    msg_subject,
                    msg_body,
                    now,
                    json.dumps(["sent"]),
                    1,
                ),
            )
            if draft_id is not None:
                conn.execute("DELETE FROM drafts WHERE draft_id = ?", (draft_id,))
            conn.commit()
            return {
                "message_id": message_id,
                "thread_id": target_thread_id,
                "folder": "sent",
                "from": from_addr,
                "to": to_list,
                "cc": cc_list,
                "subject": msg_subject,
                "body": msg_body,
                "sent_at": now,
                "labels": ["sent"],
                "is_read": True,
            }
        finally:
            conn.close()

    def apply_labels(
        self,
        *,
        message_id: str | None = None,
        thread_id: str | None = None,
        add_labels: list[str] | None = None,
        remove_labels: list[str] | None = None,
        folder: str | None = None,
    ) -> dict[str, Any]:
        if not message_id and not thread_id:
            raise ValueError("apply_labels requires message_id or thread_id")
        if message_id and thread_id:
            raise ValueError("apply_labels accepts either message_id or thread_id, not both")
        adds = _norm_labels(add_labels)
        removes = set(_norm_labels(remove_labels))
        cleaned_folder: str | None = None
        if folder is not None:
            cleaned_folder = str(folder).strip()
            if not cleaned_folder:
                raise ValueError("folder must be a nonempty string")
        if not adds and not removes and cleaned_folder is None:
            raise ValueError("apply_labels requires add_labels, remove_labels, or folder")

        def _mutate(existing: list[str]) -> list[str]:
            out = [lbl for lbl in existing if lbl not in removes]
            for lbl in adds:
                if lbl not in out:
                    out.append(lbl)
            return out

        conn = _connect(self.db_path)
        try:
            if message_id is not None:
                row = conn.execute(
                    "SELECT thread_id, labels_json, folder FROM messages WHERE message_id = ?", (message_id,)
                ).fetchone()
                if row is None:
                    raise ValueError(f"message {message_id!r} not found")
                msg_thread_id = row[0]
                updated_labels = _mutate(json.loads(row[1]))
                new_folder = cleaned_folder if cleaned_folder is not None else row[2]
                conn.execute(
                    "UPDATE messages SET labels_json = ?, folder = ? WHERE message_id = ?",
                    (json.dumps(updated_labels), new_folder, message_id),
                )
                sibling_rows = conn.execute(
                    "SELECT labels_json FROM messages WHERE thread_id = ? ORDER BY sent_at ASC, message_id ASC",
                    (msg_thread_id,),
                ).fetchall()
                synced_thr_labels = list(dict.fromkeys(lbl for (lj,) in sibling_rows for lbl in json.loads(lj)))
                conn.execute(
                    "UPDATE threads SET labels_json = ? WHERE thread_id = ?",
                    (json.dumps(synced_thr_labels), msg_thread_id),
                )
                conn.commit()
                return {
                    "target_type": "message",
                    "target_id": message_id,
                    "labels": updated_labels,
                    "folder": new_folder,
                }

            assert thread_id is not None
            thr_row = conn.execute(
                "SELECT labels_json, folder FROM threads WHERE thread_id = ?", (thread_id,)
            ).fetchone()
            if thr_row is None:
                raise ValueError(f"thread {thread_id!r} not found")
            updated_thr_labels = _mutate(json.loads(thr_row[0]))
            new_folder = cleaned_folder if cleaned_folder is not None else thr_row[1]
            conn.execute(
                "UPDATE threads SET labels_json = ?, folder = ? WHERE thread_id = ?",
                (json.dumps(updated_thr_labels), new_folder, thread_id),
            )
            msg_rows = conn.execute(
                "SELECT message_id, labels_json, folder FROM messages WHERE thread_id = ?", (thread_id,)
            ).fetchall()
            for mid, mlbl_json, mfolder in msg_rows:
                m_labels = _mutate(json.loads(mlbl_json))
                m_new_folder = cleaned_folder if cleaned_folder is not None else mfolder
                conn.execute(
                    "UPDATE messages SET labels_json = ?, folder = ? WHERE message_id = ?",
                    (json.dumps(m_labels), m_new_folder, mid),
                )
            conn.commit()
            return {
                "target_type": "thread",
                "target_id": thread_id,
                "labels": updated_thr_labels,
                "folder": new_folder,
            }
        finally:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Generic email SQLite replica CLI helper")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init")
    p_init.add_argument("--snapshot", required=True, type=Path)
    p_init.add_argument("--db", required=True, type=Path)
    p_export = sub.add_parser("export")
    p_export.add_argument("--db", required=True, type=Path)
    args = parser.parse_args()
    if args.cmd == "init":
        init_db(args.snapshot, args.db)
    else:
        print(json.dumps(export_state(args.db), sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main()
