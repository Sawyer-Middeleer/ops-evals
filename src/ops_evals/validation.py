"""Suite-agnostic integrity validator: dataset preparation, zero label leakage, and oracle/nop checks."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from .dataset import read_dataset
from .path_safety import linked
from .suite import EvaluationSuite

FORBIDDEN_LEAKAGE_KEYS: tuple[str, ...] = (
    "oracle_submission",
    "oracle_report",
    "oracle_mcp_calls",
    "allowed_scope",
    "disallowed_sources",
    "should_abstain",
)


def _scan_leakage(task_dir: Path) -> list[dict[str, str]]:
    leaks: list[dict[str, str]] = []
    targets: list[tuple[str, Path]] = []
    for name in ("instruction.md", "task.toml"):
        candidate = task_dir / name
        if candidate.exists() or linked(candidate):
            targets.append((name, candidate))

    env_dir = task_dir / "environment"
    if linked(env_dir):
        leaks.append({"path": "environment", "key": "symlink_denied"})
    elif env_dir.is_dir():
        for path in sorted(env_dir.rglob("*")):
            rel = path.relative_to(task_dir).as_posix()
            if linked(path):
                leaks.append({"path": rel, "key": "symlink_denied"})
                continue
            if path.is_file():
                targets.append((rel, path))

    for rel, file_path in targets:
        if linked(file_path):
            leaks.append({"path": rel, "key": "symlink_denied"})
            continue
        text = file_path.read_text(encoding="utf-8", errors="replace")
        for key in FORBIDDEN_LEAKAGE_KEYS:
            if key in text:
                leaks.append({"path": rel, "key": key})
    return leaks


def validate_suite(
    suite: EvaluationSuite,
    *,
    dataset: dict[str, Any] | Path | None = None,
    snapshot: Path | None = None,
    interface: Any = None,
    prompts_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate dataset preparation, zero label leakage, deterministic oracle grading, and nop rejection."""
    if prompts_dir is not None:
        suite.set_prompts_dir(prompts_dir)
    if dataset is None:
        default_ds = suite.default_dataset_path()
        if default_ds is None:
            raise ValueError(f"workflow {suite.workflow!r} has no default dataset; pass --dataset")
        dataset_obj = read_dataset(default_ds)
    elif isinstance(dataset, (str, Path)):
        dataset_obj = read_dataset(Path(dataset))
    elif isinstance(dataset, dict):
        dataset_obj = dataset
    else:
        raise ValueError("dataset must be a dict, Path, or None")

    resolved_snapshot = Path(snapshot) if snapshot is not None else suite.default_snapshot_path()
    cases = dataset_obj.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("dataset.cases must be nonempty")

    corpus_manifest = suite.prepare(dataset_obj, resolved_snapshot)
    failures: list[dict[str, Any]] = []
    case_reports: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="ops-evals-validate-") as tmp:
        tmp_root = Path(tmp)
        for case in cases:
            cid = str(case["id"])
            task_dir = tmp_root / cid
            suite.compile_candidate_task(
                case,
                dataset_obj,
                resolved_snapshot,
                task_dir,
                timeout_seconds=120,
                include_oracle=True,
                interface=interface,
            )
            leaks = _scan_leakage(task_dir)
            if leaks:
                failures.append({"case_id": cid, "check": "zero_leakage", "leaks": leaks})

            oracle_passed: bool | None = None
            oracle_deterministic: bool | None = None
            if suite.supports_oracle:
                res1 = suite.simulate_oracle(case, dataset_obj, resolved_snapshot, interface=interface)
                g1 = suite.grade_trial(case, res1, resolved_snapshot, dataset_obj)
                res2 = suite.simulate_oracle(case, dataset_obj, resolved_snapshot, interface=interface)
                g2 = suite.grade_trial(case, res2, resolved_snapshot, dataset_obj)
                oracle_passed = g1.get("passed") is True and g2.get("passed") is True
                oracle_deterministic = (
                    g1.get("passed") == g2.get("passed")
                    and g1.get("checks") == g2.get("checks")
                    and g1.get("checklist") == g2.get("checklist")
                    and g1.get("artifact_digest") == g2.get("artifact_digest")
                )
                if not oracle_passed:
                    failures.append(
                        {
                            "case_id": cid,
                            "check": "oracle_passed",
                            "passed_1": g1.get("passed"),
                            "passed_2": g2.get("passed"),
                            "checks": g1.get("checks"),
                        }
                    )
                if not oracle_deterministic:
                    failures.append({"case_id": cid, "check": "oracle_deterministic"})

            nop_res = suite.simulate_nop(case, dataset_obj, resolved_snapshot, interface=interface)
            nop_grade = suite.grade_trial(case, nop_res, resolved_snapshot, dataset_obj)
            nop_failed = nop_grade.get("passed") is False
            if not nop_failed:
                failures.append({"case_id": cid, "check": "nop_failed", "nop_passed": nop_grade.get("passed")})

            case_reports.append(
                {
                    "case_id": cid,
                    "zero_leakage": not leaks,
                    "oracle_passed": oracle_passed,
                    "oracle_deterministic": oracle_deterministic,
                    "nop_failed": nop_failed,
                }
            )

    report: dict[str, Any] = {
        "workflow": suite.workflow,
        "interface": getattr(interface, "id", suite.default_interface),
        "corpus_digest": corpus_manifest.get("digest"),
        "case_count": len(cases),
        "supports_oracle": bool(suite.supports_oracle),
        "passed": len(failures) == 0,
        "cases": case_reports,
        "failures": failures,
    }
    if prompts_dir is not None:
        report["prompts_dir"] = str(Path(prompts_dir).resolve())
    return report
