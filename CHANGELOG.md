# Changelog

## Unreleased

- Prevent `finish` from declaring a ready-to-commit result when indexed inputs, HEAD or
  branch change during validation or the snapshot cannot be verified. Perform fresh
  changed-mode checks for this final gate and retain the actual check result.

- Isolate installed-wheel smoke subprocesses from ambient telemetry profiles;
  keep standalone collector E2E delivery bound to its chosen test endpoint.

- Invalidate Cargo workspace validation caches when indexed shared inputs or
  other crates change, including manifest edits and relocated source files.

- Include local Cargo build and target-specific dependencies in changed-test selection,
  conservatively tracking library effects across targets.

- Include Cargo consumers that inherit local workspace dependencies or use affected
  libraries as development dependencies, without propagating dev-only edges.

- Detect unmocked HTTP attempts in offline telemetry unit tests, including errors
  swallowed by the background delivery worker; keep the explicit loopback test separate.

- Resolve collector startup and readiness checks against the current database engine,
  preventing test fixtures from touching the import-time engine.

- Fall back to the full pytest plan when local conftest plugin declarations may hide
  fixture dependencies from automatic changed-test selection.
- Keep check results and exit status available if optional performance records cannot
  be written, with an explicit warning.
- Isolate client telemetry test profiles and make mocked delivery and manual-flush
  assertions independent of background uploads.

- Fall back to the full pytest plan for custom file patterns, including mixed file changes.

- Include the root conftest and pytest's default suffix test names when selecting changed tests.
- Add optional read-only `structure review` placement guidance based on Git index paths,
  with conflict detection and relevant tracked `AGENTS.md` paths.

- Add optional imported before/after pytest regression evidence to finish reports.

- Add read-only pytest source review with bounded static hints and an optional companion
  template from a separately supplied behavior contract.

- Extend optional test-quality plans and pytest templates with sampled idempotence and
  multi-step integration, plus a documented before/after regression workflow.

- Add optional `test-quality` planning from an explicit local JSON behavior contract, with
  assertion and missing-case guidance plus an editable pytest template. It does not execute
  tests or change `check`.

