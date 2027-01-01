> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-PLANNER-DIAG: test the planner workflow before blaming the model

Requirements: R-261, R-259, R-206, R-236, R-244. Decision 533 (2026-10-30), user: Haiku 5.5 is a strong large model, so its failure is suspicious; if Haiku fails, Qwen3.8-27B fails too, yet many people make this work; test the workflow first. Worktree `.tmp/worktrees/r3-planner-wf`, branch `r3-planner-wf-20261030`, base `ca6653e8`. Prompt revision under test: `REQUIREMENT_LEDGER_V18` (`requirement_planner.py:85`).

## Brief header (decision 336)

- **Goal:** one evidence report that says, per planner reply and per hand-written correct plan, whether the CURRENT resolver trusts it, and names every workflow defect (rule file:line, input, observed vs expected) before any model is blamed.
- **Done check:** (a) the results table below has a row for every saved reply and every hand plan, each with trusted yes/no, issue codes (blocking/advisory) and a defect class (workflow / prompt / model / none); (b) a list of every rule the resolver enforces that the received prompt does not state or states differently; (c) a probe table P1-P8; (d) the paid-call plan (at most 2) is written, with its outcome `not_run` until the PM gives a go. Scripts and raw outputs live under `.tmp/planner-wf/`.
- **Scope:** Step 1 changes only this task file and files under `.tmp/planner-wf/` (probe scripts, offline outputs). No `src/`, `prompts/`, `contracts/`, `configs/` edit. Fixes are a later task, chosen from this evidence.
- **Run limit:** no GPU, no paid call, no network, no Git write. `ANTHROPIC_BASE_URL` stays unset (variable removed, never set empty). Offline Python only, through the test-slot limiter.
- **Trivial:** no.

## Task brief

