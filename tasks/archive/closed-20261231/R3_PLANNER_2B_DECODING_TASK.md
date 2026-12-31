> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-2B-DECODING (done; GPU live, config-only experiment, nothing applied)

Agent `sonnet-2b-decoding` (Sonnet 5.5, effort high), branch `r3-batch-20261011`, head `95d86e01`. Requirements: R-206, R-244, R-009. Decisions 293 (2), 280, 185/186/191. Managed Qwen3.5-2B only (no image model), loopback, no paid call, no download, no `.secrets/`, no git write, no tracked file edited. Evidence: `runs/r3-planner-diag/20261012T160608Z-2b-decoding/` (137 KB). Configuration impact: none (no runtime edit; four ignored profile copies `configs/evaluation/zz-2bdec-*.local.yaml`).

## 1. Result in five lines

1. **No decoding variant gives a trusted ledger: 0 of 6 prompts in all four variants** (the bar was 3 of the prompts), so no config diff is proposed and nothing is applied.
2. Thinking on (V1) does not help (6 of 6 `segment_not_atomic`, 20 s per prompt, 3x slower), and the cap 768 (V2) only truncates (e2e-041 got no reply at all).
3. Repetition penalty 1.1 (V3) and temperature 0.3 with seed 1234 (V4) change the reply: they remove the e2e-027 and e2e-041 runaway and give a `succeeded` attempt with a `complete` ledger on 2 and 3 of 6 prompts, but every such ledger stays `coverage needs_review` (`words_uncovered`, plus invented excerpts `excerpt_not_found`).
4. Cause class stays **model capability**: the 2B cannot cut a long sentence into at most 4-word excerpts that cover every word; sampling only moves which rule it breaks. The coverage rules are correct fail-closed and were not touched.
5. Teardown clean: the 86 recorded child PIDs are gone, ports 8080/8092/8093/8101 free, board 0 MiB (baseline), peak 73 C (never above 85 C), 4 harness runs plus one rerun.

## 2. Research evidence

| Question | Source | Class | Finding |
|---|---|---|---|
| Which fields can a planner stage override? | `src/image_correction/config.py:780-798` (`VisionStageOverrides`), `1099-1127` (`request_parameters`, `planner` slot) | code inspection | `thinking`, `thinking_budget_tokens`, `max_output_tokens`, `sampling_temperature/top_p/top_k/min_p/presence_penalty/frequency_penalty/repetition_penalty/seed/stop`; an override replaces the base value for the whole planner stage (normal AND repair) |
| Does llama.cpp b10883 honour them? | `src/image_correction/vlm_runtime.py:182-255, 315-330` (adapter `llama_cpp`: `max_tokens`, `repeat_penalty`, `reasoning_budget_tokens`, `chat_template_kwargs.enable_thinking`, `seed`); `docs/note/N030-openai-compatible-runtime-protocols.md:38,52,58,199-201` (pin b10883 revision `91f6a6cf`; per-request thinking works under `--reasoning off`, live probe 2026-09-26) | code inspection + documented | Wire fields per variant printed from `request_fields()` before the run (section 3) |
| Was thinking really on in V1? | `runs/vlm-evidence/gen-dece2e*/requirement_*.json` `reasoning.present true`, 3.6-5.5 KB of reasoning per call | GPU live | Yes, in 12 of 12 calls |
| Default baseline | `tasks/R3_LEDGER_DIAG_TASK.md` sections 3-4 (arms E and C, same prompts, temperature 0, no seed) | GPU live (earlier) | 0 of 5 trusted; 8 of 8 non-truncated repair pairs byte-identical; e2e-027 runaway to 4096 tokens; e2e-041 no ledger-bearing reply in arm B (`planner_identity_missing`) |
| Method | `tasks/R3_PLANNER_DIAG_TASK.md` section 2; harness `dec_live.py` here (same production path `plan_generation_prompt` over `requirement_audit_runtime_from_settings`, `allow_cloud False`, spy on the provider) | GPU live | 1 planner sequence (normal + at most one repair) per prompt; prompts from `runs/r3-gpu-armb-arms/b-20261012-223943/plan.json` |

## 3. Variants (profile E + `vision.stage_overrides.planner`; all else unchanged: temperature 0, top_p 0.95, top_k 40, min_p 0.05, 4096 tokens)

