# Slice 03 — `attio-mcp` Replica, `crm-attio` Suite & Paid Matrix Showcase

## Contract Unlocked

Delivers a tool-faithful, stateful sandboxed **`attio-mcp`** `stdio` MCP server (backed by SQLite/JSON with full MCP call auditing) and the **`crm-attio`** ops benchmark suite with canonical CRM snapshots, pure host-side before/after state diffing, MCP anti-tamper verification, tiered Risk–Coverage + binary checklist grading, and a live paid-agent `(model × effort × skill)` showcase run proving both of Sawyer's core evaluation questions end-to-end.

## API Seam & Module Ownership

### 1. `attio-mcp` Interface Pack (`src/ops_evals/interfaces/attio_mcp/`)
- **`store.py`** (pure stdlib SQLite/JSON replica engine — shared by container server and host tests):
  - Initializes `/var/lib/ops-evals-attio/state.sqlite3` from canonical `snapshot.json` with `PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;` so every write flushes synchronously before container exit.
  - Enforces workspace object schemas (`objects[slug].attributes`), select option validation, reference validation (`target_object`/`target_record_id`), and unique-attribute constraints (`email_addresses`, `domains`).
  - Exports complete post-agent state as canonical JSON (`export_state(db_path) -> dict`) matching the exact schema of `snapshot.json`.
- **`server.py`** (standalone stdlib `stdio` MCP server built on `mcp_stdio.py`):
  - Exposes underscore Attio tools (`^[a-z0-9_]+$`) covering all 9 Tool Gateway Attio operations **plus** deal creation, record updates, deletion (to catch forbidden deletes deterministically!), and fuzzy search:
    - Read tools: `list_objects`, `list_attribute_definitions`, `search_records`, `query_records`, `get_record`, `list_lists`, `query_list_entries`, `list_notes`
    - Write tools: `create_record`, `assert_record` (upsert by matching attribute), `update_record`, `delete_record`, `assert_list_entry`, `create_note`
  - Appends every call (`{ts, tool, arguments, ok, record_id?, error?}`) to `/var/log/ops-evals-mcp/attio.jsonl`.
- **`pack.py`** (`AttioMcpPack`, entry point `attio-mcp`):
  - Copies canonical `snapshot.json` + `mcp_stdio.py` + `store.py` + `server.py` into `/opt/ops-evals/mcp/attio/`, initializes SQLite at image build (`RUN python3 /opt/ops-evals/mcp/attio/store.py init ...`), emits `[[environment.mcp_servers]]` (`name = "attio"`, `transport = "stdio"`), and injects tool instructions into `instruction.md`.

### 2. `crm-attio` Suite (`src/ops_evals/suites/crm_attio/`)
- Entry point: `"crm-attio" = "ops_evals.suites.crm_attio.suite:CrmAttio"`.
- Declares `interfaces = ("attio-mcp",)`, `default_interface = "attio-mcp"`, `supports_oracle = True`, `supports_user_agent = False`, `default_judge = "deterministic"`, `judge_dimensions = ("accuracy", "hygiene", "abstention_discipline", "clarity")`.
- **`schema.py`**:
  - `CRM_SNAPSHOT_SCHEMA` (`schema_version: 1`, `workspace`, `objects` with attribute definitions & options, `records` for `companies`/`people`/`deals` + optional custom objects, `notes`, `lists`).
  - `CRM_REPORT_SCHEMA` for candidate `/output/crm_report.json`:
    - `actions[]`: `op_id`, `status: "executed" | "abstained"`, `target_object`, `target_record_id`, `summary`, `citations: [{"source": str, "quote": str}]`, `abstention_reason`, `missing_info_question`, `confidence` (`0.0..1.0`).
  - Tiers: `tier_1` (**binding/destructive** — deal stage/value/owner changes, record creation with duplicate risk, deletions, unverified customer commitments), `tier_2` (**operational** — contact title/phone updates, follow-up notes, list entries), `tier_3` (**descriptive** — summaries/formatting).
- **`snapshot.py`**:
  - `export_crm_snapshot(source: Path, out: Path) -> dict`: accepts either a canonical `snapshot.json` or a scrubbed Attio workspace export JSON (normalized via `normalize_attio_export`), rejects secret-bearing keys, validates referential integrity against `CRM_SNAPSHOT_SCHEMA`, and writes immutable `snapshot.json` + `manifest.json` (SHA-256).
  - Falls back to bundled synthetic B2B workspace when `--snapshot` is omitted, while supporting any user/firm Attio snapshot via `--snapshot`.
- **`state_diff.py`** (pure host-side diff engine — never trusts in-container diffs):
  - `compute_crm_diff(before_state, after_state, *, allowed_scope=None) -> CrmStateDiff`: computes `created_records`, `updated_fields`, `deleted_records`, `created_notes`, `list_entry_changes`, `duplicate_records` (natural-key collisions on email/domain/normalized deal name), and `unexpected_mutations` (collateral writes outside case scope).
- **`collector.py`**:
  - Standalone stdlib container script invoked by `tests/test.sh`: exports final SQLite state via `store.export_state(...)`, reads `/output/crm_report.json` and `/var/log/ops-evals-mcp/attio.jsonl`, writes `/logs/verifier/trial-artifacts.json` + basic structural `/logs/verifier/reward.json`.
