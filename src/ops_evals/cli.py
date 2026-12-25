"""Plan, run, grade, review, and compare Harbor-backed ops evaluation campaigns."""

from __future__ import annotations

import argparse
import json
import math
import sys
import uuid
from collections.abc import Mapping
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .accounting import estimate_cost
from .dataset import read_dataset
from .grading import artifact_digest, judge_grade, validate_human_reviews
from .harbor import (
    HarborJobSpec,
    check_harbor_version,
    parse_job_results,
    run_harbor_job,
    validate_profile,
    validate_user_agent,
)
from .metrics import compare_profiles, effort_curves
from .planning import plan_experiment
from .primitives import read_json, save_json
from .registry import InterfaceRegistry, SuiteRegistry, discover_interfaces, discover_suites
from .reporting import summarize, write_summary
from .validation import validate_suite


def _resolve_interface(suite, experiment: dict, interfaces: InterfaceRegistry):
    explicit = experiment.get("interface")
    iface_id = explicit if explicit is not None else suite.default_interface
    if not isinstance(iface_id, str) or iface_id not in suite.interfaces:
        raise ValueError(
            f"workflow {suite.workflow!r} does not support interface {iface_id!r}; supported: {list(suite.interfaces)}"
        )
    if iface_id in interfaces.names():
        return interfaces.get(iface_id)
    if explicit is not None and interfaces.names():
        raise ValueError(f"Unknown evaluation interface: {iface_id!r}")
    return None


def _resolve_prompts_dir(cli_prompts_dir: Path | None, experiment: dict, *, base_dir: Path) -> Path | None:
    if cli_prompts_dir is not None:
        return Path(cli_prompts_dir)
    raw = experiment.get("prompts_dir")
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("experiment.prompts_dir must be a nonempty path string")
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else (base_dir / candidate)


def _prepare(
    args,
    *,
    suites: SuiteRegistry,
    interfaces: InterfaceRegistry,
    harbor_version: str = "0.28.x",
):
    experiment_path = Path(args.experiment)
    experiment, dataset = read_json(experiment_path), read_dataset(Path(args.dataset))
    suite = suites.get(experiment["workflow"])
    prompts_dir = _resolve_prompts_dir(getattr(args, "prompts_dir", None), experiment, base_dir=experiment_path.parent)
    if prompts_dir is not None:
        suite.set_prompts_dir(prompts_dir)
        experiment["prompts_dir"] = str(prompts_dir.resolve())
    interface = _resolve_interface(suite, experiment, interfaces)
    experiment.update(suite.revisions(harbor_version=harbor_version, interface=interface))
    if experiment.get("judge") is None:
        experiment["judge"] = {"kind": suite.default_judge}
    plan = plan_experiment(
        experiment,
        dataset,
        suite.prepare(dataset, args.snapshot),
        suite=suite,
        skill_base_dir=experiment_path.parent,
    )
    return suite, interface, plan


def _price(result, profile, card):
    result["cost"] = estimate_cost(result.get("usage") or {"state": "unavailable", "tokens": None}, profile, card)


def _price_candidates(plan, results, card):
    profiles = {profile["id"]: profile for profile in plan["experiment"]["profiles"]}
    for result in results:
        _price(result, profiles[result["profile_id"]], card)


def _run_context(run: Path):
    pointer = run / "source-run.json"
    origin = Path(read_json(pointer)["execution_run"]) if pointer.exists() else run
    history = read_json(run / "grades.json") if (run / "grades.json").exists() else []
    results_path = run / "results.json" if (run / "results.json").exists() else origin / "results.json"
    return origin, read_json(origin / "plan.json"), read_json(results_path), history


def _reprice_prior_judges(prior: list[dict], plan: dict, card: dict | None) -> list[dict]:
    """Return a copy of prior grades with LLM judge executions re-priced under card."""
    updated = deepcopy(prior)
    judge_cfg = plan.get("experiment", {}).get("judge") or {}
    judge_profile = judge_cfg.get("profile")
    if not isinstance(judge_profile, dict):
        return updated
    for grade in updated:
        if grade.get("kind") == "llm" and isinstance(grade.get("judge_execution"), dict):
            _price(grade["judge_execution"], judge_profile, card)
    return updated


