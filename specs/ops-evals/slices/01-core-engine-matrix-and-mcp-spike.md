# Slice 01 — Core Engine, Effort Curves, Traces, Non-Root Harbor & Validator

## Contract

Establishes `ops-evals` (Python package `ops_evals`, CLI `ops-evals`) as a standalone, Python `>=3.11` Harbor evaluation engine with plugin discovery (`ops_evals.suites`, `ops_evals.interfaces`), parameterized `PathPolicy`, package-safe `revisions()`, non-root Harbor `task.toml` (`[agent] user = "opsagent"`, `[verifier] user = "root"`, `[[environment.mcp_servers]]`), local skill content hashing, `(model × effort × skill)` matrix expansion, `effort_curves` + Pareto frontier reporting, ATIF trajectory loop/effort diagnostics, `ops-evals validate`, and `--fail-under` CI gating.

## API Seam & Module Ownership

### Package & Entry Points (`pyproject.toml`)
- `name = "ops-evals"`, `requires-python = ">=3.11"`, `dependencies = ["jsonschema>=4.20,<5", "pyyaml>=6.0,<7"]` (zero `harbor`, `modal`, or `droid-sdk` imports).
- Console script: `ops-evals = "ops_evals.cli:main"`.
- Entry-point groups: `ops_evals.suites`, `ops_evals.interfaces`.

### Modules under `src/ops_evals/`
1. **`primitives.py`** — `digest`, `safe_id`, `json_value`, `save_json`, `read_json`.
2. **`path_safety.py`** — parameterized `PathPolicy` frozen dataclass + `DEFAULT_POLICY` containing generic secret/VCS exclusions (`.git`, `.ssh`, `.aws`, `.azure`, `.gnupg`, `.env*`, key/cert suffixes, auth stems, Windows reserved names, symlinks/reparse points). Functions `permitted`, `relative_path`, `linked`, `local_files`, `copy_permitted_tree`, `file_manifest`, `diff_manifest`.
3. **`registry.py`** — isolated `SuiteRegistry` and `InterfaceRegistry` backed by `importlib.metadata.entry_points`; hard-fails on duplicate IDs or mismatched `entry_point.name`.
4. **`harbor/`**:
   - `types.py` — `ProfileSpec` (`tags`, `reasoning_effort`, `skills`, `prompt_template`), `UserAgentSpec`, `McpServerSpec(name, command, args=(), transport="stdio")`, `CompiledTask`, `HarborJobSpec`, `HarborTrialRecord` (`failure_category`, `requested_effort`, `observed_effort`, `trace_summary`).
   - `config.py` — Modal default `app_name` `"ops-evals"` (overridable via `env_kwargs` or `OPS_EVALS_MODAL_APP`), `_reject_secret_keys`, local-only `profile.skills` validation, and Harbor Hub flag blocking.
   - `task_toml.py` — sole owner of `render_task_toml(*, agent_timeout_sec, verifier_timeout_sec=60, agent_user="opsagent", verifier_user="root", cpus=1, memory_mb=1024, storage_mb=2048, mcp_servers=()) -> str` emitting `schema_version = "1.4"` and `[[environment.mcp_servers]]`, plus LF-normalized `write_task_files`.
   - `runner.py` — subprocess-only Harbor `0.28.x` invocation (`check_harbor_version`, `run_harbor_job`).
   - `parser.py` — joins `result.json` with planned trials, classifies `failure_category` (`"timeout"`, `"infra_error"`, `"agent_error"`), verifies `agent/trajectory.json` containment before invoking `inspect_trajectory`, and preserves full relative suffix matching on `skills`.
5. **`traces.py`** — stdlib-only ATIF `trajectory.json` inspector (`inspect_trajectory`) with symlink containment verification, returning `step_count`, `agent_step_count`, `tool_call_count`, `tool_error_count`, `observed_efforts`, `has_reasoning_content`, and `repeated_tool_loops`.
6. **`grading.py`** — `artifact_digest`, `deterministic_grade`, `checklist_grade(..., require_all_criteria=True)`, `judge_request`, `judge_grade(..., require_all_criteria=True)`, `zero_side_effects_check`, and `validate_human_reviews`.
7. **`suite.py`** — `EvaluationSuite` ABC declaring `HARBOR_BASE_DOCKERFILE` (with `opsagent` UID/GID `10001`), `interfaces`, `default_interface`, `supports_oracle`, `supports_user_agent`, `revisions(harbor_version, interface=None)`, `compare_metrics`, and validation hooks (`default_dataset_path`, `default_snapshot_path`, `simulate_oracle`, `simulate_nop`).
8. **`planning.py`** — schema v2 validation, `expand_matrix` (`models` × optional `efforts` × optional `skill_variants`), local `skill_digests`, and content-addressed `plan_id` / `dataset_digest`.
9. **`metrics.py` & `reporting.py`** — `pass_at_k`, `pass_pow_k`, `risk_coverage`, `compare_profiles`, `effort_curves` (ordered along `EFFORT_ORDER`, computing `cost_per_solved_task_usd` and `pareto_frontier_profile_ids`), `completed_coverage`, `infra_errors`, `agent_errors`, and `trace_diagnostics` in `summary.json` v2.
10. **`validation.py`** — suite-agnostic `validate_suite(suite, *, dataset, snapshot, interface=None)` verifying dataset preparation, zero forbidden label leakage or symlinks in compiled `instruction.md`/`task.toml`/`environment/`, deterministic double-run `oracle` pass, and `nop` failure.
11. **`cli.py`** — `ops-evals` subcommands: `suites`, `validate`, `snapshot`, `plan`, `run` (`--fail-under`), `grade` (`--fail-under`), `review`, `compare` (`--effort-curves`, `--baseline`, `--baseline-run`/`--candidate-run`).

## Verification Gates

- Unit & contract tests: `tests/test_harbor.py`, `tests/test_planning_metrics_reporting.py`, `tests/test_traces_and_validation.py`, plus Harbor CLI schema checks (`harbor job schema`, `harbor task schema`).
- Zero secret serialization, zero Harbor Hub uploads, and strict `null` emission for missing counters.