| Variant | Override | Effective wire change (from `request_fields`) |
|---|---|---|
| V1 think | `thinking true`, `thinking_budget_tokens 1024` | `enable_thinking true`, `reasoning_budget_tokens 1024` |
| V2 cap768 | `max_output_tokens 768` | `max_tokens 768` |
| V3 reppen | `sampling_repetition_penalty 1.1` | `repeat_penalty 1.1` (base 1.0) |
| V4 temp | `sampling_temperature 0.3`, `sampling_seed 1234` | `temperature 0.3`, `seed 1234` |

Validated by `load_runtime_settings` on CPU first; `doctor` and `qwen-bootstrap` (no `--download`) returned `status ok`.

## 4. Variant x prompt table

Cell: ledger trusted? / attempts (N normal, R repair, E reevaluation; `inc` incomplete_coverage, `ok` succeeded, `fail` response_failure) / blocking (B) or advisory (A) codes of the last reply / requirement count. Codes come from a CPU replay of the captured replies through the production `resolve_planner_payload` (`replay.json`, atomic limit 4). `sna` = segment_not_atomic, `unc` = segment_uncovered, `wu` = words_uncovered, `enf` = excerpt_not_found.

| Prompt (words) | Default (round 3) | V1 think | V2 cap768 | V3 reppen 1.1 | V4 temp 0.3 seed |
|---|---|---|---|---|---|
| e2e-001 (25) | no; N inc, R inc same digest; sna; 1 | no; N inc, R inc same digest `aba0d34e`; B sna; 1 | no; N inc, R inc same; B sna; 1 | no; N inc, R inc same; B sna; 1 | no; N inc, R inc same; B sna; 1 |
| e2e-006 (14) | no; sna; 5 items | no; N inc, R inc (differ); B sna; 1 | no; N inc, R inc same; B sna; 5 | no; **N ok**; A wu; 4 | no; **N ok**; A enf, wu; 3 |
| e2e-022 (31) | no; sna; 1 | no; N inc, R inc (differ); B sna; 1 | no; N inc, R inc same; B sna; 1 | no; N inc, R inc same; B sna; 1 | no; N inc (unc), R inc (sna); 1 |
| e2e-027 (21) | no; N runaway 4096 tok (`truncated_response`), E inc; unc; 0 | no; N inc, R inc (differ); B sna; 1 | no; N fail (truncated), E inc; B unc; 0 | no; N inc, R inc same; B unc, A enf; 0 | no; **N ok**; A enf, wu; 1 |
| e2e-033 (18) | no; sna; 5 items | no; N inc, R inc (differ); B sna; 1 | no; N inc, R inc same; B sna; 5 | no; N inc, R inc same; B sna; 1 | no; **N ok**; A wu; 5 |
| e2e-041 (35) | no ledger-bearing reply (`planner_identity_missing`, arm B) | no; N inc, R inc (differ); B sna; 1 | no; N fail, E fail (both truncated at 768); 0 | no; **N ok**; A enf, wu; 1 | no; N inc (unc), R inc same; B unc; 0 |
| **Trusted** | 0 / 5 | **0 / 6** | **0 / 6** | **0 / 6** | **0 / 6** |
| `complete` ledger status | 0 | 0 | 0 | 2 | 3 |

Latency and resources (6 prompts each, 1 server start per planner call, board VRAM sampled every 0.5 s):

| Variant | Mean s / prompt (min-max) | Total s | Peak board VRAM | Peak GPU temp |
|---|---|---|---|---|
| V1 think | 19.9 (18.4-21.9) | 119.3 | 2200 MiB | 73 C |
| V2 cap768 | 9.0 (6.2-14.5) | 53.9 | 2200 MiB | 68 C |
| V3 reppen | 5.8 (3.6-7.8) | 35.0 | 2200 MiB | 67 C |
| V4 temp | 5.4 (3.5-7.7) | 32.4 | 2200 MiB | 66 C |
| Default (earlier diag) | 6.6-10.1 | not repeated | not recorded here | n/a |

Per-attempt digests (sha8) and the redacted `planner_evidence` are in `v*.json` (`rows[].attempts`, `rows[].evidence`); raw synthetic replies are in `rows[].calls[].content`.

## 5. Reading