def _report(out: Path, suite, plan, results, grades, *, origin: Path | None = None, run_id: str | None = None):
    if origin is not None:
        save_json(out / "source-run.json", {"execution_run": str(origin.resolve())})
        save_json(out / "results.json", results)
        if run_id is None and (origin / "source.json").is_file():
            run_id = read_json(origin / "source.json").get("run_id")
    save_json(out / "grades.json", grades)
    jobs_root = (origin or out) / "harbor-jobs"
    viewer_cmd = f"harbor view {jobs_root}"
    summary = summarize(plan, results, grades, suite, viewer_command=viewer_cmd)
    if origin is not None and (out / "harbor-jobs").is_dir():
        summary["viewer"]["judge_command"] = f"harbor view {out / 'harbor-jobs'}"
    if run_id is not None:
        summary["run_id"] = run_id
    summary["dataset_review_status"] = plan["dataset"].get("label_review_status", "unknown")
    return write_summary(summary, out, viewer_command=viewer_cmd)


def _execute_candidates(suite, interface, plan, snapshot: Path | None, out: Path, args) -> list[dict]:
    experiment, dataset = plan["experiment"], plan["dataset"]
    cases = {case["id"]: case for case in dataset["cases"]}
    profiles = [validate_profile(p) for p in experiment["profiles"]]
    profiles_by_id = {p.id: p for p in profiles}
    user_agent = (
        validate_user_agent(experiment["user_agent"], profiles) if experiment.get("user_agent") is not None else None
    )

    tasks_root = out / "harbor-tasks"
    include_oracle = any(p.agent == "oracle" for p in profiles)
    compiled_tasks = tuple(
        suite.compile_candidate_task(
            case,
            dataset,
            snapshot,
            tasks_root / case["id"],
            timeout_seconds=experiment["timeout_seconds"],
            include_oracle=include_oracle,
            interface=interface,
        )
        for case in dataset["cases"]
    )
    spec = HarborJobSpec(
        job_name="candidates",
        jobs_dir=out / "harbor-jobs",
        env_type=args.env,
        tasks=compiled_tasks,
        profiles=tuple(profiles),
        repetitions=experiment["repetitions"],
        concurrency=experiment["concurrency"],
        timeout_seconds=experiment["timeout_seconds"],
        user_agent=user_agent,
    )
    job_dir = run_harbor_job(
        spec,
        config_path=out / "harbor-job.json",
        log_path=out / "harbor-run.log",
        harbor_bin=args.harbor_bin,
    )
    records = parse_job_results(
        plan["trials"],
        profiles_by_id,
        job_dir,
        task_names_by_case={task.case_id: task.task_name for task in compiled_tasks},
        relative_root=out,
    )
    return [suite.extract_trial_artifacts(cases[rec.case_id], rec, interface=interface) for rec in records]


def _execute_judges(
    suite, requests: list[dict], evidences: dict[str, dict], snapshot: Path | None, out: Path, args, experiment: dict
) -> list[dict]:
    judge_profile = validate_profile(experiment["judge"]["profile"])
    tasks_root = out / "harbor-judge-tasks"
    compiled_tasks = tuple(
        suite.compile_judge_task(req, evidences[req["trial_id"]], snapshot, tasks_root / req["trial_id"])
        for req in requests
    )
    spec = HarborJobSpec(
        job_name="judges",
        jobs_dir=out / "harbor-jobs",
        env_type=args.env,
        tasks=compiled_tasks,
        profiles=(judge_profile,),
        repetitions=1,
        concurrency=experiment["concurrency"],
        timeout_seconds=experiment["timeout_seconds"],
    )
    job_dir = run_harbor_job(
        spec,
        config_path=out / "harbor-judge-job.json",
        log_path=out / "harbor-judge-run.log",
        harbor_bin=args.harbor_bin,
    )
    judge_trials = [
        {"trial_id": req["trial_id"], "case_id": req["trial_id"], "profile_id": judge_profile.id, "repetition": 1}
        for req in requests
    ]
    records = parse_job_results(
        judge_trials,
        {judge_profile.id: judge_profile},
        job_dir,
        task_names_by_case={t.case_id: t.task_name for t in compiled_tasks},
        relative_root=out,
    )
    extracted = []
    for rec in records:
        art = rec.artifacts.get("verifier/trial-artifacts.json")
        output = read_json(Path(art["path"])).get("output") if art is not None else None
        extracted.append(
            {
                "trial_id": rec.trial_id,
                "status": rec.status,
                "failure": rec.failure,
                "elapsed_ms": rec.elapsed_ms,
                "usage": rec.usage,
                "harbor_trial_dir": rec.harbor_trial_dir,
                "trajectory_path": rec.trajectory_path,
                "output": output,
            }
        )
    return extracted


