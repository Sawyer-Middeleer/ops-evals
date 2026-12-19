"""Shared content-addressed hashing, bounded identifiers, and JSON I/O."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import re
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from enum import Enum
from pathlib import Path

SAFE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


def digest(value: object) -> str:
    """Compute a deterministic SHA-256 hex digest over canonical JSON."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    ).hexdigest()


def safe_id(value: object) -> str:
    """Validate a bounded filesystem-safe identifier."""
    if not isinstance(value, str) or not SAFE_ID_PATTERN.fullmatch(value) or value in (".", ".."):
        raise ValueError("a bounded filesystem-safe identity is required")
    return value


def json_value(value: object) -> object:
    """Serialize public value objects without walking transport internals."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date, Path)):
        return str(value)
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, Mapping):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(item) for item in value]
    if dataclasses.is_dataclass(value):
        return {field.name: json_value(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if hasattr(value, "model_dump"):
        return json_value(value.model_dump(mode="json"))
    return {"unserialized_type": type(value).__name__}


def save_json(path: Path, value: object) -> dict:
    """Write canonical JSON exclusively to a new file and return its digest record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (json.dumps(json_value(value), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    with path.open("xb") as stream:
        stream.write(body)
    return {"path": path.name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}


def read_json(path: Path) -> object:
    """Read UTF-8 JSON from disk."""
    return json.loads(path.read_text(encoding="utf-8"))
