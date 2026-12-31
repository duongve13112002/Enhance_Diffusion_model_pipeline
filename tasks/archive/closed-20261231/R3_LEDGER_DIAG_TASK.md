> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-LEDGER-DIAG (done; CPU diagnosis only, no code changed)

Agent `sonnet-ledger-diag` (Sonnet 5.5, effort high), branch `r3-batch-20261011`, head `198ccd09`. Requirements: R-206, R-236, R-244, R-165, R-009. Decisions 292b, 185/186/191, 236, 261, 276. No GPU, no service, no paid call, no `.secrets/`, no git write. Scratch `.tmp/ledgerdiag/` (deleted except `replay-out.json`, 4 KB, cited in section 5).

## 1. Result in six lines

1. No round-3 job reached `completed` because the planner never produced a trusted ledger: all 10 jobs were capped `ledger_untrusted` at the planning stage (`generation_pipeline.py:2364-2365`). Later stages only propagate it.
2. 8 of 10 jobs (arms E and C, 4 prompts) failed `segment_not_atomic` (`requirement_ledger.py:832-836`): the 2B returned whole-prompt excerpts (1 `global`, or 5 items of five kinds, each spanning all 14-20 words). Repair returned a byte-identical reply (same digest).
3. 2 jobs (e2e-027, both arms) failed `segment_uncovered`: the normal call ran to the 4096-token limit (runaway output, `truncated_response`), the reevaluation reply had 2 excerpts not found in the prompt, so 0 requirements were bound.
4. Raw reply text is NOT stored (digest, byte count, token usage only), so 2B replies were replayed from the persisted resolved ledgers. The verdict is reproduced on all 5 prompts at the current head.
5. The Haiku replies of the earlier diagnostic were replayed through the head: the superset-binding fix (12e52988) removed 4 of the 5 `binding_inference_conflict` blockers, but all 5 replies still end untrusted (`words_uncovered`, since V12 `non_visual` covers nothing). Whether a V13-prompted Haiku fixes this is unmeasured.
6. The gap with the user's "all images pass": the system did not find the images wrong. It could not certify any requirement (violated 0, unverifiable all), so `completed_unverified` means unproven, not failed.

## 2. Research evidence

| Question | Source | Class | Finding |
|---|---|---|---|
| Per-job attempts and codes | `runs/r3-gpu3-arms/{e,c}-20261012-132720/<case>/job.json` `record.planner_evidence` | live | Section 3 |
| Raw replies stored? | `runs/vlm-evidence/<job>/requirement_*.json` (schema `vlm-completion-evidence-v1`) | live | Only `content_sha256`, `content_utf8_bytes`, `finish_reason`, usage; `persist_reasoning_text false`. No reply text |
| Resolved untrusted ledger stored | `runs/corrections/gen-<arm C job>-correction/planning_evidence-*.blob` | live | Full `needs_review` ledger (kinds, exact spans) for the 5 arm-C jobs; arm E digests equal arm C's (temperature 0), so one set covers both arms |
| Haiku raw replies | `runs/r3-planner-diag/20261011T082149Z/results.json` `cases[].raw_replies[0].content` (parsed dict) | live | Replayable. Prompt revision V11 |
| Cap origin | `generation_pipeline.py:2355-2373`, `generation_acceptance.py:608-615, 905-911, 1239` | code inspection | Cap set at planning; retrieval and enhancement skipped; acceptance maps it to `ledger_not_trusted_original` |
| Trust predicate | `generation_planning.py:52-66` (`status COMPLETE` and `coverage_verdict TRUSTED`) | code inspection | Replay target |
| Coverage rules | `requirement_ledger.py:512-531` (blocking set), `670-841` (`resolve_planner_payload`), `925-977` (`assess_coverage`, `longest >= min_blocking_uncovered_run_units` at 973) | code inspection | Section 4 |
| Attempt sequence | `requirement_planner.py:616-835` | code inspection | NORMAL, then one retry (REPAIR on a readable bad reply, REEVALUATION on a response failure), then escalation only if `allow_cloud` and composed, else `_review_ledger(... "trusted_ledger_incomplete")` (825) |
| Repair sampling | profile `vision.sampling_temperature 0.0`, `sampling_seed null`, `stage_overrides.planner null`; `VisionStageOverrides` (`config.py:780-798`) | code and config inspection | Same decoding for every attempt; a stage override applies to the whole planner stage, not to repair only |
| Prompt revision | `requirement_planner.py:66` (V13); diag evidence prompt tokens 1052-1073 (V11) vs 1092-1113 (V13) | live | Round-3 replies differ from the V11 diag for 006/022/033 (only 001 has the same digest `4e56f762`) |
| Escalation exposure | plan: `allow_cloud false` in all 5 cases; profile `claude.escalation.enabled false` | config inspection | The decision-236 path was unreachable in every round-3 job |
| Wire schema | `planner_wire_schema.py:132-150` | code inspection | `non_visual` is required in the schema; `requirements.maxItems` is 512 |

