> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-P3-RESIDUALS task file

Role: implementer (dev-medium). Base `44e631aa`, branch `r3-p3-residuals-20261022`. Requirements: R-261 (evidence that references reach FLUX). Decisions 437, 447.

## Step 0 (decision 336; the brief is the PM-read plan, so work continues)

- **Unknowns:** none blocking. The honest outcome for residual 3 is decided from the runtime writer below.
- **Hash-scope check:** `TOP_SCOPES` roots are `images_edit_qualification` (served) and `flux2_private_http`; `flux-base` holds `flux2_editor.py`. `scripts/r3_e2e/*`, tests and docs are outside every scope.
- **Plan:**

| # | Residual | Where | Action |
|---|---|---|---|
| 1 | `transmitted` cross-check | `scripts/r3_e2e/preflight_check.py` | implement + test |
| 2 | distinct `prompt_references_not_sent` | same | implement + test |
| 3 | retrieval off/skipped/unavailable code | same | implement + test |
| 4 | mixed-size case for `per_reference` | `images_edit_qualification.py` (served scope root) | deferred |
| 5 | `_bounded_tensors` depth | `flux2_editor.py` (flux-base scope) | deferred |
| 6 | `module is None` branch | test only | test |
| 7 | EXIF / off-multiple drop doc | `docs/generation-pipeline.md` | doc if absent |

- **Finish line:** focused tests pass, 3-6 mutants killed, Ruff and mypy once, `test_evidence_hash_scopes.py` unchanged and green, no file under `src/` edited.

## Configuration impact

None. The changes are checks in `scripts/r3_e2e/preflight_check.py` (a run gate, not a service), tests and docs. No operational value, model, path, device, budget or threshold is added. Retained literals in the changed lines: the codes `prompt_references_not_sent`, `prompt_binding_mismatch`, `reference_send_invalid`, the problem names and the field `reference_send.transmitted` are `protocol-bound` (preflight verdict vocabulary); `NOT_RETRIEVED_STATUSES = off | unavailable | skipped` is `protocol-bound` (the `retrieval.status` values `generation_pipeline.py` writes, beside the existing `NOT_RUN_STATUSES`).

## Result

| # | Residual | Outcome |
|---|---|---|
| 1 | `transmitted` cross-check | Done. Prompt check: `prompt_binding_mismatch` field `reference_send.transmitted`. References check: `reference_send_invalid` with problem `transmitted_differs_from_send_references`, or `send_references_unrecorded` when `prompt.send_references` is missing or not a bool. |
| 2 | distinct code | Done. `prompt_references_not_sent` (detail `references_planned`) when the roster is empty and the trim less the plan's drops is not. A non-empty roster that is not the trim stays `prompt_roster_unbound`. |
| 3 | retrieval off/skipped/unavailable | Decided from the runtime writer (`generation_pipeline.py` writes these blocks with no bundle): nothing was retrieved, so nothing could be sent and an empty roster is honest. The prompt check passes as `prompt_fallback_plain` with `retrieval_not_run: <status>`; the references check still fails the job (`retrieval_skipped` / `retrieval_not_run`), so the verdict stays FAIL. Fail-closed limits: the status must be a string in the set; a composed roster, a send plan with sent entries, `send_references` true, or any other status (`references`/`text_only` without a bundle, unknown, non-string) is refused. |
| 4 | mixed-size case in a `per_reference` qualification | **Deferred to the next requal batch.** `images_edit_qualification.py` is the root of the `served` hash scope. Exact fix: when the binding's `reference_size_policy` is `per_reference`, add a required case `reference_mixed_size` (two references of different multiples of `size_multiple`, assert both reach the pipeline at their own size) beside the existing required cases (`images_edit_qualification.py` ~3215-3222), keeping the other probes; bump the report schema; add a refusal test (report without the case is refused) and an override test. |
| 5 | `_bounded_tensors` depth | **Deferred to the next requal batch.** `flux2_editor.py` is in the `flux-base` scope. Exact fix: `_bounded_tensors` (`flux2_editor.py:985-1005`) must descend into `_ReferenceSet` one level deeper (raise its depth limit by one, or treat a `_ReferenceSet` as the list of its entries), with a test that a non-finite reference tensor is refused by the input check. |
| 6 | `module is None` branch | Test only, no source edit: `test_a_hook_class_whose_module_is_not_loaded_is_refused_by_the_none_check` (`sys.modules` entry removed; the distribution check is replaced by an approving double, so only the branch can refuse). Mutant M6 killed. |
| 7 | EXIF / off-multiple doc | Added to `docs/generation-pipeline.md` ("Which references are re-encoded"). Probe: a 1000x1000 JPEG with EXIF orientation 6 is refused by `downscale_reference_png` (`reference_downscale_unsupported`); the same image without EXIF resizes. The probe imported `image_correction` through the venv's install, not this worktree's `src` (`-I` ignores `PYTHONPATH`); `reference_downscale.py` is unchanged on this base. |

Hash scopes: no file under `src/` changed (`git diff --stat -- src` empty). `scripts/r3_e2e/README.md` also updated for the new codes.

## Checks

- Focused run, once, final bytes, `-n 2` through the slot limiter: `test_evidence_hash_scopes.py`, `test_r3_p3_residuals.py`, `test_r3_e2e_preflight_fallback.py`, `test_r3_e2e_preflight.py`, `test_r3_batch4_interplay.py`, `test_flux2_per_reference_hook.py`: 468 passed. Two existing fallback tests changed from `prompt_roster_unbound` to `prompt_references_not_sent` on purpose.
- `ruff format --check` on the four Python files: "4 files already formatted"; `ruff check scripts/r3_e2e/preflight_check.py`: "All checks passed!". The new test file had one import-order fix, applied with `ruff check --fix`.
- mypy: the project gate covers `src/image_correction` only and no `src` file changed, so the gate is `not_run`. Run once on `scripts/r3_e2e/preflight_check.py` for information: pre-existing import-resolution errors outside the changed lines; the one error my change introduced (`trim_sent: object` in `len`) was fixed by typing it `Any`, and the re-run showed nothing in lines 640-990.
- `eol_check.py --fix` (my Python `write_text` produced CRLF in `scripts/r3_e2e/README.md`): fixed to LF; "eol_check: clean".
- Mutants (scratch copy, focused tests, `-n 2`), all killed: M1 references check accepts a differing `transmitted`; M2 prompt check accepts it; M3 `if not sent_ids` inverted (unsent folded back into `roster_unbound`); M4 `skipped` dropped from `NOT_RETRIEVED_STATUSES`; M5 unrecorded send flag unchecked; M6 `or module is None` removed (`flux2_editor.py`).
- Not run: the full suite, GPU, live runs.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Preflight code vocabulary and retrieval status set | none (verdict vocabulary) | n/a | n/a | refusal tests in `test_r3_p3_residuals.py` (mismatch, unrecorded flag, unknown status, composed roster, plan with a not-run retrieval); the non-default case is the `skipped`/`off`/`unavailable` pass | protocol-bound |
| `allowed_fallback_reasons`, `plan_file_name` (existing preflight config) | `PreflightConfig` | unchanged | unchanged | existing tests unchanged and green | configurable (unchanged) |

## Handoff

- **Current status:** residuals 1, 2, 3, 6, 7 done; 4 and 5 deferred (hash-scoped files).
- **What was already done:** see Result and Checks.
- **What the next agent must do:** the PM commits; put the two deferred fixes (rows 4, 5) in the next requal batch together with any other scoped edits.
- **What must not be repeated:** the six mutants and the 468-test run on these bytes.
