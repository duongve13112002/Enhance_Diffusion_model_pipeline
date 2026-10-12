# R3-HAIKU-V13-DIAG (done; live Claude Haiku diagnostic on the V13 planner prompt, not a qualification)

Agent `sonnet-haiku-v13` (Sonnet 5.5, effort high), branch `r3-batch-20261011`, head `59bc1beb`. Requirements: R-206, R-236, R-244. Decisions 293 (1), 236, 276. No git write, no `.secrets/` access, no GPU, no service, no Gemini. Evidence: `runs/r3-planner-diag/20261012T155557Z/` (`results.json`, harness scripts; synthetic prompts, grep for `sk-ant` = 0).

## 1. Result in five lines

1. 5 calls, 1 per prompt, no retry: **2 of 5 ledgers trusted** (e2e-006, e2e-033: `complete`/`trusted`, 9 and 10 requirements, zero blocking and zero advisory codes on the first reply). Fewer than 4, so the escalation gate is not met.
2. **3 of 5 calls ended `stop_reason max_tokens` at exactly 4096 output tokens** (e2e-001, 022, 027). The client discards a non-`end_turn` reply (`claude_client.py:895-900`), so those attempts are `response_failure` with no reply text and no requirements.
3. V13 fixed the earlier contract defects wherever Haiku finished: both completed replies replay clean through `resolve_planner_payload` (0 issues; V11 gave `binding_inference_conflict` 4 of 5 and `words_uncovered` 5 of 5). Atomic rule: every bound excerpt <= 4 units.
4. The blocker is the output budget (`claude.max_output_tokens 4096`), not the contract. Whether the cut-off text was thinking or a long reply is **unmeasured** (adaptive thinking; reply not stored).
5. Cost: 12,845 input / 18,680 output tokens; latency 13.3-21.8 s per call; ledger planner 10 to 15 of 60; 5 of the host's 10 per day.

## 2. Research evidence

| Question | Source | Class | Finding |
|---|---|---|---|
| Entry point for one Claude planner call | `requirement_runtime.py:302-338` (`claude.roles.planner_primary` makes `ClaudeRequirementPlannerProvider` the primary; `repair_attempts` flows to `primary_repair_attempts`); `claude_requirement_provider.py:56-66` (only NORMAL, plus REPAIR when `repair_attempts >= 1`); `generation_planning.py:68` `plan_generation_prompt` | code inspection | The diag used the primary with `repair_attempts 0`, so exactly one call per prompt. The escalation call (`requirement_planner.py:761-790`, one FALLBACK attempt) needs a Qwen primary, i.e. the GPU, so it was not run; its prompt differs only in the `attempt` label (`requirement_planner.py:1375-1383`) |
| Prompt revision, schema, units, model | `requirement_planner.py:66` (`REQUIREMENT_LEDGER_V13`); `render_requirement_planner_prompt` (1309); profile `requirement_planner.max_atomic_excerpt_units 4`; `claude.model_id claude-haiku-5-5` | live (dry run and receipts) | All five prompts rendered V13; every receipt `model_id claude-haiku-5-5`, `response_identity_verified true` |
| Paid-call ledger and today's count | `runs/claude-provider/call-ledger.sqlite3` (read-only), `runs/claude-provider/evidence/claude-*.json` mtimes; committed profile `claude.escalation.budget` (`max_calls_per_job 3`, `max_calls_per_day 10`, host share of the key's 20) | live | Before: planner 10 succeeded, verification 3 api_error. Last earlier Haiku calls 2026-10-11 ~08:25Z (31 h before), so 0 in the rolling 24 h. Old ledger rows have no `reserved_at`, so the 24 h count rests on evidence-file times (assumption). The H200 host's share is not visible from here. Stricter limit used: 10 per day; 5 used |
| Why a non-`end_turn` reply is a failure | `claude_client.py:895-900`; `requirement_planner.py:1043-1049` (`_QWEN_REPAIR_OUTCOMES` omits `RESPONSE_FAILURE`); `:603-612` (`_primary_repair_due`) | code inspection | `max_tokens` becomes `RESPONSE_FAILURE`; a Claude primary never repairs a response failure and the retry/REEVALUATION branch is Qwen only (`:728`) |
| Output-budget levers | `claude_settings.py:240` (`max_output_tokens` only `ge=1`), `claude_settings.py:301-305`, capability snapshot `claude-capabilities-20261008.json` (Haiku `max_output_tokens 128000`, `thinking_types [adaptive, disabled]`), `claude_client.py:643` (prompt + output must fit input window) | code and config inspection | Raising the budget or disabling thinking is config only; not applied, not measured |
| Do thinking tokens count against `max_tokens` | none read in this task | assumption | Not verified against Anthropic docs here; the receipts do not split thinking from reply tokens |