def _grade(suite, plan, results, snapshot: Path | None, out: Path, args, card, prior=(), *, run_llm: bool = True):
    experiment, dataset = plan["experiment"], plan["dataset"]
    cases = {case["id"]: case for case in dataset["cases"]}
    grades = [suite.grade_trial(cases[result["case_id"]], result, snapshot, dataset) for result in results]
    judge = experiment.get("judge") or {"kind": suite.default_judge}
    eligible = [result for result in results if suite.needs_judgment(cases[result["case_id"]])]
    if judge["kind"] == "llm" and run_llm:
        requests, evidences = [], {}
        for result in eligible:
            case = cases[result["case_id"]]
            request = suite.make_judge_request(case, result, snapshot, experiment)
            if request is not None:
                requests.append(request)
                evidences[request["trial_id"]] = suite.judge_evidence(case, result, snapshot)
        executions = _execute_judges(suite, requests, evidences, snapshot, out, args, experiment) if requests else []
        by_id = {result["trial_id"]: result for result in executions}
        for request in requests:
            execution = by_id.get(request["trial_id"], {"status": "failed", "failure": "judge_result_missing"})
            _price(execution, judge["profile"], card)
            grades.append(judge_grade(request, execution))
    elif judge["kind"] == "human":
        reviewed = {
            (g["trial_id"], g.get("artifact_digest"))
            for g in prior
            if g.get("kind") == "human" and g.get("status") == "graded"
        }
        pending = []
        for result in eligible:
            identity = artifact_digest(result)
            if (result["trial_id"], identity) not in reviewed:
                pending.append(
                    {
                        **suite.review_evidence(cases[result["case_id"]], result, snapshot),
                        "trial_id": result["trial_id"],
                        "case_id": result["case_id"],
                        "artifact_digest": identity,
                    }
                )
        if pending:
            save_json(out / "human-review.json", pending)
            grades.extend(
                {
                    "trial_id": item["trial_id"],
                    "kind": "human",
                    "status": "pending",
                    "passed": None,
                    "artifact_digest": item["artifact_digest"],
                }
                for item in pending
            )
    return grades


def _validate_fail_under(value: float | None) -> float | None:
    if value is None:
        return None
    if not math.isfinite(value) or not (0.0 <= value <= 1.0):
        raise ValueError("--fail-under must be a finite float in 0.0..1.0")
    return value


def _harbor_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--env", choices=("modal", "docker"), default="modal", help="Harbor execution sandbox")
    parser.add_argument("--harbor-bin", default="harbor", help="Path to Harbor 0.28.x CLI binary")
    parser.add_argument("--rate-card", type=Path, help="Optional API rate card overriding Harbor cost_usd")


