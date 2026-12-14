# Optional paired regression evidence for finish

```text
ai-dev --json finish --regression-evidence paired-evidence.json
```

This imports already-produced pytest JUnit reports. It does not rerun historical
tests or switch revisions, and the optional flag does not change ordinary
`finish` checks or readiness. A qualifying import is labeled
`paired_artifacts_match` and `imported_unverified`; it does not prove that the
producer ran the reported code, that the test is representative, or that the
current (possibly dirty) worktree matches either revision. Invalid evidence
returns exit 2 before running normal `finish` checks.

## Produce a pair

1. Write down the intended behavior in a local contract. Use an isolated copy
   of each exact revision and the **same test file** and contract bytes on both.
2. Run one selected testcase in each copy, e.g.
   `python -m pytest -q --junitxml=before.xml tests/test_feature.py::test_case`.
   Confirm offline that the old revision fails because of the expected
   assertion and that the corrected one passes. Setup errors, skipped/xfail
   tests and generic failures are not qualifying outcomes.
3. Put the exact pytest XML strings and each independently recorded revision
   and digest in the bundle. This is a producer manifest, not an attestation.
   Keep the bundle local; pytest XML may contain private diagnostics.

Bundle keys: `schema_version` (1), `producer` (`"pytest-junit"`), `testcase`
(exact JUnit `classname` and `name`, including parametrization),
`expectation` (`{"before":"assertion_failed","after":"passed"}`) and `before`
and `after`. Each run carries the full 40-digit Git `revision`, lowercase
`test_sha256`, `contract_sha256`, `junit_sha256`, and `junit_xml` as a JSON
string. Test and contract digests must match across runs; XML digests must
match the embedded UTF-8 bytes. For example, hash the XML bytes, then decode
them with `bytes.decode("utf-8")` (not universal-newline conversion). The
revision values must differ. Each XML report must contain one testcase,
with the same specific identity. On the before side the Pytest failure
message and traceback must identify a Python assertion. The importer does
not match assertion content to the semantic intent of the contract.

Input is limited to 256 KiB for the bundle and 96 KiB per XML string. XML
declarations for entities/DTDs, generic failures and mismatched testcases
are rejected. XML bodies and failing inputs are not copied into finish
reports; only the identity, digests and observed artifact classifications
are summarized. No remote artifact lookup is performed.

## Local historical pilots

| Probe | Before | After |
| --- | --- | --- |
| AI Dev [#174](https://github.com/MatthiasLew/ai-dev-cli-tools/pull/174), `f3134429a5d08eccceb69ae419aeb5c2eb816df0` → `880050eab8f0421ae57592e0baa12e5592fb7ac6` | 1 FAIL (uncaught write error instead of the structured response) | 1 PASS |
| FDS [#8](https://github.com/MatthiasLew/freelance-dev-suite/pull/8), `6f869368788698d9468d78210465db14bdf06bec` → `fa48de07d5baffa3e1fb54ea46605819a66a1ea1` | 1 FAIL (retry message missing) | 1 PASS |

In the AI Dev pilot, both archived revisions ran the same single pytest test
against `check --mode fast --explain` with a regular file blocking the
reports directory. In the FDS pilot, both revisions ran the same
fixed-revision test, `tests/test_work_finish_recovery.py` selected with
`-k "test_finish_retry_after_final_save_failure and text-success"`. The
FDS before-run failed on the message assertion, so it did not establish
later retry behavior on that revision. The after-run exercised the synthetic
save failure and retry. Each pytest run produced JUnit with `--junitxml`.
Each pair was imported on a separate synthetic Git project through the
installed `ai-dev` CLI and retained the same normal finish exit code 0
and readiness as the command without the flag.
