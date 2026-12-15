# NEW-003: two additional historical regression trials

These offline Lenovo trials qualify candidate tests on known before/after revisions. They are not a benchmark of models, general test quality, or token savings.

## AI Threat Lab: PDF line geometry

[PR #44](https://github.com/MatthiasLew/ai-threat-lab/pull/44), `4f49384158b80954c96d35841e120e312e4bb568` → `1ffcd109bac7b6f02273f9bb4f3b60e02bbdd632`.

The same Python probe loaded each revision's historical `pdf_writer.py` and then `pdf_report.py` into in-memory modules, using `git show REV:src/ai_threat_lab/<module>.py` and the installed package context. It wrapped `PDFDocument.text` to capture coordinates and font metrics before forwarding each real draw. The probe passed `generate_pdf_report` a synthetic partial website report in Polish: one candidate finding with evidence `https://example.invalid/` + 240 instances of `W` + `-KONIEC-URL` and a recommendation of 110 copies of `Zażółć gęślą jaźń.` + `KONIEC-OPISU`. The URL was never fetched.

| Criterion | Before | After |
| --- | ---: | ---: |
| Out-of-page text draws | 4 | 0 |
| PDF pages | 4 | 3 |
| PDF header and complete URL, Polish text and markers retained | Yes | Yes |

The bound checks flag a line whose right edge (`x + string_width`) exceeds 595.28 pt or whose vertical position lies outside the page. Content checks used the draw stream (normalizing whitespace for the long URL) and verified the PDF 1.4 signature. Single geometry-probe observations were 0.0126 s and 0.0148 s, not performance comparisons. This does not verify Qt rendering, on-screen layout, or the GUI workflow.

## Freelance Dev Suite: guidance after a failed final save

[PR #8](https://github.com/MatthiasLew/freelance-dev-suite/pull/8), `6f869368788698d9468d78210465db14bdf06bec` → `fa48de07d5baffa3e1fb54ea46605819a66a1ea1`.

From each source revision on Lenovo (Python 3.14), the same fixed-revision test was run. The test file was copied into the before fixture so the assertion and parameters did not change between runs:

```powershell
python -m pytest -q -p no:cacheprovider tests/test_work_finish_recovery.py::test_finish_retry_after_final_save_failure
```

All four cases failed before at the missing retry-guidance assertion and all four passed after. This is evidence for the guidance contract, not on its own proof that a real storage backend recovers.

### Supplemental state/retry probe

Only the retry-guidance assertion was removed, identically in both scratch copies, to allow later checks to run when the message is missing:

```powershell
python -m pytest -q --tb=short -r fE -p no:cacheprovider --basetemp <scratch> tests/test_work_finish_recovery.py::test_finish_retry_after_final_save_failure
```

- **Before:** 4 failed, exit 1, 7.243 s. The session's saved validation status was `not_run`, not the expected success or failure. Execution stopped at this save-state assertion, so the trial does not show what retry itself would have done on the parent.
- **After:** 4 passed, exit 0, 11.169 s. In all four cases, retry reused validation without running it again, added the stopped duration exactly once, and left the timer log unchanged.

The scenarios used real CLI subprocesses with a synthetic final file-save failure and a fake ai-dev callback. Neither run contacted a provider or measured token usage; these single timings are not a performance comparison. Scratch copies were removed.