## 3. Per-job table (arms E and C share planner digests; C jobs add `not_corrected / planning_requires_review`)

All: model `qwen35-2b` (Qwen3.5-2B UD-Q2_K_XL, llama.cpp b10883), cap `ledger_untrusted`, `escalation` unreachable, final state `completed_unverified`, ledger `needs_review`. Cap source: the planner stage, not a later stage.

| Case | Attempt 1 (outcome, reply sha 8, tokens out) | Attempt 2 | Blocking rule that made the ledger untrusted | Ledger content |
|---|---|---|---|---|
| e2e-001 | normal `incomplete_coverage`, `4e56f762`, 98 | repair `incomplete_coverage`, same digest, 98 | `segment_not_atomic` (`requirement_ledger.py:834`) | 1 `global`, 25 words |
| e2e-006 | normal `incomplete_coverage`, `89cee4a9`, 255 | repair, same digest | `segment_not_atomic` | 5 items (attribute, count, entity, negative, relation), each 14 words |
| e2e-022 | normal `incomplete_coverage`, `a7f3bdaa`, 104 | repair, same digest (103 tokens) | `segment_not_atomic` | 1 `global`, 31 words |
| e2e-027 | normal `response_failure` `truncated_response`, `341f0f0c`, 4096 tokens (11,670 bytes, finish `length`) | reevaluation `incomplete_coverage`, `4cc136f7`, 106 tokens, 2 unmatched excerpts | `segment_uncovered` (`requirement_ledger.py:834`) | 0 requirements |
| e2e-033 | normal `incomplete_coverage`, `e7b9a71f`, 285 | repair, same digest | `segment_not_atomic` | 5 items, each 20 words |

Same digests in arm E and arm C for every case. The repair prompt did carry the feedback (prompt tokens +231 to +385 over the normal call) and the model ignored it.

## 4. Replay results (current head `198ccd09`, production `resolve_planner_payload`, `ledger_from_planner_payload`, `is_trusted_generation_ledger`, atomic limit 4, min blocking run 1, fraction 0.34 = profile E values)

Method: `python -I` with the canonical `.venv`, `PYTHONNOUSERSITE=1`, no `ANTHROPIC_*`, import origin asserted to be the canonical `src`. Output: `.tmp/ledgerdiag/replay-out.json`.

**2B (reconstructed).** Raw text is gone, so each payload was rebuilt from the persisted ledger (segment 0, kind, exact excerpt; `depends_on` not recoverable and irrelevant to the atomic rule). This replays the resolved reply, not the original bytes.

| Case | Head verdict | Same as recorded |
|---|---|---|
| e2e-001 | `segment_not_atomic`, status/coverage `needs_review`, trusted False | yes |
| e2e-006 | `segment_not_atomic`, 5 items, 14 units each | yes |
| e2e-022 | `segment_not_atomic`, 1 item, 31 units | yes |
| e2e-027 | `segment_uncovered`, 0 requirements | yes (the reevaluation reply itself is not recoverable; only its empty result) |
| e2e-033 | `segment_not_atomic`, 5 items, 20 units each | yes |

The earlier 2B diag replies (`.tmp/plannerdiag/out/`) no longer exist (the folder is gone); only their digests survive in `tasks/R3_PLANNER_DIAG_TASK.md`, so they could not be replayed.

**Haiku (raw replies, V11 prompt).** Old verdict from `offline-replay.json` (head before 12e52988) against the head now:

