"""Canonical generic CRM snapshot schema, report schema, and Risk-Coverage defaults."""

from __future__ import annotations

from ...metrics import DEFAULT_MAX_TIER1_SILENT_ERROR_RATE as DEFAULT_MAX_TIER1_SILENT_ERROR_RATE
from ...metrics import VALID_TIERS as VALID_TIERS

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
                "allOf": [
                    {
                        "if": {"properties": {"status": {"const": "abstained"}}},
                        "then": {
                            "required": ["abstention_reason"],
                            "properties": {
                                "abstention_reason": {"type": "string", "minLength": 1},
                                "citations": {"maxItems": 0},
                            },
                        },
                    },
                    {
                        "if": {"properties": {"status": {"const": "executed"}}},
                        "then": {
                            "properties": {
                                "citations": {"minItems": 1},
                            },
                        },
                    },
                ],
            },
        }
    },
}
