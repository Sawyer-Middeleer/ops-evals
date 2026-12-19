"""Standalone stdlib SQLite replica engine for sandboxed Attio CRM workspaces."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=DELETE;")
    conn.execute("PRAGMA synchronous=FULL;")
    return conn


def _norm_tokens(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        v = value.strip().casefold()
        return [v] if v else []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            out.extend(_norm_tokens(item))
        return out
    if isinstance(value, dict):
        if "full_name" in value and isinstance(value["full_name"], str):
            return [value["full_name"].strip().casefold()]
        return [json.dumps(value, sort_keys=True).casefold()]
    return [str(value).strip().casefold()]


def _ensure_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS records (
            object_slug TEXT NOT NULL,
            record_id TEXT NOT NULL,
            values_json TEXT NOT NULL,
            PRIMARY KEY (object_slug, record_id)
        );
        CREATE TABLE IF NOT EXISTS notes (
            note_id TEXT PRIMARY KEY,
            parent_object TEXT NOT NULL,
            parent_record_id TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS lists (
            list_slug TEXT PRIMARY KEY,
            parent_object TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS list_entries (
            entry_id TEXT PRIMARY KEY,
            list_slug TEXT NOT NULL,
            parent_record_id TEXT NOT NULL,
            values_json TEXT NOT NULL
        );
        """
    )


def init_db(snapshot_path: Path, db_path: Path) -> None:
    """Seed a fresh SQLite replica from a canonical Attio snapshot.json."""
    snapshot = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
    if db_path.exists():
        db_path.unlink()
    conn = _connect(db_path)
    try:
        _ensure_tables(conn)
        conn.execute(
            "INSERT INTO meta(key, value_json) VALUES (?, ?)",
            ("schema_version", json.dumps(snapshot.get("schema_version", 1))),
        )
        conn.execute(
            "INSERT INTO meta(key, value_json) VALUES (?, ?)",
            ("workspace", json.dumps(snapshot.get("workspace") or {})),
        )
        conn.execute(
            "INSERT INTO meta(key, value_json) VALUES (?, ?)",
            ("objects", json.dumps(snapshot.get("objects") or {})),
        )
        conn.execute("INSERT INTO meta(key, value_json) VALUES (?, ?)", ("seq", json.dumps(0)))
        for slug, items in (snapshot.get("records") or {}).items():
            for rec in items:
                conn.execute(
                    "INSERT INTO records(object_slug, record_id, values_json) VALUES (?, ?, ?)",
                    (slug, rec["record_id"], json.dumps(rec.get("values") or {}, sort_keys=True)),
                )
        for note in snapshot.get("notes") or []:
            conn.execute(
                "INSERT INTO notes(note_id, parent_object, parent_record_id, title, content, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    note["note_id"],
                    note["parent_object"],
                    note["parent_record_id"],
                    note["title"],
                    note["content"],
                    note.get("created_at") or "2026-01-01T00:00:00Z",
                ),
            )
        for list_slug, ldef in (snapshot.get("lists") or {}).items():
            conn.execute(
                "INSERT INTO lists(list_slug, parent_object) VALUES (?, ?)",
                (list_slug, ldef["parent_object"]),
            )
            for entry in ldef.get("entries") or []:
                conn.execute(
                    "INSERT INTO list_entries(entry_id, list_slug, parent_record_id, values_json) VALUES (?, ?, ?, ?)",
                    (
                        entry["entry_id"],
                        list_slug,
                        entry["parent_record_id"],
                        json.dumps(entry.get("values") or {}, sort_keys=True),
                    ),
                )
        conn.commit()
    finally:
        conn.close()


