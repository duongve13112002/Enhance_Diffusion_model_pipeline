> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-PLANNER-DIAG (done; live Claude Haiku diagnostic, not a qualification)

Agent `sonnet-haikuplan` (AI Engineer, Sonnet 5.5, effort high), branch `r3-batch-20261011`. Requirements: R-206, R-236, R-244. User decision 261 (option A). No git writes, no `.secrets/` access, no GPU, no other model, no Gemini. Evidence: `runs/r3-planner-diag/20261011T082149Z/` (`results.json`, `repair-probe.json`, `offline-replay.json`; synthetic prompts only, no credential material, grep-checked).

## 1. Answer

**Haiku is not blocked by the atomic-excerpt rule that stopped the 2B model, yet it still produces no trusted ledger on the first reply (0 of 5). The planner contract has two defects of its own, so this is a contract/template problem and not only a model limit.**

- Atomic rule: Haiku split all 5 prompts into 10-16 short excerpts. Every excerpt is atomic (<= 4 units); `segment_not_atomic` never occurred. The 2B model failed this rule on 4 of 5.
- What rejects Haiku instead (replayed offline through the production `resolve_planner_payload`, section 4):
  - `binding_inference_conflict` (blocking, `requirement_ledger.py:735-754`) on 4 of 5.
  - `words_uncovered` (advisory, `requirement_ledger.py:774-778`) on 5 of 5. It keeps `coverage_verdict` at `needs_review`, so the ledger is untrusted (`is_trusted_generation_ledger`).
- With the production REPAIR prompt (probe, section 5) the blocking conflicts vanish in 5 of 5 and e2e-001 becomes clean (would be trusted). Four of 5 still carry `words_uncovered`.

## 2. Research evidence

| Source | Class | Finding |
|---|---|---|
| `requirement_runtime.requirement_audit_runtime_from_settings` (296-336) | code inspection | `claude.roles.planner_primary` makes `ClaudeRequirementPlannerProvider` the primary of `RequirementPlannerService`; composition is inert (no GPU/Qwen start) |
| `claude_requirement_provider.py:61-64`, `requirement_planner.py:660-663` | code inspection | A Claude primary gets exactly one NORMAL call; no repair and no escalation (escalation needs a Qwen primary, i.e. the GPU). The brief's "1 call + repair path" does not exist in production |
| `requirement_planner.py:1007-1039` (`_PLANNER_SYSTEM_TEXT`), `render_requirement_planner_prompt` | code inspection | Prompt is provider-neutral; the Claude call used the same system text, schema and `max_atomic_excerpt_units=4` as the 2B first call (planner prompt revision `REQUIREMENT_LEDGER_V11`) |
| `requirement_ledger.py:639-782`, `prompt_segments.py:362-450` | code inspection | Rules quoted in sections 4 and 6 |
| `claude_client.py:865-891` | code inspection | Usage tokens come from the API receipt; no price is reported, so cost is not computed |
| `runs/claude-provider/call-ledger.sqlite3` (read-only) | live | planner calls 0 before, 10 after (cap 60); the shared evaluation ledger was used so the budget stays honest |

## 3. Commands

Profile: git-ignored copy of profile E with `policy.allow_cloud`, `claude.enabled`, `claude.roles.planner_primary.enabled` set true (deviation: the loader reads only `configs/`, so the copy lived at `configs/evaluation/zz-haikuplan-diag.local.yaml` and is deleted; no tracked file changed).

```
PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src .venv/Scripts/python.exe .tmp/haikuplan/haiku_planner_diag.py [--live --max-calls 5] --out runs/r3-planner-diag/<stamp>
PYTHONPATH=... python .tmp/haikuplan/replay.py <results.json> <offline-replay.json>      # offline, no network
PYTHONPATH=... python .tmp/haikuplan/repair_probe.py --results <results.json> --out <repair-probe.json> --max-calls 5
```

The scripts assert the `image_correction` import origin. A dry run (zero calls) came first. The harness wraps `provider.complete` only to record the raw reply; production code is untouched.

## 4. Per case, first (production) call: `plan_generation_prompt`, 1 call each