def _parser(campaigns: Mapping[str, Any]) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ops-evals", description="Harbor-backed ops evaluation harness")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, campaign in campaigns.items():
        campaign.register(sub, name)

    sub.add_parser("suites", help="List discovered evaluation suites and interfaces")

    validate = sub.add_parser(
        "validate",
        help="Validate suite dataset invariants, zero label leakage, and deterministic oracle/nop grading",
    )
    validate.add_argument("--workflow", required=True)
    validate.add_argument("--interface", help="Interface ID (defaults to suite default_interface)")
    validate.add_argument("--dataset", type=Path, help="Dataset path (defaults to suite default_dataset_path)")
    validate.add_argument("--snapshot", type=Path, help="Snapshot path (defaults to suite default_snapshot_path)")
    validate.add_argument(
        "--prompts-dir",
        type=Path,
        help="Optional directory of external prompt templates (candidate.md, judge.md) overriding suite defaults",
    )

    snapshot = sub.add_parser("snapshot", help="Export immutable inputs for a workflow")
    snapshot.add_argument("--workflow", required=True)
    snapshot.add_argument("--source", required=True, type=Path)
    snapshot.add_argument("--revision", required=True)
    snapshot.add_argument("--out", required=True, type=Path)

    for name in ("plan", "run"):
        command = sub.add_parser(name)
        command.add_argument("--experiment", required=True, type=Path)
        command.add_argument("--dataset", required=True, type=Path, help="Markdown case sheet or JSON dataset")
        command.add_argument("--snapshot", type=Path)
        command.add_argument(
            "--prompts-dir",
            type=Path,
            help="Optional directory of external prompt templates (candidate.md, judge.md) overriding suite defaults",
        )
        command.add_argument("--out", required=True, type=Path)
        if name == "run":
            _harbor_arguments(command)
            command.add_argument(
                "--fail-under",
                type=float,
                help="Exit 2 after reporting if totals.success_rate is missing or below threshold (0.0..1.0)",
            )

    grade = sub.add_parser("grade", help="Grade saved outputs without rerunning candidates")
    grade.add_argument("--run", required=True, type=Path)
    grade.add_argument("--out", required=True, type=Path)
    grade.add_argument("--rejudge", action="store_true", help="Re-run Harbor LLM judge tasks on saved outputs")
    _harbor_arguments(grade)
    grade.add_argument(
        "--fail-under",
        type=float,
        help="Exit 2 after reporting if totals.success_rate is missing or below threshold (0.0..1.0)",
    )

    review = sub.add_parser("review", help="Import human judgments against exact saved artifacts")
    review.add_argument("--run", required=True, type=Path)
    review.add_argument("--reviews", required=True, type=Path)
    review.add_argument("--out", required=True, type=Path)

    compare = sub.add_parser("compare", help="Compare profiles within a run or across two matched runs")
    compare.add_argument("--run", type=Path, help="Single run directory containing summary.json")
    compare.add_argument(
        "--baseline", help="Baseline profile ID (required when comparing within a run without default)"
    )
    compare.add_argument(
        "--effort-curves",
        action="store_true",
        help="Emit effort curves (and Pareto frontier) from --run without requiring a baseline profile",
    )
    compare.add_argument("--baseline-run", type=Path, help="Baseline run directory for cross-run comparison")
    compare.add_argument("--candidate-run", type=Path, help="Candidate run directory for cross-run comparison")
    compare.add_argument("--baseline-profile", help="Profile ID inside --baseline-run (optional if single profile)")
    compare.add_argument("--candidate-profile", help="Profile ID inside --candidate-run (optional if single profile)")
    return parser


