# Slice 02 — `InterfacePack` Seam, `gdrive-mcp` Replica & `sales-procurement` Suite

## Contract Unlocked

Introduces the pluggable `InterfacePack` seam (allowing any suite to run over plain local files or a tool-faithful sandboxed `stdio` MCP server), builds the shared stdlib JSON-RPC 2.0 `stdio` MCP server runtime and `gdrive-mcp` replica, and ships the first public ops benchmark — **`sales-procurement`** (lifted and renamed from `revi-ops`'s `procurement-form-v1`) — supporting both `local-files` (bring any local docs folder via `--snapshot`) and `gdrive-mcp` against the exact same host-side citation, checklist, and Risk–Coverage grader.

## API Seam & Module Ownership

### 1. `InterfacePack` Seam (`src/ops_evals/interfaces/`)
- **`base.py`**:
  ```python
  @dataclass(frozen=True)
  class InterfaceBundle:
      dockerfile_snippet: str
      prompt_fragment: str
      mcp_servers: tuple[McpServerSpec, ...] = ()
      extra_files: dict[str, str | bytes] = field(default_factory=dict)
      copy_trees: tuple[tuple[Path, str], ...] = ()
      collector_args: tuple[str, ...] = ()
      env_resources: dict[str, int] = field(default_factory=dict)


  class InterfacePack(ABC):
      id: ClassVar[str]
      source_dir: ClassVar[Path]

      @abstractmethod
      def prepare_bundle(self, snapshot: Path, *, case: dict[str, Any], dataset: dict[str, Any]) -> InterfaceBundle: ...

      def extract_artifacts(self, collector_payload: dict[str, Any]) -> dict[str, Any]:
          return {}
  ```
- **`local_files.py`** (`LocalFilesPack`, entry point `local-files`):
  - Stages frozen corpus into `environment/kb` → container `/workspace/kb` (`chmod -R a-w`), `mcp_servers=()`, prompt fragment points candidate at `/workspace/kb`.
- **`mcp_stdio.py`** (shared stdlib-only JSON-RPC 2.0 `stdio` MCP core):
  - Strictly **newline-delimited JSON** (`\n`) over `stdin`/`stdout` with `sys.stdout.flush()` after every response; diagnostics written exclusively to `stderr`.
  - Handles `initialize` (echoing compatible `protocolVersion` across `2024-11-05` / `2025-03-26` / `2025-06-18`), silently ignores notifications (requests without `id`, e.g. `notifications/initialized`), handles `ping`, `tools/list`, and `tools/call` (returning standard `{"content": [{"type": "text", "text": ...}], "isError": bool}`).
  - Appends one structured JSON line per tool call (`{ts, tool, arguments, ok, error}`) to `--audit-log <path>` with `flush()`.
- **`gdrive_mcp/`** (`GdriveMcpPack`, entry point `gdrive-mcp`):
  - Stages corpus into `/opt/ops-evals/mcp/gdrive/corpus` (NOT `/workspace/kb`) + `mcp_stdio.py` + `server.py` (standalone stdlib script).
  - Emits `[[environment.mcp_servers]]` (`name = "gdrive"`, `transport = "stdio"`, `command = "python3"`, `args = ["/opt/ops-evals/mcp/gdrive/server.py", "--corpus", "/opt/ops-evals/mcp/gdrive/corpus", "--audit-log", "/var/log/ops-evals-mcp/gdrive.jsonl"]`).
  - Exposes underscore tools (`^[a-z0-9_]+$`) returning inline UTF-8 text/JSON and canonical KB-relative `path` + deterministic `file_id` (derived from `path`):
    - `search_files(query: str, folder?: str, limit?: int)` — filename + content substring search over frozen corpus
    - `list_folder(folder?: str)` — lists files/subfolders with `file_id`, `path`, `mime_type`, `size_bytes`
    - `get_file_metadata(file_id_or_path: str)` — returns metadata (`file_id`, `path`, `title`, `mime_type`, `modified_time`, `size_bytes`)
    - `read_file_content(file_id_or_path: str)` — returns full UTF-8 content (enforces `path_safety` containment)
    - `get_document(file_id_or_path: str)` — Google Docs-style alias returning structured `{file_id, path, title, body}`
    - `list_file_revisions(file_id_or_path: str)` — returns deterministic snapshot revision entry (optional metadata from `sources.json` if present in `--snapshot`)
  - Optional `sources.json` in a user's `--snapshot` directory enriches Drive metadata (`title`, `owner`, `modified_time`, `mime_type`), while plain Markdown/text folders work out of the box with zero metadata file required.

### 2. `sales-procurement` Suite (`src/ops_evals/suites/sales_procurement/`)
- Entry point: `"sales-procurement" = "ops_evals.suites.sales_procurement.suite:SalesProcurement"`.
- Declares `interfaces = ("local-files", "gdrive-mcp")`, `default_interface = "local-files"`, `supports_oracle = True`, `supports_user_agent = True`.
- Lifted cleanly from `revi-ops/ops/workflow_evaluations/procurement_form/`:
  - `schema.py`, `snapshot.py`, `collector.py` (extended to also harvest `/var/log/ops-evals-mcp/gdrive.jsonl` into `mcp_audit_log` when present), `grading.py` (adds deterministic `mcp_tools_used` check when `interface == "gdrive-mcp"`, keeping all Tier-1/2/3 verbatim citation, draft-trap, always-abstain, duplicate/extra `field_id`, and `abstention_reasons_present` checks intact), `metrics.py` (adds `procurement_compare_metrics` for `summary.json["comparison"]["suite_deltas"]`).
  - Packaged assets under `src/ops_evals/suites/sales_procurement/data/`:
    - `prompts/{candidate,judge,user_persona}.md` (using `{{interface_instructions}}` slot populated from `InterfaceBundle.prompt_fragment`)
    - `kb/*.md` (6 synthetic Northstar Grid vendor docs)
    - `cases.md` (6 regression + capability cases)
- Starter example configs under `examples/sales-procurement/`:
  - `model-effort-matrix.json` (Opus vs. Sonnet × effort with `baseline_profile_id`)
  - `skill-ab-gdrive.json` (`interface: "gdrive-mcp"` comparing two local skill dirs)

## Human Review / Playable Checkpoint

1. Run `ops-evals suites` → lists `sales-procurement (interfaces: local-files, gdrive-mcp)`.
2. Run `sales-procurement` on `--env modal` (zero-spend `oracle` + `nop`) on **both** `local-files` and `gdrive-mcp`: confirm `oracle` passes 6/6 (`constraints_passed: true`, `tier_1` silent errors = 0, positive operator minutes saved) and `nop` fails 0/6 (`constraints_passed: false`).
3. Point `--snapshot` at a fresh external local docs directory and run `ops-evals plan` + `ops-evals run` (`nop`/stubbed) to confirm bring-your-own-docs works with zero code edits.

## Verification Gates

- **Protocol & unit tests (`write-tests`, deterministic offline):**
  - `tests/interfaces/test_gdrive_mcp.py` — drives `gdrive_mcp/server.py` over real `subprocess.Popen` `stdin`/`stdout` pipes: tests `initialize`, `notifications/initialized` (no reply), `tools/list`, all 6 tools, path-traversal rejection, and audit JSONL capture.
  - `tests/suites/sales_procurement/test_{grading,metrics,cli}.py` — ported and expanded to verify:
    - Identical host citation/Risk–Coverage grading across `local-files` and `gdrive-mcp`.
    - `mcp_tools_used` fails when `gdrive-mcp` run records zero MCP tool calls.
    - Zero hidden labels (`expected`, `oracle_submission`, `disallowed_sources`, `should_abstain`) inside compiled `harbor-tasks/` when `include_oracle=False`.
    - Bring-your-own-docs `--snapshot` workflow with private/secret files pruned via `DEFAULT_POLICY`.
    - Packaged data loads cleanly from an installed wheel (`pip install --no-deps` / `uv` isolated env), not just repo checkout.
- **Live flow (Real Harbor `0.28.x` + `--env modal`, synthetic 6-doc KB):** `oracle` and `nop` passes on `local-files` and `gdrive-mcp` (plus 1-case real agent trial on `gdrive-mcp` verifying actual MCP calls in `gdrive.jsonl` and `harbor view`).
- **Adversarial throwaway probe (`probe-changes`, discarded before commit):** Send malformed JSON-RPC, traversal paths (`../../etc/passwd`), and unknown tool names to `gdrive_mcp/server.py` over stdio pipes; confirm graceful JSON-RPC error responses with zero crashes or escapes.

## Delegated Decisions

- Exact ranking heuristic inside `gdrive_mcp` `search_files` (case-insensitive substring + filename match ranking is sufficient).
- Exact wording of `examples/sales-procurement/*.json` starter configs.

## Must Stay Green

- All Slice 01 engine, Harbor, registry, and matrix-comparison tests.
- `ruff check .` and `ruff format --check .` in `ops-evals`.

## Feedback That Would Change This Slice

- If Sawyer wants `gdrive-mcp` to also support PDF text extraction from binary `.pdf` files in bring-your-own-docs folders (rather than Markdown/plain text in v1), decide whether to add an optional lightweight PDF extractor or keep v1 text/Markdown-only.
