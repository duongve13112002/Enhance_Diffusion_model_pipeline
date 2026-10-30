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

(empty until approval)

## Completion report

- **Work completed:** not started (Step 0 only).
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| How are excerpts located, and what is ambiguous? | `prompt_segments.py:362-445` at `7a5f52eb` | raw | first exact substring, then case/separator-insensitive; no word edges; units `[^\W_]+` | source-verified |
| Which code calls the matching functions? | grep over `src`, `tests`, `scripts`; `requirement_ledger.py:1199-1240,1438,1632`; `reviewed_ledger.py:1117` | raw | callers listed in the table above | source-verified |
| Where are ambiguity and binding refused? | `requirement_ledger.py:1205-1240,1287-1366,1886` | raw | endpoints and carriers only; `binding_*` empties the ledger | source-verified |
| What feedback does a repair get? | `requirement_planner.py:1780-1819,1919-1920` | raw | `change_kind_conflict` falls to the `words_uncovered` text; binding texts carry no item or excerpt; `previous_content` is in the payload | source-verified |
| Which pins move? | `requirement_planner.py:85,1933`; `merged_vlm_contract.py:166`; `flux2_private_http.py:413` and three siblings; tests listed above | raw | digests are computed; revision literals asserted in four tests; merged template hash must not move | source-verified |
| Prompt headroom | `prompts/vlm/requirement-planner.md` V18 paragraph; `test_planner_binding.py:350-385` | raw | 307 bytes per profile; the test covers `dev.yaml` and `linux-h200.yaml` | documented / source-verified |
| `\w`, `IGNORECASE`, `east_asian_width` behaviour | installed Python (to record before code) | not yet | needed for U6-U8 | assumption until recorded |
| Diagnosis evidence | `tasks/R3_PLANNER_WORKFLOW_DIAG_TASK.md`, `.tmp/planner-wf/probe/*.json` | raw | before-values for the after-run | experiment |

### Configuration audit

Filled at handoff, row by row. Planned rows (all expected `protocol-bound`, no new configurable): word-boundary matching (override and refusal test: a fixture where the boundary decides; the refusal is `excerpt_not_found`); wide-script exemption (CJK test); claim order (k = n, k < n, k > n tests); prompt sentences and illustration (replay and separation tests); the headroom bytes (budget test on the 14 profiles); existing profile values (`max_atomic_excerpt_units`, thresholds) re-checked as unchanged with an override test on a non-default value.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| (filled at handoff) |  |  |  |  | protocol-bound |

## Handoff

- **Current status:** Step 0 done; waiting for the PM to read the plan and answer Q1-Q3. No source, test, prompt or config edit; no process running.
- **What was already done:** the research above; this plan.
- **What the next agent must do:** approve or change the plan; dispatch the pre-mortem; then steps 2-9 in order.
- **What must not be repeated:** the diagnosis; the research of callers and pins (use the tables above).
