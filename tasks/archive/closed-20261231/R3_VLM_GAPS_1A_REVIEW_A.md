> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-VLM-GAPS-1A attempt 1: independent review A (decision 555, decision 112 single pass)

Reviewer A of 2. Worktree commit `c40c8bd6`, base `3acd1191`. Read-only on code; this file is the only edit.
R-IDs: R-261, R-236, R-259.

## Step 0 (written before the review, decision 336; read-only role, continues)

### Unknowns

1. Does `GeminiVlmProvider` bind `(mode, digest)` per asyncio task, and can a stage outside its mode set be admitted (L1-L3)?
2. Do judge, count and enhancement paths each book a ledger row before any network call, and does `verify_judge_receipt` re-check the ledger row, not only digests (C8)?
3. Does the attester gate (`verification.attesting_providers`, decision 537) apply to the new Gemini count route, and does a count ever attest without a bound report (309)?
4. Is the capture-directory guard sound for the stated residuals (planner captures with no run directory)?
5. Do the digest-pin suites and manifests really move only for stated reasons?

### Review plan (finish line)

| Step | Work | Done when |
|---|---|---|
| 1 | Read the diff of the high-risk modules: `gemini_vlm_provider/ledger/settings`, `gemini_count_route`, `count_source_counter`, `reference_judge_providers`, `auto_reference_judge_receipt`, `auto_reference_evidence`, `auto_reference_stage`, `prompt_enhancement`, `capture_directory_guard`, `config.py` validators | each pre-mortem class A/B/C/D/L has a verdict (covered by test, gap, or defect) |
| 2 | Run delta tests via `test_slot.py` (`-n 2`, private basetemp): `test_vlm_gaps_1a_*`, configs sweep, key-effect, hash scopes, json depth, digest-pin suites, count routes, importers of changed modules; Hypothesis `explore` on the new properties | results quoted, failures reproduced |
| 3 | Probe scripts on a scratch copy for any suspected defect; at most 3 mutants on the riskiest lines | each finding has severity, file:line, probe, observed vs expected |
| 4 | Judge the four residuals | each residual has a verdict |
| 5 | Write findings index and coverage table here; delete own `.tmp/vlm-gaps-1a-review-a/` scratch | file complete |