All: `claude-haiku-5-5` (response identity verified, `stop_reason=end_turn`), adaptive thinking, `unmatched_excerpt_count=0`.

| Case | Outcome | Ledger | Req. / atomic | Validation codes | Reply sha256 | Tokens in/out |
|---|---|---|---|---|---|---|
| e2e-001 | `SUCCEEDED` | complete, **needs_review** | 14 / all atomic | `words_uncovered` "a a a" (non-blocking) | `c92719c5...` | 2520/2384 |
| e2e-006 | `INCOMPLETE_COVERAGE` | needs_review, 0 req. | 10 sent / atomic | 2x `binding_inference_conflict`; `words_uncovered` "resting on a containing" | `1be802cc...` | 2480/2416 |
| e2e-022 | `INCOMPLETE_COVERAGE` | needs_review, 0 req. | 14 sent / atomic | 2x `binding_inference_conflict`; `words_uncovered` "on a with" | `953cb63b...` | 2531/3824 |
| e2e-027 | `INCOMPLETE_COVERAGE` | needs_review, 0 req. | 16 sent / atomic | 2x `binding_inference_conflict`; `words_uncovered` "with a in" | `bf4d10f5...` | 2522/2577 |
| e2e-033 | `INCOMPLETE_COVERAGE` | needs_review, 0 req. | 10 sent / atomic | 2x `binding_inference_conflict`; `words_uncovered` "performing a slam dunk of an" | `244c68c0...` | 2497/2856 |

2B for comparison (`tasks/R3_PLANNER_DIAG_TASK.md` section 2): e2e-001/006/022/033 `segment_not_atomic` on both calls (whole-prompt excerpt, identical reply digests); e2e-027 passed only on repair with 3 pieces.

Requirement lists (kind, excerpt, `depends_on`) are stored in `results.json` (`cases[].raw_replies[0].content`, `cases[].requirements`). Excerpt shapes that triggered the blocking rule (relation excerpt holds one entity, `depends_on` names two):

| Case | Relation excerpt (`depends_on` entities) | Entities inside the span |
|---|---|---|
| e2e-006 | "resting on a dining table" ([bowl, table]); "containing exactly three green apples" ([table, apples]) | table; apples |
| e2e-022 | "on a paved path" ([bench, path]); "under maple trees" ([path, trees]) | path; trees |
| e2e-027 | "with a hanging timber signboard" ([building, signboard]); "in legible carved capital letters" ([word, letters]) | signboard; letters |
| e2e-033 | "into the rim" ([player, rim]); "rim of an indoor court hoop" ([rim, hoop]) | rim; rim, hoop, court |

e2e-001 passed this rule only because its relations ("beside it", "beneath") contain no entity word, so the check is skipped.

## 5. Non-production repair probe (5 extra live calls, one per case)

Not a production path: the production REPAIR prompt (previous reply + resolver issues) sent through the production `ClaudeStageClient`.

| Case | Blocking issues after repair | Remaining | Bound | Tokens in/out | Reply sha256 |
|---|---|---|---|---|---|
| e2e-001 | none | none (trusted-equivalent) | 14 | 3546/2756 | `51e43496...` |
| e2e-006 | none | `words_uncovered` "resting on a containing" | 10 | 3274/2399 | `d900074e...` |
| e2e-022 | none | `words_uncovered` "on a" | 14 | 3601/3210 | `23bece06...` |
| e2e-027 | none | `words_uncovered` "a in" | 16 | 3611/2586 | `4b18f277...` |
| e2e-033 | none | `words_uncovered` "performing a slam dunk of an" | 10 | 3295/3309 | `a7233fe4...` |

Repair fixed the conflict by widening the relation span to both entities ("bowl resting on a dining table", "rim of an indoor court hoop") or, in e2e-027, by dropping the building binding (`with a hanging timber signboard` -> [signboard] only, i.e. less information).

## 6. Classification