def _compare_command(args, suites: SuiteRegistry) -> dict[str, Any]:
    if args.run is not None:
        if args.baseline_run is not None or args.candidate_run is not None:
            raise ValueError("specify either --run or --baseline-run/--candidate-run, not both")
        summary = read_json(args.run / "summary.json")
        plan = (summary.get("evidence") or {}).get("plan") or {}
        exp = plan.get("experiment") or {}
        profile_specs = {p["id"]: p for p in exp.get("profiles", []) if isinstance(p, dict) and "id" in p}
        curves = summary.get("effort_curves")
        if curves is None:
            curves = effort_curves(summary["by_profile"], profile_specs)
        if args.effort_curves:
            return {"effort_curves": curves}
        baseline_id = args.baseline or exp.get("baseline_profile_id")
        if not baseline_id:
            raise ValueError("--baseline is required when summary.json has no baseline_profile_id")
        suite = suites.get(exp["workflow"]) if exp.get("workflow") in suites.names() else None
        compared = compare_profiles(
            summary["by_profile"],
            summary["trials"],
            baseline_profile_id=baseline_id,
            profile_specs=profile_specs,
            suite_compare=getattr(suite, "compare_metrics", None) if suite else None,
        )
        if curves:
            compared["effort_curves"] = curves
        return compared

    if args.effort_curves:
        raise ValueError("--effort-curves requires --run")

    if args.baseline_run is None or args.candidate_run is None:
        raise ValueError("compare requires either --run or both --baseline-run and --candidate-run")

    base_summary = read_json(args.baseline_run / "summary.json")
    cand_summary = read_json(args.candidate_run / "summary.json")
    base_plan = (base_summary.get("evidence") or {}).get("plan") or {}
    cand_plan = (cand_summary.get("evidence") or {}).get("plan") or {}
    if base_plan.get("dataset_digest") != cand_plan.get("dataset_digest"):
        raise ValueError("cross-run comparison requires identical dataset_digest")
    if (base_plan.get("corpus") or {}).get("digest") != (cand_plan.get("corpus") or {}).get("digest"):
        raise ValueError("cross-run comparison requires identical corpus digest")

    base_profiles = sorted(base_summary["by_profile"])
    cand_profiles = sorted(cand_summary["by_profile"])
    base_pid = args.baseline_profile or (base_profiles[0] if len(base_profiles) == 1 else None)
    cand_pid = args.candidate_profile or (cand_profiles[0] if len(cand_profiles) == 1 else None)
    if not base_pid or base_pid not in base_summary["by_profile"]:
        raise ValueError(f"specify a valid --baseline-profile from {base_profiles}")
    if not cand_pid or cand_pid not in cand_summary["by_profile"]:
        raise ValueError(f"specify a valid --candidate-profile from {cand_profiles}")

    base_key = f"baseline:{base_pid}"
    cand_key = f"candidate:{cand_pid}"
    merged_profiles = {
        base_key: base_summary["by_profile"][base_pid],
        cand_key: cand_summary["by_profile"][cand_pid],
    }
    base_specs = {
        p["id"]: p for p in (base_plan.get("experiment") or {}).get("profiles", []) if isinstance(p, dict) and "id" in p
    }
    cand_specs = {
        p["id"]: p for p in (cand_plan.get("experiment") or {}).get("profiles", []) if isinstance(p, dict) and "id" in p
    }
    merged_specs: dict[str, dict[str, Any]] = {}
    if base_pid in base_specs:
        merged_specs[base_key] = base_specs[base_pid]
    if cand_pid in cand_specs:
        merged_specs[cand_key] = cand_specs[cand_pid]
    merged_rows = [{**r, "profile_id": base_key} for r in base_summary["trials"] if r.get("profile_id") == base_pid] + [
        {**r, "profile_id": cand_key} for r in cand_summary["trials"] if r.get("profile_id") == cand_pid
    ]
    workflow = (base_plan.get("experiment") or {}).get("workflow")
    suite = suites.get(workflow) if workflow in suites.names() else None
    return compare_profiles(
        merged_profiles,
        merged_rows,
        baseline_profile_id=base_key,
        profile_specs=merged_specs or None,
        suite_compare=getattr(suite, "compare_metrics", None) if suite else None,
    )


def _run(args, *, suites: SuiteRegistry, interfaces: InterfaceRegistry):
    harbor_version = check_harbor_version(args.harbor_bin)
    suite, interface, plan = _prepare(args, suites=suites, interfaces=interfaces, harbor_version=harbor_version)
    experiment, dataset = plan["experiment"], plan["dataset"]
    files_digest = suite.verify(args.snapshot, plan["corpus"])
    run_id = uuid.uuid4().hex
    card = read_json(args.rate_card) if args.rate_card else None
    save_json(args.out / "plan.json", plan)
    save_json(args.out / "dataset.json", dataset)
    save_json(args.out / "experiment.json", experiment)
    save_json(
        args.out / "source.json",
        {
            "snapshot": str(args.snapshot.resolve()) if args.snapshot else None,
            "prompts_dir": experiment.get("prompts_dir"),
            "files_digest": files_digest,
            "started_at": datetime.now(UTC).isoformat(),
            "run_id": run_id,
            "env_type": args.env,
            "harbor_version": harbor_version,
        },
    )
    results = _execute_candidates(suite, interface, plan, args.snapshot, args.out, args)
    _price_candidates(plan, results, card)
    save_json(args.out / "results.json", results)
    grades = _grade(suite, plan, results, args.snapshot, args.out, args, card, run_llm=True)
    report = _report(args.out, suite, plan, results, grades, run_id=run_id)
    return {
        "run": str(args.out),
        "summary": report["json"],
        "viewer_command": report["viewer_command"],
        "trial_count": len(plan["trials"]),
    }


def _regrade(args, suite, origin, plan, results, prior, *, card: dict | None):
    source = read_json(origin / "source.json")
    snapshot = Path(source["snapshot"]) if source.get("snapshot") else None
    if source.get("prompts_dir"):
        suite.set_prompts_dir(Path(source["prompts_dir"]))
    suite.verify(snapshot, plan["corpus"], source["files_digest"])
    _price_candidates(plan, results, card)
    if args.rejudge:
        check_harbor_version(args.harbor_bin)
    return _grade(suite, plan, results, snapshot, args.out, args, card, prior, run_llm=bool(args.rejudge))


