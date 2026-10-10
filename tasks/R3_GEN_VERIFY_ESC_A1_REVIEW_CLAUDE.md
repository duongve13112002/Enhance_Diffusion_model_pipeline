# R3-GEN-VERIFY-ESC a1: first full review (Claude)

- **Reviewer:** `opus-review-genverifyesc`, QA (`opus-qa-high`), Claude Opus 5.5, effort high. Single pass (decision 112).
- **Diff:** `f2b13fc2..0cf68195`, branch `r3-gen-verifyesc-20261011`. No code edited; this file is unstaged.

## Verdict

**Returned on one P2, conditional on a PM ruling about 248.1 semantics (F1).** I found no route where Claude alone turns a local REVIEW, unverifiable or REJECT result into ACCEPT beyond what decision 236 allows. Correction behaviour is unchanged. If the PM rules that escalating a lower candidate in a job that already has a local automatic pass is the intended 248.1 reading, F1 becomes a residual and the attempt can be accepted with the P3 items below.

## Findings

| # | Sev | File:line | Input / command | Observed vs expected | Minimal fix | Evidence | Bug class + sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P2 (conditional) | `src/image_correction/generation_acceptance.py:1347`, `:1358-1366` | Scratch probe `test_review_probe_genesc.py` (copied tree): 2 candidates; local Qwen satisfies every check of c0, c1 has `r0` UNCLEAR; `per_request` on; `accept_generation_candidates(..., escalation=...)` | **Observed:** c0 is `PASSED_AUTOMATED_CHECKS` locally and stays best, yet 1 paid Claude call runs for c1 (`successful_24h: 1`, `job_consumed_or_held: 1`), and the job records a local outcome `failed=1` (`any(attempted)`). **Expected (decision 236, "after the bounded local attempt fails", and 248.1, "the candidate that needs it"):** a job whose local pass already decides the selection spends no call from the shared day share (10/day with correction) and does not count as a window failure. The call can change the selection only through an arbitrary tie-break (DINO or seed) among passes. | In `_escalate`, before `window_route`: if any `verdicts[i].passed`, call `record_local(job_id, failed=False)` and return `None`. Pin the case with a test (one passing plus one unverifiable candidate: no Claude call, outcome `0`). | reproduced | **Class:** the escalation trigger ignores the job-level outcome. **Sweep:** (a) target selection (`:1358-1366`) skips only `NOT_COMPLETED`, so a candidate that a fill cannot lift (capped, `reference_identity_unconfirmed`) can also take the one call while a liftable lower candidate waits; this is a cost issue and never a false pass, because `_require_complete_pass` refuses caps and identity gaps. (b) the `record_local` flag `any(attempted)` counts a job with a pass as failed, which inflates the window rate by up to n. (c) `window_route` is called for healthy jobs too (see the window ruling below). (d) `per_request` off with the window off: the function returns before routing, correct. |
| F2 | P3 | `tests/unit/test_generation_verification_escalation.py:289` | Reviewer mutant RM-A, `failed=any(attempted)` changed to `failed=all(attempted)` (copied tree, focused file, `-n 2`) | **Survived:** 40 passed. The test with mixed candidates asserts only `row[:2]`, and every other outcome test has a single candidate or only usable candidates. The documented "one outcome per job, `failed = any`" rule is unpinned. | Assert `outcomes(store) == [(JOB_ID, "verification", 1)]` in the 3-candidate test, or in the new F1 test. | reproduced | Test gap in window accounting. Sibling: the window-routed test pins the absence of an outcome (kills M6-like changes); the per-request test pins `1` for one candidate only. |
| F3 | P3 | `src/image_correction/verification_merge.py:218-227`; `tests/unit/test_generation_verification_escalation.py:926` | Decision 130 asks for property tests of validation and binding invariants. The only property test covers the label contract. Reviewer mutant RM-C (`and not uncertainties` changed to `and True`) **survived** (40 passed). | The trust-critical `resolve_review` invariant has no tracked property test. RM-C is equivalent at the verdict level because `judge_candidate` (`generation_acceptance.py:955`, `:427`) refuses a pass with uncertainties, but the merge-level guard is unpinned. Case: local SATISFIED with Claude UNVERIFIABLE keeps Claude's uncertainty while every check is SATISFIED. | Track a Hypothesis property: merged ACCEPT implies every check SATISFIED, no issues and no uncertainties; any REJECT stays REJECT; a local VIOLATED is never ACCEPT; `resolve_review=False` is unchanged. My scratch probe of exactly this (400 examples) **passed**. | reproduced (mutant), probe passed | Test gap in merge monotonicity. Sibling: NOT_APPLICABLE blocks `resolve_review` (stricter than `observation_verify.py:310-319`, where NOT_APPLICABLE does not break completeness). Generation never emits it (`judge_candidate` counts it as unverifiable), so this is not a defect, but the docstring at `verification_merge.py:117` ("the way the observation protocol does") overstates the match. PM wording fix. |

