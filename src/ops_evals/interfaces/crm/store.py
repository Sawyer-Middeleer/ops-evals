"""Standalone stdlib SQLite replica engine for sandboxed generic CRM workspaces."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

_SECRET_MARKERS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL", "PRIVATE_KEY", "AUTH_HEADER")

OBJECT_ALIASES: dict[str, str] = {
    "accounts": "companies",
    "people": "contacts",
    "opportunities": "deals",
}

ATTRIBUTE_ALIASES: dict[str, str] = {
    "domain": "domains",
    "email_addresses": "emails",
    "email": "emails",
    "phone_numbers": "phones",
    "phone": "phones",
}

LIST_VALUE_ATTRIBUTES = frozenset({"domains", "emails", "phones"})

CANONICAL_OBJECTS: dict[str, dict[str, Any]] = {
    "companies": {
        "slug": "companies",
        "unique_attributes": ["domains"],
        "attributes": {
            "name": {"type": "text", "required": True},
            "domains": {"type": "domain_list", "unique": True},
            "description": {"type": "text"},
            "industry": {"type": "text"},
        },
    },
    "contacts": {
        "slug": "contacts",
        "unique_attributes": ["emails"],
        "attributes": {
            "name": {"type": "text", "required": True},
            "emails": {"type": "email_list", "unique": True},
            "job_title": {"type": "text"},
            "phones": {"type": "phone_list"},
            "company_id": {"type": "record_reference", "target": "companies"},
            "relationship_type": {"type": "select", "options": ["Lead", "Prospect", "Customer", "Partner"]},
        },
    },
    "deals": {
        "slug": "deals",
        "unique_attributes": [],
        "attributes": {
            "name": {"type": "text", "required": True},
            "stage": {
                "type": "select",
                "options": ["Discovery", "Proposal", "Negotiation", "Closed Won", "Closed Lost"],
            },
            "value_usd": {"type": "number"},
            "close_date": {"type": "date"},
            "company_id": {"type": "record_reference", "target": "companies"},
            "primary_contact_id": {"type": "record_reference", "target": "contacts"},
        },
    },
}


def _reject_secrets(value: Any, path: str = "snapshot") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            upper = str(key).upper()
            if any(marker in upper for marker in _SECRET_MARKERS):
                raise ValueError(f"CRM snapshot must not embed secret-bearing key {key!r} at {path}")
            _reject_secrets(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _reject_secrets(item, f"{path}[{idx}]")


def _coerce_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        return [stripped] if stripped else []
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            if isinstance(item, dict):
                for key in ("email_address", "domain", "phone_number", "value"):
                    if isinstance(item.get(key), str) and item[key].strip():
                        out.append(item[key].strip())
                        break
            elif item is not None:
                text = str(item).strip()
                if text:
                    out.append(text)
        return out
    text = str(value).strip()
    return [text] if text else []


def _normalize_values(values: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for raw_key, raw_val in values.items():
        key = ATTRIBUTE_ALIASES.get(str(raw_key), str(raw_key))
        val = _coerce_string_list(raw_val) if key in LIST_VALUE_ATTRIBUTES else raw_val
        normalized[key] = val
    return normalized


def _normalize_object_schema(slug: str, raw_def: dict[str, Any] | None) -> dict[str, Any]:
    base = CANONICAL_OBJECTS.get(slug)
    if not isinstance(raw_def, dict):
        if base is not None:
            return json.loads(json.dumps(base))
        return {"slug": slug, "unique_attributes": [], "attributes": {}}

    raw_unique = raw_def.get("unique_attributes")
    if isinstance(raw_unique, list):
        unique_attrs = [ATTRIBUTE_ALIASES.get(str(a), str(a)) for a in raw_unique]
    elif base is not None:
        unique_attrs = list(base["unique_attributes"])
    else:
        unique_attrs = []

    raw_attrs = raw_def.get("attributes")
    if isinstance(raw_attrs, dict) and raw_attrs:
        attrs: dict[str, Any] = {}
        for raw_attr, spec in raw_attrs.items():
            attr = ATTRIBUTE_ALIASES.get(str(raw_attr), str(raw_attr))
            spec_copy = dict(spec) if isinstance(spec, dict) else {}
            if "target" in spec_copy and isinstance(spec_copy["target"], str):
                spec_copy["target"] = OBJECT_ALIASES.get(spec_copy["target"], spec_copy["target"])
            attrs[attr] = spec_copy
    elif base is not None:
        attrs = json.loads(json.dumps(base["attributes"]))
    else:
        attrs = {}

    return {"slug": slug, "unique_attributes": unique_attrs, "attributes": attrs}


def normalize_crm_export(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a canonical CRM snapshot or external export (HubSpot/Salesforce/Attio) to schema v1."""
    if not isinstance(raw, dict):
        raise ValueError("CRM snapshot must be a JSON object")
    _reject_secrets(raw)

    raw_records = raw.get("records")
    if not isinstance(raw_records, dict):
        raise ValueError("CRM snapshot requires a 'records' mapping of object_slug -> list")

    raw_objects = raw.get("objects") if isinstance(raw.get("objects"), dict) else {}
    objects: dict[str, dict[str, Any]] = {}
    for raw_slug, raw_def in raw_objects.items():
        slug = OBJECT_ALIASES.get(str(raw_slug), str(raw_slug))
        objects[slug] = _normalize_object_schema(slug, raw_def)

    norm_records: dict[str, list[dict[str, Any]]] = {}
    seen_ids_by_slug: dict[str, set[str]] = {}
    for raw_slug, items in raw_records.items():
        slug = OBJECT_ALIASES.get(str(raw_slug), str(raw_slug))
        if slug not in objects:
            objects[slug] = _normalize_object_schema(slug, None)
        if not isinstance(items, list):
            raise ValueError(f"records.{raw_slug} must be a list")
        norm_list: list[dict[str, Any]] = []
        seen_ids = seen_ids_by_slug.setdefault(slug, set())
        for idx, rec in enumerate(items):
            if not isinstance(rec, dict):
                raise ValueError(f"records.{raw_slug}[{idx}] must be an object")
            raw_rec_id = rec.get("record_id")
            if raw_rec_id is not None:
                if not isinstance(raw_rec_id, str) or not raw_rec_id.strip():
                    raise ValueError(f"records.{raw_slug}[{idx}] invalid record_id")
                rec_id = raw_rec_id.strip()
            else:
                raw_id = rec.get("id")
                if raw_id is None:
                    rec_id = ""
                elif isinstance(raw_id, str):
                    rec_id = raw_id.strip()
                elif isinstance(raw_id, dict):
                    nested_id = raw_id.get("record_id")
                    if nested_id is not None and not isinstance(nested_id, str):
                        raise ValueError(f"records.{raw_slug}[{idx}] invalid id.record_id")
                    rec_id = nested_id.strip() if isinstance(nested_id, str) else ""
                else:
                    raise ValueError(f"records.{raw_slug}[{idx}] invalid id: expected string or object")
            if not rec_id:
                raise ValueError(f"records.{raw_slug}[{idx}] missing record_id")
            if rec_id in seen_ids:
                raise ValueError(f"duplicate record_id {rec_id!r} in {slug}")
            seen_ids.add(rec_id)
            raw_vals = rec.get("values") if isinstance(rec.get("values"), dict) else {}
            norm_list.append({"record_id": rec_id, "values": _normalize_values(raw_vals)})
        norm_records.setdefault(slug, []).extend(norm_list)

    for slug in objects:
        norm_records.setdefault(slug, [])

    known_records: set[tuple[str, str]] = {
        (slug, rec["record_id"]) for slug, items in norm_records.items() for rec in items
    }

    norm_notes: list[dict[str, Any]] = []
    seen_note_ids: set[str] = set()
    for note in raw.get("notes") or []:
        if not isinstance(note, dict):
            raise ValueError("CRM snapshot notes must be objects")
        raw_note_id = note.get("note_id")
        if not isinstance(raw_note_id, str) or not raw_note_id.strip():
            raise ValueError("CRM snapshot note requires a nonempty string note_id")
        note_id = raw_note_id.strip()
        if note_id in seen_note_ids:
            raise ValueError(f"duplicate note_id {note_id!r}")
        seen_note_ids.add(note_id)
        parent_object = OBJECT_ALIASES.get(str(note.get("parent_object") or ""), str(note.get("parent_object") or ""))
        parent_record_id = str(note.get("parent_record_id") or "")
        if (parent_object, parent_record_id) not in known_records:
            raise ValueError(f"note {note_id!r} references missing record {parent_object}/{parent_record_id}")
        norm_notes.append(
            {
                "note_id": note_id,
                "parent_object": parent_object,
                "parent_record_id": parent_record_id,
                "title": str(note.get("title") or ""),
                "content": str(note.get("content") or ""),
                "created_at": str(note.get("created_at") or "2026-01-01T00:00:00Z"),
            }
        )

    raw_pipelines = raw.get("pipelines")
    if raw_pipelines is None:
        raw_pipelines = raw.get("lists")
    if raw_pipelines is None:
        raw_pipelines = {}
    if not isinstance(raw_pipelines, dict):
        raise ValueError("CRM snapshot pipelines must be a JSON object")

    norm_pipelines: dict[str, dict[str, Any]] = {}
    seen_entry_ids: set[str] = set()
    for p_slug, p_def in raw_pipelines.items():
        if not isinstance(p_def, dict):
            raise ValueError(f"pipelines.{p_slug} must be an object")
        parent_obj = OBJECT_ALIASES.get(str(p_def.get("parent_object") or ""), str(p_def.get("parent_object") or ""))
        if parent_obj not in objects:
            raise ValueError(f"pipeline {p_slug!r} references undeclared object {parent_obj!r}")
        entries = []
        for entry in p_def.get("entries") or []:
            if not isinstance(entry, dict):
                raise ValueError(f"pipeline {p_slug!r} entries must be objects")
            raw_entry_id = entry.get("entry_id")
            if not isinstance(raw_entry_id, str) or not raw_entry_id.strip():
                raise ValueError(f"pipeline {p_slug!r} entry requires a nonempty string entry_id")
            entry_id = raw_entry_id.strip()
            if entry_id in seen_entry_ids:
                raise ValueError(f"duplicate pipeline entry_id {entry_id!r}")
            seen_entry_ids.add(entry_id)
            raw_parent_id = entry.get("parent_record_id")
            if not isinstance(raw_parent_id, str) or not raw_parent_id.strip():
                raise ValueError(f"pipeline {p_slug!r} entry {entry_id!r} requires a nonempty parent_record_id")
            parent_record_id = raw_parent_id.strip()
            if (parent_obj, parent_record_id) not in known_records:
                raise ValueError(
                    f"pipeline {p_slug!r} entry {entry_id!r} references missing record {parent_obj}/{parent_record_id}"
                )
            entries.append(
                {
                    "entry_id": entry_id,
                    "parent_record_id": parent_record_id,
                    "values": dict(entry.get("values") or {}),
                }
            )
        norm_pipelines[str(p_slug)] = {"parent_object": parent_obj, "entries": entries}

    workspace = raw.get("workspace")
    if not isinstance(workspace, dict):
        workspace = {"id": "imported", "name": "Imported CRM Workspace", "currency": "USD"}

    return {
        "schema_version": 1,
        "workspace": workspace,
        "objects": objects,
        "records": norm_records,
        "notes": norm_notes,
        "pipelines": norm_pipelines,
    }


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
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
        CREATE TABLE IF NOT EXISTS pipelines (
            pipeline_slug TEXT PRIMARY KEY,
            parent_object TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pipeline_entries (
            entry_id TEXT PRIMARY KEY,
            pipeline_slug TEXT NOT NULL,
            parent_record_id TEXT NOT NULL,
            values_json TEXT NOT NULL
        );
        """
    )


def init_db(snapshot_path: Path, db_path: Path) -> None:
    """Seed a fresh SQLite replica from a canonical CRM snapshot.json (or normalized export)."""
    raw = json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
    snapshot = normalize_crm_export(raw)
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
        for pipeline_slug, pdef in (snapshot.get("pipelines") or {}).items():
            conn.execute(
                "INSERT INTO pipelines(pipeline_slug, parent_object) VALUES (?, ?)",
                (pipeline_slug, pdef["parent_object"]),
            )
            for entry in pdef.get("entries") or []:
                conn.execute(
                    "INSERT INTO pipeline_entries(entry_id, pipeline_slug, parent_record_id, values_json) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        entry["entry_id"],
                        pipeline_slug,
                        entry["parent_record_id"],
                        json.dumps(entry.get("values") or {}, sort_keys=True),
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
    """Export complete SQLite replica state into canonical CRM snapshot JSON shape."""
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
        pipelines: dict[str, dict[str, Any]] = {}
        for slug, parent_obj in conn.execute(
            "SELECT pipeline_slug, parent_object FROM pipelines ORDER BY pipeline_slug"
        ):
            entries = [
                {
                    "entry_id": er[0],
                    "parent_record_id": er[1],
                    "values": json.loads(er[2]),
                }
                for er in conn.execute(
                    "SELECT entry_id, parent_record_id, values_json FROM pipeline_entries "
                    "WHERE pipeline_slug = ? ORDER BY entry_id",
                    (slug,),
                )
            ]
            pipelines[slug] = {"parent_object": parent_obj, "entries": entries}
        return {
            "schema_version": meta.get("schema_version", 1),
            "workspace": meta.get("workspace") or {},
            "objects": objects,
            "records": records,
            "notes": notes,
            "pipelines": pipelines,
        }
    finally:
        conn.close()


class CrmStore:
    """Stateful generic CRM replica supporting read/write operations with schema validation."""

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

    @staticmethod
    def _is_empty_required(val: Any) -> bool:
        if val is None:
            return True
        if isinstance(val, str):
            return not val.strip()
        if isinstance(val, list):
            return len(val) == 0
        return False

    def _check_required_values(self, obj_def: dict[str, Any], values: dict[str, Any]) -> None:
        attrs = obj_def.get("attributes") or {}
        for attr_name, spec in attrs.items():
            if isinstance(spec, dict) and spec.get("required"):
                if attr_name not in values or self._is_empty_required(values[attr_name]):
                    raise ValueError(f"missing required attribute {attr_name!r} for object {obj_def.get('slug')!r}")

    def _validate_values(
        self,
        conn: sqlite3.Connection,
        obj_def: dict[str, Any],
        values: Any,
        *,
        require_all: bool = False,
    ) -> dict[str, Any]:
        if not isinstance(values, dict):
            raise ValueError("values must be a JSON object")
        normalized = _normalize_values(values)
        attrs = obj_def.get("attributes") or {}
        for key, val in normalized.items():
            if attrs and key not in attrs:
                raise ValueError(f"unknown attribute {key!r} for object {obj_def.get('slug')!r}")
            spec = attrs.get(key) or {}
            if spec.get("required") and self._is_empty_required(val):
                raise ValueError(f"required attribute {key!r} cannot be empty for object {obj_def.get('slug')!r}")
            options = spec.get("options")
            if options and val is not None:
                vals = val if isinstance(val, list) else [val]
                for item in vals:
                    if item not in options:
                        raise ValueError(f"invalid option {item!r} for attribute {key!r}; allowed: {options}")
            if spec.get("type") == "record_reference" and val is not None:
                if not isinstance(val, str) or not val.strip():
                    raise ValueError(f"record_reference attribute {key!r} must be a nonempty record_id string")
                target_slug = spec.get("target")
                if isinstance(target_slug, str) and target_slug:
                    if not self._record_exists(conn, target_slug, val):
                        raise ValueError(f"record_reference attribute {key!r} references missing {target_slug}/{val}")
        if require_all:
            self._check_required_values(obj_def, normalized)
        return normalized

    def _record_exists(self, conn: sqlite3.Connection, object_slug: str, record_id: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM records WHERE object_slug = ? AND record_id = ?", (object_slug, record_id)
        ).fetchone()
        return row is not None

    def list_object_schemas(self) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            return [
                {
                    "slug": slug,
                    "unique_attributes": list(defn.get("unique_attributes") or []),
                    "attributes": defn.get("attributes") or {},
                }
                for slug, defn in sorted(objs.items())
            ]
        finally:
            conn.close()

    def describe_object(self, object_slug: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            defn = objs[object_slug]
            return {
                "object": object_slug,
                "unique_attributes": list(defn.get("unique_attributes") or []),
                "attributes": defn.get("attributes") or {},
            }
        finally:
            conn.close()

    def get_record(self, object_slug: str, record_id: str) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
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
        for raw_attr, cond in filters.items():
            attr = ATTRIBUTE_ALIASES.get(str(raw_attr), str(raw_attr))
            actual = values.get(attr)
            if isinstance(cond, dict):
                if "$eq" in cond:
                    expected = cond["$eq"]
                    if expected is None:
                        if actual is not None:
                            return False
                    else:
                        exp_tokens = _norm_tokens(expected)
                        act_tokens = _norm_tokens(actual)
                        if not exp_tokens:
                            if actual != expected:
                                return False
                        elif set(exp_tokens) != set(act_tokens):
                            return False
                elif "$contains" in cond:
                    needle = str(cond["$contains"]).casefold()
                    if not any(needle in tok for tok in _norm_tokens(actual)):
                        return False
                else:
                    if actual != cond:
                        return False
            elif cond is None:
                if actual is not None:
                    return False
            else:
                needle_tokens = _norm_tokens(cond)
                actual_tokens = set(_norm_tokens(actual))
                if not needle_tokens:
                    if actual != cond:
                        return False
                elif not all(nt in actual_tokens for nt in needle_tokens):
                    return False
        return True

    def search_records(self, query: str, *, object_slug: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        needle = str(query or "").strip().casefold()
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug is not None:
                if object_slug not in objs:
                    raise ValueError(f"unknown object {object_slug!r}")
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
            clean_values = self._validate_values(conn, objs[object_slug], values, require_all=True)
            rec_id = self._next_id(conn, f"rec_{object_slug}")
            conn.execute(
                "INSERT INTO records(object_slug, record_id, values_json) VALUES (?, ?, ?)",
                (object_slug, rec_id, json.dumps(clean_values, sort_keys=True)),
            )
            conn.commit()
            return {"object": object_slug, "record_id": rec_id, "values": clean_values}
        finally:
            conn.close()

    def upsert_record(self, object_slug: str, matching_attribute: str, values: dict[str, Any]) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            clean_values = self._validate_values(conn, objs[object_slug], values, require_all=False)
            matching_attribute = ATTRIBUTE_ALIASES.get(str(matching_attribute), str(matching_attribute))
            attrs = objs[object_slug].get("attributes") or {}
            if attrs and matching_attribute not in attrs:
                raise ValueError(f"unknown matching_attribute {matching_attribute!r} for object {object_slug!r}")
            if matching_attribute not in clean_values:
                raise ValueError(f"matching_attribute {matching_attribute!r} must be present in values")
            target_tokens = set(_norm_tokens(clean_values[matching_attribute]))
            if not target_tokens:
                raise ValueError(f"matching_attribute {matching_attribute!r} must be nonempty")
            rows = conn.execute(
                "SELECT record_id, values_json FROM records WHERE object_slug = ? ORDER BY record_id",
                (object_slug,),
            ).fetchall()
            for rec_id, val_json in rows:
                existing = json.loads(val_json)
                if target_tokens & set(_norm_tokens(existing.get(matching_attribute))):
                    merged = {**existing, **clean_values}
                    conn.execute(
                        "UPDATE records SET values_json = ? WHERE object_slug = ? AND record_id = ?",
                        (json.dumps(merged, sort_keys=True), object_slug, rec_id),
                    )
                    conn.commit()
                    return {"object": object_slug, "record_id": rec_id, "values": merged, "action": "updated"}
            self._check_required_values(objs[object_slug], clean_values)
            rec_id = self._next_id(conn, f"rec_{object_slug}")
            conn.execute(
                "INSERT INTO records(object_slug, record_id, values_json) VALUES (?, ?, ?)",
                (object_slug, rec_id, json.dumps(clean_values, sort_keys=True)),
            )
            conn.commit()
            return {"object": object_slug, "record_id": rec_id, "values": clean_values, "action": "created"}
        finally:
            conn.close()

    def update_record(self, object_slug: str, record_id: str, values: dict[str, Any]) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            objs = self._objects(conn)
            if object_slug not in objs:
                raise ValueError(f"unknown object {object_slug!r}")
            clean_values = self._validate_values(conn, objs[object_slug], values, require_all=False)
            row = conn.execute(
                "SELECT values_json FROM records WHERE object_slug = ? AND record_id = ?",
                (object_slug, record_id),
            ).fetchone()
            if row is None:
                raise ValueError(f"record {object_slug}/{record_id} not found")
            merged = {**json.loads(row[0]), **clean_values}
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
            conn.execute(
                "DELETE FROM notes WHERE parent_object = ? AND parent_record_id = ?",
                (object_slug, record_id),
            )
            conn.execute(
                "DELETE FROM pipeline_entries WHERE parent_record_id = ? "
                "AND pipeline_slug IN (SELECT pipeline_slug FROM pipelines WHERE parent_object = ?)",
                (record_id, object_slug),
            )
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

    def list_pipelines(self) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            return [
                {"pipeline_slug": r[0], "parent_object": r[1]}
                for r in conn.execute("SELECT pipeline_slug, parent_object FROM pipelines ORDER BY pipeline_slug")
            ]
        finally:
            conn.close()

    def query_pipeline_entries(self, pipeline_slug: str, *, limit: int = 50) -> list[dict[str, Any]]:
        conn = _connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT parent_object FROM pipelines WHERE pipeline_slug = ?", (pipeline_slug,)
            ).fetchone()
            if row is None:
                raise ValueError(f"unknown pipeline {pipeline_slug!r}")
            rows = conn.execute(
                "SELECT entry_id, parent_record_id, values_json FROM pipeline_entries "
                "WHERE pipeline_slug = ? ORDER BY entry_id",
                (pipeline_slug,),
            ).fetchall()
            return [
                {"entry_id": r[0], "pipeline_slug": pipeline_slug, "parent_record_id": r[1], "values": json.loads(r[2])}
                for r in rows[: max(1, int(limit))]
            ]
        finally:
            conn.close()

    def upsert_pipeline_entry(
        self, pipeline_slug: str, parent_record_id: str, values: dict[str, Any]
    ) -> dict[str, Any]:
        conn = _connect(self.db_path)
        try:
            if not isinstance(values, dict):
                raise ValueError("values must be a JSON object")
            row = conn.execute(
                "SELECT parent_object FROM pipelines WHERE pipeline_slug = ?", (pipeline_slug,)
            ).fetchone()
            if row is None:
                raise ValueError(f"unknown pipeline {pipeline_slug!r}")
            parent_object = row[0]
            if not self._record_exists(conn, parent_object, parent_record_id):
                raise ValueError(f"parent record {parent_object}/{parent_record_id} not found")
            existing = conn.execute(
                "SELECT entry_id, values_json FROM pipeline_entries WHERE pipeline_slug = ? AND parent_record_id = ?",
                (pipeline_slug, parent_record_id),
            ).fetchone()
            if existing:
                merged = {**json.loads(existing[1]), **values}
                conn.execute(
                    "UPDATE pipeline_entries SET values_json = ? WHERE entry_id = ?",
                    (json.dumps(merged, sort_keys=True), existing[0]),
                )
                conn.commit()
                return {
                    "entry_id": existing[0],
                    "pipeline_slug": pipeline_slug,
                    "parent_record_id": parent_record_id,
                    "values": merged,
                    "action": "updated",
                }
            entry_id = self._next_id(conn, "entry")
            conn.execute(
                "INSERT INTO pipeline_entries(entry_id, pipeline_slug, parent_record_id, values_json) "
                "VALUES (?, ?, ?, ?)",
                (entry_id, pipeline_slug, parent_record_id, json.dumps(values, sort_keys=True)),
            )
            conn.commit()
            return {
                "entry_id": entry_id,
                "pipeline_slug": pipeline_slug,
                "parent_record_id": parent_record_id,
                "values": values,
                "action": "created",
            }
        finally:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Generic CRM SQLite replica CLI helper")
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
