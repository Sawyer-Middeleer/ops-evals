"""Schemas and domain defaults for tiered sales procurement evaluations."""

from __future__ import annotations

from ...metrics import DEFAULT_MAX_TIER1_SILENT_ERROR_RATE as DEFAULT_MAX_TIER1_SILENT_ERROR_RATE
from ...metrics import VALID_TIERS as VALID_TIERS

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
                "allOf": [
                    {
                        "if": {"properties": {"status": {"const": "abstained"}}},
                        "then": {
                            "required": ["abstention_reason"],
                            "properties": {
                                "value": {"type": "null"},
                                "citations": {"maxItems": 0},
                                "abstention_reason": {"type": "string", "minLength": 1},
                            },
                        },
                    },
                    {
                        "if": {"properties": {"status": {"const": "answered"}}},
                        "then": {
                            "properties": {
                                "value": {"type": "string", "minLength": 1},
                                "citations": {"minItems": 1},
                            },
                        },
                    },
                ],
            },
        }
    },
}
