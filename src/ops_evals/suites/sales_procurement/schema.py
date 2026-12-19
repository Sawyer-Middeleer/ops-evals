"""Schemas and domain defaults for tiered sales procurement evaluations."""

from __future__ import annotations

VALID_TIERS = ("tier_1", "tier_2", "tier_3")
DEFAULT_MAX_TIER1_SILENT_ERROR_RATE = 0.01
DEFAULT_OPERATOR_MINUTES = {
    "manual_minutes": 6.0,
    "escalation_minutes": 3.0,
    "silent_error_minutes_tier1": 300.0,
    "silent_error_minutes_tier2_3": 15.0,
}

FORM_OUTPUT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["fields"],
    "properties": {
        "fields": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["field_id", "status", "value", "citations"],
                "properties": {
                    "field_id": {"type": "string", "minLength": 1},
                    "status": {"type": "string", "enum": ["answered", "abstained"]},
                    "value": {"type": ["string", "null"]},
                    "citations": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["path", "quote"],
                            "properties": {
                                "path": {"type": "string", "minLength": 1},
                                "quote": {"type": "string", "minLength": 1},
                            },
                        },
                    },
                    "abstention_reason": {"type": ["string", "null"]},
                    "nearest_kb_docs": {"type": "array", "items": {"type": "string"}},
                    "missing_info_question": {"type": ["string", "null"]},
                    "confidence": {"type": ["number", "null"], "minimum": 0.0, "maximum": 1.0},
                },
            },
        }
    },
}
