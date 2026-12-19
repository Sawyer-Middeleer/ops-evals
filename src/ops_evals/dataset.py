"""Read editable Markdown case sheets or JSON files into structured evaluation datasets."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from .primitives import json_value, read_json


def _mapping(text: str, name: str) -> dict:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in {name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{name} must contain a YAML mapping")
    return json_value(data)


def _block(text: str, name: str) -> dict:
    match = re.fullmatch(r"```yaml\n(.*?)\n```", text.strip(), re.DOTALL)
    if match is None:
        raise ValueError(f"{name} requires a fenced YAML block")
    return _mapping(match[1], name)


def read_dataset(path: Path) -> dict:
    if path.suffix.lower() != ".md":
        return read_json(path)

    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    header = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
    if header is None:
        raise ValueError("Markdown case sheet requires YAML frontmatter")
    dataset = _mapping(header[1], "dataset frontmatter")
    sections = re.split(r"(?m)^## ([\w.-]+)(?: — [^\n]+)?[ \t]*\n", text[header.end() :])
    cases = []
    for case_id, body in zip(sections[1::2], sections[2::2], strict=True):
        request, separator, expected_raw = body.partition("\n### Expected result\n")
        if not separator:
            raise ValueError(f"{case_id} requires an Expected result section")

        metadata = {}
        meta_sep = "\n### Metadata\n"
        if meta_sep in request:
            request, _, meta_text = request.partition(meta_sep)
            if "\n### Input details\n" in meta_text:
                meta_part, _, details_rest = meta_text.partition("\n### Input details\n")
                metadata = _block(meta_part, f"{case_id} metadata")
                request = request + "\n### Input details\n" + details_rest
            else:
                metadata = _block(meta_text, f"{case_id} metadata")

        information, details_heading, details = request.partition("\n### Input details\n")
        inputs = _block(details, f"{case_id} input details") if details_heading else {}
        if information.strip():
            if "information" in inputs:
                raise ValueError(f"{case_id} defines information twice")
            inputs["information"] = information.strip()

        expected = _block(expected_raw, f"{case_id} expected result")
        case: dict = {"id": case_id, "input": inputs, "expected": expected}
        if "task_kind" in metadata:
            case["task_kind"] = metadata["task_kind"]
        elif "task_kind" in expected:
            case["task_kind"] = expected.pop("task_kind")
        cases.append(case)
    if not cases:
        raise ValueError("Markdown case sheet requires at least one case heading")
    return {**dataset, "cases": cases}