- **Why V3/V4 stop short of trust.** The `ok` replies cover most of the prompt but keep one prompt word uncovered (`wu`) and, in 3 of the 5 of them, add an excerpt that is not in the prompt (for example `a stone table` for a ceramic bowl prompt, `enf`). Both findings come from the same cause: the 2B does not decompose faithfully. The trust predicate (`generation_planning.py:52-66`) needs `complete` AND `coverage TRUSTED`.
- **Real gains, small:** V3 and V4 end the runaway on e2e-027 and e2e-041 (V3 e2e-027 244 bytes, V4 e2e-027 729 bytes against 11,670 bytes at default), and they cut a call from about 10 s to 3.5-4 s when the first reply is accepted. A stop of the runaway matters for the cost of a job, not for its trust.
- **Repair stays useless unless it is sampled differently:** with temperature 0 or a fixed seed the repair reply is byte-identical to the normal reply in 10 of 11 normal+repair pairs of V2, V3 and V4 (the exception is V4 e2e-022, which is still untrusted); under thinking (V1) 5 of 6 repair replies differ (the reasoning sees the feedback) but are still whole-prompt, 0 trusted.
- **Not a bug:** the replay of every captured reply through the production resolver gives the codes in the table; no code points at parsing or binding (only atomic-size, uncovered-segment, invented-excerpt and uncovered-word findings). The replay was not compared cell by cell with the recorded ledger verdicts beyond the trusted flag.

## 6. Proposed config diff

None. No variant reaches 3 prompts with a trusted ledger, so decoding alone cannot fix the 2B planner (this experiment: 4 variants x 6 prompts, 1 sequence each). Nothing was applied to any tracked profile, the golden digests, or any profile E key.

Optional, only if the PM wants the runaway stopped regardless of trust (a cost hardening, not a trust fix): `vision.stage_overrides.planner.sampling_repetition_penalty: 1.1` (key path validated by `VisionStageOverrides`, wire field `repeat_penalty`, N030:52,58). It would change the profile digest and any evidence bound to it (every profile E planner report), and it was measured on 6 prompts with 1 run each. Not recommended as a fix.

## 7. Suggested next steps (not run; PM and user decide)

1. Option 1 of the ledger diagnosis (V13 Haiku, paid) or option 3 (a larger local planner): the remaining routes that can reach trusted ledgers without relaxing a gate.
2. If a repair that can change the 2B reply is wanted, the sampling must differ on repair (code change in the planner request path; `stage_overrides.planner` applies to both attempts). V4 shows the seed/temperature route moves the 2B off the whole-prompt reply, so a repair-only variation is the smallest next probe; it stales planner qualification evidence.

## 8. Teardown and cleanup

- Processes: each variant ran as one harness process; `runtime.close()` ran in `finally` every time. Harness PIDs 24748 (first V1 run, discarded for a harness bug), 25732 (V1), 21340 (V2), 5112 (V3), 1816 (V4). All 86 child PIDs the sampler recorded (llama-server.exe and conhost.exe, one server per planner call) were checked afterwards: none alive. Ports 8080/8092/8093/8101: no listener. Board memory 0 MiB (baseline 0 MiB; `ChatGPT.exe` was not running or touched). Other `python.exe` processes on the host are other workers; none matches `dec_live`.
- Cool-down: before each variant the GPU was at or below 59 C (waited up to 300 s); the 85 C stop was never approached (peak 73 C).
- First V1 run (`v1-think-run0-harness-bug.json`) kept: a harness attribute error (`PlannerAttemptEvidence.attempt`, not `.kind`) lost only the attempts list; replies and digests are identical to the rerun. Not counted.
- `.tmp/2bdec/` (scratch, runner script, TEMP) deleted. Kept: the evidence folder (137 KB) and the four ignored profiles. `runs/vlm-evidence/gen-dece2e*` (55 small records, digests only, no reply text, ignored) left as evidence.

## 9. not_run

- Default-decoding rerun (told not to repeat it); multiple seeds or runs per variant (1 run each, so V3/V4 per-cell results are single samples: seed and temperature effects are not characterised); combinations (for example reppen plus temperature); `top_p`/`top_k`/`min_p`/`presence` variants; thinking budgets other than 1024; a repair-only sampling variation (needs code); Haiku; Hypothesis/pytest (no code changed); Linux.

## Handoff

- **Current status:** done. 4 variants x 6 prompts on the 8 GB GPU, 0 trusted ledgers everywhere; no config diff; nothing applied; teardown confirmed.
- **What was already done:** config-only design from validated `stage_overrides.planner` fields and wire-field check for b10883; live runs; CPU replay with blocking/advisory codes; baseline comparison; teardown and cleanup.
- **What the next agent must do:** the PM chooses the route that can reach trusted ledgers (Haiku V13 diagnostic, larger local planner, repair-only sampling variation); decide whether to record the repetition-penalty runaway observation in a note; update `tasks/STATUS.md`.
- **What must not be repeated:** these four variants on the same 6 prompts; treating decoding settings as the fix for 2B coverage; relaxing `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units` or counting `non_visual`; judging an unverified image as wrong.
