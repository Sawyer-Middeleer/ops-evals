# Slice 04 — `revi-ops` Hard Cutover onto `ops-evals`

## Contract Unlocked

Completes the hard cutover of `revi-ops` (`ops/workflow_evaluations/`) onto the pinned `Sawyer-Middeleer/ops-evals` package with zero duplicated engine or procurement code, registers `vault-knowledge` cleanly via Python `entry_points`, preserves `revi-ops`'s Python 3.11 / `modal==1.7.0` / `droid-sdk>=0.4.0` production pins, and keeps local client-OAuth `ops/workflow_evaluations/skills/` (`CAMPAIGNS["skill"]`) 100% untouched and green.

## API Seam & Module Ownership (`revi-ops` repo)

### Dependency Pin & Plugin Registration (`revi-ops/pyproject.toml`)
- Add `ops-evals @ git+https://github.com/Sawyer-Middeleer/ops-evals.git@<40-char-sha>` (immutable commit SHA from `ops-evals` `main` after Slices 01–03 merge).
- Keep `requires-python = ">=3.11"`, `modal==1.7.0`, `droid-sdk>=0.4.0`, `jsonschema==4.26.0`, `pyyaml==6.0.3` untouched.
- Register `vault-knowledge` as an `ops-evals` suite plugin:
  ```toml
  [project.entry-points."ops_evals.suites"]
  vault-knowledge = "ops.workflow_evaluations.vault_knowledge.suite:VaultKnowledge"
  ```

### Hard Deletions in `revi-ops` (Zero Duplicated Engine, Zero Compat Shims)
Delete these moved/duplicated files and directories completely:
- Engine modules: `ops/workflow_evaluations/{accounting,catalog,dataset,metrics,primitives,reporting,suite}.py` and `ops/workflow_evaluations/harbor/`
- Procurement suite: `ops/workflow_evaluations/procurement_form/`, `declarations/workflow-evaluations/procurement-form/`, `instructions/workflow-evaluations/procurement-form/`, `tests/workflow_evaluations/procurement_form/`
- Moved engine tests: `tests/workflow_evaluations/test_{accounting,grading,harbor_config,harbor_parser,harbor_runner,metrics,primitives,reporting}.py`

### Retained `revi-ops` Files (Strictly Revi-Private Concerns & Untouched `skills/` Boundary)
1. **`ops/workflow_evaluations/skills/`** — **0 lines changed** (`git diff -- ops/workflow_evaluations/skills/` must be empty).
2. **4 thin non-duplicating boundary files** preserving exact imports for untouched `skills/`:
   - `ops/workflow_evaluations/path_safety.py` — defines Revi's private `POLICY` extending `ops_evals.path_safety.DEFAULT_POLICY` with `personal-writing`, `revi-systems/tech-config/openclaw/ssh`, and `tech-config/openclaw/ssh`, and binds `linked`, `permitted`, `relative_path`, `local_files`, `copy_permitted_tree`, `file_manifest`, `diff_manifest` to that policy.
   - `ops/workflow_evaluations/planning.py` — 2-line binding: `from ops_evals.primitives import digest` (re-export for `skills/`).
   - `ops/workflow_evaluations/grading.py` — 2-line binding: `from ops_evals.grading import artifact_digest` (re-export for `skills/`).
   - `ops/workflow_evaluations/cli.py` — ~12-line entrypoint delegating to `ops_evals.cli.main(argv, campaigns={"skill": skill_campaign})`.
3. **`ops/workflow_evaluations/vault_knowledge/`**:
   - `suite.py` (`workflow = "vault-knowledge"`), `grading.py` (update absolute import `from ops.workflow_evaluations.grading import deterministic_grade` → `from ops_evals.grading import deterministic_grade`), `metrics.py`, `snapshot.py` (continues using Revi's `..path_safety` so `personal-writing` and `openclaw/ssh` stay excluded), `collector.py`.
   - Update `declarations/workflow-evaluations/vault-knowledge/development-experiment.json` (`"workflow": "vault-knowledge"`).
4. **Retained `revi-ops` tests**:
   - `tests/workflow_evaluations/test_path_safety.py` — retains Revi-private exclusion checks (`personal-writing`, `openclaw/ssh`) and `test_skills_evaluation_suite_never_imports_vault_knowledge()`.
   - `tests/workflow_evaluations/vault_knowledge/test_{cli,grading}.py` — updated to import `ops_evals.harbor` / `ops_evals.planning` and `"vault-knowledge"`.
   - `tests/workflow_evaluations/skills/*` and `tests/workflow_evaluations/test_skill_planning.py` — untouched and green.
5. **Docs sync**: Update `revi-ops/README.md` (and `guides/cloud/content.js` only if workflow evaluations are referenced there; verify `tests/test_guides.py`).

## Human Review / Playable Checkpoint

1. In `revi-ops`, run `uv sync --extra cloud --group dev --frozen` on Python 3.11 and run `uv run --extra cloud --group dev --frozen ops-evals suites` → confirms all 3 suites are discovered (`sales-procurement`, `crm-attio`, `vault-knowledge`).
2. Run `uv run --extra cloud --group dev --frozen python -m ops.workflow_evaluations.cli --help` → confirms both `skill` campaign commands and Harbor commands (`plan`, `run`, `grade`, `review`, `compare`) work seamlessly.

## Verification Gates

- **Dependency & boundary checks (`revi-ops` on Python 3.11):**
  - `uv lock --check` and `uv sync --extra cloud --group dev --frozen` succeed on Python 3.11 with `modal==1.7.0` and `droid-sdk>=0.4.0` unchanged.
  - `git diff -- ops/workflow_evaluations/skills/` is empty.
  - Grep hygiene check confirms zero remaining imports of deleted `ops.workflow_evaluations.{harbor,metrics,accounting,reporting,suite,procurement_form}` inside `revi-ops`.
- **Unit & CLI suites (`revi-ops`):**
  - `pytest tests/workflow_evaluations/` (`skills/`, `test_skill_planning.py`, `test_path_safety.py`, `vault_knowledge/`).
  - `pytest tests/cloud/execution/test_boundaries.py tests/test_guides.py`.
  - `ruff check .` and `ruff format --check .`.
  - Final full `pytest -q` pass once cutover is complete (multi-step spec closeout rule).
- **Entry-point discovery check:** Verified `ops-evals suites` discovers `vault-knowledge` alongside `sales-procurement` and `crm-attio`, and `VaultKnowledge().revisions()` succeeds across the `site-packages` (`ops_evals`) ↔ repo (`revi-ops`) boundary.

## Delegated Decisions

- Whether to add a thin `revi-ops` README pointer linking to `https://github.com/Sawyer-Middeleer/ops-evals`.

## Must Stay Green

- All `revi-ops` `skills/` tests, `vault_knowledge/` tests, `test_path_safety.py`, `test_boundaries.py`, `test_guides.py`, and full repo `ruff` + `pytest`.

## Feedback That Would Change This Slice

- If `revi-ops` CI requires pinning `ops-evals` via a PyPI wheel instead of a public GitHub HTTPS commit URL, publish `ops-evals` `0.1.0` to PyPI and replace the Git URL in `revi-ops/pyproject.toml` with `ops-evals==0.1.0`.
