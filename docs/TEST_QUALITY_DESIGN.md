# Optional test-quality evaluation (NEW-003)

Status: the optional [contract-to-plan CLI](TEST_QUALITY.md) is available in this branch. The existing check flow is unchanged; the mutation experiment below remains a proposal.

First evidence: [write-report regression trial (#174)](TEST_QUALITY_TRIAL_174.md); [PDF layout and final-save recovery](TEST_QUALITY_TRIALS_PDF_FDS.md).

## First experiment

Start with a small Python-only benchmark of ordinary logic regressions: flipped
boolean conditions, off-by-one bounds and a wrong default. Use synthetic code
with fixed expected behavior and independent tests. Compare whether two test
suites reject the same known-bad variants, not how many lines either covers.

1. Run each suite on the unchanged specimen. An unstable or failing baseline
   makes the comparison inconclusive.
2. Run the same suite against each deliberately changed specimen, in disposable
   local fixtures only. A timeout, collection error or missing dependency is
   inconclusive, not a detected regression. Keep equivalent or ambiguous
   changes separately visible and out of the comparison denominator.
3. Report detected and missed variants, excluded/inconclusive counts, variant
   IDs and elapsed time. If there are no conclusive non-equivalent variants,
   report no score. Do not equate this sample score with overall test quality.

## Integration map

- `src/ai_dev_tools/cli.py` registers and dispatches `check`. If a public
  entrypoint is approved later, add an explicit opt-in route there; do not
  add a placeholder command now.
- `src/ai_dev_tools/runners/check.py` orchestrates ordinary validation;
  `runners/check_models.py` and `runners/check_selection.py` describe and
  select those checks. Leave their contract and defaults unchanged.
- Reserve `src/ai_dev_tools/runners/test_quality.py` for the optional
  orchestration and `tests/unit/test_test_quality.py` for scoring and
  execution-result classification. Create these files only with real behavior.
- Reuse the repository execution policy and `utils.subprocess.run_command`
  for permitted test commands. Use local temporary test fixtures, no network,
  no repository edits, no credential access and no provider API.
- Reuse the `models/report.py` report model and `reporters/` when an output
  contract is needed; retain the raw classified counts alongside any rate.
- Add a CLI integration case when an entrypoint exists. The existing
  `tests/unit/test_cli_more.py` and `tests/unit/test_check_plan.py` are
  regression anchors for the unchanged check planning path.

## Gate before implementation or rollout

Agree on a labeled variant set and verify the benchmark can distinguish a suite
that checks outcomes from a coverage-only suite. Verify repeatability and
confirm ordinary check runs do not invoke the new evaluator. Do not add a
production pass/fail threshold or new dependency on the strength of the pilot.