def export_state(db_path: Path) -> dict[str, Any]:
    """Export complete SQLite replica state into canonical snapshot JSON shape."""
    conn = _connect(db_path)
    try:
        meta = {row[0]: json.loads(row[1]) for row in conn.execute("SELECT key, value_json FROM meta")}
        objects = meta.get("objects") or {}
        records: dict[str, list[dict[str, Any]]] = {slug: [] for slug in sorted(objects)}
        for slug, rec_id, val_json in conn.execute(
            "SELECT object_slug, record_id, values_json FROM records ORDER BY object_slug, record_id"
        ):
            records.setdefault(slug, []).append({"record_id": rec_id, "values": json.loads(val_json)})
        notes = [
            {
                "note_id": r[0],
                "parent_object": r[1],
                "parent_record_id": r[2],
                "title": r[3],
                "content": r[4],
                "created_at": r[5],
            }
            for r in conn.execute(
                "SELECT note_id, parent_object, parent_record_id, title, content, created_at "
                "FROM notes ORDER BY note_id"
            )
        ]
        lists: dict[str, dict[str, Any]] = {}
        for slug, parent_obj in conn.execute("SELECT list_slug, parent_object FROM lists ORDER BY list_slug"):
            entries = [
                {
                    "entry_id": er[0],
                    "parent_record_id": er[1],
                    "values": json.loads(er[2]),
                }
                for er in conn.execute(
                    "SELECT entry_id, parent_record_id, values_json FROM list_entries "
                    "WHERE list_slug = ? ORDER BY entry_id",
                    (slug,),
                )
            ]
            lists[slug] = {"parent_object": parent_obj, "entries": entries}
        return {
            "schema_version": meta.get("schema_version", 1),
            "workspace": meta.get("workspace") or {},
            "objects": objects,
            "records": records,
            "notes": notes,
            "lists": lists,
        }
    finally:
        conn.close()


