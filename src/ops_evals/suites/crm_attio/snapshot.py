"""Immutable canonical Attio CRM snapshot export, normalization, and verification."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jsonschema

from ...harbor.config import SECRET_KEY_MARKERS
from ...path_safety import linked
from ...primitives import digest, read_json, save_json
from .schema import CRM_SNAPSHOT_SCHEMA

_SNAPSHOT_VALIDATOR = jsonschema.Draft202012Validator(CRM_SNAPSHOT_SCHEMA)


def _reject_secrets(value: Any, path: str = "snapshot") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            upper = str(key).upper()
            if any(marker in upper for marker in SECRET_KEY_MARKERS):
                raise ValueError(f"CRM snapshot must not embed secret-bearing key {key!r} at {path}")
            _reject_secrets(item, f"{path}.{key}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _reject_secrets(item, f"{path}[{idx}]")


def normalize_attio_export(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize either a canonical snapshot or a scrubbed Attio v2 export into canonical schema v1."""
    if not isinstance(raw, dict):
        raise ValueError("CRM snapshot must be a JSON object")
    _reject_secrets(raw)

    # Already canonical snapshot v1.
    if raw.get("schema_version") == 1 and all(k in raw for k in ("workspace", "objects", "records", "notes", "lists")):
        canonical = dict(raw)
    else:
        # Accept scrubbed Attio API export shape {workspace?, objects?, records: {slug: [..]}, notes?, lists?}.
        raw_records = raw.get("records")
        if not isinstance(raw_records, dict):
            raise ValueError("Attio export requires a 'records' mapping of object_slug -> list")
        objects = raw.get("objects")
        if not isinstance(objects, dict):
            objects = {
                slug: {
                    "slug": slug,
                    "unique_attributes": (
                        ["domains"] if slug == "companies" else (["email_addresses"] if slug == "people" else [])
                    ),
                    "attributes": {},
                }
                for slug in sorted(raw_records)
            }
        norm_records: dict[str, list[dict[str, Any]]] = {}
        for slug, items in raw_records.items():
            if not isinstance(items, list):
                raise ValueError(f"records.{slug} must be a list")
            norm_list = []
            for idx, rec in enumerate(items):
                if not isinstance(rec, dict):
                    raise ValueError(f"records.{slug}[{idx}] must be an object")
                rec_id = rec.get("record_id") or (rec.get("id") or {}).get("record_id")
                if not isinstance(rec_id, str) or not rec_id.strip():
                    raise ValueError(f"records.{slug}[{idx}] missing record_id")
                values = rec.get("values") if isinstance(rec.get("values"), dict) else {}
                norm_list.append({"record_id": rec_id, "values": values})
            norm_records[slug] = norm_list
        canonical = {
            "schema_version": 1,
            "workspace": raw.get("workspace") or {"id": "imported", "name": "Imported Workspace", "currency": "USD"},
            "objects": objects,
            "records": norm_records,
            "notes": list(raw.get("notes") or []),
            "lists": dict(raw.get("lists") or {}),
        }

    errors = list(_SNAPSHOT_VALIDATOR.iter_errors(canonical))
    if errors:
        raise ValueError(f"Invalid CRM snapshot: {errors[0].message}")

    # Referential integrity: check unique record_ids per object and valid note parent records.
    known_records: set[tuple[str, str]] = set()
    for slug, items in canonical["records"].items():
        if slug not in canonical["objects"]:
            raise ValueError(f"records references undeclared object {slug!r}")
        seen_ids: set[str] = set()
        for rec in items:
            rid = rec.get("record_id")
            if not isinstance(rid, str) or not rid or rid in seen_ids:
                raise ValueError(f"invalid or duplicate record_id {rid!r} in {slug}")
            seen_ids.add(rid)
            known_records.add((slug, rid))

    for note in canonical["notes"]:
        if (note.get("parent_object"), note.get("parent_record_id")) not in known_records:
            raise ValueError(
                f"note {note.get('note_id')!r} references missing record "
                f"{note.get('parent_object')}/{note.get('parent_record_id')}"
            )
    return canonical


def resolve_snapshot_file(snapshot: Path) -> Path:
    snapshot = Path(snapshot)
    if snapshot.is_dir():
        candidate = snapshot / "snapshot.json"
        if candidate.is_file():
            return candidate
        raise ValueError(f"CRM snapshot directory missing snapshot.json: {snapshot}")
    if snapshot.is_file():
        return snapshot
    raise ValueError(f"CRM snapshot path does not exist: {snapshot}")


def export_crm_snapshot(source: Path, out: Path) -> dict[str, Any]:
    """Validate, normalize, and freeze a scrubbed Attio CRM snapshot with SHA-256 manifest."""
    raw_source = Path(source)
    if linked(raw_source):
        raise ValueError("CRM snapshot source must not be a symlink")
    source, out = raw_source.resolve(), Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("CRM snapshot output directory must be empty")

    src_file = resolve_snapshot_file(source)
    canonical = normalize_attio_export(read_json(src_file))
    snap_digest = digest(canonical)
    manifest = {
        "schema_version": 1,
        "digest": snap_digest,
        "data_provenance": "scrubbed-attio-export",
        "counts": {
            "objects": len(canonical["objects"]),
            "records": sum(len(items) for items in canonical["records"].values()),
            "notes": len(canonical["notes"]),
            "lists": len(canonical["lists"]),
        },
    }
    save_json(out / "snapshot.json", canonical)
    save_json(out / "manifest.json", manifest)
    return {"snapshot": str(out), "digest": snap_digest, "counts": manifest["counts"]}


def prepare_crm_manifest(snapshot: Path) -> dict[str, Any]:
    snap_file = resolve_snapshot_file(snapshot)
    canonical = normalize_attio_export(read_json(snap_file))
    return {"digest": digest(canonical), "records": sum(len(v) for v in canonical["records"].values())}


def verify_crm_snapshot(snapshot: Path, manifest: dict[str, Any], expected: str | None = None) -> str:
    snap_file = resolve_snapshot_file(snapshot)
    canonical = normalize_attio_export(read_json(snap_file))
    actual = digest(canonical)
    if manifest.get("digest") != actual or expected not in (None, actual):
        raise ValueError("Frozen CRM snapshot bytes changed after export")
    return actual
