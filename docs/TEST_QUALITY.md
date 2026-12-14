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
