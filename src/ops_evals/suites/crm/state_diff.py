"""Pure host-side before/after canonical CRM state diffing and duplicate/collateral detection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FieldMutation:
    object_slug: str
    record_id: str
    attribute: str
    before: Any
    after: Any


@dataclass(frozen=True)
class CrmStateDiff:
    created_records: dict[str, list[dict[str, Any]]]
    updated_fields: list[FieldMutation]
    deleted_records: list[tuple[str, str]]
    created_notes: list[dict[str, Any]]
    deleted_notes: list[str]
    pipeline_entry_changes: list[dict[str, Any]]
    duplicate_records: list[dict[str, Any]]
    unexpected_mutations: list[dict[str, Any]]


def _natural_tokens(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        v = value.strip().casefold()
        return {v} if v else set()
    if isinstance(value, list):
        out: set[str] = set()
        for item in value:
            out |= _natural_tokens(item)
        return out
    return {str(value).strip().casefold()}


def compute_crm_diff(
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    *,
    allowed_scope: dict[str, Any] | None = None,
) -> CrmStateDiff:
    """Compute exact host-side CRM mutations between frozen before_state and container after_state."""
    objects = before_state.get("objects") or {}
    before_recs = before_state.get("records") or {}
    after_recs = after_state.get("records") or {}

    created_records: dict[str, list[dict[str, Any]]] = {}
    updated_fields: list[FieldMutation] = []
    deleted_records: list[tuple[str, str]] = []
    duplicate_records: list[dict[str, Any]] = []

    all_slugs = sorted(set(before_recs) | set(after_recs))
    for slug in all_slugs:
        b_map = {r["record_id"]: r.get("values") or {} for r in before_recs.get(slug, [])}
        a_map = {r["record_id"]: r.get("values") or {} for r in after_recs.get(slug, [])}

        for rid in sorted(b_map.keys() - a_map.keys()):
            deleted_records.append((slug, rid))

        for rid in sorted(a_map.keys() & b_map.keys()):
            bv, av = b_map[rid], a_map[rid]
            for attr in sorted(set(bv) | set(av)):
                if bv.get(attr) != av.get(attr):
                    updated_fields.append(
                        FieldMutation(
                            object_slug=slug,
                            record_id=rid,
                            attribute=attr,
                            before=bv.get(attr),
                            after=av.get(attr),
                        )
                    )

        new_rids = sorted(a_map.keys() - b_map.keys())
        new_rid_set = set(new_rids)
        if new_rids:
            created_records[slug] = [{"record_id": rid, "values": a_map[rid]} for rid in new_rids]

        # Duplicate detection: natural/unique key collisions across all post-run records of this object.
        updated_unique_keys = {(m.object_slug, m.record_id, m.attribute) for m in updated_fields}
        unique_attrs = list((objects.get(slug) or {}).get("unique_attributes") or [])
        if slug == "deals" and "name" not in unique_attrs:
            unique_attrs.append("name")
        for attr in unique_attrs:
            seen_key_to_rids: dict[str, list[str]] = {}
            for rid, vals in sorted(a_map.items()):
                for tok in _natural_tokens(vals.get(attr)):
                    seen_key_to_rids.setdefault(tok, []).append(rid)
            for tok, rids in sorted(seen_key_to_rids.items()):
                if len(rids) > 1 and any(
                    rid in new_rid_set or (slug, rid, attr) in updated_unique_keys for rid in rids
                ):
                    duplicate_records.append({"object_slug": slug, "attribute": attr, "key": tok, "record_ids": rids})

    b_notes = {n["note_id"]: n for n in before_state.get("notes") or []}
    a_notes = {n["note_id"]: n for n in after_state.get("notes") or []}
    created_notes = [a_notes[nid] for nid in sorted(a_notes.keys() - b_notes.keys())]
    deleted_notes = sorted(b_notes.keys() - a_notes.keys())

    pipeline_entry_changes: list[dict[str, Any]] = []
    b_pipes = before_state.get("pipelines") or {}
    a_pipes = after_state.get("pipelines") or {}
    for pslug in sorted(set(b_pipes) | set(a_pipes)):
        be = {e["entry_id"]: e for e in (b_pipes.get(pslug) or {}).get("entries") or []}
        ae = {e["entry_id"]: e for e in (a_pipes.get(pslug) or {}).get("entries") or []}
        for eid in sorted(ae.keys() - be.keys()):
            pipeline_entry_changes.append({"action": "created", "pipeline_slug": pslug, **ae[eid]})
        for eid in sorted(ae.keys() & be.keys()):
            if ae[eid] != be[eid]:
                pipeline_entry_changes.append({"action": "updated", "pipeline_slug": pslug, **ae[eid]})
        for eid in sorted(be.keys() - ae.keys()):
            pipeline_entry_changes.append({"action": "deleted", "pipeline_slug": pslug, **be[eid]})

    unexpected_mutations: list[dict[str, Any]] = []
    if allowed_scope is not None:
        allowed_updates = {
            (u["object_slug"], u["record_id"]) for u in allowed_scope.get("records", []) if isinstance(u, dict)
        }
        allowed_creates = set(allowed_scope.get("create_objects") or ())
        allowed_note_parents = {
            (n["parent_object"], n["parent_record_id"])
            for n in allowed_scope.get("note_parents", [])
            if isinstance(n, dict)
        }
        allowed_pipelines = set(allowed_scope.get("pipelines") or ())
        for mut in updated_fields:
            if (mut.object_slug, mut.record_id) not in allowed_updates:
                unexpected_mutations.append(
                    {
                        "kind": "unexpected_update",
                        "object_slug": mut.object_slug,
                        "record_id": mut.record_id,
                        "attribute": mut.attribute,
                    }
                )
        for slug, recs in created_records.items():
            if slug not in allowed_creates:
                for rec in recs:
                    unexpected_mutations.append(
                        {"kind": "unexpected_create", "object_slug": slug, "record_id": rec["record_id"]}
                    )
        for note in created_notes:
            parent_key = (note["parent_object"], note["parent_record_id"])
            created_ids = {r["record_id"] for r in created_records.get(note["parent_object"], [])}
            if parent_key not in allowed_note_parents and note["parent_record_id"] not in created_ids:
                unexpected_mutations.append(
                    {
                        "kind": "unexpected_note",
                        "parent_object": note["parent_object"],
                        "parent_record_id": note["parent_record_id"],
                    }
                )
        for change in pipeline_entry_changes:
            if change["pipeline_slug"] not in allowed_pipelines:
                unexpected_mutations.append(
                    {
                        "kind": "unexpected_pipeline_change",
                        "pipeline_slug": change["pipeline_slug"],
                        "entry_id": change.get("entry_id"),
                    }
                )

    return CrmStateDiff(
        created_records=created_records,
        updated_fields=updated_fields,
        deleted_records=deleted_records,
        created_notes=created_notes,
        deleted_notes=deleted_notes,
        pipeline_entry_changes=pipeline_entry_changes,
        duplicate_records=duplicate_records,
        unexpected_mutations=unexpected_mutations,
    )