- Document the first optional NEW-003 test-quality trial against a real CLI regression (#174), plus PDF layout and final-save recovery comparisons; no runtime change.

- Fix #125: Ignore zero-error summaries when selecting failure diagnostics while
  preserving actual errors, including those printed by successful commands.
- Fix #126: Execute the PATH-resolved Windows executable for configured checks,
  including cancellable checks, instead of relying on CreateProcess search order.

## 1.3.1 - 2026-10-20

- Fix #111: Ship the measured check-duration correction missing from 1.3.0 and
  verify a real non-cached Ruff invocation through the installed release wheel.
- Include untracked source files in context and restore strict typing (#109).

- Fix #110: Reject invalid context token budgets with a concise usage error and
  exit code 2, including supported categories, before generating artifacts.

- Fix #98: Detect tool versions using the resolved executable path, preserving
  subcommand arguments and avoiding mismatched Python versions on Windows.
- Fix #99: Preserve measured per-check durations in reports instead of replacing
  them with the output parser's placeholder duration.

- Fix #97: Use the configured bootstrap Python environment, `.venv`, or `venv`
  for detected validation commands on Windows and POSIX, preserving explicit commands.

## 1.3.0 - 2026-09-15

- **Community Telemetry**: Add privacy-preserving, voluntary, opt-in telemetry (`OFF`, `BASIC`, `RESEARCH`).
  - Strict client allowlist schema; source code, prompts, model responses, repository names, file paths, user identifiers, and credentials are never collected.
  - Transparent user control via `ai-dev telemetry sharing` commands (`status`, `enable basic`, `enable research`, `disable`, `preview`, `flush`).
  - Bounded local disk queue with automatic retention pruning (max 1,000 events, max 7 days, max 32 KB per event).
  - Single-flight non-blocking background transport worker.
  - Support for research-level provider usage metrics collected via MCP tool (`record_usage`) and CLI usage imports.
- **Production Telemetry Collector**: Introduce the self-contained production backend collector (`collector/`):
  - Fast, auditable FastAPI ingestion endpoint (`POST /v1/events`) with liveness (`/health`) and readiness (`/ready`) probes.
  - Fail-closed payload validation and streaming body size enforcement (32 KB limit).
  - In-memory bounded sliding-window rate limiter with single-IP trusted reverse proxy sanitization.
  - Idempotent deduplication on primary key `event_id`.
  - PostgreSQL 16 storage backed by versioned Alembic migrations.
  - Automated 90-day retention cleanup.
  - Privacy-safe logging with zero client input, path, or credential leakage.
  - Configured default HTTPS production endpoint (`https://35.209.177.185.sslip.io/v1/events`).
- **Validation & Runner Hardening**:
  - Fix #78: Recognize Node spec/TAP summaries without matching `recoverable` as coverage.
  - Fix #79: Execute selected `.mjs`/`.cjs` tests, retain broad fallback commands, and fail explicitly when selected tests have no runnable validation plan.
  - Fix #80: Preserve source prefixes under small content budgets, document content-only `max_chars`, measure actual artifact sizes, and distinguish receipt/content truncation.
  - Preserve numeric parser error counts and restrict pytest arguments to Python selections.
  - Prevent `finish` from approving incomplete, blocked, or invalid validation.
  - Drain cancellable subprocess pipes while waiting and preserve output captured before timeout.

## 1.2.2 - 2026-09-08

- Add a native Gemini CLI MCP integration, reference-first client profile, provider-reported
  `usageMetadata` import, and Gemini pricing snapshot support.
- Add Python 3.14 to the supported classifiers and cross-platform CI matrix.
- Ignore named virtual environments and bytecode during changed-check selection, prefer the
  project virtual-environment interpreter, and keep Ruff failures out of pytest-focused reruns.
- Add CodeQL analysis, Dependabot update configuration, and a complete security reporting and
  supported-version policy.
- Make managed-process stop observe in-flight atomic supervisor state, closing a rare start/stop
  race exposed by the expanded Python CI matrix.

## 1.2.1 - 2026-09-01

- Fix the blank local dashboard by preserving JavaScript newline escapes and resolving dashboard
  containers explicitly instead of relying on browser-created globals.
- Show a visible status card when the API request or response fails, tolerate partial status
  payloads, and render all dynamic dashboard values through safe text nodes.

## 1.2.0 - 2026-09-01

- Complete the measured optimization loop with bounded latency samples, daily trends, aggregated
  JSON/CSV export, and explicit human-approved adopt/keep/rollback benchmark decisions.
- Harden managed-process startup with an observable starting/failed handshake, unique retry
  identities, bounded child-spawn backoff, and preserved masked failure diagnostics.
- Declare the planned product capability set complete and move the repository to compatibility,
  security, dependency, platform, and regression maintenance.

- Add an evidence-based, read-only token optimizer with p50/p95 attribution, safe budget
  recommendations, and accuracy-first cheaper-model routing suggestions.
- Allow provider usage records to include bounded phase, tool, task-kind, and boolean quality
  evidence without storing prompts or responses.
- Add telemetry budgets scoped globally, per client, and per model; equal-window regression gates;
  immediate MCP/CLI alerts; chronological session windows; and integrity-checked, versioned pricing
  snapshots with explicit activation and cost provenance.
- Add bounded OpenAI, Anthropic, and generic provider-usage adapters, MCP `record_usage`,
  idempotent JSON/JSONL imports, optional project-local pricing estimates, and per-client usage
  totals in the CLI and loopback dashboard without storing model input or output content.
- Add one-shot `ai-dev task` and MCP `prepare_task` workflows that combine a bounded plan,
  context references, validation preview, per-client acknowledgement state, and a measurable token
  savings receipt; full file content is now an explicit opt-in on this path.
- Generate token-efficient Codex, Claude Code, Cursor, and generic client profiles, expose receipt
  totals in the local dashboard, and optionally require provider-reported tokens in benchmark gates.
- Make performance snapshot filenames collision-resistant on coarse-resolution clocks so rapid
  measurements remain immutable and compare against the intended baseline.
- Launch detached runtime supervisors through an isolated absolute-path bootstrap and preserve
  bounded supervisor startup diagnostics instead of discarding early process failures.
- Add a cross-platform developer launcher with locked `.venv` bootstrapping, isolated quality gates,
  workspace-local temp routing, and machine-readable Git/ACL/proxy diagnostics.
- Give detached runtime supervisors an absolute package import path so changing their working
  directory cannot invalidate editable installs or relative `PYTHONPATH` entries.
- Bind managed-process startup and stop acknowledgements to the current control token, tolerate
  slow CI startup handshakes, and release Windows project handles before publishing terminal state.
- Document the repository's required squash-merge workflow and post-merge `main` verification.
- Make benchmark corpus and comparison evidence IDs resolvable through `ai-dev explain`.
- Make index-daemon state writes resilient to transient Windows sharing violations and count
  repository updates only when the indexed content fingerprint actually changes.
- Add explicit MCP `build_context` acknowledgements: clients can return `acknowledged_state` to
  receive a compact unchanged-context receipt, while changed, partial, or unsafe states retain
  the full live payload. `delta=false` always requests full context.
- Add deterministic adaptive context budgets and task-scoped incremental memory for agent turns.
- Require a configurable minimum token reduction in A/B release corpus gates.
- Add client-acknowledged feedback deltas that replace repeated successful validation and context
  with fingerprinted receipts while retaining failures and warnings live.

## 1.1.0 - 2026-08-31

Stable promotion of `1.1.0rc1` after cross-platform CI, benchmark regression gates, and a clean
TestPyPI installation smoke test.

- Add `plan` and MCP `plan_work` for bounded, preview-only implementation plans with scope,
  dependencies, validation, risk, policy assessments, and stable evidence references.
- Add built-in Tree-sitter AST and LSP document-symbol backends alongside the local structural
  fallback and semantic plugin contract.
- Add a detached, localhost-authenticated index daemon using native filesystem events, IPC
  start/status/stop control, lifecycle state, and no periodic repository rescans.
- Classify command failures and retry only transient infrastructure failures while preserving the
  first failure and recovery evidence.
- Add configurable command allow/deny prefixes and impact limits, enforced by checks, bootstrap,
  and application startup, plus a preview-only `policy assess` command.
- Extend reproducible benchmarks with precision, recall, false negatives, iterations, files read,
  reported token metrics, a versioned real-agent corpus, and enforceable regression gates.
- Add ready project-scoped MCP configurations for Codex, Claude Code, Cursor, and generic clients.
- Add a loopback-only local dashboard for index, semantic, cache, runtime, daemon, and error health.
- Add deterministic report-to-SARIF conversion and a GitHub Actions code-scanning summary job.
- Upgrade and SHA-pin supported GitHub Actions used by CI, docs, and publishing workflows.

## 1.0.0 - 2026-08-31

- Stabilize the local CLI and report schema for the 1.0 release line.
- Add deterministic `implement` and `docs` context profiles with contract-tested budgets.
- Add project-scoped `explain --symbol PATH#QUALIFIED_SYMBOL` with bounded content and related tests.
- Add configuration ownership, generated-source relationships, reverse-dependent traversal, and
  bounded reason paths to the impact graph.
- Add nested Java/PHP owner qualification and overload-safe Java member identities.
- Add dependency-aware, resource-bounded check scheduling with deterministic report order.
- Safely cancel only subprocesses owned by obsolete watch validations while retaining their logs.
- Add a pinned development-tool baseline and disable unrelated globally installed pytest-qt hooks.
- Add an end-to-end regression for ignored virtual environments, CP1250 output, and non-zero check
  result status consistency.
- Add retained historical incremental context manifests and `context build --since <context-id>`.
- Add direct named baseline regression checks through `check --compare` and
  `context build --compare`.
- Add bounded shortest reason paths for changed-file, related-test, symbol, and check selection.
- Exclude `env` and `venv` dependency trees from workspace discovery, make text reports safe on
  legacy Windows console encodings, and keep non-zero check results from reporting success.
- Add explainable `auto|always|never` selective retrieval with conservative fallback and related-test false-negative measurement.
- Add a local observation lifecycle that replaces superseded feedback with expandable content-addressed evidence while retaining current failures, warnings, and final verification.
- Add a relocatable deterministic prompt-cache layout manifest with stable-prefix fingerprints and OpenAI, Anthropic, and provider-neutral breakpoint recommendations.
- Add optional exact tiktoken accounting, provider usage normalization, and enforced per-category token budgets for context packs.
- Add bounded multi-round context refinement driven by failures, changed symbols, dependencies, and expandable evidence.
- Add opt-in deterministic prose/log deduplication with fail-closed protected-evidence fingerprints.
- Add owner-qualified Java/PHP methods and Rust impl/trait functions, Java constructor detection,
  and correct global PHP function classification.
- Replace the completed historical backlog with an active backlog and mark every roadmap capability
  as implemented or partial against the supported CLI.

- Document research-backed selective retrieval, prompt-cache layout, observation lifecycle, token accounting, and safe compression priorities.
- Add local stage timing records, configurable performance budgets, and latest/compare diagnostics.
- Add versioned real-agent benchmark fixtures for repair, affected tests, multi-turn context, and monorepo routing, with private measured workflow telemetry and published raw trials.
- Add a dependency-free local MCP STDIO server with focused, bounded project tools.
- Add symbol-level Python and JavaScript/TypeScript working-tree diffs with compact review contexts.
- Add local multi-agent task coordination with expiring leases and path-conflict detection.
- Add conservative Java, Rust, and PHP adapters for context selection and symbol-level diffs.

- Add task-aware JavaScript/TypeScript top-level symbol selection for bounded context packs.
- Correct capabilities metadata for flaky retries and completed cross-platform CI.

- Add reproducible, correctness-gated local A/B workflow benchmarks and comparison reports.
- Add foreground watch mode with debounced changed validation and latest-result reports.
- Add revalidated warm environment state and bootstrap --if-needed.
- Add opt-in bounded flaky retries with preserved first failures and local history.

## 0.5.0a1 - 2026-08-10

- Add workspace models and isolated check/bootstrap routing for mixed monorepos.
- Add cross-platform mixed-monorepo and Git path fixtures covering spaces, Unicode, rename, deletion, and non-UTF-8 output.
- Add runner failure matrices and real Python, Node, Rust, Maven, Gradle, and Composer fixture execution in CI.
- Detect and validate Python, Node.js, Java, Rust, and PHP runtime requirements.
- Implement safe managed `run` and `stop` with supervisor-owned process termination.
- Add HTTP/TCP readiness probes, bounded startup logs, and readiness-timeout cleanup.
- Add bounded parallel check execution with `--jobs`.
- Add a versioned repository index and content-addressed validation cache with bounded retention.
- Add incremental context manifests and `context build --incremental`.
- Add AST-aware Python symbol snippets for large context files.
- Add minimal, debug, review, and full context profiles.
- Add local diagnostics, efficiency estimates, a stable agent contract, and JSON integration example.
- Add dependency-free completion generators for Bash, Zsh, Fish, and PowerShell.
- Add stable failure signatures and a machine-readable report JSON Schema.
- Add an extensible tool-output parser registry with deterministic precedence.
- Add compatibility fixtures and prevent cross-line test-count overcounting.
- Apply defense-in-depth secret masking to command logs, diagnostics, runtime streams, and report writers.
- Raise and enforce the coverage threshold to 90%.
- Add agent-efficiency and execution TODO roadmaps.

## 0.4.0

- Add `ai-dev bootstrap` with safe explain, dry-run, and execution modes.
- Support bootstrap strategies for Python, Node.js, Maven, Gradle, Rust, and PHP.
- Add guarded `.env.example` to `.env` creation via `--create-env`.
- Add installed-wheel entrypoint smoke validation to local and CI standards.
- Keep cross-platform CI marked as externally blocked until GitHub Actions jobs actually run.
## 0.3.0

- Add `ai-dev context build` for bounded local AI context packages.
- Write `.ai/context/context-latest.md` and `.ai/context/context-latest.json` artifacts.
- Reuse scan, repository map, git inspect, changed-test selection, validation planning, and secret masking.
- Keep monorepo detection experimental, per-subproject runner isolation planned, and runtime validation partial.
## 0.2.0

- Add schema 1.1 reports with exit codes and metadata.
- Add tool-specific output parser layer with fixtures for Python, JavaScript, Java, Rust, and PHP logs.
- Add `ai-dev capabilities` and `ai-dev check --explain`.
- Add `logs summarize <path> --tool auto|name` with a 50 MB input limit.
- Improve changed-file strategies with configuration-change and changed-test-direct reporting.
- Prepare package version 0.2.0 without creating a release.

## 0.1.0

- Initial private foundation for cross-platform AI development CLI helpers.