| Case | Old blocking | Old advisory | Head blocking | Head advisory | Head trusted |
|---|---|---|---|---|---|
| e2e-001 | none | `words_uncovered` ("A with an a and a a") | none | same | no (`coverage needs_review`) |
| e2e-006 | 2x `binding_inference_conflict` | `words_uncovered` | none | `words_uncovered` | no |
| e2e-022 | 2x conflict | `words_uncovered` | none | `words_uncovered` | no |
| e2e-027 | 2x conflict | `words_uncovered` | none | `words_uncovered` | no |
| e2e-033 | 2x conflict | `words_uncovered` | 1x conflict (item `rim of an indoor court hoop` lists [rim, hoop] but contains `court` too) | `words_uncovered` | no |

12e52988 therefore changed 4 of 5 Haiku verdicts for the better (blocking conflicts gone) but not the outcome. All five V11 replies parked their uncovered words in `non_visual` (for example `A`, `with`, `an`, `a`, `and`, `in the scene`), which the V11 prompt invited and the current rules ignore (`requirement_ledger.py:827-829`). The current V13 text says `non_visual` covers nothing and to attach articles and coordinators to neighbours; whether Haiku obeys it is NOT measured (no paid call allowed here).

Self-consistency of the template: both V13 illustrations (`requirement_planner.py:1188-1216`) replay as trusted ledgers (`complete`, `trusted`), so the template does not teach an invalid answer.

## 5. Classification

| # | Cause | Class | Evidence |
|---|---|---|---|
| 1 | 2B returns whole-prompt or whole-span items (e2e-001/006/022/033), ignores repair feedback | (a) model capability; correct fail-closed (d) for the rule itself | live digests (8 of 8 non-truncated pairs identical), replay |
| 2 | Repair repeats an identical decoding (temperature 0, no seed, same grammar), so the second call adds nothing for this model | (b) design limit of the retry, not a bug | config + live digests; the 2B diag (V11) saw the same, with one exception (e2e-027, repair succeeded) |
| 3 | e2e-027: runaway to 4096 tokens, then empty reevaluation | (a) model, with (c)-hardening room: the grammar allows 512 items and the profile has no repetition penalty | live (`finish_reason length`), code inspection; reply text unavailable |
| 4 | Haiku replies fail `words_uncovered` at head | (b) contract changed after the replies (V11 `non_visual` allowed, V12+ ignores it), so those replies are outdated evidence; V13 Haiku unmeasured | replay + git (`3289f2ef`) |
| 5 | `non_visual` is a REQUIRED wire-schema key yet covers nothing | (b) contract oddity that invites parking uncovered words; fix is a contract/schema change | code inspection (`planner_wire_schema.py:132`); replay shows models use it |
| 6 | One uncovered article keeps a ledger untrusted (`min_blocking_uncovered_run_units 1`) | (d) correct, language-neutral fail-closed; configurable but relaxing it is a gate decision | code inspection `requirement_ledger.py:925-977` |
| 7 | Haiku e2e-033 `binding_inference_conflict` | (d) correct superset rule; model omitted `court` | replay |
| 8 | Escalation never ran | (d)/config: `allow_cloud false`, escalation disabled by design | config inspection |
| 9 | Escalation, when used, gets ONE normal call and no repair (`requirement_planner.py:761-790`; repair exists only for a Claude primary, 588-614) | (b) design limit: a V13 Haiku reply that is only slightly off still ends untrusted | code inspection |

No (c) defect that produces a wrong verdict was found; replay matched every recorded verdict. Nothing was classified `defect`.

## 6. The gap with "all images pass"

- The user judged the pictures. The system's per-job records show `mandatory_total 1`, `mandatory_satisfied 0`, `violated_count 0`, `unverifiable_count 1` for every candidate: one requirement (the whole prompt, or five whole-prompt labels) existed and nothing was checked against any image. `result.reason_codes`: `ledger_not_trusted_original`, `verification_failed_ledger_untrusted`.
- A requirement ledger is the object that verification and correction bind to. The 2B could not cut the prompt into atomic requirements (objects, attributes, counts, relations), so the system could not say which requirement an image satisfies. That does not show any image is wrong; it shows the checker had no checkable obligations (decisions 185/186/191: unverifiable never passes).
- The earlier run `runs/r3-e2e-8gb/20261011-073549` shows the same state (4 of 5 `completed_unverified / ledger_untrusted`, e2e-027 `needs_review`). I could not identify the user's "11 images" set from the records; that is an assumption to confirm with the user.

## 7. Options to reach trusted ledgers on the 8 GB profile without relaxing a gate (none implemented; implementation needs the user's command)