Non-blocking notes:
- **N1 (latent evidence ambiguity):** for a merged or escalated report, the final `provenance.request_id` is the candidate's id (`generation_verification_escalation.py:201`), which names the **local** raw evidence, while `verifier_provider_id` is `claude-api`. Claude's raw evidence id is only in `escalation.claude_evidence_request_id`. No consumer resolves evidence by `provenance.request_id` today (`VisualEvidenceStore.for_request` has no caller, by grep). Any future evidence exporter must read the label. Record this as a residual.
- **N2:** M6 equivalence is accepted. `ClaudeCallLedger.record_local_outcome` returns early for a routed job (`claude_call_ledger.py:562-565`). The guard in the driver matters only for a different implementation of the `GenerationEscalation` protocol.

## Window-trigger PM decision (author's pending item): consistent, recommend accept

- Same as correction (`visual_composition.py:531-576`): one persisted routing per job (`route_escalation_job`), a routed job records no outcome, and outcomes aggregate per job (`MAX(failed) GROUP BY job_id`, so correction is also "any failed").
- Deviations forced by 248.1:
  - Local always runs first; correction skips local for a routed job.
  - A routed job calls Claude only when a candidate needs it. A healthy routed job therefore uses a cooldown slot without a call, which is conservative on budget.
  - A failed window call keeps the local result. This is the same end state as correction's "run local after a failed window call".
- Only F1(b) (pass jobs counted as failed) skews the window. Fix it together with F1.

## Coverage

| Dimension | Result | Evidence |
|---|---|---|
| False pass, partial or missing coverage | none | `judge_candidate` requires exact coverage (`:939-940`); the merge validates both payloads against the frozen context; my property probe passed |
| False pass, capped job | none | `_require_complete_pass` refuses `cap_reasons` (`:420`); the cost side is in F1(a) |
| False pass, automatic references | none | Driver block (`:1371-1374`), plus verifier preflight `_claude_preflight`, plus the transport `bytes` check; tests at `:509` and `:544` |
| False pass, stale or foreign reply, mismatched index | none | `_labelled` checks candidate digest and request id; provenance validator binds both verifiers to the same inputs and planner; `judge_candidate` binds request id `job-cN` and digest; `test_an_escalated_report_is_bound...` |
| False pass, schema-valid but empty reply | none | `mandatory_total < 1` refuses a pass; coverage equality |
| `resolve_review` never lifts REJECT; correction unchanged | holds | Code `:218-227` (REVIEW only); default `False`; correction `_labelled` has no `resolve_review`; property probe |
| Local error, Claude alone | by design (decision 236, same as correction) | Label `local_outcome=error`; trust uses Claude's relation; identity is re-judged locally |
| Order: all n local first; one target; tie-break | holds | Phase 1 loop, then `_escalate`; `_ranking_key` total order ending in index; RM-B (reversed ranking) **killed** (5 failed) |
| Shared 3-call cap, day share, concurrency | holds | One controller and ledger; tests at `:590`, `:602` and `:616` pass; at most 1 verification call per job |
| API-error stop | holds (ledger unchanged) | Failures map to `failed_*`, and the local result stays (`:698` parametrized) |
| Evidence labels, local failure kept, request ids | holds; N1 | `verdict_summary` names provider and model; the label keeps the local code and provenance; no Anthropic request id (`response_id=None`) |
| Disagreement record (248.2) | holds | No `source_sha256`; binds index, candidate, ledger and references digests; a write failure leads to `visual_escalation_merge_refused` and the local result stays |
| 248.3 stricter wins | holds | `_choose` is unchanged; a locally violated candidate is never targeted |
| Shared verifier code regression | none found | `write_disagreement_records` refactor: same keys (`sort_keys`), same name hash, same empty early return; `_claude_preflight` keeps the same refusal order; `test_claude_escalation.py` passes |
| Hash scopes and import closure | unchanged | `git diff --quiet` on `test_evidence_hash_scopes.py`; test passes; lazy import in `build_production_stages` |
| Configuration audit, literals, profiles | complete | No config diff; `escalation.enabled: false` in `dev.yaml`, `linux-h200.yaml`, `r3-gen-8gb.example.yaml` and `claude-vlm.example.yaml`; all 14 cited test names exist |
| Lifecycle | holds | Transport closed in `finally`; controller per job is inert (the client is built per call) |
| Security and secrets | holds | Cloud is gated 3 times (submission, `allow_cloud is True`, controller policy); no `.secrets` access |
| Docs truthfulness | F3 docstring nit; otherwise accurate | Task-file claims match the code |
| Mutants | author: 10 killed, 1 equivalent (accepted). Reviewer: 3 run | RM-A survived (F2); RM-B killed; RM-C survived but is equivalent at the verdict level (F3) |

## Commands run (via `test_slot.py`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted)

- Delta: `pytest -n 2 test_generation_verification_escalation.py test_evidence_hash_scopes.py test_claude_escalation.py test_generation_verification.py`: **276 passed**.
- `--hypothesis-profile=explore` on the label property test: 1 passed.
- Copied tree (`src tests prompts configs contracts`): baseline 40 passed; RM-A, RM-B and RM-C as above; F1 probe and the merge property probe as above.

## not_run

- `ruff` and `mypy`: no concrete suspicion (decision 111).
- Full suite: PM, at integration.
- Runtime and config tests (`test_generation_pipeline_runtime.py`, `test_generation_pipeline_config.py`): unchanged by any finding, and the author ran them.
- Live Claude, GPU and network tests: not authorized.

Scratch under `.tmp/review-genverifyesc/` was removed.
