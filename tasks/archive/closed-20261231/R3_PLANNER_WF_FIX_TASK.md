> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLANNER-WF-FIX (decision 533): planner workflow and prompt defects 1, 3, 4

Copied from [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md). Diagnosis: [R3_PLANNER_WORKFLOW_DIAG_TASK.md](R3_PLANNER_WORKFLOW_DIAG_TASK.md) (Tables A-D, probes P1-P9, defects ranked). Requirements: R-261, R-259, R-206, R-236, R-244, R-246. Worktree `.tmp/worktrees/r3-planner-wf`, branch `r3-planner-wf-20261030`, base `7a5f52eb`. Prompt revision before: `REQUIREMENT_LEDGER_V18`.

## Brief header (decision 336)

- **Goal:** a correct or natural planner reply is no longer refused or distrusted for the three causes the diagnosis proved, and a wrong plan is never trusted because of the fix: (1) word-boundary matching plus order-based binding of repeated excerpts, (3) the enforced rules stated in the prompt (new revision), (4) the repair feedback names the real problem.
- **Done check:** (a) the diagnosis harness re-run on the fixed code (`.tmp/planner-wf/after/`) shows the before/after for Tables A and B and probes P5 and P9 with the expected changes listed in Plan step 8, and no row changes that is not listed; (b) the new tests pass; the named existing suites pass, run once; (c) three-way proofs for every moved pin (old value, new value, why); (d) the Configuration audit is filled; (e) Ruff and mypy are clean on the changed files; (f) the headroom test shows the V19 prompt fits every committed profile that carries one.
- **Scope:** `src/image_correction/prompt_segments.py`, `requirement_ledger.py`, `requirement_planner.py`; `reviewed_ledger.py` only if its tests show a need; prompt doc `prompts/vlm/requirement-planner.md`, `contracts/REQUIREMENT_PLANNER.md`, `prompts/README.md`, `contracts/README.md`, `prompts/vlm/merged-vlm.md` (V18 mention), `implementation-notes.md`; tests. Not in scope: decision 93 (defect 2, option only), NFD (defect 5), repair hold (defect 6), the `binding_*` empties-the-ledger rule, any profile unless Q1 forces it. PM-owned files stay untouched.
- **Run limit:** no GPU, no network, no paid call, no Git write; `ANTHROPIC_BASE_URL` unset (checked: not set). Offline CPU only, through the test-slot limiter, `-n` at most 2. Worktrees do not run the full suite (CLAUDE.md section 13).
- **Trivial:** no.

## Step 0 (decision 336; before any edit)

### 1. Unknowns and failure modes

Verified in code (file:line at base `7a5f52eb`):

- Matching: `locate_excerpt` (`prompt_segments.py:362`) takes the first exact substring, else a case-insensitive, separator-tolerant regex; `excerpt_is_ambiguous` (`:394`) and `excerpt_occurrences` (`:408`) use the same eligibility. None checks word edges. Units are `[^\W_]+` runs (`:57`, `:433`).
- Ambiguity matters only for binding endpoints and text carriers (`requirement_ledger.py:1205-1213`); any other repeated excerpt silently takes its first occurrence.

**Callers (the research question).** Direct calls exist only here (grep over `src`, `tests`, `scripts`):

| Caller | Use | Changes behaviour? |
|---|---|---|
| `requirement_ledger._locate` (`:1438`) for reply items and `non_visual` | first occurrence | yes: in-word matches vanish, repeated excerpts bind in reply order |
| `requirement_ledger.py:1205` (`excerpt_is_ambiguous`) | binding endpoints, carriers | yes for endpoints; carriers: see U2 |
| `requirement_ledger.py:1221` and `_carrier_places` `:1632` (`excerpt_occurrences`) | text carriers | no (U2: carriers keep the substring rule) |
| `reviewed_ledger.py:1117` | verbatim check of a reviewed proposal | stricter only: an excerpt that sits inside a word now gives `ledger_excerpt_not_exact` (fail-closed) |
| generation adapter, reference retrieval, edit planner, `text_carriers.py`, `text_expectations.py` | none of the four functions; they read `BoundRequirement` spans and `PlannerReplyTrace.item_spans` | only through the spans: same spans for a unique word-bounded excerpt, a different span only where the old first-occurrence or in-word binding was wrong. I have not traced every consumer of spans; the pre-mortem and the tests below must |

**Pins and evidence scopes that move.** Prompt digest `RenderedPlannerPrompt.sha256` = hash(revision, system text, user text) (`requirement_planner.py:1933`), so every planner request digest moves with V19 (computed, not stored literals); the repair user text moves too once feedback names item and excerpt. Literal revision asserts: `test_clarification_contract.py:226`, `test_planner_contract_v3.py:155`, `test_planner_v7_interactions.py:271`, `test_requirement_planner.py:946`; text mentions: `removal_flag_probe_v1.json` purpose, `prompts/README.md:20`, `prompts/vlm/merged-vlm.md:7`, `contracts/README.md:37`, `contracts/REQUIREMENT_PLANNER.md:3`, `implementation-notes.md:4004`. Implementation hashes list `prompt_segments.py`, `requirement_ledger.py`, `requirement_planner.py` in `flux2_private_http.py:413`, `gemini_reference_smoke.py:414`, `images_edit_served_evidence.py:435`, `qwen21_qualification.py:528`: computed from bytes, so earlier qualification evidence of those four routes no longer matches the new code (PM must know). `test_evidence_hash_scopes.py` compares import closures; I add no module, so the sets stay. `MERGED_VLM_TEMPLATE_SHA256` hashes only the fixed heads (`merged_vlm_contract.py:166`; `test_merged_vlm_escalation_repair.py:58`), so it must NOT move; the rendered merged prompt does (planner rules are spliced in per render, `:481-541`). Wire stays `requirement-planner-wire-v7` (schema bytes unchanged).