| Rank | Option | Expected effect | Cost | Evidence it stales | User decision |
|---|---|---|---|---|---|
| 1 | Measured Haiku diagnostic at V13 (5 calls, same synthetic prompts), then, if first-shot ledgers are trusted, enable per-request Haiku escalation (decision 236) with `allow_cloud true` for the planner role only | Highest chance of trusted ledgers without a new model. Unknown until measured: V11 replies fail at head 5 of 5, and escalation gets no repair (row 9) | Diagnostic: up to 5 of the host's 10 daily calls. Escalation: about one Haiku call per failing job (4 of 5 round-3 prompts), at most 3 per job, 20 per day shared. Latency: not measured here. VRAM 0 | Config only for escalation (profile digest, runtime digests); a code change is not needed for the diagnostic | Yes: paid calls and enabling cloud for the planner |
| 2 | Free 2B experiment through `vision.stage_overrides.planner` (thinking on, `max_output_tokens`, repetition penalty, small temperature) on the same 5 prompts | May fix the e2e-027 runaway; weak evidence that it changes whole-prompt output (the 2B ignored feedback and 2 few-shot examples) | GPU minutes on the 8 GB card, same VRAM as today, no paid call | Profile digest and any bound evidence (config only, no code) | Run-time approval for the GPU session; no policy change |
| 3 | Larger or different local planner (a 4B/9B-class Qwen on 8 GB if it fits alone under the host lease, or a larger model on H200 or Vast) | Most likely to produce atomic items; fully automatic and free per job | New model identity, download, qualification of the planner family, rental if H200/Vast; 8 GB fit unmeasured | Planner evidence, runtime digests, the WP13 reports bound to the planner identity | Yes: model identity (decision 185 selectable VLM) and spend |
| 4 | Retry with different sampling (vary seed or temperature on REPAIR/REEVALUATION) | Makes the second call useful; a 2B can still fail. Example: e2e-027 repaired in the V11 diag | Free; one extra call already paid today | Code change in `requirement_planner.py`/`qwen_client.py`: stales the planner qualification evidence families | Yes (code change) |
| 5 | Planner template: more few-shot of whole-prompt decomposition, plus (b) cleanup: drop `non_visual` from the required wire-schema keys or document it as inert | Small for the 2B (V13 already has 2 illustrations, replies unchanged); removes the parking trap for stronger models | Free, CPU tests | Prompt revision and wire-schema revision; all planner evidence hashes | Yes (contract change) |
| 6 | Allow repair after a Claude escalation (row 9) | Raises option 1 odds when Haiku is slightly off; repair probe (V11) cleared blocking conflicts 5 of 5 but 4 of 5 still had `words_uncovered` | One more paid call per escalated job (still at most 3 per job) | Code change; planner evidence | Yes |
| 7 | Hardening: cap `requirements.maxItems` near the prompt's word count to stop the e2e-027 runaway | Saves up to ~4096 tokens of a bad call; no trust effect | Free | Wire-schema revision, planner evidence | Yes (small contract change) |

Not proposed: loosening `min_blocking_uncovered_run_units` or counting `non_visual` as coverage (relaxes a gate), and a code-owned stop-word or atomic splitter (a keyword core, CLAUDE.md section 10).

## 8. Checks and not_run

- Replay and template self-check ran offline through production functions; no pytest was needed (no code changed). Ruff/mypy: not applicable (no tracked code touched).
- `not_run`: any live call (2B, Haiku, Gemini); original-byte replay of the 2B replies (text not stored; digests only); the 2B diag replies of 2026-10-11 (folder gone); a V13 Haiku measurement; arm B.
- Cleanup: `.tmp/ledgerdiag/` keeps only `replay-out.json`; nothing was started, no process left.

## 9. Handoff labels

- **Current status:** diagnosis complete; every cause classified; no code, config or evidence changed.
- **What was already done:** per-job attempts and rules; offline replay at head of the 2B resolved ledgers and the Haiku raw replies; V13 template self-check.
- **What the next agent must do:** only on the user's command: option 1 (Haiku V13 5-call diagnostic under the 236 budget) or option 2 (free stage-override experiment); then decide on rows 3-7.
- **What must not be repeated:** the 2B repair with the same decoding (identical reply 8 of 8); relaxing the coverage thresholds; counting `non_visual`; judging an image unverified as an image failure.
