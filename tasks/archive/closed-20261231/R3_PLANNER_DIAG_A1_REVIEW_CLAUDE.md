> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-DIAG attempt 1: single-pass review (Claude)

Reviewer `opus-review-plannerdiag` (QA, Claude Opus 5.5, effort high). Commit `31373c62` (base `f3724b38`). Requirements: R-206, R-236, R-244. No git writes, GPU, live model or provider call.

## Verdict

**RETURN (one P2).** The design reading is correct and no untrusted ledger can reach a pass. However, the new identity rule ("last SUCCEEDED, else last INCOMPLETE_COVERAGE") can name a planner that did not produce the returned ledger. On a profile with R-236 planner escalation, the job record then labels a Qwen ledger as Claude Haiku's. Three P3 items can be fixed at integration.

## Findings

### F1 (P2, evidence binding): planner identity can name an attempt that did not produce the ledger (`reproduced`)

- **Where:** `src/image_correction/generation_pipeline_runtime.py:203-207` (`_planner_identity`). It interacts with `requirement_planner.py:696-728`: when the per-request escalated ledger is not COMPLETE, the planner keeps the local ledger, and the Claude attempt is still the *last* attempt in `planner_attempts`.
- **Probe:** this reuses the labelled doubles in `tests/unit/test_claude_escalation.py` (`planner_service`, `controller_for`, `plain`) on a copied tree. Qwen returns `valid_payload(complete=False)` twice and Claude returns the same catch-all reply. The probe then calls `_planner_identity(result.ledger)` (file `.tmp/plannerdiag-review/probe_identity.py`).
- **Observed:** every requirement source is `('qwen', 'qwen-requirement-planner')`. The attempts are `[qwen normal incomplete, qwen repair incomplete, claude-api fallback incomplete]`, and the identity is **`('claude-api', 'claude-haiku-5-5')`**.
- **Expected:** `('qwen-requirement-planner', 'qwen35-2b')`, the attempt whose reply built the ledger.
- **Sibling (same class, older rule, now pinned by new tests):** with a window-routed Claude attempt that is `succeeded` but untrusted, followed by Qwen incomplete twice, the ledger is again all Qwen and the identity is again `claude-api`. In the base this was already wrong for that sequence. `test_a_succeeded_attempt_wins_over_an_incomplete_one_in_either_order` and the Hypothesis property both pin "outcome priority". The invariant should be "names the producer".
- **Impact:** `record["planner"]` is wrong in four places: the job record, the stored plan document (resume binding), the verdict document (`generation_pipeline.py:3563-3569`) and the API `record`. R-236 requires each escalated result to be labelled truthfully. Here a local result is labelled as Claude. No false pass: the cap `ledger_untrusted` still holds. Reachable when a profile enables planner escalation with `per_request` (R-236 allows this for the user's local and Vast profiles). Profile E is unaffected (`not_configured`). In the base, the per-request case failed `planner_identity_missing`, so this attempt introduces the wrong label for it.
- **Root cause / class:** the identity is derived from the order of attempt outcomes instead of from which attempt produced the ledger.
- **Minimal fix (runtime only; `requirement_planner.py` is evidence-hashed):**
  1. Candidates are the ledger-bearing attempts (SUCCEEDED or INCOMPLETE_COVERAGE).
  2. The producer provider is the single `source.provider_id` shared by all `ledger.requirements`; pick the last candidate with that provider id.
  3. If the ledger has no requirement, accept only when all candidates share one (provider, model).
  4. Otherwise fail closed (`planner_identity_missing`, with evidence).
  5. Replace the outcome-priority property with the producer invariant, and add the two probe sequences as tracked tests.

  Alternative: have the planner return the index of the producing attempt. This is cleaner but stales the qualification source hashes.

### F2 (P3, docs): wrong design citation in the docstring

`generation_pipeline_runtime.py:197` cites "docs/generation-pipeline.md, stage PLAN", but that document has no `ledger_untrusted` rule (the task file §5 says so too). Cite `docs/note/N078-generation-pipeline-design.md` §1 (line 29) and §5 (line 213) instead.

### F3 (P3, claim): the premise of the open question is inaccurate

Task §6 says that with no ledger-bearing reply "no ledger exists to cap and the code path would need a synthesized ledger". That is not so: `requirement_planner.py:757-768` returns `_review_ledger(structured, attempts, "trusted_ledger_incomplete")`, a NEEDS_REVIEW ledger built from the structured base. A ledger exists; what is missing is a *model identity* for it. Correct this before the PM puts the question to the user (see the answer below).

### F4 (P3, test wording)

`attempts_ledger` is documented as "A trusted structured ledger…", but it attaches synthetic attempts with one shared provider. Fold this into the F1 test rewrite.

## Answer to the open question (no-ledger-bearing planner reply)

- **What the design sources say:** N078:29 and N078:213 key on "ledger untrusted / incomplete → plain text generation, capped `ledger_untrusted`". The planner does return such a ledger in this case (F3), so the literal text leans towards continuing.
- **What no source covers:** which planner identity the job binds when no model reply produced the ledger. R-206/R-244 ("every prompt goes through the VLM planner") and `record["planner"]` both assume a model produced the ledger.
- **Not applicable:** decision 250b/254 concerns enhancement overruns; decision 246 concerns resume.
- **Answer:** this is a user decision. Fail-closed (current behaviour) is the safe, reversible interim; it can never false-pass. If the user chooses "continue", it needs a defined identity label (for example the structured extractor) plus tests.

## Coverage table

| Dimension | Result |
|---|---|
| Design conformance (N078:29/213, R-236) | Clean: an untrusted ledger continues as plain generation with a cap; the docstring cites the wrong document (F2) |
| Identity choice | **F1** (P2) |
| Untrusted ledger reaching retrieval, enhancement, verification or a pass | Clean (reasoned, full path): retrieval skipped (`generation_pipeline.py:2266`); enhancer skipped (`:2426-2435`); keyword set only when trusted (`runtime:382`); local verification gets `ledger_untrusted` (`generation_acceptance.py:1238`); Claude verification escalation needs `trusted` (`:1500`); an automatic pass needs empty `cap_reasons` (`:420`); correction refuses `prior_ledger_untrusted` (`correction_gate.py:285`) |
| Evidence content | Clean: only enum values, `RegistryId` ids/codes, sha256, counts, `Literal` schema codes; `diagnostic.message` and schema locations excluded; attempts ≤ 3 by schema (`requirement_ledger.py:285`), slices at 8; JSON-safe types |
| Resume/flush | Clean: `planner_evidence` is set before `_advance(RETRIEVING)`, which writes the full `run.record`; a re-plan overwrites it; `_restore_plan` returns `evidence=None` (documented) and the persisted key survives; `_flush_record`/`_CALL_EVIDENCE_KEYS` do not need it; `failure_evidence` is written only on the terminal path |
| Consumers of the new keys | Clean: `job_document` and the driver (`scripts/r3_e2e/run_generation_e2e.py:414`) copy `dict(job.record)`; no contract schema constrains record keys; the verdict document copies only `planner` |
| Failure paths (7 no-ledger outcomes, `StageFailureError` normalisation) | Clean: fail closed with the fixed code plus evidence; a bad code becomes `stage_failed` and the evidence is copied |
| Security/secrets | Clean: no prompt or reply text; ids already present in `record["planner"]` |
| Configuration audit | Clean: no setting; the two bounds are protocol-bound; outcome literals are safety-bound (F1 changes the rule, not the class) |
| Lifecycle/cleanup | Not applicable (no process, GPU or file handle added) |
| Tests | Pin the outcome-priority rule, not the producer invariant (F1/F4); otherwise good |
| Docs | F2, F3; docs are deferred to acceptance by design |

## Probes and checks

| Command (copied tree `.tmp/plannerdiag-review/tree`, slot limiter, `PYTHONNOUSERSITE=1`, origin asserted in the copied `src`) | Result |
|---|---|
| `pytest -q -s tests/unit/test_review_probe_identity.py` (per-request: 2 cases; window: 1 case) | per-request local-complete: identity correct (Qwen SUCCEEDED); **per-request local-needs-review: identity `claude-api`, sources all Qwen (F1)**; **window: identity `claude-api`, sources all Qwen (sibling)** |

## Mutants

- Author's records (`.tmp/plannerdiag/mut/results.json`): all 12 are marked killed, each with a named failing test, consistent with task §10. Not replayed (decision 111).
- Reviewer mutants (copied tree, focused file, `-n 2`, `-x`):

| Mutant | Result |
|---|---|
| R1 `diagnostic_codes` carry `code:message` text | killed (`test_planner_evidence_records_outcomes_and_codes_but_no_text`) |
| R2 `SCHEMA_FAILURE` added to the identity outcomes | killed (`test_an_attempt_that_produced_no_ledger_names_no_planner_and_carries_evidence[schema_failure]`) |
| R3 a normalised code drops its evidence | killed (`test_a_stage_failure_code_outside_the_allowlist_is_normalised_and_evidence_is_copied`) |

## not_run

- Focused and regression suites on `31373c62`: superseded by the author's run on the same bytes (decision 111).
- Ruff and mypy: no concrete suspicion (decision 120).
- Hypothesis `explore` profile: the property encodes the wrong invariant (F1), so hunting on it would not find the defect.
- Live runs: forbidden.

Scratch: the copied tree and basetemps were deleted. Kept: `.tmp/plannerdiag-review/probe_identity.py` and `mutants.py` (small, cited above).

## Delta review (a2)

Commit `8569655d`, delta `31373c62..8569655d` only (decision 112 step 4). Reviewer `opus-review-plannerdiag`.

**Verdict: ACCEPT.** F1 is fixed as a class, F2-F4 are fixed, and the changed lines show no regression. No new finding.

| Item | Result | Evidence |
|---|---|---|
| F1 (P2) identity = producer | **Fixed (class)** | The rule now uses the producer stamped on the requirements (`source.provider_id`, set from the producing attempt's descriptor), intersected with the attempts that returned a plan. It fails closed on several producers, on no matching attempt, and on more than one (provider, model). A plan with no provider-authored requirement is accepted only with exactly one candidate; every planner path I traced that reaches that state has only the adopted attempt as candidate (`requirement_planner.py:727`, `:748`, `:757`). |
| My a1 probes (`probe_identity.py`) on a copied a2 tree | **Fixed (reproduced)** | Per-request, local complete: `qwen-requirement-planner`; per-request, local needs-review: `qwen-requirement-planner` (was `claude-api`); window-routed Claude succeeded but untrusted: `qwen-requirement-planner` (was `claude-api`). 3 passed. |
| Sibling forms | Covered by tracked tests | `tests/unit/test_generation_planner_identity.py` runs the real `RequirementPlannerService` over labelled doubles; `produced_ledger` covers unreachable combinations; the Hypothesis property now asserts the producer invariant, not outcome order. |
| F2 (P3) citation | Fixed | The docstring cites N078 stage 1 and the failure table. |
| F3 (P3) open-question premise | Fixed | Task §6 now says a needs-review plan exists (`requirement_planner.py:757-768`) and the missing piece is a model identity. This remains a user decision. |
| F4 (P3) helper wording | Fixed | `produced_ledger` is documented as a structured-base ledger with labelled synthetic attempts. |
| Regression in changed lines | None | `planner_evidence` gains `requirement_provider_ids` (ids only, sorted, sliced at `MAX_EVIDENCE_ATTEMPTS`, still no text); `_LEDGER_BEARING_OUTCOMES` matches `_attempt` (only SUCCEEDED and INCOMPLETE_COVERAGE return a ledger, `requirement_planner.py:915-952`); `requirement_planner.py` is untouched, so no qualification hash is staled. |
| Author's timing flake (`test_generation_jobs_api.py::test_a_timed_out_submit_still_owns_its_job`) | Unrelated | The delta touches only `_planner_identity` and `planner_evidence`; neither is on the submit, timeout or job-ownership path. |

Checks (copied allowlist tree, slot limiter, `PYTHONNOUSERSITE=1`, origin asserted in the copied `src`):

- `pytest -q -s -n 0 test_review_probe_identity.py`: 3 passed.
- `pytest -q -n 2` over `test_generation_planner_identity.py`, `test_generation_pipeline_runtime.py`, `test_generation_planner.py`, `test_generation_pipeline_failures.py`: 165 passed.

Mutants: I sampled the author's list in task §13 (9 of 9 killed; one equivalent mutant removed from the code). It covers the risky conditions: producers > 1, no-producer filtering, ambiguity, the outcome set, structured `None` ids and evidence drop. Reviewer mutants: none added (the author's set already covers each changed condition). not_run: Ruff and mypy (no suspicion, decision 120), Hypothesis `explore`, broader regression set (author ran it), live runs (forbidden). Scratch tree and basetemps deleted; only `probe_identity.py` and `mutants.py` are kept in `.tmp/plannerdiag-review/`.
