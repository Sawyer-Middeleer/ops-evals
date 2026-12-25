"""Tests for matrix planning, skill hashing, metrics, profile comparison deltas, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops_evals import cli
from ops_evals.accounting import estimate_cost, normalize_harbor_usage, summarize_usage
from ops_evals.grading import (
    artifact_digest,
    checklist_grade,
    judge_grade,
    judge_request,
    validate_human_reviews,
    zero_side_effects_check,
)
from ops_evals.metrics import (
    EFFORT_ORDER,
    capability_vs_regression,
    checklist_summary,
    effort_curves,
    judge_calibration,
    pass_at_k,
    pass_pow_k,
    risk_coverage,
)
from ops_evals.planning import expand_matrix, plan_experiment
from ops_evals.primitives import digest
from ops_evals.registry import InterfaceRegistry, SuiteRegistry
from ops_evals.reporting import summarize, write_summary
from ops_evals.suite import EvaluationSuite


class _DummySuite(EvaluationSuite):
    workflow = "dummy-ops"
    interfaces = ("local-files", "drive")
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
        "interface": "drive",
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
            {
                "trial_id": "t1",
                "kind": "deterministic",
                "checklist": [{"id": "a", "tier": "critical", "passed": False}],
            },
            {"trial_id": "t1", "kind": "llm", "checklist": [{"id": "b", "tier": "critical", "passed": False}]},
            {"trial_id": "t1", "kind": "deterministic", "checklist": [{"id": "a", "tier": "critical", "passed": True}]},
        ]
    )
    assert agg["all_critical_passed"] == 0
    assert set(agg["items"]) == {"a", "b"}
    assert agg["items"]["a"]["known"] == 1
    assert agg["items"]["a"]["passed"] == 1
    assert agg["items"]["b"]["known"] == 1
    assert agg["items"]["b"]["passed"] == 0
    assert judge_calibration([]) is None

    # Non-empty judge calibration computes TPR, TNR, and Cohen's kappa accurately.
    pairs = [
        ("t1", True, True),
        ("t2", True, True),
        ("t3", True, False),
        ("t4", False, False),
        ("t5", False, False),
    ]
    cal_grades = []
    for tid, human_ok, judge_ok in pairs:
        cal_grades.append(
            {"trial_id": tid, "artifact_digest": f"art-{tid}", "kind": "human", "status": "graded", "passed": human_ok}
        )
        cal_grades.append(
            {"trial_id": tid, "artifact_digest": f"art-{tid}", "kind": "llm", "status": "graded", "passed": judge_ok}
        )
    cal = judge_calibration(cal_grades)
    assert cal is not None
    assert cal["paired_count"] == 5
    assert cal["tpr"] == pytest.approx(2 / 3)
    assert cal["tnr"] == pytest.approx(1.0)
    assert cal["cohens_kappa"] == pytest.approx(0.6153846, rel=1e-4)

    # summarize_usage with 0 expected records marks token completeness False (PRUNE-007).
    empty_usage = summarize_usage([], 0)
    assert empty_usage["expected_records"] == 0
    assert empty_usage["estimated_usd"]["complete"] is False
    assert all(bucket["complete"] is False for bucket in empty_usage["tokens"].values())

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


def test_matrix_efforts_curves_pareto_and_compare_effort_curves(tmp_path: Path, capsys):
    expanded_no_variants = expand_matrix(
        {
            "models": [
                {
                    "id": "codex",
                    "agent": "codex",
                    "model": "openai/gpt-5.4",
                    "reasoning_effort": "high",
                }
            ],
            "efforts": ["low", "medium", "high"],
        }
    )
    assert [p["id"] for p in expanded_no_variants] == ["codex__low", "codex__medium", "codex__high"]
    assert all(p["reasoning_effort"] == p["tags"]["effort_requested"] for p in expanded_no_variants)
    assert expanded_no_variants[0]["tags"] == {
        "model_group": "codex",
        "skill_variant": "default",
        "effort_requested": "low",
        "effort": "low",
    }

    skill_dir = tmp_path / "skills" / "v1"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# v1\n", encoding="utf-8")

    dataset = {
        "schema_version": 2,
        "id": "ds",
        "split": "dev",
        "cases": [{"id": "c1", "task_kind": "capability", "input": {}, "expected": {}}],
    }
    corpus = {"digest": "b" * 64}
    suite = _DummySuite()
    suite.source_dir = tmp_path
    suite.prompt_dir = tmp_path

    bad_effort_exp = {
        "schema_version": 2,
        "id": "bad-eff",
        "workflow": "dummy-ops",
        "workflow_revision": "r1",
        "grader_revision": "r1",
        "runner": "harbor",
        "matrix": {
            "models": [{"id": "claude", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6"}],
            "efforts": ["minimal", "high"],
        },
        "repetitions": 1,
        "seed": 1,
        "timeout_seconds": 120,
        "concurrency": 1,
    }
    with pytest.raises(ValueError, match="claude-code"):
        plan_experiment(bad_effort_exp, dataset, corpus, suite=suite)

    with pytest.raises(ValueError, match="efforts"):
        expand_matrix({"models": [{"id": "c", "agent": "codex", "model": "openai/gpt-5.4"}], "efforts": []})

    exp_with_variants = {
        "schema_version": 2,
        "id": "eff-curve",
        "workflow": "dummy-ops",
        "workflow_revision": "r1",
        "grader_revision": "r1",
        "runner": "harbor",
        "matrix": {
            "models": [{"id": "codex", "agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": "max"}],
            "efforts": ["low", "medium", "high"],
            "skill_variants": [{"id": "s1", "skills": ["skills/v1"]}],
        },
        "repetitions": 1,
        "seed": 1,
        "timeout_seconds": 120,
        "concurrency": 1,
    }
    plan = plan_experiment(exp_with_variants, dataset, corpus, suite=suite, skill_base_dir=tmp_path)
    assert [p["id"] for p in plan["experiment"]["profiles"]] == [
        "codex__low__s1",
        "codex__medium__s1",
        "codex__high__s1",
    ]
    assert plan["experiment"]["profiles"][0]["reasoning_effort"] == "low"

    usage_low = normalize_harbor_usage({"n_input_tokens": 100, "n_output_tokens": 20, "cost_usd": 0.02})
    usage_med = normalize_harbor_usage({"n_input_tokens": 200, "n_output_tokens": 40, "cost_usd": 0.04})
    usage_high = normalize_harbor_usage({"n_input_tokens": 400, "n_output_tokens": 80, "cost_usd": 0.08})
    trial_by_pid = {t["profile_id"]: t["trial_id"] for t in plan["trials"]}
    results = [
        {
            "trial_id": trial_by_pid["codex__low__s1"],
            "status": "failed",
            "failure_category": "infra_error",
            "requested_effort": "low",
            "observed_effort": None,
            "trace_summary": {"available": True, "step_count": 2, "tool_call_count": 1, "repeated_tool_loops": []},
            "elapsed_ms": 1000,
            "usage": usage_low,
            "cost": estimate_cost(usage_low, {}, None),
        },
        {
            "trial_id": trial_by_pid["codex__medium__s1"],
            "status": "completed",
            "requested_effort": "medium",
            "observed_effort": "medium",
            "trace_summary": {
                "available": True,
                "step_count": 4,
                "tool_call_count": 3,
                "observed_efforts": ["medium"],
                "repeated_tool_loops": [],
            },
            "elapsed_ms": 1500,
            "usage": usage_med,
            "cost": estimate_cost(usage_med, {}, None),
        },
        {
            "trial_id": trial_by_pid["codex__high__s1"],
            "status": "completed",
            "requested_effort": "high",
            "observed_effort": "medium",
            "trace_summary": {
                "available": True,
                "step_count": 6,
                "tool_call_count": 5,
                "observed_efforts": ["medium"],
                "repeated_tool_loops": [{"function_name": "search", "total_count": 4}],
            },
            "elapsed_ms": 3000,
            "usage": usage_high,
            "cost": estimate_cost(usage_high, {}, None),
        },
    ]
    grades = [
        {
            "trial_id": trial_by_pid["codex__medium__s1"],
            "kind": "deterministic",
            "status": "graded",
            "passed": True,
            "checks": {"ok": True},
        },
        {
            "trial_id": trial_by_pid["codex__high__s1"],
            "kind": "deterministic",
            "status": "graded",
            "passed": True,
            "checks": {"ok": True},
        },
    ]
    summary = summarize(plan, results, grades, suite)
    assert summary["totals"]["completed_coverage"] == pytest.approx(2 / 3)
    assert summary["totals"]["infra_errors"] == 1
    assert summary["totals"]["agent_errors"] == 0
    assert summary["totals"]["trace_diagnostics"]["trials_with_trajectory"] == 3
    assert summary["totals"]["trace_diagnostics"]["trials_with_tool_loops"] == 1

    assert summary["by_profile"]["codex__low__s1"]["cost_per_solved_task_usd"] is None
    assert summary["by_profile"]["codex__low__s1"]["effort"] == {
        "requested": "low",
        "observed": [],
        "confirmed": None,
    }
    assert summary["by_profile"]["codex__medium__s1"]["cost_per_solved_task_usd"] == pytest.approx(0.04)
    assert summary["by_profile"]["codex__medium__s1"]["effort"] == {
        "requested": "medium",
        "observed": ["medium"],
        "confirmed": True,
    }
    assert summary["by_profile"]["codex__high__s1"]["effort"] == {
        "requested": "high",
        "observed": ["medium"],
        "confirmed": False,
    }

    assert len(summary["effort_curves"]) == 1
    curve = summary["effort_curves"][0]
    assert [pt["requested_effort"] for pt in curve["points"]] == ["low", "medium", "high"]
    # low has 0% success rate but fastest latency (1000ms), medium has 100% success & beats high on cost+latency.
    assert curve["pareto_frontier_profile_ids"] == ["codex__low__s1", "codex__medium__s1"]

    run_dir = tmp_path / "run-curves"
    write_summary(summary, run_dir)
    sreg = SuiteRegistry()
    sreg.register(_DummySuite)
    # compare --run --effort-curves succeeds WITHOUT baseline_profile_id or --baseline.
    assert cli.main(["compare", "--run", str(run_dir), "--effort-curves"], suites=sreg) == 0
    cmp_out = json.loads(capsys.readouterr().out)
    assert cmp_out["effort_curves"][0]["pareto_frontier_profile_ids"] == ["codex__low__s1", "codex__medium__s1"]

    # Direct profiles with distinct skills/prompt_template must NOT be conflated, and None precedes EFFORT_ORDER.
    direct_curves = effort_curves(
        {
            "p_high": {
                "planned": 1,
                "completed": 1,
                "completed_coverage": 1.0,
                "passed": 1,
                "success_rate": 1.0,
                "timing_ms": {"median": 200},
                "accounting": {"estimated_usd": {"complete": True, "known_subtotal": "0.05"}, "tokens": {}},
            },
            "p_none": {
                "planned": 1,
                "completed": 1,
                "completed_coverage": 1.0,
                "passed": 1,
                "success_rate": 1.0,
                "timing_ms": {"median": 100},
                "accounting": {"estimated_usd": {"complete": True, "known_subtotal": "0.01"}, "tokens": {}},
            },
            "p_other_skill": {
                "planned": 1,
                "completed": 1,
                "completed_coverage": 1.0,
                "passed": 0,
                "success_rate": 0.0,
                "timing_ms": {"median": 100},
                "accounting": {"estimated_usd": {"complete": True, "known_subtotal": "0.01"}, "tokens": {}},
            },
        },
        profile_specs={
            "p_high": {"agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": "high", "skills": ["a"]},
            "p_none": {"agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": None, "skills": ["a"]},
            "p_other_skill": {"agent": "codex", "model": "openai/gpt-5.4", "reasoning_effort": "low", "skills": ["b"]},
        },
    )
    assert len(direct_curves) == 2
    two_pt = next(c for c in direct_curves if len(c["points"]) == 2)
    assert [p["requested_effort"] for p in two_pt["points"]] == [None, "high"]
    assert EFFORT_ORDER[0] == "none"


def test_fail_under_preflight_and_exit_codes(tmp_path: Path, monkeypatch):
    sreg = SuiteRegistry()
    sreg.register(_DummySuite)
    exp = tmp_path / "exp.json"
    ds = tmp_path / "ds.json"
    exp.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "id": "e1",
                "workflow": "dummy-ops",
                "profiles": [{"id": "nop", "agent": "nop"}],
                "repetitions": 1,
                "seed": 1,
                "timeout_seconds": 60,
                "concurrency": 1,
            }
        ),
        encoding="utf-8",
    )
    ds.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "id": "d1",
                "split": "dev",
                "cases": [{"id": "c1", "task_kind": "regression", "input": {}, "expected": {}}],
            }
        ),
        encoding="utf-8",
    )

    called = {"harbor": False}

    def _never_called(*a, **k):
        called["harbor"] = True
        raise AssertionError("Harbor must not launch when --fail-under is invalid")

    monkeypatch.setattr(cli, "check_harbor_version", _never_called)
    for bad in ("1.5", "-0.1", "nan", "inf"):
        rc = cli.main(
            [
                "run",
                "--experiment",
                str(exp),
                "--dataset",
                str(ds),
                "--out",
                str(tmp_path / f"bad-{bad}"),
                "--fail-under",
                bad,
            ],
            suites=sreg,
            interfaces=InterfaceRegistry(),
        )
        assert rc == 1
        assert called["harbor"] is False

    # Stub run producing 0/1 pass -> --fail-under 0.5 prints JSON summary and exits 2; grade --fail-under 0.0 exits 0.
    monkeypatch.setattr(cli, "check_harbor_version", lambda *a, **k: "0.28.0")

    class _RunSuite(_DummySuite):
        source_dir = tmp_path
        prompt_dir = tmp_path

        def compile_candidate_task(
            self, case, dataset, snapshot, task_dir, *, timeout_seconds, include_oracle=False, interface=None
        ):
            from ops_evals.harbor import CompiledTask

            task_dir.mkdir(parents=True, exist_ok=True)
            return CompiledTask(case_id=case["id"], task_name=case["id"], task_dir=task_dir)

        def grade_trial(self, case, result, snapshot, dataset):
            from ops_evals.grading import deterministic_grade

            return deterministic_grade(result, {"output_present": result.get("output") is not None})

    sreg2 = SuiteRegistry()
    sreg2.register(_RunSuite)

    def _fake_job(spec, *, config_path, log_path, harbor_bin="harbor", **kw):
        jdir = spec.jobs_dir / spec.job_name
        tdir = jdir / "c1__nop"
        (tdir / "verifier").mkdir(parents=True)
        (tdir / "verifier" / "trial-artifacts.json").write_text('{"output": null}\n', encoding="utf-8")
        (tdir / "result.json").write_text(
            json.dumps(
                {
                    "task_name": "c1",
                    "trial_name": "c1__nop",
                    "config": {
                        "task": {"path": str(spec.tasks[0].task_dir)},
                        "agent": {"name": "nop", "kwargs": {}, "env": {}, "skills": []},
                    },
                }
            ),
            encoding="utf-8",
        )
        return jdir

    monkeypatch.setattr(cli, "run_harbor_job", _fake_job)
    run_out = tmp_path / "run-fail-under"
    rc_fail = cli.main(
        [
            "run",
            "--experiment",
            str(exp),
            "--dataset",
            str(ds),
            "--out",
            str(run_out),
            "--fail-under",
            "0.5",
        ],
        suites=sreg2,
        interfaces=InterfaceRegistry(),
    )
    assert rc_fail == 2
    assert (run_out / "summary.json").is_file()

    grade_out = tmp_path / "grade-pass"
    rc_pass = cli.main(
        ["grade", "--run", str(run_out), "--out", str(grade_out), "--fail-under", "0.0"],
        suites=sreg2,
        interfaces=InterfaceRegistry(),
    )
    assert rc_pass == 0


def test_binary_checklist_all_criteria_and_zero_side_effects():
    items = [
        {"id": "crit", "criterion": "critical", "tier": "critical", "passed": True, "evidence": "ok"},
        {"id": "std", "criterion": "standard", "tier": "standard", "passed": False, "evidence": "missed"},
    ]
    g_all = checklist_grade({"trial_id": "t1"}, items)
    assert g_all["passed"] is False
    assert g_all["all_items_passed"] is False
    assert g_all["all_critical_passed"] is True
    assert g_all["checklist_pass_rate"] == pytest.approx(0.5)

    g_crit = checklist_grade({"trial_id": "t1"}, items, require_all_criteria=False)
    assert g_crit["passed"] is True
    assert g_crit["all_items_passed"] is False
    assert g_crit["all_critical_passed"] is True

    req = judge_request(
        {"trial_id": "t1"},
        {"id": "j1"},
        prompt="grade",
        rubric_revision="r1",
        checklist_items=[{"id": "crit", "tier": "critical"}, {"id": "std", "tier": "standard"}],
        mode="checklist",
    )
    execution = {
        "status": "completed",
        "output": {
            "rationale": "r",
            "evidence": ["e"],
            "checklist": [
                {"id": "crit", "passed": True, "evidence": "ok"},
                {"id": "std", "passed": False, "evidence": "no"},
            ],
        },
    }
    jg_all = judge_grade(req, execution)
    assert jg_all["passed"] is False
    assert jg_all["checklist_passed"] is False
    assert jg_all["all_items_passed"] is False
    assert jg_all["all_critical_passed"] is True

    jg_crit = judge_grade(req, execution, require_all_criteria=False)
    assert jg_crit["passed"] is True
    assert jg_crit["checklist_passed"] is True

    # zero_side_effects_check counts attempted and succeeded writes, ignores reads.
    z_ok = zero_side_effects_check(
        state_mutated=False,
        write_tool_calls=[{"tool": "search_records", "write": False, "ok": True}],
        abstained_explicitly=True,
    )
    assert z_ok == {
        "passed": True,
        "abstained_explicitly": True,
        "state_mutated": False,
        "mutating_call_count": 0,
    }

    z_attempt = zero_side_effects_check(
        state_mutated=False,
        write_tool_calls=[{"tool": "create_record", "write": True, "ok": False, "write_attempted": True}],
        abstained_explicitly=True,
    )
    assert z_attempt["passed"] is False
    assert z_attempt["mutating_call_count"] == 1

    z_mut = zero_side_effects_check(state_mutated=True, write_tool_calls=[], abstained_explicitly=True)
    assert z_mut["passed"] is False

    # Duplicate checklist IDs in judge output must fail validation (PRUNE-023).
    dup_exec = {
        "status": "completed",
        "output": {
            "rationale": "r",
            "evidence": ["e"],
            "checklist": [
                {"id": "crit", "passed": True, "evidence": "ok"},
                {"id": "crit", "passed": False, "evidence": "dup"},
                {"id": "std", "passed": True, "evidence": "ok"},
            ],
        },
    }
    jg_dup = judge_grade(req, dup_exec)
    assert jg_dup["status"] == "error"
    assert jg_dup["passed"] is None


def test_rate_card_repricing_reviews_cross_run_compare_and_padded_skill_plan(tmp_path: Path, capsys) -> None:
    # 1) Rate-card pricing with input_includes_cache and negative-overlap rejection.
    card = {
        "id": "test-card",
        "effective_date": "2026-12-01",
        "source_url": "https://example.com/rates",
        "currency": "USD",
        "models": {
            "anthropic/claude-sonnet-4-6": {
                "input_includes_cache": True,
                "output_includes_thinking": False,
                "rates_per_million": {
                    "input_tokens": "3",
                    "cache_read_tokens": "0.3",
                    "output_tokens": "15",
                },
            }
        },
    }
    usage = normalize_harbor_usage({"n_input_tokens": 1_000_000, "n_cache_tokens": 400_000, "n_output_tokens": 100_000})
    priced = estimate_cost(usage, {"model": "anthropic/claude-sonnet-4-6"}, card)
    # 600k uncached input ($1.80) + 400k cached ($0.12) + 100k output ($1.50) = $3.42
    assert float(priced["estimated_usd"]) == pytest.approx(3.42)
    assert priced["source"] == "rate_card"

    bad_overlap_usage = normalize_harbor_usage({"n_input_tokens": 100, "n_cache_tokens": 500, "n_output_tokens": 10})
    bad_priced = estimate_cost(bad_overlap_usage, {"model": "anthropic/claude-sonnet-4-6"}, card)
    assert bad_priced["state"] == "unavailable"
    assert bad_priced["estimated_usd"] is None

    # 2) plan_experiment preserves validate_profile whitespace normalization (PRUNE-010).
    skill_dir = tmp_path / "skills" / "v1"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# v1\n", encoding="utf-8")
    suite = _DummySuite()
    suite.source_dir = tmp_path
    suite.prompt_dir = tmp_path
    ds = {
        "schema_version": 2,
        "id": "ds",
        "split": "dev",
        "cases": [{"id": "c1", "task_kind": "regression", "input": {}, "expected": {}}],
    }
    padded_plan = plan_experiment(
        {
            "schema_version": 2,
            "id": "pad",
            "workflow": "dummy-ops",
            "workflow_revision": "r1",
            "grader_revision": "r1",
            "runner": "harbor",
            "profiles": [
                {
                    "id": "p1",
                    "agent": "claude-code",
                    "model": "  anthropic/claude-sonnet-4-6  ",
                    "skills": ["  skills/v1  "],
                    "tags": {"skill": "v1"},
                }
            ],
            "repetitions": 1,
            "seed": 1,
            "timeout_seconds": 120,
            "concurrency": 1,
        },
        ds,
        {"digest": "a" * 64},
        suite=suite,
        skill_base_dir=tmp_path,
    )
    assert padded_plan["experiment"]["profiles"][0]["skills"] == ["skills/v1"]
    assert padded_plan["experiment"]["profiles"][0]["model"] == "anthropic/claude-sonnet-4-6"
    assert set(padded_plan["skill_digests"]) == {"skills/v1"}

    # 3) cli grade --rate-card reprices prior LLM judges; cli review attaches calibrated human reviews;
    #    cross-run cli compare preserves tags and rejects conflicting flags / dataset digest mismatch.
    run_base = tmp_path / "run-base"
    run_cand = tmp_path / "run-cand"
    rate_card_file = tmp_path / "rates.json"
    rate_card_file.write_text(json.dumps(card), encoding="utf-8")

    def _seed_run(out_dir: Path, profile_id: str, tag_val: str, passed: bool, ds_digest: str = "d" * 64) -> str:
        out_dir.mkdir(parents=True, exist_ok=True)
        corpus_digest = digest({})
        plan = {
            "plan_id": f"plan-{profile_id}",
            "dataset_digest": ds_digest,
            "corpus": {"digest": corpus_digest},
            "experiment": {
                "id": f"exp-{profile_id}",
                "workflow": "dummy-ops",
                "interface": "local-files",
                "judge": {
                    "kind": "llm",
                    "profile": {"id": "j1", "agent": "claude-code", "model": "anthropic/claude-sonnet-4-6"},
                },
                "profiles": [
                    {
                        "id": profile_id,
                        "agent": "claude-code",
                        "model": "anthropic/claude-sonnet-4-6",
                        "tags": {"skill": tag_val},
                    }
                ],
                "timeout_seconds": 120,
            },
            "dataset": ds,
            "trials": [{"trial_id": f"tr-{profile_id}", "case_id": "c1", "profile_id": profile_id, "repetition": 1}],
        }
        result = {
            "trial_id": f"tr-{profile_id}",
            "case_id": "c1",
            "profile_id": profile_id,
            "status": "completed",
            "output": {"ok": passed},
            "elapsed_ms": 1000,
            "usage": usage,
            "cost": {"state": "unavailable", "estimated_usd": None},
        }
        det_grade = {
            "trial_id": f"tr-{profile_id}",
            "kind": "deterministic",
            "status": "graded",
            "passed": passed,
            "checks": {"ok": passed},
            "artifact_digest": artifact_digest(result),
        }
        llm_grade = {
            "trial_id": f"tr-{profile_id}",
            "kind": "llm",
            "status": "graded",
            "passed": passed,
            "artifact_digest": artifact_digest(result),
            "judge_execution": {
                "status": "completed",
                "usage": usage,
                "cost": {"state": "unavailable", "estimated_usd": None},
            },
        }
        grades_list = [det_grade, llm_grade]
        (out_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        (out_dir / "source.json").write_text(
            json.dumps({"snapshot": None, "files_digest": corpus_digest}), encoding="utf-8"
        )
        (out_dir / "results.json").write_text(json.dumps([result]), encoding="utf-8")
        (out_dir / "grades.json").write_text(json.dumps(grades_list), encoding="utf-8")
        write_summary(summarize(plan, [result], grades_list, suite), out_dir)
        return result["trial_id"]

    tr_base = _seed_run(run_base, "base", "v1", False)
    _seed_run(run_cand, "cand", "v2", True)

    sreg = SuiteRegistry()
    sreg.register(_DummySuite)
    iregs = InterfaceRegistry()

    regraded = tmp_path / "run-base-repriced"
    assert (
        cli.main(
            ["grade", "--run", str(run_base), "--rate-card", str(rate_card_file), "--out", str(regraded)],
            suites=sreg,
            interfaces=iregs,
        )
        == 0
    )
    regraded_summary = json.loads((regraded / "summary.json").read_text(encoding="utf-8"))
    assert float(regraded_summary["accounting"]["candidate"]["estimated_usd"]["known_subtotal"]) == pytest.approx(3.42)
    assert float(regraded_summary["accounting"]["judge"]["estimated_usd"]["known_subtotal"]) == pytest.approx(3.42)

    # Human review validation & cli review.
    base_result = json.loads((run_base / "results.json").read_text(encoding="utf-8"))[0]
    good_art_digest = json.loads((run_base / "grades.json").read_text(encoding="utf-8"))[0]["artifact_digest"]
    with pytest.raises(ValueError, match="stale human review"):
        validate_human_reviews(
            [{"trial_id": tr_base, "reviewer": "qa", "passed": True, "artifact_digest": "wrong"}],
            [base_result],
        )
    reviews_file = tmp_path / "reviews.json"
    reviews_file.write_text(
        json.dumps(
            [
                {
                    "trial_id": tr_base,
                    "kind": "human",
                    "status": "graded",
                    "reviewer": "qa",
                    "passed": False,
                    "rationale": "confirmed fail",
                    "artifact_digest": good_art_digest,
                }
            ]
        ),
        encoding="utf-8",
    )
    reviewed_dir = tmp_path / "run-base-reviewed"
    assert (
        cli.main(
            ["review", "--run", str(run_base), "--reviews", str(reviews_file), "--out", str(reviewed_dir)],
            suites=sreg,
            interfaces=iregs,
        )
        == 0
    )
    reviewed_summary = json.loads((reviewed_dir / "summary.json").read_text(encoding="utf-8"))
    assert reviewed_summary["judge_calibration"]["paired_count"] == 1
    assert reviewed_summary["judge_calibration"]["tnr"] == pytest.approx(1.0)

    # Cross-run compare preserves profile tags and rejects conflicting flags / mismatched dataset_digest.
    capsys.readouterr()
    assert (
        cli.main(
            ["compare", "--baseline-run", str(run_base), "--candidate-run", str(run_cand)],
            suites=sreg,
            interfaces=iregs,
        )
        == 0
    )
    cross_cmp = json.loads(capsys.readouterr().out)
    assert cross_cmp["profiles"]["candidate:cand"]["tags"] == {"skill": "v2"}
    assert cross_cmp["profiles"]["candidate:cand"]["deltas"]["success_rate"] == pytest.approx(1.0)

    # Conflicting --run + --baseline-run fails cleanly (PRUNE-027).
    assert (
        cli.main(
            ["compare", "--run", str(run_base), "--baseline-run", str(run_base), "--candidate-run", str(run_cand)],
            suites=sreg,
            interfaces=iregs,
        )
        == 1
    )

    run_mismatch = tmp_path / "run-mismatch"
    _seed_run(run_mismatch, "cand2", "v3", True, ds_digest="e" * 64)
    assert (
        cli.main(
            ["compare", "--baseline-run", str(run_base), "--candidate-run", str(run_mismatch)],
            suites=sreg,
            interfaces=iregs,
        )
        == 1
    )