- **Not a pure model limit.** Haiku clears the rule the 2B model failed. The 2B limit (whole-prompt excerpt) is real and separate.
- **Contract/template defect 1: binding rule not in the prompt.** The rule "`depends_on` must equal the entities whose span lies inside the excerpt" (`requirement_ledger.py:747`) is absent from `_PLANNER_SYSTEM_TEXT`. Its one illustration ("car next to a tree" -> [0,2]) happens to span both entities. A relation excerpt that begins at the preposition ("on a paved path") cannot satisfy the rule while naming the subject outside the span, and Haiku did exactly this on 4 of 5 prompts.
- **Contract/template defect 2: coverage rule contradicts the prompt.** The prompt allows a longer relation/event/global excerpt but also demands every word be inside a *short* excerpt or `non_visual`. The resolver only counts excerpts of <= 4 units as coverage (`requirement_ledger.py:700-701`, `765`). Long excerpts therefore leave their own words "uncovered" (e2e-006, 033 after repair).
- **Contract/template defect 3: repeated words.** `locate_excerpt` always returns the first occurrence (`prompt_segments.py:362-380`), and `non_visual` has no occurrence index, so a second "a", "with", "on" or "in" can only be covered by merging it into another short excerpt. Haiku listed "a" four times in e2e-001 and "a a a" stayed uncovered.
- Model-side residual: with the same feedback Haiku fixed the blocking issue every time; so the first-reply binding error is partly a Haiku compliance gap against a rule the prompt never states.
- Production consequence: with Claude as primary there is no repair, so these 5 prompts would end untrusted (`ledger_untrusted`) at Haiku quality. A decision-236 escalation (FALLBACK after a failed local attempt) does not repair either; it is one call.

## 7. Possible fixes (for the PM; nothing implemented, no decision taken)

1. State the binding-span rule and a relation example with both entities in the span in `_PLANNER_SYSTEM_TEXT`.
2. Make the resolver count a long relation/event/global excerpt as coverage for its words, or drop the "short excerpt" sentence from the prompt.
3. Give `non_visual` / excerpts an occurrence index, or treat repeated function words as covered when any occurrence of the same word is listed.
4. Allow one repair attempt for a Claude primary (blocking issues cleared in 5 of 5 here).
Each changes the planner prompt/contract revision (`REQUIREMENT_LEDGER_V11`) and needs the usual configuration impact and tests; the 2B model's behaviour with the revised prompt is untested.

## 8. Calls and cost

- Calls: 5 production-path + 5 probe = 10 (cap 15; at most 2 per case; no retry; no unexpected error).
- Tokens: 12,550 in / 14,057 out (first calls); 17,327 in / 14,260 out (probe); total 29,877 in / 28,317 out.
- Cost: not reported by the API and not computed.
- Shared ledger: planner 10 of 60 used.

## 9. Audit and not_run

- Configuration audit: no runtime change; no new setting. The temp profile only enabled existing keys (`policy.allow_cloud`, `claude.enabled`, `claude.roles.planner_primary.enabled`) and was deleted. Literals in the scripts are `test-only` (case IDs, profile name, call caps).
- `not_run`: any GPU/2B re-run; multi-call stability (one sample per prompt, no variance estimate); the other 55 registered prompts; Haiku with a revised prompt; pytest, mutants and Ruff/mypy (no tracked code changed).
- Cleanup: `configs/evaluation/zz-haikuplan-diag.local.yaml` and `.tmp/haikuplan/dry` deleted. Kept: `.tmp/haikuplan/{haiku_planner_diag,repair_probe,replay}.py` (small). No process running; no port, GPU or git write. Unrelated worktree changes (`tools/agent-workflow/TASK_WFTOOLS3.md`, `data/`) are not mine.

## 10. Handoff

- **Current status:** diagnostic complete; classification: contract/template defects plus a Haiku binding-compliance gap; 2B atomic failure confirmed as model-side.
- **What was already done:** 5 first-call plans plus 5 repair probes with Haiku, offline replay of every reply, evidence under `runs/r3-planner-diag/20261011T082149Z/`.
- **What the next agent must do:** the PM picks among section 7. If the prompt is revised, rerun the 2B and Haiku checks (this script, `--live`) against the new revision, and add the Haiku replies saved here as regression fixtures for `resolve_planner_payload`.
- **What must not be repeated:** the 5+5 calls on this revision (replay `results.json` offline instead); do not read the first-call results as a 2B-vs-Haiku quality ranking (n=1 per prompt); do not add a profile copy under `configs/` without deleting it.