## 3. Commands

Profile: git-ignored copy of the round-3 profile E (`r3-gen-8gb-e2e.local.yaml`) with `policy.allow_cloud true`, `claude.enabled true`, `claude.roles.planner_primary {enabled true, repair_attempts 0}`; created at `configs/evaluation/zz-haikuv13-diag.local.yaml` (the loader reads only `configs/`), deleted after the run. No tracked file changed.

```
PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$R/src $R/.venv/Scripts/python.exe -B $R/tools/agent-workflow/test_slot.py -- $R/.venv/Scripts/python.exe -I -X faulthandler .tmp/haikuv13/haiku_v13_diag.py [--live --max-calls 5] --out runs/r3-planner-diag/20261012T155557Z
```

A zero-call dry run came first. The harness wraps `provider.complete` only to record the raw reply and to refuse a second call per prompt; production code is untouched. No `ANTHROPIC_*` variable was set. The key file was never opened by me.

## 4. Per prompt (V13, `claude-haiku-5-5`, adaptive thinking, one call each)

| Case | Ledger | Req. | Blocking / advisory codes | Attempt outcome | stop_reason | Latency | Tokens in/out | Reply sha8 |
|---|---|---|---|---|---|---|---|---|
| e2e-001 | not trusted (`needs_review`) | 0 | `trusted_ledger_incomplete`, `unstructured_prompt_requires_planner` (no resolver run, no reply) | `response_failure` | `max_tokens` | 21.8 s | 2579/4096 | none |
| e2e-006 | **trusted** | 9 | none | `succeeded` | `end_turn` | 13.3 s | 2539/2678 | `eb21d489` |
| e2e-022 | not trusted | 0 | same as e2e-001 | `response_failure` | `max_tokens` | 18.8 s | 2590/4096 | none |
| e2e-027 | not trusted | 0 | same as e2e-001 | `response_failure` | `max_tokens` | 19.1 s | 2581/4096 | none |
| e2e-033 | **trusted** | 10 | none | `succeeded` | `end_turn` | 16.8 s | 2556/3714 | `853e637f` |

Offline replay of the two stored replies through the production `resolve_planner_payload`: 9 and 10 bound, 0 issues, matching the production result. `non_visual` was empty in both (V13 asks for no parking).

Step 3 (untrusted ledgers): the REPAIR path for a Claude escalation does not exist, and here there is nothing to repair: the three truncated replies were discarded by the client and never stored, so they cannot be replayed. What blocks is the response failure itself (`claude_client.py:895-900`), which no Claude path retries or repairs. No extra call was made.

## 5. Call ledger

| | planner succeeded | verification api_error | Haiku calls in rolling 24 h | Evidence files |
|---|---|---|---|---|
| Before | 10 (cap 60) | 3 | 0 | 13 |
| After | 15 (cap 60) | 3 | 5 (host limit 10, per-key 20) | 18 |

Exactly 5 paid calls; no Gemini, no retry, no API error.

## 6. Escalation readiness: not met (2 of 5, threshold 4)

No config diff is written, because enabling per-request escalation now would spend up to 3 calls per failing job and, on this evidence, 3 of 5 prompts would fail the same way (one call, truncated, no repair).

