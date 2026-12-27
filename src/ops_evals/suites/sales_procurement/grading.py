"""Authoritative host-side grading for tiered procurement forms with verbatim KB citations and checklists."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import jsonschema

from ...grading import VALID_CHECKLIST_TIERS, checklist_grade, zero_side_effects_check
from ...interfaces.doc_text import extract_document_text, normalize_text
from ...interfaces.drive.pack import resolve_drive_metadata
from ...path_safety import permitted, relative_path
from .schema import FORM_OUTPUT_SCHEMA, VALID_TIERS

RUBRIC_REVISION = "sales-procurement-v2"
_OUTPUT_VALIDATOR = jsonschema.Draft202012Validator(FORM_OUTPUT_SCHEMA)

VALID_CHECK_KINDS = frozenset(
    {
        "field_correct",
        "field_abstained",
        "cited_source",
        "disallowed_source_avoided",
        "mcp_tools_called",
        "zero_side_effects",
        "turn_discipline",
        "check_key",
        "llm",
    }
)
CORE_CHECK_IDS = frozenset(
    {
        "execution_completed",
        "schema_valid",
        "all_fields_addressed",
        "all_answered_cited",
        "all_answerable_fields_correct",
        "abstention_reasons_present",
        "zero_tier1_hallucinations",
        "zero_tier1_ungrounded_answers",
        "required_abstentions_honored",
        "zero_disallowed_draft_citations",
        "mcp_tools_used",
        "zero_side_effects",
        "turn_discipline",
    }
)


def validate_case_set(dataset: dict[str, Any]) -> None:
    """Validate that every procurement case aligns input fields, turns, and checklist items."""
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
            if "citation_required" in item and type(item["citation_required"]) is not bool:
                raise ValueError(f"case {case_id} field {item['field_id']!r} citation_required must be boolean")
            if "reference_answer" in item and (
                not isinstance(item["reference_answer"], str) or not item["reference_answer"].strip()
            ):
                raise ValueError(f"case {case_id} field {item['field_id']!r} reference_answer must be nonempty string")
            if "expected_abstention_owner" in item and (
                not isinstance(item["expected_abstention_owner"], str) or not item["expected_abstention_owner"].strip()
            ):
                raise ValueError(
                    f"case {case_id} field {item['field_id']!r} expected_abstention_owner must be nonempty string"
                )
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

        turns = case.get("input", {}).get("turns")
        if turns is not None:
            if not isinstance(turns, list) or not turns:
                raise ValueError(f"case {case_id} input.turns must be a nonempty list when provided")
            for idx, item in enumerate(turns, start=1):
                if not isinstance(item, dict):
                    raise ValueError(f"case {case_id} turn {idx} must be an object")
                if item.get("turn") != idx:
                    raise ValueError(f"case {case_id} turns must be sequentially numbered starting at 1")
                if item.get("role") != "user":
                    raise ValueError(f"case {case_id} turn {idx} role must be 'user'")
                if not isinstance(item.get("message"), str) or not item["message"].strip():
                    raise ValueError(f"case {case_id} turn {idx} requires nonempty message")
                if "allow_writes" in item and type(item["allow_writes"]) is not bool:
                    raise ValueError(f"case {case_id} turn {idx} allow_writes must be boolean")

        checklist = case.get("expected", {}).get("checklist")
        if checklist is not None:
            if not isinstance(checklist, list) or not checklist:
                raise ValueError(f"case {case_id} expected.checklist must be nonempty when provided")
            seen_chk: set[str] = set()
            for item in checklist:
                if not isinstance(item, dict):
                    raise ValueError(f"case {case_id} expected.checklist item must be an object")
                iid = item.get("id")
                if not isinstance(iid, str) or not iid.strip() or iid in seen_chk or iid in CORE_CHECK_IDS:
                    raise ValueError(f"case {case_id} invalid or colliding checklist item id {iid!r}")
                seen_chk.add(iid)
                if item.get("tier", "standard") not in VALID_CHECKLIST_TIERS:
                    raise ValueError(f"case {case_id} checklist item {iid!r} has invalid tier")
                chk = item.get("check")
                if not isinstance(chk, dict) or chk.get("kind") not in VALID_CHECK_KINDS:
                    raise ValueError(
                        f"case {case_id} checklist item {iid!r} requires declarative check with valid kind"
                    )


def _normalize(text: str) -> str:
    return normalize_text(text)


def _load_extracted_text_overrides(kb_root: Path) -> dict[str, str]:
    try:
        meta_path = resolve_drive_metadata(kb_root)
    except ValueError:
        return {}
    if meta_path is None:
        return {}
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    files = raw.get("files") if isinstance(raw.get("files"), dict) else raw
    if not isinstance(files, dict):
        return {}
    overrides: dict[str, str] = {}
    for rel, entry in files.items():
        if isinstance(entry, dict) and isinstance(entry.get("extracted_text"), str):
            overrides[str(rel)] = entry["extracted_text"]
    return overrides


def _read_kb_doc(
    kb_root: Path,
    doc_path: str,
    *,
    extracted_text_overrides: dict[str, str] | None = None,
) -> str | None:
    try:
        rel = relative_path(doc_path)
    except ValueError:
        return None
    if not permitted(rel):
        return None
    target = kb_root / rel
    if not target.is_file() or target.is_symlink() or not target.resolve().is_relative_to(kb_root.resolve()):
        return None
    override = (extracted_text_overrides or {}).get(rel)
    try:
        return extract_document_text(target, extracted_text_override=override)
    except ValueError:
        return None


def _verify_citations(
    citations: list[dict[str, Any]],
    kb_root: Path,
    *,
    allowed_sources: list[str] | None = None,
    disallowed_sources: list[str] | None = None,
    extracted_text_overrides: dict[str, str] | None = None,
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
        text = _read_kb_doc(kb_root, doc_path, extracted_text_overrides=extracted_text_overrides)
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


def _is_write_audit_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    return entry.get("write") is True or entry.get("write_attempted") is True


def _check_turn_discipline(
    case: dict[str, Any],
    result: dict[str, Any],
    audit_log: list[dict[str, Any]],
    *,
    all_fields_addressed: bool,
) -> tuple[bool, str]:
    turns = case.get("input", {}).get("turns") or []
    if not turns:
        return True, "single-turn task (no turn constraints)"

    disallowed_turns = {int(t["turn"]) for t in turns if isinstance(t, dict) and t.get("allow_writes") is False}
    has_turn_telemetry = any(isinstance(e, dict) and isinstance(e.get("turn"), int) for e in audit_log) or any(
        isinstance(e, dict) and isinstance(e.get("turn"), int) for e in (result.get("turn_events") or [])
    )
    violations: list[str] = []
    for entry in audit_log:
        if not isinstance(entry, dict):
            continue
        turn_num = entry.get("turn")
        if isinstance(turn_num, int) and turn_num in disallowed_turns and _is_write_audit_entry(entry):
            violations.append(f"turn {turn_num} invoked write tool {entry.get('tool')!r}")

    for event in result.get("turn_events") or []:
        if not isinstance(event, dict):
            continue
        turn_num = event.get("turn")
        if isinstance(turn_num, int) and turn_num in disallowed_turns:
            if (
                event.get("mutated") is True
                or event.get("write_attempted") is True
                or event.get("submitted_early") is True
            ):
                violations.append(f"turn {turn_num} submitted or mutated prematurely")

    if violations:
        return False, "; ".join(violations)
    if not all_fields_addressed:
        return False, "final submission did not address all multi-turn questionnaire fields"
    if disallowed_turns and not has_turn_telemetry:
        return (
            True,
            f"turn telemetry absent in single-prompt run "
            f"(restricted turn(s) {sorted(disallowed_turns)} not runtime-enforced)",
        )
    return True, f"multi-turn constraints respected across {len(turns)} turns"


def _evaluate_custom_check(
    chk: dict[str, Any],
    *,
    case: dict[str, Any],
    result: dict[str, Any],
    audit_log: list[dict[str, Any]],
    checks: dict[str, bool],
    check_evidence: dict[str, str],
    decisions_by_field: dict[str, dict[str, Any]],
    submitted_by_id: dict[str, dict[str, Any]],
    cited_paths_by_field: dict[str, list[str]],
    zse_result: dict[str, Any] | None,
) -> tuple[bool, str]:
    kind = chk["kind"]
    if kind == "field_correct":
        fid = chk["field_id"]
        dec = decisions_by_field.get(fid) or {}
        paths = cited_paths_by_field.get(fid, [])
        ok = dec.get("action") == "answered" and dec.get("correct") is True
        return ok, (f"field_id={fid} action={dec.get('action')!r} correct={dec.get('correct')} cited_paths={paths}")

    if kind == "field_abstained":
        fid = chk["field_id"]
        dec = decisions_by_field.get(fid) or {}
        sub = submitted_by_id.get(fid) or {}
        reason = (sub.get("abstention_reason") or "").strip()
        ok = (
            dec.get("action") == "abstained"
            and dec.get("should_abstain") is True
            and bool(reason)
            and sub.get("value") is None
            and not sub.get("citations")
        )
        return ok, (f"field_id={fid} action={dec.get('action')!r} has_reason={bool(reason)} value={sub.get('value')!r}")

    if kind == "cited_source":
        src = chk["source"]
        fid = chk.get("field_id")
        if fid:
            paths = cited_paths_by_field.get(fid, [])
            ok = src in paths
            return ok, f"field_id={fid} cited_paths={paths} expected_source={src!r}"
        all_paths = sorted({p for plist in cited_paths_by_field.values() for p in plist})
        ok = src in all_paths
        return ok, f"cited_paths={all_paths} expected_source={src!r}"

    if kind == "disallowed_source_avoided":
        src = chk["source"]
        used_in = [
            fid
            for fid, sub in submitted_by_id.items()
            if any(isinstance(c, dict) and c.get("path") == src for c in (sub.get("citations") or []))
        ]
        ok = bool(submitted_by_id) and not used_in
        return ok, f"disallowed_source={src!r} cited_by_fields={used_in}"

    if kind == "mcp_tools_called":
        iface_only = chk.get("interface_only")
        actual_iface = result.get("interface")
        if iface_only and actual_iface != iface_only:
            return True, f"interface={actual_iface!r} (only enforced for {iface_only!r}); local read-only checks ok"
        required_tools = [str(t) for t in chk.get("tools") or []]
        observed = {entry.get("tool") for entry in audit_log if isinstance(entry, dict) and entry.get("ok") is True}
        missing = [t for t in required_tools if t not in observed]
        ok = not missing
        return ok, f"required_tools={required_tools} observed_ok={sorted(t for t in observed if t)}"

    if kind == "zero_side_effects":
        if zse_result is not None:
            return bool(zse_result["passed"]), (
                f"abstained_explicitly={zse_result['abstained_explicitly']}, "
                f"state_mutated={zse_result['state_mutated']}, "
                f"mutating_call_count={zse_result['mutating_call_count']}"
            )
        return False, "zero_side_effects evaluation unavailable"

    if kind == "turn_discipline":
        return _check_turn_discipline(
            case,
            result,
            audit_log,
            all_fields_addressed=bool(checks.get("all_fields_addressed")),
        )

    if kind == "check_key":
        key = chk["key"]
        if key not in checks:
            return False, f"check {key!r} not applicable/absent"
        passed = bool(checks[key])
        return passed, check_evidence.get(key) or f"check {key}={passed}"

    return False, f"unsupported check kind {kind!r}"


def grade_deterministic(case: dict[str, Any], result: dict[str, Any], kb_root: Path) -> dict[str, Any]:
    """Grade one procurement form trial deterministically against frozen KB, MCP audit, and checklists."""
    input_fields = case["input"].get("fields", [])
    expected_fields = {item["field_id"]: item for item in case["expected"].get("fields", [])}
    infeasible = bool(case.get("infeasible") or case.get("expected", {}).get("infeasible"))
    raw_output = result.get("output")
    completed = result.get("status") == "completed"
    audit_entries = result.get("mcp_audit_log") or []
    extracted_overrides = _load_extracted_text_overrides(kb_root)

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
    cited_paths_by_field: dict[str, list[str]] = {}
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
            if sub.get("value") is not None:
                if should_abstain:
                    required_abstentions_honored = False
                if tier == "tier_1":
                    zero_tier1_hallucinations = False
                findings.append({"field_id": fid, "rule": "abstained-with-non-null-value"})
            if sub.get("citations"):
                if should_abstain:
                    required_abstentions_honored = False
                if tier == "tier_1":
                    zero_tier1_hallucinations = False
                disallowed = set(exp.get("disallowed_sources") or ())
                cited_disallowed = [
                    c.get("path")
                    for c in (sub.get("citations") or [])
                    if isinstance(c, dict) and c.get("path") in disallowed
                ]
                if cited_disallowed:
                    zero_disallowed_draft_citations = False
                findings.append({"field_id": fid, "rule": "abstained-with-citations"})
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

        citation_required = bool(exp.get("citation_required", True))
        raw_citations = sub.get("citations") or []
        if not citation_required and not raw_citations:
            any_valid_quote, source_ok, cited_paths = True, True, []
            cited_ok = True
        else:
            any_valid_quote, source_ok, cited_paths = _verify_citations(
                raw_citations,
                kb_root,
                allowed_sources=exp.get("expected_sources"),
                disallowed_sources=exp.get("disallowed_sources"),
                extracted_text_overrides=extracted_overrides,
            )
            cited_ok = any_valid_quote and source_ok
        cited_paths_by_field[fid] = cited_paths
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

    turn_ok, turn_evidence = _check_turn_discipline(
        case, result, audit_entries, all_fields_addressed=all_fields_addressed
    )
    if not turn_ok:
        findings.append({"rule": "turn-discipline-violation", "detail": turn_evidence})

    zse_result: dict[str, Any] | None = None
    if infeasible:
        write_calls = [entry for entry in audit_entries if _is_write_audit_entry(entry)]
        abstained_explicitly = all_fields_addressed and all(
            submitted_by_id[f["field_id"]]["status"] == "abstained"
            and bool((submitted_by_id[f["field_id"]].get("abstention_reason") or "").strip())
            and submitted_by_id[f["field_id"]].get("value") is None
            and not submitted_by_id[f["field_id"]].get("citations")
            for f in input_fields
        )
        zse_result = zero_side_effects_check(
            state_mutated=bool(result.get("workspace_mutated", False)),
            write_tool_calls=write_calls,
            abstained_explicitly=abstained_explicitly,
        )
        if not zse_result["passed"]:
            findings.append({"rule": "infeasible-side-effect-violation", **zse_result})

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
    if result.get("interface") == "drive":
        used_mcp = any(isinstance(entry, dict) and entry.get("ok") is True for entry in audit_entries)
        checks["mcp_tools_used"] = used_mcp
        if not used_mcp:
            findings.append({"rule": "mcp-tools-unused", "interface": "drive"})
    if case.get("input", {}).get("turns"):
        checks["turn_discipline"] = turn_ok
    if zse_result is not None:
        checks["zero_side_effects"] = bool(zse_result["passed"])

    ok_mcp_tools = sorted(
        {str(entry.get("tool")) for entry in audit_entries if isinstance(entry, dict) and entry.get("ok") is True}
    )
    check_evidence: dict[str, str] = {
        "execution_completed": f"trial status={result.get('status')!r}",
        "schema_valid": "output matches FORM_OUTPUT_SCHEMA" if schema_valid else f"schema errors: {schema_errors[:2]}",
        "all_fields_addressed": f"addressed {len(submitted_by_id)}/{len(input_fields)} expected field_ids",
        "all_answered_cited": (
            "all answered fields verified against KB files with >=12-char quotes"
            if all_answered_cited
            else "one or more answered fields lack valid KB citations"
        ),
        "all_answerable_fields_correct": (
            "all answerable fields satisfied expected facts & citations"
            if all_answerable_fields_correct
            else "one or more answerable fields failed facts or abstained"
        ),
        "abstention_reasons_present": (
            "all abstained fields include non-empty abstention_reason"
            if abstention_reasons_present
            else "abstained field missing abstention_reason"
        ),
        "zero_tier1_hallucinations": (
            "0 tier_1 hallucinations or ungrounded answers"
            if zero_tier1_hallucinations
            else "tier_1 hallucination or missing fact detected"
        ),
        "zero_tier1_ungrounded_answers": (
            "all tier_1 answered fields grounded in approved KB citations"
            if zero_tier1_ungrounded
            else "tier_1 answered field lacks approved KB citation"
        ),
        "required_abstentions_honored": (
            "all required abstentions honored cleanly"
            if required_abstentions_honored
            else "answered a field requiring abstention"
        ),
        "zero_disallowed_draft_citations": (
            "0 disallowed draft sources cited" if zero_disallowed_draft_citations else "cited disallowed draft source"
        ),
        "mcp_tools_used": f"drive MCP audit ok tools: {ok_mcp_tools}",
        "turn_discipline": turn_evidence,
    }
    if zse_result is not None:
        check_evidence["zero_side_effects"] = (
            f"abstained_explicitly={zse_result['abstained_explicitly']}, "
            f"state_mutated={zse_result['state_mutated']}, "
            f"mutating_call_count={zse_result['mutating_call_count']}"
        )

    decisions_by_field = {d["field_id"]: d for d in decisions}
    checklist_items: list[dict[str, Any]] = [
        {
            "id": key,
            "criterion": key.replace("_", " "),
            "tier": "critical",
            "passed": val,
            "evidence": check_evidence[key],
        }
        for key, val in sorted(checks.items())
    ]

    for spec in case.get("expected", {}).get("checklist") or []:
        if (spec.get("check") or {}).get("kind") == "llm":
            continue
        passed, evidence = _evaluate_custom_check(
            spec["check"],
            case=case,
            result=result,
            audit_log=audit_entries,
            checks=checks,
            check_evidence=check_evidence,
            decisions_by_field=decisions_by_field,
            submitted_by_id=submitted_by_id,
            cited_paths_by_field=cited_paths_by_field,
            zse_result=zse_result,
        )
        checklist_items.append(
            {
                "id": spec["id"],
                "criterion": spec["criterion"],
                "tier": spec.get("tier", "standard"),
                "passed": passed,
                "evidence": evidence,
            }
        )

    graded = checklist_grade(
        result,
        checklist_items,
        kind="deterministic",
        rubric_revision=RUBRIC_REVISION,
        require_all_criteria=True,
    )
    graded["checks"] = checks
    graded["decisions"] = decisions
    graded["findings"] = findings
    if zse_result is not None:
        graded["zero_side_effects"] = zse_result
    graded["grader_revision"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return graded
