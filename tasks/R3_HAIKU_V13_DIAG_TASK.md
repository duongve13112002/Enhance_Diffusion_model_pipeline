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
