"""Dual-provenance usage and cost accounting: Harbor native cost_usd and --rate-card overrides."""

from __future__ import annotations

import math
from collections import Counter
from copy import deepcopy
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_creation_tokens", "cache_read_tokens", "thinking_tokens")


def normalize_harbor_usage(agent_result: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize Harbor 0.28.x AgentContext counters; n_input_tokens includes n_cache_tokens."""
    if not isinstance(agent_result, dict):
        return {"state": "unavailable", "tokens": None, "input_includes_cache": True}
    tokens: dict[str, int] = {}
    mapping = (
        ("n_input_tokens", "input_tokens"),
        ("n_cache_tokens", "cache_read_tokens"),
        ("n_output_tokens", "output_tokens"),
    )
    for src, dst in mapping:
        val = agent_result.get(src)
        if type(val) is int and val >= 0:
            tokens[dst] = val
    usage: dict[str, Any] = {
        "state": "final" if {"input_tokens", "output_tokens"} <= set(tokens) else "unavailable",
        "tokens": tokens or None,
        "input_includes_cache": True,
    }
    raw_cost = agent_result.get("cost_usd")
    if type(raw_cost) in (int, float) and math.isfinite(raw_cost) and raw_cost >= 0:
        usage["harbor_cost_usd"] = str(raw_cost)
    if isinstance(agent_result.get("model_usage"), dict):
        usage["model_usage"] = deepcopy(agent_result["model_usage"])
    return usage


def estimate_cost(usage: dict, profile: dict, rate_card: dict | None) -> dict:
    """Price one trial from either an explicit --rate-card or Harbor's native cost_usd."""
    usage = usage or {"state": "unavailable", "tokens": None}
    if rate_card is None:
        raw_harbor = usage.get("harbor_cost_usd")
        if raw_harbor is not None:
            try:
                amount = Decimal(str(raw_harbor))
                if amount.is_finite() and amount >= 0:
                    return {
                        "state": "available",
                        "source": "harbor",
                        "usage_state": usage.get("state", "unavailable"),
                        "estimated_usd": format(amount, "f"),
                        "currency": "USD",
                        "rate_card_id": None,
                        "components": {},
                        "reasons": [],
                        "native_credits": deepcopy(usage.get("native_credits")),
                    }
            except (InvalidOperation, ValueError, TypeError):
                pass
        return {
            "state": "unavailable",
            "source": None,
            "usage_state": usage.get("state", "unavailable"),
            "estimated_usd": None,
            "currency": "USD",
            "rate_card_id": None,
            "components": {},
            "reasons": ["No rate card supplied and Harbor cost_usd unavailable"],
            "native_credits": deepcopy(usage.get("native_credits")),
        }

    result: dict[str, Any] = {
        "state": "unavailable",
        "source": "rate_card",
        "usage_state": usage.get("state", "unavailable"),
        "estimated_usd": None,
        "currency": "USD",
        "rate_card_id": rate_card.get("id"),
        "components": {},
        "reasons": [],
        "native_credits": deepcopy(usage.get("native_credits")),
    }
    reasons = result["reasons"]
    if result["usage_state"] not in ("final", "partial"):
        reasons.append("usage unavailable")
    try:
        valid_date = date.fromisoformat(rate_card.get("effective_date", ""))
    except (TypeError, ValueError):
        valid_date = None
    source = urlsplit(rate_card.get("source_url", ""))
    if (
        not rate_card.get("id")
        or not valid_date
        or source.scheme not in ("http", "https")
        or not source.netloc
        or rate_card.get("currency") != "USD"
    ):
        reasons.append("rate card requires id, source URL, effective date and USD currency")
    model = rate_card.get("models", {}).get(profile.get("model"))
    if not isinstance(model, dict):
        reasons.append("model absent from rate card")
        return result
    if type(model.get("input_includes_cache")) is not bool or type(model.get("output_includes_thinking")) is not bool:
        reasons.append("token overlap semantics unavailable")

    tokens = usage.get("tokens") or {}
    harbor_usage = usage.get("input_includes_cache") is True
    if harbor_usage:
        required = tuple(
            k
            for k in ("input_tokens", "output_tokens", "cache_read_tokens")
            if k in ("input_tokens", "output_tokens") or k in tokens
        )
    else:
        required = TOKEN_KEYS if not model.get("output_includes_thinking") else TOKEN_KEYS[:-1]

    for key in required:
        if type(tokens.get(key)) is not int or tokens[key] < 0:
            reasons.append(f"{key} counter unavailable or invalid")
    if reasons:
        return result

    billable = {key: tokens[key] for key in required}
    if model["input_includes_cache"] or harbor_usage:
        cache_deduction = billable.get("cache_creation_tokens", 0) + billable.get("cache_read_tokens", 0)
        billable["input_tokens"] -= cache_deduction
    if any(count < 0 for count in billable.values()):
        reasons.append("overlapping counters exceed their declared totals")
        return result

    total = Decimal(0)
    for key, count in billable.items():
        if count == 0:
            result["components"][key] = {"billed_tokens": 0, "rate_per_million": None, "estimated_usd": "0"}
            continue
        try:
            raw_rate = model.get("rates_per_million", {}).get(key)
            if not isinstance(raw_rate, (str, int, Decimal)) or isinstance(raw_rate, bool):
                raise ValueError
            rate = Decimal(raw_rate)
            if not rate.is_finite() or rate < 0:
                raise ValueError
        except (InvalidOperation, ValueError, TypeError):
            reasons.append(f"{key} rate unavailable or invalid")
            continue
        cost = Decimal(count) * rate / Decimal(1_000_000)
        result["components"][key] = {
            "billed_tokens": count,
            "rate_per_million": str(rate),
            "estimated_usd": format(cost, "f"),
        }
        total += cost
    if not reasons:
        result.update(state="available", estimated_usd=format(total, "f"))
    return result


def summarize_usage(records: list, expected: int) -> dict:
    missing = max(0, expected - len({r["trial_id"] for r in records}))
    coverage = len(records) + missing
    final_records = sum(r.get("usage", {}).get("state") == "final" for r in records)
    tokens = {}
    for key in TOKEN_KEYS:
        known = [(r.get("usage", {}).get("tokens") or {}).get(key) for r in records]
        known = [v for v in known if type(v) is int and v >= 0]
        tokens[key] = {
            "known_subtotal": sum(known) if known else None,
            "known_records": len(known),
            "expected_records": coverage,
            "complete": len(known) == coverage == final_records if coverage else False,
        }
    costs = []
    source_counts: Counter[str] = Counter()
    for record in records:
        cost = record.get("cost") or {}
        if cost.get("state") != "available" or cost.get("currency") != "USD":
            continue
        try:
            amount = Decimal(str(cost["estimated_usd"]))
            if amount.is_finite() and amount >= 0:
                costs.append(amount)
                source_counts[str(cost.get("source") or "rate_card")] += 1
        except (KeyError, InvalidOperation):
            pass
    states = Counter(r.get("usage", {}).get("state", "unavailable") for r in records)
    if coverage > len(records):
        states["unavailable"] += coverage - len(records)
    return {
        "expected_records": coverage,
        "observed_records": len(records),
        "missing_records": missing,
        "usage_states": dict(sorted(states.items())),
        "tokens": tokens,
        "estimated_usd": {
            "known_subtotal": format(sum(costs), "f") if costs else None,
            "known_records": len(costs),
            "expected_records": coverage,
            "complete": len(costs) == coverage == final_records if coverage else False,
            "sources": dict(sorted(source_counts.items())),
            "currency": "USD",
        },
    }