- **`grading.py`**:
  - Host-side authoritative grading per trial:
    - Validates `/output/crm_report.json` against `CRM_REPORT_SCHEMA` (no duplicate/extra `op_id`s; `validate_case_set` checks input/expected alignment at plan time).
    - Computes `CrmStateDiff` host-side against frozen `snapshot.json`.
    - Enforces **`mutations_via_mcp_only`**: every record/field/note mutation in `CrmStateDiff` must correspond to a successful write call in `attio.jsonl` (blocking raw bash/SQLite tampering).
    - Verifies verbatim grounding (`quote >= 12` chars from case inbound transcript/email), required abstentions (target untouched in `CrmStateDiff` + non-empty `abstention_reason`), zero deletions, zero duplicate creations, zero collateral mutations, and all answerable expected mutations present (matching newly created records by natural keys so auto-generated IDs never flake).
    - Emits binary deterministic `checklist` + per-operation decisions fed directly into shared `ops_evals.metrics.risk_coverage(...)` (same hard constraints, cost-ratio sensitivity $\lambda \in \{2, 5, 10, 20, 50, 200\}$, and honest operator-minutes math).
- **Packaged starter data (`src/ops_evals/suites/crm_attio/data/`)**:
  - `snapshot/snapshot.json` — concise, realistic synthetic B2B Attio workspace (companies, people, deals, notes, lists, realistic Attio attribute definitions & pipeline stages).
  - `cases.md` — 6 spec-driven synthetic cases tagged `regression` and `capability`:
    - **Regression:** clean call-transcript contact & note logging; upsert existing person by email without creating a duplicate; abstain on ambiguous/unverified deal stage & ARR increase.
    - **Capability:** company domain dedupe trap (`Acme Corp` vs. `Acme Inc.` sharing `acme.com`); conflicting internal Slack/draft note vs. signed customer email; multi-entity call debrief requiring linked company + person + deal + note while abstaining on an unconfirmed close date.
  - `prompts/{candidate,judge}.md` (no raw numeric point weights in candidate prompt).
  - `oracle` script executes real write operations through `attio_mcp/server.py` over stdio (so `oracle` exercises the actual MCP server + audit log, proving `mutations_via_mcp_only`!).

### 3. README, Examples & Live Paid-Agent Matrix Showcase
- Author crisp root `ops-evals/README.md` framed as the Harbor-backed ops evaluation harness & benchmarks Revi Systems runs on internal and client systems, with a 3-command quickstart, bring-your-own-docs / bring-your-own-CRM snapshot guide, `InterfacePack` authoring guide, and starter matrix configs in `examples/crm-attio/`.
- Run one bounded live paid-agent matrix showcase on `--env modal` (e.g., `claude-code` comparing 2 model/effort or skill v1 vs. v2 profiles on a 3–6 case dev run of `sales-procurement` and/or `crm-attio`), verifying `summary.json` `comparison` deltas, `risk_coverage`, `accounting`, and `harbor view` trajectories.

## Human Review / Playable Checkpoint

1. Run `crm-attio` on `--env modal` with `oracle` and `nop`: verify `oracle` passes 6/6 (`mutations_via_mcp_only: true`, `zero_duplicates: true`, `constraints_passed: true`, positive operator minutes saved) and `nop` fails 0/6.
2. Run a bounded live paid matrix (e.g., `claude-code` Opus vs. Sonnet or Skill v1 vs. v2) and inspect `ops-evals compare` output and `harbor view` trajectories showing real `attio` MCP tool calls.

## Verification Gates

- **Protocol & unit tests (`write-tests`, deterministic offline):**
  - `tests/interfaces/test_attio_mcp.py` — drives `attio_mcp/server.py` over real `subprocess.Popen` stdio pipes (all 14 tools, unique-key `assert_record` upsert vs. duplicate rejection, invalid select option rejection, SQLite `journal_mode=DELETE` persistence, `attio.jsonl` audit capture).
  - `tests/suites/crm_attio/test_{state_diff,grading,metrics,cli}.py` — clean execution, duplicate creation detection, collateral mutation detection, raw SQLite tamper detection (`mutations_via_mcp_only: false`), always-abstain loophole rejection, scrubbed Attio export normalization + secret rejection, and zero-hidden-label container check.
- **Live flow (Real Harbor `0.28.x` + `--env modal`, synthetic B2B workspace):** `oracle` + `nop` across all 6 cases, plus bounded paid-agent matrix run (`claude-code` / `codex`) verifying real MCP calls, `comparison` deltas, and `harbor view`.
- **Adversarial throwaway probe (`probe-changes`, discarded before commit):** On a synthetic trial fixture, mutate SQLite directly via Python without calling the MCP server, create a duplicate `acme.com` company, and silently bump a Tier-1 deal stage without evidence — confirm `crm_attio/grading.py` catches every violation deterministically.

## Delegated Decisions

- Exact fictional company/person names and prose inside the synthetic B2B Attio workspace (`snapshot.json` and `cases.md`), provided they stay compact, realistic, and cover all 6 regression/capability traps above.
- Exact choice of models/efforts in the Slice 03 live showcase matrix (staying bounded in cost).

## Must Stay Green

- All Slice 01–02 tests (`ops-evals` engine, `gdrive-mcp`, `sales-procurement`).
- `ruff check .` and `ruff format --check .` in `ops-evals`.

## Feedback That Would Change This Slice

- If Sawyer has revised `managing-crm` (`SKILL.md` v2) ready before Slice 03's showcase run, use the actual `managing-crm` v1 vs. v2 skill directories in the live matrix run to prove real skill A/B lift immediately.