Environment: project `.venv` interpreter by absolute path, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src`, ANTHROPIC_* variables removed (not emptied), no network, no GPU, no `.secrets/`.

## Verdict

**No P0, P1 or P2 defect found by static review. Attempt 1 is not blocked by this review.** Seven P3 items below (none blocks, decision 112(3)). **Tests were `not_run` by this reviewer** (see Test results): both machine-wide test slots were held by `r3-vl-embed` (since 01:09) and `r3-ci-fix` (since 00:39) for the whole session, and the limiter may not be bypassed. Every verdict below is therefore `reasoned` from code reading (full-path), not `reproduced`; the PM or reviewer B should run the listed suites once a slot is free. No mutants were run (they need a slot too).

## Findings (P3, nonblocking; evidence is `reasoned` full-path)

| # | Sev | Where | Finding | Impact | Minimal fix |
|---|---|---|---|---|---|
| F1 | P3 | `prompt_enhancement.py` ~1581 (`lineage["gemini_call_ids"] = list(client.call_ids)`) | Raw ledger call ids are stored in the lineage; the class docstring and the Step 0 design say hashed. No production consumer re-checks `enhancer_provider_id` against the profile. | A raw id names a job in stored lineage. It is not a secret and not an attestation input; the enhancement never attests. | Store `sha256(call_id)` like the judge receipt, or correct the docstring. |
| F2 | P3 | `config.py` `validate_judge_provider` (~12300) | Does not require `images.max_images_per_call >= 2`, while the count validator does (`COUNT_CALL_MIN_IMAGES`). | Misconfigured profile loads and fails closed at run time as `judge_setup_refused`. No wrong verdict. | Same load-time check as the count validator. |
| F3 | P3 | `gemini_vlm_settings.py` `GEMINI_VLM_STAGE_MODE_SETS["reference_judge"]` | Admits `generate` and `edit`; no caller uses `generate` (the stage's own comment says an unused mode only widens the allowlist). | Wider allowlist than the code needs; a future caller binding `generate` would be admitted without a decision. | Narrow to `{edit}` until a generation judge exists. |
| F4 | P3 | `auto_reference_judge_receipt.py` `configured_judge_identity`, `parse_judge_receipt`; `auto_reference_stage.py` | Both functions have no production caller. `verify_judge_receipt` runs once, at mint time, without `ledger_call_hashes`; the ledger check lives in `GeminiReferenceJudge.finish`. Downstream consumers see only the evidence's self-consistency (`judge_receipt` present exactly when `destination == "cloud"`). | The receipt cannot be re-verified from stored evidence against the profile later. Not exploitable inside one process. | Either wire both into the evidence loader or mark them test-only/documented as "for consumers". |
| F5 | P3 | `reference_judge_providers.py` `_send`, `prompt_enhancement.py` client | Judge and enhancement pass `role_cap=None`: no per-stage per-job cap (pre-mortem L7). | One stage can use the whole `gemini_vlm.max_calls_per_job`; the job-level cap, stage limit, window and USD guard still hold. | Add per-stage caps to the profile if the user wants isolation. |
| F6 | P3 | `GeminiReferenceJudge.finish` | Checks every receipt entry is a ledger row, not the converse. A row booked by an unexpected exception type in `_send` would have no entry. | Under-reporting inside the receipt only; the ledger still counts the call (budget is safe). | Compare the booked-id set with the receipt set in both directions. |
| F7 | P3 (coverage) | tests | No test reaches `GeminiVlmCallLedger.batch_capacity`, `GeminiCountReader`, `gemini_route_identity`, the `reader_identity` Gemini branch, `run_qualification(allow_cloud)` for gemini, or `scripts/count_verifier_qualification.py::_gemini_reader`. The pre-mortem names for A7 (`test_counter_identity_digest_covers_every_reader_value`, `test_reusable_kind_is_an_exact_allowlist`), A9 (`..._entity_text_cannot_widen_the_schema`, `test_negated_entity_is_not_counted_by_a_cloud_counter`) and A10 (`test_qualification_runner_cannot_skip_the_ledger`, `test_prepricing_is_advisory_reservation_decides`) do not exist under those names or any other in `test_vlm_gaps_1a_count.py`. | The code reads correct (`SOURCE_COUNTER_KINDS` is an exact allowlist; `SourceCounterIdentity.__post_init__` refuses other kinds; `reader_admits` requires `counter in VERIFIER_CALL_ROUTES`, model/provider equality, no escalation, and the kind revision), but a later edit could regress it unseen. | Add the named tests (small, CPU, doubles). |

## Residuals judged

| # | Residual | Verdict |
|---|---|---|
| 1 | `method_comparison.py:95` label still lists `vlm, claude, sam, agreement, none` | Accept. Text only; the code path is unaffected. A fix moves a hash scope, so batch it with the next scope change. P3 at most. |
| 2 | Planner capture directories: neighbour-overlap guard only (no run directory) | Accept. `output_dir` is validated below `runs` (`contracts.py:362-378`) and the audit write site guards it by resolved path; `capture_neighbours()` includes both store artifact roots, databases and every ledger. Not in the list: the `runs` root itself; a planner capture placed under `runs/` is not refused by the lexical guard. Documented residual, no wrong verdict. |
| 3 | Untested cancelled SDK call in `GeminiSourceCounter` | Accept. Same pattern as the Claude counter, `except Exception` does not swallow `CancelledError`, and the reservation row is already booked, so the budget is conservative. Add one test when convenient. |
| 4 | Gemini negation reachability | Accept. Reachable only when the judge-only window lists `reference_judge`; a negated entity still never attests alone (309/537). |

## Pre-mortem classes (read against code and test names)

| Class | Verdict |
|---|---|
| L (ledger, windows, modes) | Covered by `test_vlm_gaps_1a_ledger_modes`: per-task `(mode, digest)` binding, stage-scoped reservations, job-level cap. Gap: L7 per-stage per-job cap absent by design (F5). |
| A (count route, identity, qualification) | Route and source counter covered (`test_vlm_gaps_1a_count`). A7, A10 and the qualification Gemini branch have no tests (F7). A9 partly covered through the ledger-scope tests only. |
| B (enhancement) | Covered by `test_vlm_gaps_1a_enhancement`; closed `gemini_*` reasons; F1. |
| C (judge, receipt, evidence) | Covered by judge_adapter/config/evidence/receipt/stage; F2, F4, F6. Receipt rejects wrong provider, model, request, ledger, original-prompt, call sequence, repeated call and digest mismatch (`verify_judge_receipt`). |
| D (capture overlap) | Covered by `test_vlm_gaps_1a_capture_overlap`: NFC, casefold, trailing dot/space, both write sites around `mkdir`. Residual 2. |
| H (config, defaults) | Required keys refused when absent; `claude` judge refused at load ("not available yet"); every committed profile keeps `local`; call limits are `CallLimit` profile values (457); `attesting_providers` is required for the Gemini count (537). |

## Coverage table

| Dimension | Result |
|---|---|
| Correctness | Clean (no wrong result found). |
| Edge and failure paths | Clean; a budget refusal leaves no row, a refusal stops later targets, a setup failure is a failed call. |
| Security and secrets | Clean: no key handling added outside the client pin; receipt carries digests only; F1 raw call id is the one leak (non-secret). |
| Evidence binding | Clean; F4, F6 are hardening. |
| Attestation (309, 537) | Clean; nothing attests alone, `_validate_gemini_count` and `reader_admits` gate it. |
| Paid-call windows | Clean; job-level, stage, window and USD guards in `reserve`; F5. |
| Configuration audit | Clean apart from F2/F3. |
| Lifecycle and cleanup | Clean: one `asyncio.run` per target, admission and `complete` in one task, no SDK import at module load (tested). |
| Tests and docs | F7. Existing tests loosened only as designed (`test_only_local_valid_requests_are_sent`, `test_count_routes` rows, digest pins with old values documented). |
| Digest pins and manifests | Not run; read-only inspection found only the stated moves. |

## Test results

| Suite | Result |
|---|---|
| `test_vlm_gaps_1a_*`, configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites, `test_count_routes`, importers of changed modules, Hypothesis `explore` | `not_run`: both test slots were held by other agents for the whole session; the queued run was stopped. |
| Mutants (max 3) | `not_run`: same reason. |
| Scratch | `.tmp/vlm-gaps-1a-review-a/` removed; no background process left. |

(Original review notes follow.)

## Progress note 1 (context ~185K; test run queued behind the 2 test slots, other agents hold them)

Read so far: provider/ledger/settings diff, `gemini_count_route`, `count_route_reading`, `count_source_counter`, `count_qualification` diff, `reference_judge_providers`, `auto_reference_judge_receipt`, evidence + stage diff, config validators (count, enhancement, judge, capture), `prompt_enhancement` Gemini path, `capture_directory_guard` and both capture writers.

Candidate findings (all P3 so far; no P0-P2 yet):
1. Lineage `gemini_call_ids` stores RAW call ids (`prompt_enhancement.py:1581`); the class docstring and Step 0 table say hashed. No production consumer re-checks `enhancer_provider_id` against the profile (producer-side only).
2. `validate_judge_provider` (config.py ~12300) does not require `images.max_images_per_call >= 2` (the count validator does, `COUNT_CALL_MIN_IMAGES`): fails at run time as `judge_setup_refused`, fail closed.
3. `GEMINI_VLM_STAGE_MODE_SETS["reference_judge"]` admits `generate`, no caller uses it (the stage comment itself says an unused mode only widens the allowlist).
4. `configured_judge_identity` and `parse_judge_receipt` have no production caller; `verify_judge_receipt` is called once, at mint time, without `ledger_call_hashes` (the stage relies on `GeminiReferenceJudge.finish`). Consumers see only the evidence's self-consistency.
5. Judge passes `role_cap=None`: no per-stage per-job cap (L7); the judge can use the whole `gemini_vlm.max_calls_per_job`.
6. `finish` checks receipt entries are ledger rows, not the converse (a booked row without an entry, e.g. an unexpected exception type in `_send`).