- **Task name:** T-PLANNER-DIAG
- **Responsible role:** AI Engineer (diagnosis; read-mostly)
- **Task difficulty and assigned model:** Sonnet 5.5 (`claude-sonnet-5-5`), host Claude Code; no `.claude/agents` definition named in the brief.
- **Reasoning effort and reason:** not set explicitly by the brief; no claim made.
- **Preloaded skills:** none.
- **Current status:** Step 0 approved; Step 1 (offline) done, see "Step 1 results".
- **What was already done:** read the code, contract and prior diagnoses (list under Research evidence); replayed 34 saved replies, ran 31 hand plans and probes P1-P9.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** never touch `.secrets/`; the saved replies are our own synthetic prompts (no credential material); a future Haiku reply is kept locally under `.tmp/planner-wf/haiku/`, never pasted whole into a report.
- **What must not be repeated:** the V11/V13 Haiku calls (10+ calls in `tasks/R3_HAIKU_PLANNER_DIAG_TASK.md`; replay them offline instead); the 2B decoding variants (`tasks/R3_PLANNER_2B_DECODING_TASK.md`); the three contract defects already fixed by V12/V13 (binding-span rule, short-excerpt coverage, repeated words) are re-tested as regressions only.
- **Ignored evidence paths:** `.tmp/planner-wf/evidence-r3-planner-diag/` (copy of the git-ignored `runs/r3-planner-diag/`: 5 result files, about 294 KB), `runs/r3-smoke517-gen/smoke517-gen/gen-vn-02/job.json` (not copied; read only via the smoke task's quotes).

## Step 0 (decision 336)

### 1. Unknowns and failure modes

Facts from code (file:line, read this session), then what is still unknown.

How the pieces work today:

- **Units.** `excerpt_units` (`prompt_segments.py:433-445`) counts runs of `[^\W_]+` (`:57`); a Vietnamese syllable is one unit, CJK wide characters one unit per two. Limit 4 in every committed profile (`configs/evaluation/r3-gen-8gb.example.yaml:1448`). `Một bát phở bò nóng` = 5 units, so the 5-syllable noun phrase must be split; every Vietnamese item of gen-vn-02 can be written in <= 4 units (`hành lá` 2, `thịt tái` 2, `quán vỉa hè` 3, `đặt trên bàn gỗ` 4, `ở quán vỉa hè` 4), so a correct plan exists in principle.
- **Locating.** `locate_excerpt` (`:362-384`) returns the FIRST exact substring (also inside another word), then a case- and separator-insensitive regex. No Unicode normalisation anywhere in the planner path (grep: no `normalize(`/NFC/NFD in `prompts.py`, `requirement_ledger.py`, `requirement_planner.py`, `generation_planning.py`, `planner_wire_schema.py`, `claude_client.py`). Ambiguity (`excerpt_is_ambiguous`, `:394-405`) is checked only for text carriers and binding endpoints (`requirement_ledger.py:1205-1213`); other excerpts silently take the first occurrence.
- **Coverage.** Only excerpts of <= 4 units (and typed segments) cover words (`:1285-1286`, `assess_coverage` `:1927-1949`); `non_visual` is located for an advisory only and covers nothing (`:1394-1397`).
- **Trust.** `is_trusted_generation_ledger` = status COMPLETE and coverage TRUSTED (`generation_planning.py:58-71`). Status is COMPLETE only with >= 1 requirement and no diagnostics (`requirement_ledger.py:2044`); diagnostics come from BLOCKING issues (`:179-191`, `:1865-1875`), and any `binding_*` issue empties the requirement list (`:1886-1888`). Coverage is NEEDS_REVIEW when the longest uncovered run is >= `min_blocking_uncovered_run_units` or the uncovered fraction exceeds `max_uncovered_unit_fraction` (`:1950-1956`); every committed profile has `1` and `0.34` (decision 93), so **one uncovered unit makes the ledger untrusted**. The brief's premise needs a correction: one advisory `words_uncovered` cannot make the ATTEMPT `incomplete_coverage` (`:1459-1461`), but it does make the LEDGER untrusted through this threshold.
- **Repair availability.** Claude primary: one repair only when the profile sets `planner_primary.repair_attempts: 1` (`claude_requirement_provider.py:61-70`, `requirement_planner.py:670-698`); the example profile has `enabled: false`, `repair_attempts: 0` (`r3-gen-8gb.example.yaml:2580-2583`). Escalation (FALLBACK): one call, then a strict repair only if the trigger has `repair_attempts >= 1` (`requirement_planner.py:886-930`, `claude_requirement_provider.py:137-145`); the example profile has `1` (`:2628`). Local chain: 2 attempts, `max_attempts: 4` (`:1456-1460`). The 2B repair repeated the identical reply in smoke 517 (`tasks/R3_SMOKE_517_TASK.md:182`).

Failure modes this task could fall into, and the guard:

| # | Unknown or hazard | Guard |
|---|---|---|
| U1 | All saved replies are English, V11/V13 prompts (5 + 2 + 3 + 3 Haiku, about 12 2B); none is Vietnamese or V18. Replay shows resolver behaviour on old replies, not what Haiku does under V18. | Label replay rows "old prompt revision"; the V18 evidence is the hand plans and the (planned) live calls. |
| U2 | A hand-written plan is my judgment of a "careful planner", not a model output; it can be biased toward what passes. | Write plans before running them, from the prompt text alone; store them as files; add a second, deliberately natural variant for gen-vn-02 (long relation spans, articles/classifiers left alone). |
| U3 | Saved Haiku "14 of 15 trusted" (`docs/note/R3-phase-a0-measurements.md:64`) was never split by language (`tasks/R3_SMOKE_517_TASK.md:188`). | Check the languages of those rows before using the number. |
| U4 | Prompts may be NFD in the real flow (OS or IME), the plan file is NFC or not; not yet checked with `unicodedata.is_normalized`. | P4 below; check every prompt of the set. |
| U5 | The Haiku escalation cause of smoke 517 is unrecorded (predates `bcca94db`); I cannot prove which rule failed there. | Report as `not provable offline`; the live calls (if the PM allows) are the only way. |
| U6 | `planner_only.py` has `--max-calls` and the ledger read but no decision-525 window charge option (grep `window`/`charge`: none). | Ask the PM how the charge is applied (question Q2). |
| U7 | Generation runs also use a merged VLM path (`merged_vlm_contract.py`); smoke 517 used the standalone planner (`merged_vlm.mode: off`). | Scope = standalone planner only; the merged contract is out of scope and stated as such. |

### 2. Questions (ranked)

| # | Question | Proposed answer |
|---|---|---|
| Q1 | If the evidence shows that decision 93 (one uncovered unit makes the ledger untrusted) is the main cause of untrusted Haiku ledgers, may the report describe a graded rule as an OPTION for you to decide? | Yes, describe only (evidence, effect on the fraction/threshold, risk to the "any uncovered content blocks automatic no-op" guarantee); no build, no config change. |
| Q2 | How does the decision-525 window charge apply to `planner_only.py` (no such flag exists)? | PM supplies the profile/overlay and the call count that is charged; until then the 2 calls stay `not_run`. |

No question blocks Step 1.

### 3. Plan

**What exists:** resolver, coverage, trust and repair code (above); saved replies in `.tmp/planner-wf/evidence-r3-planner-diag/`; the 30-prompt generation set (`configs/evaluation/r3-vast-generation-plan.json`, 10 Vietnamese prompts by diacritic count); an offline replay recipe in earlier tasks (`.tmp/.../20261011T082149Z/offline-replay.json`).

**What is missing:** a Vietnamese reply or plan under V18; a rule-by-rule comparison of the received prompt with the resolver; any measurement of NFC/NFD and repeated-word behaviour.

**Steps (Step 1, after approval; all offline):**

1. Probe harness under `.tmp/planner-wf/probe/` (script files, run with `python -B -I`): build `PromptEnvelope` as production does (`plan_generation_prompt` path), call `resolve_planner_payload`, `assess_coverage` (profile values 4 / 1 / 0.34) and `is_trusted_generation_ledger` via the same `build_..._ledger` function the service uses (`requirement_ledger.py:1838-1897`). Assert the `image_correction` import origin.
2. Replay every saved reply (parse `results.json` / `v1-think.json` content fields; skip unparsable ones with a reason). Table A.
3. Print the exact system text and user text the model receives for gen-vn-02 (`render_requirement_planner_prompt`, `requirement_planner.py:1822-1944`) and diff the rule list: Table C. Candidates already seen in code (to verify, not conclusions): fan-out rule for attribute/count/identity is only in the repair feedback (`:1787-1791`); `binding_entity_in_identity` only in feedback (`:1792-1796`) while the text says identity covers "cultural item"; `change_kind_conflict` and `binding_duplicate_conflict` never stated; "first occurrence / substring inside another word" stated only for connecting words (`:1760-1761`); "articles and coordinators join a neighbour" (`:1756-1757`) is English-only wording, no rule for Vietnamese classifiers (`bát`, `con`, `quả`) or particles (`có`, `và`, `ở`, `đặt`); `non_visual` is a required field (`planner_wire_schema.py:144`) that covers nothing.
4. Hand plans (JSON files, written before running): gen-vn-02 first (variant 1 careful, variant 2 natural), then one plan per prompt of the 30-prompt set. Table B.
5. Probes P1-P8, one tracked-style assertion script each, each with a stated expected result:

| Probe | Input | Expected if the workflow is sound |
|---|---|---|
| P1 | gen-vn-02 split to <= 4-unit excerpts, every syllable covered | trusted |
| P2 | gen-vn-02 with `Một bát phở bò nóng` as one 5-unit item | `segment_not_atomic` or advisory only, never silent trust; record which |
| P3 | `phở bò` as identity AND entity (dish name as "cultural item"), plus the entity `phở`/`bò` inside it | state observed (`binding_entity_in_identity` expected by code, prompt does not state it) |
| P4 | gen-vn-02 as NFD prompt with an NFC plan, and NFD plan on NFC prompt; unit count and uncovered runs of the NFD prompt | same result for the same text; observed difference = workflow defect |
| P5 | gen-cnt-02 (`không ... hơn` twice): plan covering the second occurrence; endpoints that match twice | observed; `binding_ambiguous` is blocking |
| P6 | relation spans: `đặt trên bàn gỗ` with targets [bowl, table] vs entity outside the span | superset rule fires only when an entity lies inside the span |
| P7 | one stray uncovered unit (a particle) in an otherwise perfect plan | untrusted by decision 93; quantify how many Table A/B rows are untrusted ONLY because of that |
| P8 | `non_visual` listing the uncovered words | still untrusted (covers nothing); confirm |

6. Repair availability matrix (code-read plus one test double replay, no provider): Claude primary with `repair_attempts` 0 vs 1, local then escalation with trigger `repair_attempts` 0 vs 1, `max_attempts` 4: how many calls a Vietnamese prompt can reach and whether the repair message (`_feedback_text`, `:1780-1819`) names the actual problem. Table D.
7. Write the report into this file; classify each defect: **workflow** (resolver or contract rejects a correct plan), **prompt** (rule enforced but not stated or stated differently), **model** (reply wrong under a clear rule). Trust-rule changes are options for the user only (decision 93).

**Finish line (checkable):** Table A rows = number of parsable saved replies; Table B rows = 30 (+1 natural variant of gen-vn-02); Table C complete from the printed prompt; Table D filled; P1-P8 each have observed vs expected; every defect has file:line, input, observed, expected, class.

**Results tables:** see "Step 1 results" below (filled).

**Test sets for the later fix task (named now, not run):** `tests/unit/test_requirement_planner.py`, `test_planner_contract_v3.py`, `test_requirement_ledger.py`, `test_prompt_segments.py`, `test_planner_binding.py`, `test_planner_binding_invariants.py`, `test_planner_binding_live_fix.py`, `test_planner_chain.py`, `test_planner_attempt_cap.py`, `test_planner_attempt_detail.py`, `test_planner_v7_interactions.py`, `test_planner_wire_schema.py`, `test_planner_schema_diagnostics.py`, `test_claude_escalation.py`, `test_haiku_escalation.py`, `test_generation_planner.py`, `test_merged_vlm_contract.py`, `test_text_binding.py`; `test_evidence_hash_scopes.py`, `test_json_depth.py`; the prompt-revision and evidence-scope digest pins (they move with any prompt change); the configs sweep (`rg -l "configs/" tests`) only if a profile changes; `test_config_key_effect`; the `le`-cap and bound-scope ratchet tests if `src/` changes. The full importer list (about 150 files from `rg -l "requirement_planner|requirement_ledger|prompt_segments|claude_requirement_provider" tests`) is run by the Ubuntu CI, not in the worktree (decision 120 and CLAUDE.md section 13).

**Paid-call plan (at most 2; `not_run`; no call in Step 0 or Step 1 without the PM's go):** through `scripts/r3_a0/planner_only.py --route claude --cases <id> --max-calls <n> ...` (flags: `--profile --project-root --data-root --route --cases --max-calls --concurrency --claude-ledger --gpu-sample-seconds --out`), a git-ignored Claude-primary planner profile under `configs/` deleted afterwards, window charge per Q2, decision 525 (PM split: diagnosis 2).

| Call | Case | Why | Gate |
|---|---|---|---|
| 1 | `gen-vn-02`, Haiku 5.5, V18, primary route | the only direct evidence of what Haiku returns for this prompt; full reply kept at `.tmp/planner-wf/haiku/gen-vn-02-call1.json`, offline-replayed through P-harness | run only if Tables A-C leave the cause open or say a correct plan is trusted |
| 2 | by evidence: (a) the repair of call 1 if call 1 is untrusted and repairs are the question, or (b) the Vietnamese prompt most exposed to the finding (for example gen-cnt-02 for repeated words) | splits "model" from "workflow" | skip if Step 1 already names a resolver or prompt defect that makes a correct plan untrusted (then the model is not the question) |

Both calls count against the window; each reply is hashed, replayed offline once, and not repeated.

## Configuration impact

**None** for the diagnosis: Step 1 reads existing settings (`max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction`, `claude.roles.planner_primary.repair_attempts`, `claude.escalation.triggers.per_request.repair_attempts`, `planner.max_attempts`) and changes no schema, profile, default or runtime literal; scripts live under `.tmp/` and are `test-only`. If the evidence leads to a fix, that task starts with its own Configuration impact (any new planner rule value must be a profile value, CLAUDE.md section 5), and a trust-rule change goes to the user first (decision 93).

## Step 1 results (offline; no paid call, no GPU, no source edit)

Harness: `.tmp/planner-wf/probe/` (`lib.py` builds the production envelope and runs `resolve_planner_credit`, `ledger_from_planner_payload` and `is_trusted_generation_ledger` with 4 / 1 / 0.34; scripts `list_set.py`, `replay_saved.py`, `run_hand.py`, `probes.py`, `probe9.py`, `repair_hold.py`, `repair_hold2.py`, `render_prompt.py`; outputs `table_a.json`, `table_b.json`, `probes.json`). All 30 set prompts are NFC, one segment each.

**Headline.** The workflow does not refuse a careful plan for gen-vn-02 (trusted). It refuses or distrusts the natural plans a model writes, mostly through three resolver behaviours that work at the character level while the model reasons in words: substring/case-insensitive matching of binding endpoints, the all-or-nothing `binding_*` rule, and "one uncovered unit distrusts the ledger" (decision 93) with a `non_visual` field that covers nothing. For gen-vn-02 specifically, `ở` also occurs inside `phở` (P9). The Haiku cause in smoke 517 is still unrecorded, so this ranks causes; it does not prove one.

### Table A: 34 unique saved replies through the CURRENT resolver (old prompt revisions V11/V13, all English)

| Source | Replies | Trusted | Untrusted, advisory only | Untrusted, blocking | Notes |
|---|---|---|---|---|---|
| Haiku V11 (5) + V13 (8) | 13 | 5 | 5 | 3 | V11: 0 of 5 trusted, 4 of them only by `words_uncovered` of function words (`A with a the in`, `resting on a containing`); 1 `binding_inference_conflict` (e2e-033, the resolver rule no longer fires on the 4 others). V13: 5 of 8 trusted. |
| Haiku V13 untrusted (3) | | | | | e2e-022 `and no pedestrians` (coordinator attached to the wrong neighbour: `excerpt_not_found` + `words_uncovered`); e2e-027 twice `binding_ambiguous` + `binding_unbound` on the relation `in` (a substring of other words; stated rule not followed). The repair of e2e-027 was trusted and passes the production repair hold (`repair_hold.py`: 11 obligations, 0 unmet). |
| 2B decoding variants | 21 | 0 | 5 | 16 (`segment_not_atomic` 12, `segment_uncovered` 4) | 7 replies copy the prompt's own illustration (`A tall glass vase`, `no water inside`) as excerpts: `excerpt_not_found`. Model limit, aggravated by English illustrations in the system text. |

Class per row: Haiku advisory-only rows = workflow (decision 93 plus a field, `non_visual`, that covers nothing) and prompt (English-only join rule); Haiku blocking rows = model slip on a stated rule, amplified by workflow (D1); 2B rows = model.

### Table B: 30 hand plans + natural variant of gen-vn-02 (V18 rules; run once, not tuned after the run)

| Result | Cases |
|---|---|
| Trusted (29) | all of gen-obj, attr, cnt, idn, evt, glb, neg, vn (including **gen-vn-02 careful**: 12 items, `Một` as count, `có hành lá`, `và chanh`, `đặt trên bàn gỗ`, `ở quán vỉa hè`) and gen-rel-01, gen-rel-03 |
| Refused (1) | **gen-rel-02** `both` (count) with `depends_on [boy, girl]`: `binding_fan_out` (blocking), ledger emptied. A semantically correct plan; the rule is `requirement_ledger.py:1351-1361`, `_fans_out` `:1965-1968`; the system text never states it (only the repair feedback `requirement_planner.py:1787-1791`). Class: prompt (unstated rule), with a workflow limit: no valid binding for a quantity over two entities except omitting `depends_on`, one subject, or `global` (P6f-h trusted). |
| Untrusted (1) | **gen-vn-02 natural** (entities, attributes, relations `trên bàn gỗ` / `ở quán vỉa hè`; `Một có và đặt` listed in `non_visual`): `words_uncovered` `Một có và đặt` (4 of 20 units), so `coverage_verdict` needs review. Class: workflow (decision 93 plus `non_visual` covering nothing; P8a equals P8b). |

Caveat (U2): I wrote the careful plans after reading the resolver, so 29 of 30 is an upper bound for a model that does not know the rules; the natural variant and P5/P9 show the other side.

### Probes

| Probe | Observed | Class |
|---|---|---|
| P1 careful gen-vn-02 | trusted | none |
| P2a one 5-unit entity `Một bát phở bò nóng` | `words_uncovered` (advisory), untrusted: a long item covers nothing (stated in the prompt) | model if unsplit |
| P2b `nóng` dropped | `words_uncovered` `nóng`, untrusted | decision 93 |
| P3a identity `phở bò` + same-span entity + bigger entity | trusted | none |
| P3b/c identity with an entity inside (`phở` in `phở bò`; `bát` in `bát phở bò`) | `binding_entity_in_identity` + `binding_inference_conflict` (blocking). Dish names are "cultural item" identities by the system text, so a careful planner may do this; the rule is only in the repair feedback (`:1792-1796`) | prompt |
| P4 NFD (units: NFC prompt 20, NFD prompt 31; `hành` 2, `quán` 2, `vỉa` 2, `nóng` 2) | NFD prompt + NFD plan: untrusted, `đặt trên bàn gỗ` becomes 7 units so it covers nothing (`words_uncovered` `đa t tre n o qua n vi a he`); with limit 8 trusted. NFD prompt + NFC plan (what a model emits) and NFC prompt + NFD plan: every excerpt `excerpt_not_found`, `segment_uncovered`, ledger emptied | workflow (latent: the set is NFC) |
| P5a/b `không nhiều hơn không ít hơn` split at `hơn` | with deps `binding_ambiguous` + `binding_unbound` (blocking); without deps the second `hơn` stays uncovered | workflow (first occurrence only) |
| P5c `một` count while the prompt also has `Một` | `binding_ambiguous` (case-insensitive match), ledger emptied; P5d `một vũng` trusted | workflow + prompt (rule names only "connecting word") |
| P5e entity `nước` (twice in the prompt); P5f relation `in` inside `raincoat` | `binding_ambiguous` + `binding_unbound` | workflow + model |
| P6a deps omit an entity inside the span | `binding_inference_conflict` (correct refusal) | none |
| P6b relation over `trên bàn gỗ` with only `[table]` | trusted | none |
| P6c/d count or attribute with 2 subjects | `binding_fan_out` | prompt (unstated) |
| P7a stray `và` | untrusted; P7b `min_run 2` trusted; **P7c the content word `chanh` dropped with `min_run 2`: also trusted** | decision 93 / option |
| P8a/b `non_visual` filled vs empty | identical verdict: `non_visual` has no effect on trust | workflow |
| P9 gen-vn-02: `ở` occurs 2 times (inside `phở`) | relation `ở` with deps: `binding_ambiguous` + `binding_unbound`; without deps: `ở` of `phở` is "covered", the real `ở` is uncovered; `có` alone is fine | workflow (substring match) |
| Repair hold (synthetic, `repair_hold2.py`) | a correct repair that fixes a conflict by moving a span (`trên bàn gỗ` to `đặt trên bàn gỗ`) is trusted alone but the hold finds the first-reply relation unmet, so production demotes it to `planner_repair_dropped_requirement` (needs review). Fixing the deps at the same span passes | workflow by design (R-246), prompt gap |

### Table C: rules the resolver enforces vs the prompt the model receives (V18, gen-vn-02: system 3423 chars, user 2602 chars, `render_prompt.py`)

| # | Enforced rule (file:line) | In the prompt? |
|---|---|---|
| C1 | Excerpt binds to the first exact SUBSTRING (inside other words), then case/separator-insensitive; any binding endpoint (an item with `depends_on`, and every target) that matches twice is `binding_ambiguous` (`prompt_segments.py:362-405`, `requirement_ledger.py:1205-1213`) | Narrow: "If a connecting word recurs elsewhere or inside another word, extend it" (`requirement_planner.py:1760-1761`). Not for counts, entities, attributes; not case-insensitive (`Một`/`một`) |
| C2 | Any `binding_*` issue empties the whole requirement list (`requirement_ledger.py:1886-1888`) | No |
| C3 | Count/attribute/identity may list only the entities in its excerpt, or exactly one (`:1351-1361`) | No (repair feedback only) |
| C4 | An entity inside an identity excerpt is refused (`:1370-1393`) | No (repair feedback only); the text invites identity for a "cultural item" |
| C5 | Duplicate span+kind with different change kinds/edit flags, or contradictory bindings (`:1254-1269`, `:1314-1323`) | No |
| C6 | Units = alphanumeric runs; a hyphenated word is 2, an NFD syllable up to 2-3, CJK 2 chars per unit (`prompt_segments.py:433-445`) | "words" |
| C7 | No Unicode normalisation; excerpt must equal prompt text code point for code point | "exact text copied" only |
| C8 | Any uncovered unit distrusts the ledger (profile `min_blocking_uncovered_run_units: 1`, decision 93); `non_visual` covers nothing, yet is a required wire field (`planner_wire_schema.py:144`) | Covered: "longer excerpts and non_visual cover nothing". Consequence not stated; join rule is English ("articles and coordinators"), no word for Vietnamese classifiers and particles |
| C9 | A repair must keep every non-entity first-reply item at its exact span (`requirement_planner.py:1376-1457`, `1489-1531`) | No: `_PLANNER_REPAIR_TEXT` (`:1771-1777`) says "complete corrected reply" only |
| C10 | Repair feedback text | `binding_ambiguous`/`binding_unbound`/`binding_duplicate_conflict` give only a fixed detail, no excerpt or item index; `change_kind_conflict` falls through to the `words_uncovered` text (`:1815-1819`), a wrong message (`render_prompt.py` output) |
| C11 | Illustrations are English only (`PLANNER_ILLUSTRATIONS`, `:1679-1707`) | 7 of 21 2B replies copy them |

### Table D: repair availability (code read; example profile `r3-gen-8gb.example.yaml`)

| Route | Calls for one untrusted Vietnamese prompt | Source |
|---|---|---|
| Claude primary | 1; a repair only with `planner_primary.enabled` and `repair_attempts: 1` (example: disabled, 0) | `claude_requirement_provider.py:61-70`, `requirement_planner.py:670-698,791-816` |
| Local 2B then escalation (smoke 517 shape) | 2 local (normal + retry/repair) then 1 Haiku FALLBACK, then 1 strict repair if `triggers.per_request.repair_attempts >= 1` (example 1); job cap 3; attempt cap 4. A refused or unreadable repair leaves the first escalated ledger | `requirement_planner.py:827-943` |
| What the repair is told | binding refusals without the excerpt (C10); `words_uncovered` with the words and "attaching a connecting word" (actionable); never "keep other spans" (C9) | `:1780-1819` |

### Defects, ranked (impact on a correct or natural plan; minimal fix)

| # | Class | Defect | Minimal fix (nothing built) |
|---|---|---|---|
| 1 | workflow | Substring and case-insensitive ambiguity on binding endpoints, plus all-or-nothing (C1, C2): one short connector (`ở` in `phở`, `in` in `raincoat`, `một`/`Một`, `hơn`) empties a ledger whose other items are right (Table A 3 of 13 Haiku; P5, P9) | Match an excerpt only on word boundaries for non-wide scripts (removes the "inside another word" class), and bind a repeated excerpt to the next unclaimed occurrence in reply order (fixes `hơn`, `a`, `một`). Optional: a single-item binding refusal drops that item's explicit deps with an advisory instead of emptying the ledger (design change of a fail-closed rule: PM/user) |
| 2 | workflow + user decision | Decision 93 with a vestigial `non_visual`: function words, particles, classifiers that no item should carry distrust the ledger (4 of 5 V11 Haiku replies, gen-vn-02 natural, P8) | Option for the user (Q1), see below |
| 3 | prompt | Unstated rules C3, C4, C5, C9 and a narrow C1; English-only join rule C8; English-only illustrations | Add 3 short sentences (counts over several entities omit `depends_on`; no entity inside an identity excerpt; keep every other item's span unchanged in a repair; any word that recurs or sits inside another word, any case, is extended) and one Vietnamese illustration; changes the prompt revision and digest pins |
| 4 | workflow (bug) | `change_kind_conflict` feedback is the `words_uncovered` text; binding feedback names no excerpt (C10) | Add branches that use `PlannerIssue.item` and the excerpt (the item index exists, `requirement_ledger.py:938`) |
| 5 | workflow (latent) | NFD vs NFC (P4): 31 vs 20 units; a model's NFC excerpts never match an NFD prompt | Normalise the prompt to NFC when the envelope is built, or count and match on the NFC form with an offset map. Changes the authoritative-prompt hash: PM/user |
| 6 | workflow by design | Repair hold refuses a correct span-moving repair (synthetic) | Keep; tell the model (item 3) |
| 7 | model | Haiku V13 slips (coordinator on the wrong neighbour, unextended `in`): 3 of 8; the one repair tested succeeded. 2B: whole-prompt excerpts and copied illustrations (0 of 21 trusted) | none; local 2B stays a model limit |

### Option for the user (Q1; decision 93 stays; nothing built)

- **Option A, declared non-visual words count toward coverage** when each `non_visual` excerpt is at most N units, they total at most F of the prompt, and none lies inside a count, attribute, identity or negative item. gen-vn-02 natural (`Một có và đặt` declared, 4 of 20 = 0.20): accepted. A plan that silently omits `chanh`: still refused. Risk: `Một` is a count, so the planner could declare a visual word non-visual and lose "one bowl"; the "not inside a count item" test cannot see a missing count.
- **Option B, raise `min_blocking_uncovered_run_units` to 2:** accepts a lone `và` (P7b) and also a lone dropped content word `chanh` (P7c); the profile fraction 0.34 does not stop it. **Not recommended.**
- **Option C, keep 93 and fix only defects 1, 3, 4:** removes the `ở`/`phở` class and the unstated rules, leaves function words to the prompt (the careful plan is trusted, so this is feasible, at a cost in awkward items such as the entity `và chanh`).

### Q2 answer: what `planner_only.py` needs to charge the decision-525 window

`planner_only.py --route claude` runs the Claude PRIMARY planner profile and only READS call counts before and after each case from `--claude-ledger` (`planner_only.py:58-69,249,279-296`); `--max-calls` stops a case that could exceed the cap. It does not apply an arm or decision key. To charge the window the PM must supply: (1) a git-ignored profile with `policy.allow_cloud`, `claude.enabled`, `claude.roles.planner_primary.enabled` and `repair_attempts`; (2) a dedicated ledger file (`--claude-ledger`, `claude.ledger.path`) with `claude.ledger.max_successful_calls` and `role_limits.planner` equal to the allowance (a changed budget is refused later); (3) the ruling on which counter the call falls under: primary-role calls are `evaluation` rows against the lifetime and role limits, while the smoke 517 window used `purpose='escalation'` rows (`R3_SMOKE_517_TASK.md:241`), so a primary-route run does not touch the decision-525 escalation counters unless the PM points both at the same ledger; a repair counts as a call. Not verified in code this step (no read of `claude_call_ledger.py`).

### Paid calls, re-planned from the evidence (<= 2; `not_run`)

The offline evidence says a careful plan is trusted and a natural plan is not, so the open question is only what Haiku writes for gen-vn-02 under V18. One run, cap 2: `planner_only.py --route claude --cases gen-vn-02 --max-calls 2` with `planner_primary.repair_attempts: 1`. Call 1 is the first reply; call 2 happens only if call 1 is untrusted (the primary repair is due only then, `requirement_planner.py:670-698`), so the cost is 1 call when Haiku already passes. Keep the full replies in `.tmp/planner-wf/haiku/`, replay them offline with `lib.evaluate` and classify each issue with Table C. If call 1 is trusted and the PM wants a second sample, spend the remaining call on `gen-cnt-02` (repeated `không`/`hơn`, the case most exposed to defect 1). Skip both if the PM would rather ship defects 1, 3, 4 first and measure after. Needs Q2 answered.

## Completion report

- **Work completed:** Tables A-D, probes P1-P9 plus the repair-hold probes, the ranked defect list, Q1 option text, Q2 charge notes, the paid-call re-plan.
- **Result and evidence:** see "Step 1 results"; machine-readable outputs `.tmp/planner-wf/probe/{table_a,table_b,probes}.json`.
- **Important changes and reasons:** none to tracked files except this task file.
- **Problems, risks and remaining work:** the Haiku cause in smoke 517 stays unproven (record predates `bcca94db`); all saved replies are English and from V11/V13; the careful plans are an upper bound (U2); no Vietnamese V18 reply from any model exists yet; the repair-hold finding is synthetic; `claude_call_ledger.py` was not read for Q2.
- **Commands:** `D:/.../.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <venv python> -B -I .tmp/planner-wf/probe/<script>.py` for `list_set`, `replay_saved`, `run_hand`, `probes`, `render_prompt`, `repair_hold`, `repair_hold2`, `probe9`; `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1`, `ANTHROPIC_BASE_URL` unset. `replay_saved` ended with 53 rows, 34 unique.
- **not_run:** pytest, mutants, Ruff and mypy (no tracked code changed); any paid call; any 2B or GPU run; the merged-VLM contract (U7); the other 56 registered prompts outside the generation set.
- **Cleanup:** no process started; probe scripts and JSON outputs (small) kept under `.tmp/planner-wf/probe/`; `rendered_user.json` and `rendered_system.txt` are generated prompt text of a synthetic prompt (no credential).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How are units counted for Vietnamese? | `prompt_segments.py:57,433-445` | raw | one unit per space-separated alphanumeric run; CJK 2 chars per unit | source-verified |
| How is an excerpt located, and what is ambiguous? | `prompt_segments.py:362-405`, `requirement_ledger.py:1199-1240` | raw | first exact substring, then separator/case-insensitive; ambiguity only checked for carriers and binding endpoints; no normalisation | source-verified |
| What makes a ledger trusted? | `generation_planning.py:58-71`, `requirement_ledger.py:1865-1888,1900-1956,2044-2054` | raw | COMPLETE status plus TRUSTED coverage; threshold 1 means one uncovered unit distrusts | source-verified |
| Which issues block? | `requirement_ledger.py:176-191` | raw | 9 blocking codes; `words_uncovered`, `excerpt_not_found`, `segment_invalid`, `text_unbound` advisory | source-verified |
| When does a repair run? | `requirement_planner.py:670-698,886-930`, `claude_requirement_provider.py:61-70,137-145`, example profile `:2580-2583,2628` | raw | primary: profile-gated (example 0); escalation: after an untrusted reply if trigger repair is 1 (example 1) | source-verified |
| What does the model receive? | `requirement_planner.py:1724-1777,1822-1944`, `claude_schema.py:12-28` | raw | system text V18 plus JSON user text; Claude schema drops `pattern`, so the character-class guard exists only for grammar-constrained local decoding | source-verified (rendering for gen-vn-02 not yet printed) |
| Decision 93 | `tasks/archive/STATUS_THROUGH_R2.md:1006` | raw | user-approved threshold 1; punctuation and structure do not count | documented |
| Prior contract defects and their status | `tasks/R3_HAIKU_PLANNER_DIAG_TASK.md`, `tasks/R3_PLANNER_CONTRACT_TASK.md`, `prompts/vlm/requirement-planner.md:23-25` | summary | three defects found at V11, changed at V12/V13, V18 adds the text carrier | documented |
| Smoke 517 | `tasks/R3_SMOKE_517_TASK.md:180-188` | summary | 2B: `segment_not_atomic` x2, identical repair reply; Haiku cause not recorded | documented |

### Configuration audit

Not applicable to Step 1 (no operational value changed; see Configuration impact). Literals in `.tmp/planner-wf/` scripts: `test-only`.

## Handoff

- **Current status:** Step 1 done (offline); stopped for the PM. No paid call, no source edit.
- **What was already done:** Tables A-D, P1-P9, repair-hold probes, ranked defects, options, paid-call re-plan.
- **What the next agent must do:** the PM decides Q2 (window charge) and which defects to fix (suggested: 1, 3, 4; 2 and 5 go to the user); then a fix task with its own Configuration impact, tests from the Step 0 list and a prompt-revision/digest-pin update; then the optional Haiku run.
- **What must not be repeated:** the offline replay and probes (rerun only after a code change); the earlier Haiku calls.