class AttioStore:
    """Stateful Attio CRM replica supporting read/write operations with schema validation."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)

    def _next_id(self, conn: sqlite3.Connection, prefix: str) -> str:
        row = conn.execute("SELECT value_json FROM meta WHERE key = 'seq'").fetchone()
        seq = int(json.loads(row[0])) + 1 if row else 1
        conn.execute("INSERT OR REPLACE INTO meta(key, value_json) VALUES ('seq', ?)", (json.dumps(seq),))
        return f"{prefix}_{seq:04d}"

    def _objects(self, conn: sqlite3.Connection) -> dict[str, Any]:
        row = conn.execute("SELECT value_json FROM meta WHERE key = 'objects'").fetchone()
        return json.loads(row[0]) if row else {}

    def _validate_values(self, obj_def: dict[str, Any], values: dict[str, Any]) -> None:
        if not isinstance(values, dict):
            raise ValueError("values must be a JSON object")
        attrs = obj_def.get("attributes") or {}
        for key, val in values.items():
            if attrs and key not in attrs:
                raise ValueError(f"unknown attribute {key!r} for object {obj_def.get('slug')!r}")
            spec = attrs.get(key) or {}
            options = spec.get("options")
            if options and val is not None:
                vals = val if isinstance(val, list) else [val]
                for item in vals:
                    if item not in options:
                        raise ValueError(f"invalid option {item!r} for attribute {key!r}; allowed: {options}")

    def _record_exists(self, conn: sqlite3.Connection, object_slug: str, record_id: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM records WHERE object_slug = ? AND record_id = ?", (object_slug, record_id)
        ).fetchone()
        return row is not None

    def list_objects(self) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            return [
                {"slug": slug, "unique_attributes": list(defn.get("unique_attributes") or [])}
                for slug, defn in sorted(objs.items())
            ]
        finally:
            conn.close()

    def list_attribute_definitions(self, object_slug: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            return {"object": object_slug, "attributes": objs[object_slug].get("attributes") or {}}
        finally:
            conn.close()

    def get_record(self, object_slug: str, record_id: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT values_json FROM records WHERE object_slug = ? AND record_id = ?",
                (object_slug, record_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"record {object_slug}/{record_id} not found")
            return {"object": object_slug, "record_id": record_id, "values": json.loads(row[0])}
        finally:
            conn.close()

    def query_records(
        self, object_slug: str, *, filters: dict[str, Any] | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            rows = conn.execute(
                "SELECT record_id, values_json FROM records WHERE object_slug = ? ORDER BY record_id",
                (object_slug,),
            ).fetchall()
            matched: list[dict[str, Any]] = []
            for rec_id, val_json in rows:
                vals = json.loads(val_json)
                if self._matches_filter(vals, filters or {}):
                    matched.append({"object": object_slug, "record_id": rec_id, "values": vals})
            return matched[: max(1, int(limit))]
        finally:
            conn.close()

    def _matches_filter(self, values: dict[str, Any], filters: dict[str, Any]) -> bool:
        for attr, cond in filters.items():
            actual = values.get(attr)
            if isinstance(cond, dict):
                if "$eq" in cond:
                    if set(_norm_tokens(cond["$eq"])) - set(_norm_tokens(actual)):
                        return False
                elif "$contains" in cond:
                    needle = str(cond["$contains"]).casefold()
                    if not any(needle in tok for tok in _norm_tokens(actual)):
                        return False
                else:
                    if actual != cond:
                        return False
            else:
                needle_tokens = _norm_tokens(cond)
                actual_tokens = _norm_tokens(actual)
                if not any(nt in at for nt in needle_tokens for at in actual_tokens):
                    return False
        return True

    def search_records(self, query: str, *, object_slug: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        needle = str(query or "").strip().casefold()
        conn = _connect(self.db_path)
        try:
            if object_slug is not None:
                rows = conn.execute(
                    "SELECT object_slug, record_id, values_json FROM records WHERE object_slug = ? ORDER BY record_id",
                    (object_slug,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT object_slug, record_id, values_json FROM records ORDER BY object_slug, record_id"
                ).fetchall()
            results: list[dict[str, Any]] = []
            for slug, rec_id, val_json in rows:
                if not needle or needle in val_json.casefold() or needle in rec_id.casefold():
                    results.append({"object": slug, "record_id": rec_id, "values": json.loads(val_json)})
            return results[: max(1, int(limit))]
        finally:
            conn.close()

    def create_record(self, object_slug: str, values: dict[str, Any]) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            self._validate_values(objs[object_slug], values)
            rec_id = self._next_id(conn, f"rec_{object_slug}")
            conn.execute(
                "INSERT INTO records(object_slug, record_id, values_json) VALUES (?, ?, ?)",
                (object_slug, rec_id, json.dumps(values, sort_keys=True)),
            )
            conn.commit()
            return {"object": object_slug, "record_id": rec_id, "values": values}
        finally:
            conn.close()

    def assert_record(self, object_slug: str, matching_attribute: str, values: dict[str, Any]) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            self._validate_values(objs[object_slug], values)
            if matching_attribute not in values:
                raise ValueError(f"matching_attribute {matching_attribute!r} must be present in values")
            target_tokens = set(_norm_tokens(values[matching_attribute]))
            if not target_tokens:
                raise ValueError(f"matching_attribute {matching_attribute!r} must be nonempty")
            rows = conn.execute(
                "SELECT record_id, values_json FROM records WHERE object_slug = ? ORDER BY record_id",
                (object_slug,),
            ).fetchall()
            for rec_id, val_json in rows:
                existing = json.loads(val_json)
                if target_tokens & set(_norm_tokens(existing.get(matching_attribute))):
                    merged = {**existing, **values}
                    conn.execute(
                        "UPDATE records SET values_json = ? WHERE object_slug = ? AND record_id = ?",
                        (json.dumps(merged, sort_keys=True), object_slug, rec_id),
                    )
                    conn.commit()
                    return {"object": object_slug, "record_id": rec_id, "values": merged, "action": "updated"}
            rec_id = self._next_id(conn, f"rec_{object_slug}")
            conn.execute(
                "INSERT INTO records(object_slug, record_id, values_json) VALUES (?, ?, ?)",
                (object_slug, rec_id, json.dumps(values, sort_keys=True)),
            )
            conn.commit()
            return {"object": object_slug, "record_id": rec_id, "values": values, "action": "created"}
        finally:
            conn.close()

    def update_record(self, object_slug: str, record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            self._validate_values(objs[object_slug], values)
            row = conn.execute(
                "SELECT values_json FROM records WHERE object_slug = ? AND record_id = ?",
                (object_slug, record_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"record {object_slug}/{record_id} not found")
            merged = {**json.loads(row[0]), **values}
            conn.execute(
                "UPDATE records SET values_json = ? WHERE object_slug = ? AND record_id = ?",
                (json.dumps(merged, sort_keys=True), object_slug, record_id),
            )
            conn.commit()
            return {"object": object_slug, "record_id": record_id, "values": merged}
        finally:
            conn.close()

    def delete_record(self, object_slug: str, record_id: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            cur = conn.execute("DELETE FROM records WHERE object_slug = ? AND record_id = ?", (object_slug, record_id))
            if cur.rowcount == 0:
                raise ValueError(f"record {object_slug}/{record_id} not found")
            conn.commit()
            return {"object": object_slug, "record_id": record_id, "deleted": True}
        finally:
            conn.close()

    def list_notes(
        self, *, parent_object: str | None = None, parent_record_id: str | None = None
    ) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            clauses, params = [], []
            if parent_object:
                clauses.append("parent_object = ?")
                params.append(parent_object)
            if parent_record_id:
                clauses.append("parent_record_id = ?")
                params.append(parent_record_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT note_id, parent_object, parent_record_id, title, content, created_at "
                f"FROM notes {where} ORDER BY note_id",
                params,
            ).fetchall()
            return [
                {
                    "note_id": r[0],
                    "parent_object": r[1],
                    "parent_record_id": r[2],
                    "title": r[3],
                    "content": r[4],
                    "created_at": r[5],
                }
                for r in rows
            ]
        finally:
            conn.close()

    def create_note(self, parent_object: str, parent_record_id: str, title: str, content: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            if not self._record_exists(conn, parent_object, parent_record_id):
                raise ValueError(f"parent record {parent_object}/{parent_record_id} not found")
            note_id = self._next_id(conn, "note")
            created_at = dt.datetime.now(dt.UTC).isoformat()
            conn.execute(
                "INSERT INTO notes(note_id, parent_object, parent_record_id, title, content, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (note_id, parent_object, parent_record_id, str(title), str(content), created_at),
            )
            conn.commit()
            return {
                "note_id": note_id,
                "parent_object": parent_object,
                "parent_record_id": parent_record_id,
                "title": str(title),
                "content": str(content),
                "created_at": created_at,
            }
        finally:
            conn.close()

    def list_lists(self) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            return [
                {"list_slug": r[0], "parent_object": r[1]}
                for r in conn.execute("SELECT list_slug, parent_object FROM lists ORDER BY list_slug")
            ]
        finally:
            conn.close()

    def query_list_entries(self, list_slug: str, *, limit: int = 50) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute("SELECT parent_object FROM lists WHERE list_slug = ?", (list_slug,)).fetchone()
            if row is None:
                raise ValueError(f"unknown list {list_slug!r}")
            rows = conn.execute(
                "SELECT entry_id, parent_record_id, values_json FROM list_entries "
                "WHERE list_slug = ? ORDER BY entry_id",
                (list_slug,),
            ).fetchall()
            return [
                {"entry_id": r[0], "list_slug": list_slug, "parent_record_id": r[1], "values": json.loads(r[2])}
                for r in rows[: max(1, int(limit))]
            ]
        finally:
            conn.close()

    def assert_list_entry(self, list_slug: str, parent_record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute("SELECT parent_object FROM lists WHERE list_slug = ?", (list_slug,)).fetchone()
            if row is None:
                raise ValueError(f"unknown list {list_slug!r}")
            parent_object = row[0]
            if not self._record_exists(conn, parent_object, parent_record_id):
                raise ValueError(f"parent record {parent_object}/{parent_record_id} not found")
            existing = conn.execute(
                "SELECT entry_id, values_json FROM list_entries WHERE list_slug = ? AND parent_record_id = ?",
                (list_slug, parent_record_id),
            ).fetchone()
            if existing:
                merged = {**json.loads(existing[1]), **(values or {})}
                conn.execute(
                    "UPDATE list_entries SET values_json = ? WHERE entry_id = ?",
                    (json.dumps(merged, sort_keys=True), existing[0]),
                )
                conn.commit()
                return {
                    "entry_id": existing[0],
                    "list_slug": list_slug,
                    "parent_record_id": parent_record_id,
                    "values": merged,
                    "action": "updated",
                }
            entry_id = self._next_id(conn, "entry")
            conn.execute(
                "INSERT INTO list_entries(entry_id, list_slug, parent_record_id, values_json) VALUES (?, ?, ?, ?)",
                (entry_id, list_slug, parent_record_id, json.dumps(values or {}, sort_keys=True)),
            )
            conn.commit()
            return {
                "entry_id": entry_id,
                "list_slug": list_slug,
                "parent_record_id": parent_record_id,
                "values": values or {},
                "action": "created",
            }
        finally:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Attio SQLite replica CLI helper")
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