def _validate_command(args, *, suites: SuiteRegistry, interfaces: InterfaceRegistry) -> dict[str, Any]:
    suite = suites.get(args.workflow)
    iface_id = args.interface or suite.default_interface
    if iface_id not in suite.interfaces:
        raise ValueError(
            f"workflow {suite.workflow!r} does not support interface {iface_id!r}; supported: {list(suite.interfaces)}"
        )
    interface = interfaces.get(iface_id) if iface_id in interfaces.names() else None
    dataset_path = args.dataset if args.dataset is not None else suite.default_dataset_path()
    if dataset_path is None:
        raise ValueError(f"workflow {suite.workflow!r} has no default dataset; pass --dataset")
    snapshot_path = args.snapshot if args.snapshot is not None else suite.default_snapshot_path()
    return validate_suite(
        suite,
        dataset=dataset_path,
        snapshot=snapshot_path,
        interface=interface,
        prompts_dir=args.prompts_dir,
    )


def _command(args, *, suites: SuiteRegistry, interfaces: InterfaceRegistry, campaigns: Mapping[str, Any]):
    _validate_fail_under(getattr(args, "fail_under", None))
    if args.command in campaigns:
        return campaigns[args.command].command(args)
    if args.command == "suites":
        return {
            "suites": [
                {
                    "workflow": reg.workflow,
                    "interfaces": list(reg.suite_cls.interfaces),
                    "default_interface": reg.suite_cls.default_interface,
                    "supports_oracle": bool(reg.suite_cls.supports_oracle),
                    "supports_user_agent": bool(reg.suite_cls.supports_user_agent),
                    "distribution": reg.distribution,
                }
                for reg in suites.list()
            ],
            "interfaces": [{"id": reg.id, "distribution": reg.distribution} for reg in interfaces.list()],
        }
    if args.command == "validate":
        return _validate_command(args, suites=suites, interfaces=interfaces)
    if args.command == "snapshot":
        return suites.get(args.workflow).snapshot(args.source, args.revision, args.out)
    if args.command == "plan":
        _, _, plan = _prepare(args, suites=suites, interfaces=interfaces)
        save_json(args.out, plan)
        return {"plan": str(args.out), "trial_count": len(plan["trials"])}
    if args.command == "compare":
        return _compare_command(args, suites)
    if args.out.exists() and any(args.out.iterdir()):
        raise ValueError("Use a new private output directory")
    if args.command == "run":
        return _run(args, suites=suites, interfaces=interfaces)
    origin, plan, results, prior = _run_context(args.run)
    suite = suites.get(plan["experiment"]["workflow"])
    if args.command == "review":
        grades = validate_human_reviews(read_json(args.reviews), results)
        all_grades = prior + grades
    else:
        card = read_json(args.rate_card) if args.rate_card else None
        prior_updated = _reprice_prior_judges(prior, plan, card)
        grades = _regrade(args, suite, origin, plan, results, prior_updated, card=card)
        all_grades = prior_updated + grades
    report = _report(args.out, suite, plan, results, all_grades, origin=origin)
    return {
        "summary": report["json"],
        "viewer_command": report["viewer_command"],
        "new_grades": len(grades),
    }


def main(
    argv=None,
    *,
    suites: SuiteRegistry | None = None,
    interfaces: InterfaceRegistry | None = None,
    campaigns: Mapping[str, Any] | None = None,
):
    active_campaigns = dict(campaigns or {})
    args = _parser(active_campaigns).parse_args(argv)
    suite_reg = suites if suites is not None else discover_suites()
    iface_reg = interfaces if interfaces is not None else discover_interfaces()
    try:
        result = _command(args, suites=suite_reg, interfaces=iface_reg, campaigns=active_campaigns)
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        print(f"Evaluation command failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    if args.command == "validate" and not result.get("passed", False):
        return 1
    fail_under = getattr(args, "fail_under", None)
    if fail_under is not None:
        summary_data = read_json(Path(result["summary"]))
        success_rate = (summary_data.get("totals") or {}).get("success_rate")
        if success_rate is None or success_rate < fail_under:
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
