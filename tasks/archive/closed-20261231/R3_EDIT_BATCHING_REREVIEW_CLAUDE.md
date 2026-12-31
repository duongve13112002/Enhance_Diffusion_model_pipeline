> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-EDIT-BATCHING attempt 2 delta re-review (Claude Opus 5.5, effort high; decision 112 round 2)

Scope: `git diff c126f080 HEAD` (`83cd64ae`). Inputs: both round-1 reviews, task file "Attempt 2", decision 303 (main checkout index l.70; the worktree index has no row 303). CPU only; no GPU, no paid calls; `.secrets/` not touched. Probes and mutants ran on a scratch copy under `.tmp/rev/` (src, tests, prompts, configs, contracts, scripts, tasks, pyproject.toml); it was deleted before handoff.

**Verdict: ACCEPT.** Every round-1 finding is fixed or resolved by decision. 303a and 303b fail closed on every false-pass form I probed. The two new findings are P3.

## Round-1 findings

| Finding | Status | Evidence |
|---|---|---|
| F1 (P2) chained-composite branch untested | Fixed as a class | `test_edit_batching_evidence.py` runs a real 3-pass chain through the coordinator and the SQLite store. It kills X1/X2/X3 plus 14 siblings (implementer sweep; not rerun, decision 111). Both defects found along the way are real and correctly fixed. (1) `_has_durable_composite_integrity` now compares the stored bytes with `_summary_bytes(...)` (`candidate_coordinator.py:2207`), which is stricter than the old parsed compare and is shared with `_persist_candidate`. (2) `verify_stored_composite` requires the chain origin to be exactly one stored SOURCE_IMAGE of the job (`:2697-2707`) |
| F2 (P3) pass order | Fixed | `_search(max_mixed=1)` is a tie-break inside the balance level, with its own node budget; `_pass_order` orders phases; digest v2. Under `explore`, the oracle property passes |
| F3 / PM 4 | Superseded by 303a | see below |
| F4 (P3) `max_passes` | Fixed | Key removed; extra keys are refused. Runtime check `2·passes·pass_timeout > deadline − now` at `reference_pass_execution.py:200-212` refuses `edit_batch_deadline_exceeded` before any editor call, with `edit-batch-deadline-v1` evidence. The load check covers the shortest chain (2) |
| F5 (P3) | Documented | Settings docstring (`config.py`), as decided |
| F6 (P3) | Fixed | `examples()` scales with the loaded profile; used in all 4 property sites |
| Gemini 1 / 2 | Fixed by F4 / 303a | — |

## 303a false-pass hunt (`_whole_verified_chain`, `_count_attested`)

| Attack | Result |
|---|---|
| Count read from a pass verification | Refused. Forgeries `last_pass_report` and `pass_reports_only`; my mutant MU1 (source ≠ S0 check removed) is killed by `last_pass_report` |
| Partial or legacy chain, short or failed finals, pass-shaped entries, `finals_without_passes` | Refused (18 forgeries; `model_copy` bypasses the validators, so the gate is what refuses them) |
| Untyped count, wrong count | Refused (`untyped`, `wrong_count`) |
| Must-keep violated, unverifiable or unchecked; preservation failed | Refused. MU3 (accept any non-VIOLATED keep) is killed by `keep_unverifiable` |
| Wrong source | The S0 check is in the gate, and the pipeline validator requires every passed final's visual source = S0 (`correction_pipeline.py:587`); `foreign_origin` covers stored chains |
| T2 | Unchanged: `stored_plan_has_uncounted_removal` uses `any` over edits and runs before the count read. Probe: an ADD count plus a T2 counted removal in one chained plan → `completed_unverified`/`placement_final_count_required` (G17) |
| Standalone chain-labelled result (no `multipass`) | Fails closed (probe: labels `pass`/`whole`/None → `failed composite_evidence_unbound`); see N1 |

## 303b

- **Two removals on different entities:** both unions are edited in one request; a cross overlap is refused both ways at assembly; the mint's G29 refusal is tested.
- **Mint success path (probe):** a consistent pair passes both selections and `check_removals_disjoint` in the mint (spy saw both regions). The run then stops in `register_human_reviewed_plan` with "reviewed plan differs from review authority binding". That stop is an artefact of the bundle-swap harness, not a 303b defect. A grep finds no consumer downstream that assumes a single count selection. See N2.
- **Must-keep:** `removal_task` keeps every other removal's item. A pixel cross check of each union against the other sets' kept instances runs at the mint and again at assembly.
- **Same-target refusal by name:** both at the validator (items, entity, folded text) and at the audit (named REVIEW question). Synonyms are left to the pixel check. This is a recorded PM decision pending user review.

## F4 residual

`references.multipass.max_passes` (`config.py:5903`, `reference_multipass.py:144` → `multipass_pass_limit_exceeded`) is the pre-existing reference-multipass cap. This delta does not touch it. It is a named refusal sized by the deadline load check, but it is still a configured cap on a user quantity. **It is a separate residual (R-248 / decision 278), not part of this change.**

## New findings (non-blocking)

- **N1 (P3, hardening, reasoned and probed):** `_count_attested` sets `chained` from `multipass`/`multipass_final_verifications` only (`candidate_coordinator.py:1468`). A result labelled `chained_support` but with no chain fields therefore skips `_whole_verified_chain`. It is unreachable: the runner returns every PASSED chained result through `_chain`, and early exits are not PASSED. It also fails closed on the composite route (probe). Fix: add `or result.chained_support is not None`.
- **N2 (P3, test coverage):** the mint success path for two removals has no end-to-end test (the implementer's `not_run` holds). Add one when a native two-removal mint fixture exists.

## Checks run

- `--hypothesis-profile=explore` once on `test_edit_batching.py`, `test_edit_batching_execution.py`, `test_count_removal.py`, `test_audit_plan_count.py` (`-n 2`, test_slot): 180 passed (35 s); no property failure.
- Reviewer mutants (scratch, focused file, `-n 2`):

| ID | Change | Result |
|---|---|---|
| MU1 | `_whole_verified_chain` drops the S0 source check | killed (`last_pass_report`) |
| MU2 | `available = deadline_monotonic` (absolute, not remaining) | killed (2 deadline tests) |
| MU3 | must-keep accepts any status but VIOLATED | killed (`keep_unverifiable`) |

- Probes (scratch, deleted): standalone chain-labelled result ×3; consistent-pair mint; T1 ADD + T2 removal chain.

## Coverage

| Dimension | Result |
|---|---|
| Correctness / authorization (303a, 303b) | Clean; N1 hardening |
| Evidence binding (F1, canonical bytes, origin) | Clean |
| Edge and failure paths (deadline, same target, cross overlap) | Clean; named refusals |
| Configuration audit (`max_passes` removed, literals) | Clean; rows and classification complete |
| Tests | Strong (69 + 10 implementer mutants, 3 reviewer kills); N2 gap |
| Docs | Deferred to acceptance (decision 113); the list in the task file is complete, plus 303a/303b and the worktree index row 303 (PM) |
| Security / secrets | Clean |

## not_run

- GPU, live editor, VLM and Gemini runs: CPU-only review.
- Full suite and CI: the PM's push CI is canonical.
- Implementer lint, mypy and focused runs: unchanged bytes (decision 111).
- Two-removal mint success end to end: no fixture (N2).
