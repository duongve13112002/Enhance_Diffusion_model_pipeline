# Claude escalation for the merged VLM role (M4)

Task: [R3_MERGED_VLM_TASK.md](../../tasks/archive/closed-20261231/R3_MERGED_VLM_TASK.md), section "M4". Requirements R-258, R-261; decisions 236, 309, 315, 365, 382, 406-408.

## What it is

The merged VLM step (one call: plan, concepts, references, prompt) may fall back to a budgeted Claude call when the local call fails. It is the third `claude.escalation.roles` key beside `verification`, `planner` and `prompt_enhancement`: `merged_vlm`, required in every profile, off in all committed ones. Turn it on with [the overlay](../../configs/overlays/claude-merged-escalation.example.yaml).

| Trigger | When | Route |
|---|---|---|
| `failure_rate_window` | The ledger's recent local failure rate is over the profile threshold | Claude first; local only if Claude yields nothing |
| `per_request` | The last local attempt ended in an allowlisted failure outcome | Claude after the local attempts |

Allowlisted outcomes: `response_failure`, `schema_failure`, `domain_failure`, `incomplete_coverage`, `provider_failure`, `deadline_exceeded`. Busy queue, contract errors, refusals, rate limits and cancellation never escalate and are never recorded as local failures.

## Trust rule

A Claude reply is parsed, bound and checked by exactly the code that checks a local reply, and is trusted no more. The route, model id and an evidence label (`MergedEscalation`: trigger, local failure, Claude calls, repaired, repair baseline, Claude failure) are the only differences downstream. The planner identity (plan document, job record, acceptance provenance) is the route that authored the accepted reply, so a Claude-authored ledger is never judged independent of a Claude verifier; a call with no accepted reply keeps the nominal local identity (its ledger is capped). A local reply carries a label only after a window-routed Claude failure; every other route and label pairing is refused. The offline schema projection drops length and range keywords, so `parse_merged_reply` and `bind_merged_plan` remain the authority. One repair call (own prompt `merged_vlm_repair_v01`) is allowed under `per_request` and `repair_attempts >= 1`; a repair may never loosen a verdict. Every failure ends in the mode-off failure outcome plus a closed `claude_*` code.

## Verification status

CPU tests with labelled doubles only (`tests/unit/test_merged_vlm_escalation_*.py`, `test_claude_merged_escalation.py`, `test_merged_vlm_edit_check_cap.py`); a `no_network` guard fails any test that opens a socket or an asyncio connection (hostname or IP literal, selector and Windows proactor loops, `httpx`), and `tests/unit/test_network_guard.py` proves it fires. No live Claude call, GPU run or key read has happened. Quality of the escalated plans is `not_run`.

## Merged candidate rewrite checks (R-261, decisions 672, 673, 676, 679)

- `merged_vlm.candidate_check: structured_only` uses the structured check alone. `structured_then_vlm` also checks eligible model-written rewrites that the structured check cannot read. Every committed profile that declares the setting uses `structured_then_vlm`, including the Haiku primary and Gemini edit overlays.
- Edit extracts the candidate ledger, then judges bidirectional equivalence over the paired requirements if the structure matches. Both text calls share `merged_vlm.edit_check_timeout_seconds`. Merged generation uses one extraction within the enhancement deadline and requires matching ledger spans. Failed checks withdraw the rewrite and keep the compiled edit instruction or original generation prompt.
- The accepted merged author writes and judges the rewrite. Its provider must be listed in `verification.attesting_providers` and the scope must be `trust_all`, including for local checks. A cloud check uses the accepted route's grant, job and existing ledger window, with a reservation before each dispatch. A planning repair counts separately.
- Before extraction, the cloud capacity preview leaves room for the whole check and outstanding configured follow-ups that share its limits. The Haiku primary projection includes applicable visual verification, reference verification, concept selection, SAM concepts and model-memory confirmation in the arm, plus qualified count attempts in the shared paid limits. Gemini accounts for the edit verifier and applicable SAM concept and count stages. The per-call reservation remains authoritative if jobs race for capacity.
- Load refuses a Haiku primary profile whose arm or shared paid limits cannot hold planning with repair, the check and configured follow-ups. In a Gemini edit window with cloud audit and `structured_then_vlm`, planning and any repair, the audit protocol's minimum calls, both rewrite checks and a listed edit verifier must fit together. The same minimum applies to each registered edit in the manifest forecast. The Gemini ledger includes the already-booked audit in its capacity preview before a rewrite check. [Capacity validation](../../src/image_correction/config.py) · [Haiku manifest forecast](../../src/image_correction/requirement_runtime.py#L1237)

## Known limits

- Decision 823 uses a four-call job cap in the shared Claude merged fallback overlay for dev and Linux H200. The capacity check refuses the same composition at three calls.
- The laptop-3 named Claude generation verifier uses `generation_pipeline.named_claude_verification_max_n`. The ceiling limits requested candidates at admission. Capacity still includes configured reseeds and attempt weights. Omitting the ceiling uses the largest backend-feasible request, so the laptop-3 window refuses that composition at load.

- The independent enhancer and its configured check are separate from the merged author route.
- A prompt rejected by later code checks is not a window failure in M4 (reason for M5).
- A repair after an unreadable first reply has no verdict baseline: it is admitted only through the same parse, plan binding and survival checks as a first reply, never more, and the label records `repaired: true` with `repair_baseline: none`.
- A repair refused before it is sent (budget, USD, setup) leaves the first reply's failure code standing; the refusal stays in the attempts.
- Excerpt grounding is not NFC-normalized, so a decomposed (NFD) excerpt fails `plan_untrusted` on both routes alike. Changing it is a planner-authority change: residual for M5.
