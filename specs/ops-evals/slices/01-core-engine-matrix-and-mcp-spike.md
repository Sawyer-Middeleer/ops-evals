# Slice 01 — `ops-evals` Core Engine, Matrix Deltas & Harbor MCP/Skill Spike

## Contract Unlocked

Establishes `ops-evals` (`Sawyer-Middeleer/ops-evals`, Python package `ops_evals`, CLI `ops-evals`) as a standalone, Python `>=3.11` Harbor evaluation engine with plugin discovery (`ops_evals.suites`, `ops_evals.interfaces`), parameterized `PathPolicy`, package-safe `revisions()`, structured `task.toml` (`[[environment.mcp_servers]]`), local skill content hashing, `(model × effort × skill)` matrix expansion with `baseline_profile_id` comparison deltas, and an empirically verified live Harbor `0.28.x` MCP + Skill smoke on `--env modal`.

## API Seam & Module Ownership

### Package & Entry Points (`ops-evals/pyproject.toml`)
- `name = "ops-evals"`, `requires-python = ">=3.11"`, `dependencies = ["jsonschema>=4.20,<5", "pyyaml>=6.0,<7"]` (zero `harbor`, `modal`, or `droid-sdk`).
- Console script: `ops-evals = "ops_evals.cli:main"`.
- Entry-point groups: `ops_evals.suites`, `ops_evals.interfaces`.

### Modules under `src/ops_evals/`
1. **`primitives.py`** — lifted from `revi-ops`: `digest`, `safe_id`, `json_value`, `save_json`, `read_json`.
2. **`path_safety.py`** — parameterized `PathPolicy` frozen dataclass + `DEFAULT_POLICY` containing **only** generic secret/VCS exclusions (`.git`, `.ssh`, `.aws`, `.azure`, `.gnupg`, `.env*`, key/cert suffixes, auth stems, Windows reserved names, symlinks/reparse points — **zero** `personal-writing` or `openclaw/ssh` paths). Functions `permitted(path, *, policy=DEFAULT_POLICY)`, `relative_path`, `linked`, `local_files(root, *, policy=DEFAULT_POLICY)`, `copy_permitted_tree(source, dest, *, policy=DEFAULT_POLICY)`, `file_manifest(root, *, policy=DEFAULT_POLICY)`, `diff_manifest(root, before, *, policy=DEFAULT_POLICY)`.
3. **`registry.py`** — isolated `SuiteRegistry` and `InterfaceRegistry` backed by `importlib.metadata.entry_points`; hard-fails on duplicate IDs or `entry_point.name != cls.workflow` / `cls.id`.
4. **`harbor/`**:
   - `types.py` — `ProfileSpec` (adds optional `tags: dict[str, str]` excluded from Harbor `AgentConfig`), `UserAgentSpec`, `McpServerSpec(name, command, args=(), transport="stdio", env={})`, `CompiledTask`, `HarborJobSpec`, `HarborTrialRecord`.
   - `config.py` — lifted from `revi-ops`, generalizing Modal default `app_name` from `"revi-workflow-evaluations"` to `"ops-evals"` (overridable via `env_kwargs` or `OPS_EVALS_MODAL_APP`), enforcing `_reject_secret_keys` on `McpServerSpec.env`, validating that every local `profile.skills` path exists as a real non-linked directory at plan time, and keeping Harbor Hub flags blocked.
   - `task_toml.py` — sole owner of `render_task_toml(*, agent_timeout_sec, verifier_timeout_sec=60, cpus=1, memory_mb=1024, storage_mb=2048, mcp_servers=()) -> str` emitting valid TOML with `[[environment.mcp_servers]]` tables (`name`, `transport = "stdio"`, `command`, `args`, optional `env`), plus LF-normalized `write_task_files`.
   - `runner.py` — lifted from `revi-ops` (`check_harbor_version` message updated from `revi-ops` to `ops-evals`).
   - `parser.py` — lifted from `revi-ops`, hardening `_path_matches` for `skills` so two distinct directories sharing a basename (e.g. `v1/managing-crm` vs. `v2/managing-crm`) match on full normalized relative suffix without ambiguous collisions.
5. **`dataset.py`, `accounting.py`, `grading.py`** — lifted cleanly from `revi-ops` (`artifact_digest` byte-identical so `revi-ops` `skills/` stays compatible).
6. **`suite.py`** — lifted `EvaluationSuite` ABC upgraded with:
   - `interfaces: ClassVar[tuple[str, ...]] = ("local-files",)` and `default_interface: ClassVar[str] = "local-files"`.
   - **Package-root-safe `revisions(harbor_version, interface=None)`:** hashes engine `.py` files relative to `Path(__file__).parent` (`engine:<rel>`), suite files relative to `self.source_dir` (`suite:<rel>`), and interface files relative to `interface.source_dir` (`interface:<rel>`) — never calling `path.relative_to(ROOT)` across package boundaries.
   - Optional `compare_metrics(baseline_metrics, candidate_metrics) -> dict` hook for domain-specific comparison deltas.
7. **`planning.py`** — schema v2 validation upgraded with:
   - Optional `interface: str` (validated against `suite.interfaces`, included in `plan_id`).
   - Optional `matrix` shorthand (`models` × `skill_variants`) expanding deterministically into `profiles` with `tags` (`{"model_group", "skill_variant"}`) — mutually exclusive with raw `profiles`.
   - Optional `baseline_profile_id: str` (must match an expanded profile ID).
   - Content-addressed `skill_digests` computed via `path_safety.file_manifest` over every local `profile.skills` directory and recorded in `plan.json` (included in `plan_id` so in-place `SKILL.md` edits produce a new plan identity).
