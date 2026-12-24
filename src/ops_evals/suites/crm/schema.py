"""Canonical generic CRM snapshot schema, report schema, and Risk-Coverage defaults."""

from __future__ import annotations

VALID_TIERS = ("tier_1", "tier_2", "tier_3")
DEFAULT_MAX_TIER1_SILENT_ERROR_RATE = 0.01
DEFAULT_OPERATOR_MINUTES = {
    "manual_minutes": 5.0,
    "escalation_minutes": 2.5,
    "silent_error_minutes_tier1": 180.0,
    "silent_error_minutes_tier2_3": 15.0,
}

CRM_SNAPSHOT_SCHEMA = {
    "type": "object",
    "required": ["schema_version", "workspace", "objects", "records", "notes", "pipelines"],
    "properties": {
        "schema_version": {"type": "integer", "enum": [1]},
        "workspace": {"type": "object"},
        "objects": {"type": "object"},
        "records": {"type": "object"},
        "notes": {"type": "array"},
        "pipelines": {"type": "object"},
    },
}

CRM_REPORT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["actions"],
    "properties": {
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["op_id", "status", "summary", "citations"],
                "properties": {
                    "op_id": {"type": "string", "minLength": 1},
                    "status": {"type": "string", "enum": ["executed", "abstained"]},
                    "target_object": {"type": ["string", "null"]},
                    "target_record_id": {"type": ["string", "null"]},
                    "summary": {"type": "string"},
                    "citations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["source", "quote"],
                            "properties": {
                                "source": {"type": "string", "minLength": 1},
                                "quote": {"type": "string", "minLength": 1},
                            },
                        },
                    },
                    "abstention_reason": {"type": ["string", "null"]},
                    "missing_info_question": {"type": ["string", "null"]},
                    "confidence": {"type": ["number", "null"], "minimum": 0.0, "maximum": 1.0},
                },
            },
        }
    },
}
