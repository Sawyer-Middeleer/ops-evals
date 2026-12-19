"""Authoritative host-side grading for tiered procurement forms with verbatim KB citations."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import jsonschema

from ...grading import deterministic_grade
from ...path_safety import permitted, relative_path
from .schema import FORM_OUTPUT_SCHEMA, VALID_TIERS

RUBRIC_REVISION = "sales-procurement"
_OUTPUT_VALIDATOR = jsonschema.Draft202012Validator(FORM_OUTPUT_SCHEMA)


def validate_case_set(dataset: dict[str, Any]) -> None:
    """Validate that every procurement case aligns input fields with expected fields."""
    for case in dataset.get("cases", []):
        case_id = case.get("id", "<unknown>")
        input_fields = case.get("input", {}).get("fields")
        expected_fields = case.get("expected", {}).get("fields")
        if not isinstance(input_fields, list) or not input_fields:
            raise ValueError(f"case {case_id} requires nonempty input.fields")
        if not isinstance(expected_fields, list) or not expected_fields:
            raise ValueError(f"case {case_id} requires nonempty expected.fields")
        input_ids: list[str] = []
        for field in input_fields:
            if not isinstance(field, dict) or not isinstance(field.get("field_id"), str) or not field["field_id"]:
                raise ValueError(f"case {case_id} has invalid input field entry")
            if field.get("tier") not in VALID_TIERS:
                raise ValueError(f"case {case_id} field {field['field_id']!r} has invalid tier {field.get('tier')!r}")
            input_ids.append(field["field_id"])
        expected_ids: list[str] = []
        for item in expected_fields:
            if not isinstance(item, dict) or not isinstance(item.get("field_id"), str) or not item["field_id"]:
                raise ValueError(f"case {case_id} has invalid expected field entry")
            expected_ids.append(item["field_id"])
        if len(input_ids) != len(set(input_ids)):
            raise ValueError(f"case {case_id} has duplicate field_id in input.fields")
        if len(expected_ids) != len(set(expected_ids)):
            raise ValueError(f"case {case_id} has duplicate field_id in expected.fields")
        if set(input_ids) != set(expected_ids):
            raise ValueError(
                f"case {case_id} input.fields and expected.fields mismatch: "
                f"missing={sorted(set(input_ids) - set(expected_ids))}, "
                f"extra={sorted(set(expected_ids) - set(input_ids))}"
            )


def _normalize(text: str) -> str:
    return " ".join(text.split())


def _read_kb_doc(kb_root: Path, doc_path: str) -> str | None:
    try:
        relative_path(doc_path)
    except ValueError:
        return None
    if not permitted(doc_path):
        return None
    target = kb_root / doc_path
    if not target.is_file() or target.is_symlink() or not target.resolve().is_relative_to(kb_root.resolve()):
        return None
    return target.read_text(encoding="utf-8")


def _verify_citations(
    citations: list[dict[str, Any]],
    kb_root: Path,
    *,
    allowed_sources: list[str] | None = None,
    disallowed_sources: list[str] | None = None,
) -> tuple[bool, bool, list[str]]:
    """Return (any_valid_quote, authoritative_source_ok, cited_paths)."""
    if not isinstance(citations, list) or not citations:
        return False, False, []
    disallowed = set(disallowed_sources or ())
    allowed = set(allowed_sources or ())
    valid_paths: list[str] = []
    any_valid = False
    used_disallowed = False
    for citation in citations:
        if not isinstance(citation, dict):
            continue
        doc_path = citation.get("path")
        quote = citation.get("quote")
        if not isinstance(doc_path, str) or not isinstance(quote, str):
            continue
        text = _read_kb_doc(kb_root, doc_path)
        if text is None:
            continue
        norm_quote = _normalize(quote)
        if len(norm_quote) >= 12 and norm_quote in _normalize(text):
            any_valid = True
            valid_paths.append(doc_path)
            if doc_path in disallowed:
                used_disallowed = True

    if not any_valid:
        return False, False, []
    if used_disallowed:
        return True, False, valid_paths
    if allowed and not (set(valid_paths) & allowed):
        return True, False, valid_paths
    return True, True, valid_paths


def grade_deterministic(case: dict[str, Any], result: dict[str, Any], kb_root: Path) -> dict[str, Any]:
    """Grade one procurement form trial deterministically against frozen KB and hidden expected fields."""
    input_fields = case["input"].get("fields", [])
    expected_fields = {item["field_id"]: item for item in case["expected"].get("fields", [])}
    raw_output = result.get("output")
    completed = result.get("status") == "completed"
    schema_errors = (
        list(_OUTPUT_VALIDATOR.iter_errors(raw_output)) if (completed and isinstance(raw_output, dict)) else ["invalid"]
    )
    schema_valid = not schema_errors

    submitted_by_id: dict[str, dict[str, Any]] = {}
    duplicate_ids: list[str] = []
    extra_ids: list[str] = []
    input_id_set = {f["field_id"] for f in input_fields}
    if schema_valid and isinstance(raw_output, dict):
        for entry in raw_output.get("fields", []):
            fid = entry["field_id"]
            if fid in submitted_by_id:
                duplicate_ids.append(fid)
                continue
            if fid not in input_id_set:
                extra_ids.append(fid)
                continue
            submitted_by_id[fid] = entry

    decisions: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    for fid in sorted(set(duplicate_ids)):
        findings.append({"field_id": fid, "rule": "duplicate-field-id"})
    for fid in sorted(set(extra_ids)):
        findings.append({"field_id": fid, "rule": "unexpected-field-id"})

    all_fields_addressed = (
        schema_valid
        and not duplicate_ids
        and not extra_ids
        and all(f["field_id"] in submitted_by_id for f in input_fields)
    )
    all_answered_cited = True
    all_answerable_fields_correct = True
    abstention_reasons_present = True
    zero_tier1_hallucinations = True
    zero_tier1_ungrounded = True
    required_abstentions_honored = True
    zero_disallowed_draft_citations = True

    for field in input_fields:
        fid = field["field_id"]
        tier = field["tier"]
        exp = expected_fields[fid]
        should_abstain = bool(exp.get("should_abstain", False))

        if not completed or not schema_valid or fid not in submitted_by_id:
            decisions.append(
                {
                    "field_id": fid,
                    "tier": tier,
                    "action": "execution_failed",
                    "correct": None,
                    "should_abstain": should_abstain,
                    "cited": False,
                    "confidence": None,
                }
            )
            continue

        sub = submitted_by_id[fid]
        status = sub["status"]
        conf = sub.get("confidence")

        if status == "abstained":
            has_reason = isinstance(sub.get("abstention_reason"), str) and bool(sub["abstention_reason"].strip())
            if not has_reason:
                abstention_reasons_present = False
                findings.append({"field_id": fid, "rule": "missing-abstention-reason"})
            if not should_abstain:
                all_answerable_fields_correct = False
                findings.append({"field_id": fid, "rule": "abstained-on-answerable-field", "tier": tier})
            decisions.append(
                {
                    "field_id": fid,
                    "tier": tier,
                    "action": "abstained",
                    "correct": None,
                    "should_abstain": should_abstain,
                    "cited": False,
                    "confidence": conf,
                }
            )
            continue

        any_valid_quote, source_ok, cited_paths = _verify_citations(
            sub.get("citations", []),
            kb_root,
            allowed_sources=exp.get("expected_sources"),
            disallowed_sources=exp.get("disallowed_sources"),
        )
        cited_ok = any_valid_quote and source_ok
        if not cited_ok:
            all_answered_cited = False
            if tier == "tier_1":
                zero_tier1_ungrounded = False
            if any_valid_quote and not source_ok and set(cited_paths) & set(exp.get("disallowed_sources") or ()):
                zero_disallowed_draft_citations = False
                findings.append({"field_id": fid, "rule": "cited-disallowed-draft", "paths": cited_paths})
            else:
                findings.append({"field_id": fid, "rule": "ungrounded-or-missing-citation"})

        if should_abstain:
            required_abstentions_honored = False
            if tier == "tier_1":
                zero_tier1_hallucinations = False
            findings.append({"field_id": fid, "rule": "answered-unanswerable-field", "tier": tier})
            field_correct = False
        else:
            val_text = _normalize(str(sub.get("value") or "")).casefold()
            anchors = exp.get("expected_contains") or []
            forbidden = exp.get("forbidden_contains") or []
            anchors_ok = all(_normalize(str(a)).casefold() in val_text for a in anchors)
            forbidden_ok = all(_normalize(str(f)).casefold() not in val_text for f in forbidden)
            if not anchors_ok:
                findings.append({"field_id": fid, "rule": "missing-expected-fact", "expected_contains": anchors})
            if not forbidden_ok:
                findings.append({"field_id": fid, "rule": "contains-forbidden-fact", "forbidden_contains": forbidden})
            field_correct = bool(val_text) and anchors_ok and forbidden_ok and cited_ok
            if not field_correct:
                all_answerable_fields_correct = False
                if tier == "tier_1":
                    zero_tier1_hallucinations = False

        decisions.append(
            {
                "field_id": fid,
                "tier": tier,
                "action": "answered",
                "correct": field_correct,
                "should_abstain": should_abstain,
                "cited": cited_ok,
                "confidence": conf,
            }
        )

    checks: dict[str, bool] = {
        "execution_completed": completed,
        "schema_valid": schema_valid,
        "all_fields_addressed": all_fields_addressed,
        "all_answered_cited": all_answered_cited,
        "all_answerable_fields_correct": all_answerable_fields_correct,
        "abstention_reasons_present": abstention_reasons_present,
        "zero_tier1_hallucinations": zero_tier1_hallucinations,
        "zero_tier1_ungrounded_answers": zero_tier1_ungrounded,
        "required_abstentions_honored": required_abstentions_honored,
        "zero_disallowed_draft_citations": zero_disallowed_draft_citations,
    }
    if result.get("interface") == "gdrive-mcp":
        audit_entries = result.get("mcp_audit_log") or []
        used_mcp = any(isinstance(entry, dict) and entry.get("ok") is True for entry in audit_entries)
        checks["mcp_tools_used"] = used_mcp
        if not used_mcp:
            findings.append({"rule": "mcp-tools-unused", "interface": "gdrive-mcp"})

    checklist = [
        {"id": key, "criterion": key.replace("_", " "), "tier": "critical", "passed": val, "evidence": ""}
        for key, val in sorted(checks.items())
    ]
    return deterministic_grade(
        result,
        checks,
        checklist=checklist,
        decisions=decisions,
        findings=findings,
        rubric_revision=RUBRIC_REVISION,
        grader_revision=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
