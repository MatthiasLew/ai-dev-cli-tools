# Changed Test Selection

`check --mode changed` inspects Git changes and selects the smallest safe validation plan it can justify.

Strategies:

- `changed_test_direct`: a changed file is already a test.
- `direct_test_match`: a source file maps to an existing test file.
- `configured_mapping`: `.ai-dev-tools.toml` supplied a `[changed_tests]` mapping.
- `configuration_change`: a project, test, workspace, or fixture config changed, so the plan broadens.
- `broad_fallback`: changed files exist but no reliable map is available.
- `no_changes`: Git reports no changes.

Low confidence selections intentionally broaden to normal checks instead of pretending precision.

Example:

```bash
ai-dev check --mode changed --explain
ai-dev check --mode changed
```
Node `.mjs` and `.cjs` source/test paths use the configured npm test command, as `.js` does.
Mixed Python/Node selections send only Python paths to pytest. Unknown test extensions retain
the configured broad unit-test plan; empty selected commands also fall back to that plan.
If selected tests have no runnable command or broader plan, validation fails explicitly with
`SELECTED_TESTS_NOT_RUNNABLE` instead of certifying a lint/typecheck-only result.

## Map a shared JSON file to Python and npm tests

In this example, `packages/tariffs/rates.json` belongs to the `@sample/tariffs` npm workspace
and is also read by a pytest test in `packages/orders`. Add this to `.ai-dev-tools.toml` at the
repository root.

```toml
[changed_tests]
"packages/tariffs/rates.json" = [
  "packages/orders/tests/test_totals.py",
  "packages/tariffs/test.mjs",
]
```

The explicit mapping replaces the default selection for this file, so list both test paths.
This is a configuration workaround for a known dependency. Automatic selection does not
discover the Python test's read of the JSON file.

With this mapping, AI Dev passes the Python path to pytest and runs `npm test` from the
repository root. The `.mjs` path selects npm but does not set its working directory or add a
workspace flag. Without a root `test` script, npm fails before running the workspace tests.

For a project with no root `test` script, this example delegates from the root `package.json`
to the workspace that owns the JSON file.

```json
{
  "scripts": {
    "test": "npm test --workspace @sample/tariffs"
  }
}
```

Use your project's workspace name and keep any existing root test coverage. If the project
already has a root test script, check what it runs before adapting it.

Use `ai-dev check --mode changed --explain` to inspect the selected commands, then run
`ai-dev check --mode changed` to verify the tests that run.