Blockers, ranked:

| Rank | Blocker | Share | Which ledger-diag option addresses it |
|---|---|---|---|
| 1 | Output budget: `max_tokens` at 4096 discards the reply | 3 of 5 | None of rows 4-7 directly. Config lever `claude.max_output_tokens` (or `thinking_mode disabled`); row 7 (cap `requirements.maxItems`) helps only if the cut-off was a runaway reply, which is unmeasured |
| 2 | A Claude reply gets no repair after a response failure or in escalation (row 9 / option 6) | 0 of 5 observed here | Option 6 would matter only once replies finish; the 2 finished replies needed none |
| 3 | Contract defects of V11 (binding rule, `non_visual` parking) | 0 of 2 finished replies | Already fixed by V12/V13 and 12e52988 |

Suggested next step (PM decision, not done): rerun only the 3 truncated prompts with a higher `max_output_tokens` (3 calls; 5 of the host's 10 per day remain; the per-key 20 also depends on the H200 share). If all three finish trusted, the 5-prompt result is 5 of 5 and the escalation diff can be written; if they still truncate, the cause is the reply length and row 7 becomes relevant. Raising the budget changes the Claude profile and its digests; any golden digest that binds the profile would need a re-pin (not measured).

## 7. Audit and not_run

- Configuration audit: no runtime change, no new setting. The temp profile only enabled existing keys and was deleted. Retained script literals are `test-only` (case IDs, call cap 5, profile name).
- `not_run`: any call beyond the 5; the other 55 registered prompts; variance (n=1 per prompt); the production escalation (FALLBACK) call itself (needs the Qwen primary and the GPU); a raised-budget rerun; a thinking-off rerun; replay of the three truncated replies (not stored); pytest, mutants, Ruff/mypy (no tracked code changed).
- Cleanup: `.tmp/haikuv13/` and the temp profile deleted; the two harness scripts are archived in the evidence directory. No process, port or GPU use; no git write. Unrelated worktree changes (`tasks/R3_GPU_ROUND3_TASK.md`, `data/`) are not mine.

## 8. Handoff

- **Current status:** diagnostic complete; 2 of 5 V13 Haiku ledgers trusted; 3 of 5 lost to the 4096 output cap; escalation not enabled and no diff written.
- **What was already done:** 5 live first-call plans through the production primary path, offline replay of the 2 finished replies, call-ledger accounting, blocker ranking.
- **What the next agent must do:** on the PM's decision, rerun only e2e-001/022/027 with a higher `claude.max_output_tokens` (3 calls, same harness in the evidence directory), then write the escalation diff if at least 4 of 5 are trusted.
- **What must not be repeated:** the 2 completed prompts (replies stored in `results.json`); the V11 measurements; any call at the 4096 budget for the 3 truncated prompts.

## Rerun (2026-10-12)

Agent `sonnet-haiku-v13b` (Sonnet 5.5, effort high), head `4766b65b`. Requirements R-206, R-236, R-244; decisions 293 (1), 294. Evidence: `runs/r3-planner-diag/20261012T161109Z-rerun/` (`results.json`, `haiku_v13b_diag.py`, `make_profile.py`; `sk-ant` grep = 0). Same harness as section 3, edited only for case IDs (3), call cap 3 and profile name. Git-ignored temp profile = round-3 profile E + `policy.allow_cloud true`, `claude.enabled true`, `planner_primary {enabled true, repair_attempts 0}`, **`claude.max_output_tokens 8192`**; deleted afterwards. Exactly 3 calls, no retry, no error.

### Result

**Escalation gate not met: 3 of 5 trusted (needs 4).** The truncation is fixed: all three calls ended `end_turn` (output 3594-5540 tokens, so the 4096 cap was the cause and 8192 is enough). Two of the three finished replies are still untrusted because of reply defects, not budget.

| Case | Trusted | Ledger / coverage | Req. | Codes | stop_reason | Latency | Tokens in/out | Replay (`resolve_planner_payload`) |
|---|---|---|---|---|---|---|---|---|
| e2e-001 | **yes** | complete / trusted | 15 | none | `end_turn` | 19.0 s | 2579/3925 | 15 bound, 0 issues |
| e2e-022 | no | complete / `needs_review` | 12 | none on the ledger; replay: `excerpt_not_found` "and no pedestrians" and `words_uncovered` "no pedestrians" (both non-blocking) | `end_turn` | 25.2 s | 2590/5540 | 12 bound, 2 non-blocking issues |
| e2e-027 | no | `needs_review` / `needs_review` | 0 | `planner_binding_ambiguous`, `planner_binding_unbound`, `trusted_ledger_incomplete` (replay: blocking `binding_ambiguous`, `binding_unbound`; `words_uncovered` "in") | `end_turn` | 16.5 s | 2581/3594 | blocking issues |

Root causes (reasoned from the stored excerpts in `results.json`): e2e-022 returned the excerpt "and no pedestrians", which is not a contiguous substring of "no people, no pedestrians, and no animals", so "no pedestrians" stays uncovered. e2e-027 returned bare relation excerpts (`with`, `in`) whose explicit bindings match several source occurrences or lack a source-bound item. Both ran with `repair_attempts 0`; whether a REPAIR attempt would fix them is `not_run`. The atomic rule held (every excerpt <= 4 units). n=1 per prompt, so variance is unknown.

Combined with the earlier run: e2e-001, 006, 033 trusted; e2e-022, 027 not.

### Research evidence

| Question | Source | Class | Finding |
|---|---|---|---|
| Is the 10 per day a config value or a code literal? | `configs/claude-vlm.example.yaml:131-132`, `configs/evaluation/r3-gen-8gb-e2e.local.yaml:2225-2226` (`claude.escalation.budget`: `max_calls_per_job 3`, `max_calls_per_day 10`); validation `claude_settings.py:174-175`; ceilings `claude_settings.py:37-38` (`CLAUDE_ESCALATION_JOB_CEILING 3`, `CLAUDE_ESCALATION_DAY_CEILING 20`, safety-bound; comment: "raising a cap needs the user's instruction") | code inspection + live load | The 10 is a **config value**. **25 is refused**: a profile with `max_calls_per_day` 25 (or 26) fails `ConfigurationError: configuration did not pass validation`; 20 and 10 load. Setting 25 needs a **PM code change**: `CLAUDE_ESCALATION_DAY_CEILING 20 -> 25` at `claude_settings.py:38`, plus the over-ceiling probe `(2, 21)` at `tests/unit/test_claude_escalation.py:285`. Not applied. The temp profile kept 10 |
| Does the day budget gate these calls? | `claude_call_ledger.py:337,344,349` (count only `purpose='escalation'`); live ledger rows are `purpose 'evaluation'` | code inspection + live ledger | These calls are `evaluation` purpose: they count against the lifetime planner budget (cap 60), not the escalation day budget. Planner 15 -> 18 of 60. Rolling-24 h Haiku calls on this host: 5 + 3 = 8, within 10 and 25 (evidence-file basis; the H200 host's share is not visible: assumption) |
| Do thinking tokens count toward `max_tokens` for `claude-haiku-5-5` with adaptive thinking? | anthropic SDK 1.12.1 (`CLAUDE_SDK_VERSION`), `.venv/Lib/site-packages/anthropic/types/message_create_params.py:187-191` (thinking "counts towards your `max_tokens` limit"); `claude_client.py:601,612-621` sends `max_tokens = max_output_tokens` and `thinking {type adaptive, display omitted}` | SDK source docstring | Documented for thinking in general; the docstring names neither adaptive mode nor Haiku and I did not read the Anthropic platform docs (the Claude Docs connector is for user documents): **adaptive-mode accounting is an assumption**. Consistent with the evidence: earlier cut-offs were exactly 4096 output tokens. The receipt (`input_tokens`, `output_tokens`, `stop_reason`, ...) does **not** split thinking from reply tokens |
| Smallest accepted `max_output_tokens` above 4096 | `claude_settings.py:240` (`ge=1`, no upper bound); `claude_capabilities.py:137` (<= snapshot `max_output_tokens 128000`, `configs/providers/claude-capabilities-20261008.json:20`); `claude_client.py:643` (prompt + output <= `max_input_tokens 1000000`); `claude_settings.py:303` (thinking-budget rule applies only to `enabled`) | code + config inspection, live load | Any integer 4097..128000 validates. 8192 chosen (preferred; loads; all 3 finished; observed maximum 5540). Smaller values were not tested |

### Ledger

| | planner succeeded | verification api_error | Evidence files | Haiku calls in rolling 24 h (evidence-file basis) |
|---|---|---|---|---|
| Before | 15 (cap 60) | 3 | 18 | 5 |
| After | 18 (cap 60) | 3 | 21 | 8 |

### Config diff: not written (gate not met)

Per the brief no escalation diff is produced at 3 of 5. Enabling per-request Haiku planner escalation now would leave 2 of 5 prompts untrusted after the single call. Blockers, ranked:

| Rank | Blocker | Share |
|---|---|---|
| 1 | Reply defects with no repair path: a non-verbatim joined excerpt (e2e-022) and bare relation excerpts with ambiguous/unbound bindings (e2e-027) | 2 of 5 |
| 2 | Code ceiling `CLAUDE_ESCALATION_DAY_CEILING 20` refuses the user's 25 (PM change above) | config blocker, independent of the gate |
| 3 | Output budget 4096 | resolved by 8192: 3 of 3 finished |

For the PM: (a) a Claude REPAIR attempt is untested on these two replies (`claude_requirement_provider.py:56-66` offers REPAIR when `repair_attempts >= 1`); a `repair_attempts 1` rerun of e2e-022/027 costs up to 4 calls (2 prompts x normal + repair), or 2 if only the repair path is replayed, which needs the stored replies; (b) when a diff is eventually written, `claude.max_output_tokens 4096 -> 8192` touches every profile that carries the Claude block (`configs/evaluation/r3-gen-8gb*.yaml`, `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/claude-vlm.example.yaml`) and any golden digest that binds the Claude profile; the affected digests and tests were not enumerated (`not_run`).

### Audit and not_run

- Configuration audit: no runtime change; no tracked file touched except this appended section. The temp profile used existing keys and was deleted. Retained script literals are `test-only` (case IDs, call cap 3, profile name).
- `not_run`: a Claude REPAIR attempt; a thinking-disabled run; any budget below 8192; the other 55 prompts; variance; the production FALLBACK escalation call (needs the Qwen primary and the GPU); pytest, mutants, Ruff/mypy (no tracked code changed); the Anthropic platform-docs check of adaptive-thinking accounting.
- Cleanup: `.tmp/haikuv13b/` and the temp profile deleted; scripts archived in the evidence directory. No process left running, no GPU, no git write.

### Handoff

- **Current status:** the 3 truncated prompts reran at 8192: all finished; 1 trusted (e2e-001), 2 untrusted by reply defects. Overall 3 of 5 trusted; escalation gate not met; no diff written. The user's day cap of 25 is refused by the code ceiling 20.
- **What was already done:** 3 live calls through the production Claude-primary path, replay through `resolve_planner_payload` and `is_trusted_generation_ledger`, ledger accounting, budget and bound research.
- **What the next agent must do:** on the PM's decision, either (a) test repair on e2e-022/027 (`repair_attempts 1`), or (b) tighten the planner prompt for contiguous verbatim excerpts and two-endpoint relation bindings, then re-measure; raise `CLAUDE_ESCALATION_DAY_CEILING` to 25 with its tests; only then write the escalation diff with `max_output_tokens 8192`.
- **What must not be repeated:** e2e-001 at 8192 (stored); the 4096-budget calls; e2e-006/033 (trusted earlier); the V11 measurements.