**Hazards.**

| # | Hazard | Guard |
|---|---|---|
| U1 | **Prompt size.** Headroom is 307 bytes per profile (`prompts/vlm/requirement-planner.md`, V18 paragraph); `test_configured_planner_token_budget_upper_bound` fails past it. Five rule sentences plus a Vietnamese illustration (2-3 bytes per diacritic letter) will exceed it | Q1; measure before writing; C9 goes in `_PLANNER_REPAIR_TEXT`, which the normal call never sends |
| U2 | Text carriers (signs, quoted text) are exact-text evidence (R-262, decisions 514, 515, 524). Word-boundary matching could unbind a carrier written inside a longer token | Carriers keep the current substring rule (`word_bounded=False` for carrier roles); Q3 |
| U3 | **Order risk.** Binding a repeated excerpt to the next unclaimed occurrence in reply order is trusted even when the model listed the occurrences out of prompt order; dependents then bind to the wrong `hơn` | Q2; the prompt states "repeated words in prompt order"; a documented limit test; no new issue code |
| U4 | Same excerpt, two kinds (bare name = identity plus entity, same excerpt, by design) must share one occurrence, not claim two | Claim per kind: the i-th item of each kind with that excerpt takes the i-th occurrence; test |
| U5 | One item, two occurrences, binding endpoint (`k < n`): which one is unknown | Stays `binding_ambiguous` (blocking, today's behaviour). Only `k == n` binds in order; `1 < k < n` stays ambiguous; `k > n` keeps the duplicate merge |
| U6 | Unicode: `\w` excludes combining marks, so NFD syllables split inside the boundary test; `_` is a separator; `Đ/đ`, Turkish `İ`, hyphen, apostrophe, punctuation-attached words (`hơn,`) | Boundary = neighbour not in `[^\W_]` (same class as units, so match and unit rules agree); NFD stays defect 5 (out of scope), tests show the fix does not make it worse |
| U7 | Wide scripts (CJK) have no word separator: a boundary test would refuse every excerpt | Skip the boundary when the excerpt edge or its neighbour is a wide character (`east_asian_width` W/F), the same test `excerpt_units` uses; no per-language lists (S27) |
| U8 | Case: exact-case occurrences are preferred today only for the first hit; the ambiguity regex is case-insensitive, so `một` vs `Một` is ambiguous even when the exact case is unique | Decided from code: exact-case word-bounded occurrences first; the case-insensitive set is used only when there is no exact-case one. Unique exact-case occurrence = not ambiguous |
| U9 | The new Vietnamese illustration is replayed as a reply and must be trusted by the new resolver; it must not be a prompt of any registered set (decision 392) | `test_planner_binding_invariants.py` already replays illustrations and checks separation (`:153-198`); extend it to every registered set file under `configs/evaluation/` and `tests/fixtures/planner_*_wp13.json` |
| U10 | Repair feedback needs the excerpt, which the issue does not carry (`detail` is a fixed string stored in attempt detail) | Read it from `previous_content` (already in the repair payload) by `PlannerIssue.item`; on a parse failure, keep today's text. Stored ledgers and attempt detail unchanged |
| U11 | Hooks or CI reading the files: doc budgets (`doc_budgets.json`) cover only the PM files; `tools/.../doc` hook not affected. CI Ubuntu runs the 173 importer files; I run only the named sets | Name the sets; report `not_run` for the rest |

### 2. Questions (ranked, truly the user's)

| # | Question | Proposed answer |
|---|---|---|
| Q1 | The five rules plus the Vietnamese illustration do not fit the 307-byte headroom. Keep `context_size` (a deployment choice) and pay in prompt content? | Yes: condense the existing wording, move C9 to the repair text, and replace English illustration B (the `SOUP` carrier case; the carrier rule stays in the system text) with the Vietnamese one. If it still does not fit, I stop and ask before touching any profile |
| Q2 | Accept that a repeated excerpt binds by reply order, so an out-of-order reply binds the wrong occurrence without an issue? | Yes, with the prompt rule "list repeated words in prompt order" and no new issue code; the stricter alternative (a blocking `binding_order` check) would refuse the natural plans this task wants to accept |
| Q3 | Text carriers keep the old substring matching; only non-carrier items get word boundaries? | Yes: carrier evidence (R-262) is not in the diagnosis' defects and a mid-token sign text is rare; changing it needs its own evidence |

None blocks the tests-first steps (1-2).

### 3. Plan

**Exists:** matching, ambiguity, occurrence helpers, resolver, feedback text, illustrations as data, the diagnosis harness `.tmp/planner-wf/probe/` with "before" outputs `table_a.json`, `table_b.json`, `probes.json`. **Missing:** boundary-aware matching, claim logic, the three rule sentences' tests, item-aware feedback, the V19 prompt, the after-run.

Steps (after approval; high risk, so a pre-mortem and two reviewers, below):

1. **Pre-mortem (decision 130)** by a fresh other-family agent before code; my catalogue to seed it: Unicode and spelling (NFD, `Đ`, Turkish case, hyphen, apostrophe, trailing punctuation), negation and quantity (`không ... hơn ... không ... hơn`, `một`/`Một`), identity and binding (entity plus identity on one span, out-of-order items, endpoint with `k < n`), concurrency (none: pure functions), protocol (wire pattern, merged splice), failures (empty or over-long excerpt, segment edges). Invariant, stated fail-closed: **an item binds only to an occurrence whose text equals its excerpt (exact case, or case-insensitive only if no exact one exists) and whose non-wide edges lie on word boundaries; a skipped or ambiguous binding endpoint is refused, never guessed.**
2. **Tests first (attempt 1).** `tests/unit/test_prompt_segments.py` (matching), `test_requirement_ledger.py` or `test_planner_binding_live_fix.py` (claim logic, probes P5/P9 as tests), `test_requirement_planner.py` (feedback, prompt), `test_planner_binding_invariants.py` (illustration replay and separation). Named regression tests: `ở`/`phở`, `in`/`raincoat`, `hơn` twice with deps (trusted), `một`/`Một` (trusted), single `hơn` endpoint (still `binding_ambiguous`), `1 < k < n` (ambiguous), entity+identity on one span (one occurrence), CJK (current rule), mid-word carrier (unchanged), **P7c: the plan that drops `chanh` stays untrusted with the committed 4 / 1 / 0.34 profile values**, a dropped word whose text also occurs inside a covered word stays uncovered, any `binding_*` still empties the ledger, `reviewed_ledger` refuses an in-word excerpt.
3. **Hypothesis property tests (decision 130),** default `ci` profile derandomized; I hunt with `--hypothesis-profile=explore`: (P1) located span text equals the excerpt exactly, or equals it case-insensitively only when no exact-case occurrence exists; (P2) non-wide edges sit on word boundaries; (P3) occurrences are sorted, inside the segment, and `locate_excerpt` equals the first occurrence; (P4) `k` identical items with `k <= n` get `k` distinct increasing occurrences, and for any permutation of the reply the spans are the same multiset; (P5) differential: when every excerpt occurs exactly once word-bounded, old and new resolvers give identical bound items and issues (no regression on unique plans); (P6) coverage never grows by relocation: `uncovered_alnum_spans` of the same span set is unchanged. Generators: prompts of distinct and repeated tokens in Latin, Vietnamese (NFC), mixed with CJK.
4. **`prompt_segments.py`:** one private occurrence finder with `word_bounded` (default for `locate_excerpt`, `excerpt_is_ambiguous`, `excerpt_occurrences` stays today's behaviour for carriers via an explicit flag); boundary rule per U6, U7; case rule per U8. No per-language data.
5. **`requirement_ledger.py`:** non-carrier items call the bounded finder; a pre-pass in reply order assigns occurrences per (segment, excerpt, kind) as in U4/U5; carriers unchanged; `non_visual` located with the bounded rule (advisory only).
6. **`requirement_planner.py` feedback (defect 4):** a `change_kind_conflict` branch (same span and kind named twice with different change kinds or edit flags: use one value); `binding_ambiguous`, `binding_unbound`, `binding_duplicate_conflict`, `binding_inference_conflict`, `binding_fan_out` name `item` and the excerpt from `previous_content`; update the `PlannerIssue.item` comment ("never rendered" becomes rendered in repair feedback only).
7. **Prompt V19 (defect 3):** `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V19"`; sentences for C1 (a word that recurs or sits inside another word is extended or listed in prompt order), C3 (a count, attribute or identity lists only the entities in its excerpt or one), C4 (no entity inside an identity or quoted text), C5 (one span, one kind, one change kind), C9 (repair text: keep every other item's span and kind unchanged); the join rule generalised language-neutrally ("articles, coordinators, particles, classifiers join a neighbouring excerpt"); one Vietnamese illustration (not a registered prompt; replayed as a trusted reply by the existing illustration test); bytes measured against the 14 profiles before commit (Q1); keep `Use contract_version 3. ` and the final sentence byte-exact (merged splice). Update the V18 literal asserts and the docs once, at acceptance.
8. **After-run and finish line:** re-run `list_set`, `replay_saved`, `run_hand`, `probes`, `probe9` into `.tmp/planner-wf/after/` and diff against the "before" JSON. Expected changes, nothing else: P9 (`ở`) trusted; P5a/b (`hơn` twice, with two items) trusted; P5c (`một`/`Một`) trusted; P5f (`in`/`raincoat`) trusted; Table A: Haiku V13 e2e-027 no longer `binding_ambiguous`; **unchanged by design:** P5e with a single `nước` item (still `binding_ambiguous`), P7a/P7c, P8, gen-vn-02 natural (untrusted, decision 93), gen-rel-02 (`binding_fan_out`: a prompt-rule fix, not a resolver change; the harness replays the old plan, so it stays refused), the 2B rows, P4 NFD, the repair-hold probe. Any other change is a finding to explain before handoff.
9. **Checks, once on frozen bytes:** the named sets below (via the limiter), Ruff format/check and mypy on changed files, 3-10 targeted mutants on changed lines (scratch copy), a diff review, then the report. The PM runs the Ubuntu CI.

**Test sets to run (named):** `test_requirement_planner.py`, `test_planner_contract_v3.py`; every test importing `requirement_planner`, `requirement_ledger`, `prompt_segments`, `planner_wire_schema` or `claude_requirement_provider` that the change can reach: `test_prompt_segments.py`, `test_requirement_ledger.py`, `test_planner_binding.py`, `test_planner_binding_invariants.py`, `test_planner_binding_live_fix.py`, `test_planner_chain.py`, `test_planner_attempt_cap.py`, `test_planner_attempt_detail.py`, `test_planner_attempt_detail_merged.py`, `test_planner_v7_interactions.py`, `test_planner_wire_schema.py`, `test_planner_schema_diagnostics.py`, `test_planner_obs_text_paths.py`, `test_text_binding.py`, `test_text_carriers.py`, `test_text_e2d_review.py`, `test_text_expectations.py`, `test_clarification_contract.py`, `test_claude_roles.py`, `test_claude_fix_round.py`, `test_claude_escalation.py`, `test_haiku_escalation.py`, `test_qwen_requirement_provider.py`, `test_gemini_requirement_provider.py`, `test_gemini_flash_lite_planner.py`, `test_merged_vlm_contract.py`, `test_merged_vlm_escalation_repair.py`, `test_merged_vlm_equivalence.py`, `test_generation_planner.py`, `test_reviewed_authorizations.py`, `test_reviewed_authorization_bindings.py`; `test_evidence_hash_scopes.py`, `test_json_depth.py`; digest pins: the four revision asserts above, `removal_flag_probe_v1.json` readers, `BASE_TEMPLATE_SHA256`; `test_le_cap_ratchet.py`, `test_le_cap_scan.py`, `test_bound_scope_ratchet.py`, `test_bound_scope_ties.py` (src changes); the configs sweep (`rg -l "configs/" tests`) and `test_config_key_effect.py` only if a profile changes (Q1). The other of the 173 importer files go to CI (`not_run` here, stated).

**High risk: yes** (evidence binding; decision 130): pre-mortem by a fresh other-family agent before code; two fresh reviewers by decision 377 (Gemini first, Sonnet if Gemini is out), single-pass, then delta re-review.

### 4. Step 0 update after the Gemini pre-mortem and the PM rulings (attempt 1 go; supersedes U2, U4-U7, Q1-Q3 and plan steps 4, 5, 8 above)

Written when attempt 1 started; the code was built after this text was decided, but the file edit was made mid-build (the PM asked for it first; stated here, not hidden).

**Fail-closed invariant (allowlist).** An item binds only to a place whose text is the excerpt (exact spelling when any whole-word place has it, else a case- and separator-insensitive match) and whose edges cut no word of a separated script. A binding endpoint binds only a unique place, else `binding_ambiguous` (the ledger is emptied, as before). An item no binding names takes its place by reply order from one pool; a surplus item is `binding_ambiguous`; every case not named here is a refusal, never a pick. A script the neutral rule cannot judge keeps exactly its old matching. Coverage, decision 93 and the empties-the-ledger rule are untouched.

**The neutral rule (P0).** A cut is "inside a word" only when both sides are cased letters or decimal digits (Unicode general categories Lu, Ll, Lt, Nd) or a combining mark follows such a base. Everything else (Thai, Lao, Khmer, Myanmar, CJK, Hangul, Arabic, Hebrew, Devanagari) is undecidable and is accepted as before. No East Asian width test, no script blocks, no per-language list (S27). Tests: every slice of a text in each of nine such scripts locates exactly as the old code did (`test_a_script_the_rule_cannot_judge_keeps_its_old_matching`); mixed Latin+Thai and Latin+CJK judged on the Latin side only. Limit, to tell the user: spaced uncased scripts (Arabic, Hebrew, Hindi, Korean) get no whole-word protection.

| Finding | Disposition and how it is recorded |
|---|---|
| P0 unspaced scripts, marks, apostrophes | East Asian width exemption dropped for the category rule above. Combining marks stay with their base (NFD `phở` cannot be cut to `phơ`). Apostrophe, hyphen, soft hyphen, ZWNJ are separators like in `excerpt_units`; the pre-mortem wanted `don`/`t` refused, but `cat` for `cat's` is a natural excerpt and refusing it would be stricter than today, so not adopted (test `WHOLE_WORD_CASES`) |
| P1 plan step 8 contradicts Q2 | Fixed by the PM ruling: order binding only for non-endpoints; P5a stays `binding_ambiguous` (`test_p5a_...`), P5b (no `depends_on`) becomes trusted (`test_p5b_...`); P5c (`Một`/`một`) is unique by exact case and trusted |
| P1 claim per kind | Replaced by one global pool per set of places across kinds (`_repeated_places`); entity+identity on two places take one each (`test_two_kinds_on_a_repeated_name_...`) |
| P1 `k > n` | Surplus item is `binding_ambiguous` with item index (`test_more_items_than_places_is_refused_not_guessed`); one place with several kinds unchanged (`test_k_greater_than_n_for_different_kinds_on_a_unique_place_binds_both`) |
| P2 carrier vs `text_expectations` | Chosen: carriers use the same whole-word places as everything else (U2 reversed). For separated scripts the rule equals `on_unit_boundary`, so the ledger binds a carrier where the text check accepts it and `OPEN` in `REOPENED` is never a carrier place. Carriers keep the broader case-insensitive set (`prefer_exact=False`) and `_carrier_places`, so exact-text evidence is not weakened (R-262 tests green; `test_pre_mortem_6` second half now ends `planner_unavailable` because the in-word carrier is unbound and counted) |
| P2 headroom | 15 committed profiles carry vision and a planner (the doc's 14 missed `external-sam3.example.yaml`); the V19 system text is 3705 bytes (V18 3423), headroom 25 bytes on all 15 (3713 and 17 before decision 534); test names every profile (`test_the_v19_prompt_fits_the_slot_of_every_committed_profile`); no `context_size`/`max_output_tokens` change (Q1) |
| P3 `previous_content` parsing | One guarded parse per render (`_previous_excerpts`: `loads_bounded` at the stored depth limit; any failure leaves the index alone); tests with garbage, `[`x200000, wrong shapes |
| Section 4 callers | `reviewed_ledger` refusal tested (`test_reviewed_excerpts_are_verbatim` gains an in-word case); generation/edit/reference consumers read spans only (grep shows no direct matcher call); the repeated-word edit case is covered by the ledger tests, no edit-planner test added (not_run: needs the edit service doubles) |
| Section 5 evidence | merged splice anchors byte-exact (test); `MERGED_VLM_TEMPLATE_SHA256` test unchanged and green; repair user text moves (no test pins its digest; checked by the full importer run) |

**Correction, decision 534 (user: users write in many languages, not only Vietnamese; supersedes the Vietnamese illustration of Q1/U9 above).** The prompt stays language-neutral: the join rule names articles, coordinators, particles, classifiers and case markers; the repeat rule says "a whole word in any script". The English chalkboard example is replaced by a Chinese one (an unspaced script with a classifier), so the worked examples are an English and Chinese pair, neither a registered set prompt (test scans `configs/evaluation/*.json`, `tests/fixtures/*.json`, `tasks/*.md`). Headroom grows from 17 to 25 bytes on the 15 profiles. Re-runs: Tables A and B and the probes unchanged in code; new probe P10 (`.tmp/planner-wf/probe/probe10.py`, before/after in `before|after/probe10.*`) adds Chinese, Japanese, Thai, Russian and Spanish plans.

Plan changes: step 4 (`prompt_segments`) uses the category rule and `prefer_exact`; step 5 uses `_repeated_places` (non-endpoint, non-carrier items); step 8 expectations: P9 trusted; P5a unchanged (`binding_ambiguous`); P5b trusted; P5c trusted; P5d trusted; P5e unchanged (`nước` x2 endpoint); P5f trusted; P7a/P7c/P8/gen-vn-02 natural/gen-rel-02/2B rows/P4 unchanged; Table A e2e-027 changes only where `in` sat inside another word.

## Task brief

- **Task name:** T-PLANNER-WF-FIX
- **Responsible role:** AI Engineer (planner workflow; evidence binding)
- **Task difficulty and assigned model:** high; Sonnet 5.5 (`claude-sonnet-5-5`), host Claude Code; no `.claude/agents` definition named in the brief.
- **Reasoning effort and reason:** not set explicitly by the brief; no claim made.
- **Preloaded skills:** config-audit (before the first source edit and at handoff).
- **Current status:** Step 0 written; stopped for the PM. No source edit.
- **What was already done:** the diagnosis (offline), this research, this plan.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** never touch `.secrets/`; prompts used are synthetic; no provider call.
- **What must not be repeated:** the diagnosis tables (only the after-run); the V11/V13 Haiku calls; the 2B decoding variants.
- **Ignored evidence paths:** `.tmp/planner-wf/probe/` and `.tmp/planner-wf/evidence-r3-planner-diag/` (git-ignored; the before/after depends on them). The after-run is written to `.tmp/planner-wf/after/`.

### Research required before code

Answered above for the code questions (callers, pins, scopes, headroom). Still to record before the first edit, as rows in `Research evidence`: Python `re` semantics for `\w`/`\W` and `IGNORECASE` on the installed interpreter (combining marks, `Đ`, `İ`), `unicodedata.east_asian_width` for W/F, and Hypothesis strategy behaviour for text (installed version). No external model or API is involved.

### Configuration impact

**No new setting.** The word-boundary rule, the wide-script exemption and the claim order are parser rules (`protocol-bound`, same class as the unit rule at `prompt_segments.py:433`); the prompt sentences and the illustration are the prompt contract (`protocol-bound`). `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction` and every attempt, repair and call setting stay profile values, untouched; no new constant caps a user choice (no `le=`). If Q1 forces a profile change, this section is redone first and the configs sweep and `test_config_key_effect.py` run.

## Steps

1. `prompt_segments.py`: category-based whole-word places, `prefer_exact`, mark-aware edges; callers pass `prefer_exact=False` for carriers. Existing suites updated for the intended behaviour change.
2. `requirement_ledger.py`: `_repeated_places` pool (non-endpoint, non-carrier), surplus item `binding_ambiguous`; `PlannerIssue.item` comment.
3. `requirement_planner.py`: item/excerpt feedback for the six codes, guarded `_previous_excerpts`; prompt V19 (3705 bytes, headroom 25 on 15 profiles), English and Chinese illustrations (decision 534), repair sentence.
4. Tests: `tests/unit/test_planner_wf_fix.py` (105 cases: catalogue, scripts, claim order, feedback, prompt, 15-profile headroom, Hypothesis properties); old tests changed: `test_prompt_segments`, `test_planner_binding`, `test_planner_contract_v3` (UNI-02/05, revision, CAT_CHAIR), `test_planner_binding_invariants`, `test_requirement_planner`, `test_clarification_contract`, `test_planner_v7_interactions`, `test_text_expectations`.
5. Docs (once): contract section "Word-edge matching and repeated words", V19 paragraph in prompt guidance, V18 mentions in `prompts/README.md`, `contracts/README.md`, `prompts/vlm/merged-vlm.md`, `implementation-notes.md` entry.
6. Checks: importer run, `explore` Hypothesis run, Ruff, mypy, after-run, mutants: results in the Completion report.

## Completion report

- **Work completed:** attempt 1 of defects 1, 3, 4 (decision 533); defects 2, 5, 6 and decision 93 untouched. Not committed (the PM commits).
- **Result and evidence:**
  - Importer run (every test file that imports a changed module, 192 files, `-n 2`, log `.tmp/planner-wf-fix/all2.log`): 17971 passed, 6 skipped, 4 failed. The four are fixed (below) and re-run: `test_generation_number_sense` passes; `test_json_depth`, `test_planner_attempt_detail`, `test_reviewed_ledger_attempt4`, `test_reviewed_ledger_simulation`, `test_planner_wf_fix` pass together (620 passed). The full suite was not run in the worktree (workflow rule 111; the Ubuntu CI of the push is canonical).
  - `ruff format --check src tests`: "1448 files already formatted"; `ruff check src tests`: "All checks passed!"; mypy clean on the three changed `src` files (run once earlier, not repeated after the test-only edits).
  - Hypothesis: `ci` profile inside the runs above; one `explore` run passed.
  - After-run `.tmp/planner-wf/after/` against `before/`: Table A 2 of 53 rows change (both the Haiku e2e-027 `in` reply, now trusted); Table B 0 of 31 change; probes P5b, P5c, P5f and P9a-c change as intended; P7c (`chanh` dropped) stays refused; everything else identical (`diff_after.py`).
  - Follow-up, decision 534 (same attempt): the Vietnamese illustration is replaced by a Chinese one and the rules name case markers and "any script". Re-run of the 70 test files that touch the planner prompt or the changed modules (`.tmp/planner-wf-fix/subset.txt`, `-n 2`): 8044 passed in 22m52s; `ruff format --check src tests`: "1448 files already formatted"; `ruff check`: "All checks passed!"; mypy on `requirement_planner.py`: "Success: no issues found in 1 source file". The earlier full importer run is not repeated (rule 111); mutants M1-M11 not re-run (no matching or feedback code changed, only prompt text and data). New probe P10 (offline, hand plans, not Vietnamese or English-only): Chinese, Japanese, Thai and Russian plans with unique endpoints stay trusted before and after; the Chinese repeated endpoint stays `binding_ambiguous` (unspaced script keeps old matching, by design); Russian bare `стул` endpoint inside `стулом` no longer `binding_ambiguous` (whole-word, Cyrillic); Spanish repeated same-case `gato` x2 changes from untrusted to trusted (pool), a repeated bound endpoint stays refused. Files `before|after/probe10.txt|json`; the before-run uses the three base-commit source files in a scratch copy.
  - Mutants (decision 110, 11 on changed lines, scratch copy, focused tests): 11 of 11 killed. M4 first survived (equivalent in outcome), `test_an_endpoint_never_uses_up_the_places_of_the_pool` was added and M4 re-run: killed.
- **Important changes and reasons:**
  - `prompt_segments.py`: language-neutral whole-word places (Lu/Ll/Lt/Nd plus combining marks; other scripts keep old matching); exact case first. `requirement_ledger.py`: reply-order pool for repeated words no binding names; a surplus item or any repeated endpoint is `binding_ambiguous`. `requirement_planner.py`: prompt V19 (rules plus one Vietnamese illustration), `change_kind_conflict` text of its own, item index and excerpt in binding feedback via a guarded read of `previous_content`.
  - Pins moved, each with its three-way proof: revision V18 to V19 (four tests assert the literal), implementation-hash lists of the four routes, the depth inventory row `_previous_excerpts` (`tests/fixtures/r3_depth_inventory.json`, class BOUNDED). `MERGED_VLM_TEMPLATE_SHA256` did not move.
  - Old tests changed for intended behaviour: `test_the_repair_prompt_never_renders_the_item_index` is now `..._renders_the_item_index_and_its_excerpt`; reviewed-ledger case `digit_before_not` uses `logo 2not shown` (an excerpt cut inside `logo2not` is now refused earlier as `ledger_excerpt_not_exact`); in-word case `("a raincoat", "rain")` added to `test_reviewed_excerpts_are_verbatim`.
- **Problems, risks and remaining work:**
  - `not_run`: the edit-planner repeated-word test (no edit-planner route uses the ledger pool); live-model effect of V19 (no GPU, no paid calls); Ubuntu CI; the other registered prompts beyond the separation test; second reviewer rounds (PM dispatches).
  - Prompt headroom is 25 bytes on 15 profiles; the next prompt sentence needs a profile change (Q1 ruling: none now).
  - Mixed-script strings are judged by their Latin side; scripts outside the categories keep old matching, so an in-word cut there is still accepted (P0 ruling).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| How are excerpts located, and what is ambiguous? | `prompt_segments.py:362-445` at `7a5f52eb` | raw | first exact substring, then case/separator-insensitive; no word edges; units `[^\W_]+` | source-verified |
| Which code calls the matching functions? | grep over `src`, `tests`, `scripts`; `requirement_ledger.py:1199-1240,1438,1632`; `reviewed_ledger.py:1117` | raw | callers listed in the table above | source-verified |
| Where are ambiguity and binding refused? | `requirement_ledger.py:1205-1240,1287-1366,1886` | raw | endpoints and carriers only; `binding_*` empties the ledger | source-verified |
| What feedback does a repair get? | `requirement_planner.py:1780-1819,1919-1920` | raw | `change_kind_conflict` falls to the `words_uncovered` text; binding texts carry no item or excerpt; `previous_content` is in the payload | source-verified |
| Which pins move? | `requirement_planner.py:85,1933`; `merged_vlm_contract.py:166`; `flux2_private_http.py:413` and three siblings; tests listed above | raw | digests are computed; revision literals asserted in four tests; merged template hash must not move | source-verified |
| Prompt headroom | `prompts/vlm/requirement-planner.md` V18 paragraph; `test_planner_binding.py:350-385` | raw | 307 bytes per profile; the test covers `dev.yaml` and `linux-h200.yaml` | documented / source-verified |
| `\w`, `IGNORECASE`, `east_asian_width`, general categories | installed Python 3.12.10, `unicodedata` 15.0.0, hypothesis 6.168.3; `.tmp/planner-wf-fix/facts.py` | raw run | Thai, Lao, Khmer, Myanmar, Arabic, Hebrew, Devanagari letters are `Lo`; Thai, Lao, Khmer, Myanmar, Arabic have width `N` (the pre-mortem P0 is right: width W/F cannot exempt them); Vietnamese letters incl. `ơ`, `đ` are `Ll`; digits `Nd`; combining marks `Mn` and `\w` does not match them; `re.IGNORECASE` matches `i` with `İ` (U+0130); apostrophe `Po`, soft hyphen and ZWNJ `Cf`, NBSP `Zs`, emoji `So` | experiment |
| Which pins/profiles carry a planner? | `.tmp/planner-wf-fix/measure.py` over `configs/**/*.yaml` | raw run | 15 profiles carry `vision` (context, slots) and `requirement_planner`; V18 headroom 307, V19 headroom 25 on all (17 before decision 534); system text 3423 to 3705 bytes | experiment |
| Before/after of the diagnosis | `.tmp/planner-wf/before/*.json`, `.tmp/planner-wf/after/*.json`, `.tmp/planner-wf-fix/diff_after.py` | raw | Table A: 2 of 53 rows change (both the Haiku e2e-027 `in` reply, now trusted); Table B: 0 of 31; probes: P5b, P5c, P5f change, P9a-c trusted (probe9), everything else identical | experiment |
| Diagnosis evidence | `tasks/R3_PLANNER_WORKFLOW_DIAG_TASK.md`, `.tmp/planner-wf/probe/*.json` | raw | before-values for the after-run | experiment |

### Configuration audit

No operational value was added or changed: no schema, profile, default or `le` cap moved (Configuration impact). Every rule below is a parser or prompt-contract rule, so none has a profile value; "override" means the existing profile values still drive the behaviour. Every retained literal in the changed path is classified.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Atomic excerpt limit (units per excerpt) | `requirement_planner.max_atomic_excerpt_units` (`RequirementPlannerSettings`, `ge=1`, runtime guard 1..64) | unchanged | all committed profiles (4) | override: `units=` 4 and 8 in `test_planner_contract_v3.py`, `test_prompt_enhancement_modes.py`; refusal: existing `_require_atomic_limit` tests | configurable (unchanged) |
| Uncovered-word thresholds (decision 93) | `requirement_planner.min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction` | unchanged | committed 1 and 0.34 | `test_a_dropped_content_word_stays_uncovered_even_inside_a_covered_word` and the dropped-word property use the committed values; override and refusal tests unchanged in `test_requirement_ledger.py` | configurable (unchanged) |
| Word-edge rule: categories Lu, Ll, Lt, Nd and combining marks (`_SEPARATED_CATEGORIES`) | none (parser rule) | `test_a_place_cuts_no_word_of_a_separated_script`, NFD cases, mutants M1, M2, M6, M11 | n/a | refusal: an in-word excerpt is `excerpt_not_found` / `ledger_excerpt_not_exact` (tests above and `test_reviewed_excerpts_are_verbatim`); override: none possible, the neutral rule has no per-deployment choice | protocol-bound (the same class as `_ALNUM_RUN` and `excerpt_units`; reason: language-neutral word identity, S27) |
| Scripts outside those categories keep old matching | none | `test_a_script_the_rule_cannot_judge_keeps_its_old_matching` (nine scripts, every slice) | n/a | n/a (no value) | protocol-bound |
| Exact spelling wins for items no binding names; carriers keep the broad set (`prefer_exact`); a binding endpoint is unique only in any case (`any_case`, decision 535) | none (argument, not a setting) | `test_case_fallback_...`, `test_exact_case_never_makes_a_repeated_endpoint_unique`, `test_a_binding_endpoint_in_two_cases_is_ambiguous` (9 spellings), mutants M3, M9, N1, N2, N3, N5 | n/a | refusal: two places in any case give `binding_ambiguous` for an endpoint | protocol-bound |
| Reply-order pool for repeated words no binding names | none | `test_p5b_...`, `test_more_items_than_places_...`, property `test_property_repeats_take_the_first_places_in_reply_order`, mutants M4, M5 | n/a | refusal: surplus item and any endpoint give `binding_ambiguous` | protocol-bound |
| Repair feedback texts; item and excerpt in them | none | `test_feedback_names_the_item_and_its_excerpt` (6 codes), `test_an_unreadable_previous_reply_only_drops_the_excerpt` (7 inputs), mutants M7, M10 | n/a | refusal: unreadable previous reply gives the index alone | protocol-bound; the depth bound is `MAX_STORED_JSON_DEPTH`, protocol-bound |
| Prompt text V19 (revision string, rule sentences, repair sentence, English and Chinese examples) | `PLANNER_PROMPT_REVISION`, `_PLANNER_SYSTEM_TEXT`, `_PLANNER_REPAIR_TEXT`, `PLANNER_ILLUSTRATIONS` | `test_the_prompt_states_the_enforced_rules_in_short_sentences`, illustration replay and separation tests | n/a | `{max_units}` stays a profile value (system text rendered at 4 and used in profiles); refusal: the separation test rejects a registered prompt | protocol-bound (prompt contract); `max_units` configurable |
| Prompt size vs the slot | `vision.context_size`, `server_parallel_slots`, `max_output_tokens` (untouched, Q1) | `test_the_v19_prompt_fits_the_slot_of_every_committed_profile` (15 profiles) and the existing two-profile budget test | the 15 committed profiles | override: the 15 profiles have different slot sizes only through `image_max_tokens`/`include_source_image`, all covered; refusal: the test fails at 0 headroom | configurable (unchanged) |
| Test-only literals (vocabularies, scripts, prompts in `test_planner_wf_fix.py`) | n/a | n/a | n/a | n/a | test-only |

## Fix round 1 (decision 535; reviews of `0b3f72ff`: Gemini PASS, Sonnet PASS)

**Step 0 ruling change (supersedes the exact-case part of Q2 and the plan's "exact case first" for endpoints):** exact case no longer disambiguates a binding endpoint. Cause: my Q2 ruling let `red` in `Red car, red tree` (depends_on the car) bind to the tree's `red` and be trusted; V18 refused it. Invariant now: an endpoint is unique only when exactly one whole word matches in any case, else `binding_ambiguous`; items no binding names keep exact-first and the reply-order pool.

| # | Finding | Fix | Evidence |
|---|---|---|---|
| 1 | Sonnet F2 (raised to blocking by the PM) | `requirement_ledger.py`: `endpoint` flag, `exact_places`, `excerpt_is_ambiguous(any_case=endpoint)`; `prompt_segments.py`: `any_case` (exact count > 1 or folded count > 1, so a quoted span and its plain words stay one place; a plain union broke the quoted-identity worked examples) | probe test, 9 spellings (sentence-initial, ALL CAPS, title case, `İ`/`i`, `STRAẞE`/`Straße`, `ΟΔΟΣ`/`οδος`, final sigma), `ß`/`SS` documented as two spellings (Python `re.IGNORECASE` has no full folding; same as V18), extend-until-unique plan trusted, property: any-case ambiguity is never weaker than exact-first |
| 2 | Sonnet F1 | `test_a_trusted_ledger_with_a_carrier_cut_inside_a_word_is_a_span_problem` (forged span cuts `REOPENED`, expects `text_carrier_span_invalid`) | mutant N4 (drop `on_unit_boundary`) killed |
| 3 | Sonnet F3 | `test_property_the_new_matching_is_never_looser_in_any_script` (mixed alphabet, new places subset of old; unjudged text equals old) | passes under `ci` and `explore` |
| 4 | Gemini P3s | Turkish fold test is `== [0]` (`İ` folds to `i`: whole word found); headroom test asserts system text 3705 bytes and minimum slack 25 on each of the 15 profiles | 15 profile cases pass |

- **Checks:** 145 importer and pin files (every test importing `requirement_ledger`, `text_expectations` or `prompt_segments`, plus `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect`, `test_requirement_pins`, `test_knowledge_digest_v2`, `test_merged_vlm_contract`, the ratchet files): 14300 passed, 5 skipped, 0 failed (22m02s). `explore` Hypothesis run of the six properties: 6 passed. `ruff format --check src tests`: "1448 files already formatted"; `ruff check src tests`: "All checks passed!"; mypy on `requirement_ledger.py` and `prompt_segments.py`: "Success: no issues found in 2 source files".
- **Mutants (decision 110), scratch copy, focused tests:** N1 endpoint prefers exact again, N2 folded places ignored, N3 union instead of the any-case question, N4 carrier word-edge term dropped, N5 folded threshold 2 to 3: 5 of 5 killed.
- **After-run vs attempt 1:** Tables A and B unchanged; probes: one row moves back, P5c (`một` with `Một` also in the prompt) is `binding_ambiguous` again as in V18 (its attempt-1 change was this defect); P10 unchanged. Files `.tmp/planner-wf/after/` (new) and `after-r1/` (attempt 1).
- **Pins:** the implementation hashes of the routes that list `requirement_ledger.py` and `prompt_segments.py` move again (computed from bytes; no literal pinned in a test); prompt text, revision and `MERGED_VLM_TEMPLATE_SHA256` unchanged.
- **Cost kept and recorded:** a correct plan whose bound word recurs in another case (`Một` ... `một`) is refused until extended, as before decision 533; the prompt rule already says so.
- **`not_run`:** live-model effect, Ubuntu CI, edit-planner repeated-word path.

## Handoff

- **Current status:** fix round 1 built and checked, uncommitted in the worktree (attempt 1 is `0b3f72ff`); waiting for the PM to commit. No process running; scratch cleaned except small cited reports.
- **What was already done:** Step 0 and its pre-mortem update; steps 1-6 above; before/after diagnosis; 11 mutants; docs once.
- **What the next agent must do:** review the delta (two reviewers, high-risk); run the Ubuntu CI of the push; decide on the `not_run` items.
- **What must not be repeated:** the diagnosis; the research of callers and pins; the mutants M1-M11 unless the matching or feedback code changes; the importer run on the same bytes.

## AUTO PROGRESS 2026-10-30T10:55:37+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-planner-wf):
  - `## r3-planner-wf-20261030`
  - `M contracts/README.md`
  - `M contracts/REQUIREMENT_PLANNER.md`
  - `M implementation-notes.md`
  - `M prompts/README.md`
  - `M prompts/vlm/merged-vlm.md`
  - `M prompts/vlm/requirement-planner.md`
  - `M src/image_correction/prompt_segments.py`
  - `M src/image_correction/requirement_ledger.py`
  - `M src/image_correction/requirement_planner.py`
  - `M tasks/R3_PLANNER_WF_FIX_TASK.md`
  - `M tests/unit/test_clarification_contract.py`
  - `M tests/unit/test_generation_number_sense.py`
  - `M tests/unit/test_planner_binding.py`
  - `M tests/unit/test_planner_binding_invariants.py`
  - `... 6 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/.tmp/planner-wf-fix/inv_diff.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/tests/unit/test_generation_number_sense.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/.tmp/planner-wf-fix/probe_ns.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/tasks/R3_PLANNER_WF_FIX_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/tests/unit/test_planner_wf_fix.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/.tmp/planner-wf-fix/facts.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/.tmp/planner-wf-fix/mutants.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/.tmp/planner-wf-fix/diff_after.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/.tmp/planner-wf-fix/after_run.sh`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-planner-wf/implementation-notes.md`
- last assistant text: Status: the importer run (192 files) is still going in the background. I'm waiting on it before the final report, with the checks above already done.
