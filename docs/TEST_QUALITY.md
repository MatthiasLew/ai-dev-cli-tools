# Plan tests from a behavior contract

`ai-dev test-quality contract.json` produces an assertion plan from the behavior you specify. It does not inspect the current implementation to infer expected values, execute project code, run tests, measure coverage, contact a model, or write artifacts. It does not change `ai-dev check`.

For example, save this as `contract.json`:

```json
{
  "scenario": "Clamp an integer to the range 0–10",
  "cases": [
    {"name": "middle remains unchanged", "kind": "normal", "input": 5, "expected": 5},
    {"name": "lower boundary is inclusive", "kind": "boundary", "input": 0, "expected": 0},
    {"name": "non-integer rejected", "kind": "error", "input": "five", "expected_error": "TypeError"}
  ]
}
```

```text
ai-dev test-quality contract.json
ai-dev --json test-quality contract.json
ai-dev test-quality contract.json --format pytest
```

Each case has a unique name, a kind (`normal`, `boundary`, or `error`), and arbitrary JSON input. Normal and boundary cases require `expected` (which can be JSON null); error cases instead require an explicit nonempty expected error description. Unknown or repeated keys are rejected. The UTF-8 contract is capped at 16 KiB, 24 cases, and 12 nested levels. Exit 0 means the plan was generated, not that tests passed; invalid input exits 2. JSON output identifies a valid result as `plan_only` with `tests_run: 0`.

The pytest format prints an editable template to stdout; it does not write or run it. Wire `invoke_subject` to the real code and map each documented `expected_error` to the specific exception before running it. The placeholders fail explicitly; no generic exception is accepted. Contract strings appear only as JSON data. Use `--json` for the plan instead of combining it with `--format pytest`.

Suggested categories flag gaps to discuss, not requirements that every contract must satisfy. Add cases and expected outcomes from the specification before adopting the plan. Mutation scoring remains a separate future experiment.

## Property: idempotence over explicit samples

Use this form for a deterministic operation where applying it a second time should not change the result. Each sample also needs an independently specified first result, so returning a constant does not automatically pass. This is not fuzzing or a general proof.

```json
{
  "scenario": "Normalize a label",
  "property": {
    "relation": "idempotent",
    "samples": [
      {"name": "trim and lower", "input": " ALPHA ", "expected": "alpha"},
      {"name": "preserve a clean label", "input": "beta", "expected": "beta"}
    ]
  }
}
```

Connect `invoke_subject` to a trusted deterministic operation with JSON-compatible input and output. The template checks the first result and compares the second result with a serialized snapshot of the first, so an in-place mutation does not mask a difference.

## Integration: a sequence with observable state

Use a fresh adapter per scenario. Each step states the expected output and an independently defined snapshot of observable state, both of which may be JSON null.

```json
{
  "scenario": "Add two items",
  "steps": [
    {"name": "first add", "action": "add", "input": "A", "expected_output": 1, "expected_state": ["A"]},
    {"name": "second add", "action": "add", "input": "B", "expected_output": 2, "expected_state": ["A", "B"]}
  ]
}
```

Implement the `subject_adapter` fixture with a local test fixture or fake backend. It must supply `step(action, input_data)` and `snapshot()`; explicitly map allowed action labels to adapter operations, not method names from input. The generated test keeps one adapter through all steps and checks both result and state after each. Do not connect real services to this template by default.

Both forms require 2–24 entries with distinct names and retain the same 16 KiB and nesting limits. The existing `cases` contract and default `check` are unchanged. Each contract chooses exactly one of `cases`, `property`, or `steps`.

## Regression: before and after a fix

The ordinary `cases` contract also prepares a regression test. Describe the intended behavior from the bug report or specification, not from the broken behavior. Generate once, adapt the template, then run the **same test and fixture** on the exact before/after revisions. Confirm the before failure is at the intended assertion, not setup, missing dependencies, or the template's TODO. Report “prepared” until you have a verified before failure and after pass. The planner never compares revisions itself. See the [historical CLI trial](TEST_QUALITY_TRIAL_174.md) for what evidence to record.

## Copyable instructions for a coding agent

> Choose `cases` for direct assertions or regressions, `property` for sampled idempotence, or `steps` for an isolated stateful workflow. Derive expected outcomes and snapshots from the documented behavior, not by copying the implementation's current output. Run `ai-dev --json test-quality contract.json` to review the plan and `ai-dev test-quality contract.json --format pytest` to get an editable test. Manually connect a trusted adapter, then run the focused pytest test and check that a known wrong implementation fails for the intended reason. Never report the generated plan as a passing test, coverage, or proof of a property. Keep private data out of the contract and report only evidence you have measured.

## Review tests that already exist

Pass the exact local Python file you want to inspect:

```text
ai-dev test-quality-review tests/test_feature.py
ai-dev --json test-quality-review tests/test_feature.py
ai-dev --json test-quality-review tests/test_feature.py --contract behavior.json
```

The AST review reports file, line, test, evidence and a repair suggestion. It recognizes literal tautologies such as `assert True` and broad `pytest.raises(Exception)` where a simple pytest import can be identified. It also labels a test with no locally visible assertion or delegated check as a **heuristic**; a fixture might validate behavior, and helper-based checks are not interpreted. The tool does not read other files to resolve dynamic behavior. It ignores commented/quoted lookalikes, nested implementations and obvious fixtures. Limits: one local `.py` file, 32 KiB, 12,000 AST nodes and at most 100 displayed hints. Exit 0 means the review ran, not that tests passed; invalid input exits 2.

Supply a separate explicit behavior contract to include an editable companion pytest template. The tool does not invent an expected value, infer one from the implementation, or modify the original test. Fix a confirmed weak assertion in a reviewable diff; adapt the companion with an isolated, trusted fixture where useful. No test source is imported or executed, no telemetry is sent by this command, and no files are generated automatically.

### Agent workflow for improving an existing test

1. Run the existing focused suite on the fixed revision and record the pass/fail result and exact command.
2. Review one test file and confirm each hint against fixture intent and the specification. Build a separate explicit contract for what is missing; a quiet review proves nothing by itself.
3. Improve the test narrowly. Run **both the original and the improved test** with the same fixture and dependencies on the fixed revision and an isolated known-bad revision (or a scoped synthetic mutant). Keep both tests passing on the fixed revision. An improvement is stronger only if it fails for the intended behavioral assertion on the known-bad case where the original passed; report when both already catch it or neither does.
4. Save the two revision IDs and the four results (original/fixed, original/bad, improved/fixed, improved/bad). A fixture, import, timeout, or configuration failure is inconclusive rather than a detected regression. The tool does not switch revisions or run commands from the contract.
