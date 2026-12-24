"""Immutable canonical CRM snapshot export, normalization, and verification."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jsonschema

from ...interfaces.crm.store import normalize_crm_export
from ...path_safety import linked
from ...primitives import digest, read_json, save_json
from .schema import CRM_SNAPSHOT_SCHEMA

_SNAPSHOT_VALIDATOR = jsonschema.Draft202012Validator(CRM_SNAPSHOT_SCHEMA)


def normalize_crm_snapshot(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize and validate a canonical CRM snapshot or external export."""
    canonical = normalize_crm_export(raw)
    errors = list(_SNAPSHOT_VALIDATOR.iter_errors(canonical))
    if errors:
        raise ValueError(f"Invalid CRM snapshot: {errors[0].message}")

    known_records: set[tuple[str, str]] = {
        (slug, rec["record_id"]) for slug, items in canonical["records"].items() for rec in items
    }
    for p_slug, p_def in canonical["pipelines"].items():
        parent_obj = p_def["parent_object"]
        for entry in p_def.get("entries") or []:
            if (parent_obj, entry["parent_record_id"]) not in known_records:
                raise ValueError(
                    f"pipeline {p_slug!r} entry {entry.get('entry_id')!r} references missing "
                    f"record {parent_obj}/{entry.get('parent_record_id')}"
                )
    return canonical


def resolve_snapshot_file(snapshot: Path) -> Path:
    snapshot = Path(snapshot)
    if linked(snapshot):
        raise ValueError(f"CRM snapshot path must not be a symlink: {snapshot}")
    if snapshot.is_dir():
        candidate = snapshot / "snapshot.json"
        if linked(candidate):
            raise ValueError(f"CRM snapshot file must not be a symlink: {candidate}")
        if candidate.is_file():
            return candidate
        raise ValueError(f"CRM snapshot directory missing snapshot.json: {snapshot}")
    if snapshot.is_file():
        return snapshot
    raise ValueError(f"CRM snapshot path does not exist: {snapshot}")


def export_crm_snapshot(source: Path, out: Path) -> dict[str, Any]:
    """Validate, normalize, and freeze a scrubbed CRM snapshot with SHA-256 manifest."""
    raw_source = Path(source)
    if linked(raw_source):
        raise ValueError("CRM snapshot source must not be a symlink")
    source, out = raw_source.resolve(), Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("CRM snapshot output directory must be empty")

    src_file = resolve_snapshot_file(source)
    canonical = normalize_crm_snapshot(read_json(src_file))
    snap_digest = digest(canonical)
    manifest = {
        "schema_version": 1,
        "digest": snap_digest,
        "data_provenance": "scrubbed-crm-export",
        "counts": {
            "objects": len(canonical["objects"]),
            "records": sum(len(items) for items in canonical["records"].values()),
            "notes": len(canonical["notes"]),
            "pipelines": len(canonical["pipelines"]),
        },
    }
    save_json(out / "snapshot.json", canonical)
    save_json(out / "manifest.json", manifest)
    return {"snapshot": str(out), "digest": snap_digest, "counts": manifest["counts"]}


def prepare_crm_manifest(snapshot: Path) -> dict[str, Any]:
    snap_file = resolve_snapshot_file(snapshot)
    canonical = normalize_crm_snapshot(read_json(snap_file))
    return {"digest": digest(canonical), "records": sum(len(v) for v in canonical["records"].values())}


def verify_crm_snapshot(snapshot: Path, manifest: dict[str, Any], expected: str | None = None) -> str:
    snap_file = resolve_snapshot_file(snapshot)
    canonical = normalize_crm_snapshot(read_json(snap_file))
    actual = digest(canonical)
    if manifest.get("digest") != actual or expected not in (None, actual):
        raise ValueError("Frozen CRM snapshot bytes changed after export")
    return actual