8. **`metrics.py` & `reporting.py`** — add `compare_profiles(by_profile, rows, *, baseline_profile_id, profile_specs, suite_compare=None) -> dict` emitting `summary.json["comparison"]`:
   - Per-profile deltas vs. baseline: `success_rate`, `completion_rate`, `pass_at_1`, `pass_pow_k_exact`, `median_elapsed_ms`, `estimated_usd_total`, `estimated_usd_per_passed_trial`.
   - Paired per-case outcomes (`improved_cases`, `regressed_cases`, `unchanged_cases`, per-case rates) and `regression_gate` (`new_regression_failures`).
   - `suite_deltas` from `suite.compare_metrics(...)`.
   - Honest `null` whenever either side is missing/incomplete (never coerced to `0.0`).
9. **`cli.py`** — `ops-evals` subcommands: `suites`, `snapshot`, `plan`, `run`, `grade`, `review`, `compare` (offline single-run baseline override or cross-run comparison asserting matching `dataset_digest` and `corpus.digest`). Exposes `main(argv=None, *, campaigns=None)` so `revi-ops` injects `CAMPAIGNS["skill"]` cleanly in Slice 04.

## Fail-Fast Empirical Spike (Required Before Moving to Slice 02)

Execute and record the empirical results of four live probes in this slice so Slices 02–03 carry zero guesswork:
1. **Install Harbor `0.28.x` & inspect adapters:** Run `uv tool install --python 3.12 "harbor[modal]"`, verify `harbor --version`, run `harbor job schema` + `harbor task schema` against our compiled outputs, and inspect installed `claude_code.py` and `codex.py` adapter handling of `[[environment.mcp_servers]]` (`transport = "stdio"`) and `skills`.
2. **Live `--env modal` MCP + Skill triple-risk smoke (<\$0.50):** Build a tiny 1-task fixture with `HARBOR_BASE_DOCKERFILE`, a 40-line stdlib `stdio` MCP `echo` server logging to `/var/log/ops-evals-mcp/echo.jsonl`, and two local skill directories (`skill-v1/` vs. `skill-v2/` instructing distinct response tags). Run `claude-code` and `codex` on `--env modal`.
3. **Verify real outputs end-to-end:** Confirm (a) both agents invoke the `stdio` MCP tool (verified in `echo.jsonl` and `trajectory.json`), (b) both respect `skill-v1` vs. `skill-v2` (not a silent no-op), (c) `HARBOR_BASE_DOCKERFILE` succeeds cleanly (fixing non-root user or missing OS packages immediately if `claude-code` rejects root), (d) `parse_job_results` joins real `result.json` cleanly, and (e) `normalize_harbor_usage` records real tokens/cost.
4. **Record locked findings** in this slice file and `specs/ops-evals/README.md` before starting Slice 02.

## Human Review / Playable Checkpoint

Operator runs `ops-evals plan` on a sample `(model × effort × skill)` matrix fixture, inspects `skill_digests` and `ops-evals compare` output on a sample `summary.json`, and inspects the live Slice 01 MCP + Skill spike run in `harbor view`.

## Verification Gates

- **Unit & contract tests (`write-tests`, deterministic offline on Python 3.11 + 3.12):**
  - Port all core unit tests (`test_primitives.py`, `test_path_safety.py`, `test_harbor_{config,parser,runner}.py`, `test_accounting.py`, `test_grading.py`, `test_metrics.py`, `test_reporting.py`).
  - New tests: `test_registry.py` (entry-point discovery, duplicate hard-fail, cross-package `revisions()` outside `ops_evals` root), `test_task_toml.py` (valid TOML round-trip with `tomllib`, `[[environment.mcp_servers]]`, secret rejection), matrix expansion + `skill_digests` sensitivity on `SKILL.md` edits, same-basename skill dir parser join (`v1/skill` vs. `v2/skill`), `compare_profiles` null-safety & paired wins/losses/regressions.
  - Live `harbor job schema` + `harbor task schema` validation tests (skipped only when `harbor` binary is absent on CI).
- **Live flow (Spike):** Recorded outcomes of the `--env modal` MCP + Skill smoke on `claude-code` and `codex` (real Harbor `0.28.x`, zero stubs).
- **Adversarial throwaway probe (`probe-changes`, discarded before commit):** Feed Revi-private paths (`personal-writing/`), secret keys inside `McpServerSpec.env`, duplicate profile signatures with same-basename skill dirs, and missing cost counters into `compare_profiles` — confirm every boundary fails closed or reports `null` honestly.

## Delegated Decisions

- Exact CLI table formatting for `ops-evals suites` and `ops-evals compare` stdout output (JSON remains the authoritative contract via `--json` / `summary.json`).
- Exact internal layout of `engine.py` vs. `cli.py` helpers.

## Must Stay Green

- `pytest` and `ruff check .` + `ruff format --check .` in `ops-evals` on Python 3.11+.
- Zero Revi-private strings (`personal-writing`, `openclaw`, `revi-workflow-evaluations`) anywhere under `ops-evals/src/`.

## Feedback That Would Change This Slice

- If the Slice 01 live spike reveals that Harbor `0.28.x`'s `claude-code` or `codex` adapter does not wire `transport = "stdio"` MCP servers (or requires `streamable-http` on `127.0.0.1`, or rejects `root`), stop and adjust `McpServerSpec` / `HARBOR_BASE_DOCKERFILE` and record the verified transport before starting Slice 02.
