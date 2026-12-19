"""Tests for matrix planning, skill hashing, metrics, profile comparison deltas, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops_evals import cli
from ops_evals.accounting import estimate_cost, normalize_harbor_usage
from ops_evals.metrics import (
    capability_vs_regression,
    checklist_summary,
    judge_calibration,
    pass_at_k,
    pass_pow_k,
    risk_coverage,
)
from ops_evals.planning import plan_experiment
from ops_evals.registry import InterfaceRegistry, SuiteRegistry
from ops_evals.reporting import summarize, write_summary
from ops_evals.suite import EvaluationSuite


class _DummySuite(EvaluationSuite):
    workflow = "dummy-ops"
    interfaces = ("local-files", "gdrive-mcp")
    default_interface = "local-files"
    supports_oracle = True
    default_judge = "deterministic"

    def needs_judgment(self, case):
        return False

    def compare_metrics(self, baseline, candidate):
        return {"custom_delta": (candidate.get("passed") or 0) - (baseline.get("passed") or 0)}


def test_matrix_expansion_and_skill_digest_sensitivity(tmp_path: Path):
    skill_v1 = tmp_path / "skills" / "v1"
    skill_v2 = tmp_path / "skills" / "v2"
    skill_v1.mkdir(parents=True)
    skill_v2.mkdir(parents=True)
    (skill_v1 / "SKILL.md").write_text("# Skill v1\n", encoding="utf-8")
    (skill_v2 / "SKILL.md").write_text("# Skill v2\n", encoding="utf-8")

    dataset = {
        "schema_version": 2,
        "id": "ds",
        "split": "dev",
        "cases": [{"id": "c1", "task_kind": "regression", "input": {}, "expected": {}}],
    }
    experiment = {
        "schema_version": 2,
        "id": "matrix-exp",
        "workflow": "dummy-ops",
        "workflow_revision": "rev1",
        "grader_revision": "rev1",
        "runner": "harbor",
        "interface": "gdrive-mcp",
        "baseline_profile_id": "opus-high__skill-v1",
        "matrix": {
            "models": [
                {
                    "id": "opus-high",
                    "agent": "claude-code",
                    "model": "anthropic/claude-opus-4-6",
                    "reasoning_effort": "high",
                },
                {
                    "id": "sonnet-med",
                    "agent": "claude-code",
                    "model": "anthropic/claude-sonnet-4-6",
                    "reasoning_effort": "medium",
                },
            ],
            "skill_variants": [
                {"id": "skill-v1", "skills": ["skills/v1"]},
                {"id": "skill-v2", "skills": ["skills/v2"]},
            ],
        },
        "repetitions": 2,
        "seed": 7,
        "timeout_seconds": 120,
        "concurrency": 2,
    }
    corpus = {"digest": "a" * 64}
    suite = _DummySuite()
    suite.source_dir = tmp_path
    suite.prompt_dir = tmp_path

    plan1 = plan_experiment(experiment, dataset, corpus, suite=suite, skill_base_dir=tmp_path)
    assert len(plan1["experiment"]["profiles"]) == 4
    assert plan1["expected_trial_count"] == 8
    assert set(plan1["skill_digests"]) == {"skills/v1", "skills/v2"}
    p_s2 = next(p for p in plan1["experiment"]["profiles"] if p["id"] == "sonnet-med__skill-v2")
    assert p_s2["tags"] == {"model_group": "sonnet-med", "skill_variant": "skill-v2"}

    # Editing SKILL.md in place must change skill_digests and plan_id.
    (skill_v2 / "SKILL.md").write_text("# Skill v2 revised\n", encoding="utf-8")
    plan2 = plan_experiment(experiment, dataset, corpus, suite=suite, skill_base_dir=tmp_path)
    assert plan2["skill_digests"]["skills/v2"] != plan1["skill_digests"]["skills/v2"]
    assert plan2["plan_id"] != plan1["plan_id"]

    # Invalid baseline_profile_id fails fast.
    bad_base = {**experiment, "baseline_profile_id": "nonexistent"}
    with pytest.raises(ValueError, match="baseline_profile_id"):
        plan_experiment(bad_base, dataset, corpus, suite=suite, skill_base_dir=tmp_path)


def test_comparison_deltas_null_safety_and_cli_compare(tmp_path: Path, capsys):
    suite = _DummySuite()
    suite.source_dir = tmp_path
    suite.prompt_dir = tmp_path

    plan = {
        "plan_id": "p-cmp",
        "dataset_digest": "d" * 64,
        "corpus": {"digest": "c" * 64},
        "experiment": {
            "workflow": "dummy-ops",
            "baseline_profile_id": "base",
            "judge": {"kind": "deterministic"},
            "profiles": [
                {"id": "base", "tags": {"skill": "v1"}},
                {"id": "cand", "tags": {"skill": "v2"}},
            ],
        },
        "dataset": {
            "id": "ds",
            "split": "dev",
            "cases": [
                {"id": "c1", "task_kind": "regression", "input": {}, "expected": {}},
                {"id": "c2", "task_kind": "capability", "input": {}, "expected": {}},
            ],
        },
        "trials": [
            {"trial_id": "b1", "case_id": "c1", "profile_id": "base", "repetition": 1},
            {"trial_id": "b2", "case_id": "c2", "profile_id": "base", "repetition": 1},
            {"trial_id": "k1", "case_id": "c1", "profile_id": "cand", "repetition": 1},
            {"trial_id": "k2", "case_id": "c2", "profile_id": "cand", "repetition": 1},
        ],
    }
    usage_ok = normalize_harbor_usage(
        {"n_input_tokens": 1000, "n_cache_tokens": 200, "n_output_tokens": 100, "cost_usd": 0.05}
    )
    results = [
        {
            "trial_id": "b1",
            "status": "completed",
            "elapsed_ms": 2000,
            "usage": usage_ok,
            "cost": estimate_cost(usage_ok, {}, None),
        },
        {
            "trial_id": "b2",
            "status": "completed",
            "elapsed_ms": 2000,
            "usage": usage_ok,
            "cost": estimate_cost(usage_ok, {}, None),
        },
        {
            "trial_id": "k1",
            "status": "completed",
            "elapsed_ms": 1500,
            "usage": usage_ok,
            "cost": estimate_cost(usage_ok, {}, None),
        },
        {
            "trial_id": "k2",
            "status": "completed",
            "elapsed_ms": 1500,
            "usage": {"state": "unavailable", "tokens": None},
            "cost": {"state": "unavailable", "estimated_usd": None},
        },
    ]
    grades = [
        {"trial_id": "b1", "kind": "deterministic", "status": "graded", "passed": True, "checks": {"ok": True}},
        {"trial_id": "b2", "kind": "deterministic", "status": "graded", "passed": False, "checks": {"ok": False}},
        {"trial_id": "k1", "kind": "deterministic", "status": "graded", "passed": False, "checks": {"ok": False}},
        {"trial_id": "k2", "kind": "deterministic", "status": "graded", "passed": True, "checks": {"ok": True}},
    ]

    summary = summarize(plan, results, grades, suite)
    cmp_cand = summary["comparison"]["profiles"]["cand"]
    assert cmp_cand["tags"] == {"skill": "v2"}
    assert cmp_cand["deltas"]["success_rate"] == pytest.approx(0.0)
    assert cmp_cand["deltas"]["median_elapsed_ms"] == pytest.approx(-500.0)
    # Candidate cost coverage is incomplete (1/2 trials) -> delta must be null, never 0.0!
    assert cmp_cand["deltas"]["estimated_usd_total"] is None
    assert cmp_cand["paired_by_case"]["improved_cases"] == ["c2"]
    assert cmp_cand["paired_by_case"]["regressed_cases"] == ["c1"]
    assert cmp_cand["regression_gate"]["new_regression_failures"] == ["c1"]
    assert cmp_cand["suite_deltas"] == {"custom_delta": 0}

    run_dir = tmp_path / "run-1"
    write_summary(summary, run_dir)
    sreg = SuiteRegistry()
    sreg.register(_DummySuite)
    rc = cli.main(["compare", "--run", str(run_dir)], suites=sreg, interfaces=InterfaceRegistry())
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["baseline_profile_id"] == "base"
    assert out["profiles"]["cand"]["paired_by_case"]["improved_cases"] == ["c2"]

    rc_suites = cli.main(["suites"], suites=sreg, interfaces=InterfaceRegistry())
    assert rc_suites == 0
    suites_out = json.loads(capsys.readouterr().out)
    assert suites_out["suites"][0]["workflow"] == "dummy-ops"


def test_core_metrics_invariants():
    assert pass_at_k(3, 1, 2) == pytest.approx(2 / 3)
    assert pass_pow_k(3, 2, 2)["exact"] == pytest.approx(1 / 3)
    assert (
        capability_vs_regression([{"task_kind": "regression", "status": "completed", "passed": False}])[
            "regression_all_passed"
        ]
        is False
    )
    agg = checklist_summary(
        [
            {"trial_id": "t1", "kind": "deterministic", "checklist": [{"id": "a", "tier": "critical", "passed": True}]},
            {"trial_id": "t1", "kind": "llm", "checklist": [{"id": "b", "tier": "critical", "passed": False}]},
            {"trial_id": "t1", "kind": "deterministic", "checklist": [{"id": "a", "tier": "critical", "passed": True}]},
        ]
    )
    assert agg["all_critical_passed"] == 0
    assert set(agg["items"]) == {"a", "b"}
    assert judge_calibration([]) is None

    rc_abstain = risk_coverage(
        [
            {
                "tier": "tier_1",
                "action": "abstained",
                "correct": None,
                "should_abstain": False,
                "cited": False,
                "confidence": None,
            }
        ],
        operator_minutes={
            "manual_minutes": 6,
            "escalation_minutes": 3,
            "silent_error_minutes_tier1": 300,
            "silent_error_minutes_tier2_3": 15,
        },
    )
    assert rc_abstain["constraints_passed"] is False
    assert rc_abstain["operator_minutes"]["net_operator_minutes_saved"] <= 0
