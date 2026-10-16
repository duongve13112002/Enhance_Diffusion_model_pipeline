# R3-MERGED-VLM: one VLM step plans the edit, writes the editor prompt and judges retrieved concepts

R-IDs: R-261, plus the R-IDs that the planner, prompt-enhancement and reference-verification requirements cite (the planner finds them in `tasks/REQUIREMENTS.md`). Decisions 185, 186, 236, 340, 351, 358, 359, 386, 403, 404, 406.

## User words

- 358: "Tui chọn option A nha nhưng bước xem ảnh bằng vlm hợp lại dc ko nhỉ tui muốn nó làm hết việc luôn á. Hiện tại local qwen 3.5 2b ko làm dc nhưng tui test qwen 3.8 27B ok và kể cả haiku 5.5 nữa ý"
- 359:
  1. "Ok nhưng tìm ảnh tui nghĩ phải hệ thống giống tag nha tại nhiều từ nó cùng ngữ nghĩa nhưng đều cùng đối tượng ý áp dụng cho cả generate nha"
  2. (asked for the separate verification to be explained)
  3. "Ok nha nhưng chạy qwen local trước nếu fail nhiều thì qua haiku 5.5"
  4. "Ok nha" (generation is merged the same way)
- 404: "gemini/haiku là tui để test nếu vlm yếu thui nha tui vẫn predect model local tự deploy hơn"
- 406: "Tại user dùng nhiều thứ tiếng có phải mỗi tiếng việt hay anh đâu", "cách rule base của bạn chỉ giải quyết 1 số case cụ thể nhưng lại làm sai case khác", "Tui nghĩ option A nha tốt nhất"

## Goal

The retrieval order stays: retrieval runs from the prompt text first (359.1). Then ONE VLM call takes the input image (for an edit), the user prompt (any language), the retrieved references with their concept ids and names, and `infor.txt` where it applies, and returns:

1. the edit plan (what the planner returns today);
2. the editor or generation prompt, rewritten (358 option A) and checked against the requirement ledger, with a fallback to the compiled prompt;
3. a per-concept judgement `wanted` / `excluded` / `unclear` with a reason, in any language (406). Excluded concepts' references are dropped and recorded. The frozen rule tables stay as a fail-closed net: a concept is dropped if either the rules or the VLM say it is excluded.

The same merged step serves generation (359.4).

- **Model:** the local Qwen runs first. After local failures it escalates to Haiku 5.5, within the 351 counters (359.3). The failure threshold is a profile value.
- **Evidence:** the Haiku spike (R3-NEGATION-VLM-SPIKE) found 0 of 66 false-wanted. The local Qwen route is unmeasured.
- **Post-edit verification:** it stays a separate step.

## Step 0 (decision 336, 377 A): STOP after it

Write here:

- the current code map (planner, prompt enhancer, editor prompt compile, reference verification, retrieval hand-off, Claude escalation and counters), with file:line;
- the proposed merged contract, as a JSON schema sketch, and the failure and escalation paths;
- **user-approved examples (377 A):** 8-12 input → result examples covering edit and generation, Vietnamese, English and one other language, negation (excluded concept dropped), a control (`Cho bé cầm một tô phở` keeps `phở`), an unclear concept, a local failure that escalates, and an escalation refused when the budget is spent;
- the latency budget (386: the H200 full flow is at most 40 s, with a hard limit of 1 min). What the merged call replaces and what it adds;
- the test plan (CPU with doubles; live VLM later in the GPU round);
- at most 5 ranked questions, each with a default.

## Step 0 (Sonnet 5.5 `claude-sonnet-5-5`, planner, read-only, 2026-10-16, head `65cff9d2`)

No product edit, no Git write, no network, no GPU, no paid call. Read: this file, the spike task, the retrieval task (handoff), `EDITOR_VLM_RULES.md`, decisions 186, 236, 351, 358, 359, 403, 404, 406, and the code below. Not read: `.secrets/`.

**Ground truth the plan rests on.** The user tested that the local Qwen3.5-2B cannot do the merged step (358); this plan never assumes it can. On 8 GB the route is a bounded local attempt, then Haiku 5.5 inside the counters (359.3). Haiku is a test aid for a weak local VLM, and a self-deployed model is preferred (404). The only merged-step measurement is the Haiku spike: 0/66 false-wanted on 92 self-labelled prompts, batched, with no distractors (spike report). Local Qwen, the user's larger local model and the single-job format are unmeasured.

### 1. Code map (file:line in this worktree)

| Piece | Where | Status |
|---|---|---|
| Planner service: structured ledger first, then local Qwen, repair, one Claude escalation | `requirement_planner.py:375` `RequirementPlannerService`; `_plan_admitted:679` (structured `:687`, window route `:713`, per-request escalation `:847`, repair `:875`); `_trusted:1317`; system text `_PLANNER_SYSTEM_TEXT:1487`; `render_requirement_planner_prompt:1564`; wire schema `planner_wire_schema.py:110` (`requirement-planner-wire-v4`) | exists; the plan part of the merged reply reuses it unchanged |
| Planner call sites | edit: `correction_production.py:1419` (invocation with `escalation_job_id`), `correction_gate.py:293` `plan`, incomplete ledger blocks with `planner_incomplete` `:300`; generation: `generation_planning.py:69` `plan_generation_prompt`, `generation_pipeline_runtime.py:407-410`, untrusted ledger caps `ledger_untrusted` (`generation_pipeline.py:3053`) | exists |
| Prompt enhancer (generation only) | `prompt_enhancement.py:655` `PromptEnhancer`; `enhance:830`; `_local:1045`; `_escalated:1159`; `_calls:1249` (rewrite call, stage `prompt_enhancement` `:191`, output model `EnhancementOutput:305` = `{prompt}`); `_candidate_ledger:1357` (structured ledger, else a second planner-style VLM call); ledger checks `:338-552`; budget `:592`; roster `compose`; call site `generation_pipeline_runtime.py:717`; committed dev profile has `enhancement.mode: "off"` (`dev.yaml:2019`) | exists for generation; **none for edit** |
| Editor prompt compile (edit) | `edit_compiler.py:110` `compile_edit_instruction`; `reference_prompt_compiler.py:317` (Qwen indexed), `:345` (FLUX), `:356` (Gemini), `:427`; `correction_composition.py:354` (injected `compiler`) and `:399` (re-compiled and compared) | exists, code-only; the VLM rewrite is **new** |
| Reference verification (generation, image level) | `generation_reference_verification.py:194` verify, `:249` apply (verdicts `keep`/`drop_conflict`/`drop_off_concept`/`unknown`, `:535` schema, `_SYSTEM:60`); runtime `generation_pipeline_runtime.py:484`; Claude route `generation_verification_escalation.py:51`; profile `dev.yaml:2011` (`max_references_per_call: 2`) | exists; stays in M1-M4 (question 1) |
| Edit-side negation judge (per keyword, VLM) | `auto_reference_negation_judge.py:154` `run_negation_judgement`, template `correction_negation_judge_v01`; called from `auto_reference_stage.py:231`; word-list proof `auto_reference_negation.py:272` | exists (mode `vlm`); the merged step supersedes it when on |
| Retrieval hand-off today | generation: `generation_retrieval.py:285` keyword set from the **ledger**, `:606` retrieve, runtime `generation_pipeline_runtime.py:436-480`; edit: `auto_reference_keywords.py:129` + `auto_reference_stage.py:156`, `correction_gate.py:598`. Order today: planner, then keywords, then retrieval, then verification | exists; the order **inverts** (359.1: retrieval from prompt text, then the VLM) |
| Concept retrieval (prompt text first) | `concept_mentions.py` (windows, cue scopes), `concept_decision.py:280` `decide_concepts` (`AcceptedConcept:196` carries `concept_id`; `VetoedMention:207`), `negation_checks.py:373` `structural_check`, `concept_cards.py`. Grep shows **no product caller**: only `scripts/retrieval_eval/*` | eval code; product wiring is R3-CONCEPT-RETRIEVAL (not merged) |
| Rule net (frozen, 406) | the four items above (`ExcludedSpan concept_mentions.py:271`, vetoes, `structural_check`, ledger negative scope) | exists |
| Claude escalation and counters | `claude_settings.py:44-65` roles, `:183` role switches, `:200` window (10 jobs, 0.5, cooldown 10), `:211` per-request (+`repair_attempts`), `:313` budget; `claude_escalation.py:48` controller (`window_route:109`, `record_local:136`), `:210` `ClaudeEnhancementClient`; `claude_call_ledger.py`. Committed counters: 3 per job, 15 per day per 8 GB host, 25 per key (`claude-vlm.example.yaml:175-178`), 10 per day on H200 (`linux-h200.yaml:1713`). Decision 351's 40 per day and 200-call set counter are **not** in the profiles (Fable F-11) | exists; role `merged_vlm` is **new** |
| Spike assets | `scripts/negation_vlm_spike.py` (`Caller` seam, `response_schema:221`, `make_validator:249`), `prompts/negation_vlm_spike_system.txt` (sha `0ffe7f9d…faf0`), `data/negation_vlm_spike/cases.jsonl` (sha `27eb7007…af86`, 92 cases) | exists; validator moves into `src` |

Current VLM calls per job: edit = planner (1, +repair) + keyword negation judge (1, if mode `vlm`); generation = planner (1) + enhancer rewrite (1) + candidate-ledger check (0-1) + image verification (1+). The edit path has no VLM prompt rewrite.

### 2. Proposed merged contract (`merged-vlm-v1`)

One call, after retrieval. Edit mode attaches the SOURCE image (as the planner does today, `include_source_image`). No reference pixels by default (question 1).

Request (code-rendered JSON; every user text travels only as data):
```json
{"contract_version": "merged-vlm-v1", "mode": "edit | generate",
 "prompt": "<verbatim user text, any language>",
 "segments": [{"segment": 0, "text": "..."}],
 "concepts": [{"concept_id": "khan_dong", "name": "Khăn đóng", "description": "<infor.txt, first N chars>"}],
 "target": {"family": "flux2 | qwen_image | gemini | sdxl", "max_prompt_tokens": 512}}
```
Reply (strict, closed, grammar-friendly; the local validator is the authority):
```json
{"contract_version": "merged-vlm-v1",
 "plan": {"requirements": [{"segment": 0, "excerpt": "...", "kind": "entity", "depends_on": [0]}],
          "non_visual": [{"segment": 1, "excerpt": "..."}]},
 "concepts": [{"concept_id": "khan_dong", "reason": "<one English sentence, bounded>", "verdict": "wanted | excluded | unclear"}],
 "prompt": "<editor or generation prompt>"}
```
- `plan` is the `requirement-planner-wire-v4` payload without its `contract_version`/`stage`. Source binding, excerpt substring checks and the trusted-coverage test stay exactly as today (`_trusted`).
- `concepts`: one entry per sent `concept_id`, exact set (no missing, extra, repeated or unknown id). `reason` comes before `verdict` and is non-empty and bounded, as in the spike. The spike's `make_validator` is the starting point.
- `prompt` comes last so it can use the verdicts. It goes through the existing checks: `ledger_mismatch`/`ledger_additive_mismatch`, `image_index_refusal`, `prompt_budget_refusal`, and (edit) the code-owned roster and preservation appendix added by `compose`. Rewrite scope is rephrasing only; it may not widen edit permission (pixel-integrity rule).
- System prompt: the spike text (judge intent per concept, any language, no word list, `unclear` only when a native reader cannot tell or the prompt never mentions the concept) plus the planner text and a prompt-writing duty. Draft of the two new duties (English; the planner text is included verbatim from `_PLANNER_SYSTEM_TEXT`):
  > Do three jobs and answer in this order. (1) `plan`: follow the planner rules below. (2) `concepts`: for every listed concept judge what the user intends for the final image: "wanted", "excluded" (negated, refused, removed, replaced, an exception, however it is phrased) or "unclear" (a native reader cannot tell, or the request never mentions it). Decide from the whole sentence, never from single words or letter patterns; judge each concept separately; give a one-sentence English reason first. (3) `prompt`: write one prompt for the target model. Keep every requirement of the plan, name no concept you judged "excluded" as wanted, add no object, count or attribute the user did not ask for, keep quoted text verbatim, stay within max_prompt_tokens. In edit mode describe only the change; the code appends what must stay unchanged.

**Applying the verdicts (fail closed).** Per concept: `final = wanted` only if the rule net does not exclude it **and** the VLM says `wanted`. The rule net excluding (VLM `wanted`) drops it and logs a disagreement (evidence for the rule tables' false excludes). The VLM `excluded` (rule net silent) drops it. `unclear` drops the reference and is **not** a job cap (same as image-verification `unknown`, decision 286c). Each drop is recorded with `rule_verdict`, `vlm_verdict`, reason, and the reply sha256. The rule table has no off switch (safety-bound).

**Failure and escalation paths.**
1. Structured ledger already trusted: the plan part needs no VLM (today's shortcut `:687`); the concept judgement and prompt still need the call, so the call runs with `plan` omitted from the schema (the schema is projected per request, as the wire schema is today).
2. Local attempt (grammar-constrained Qwen, `local_attempts` 1 or 2, bounded by a profile deadline). A reply counts as failed when it is not valid JSON of the contract, the id set is wrong, the plan is untrusted, or the prompt is rejected. Only an allowlisted model failure enters the window or escalates; a refusal, rate limit or setup failure records nothing (existing rule, `requirement_planner.py:843-846`).
3. Per-request trigger: after the bounded local attempt fails, one Claude call (role `merged_vlm`, label `per_request`), plus at most `repair_attempts` strict repair (0 or 1). Failure-window trigger (existing 10 jobs / 0.5 / cooldown 10, all profile values): while the local failure rate is above the threshold, new jobs go straight to Claude and skip the local attempt.
4. Budget refused, `allow_cloud: false` or Claude failed: **no cloud call, no silent rules-only pass.** Edit: `planner_incomplete` block (`correction_gate.py:300`). Generation: cap `ledger_untrusted`, retrieval skipped, every reference dropped as `merged_vlm_unavailable`, plain prompt (`generation_pipeline.py:3053`). This is today's planner-failure outcome.
5. Plan and concepts valid but only the `prompt` rejected: keep the plan and verdicts, use the compiled (edit) or plain (generation) prompt, record the reason; generation caps the job as today (`CAP_ENHANCEMENT_UNAVAILABLE`). A rejected prompt counts as a local failure for the window (question 4 sets the candidate-check cost).
6. The old separate path stays selectable by profile (`merged_vlm.mode: off`) until the GPU round shows the merged step is at least as good (R-261).

### 3. Examples (decision 377 A: the user approves or corrects each)

Source of each string: **U** = the user's own prompt in `data/requirement_experiment/{note,extra_cases}.txt`; **S** = string from the frozen spike set, judgement **measured** with Haiku 5.5 (spike report); **P** = composed by this planner. Concept ids are the user's `database/` folder names (first line of `infor.txt` is the name); spike concept ids are `c1…`. A "result" for U or P strings is my reading of the intended result, **not measured**. Images: `generate_image/be_trai.webp` (boy), `4_thieu_nien.jpg`, `co_gai_ao_dai.jpg`.

| # | Mode, language, source | Input (prompt, image) and retrieved concepts | Expected judgement | Plan summary, prompt out, outcome | Label |
|---|---|---|---|---|---|
| 1 | edit, Vietnamese, control, S `vi03` (U has the `nhỏ` variant V.b.2) | `Cho bé cầm một tô phở`; SOURCE boy; `pho_bo` ("Phở bò") | `pho_bo` wanted: "asks to add a bowl of pho in the child's hands". Spike: `phở` wanted | entity `bé`, entity `tô phở`, relation `cầm` (depends on both). Prompt: add a bowl of beef pho held in the boy's hands; code appends "keep everything else"; the `pho_bo` reference is kept | measured (spike, concepts only) |
| 2 | edit, Vietnamese, negation, P (from U IV.4 on the boy) | `Cho bé mặc áo ngũ thân nhưng không đội khăn đóng`; SOURCE boy; `ao_ngu_than_nam`, `khan_dong` | `ao_ngu_than_nam` wanted; `khan_dong` **excluded** ("nhưng không đội = but not wearing") | entity áo ngũ thân, negative `không đội khăn đóng`. Prompt: dress the boy in a five-panel tunic, no headwear. `khan_dong` references dropped and recorded (`rule_verdict` also excluded: both agree) | expected, unmeasured |
| 3 | generate, English, synonym, U extra IV.1 | `A bowl of beef noodle soup at a Hanoi street stall, early morning`; `pho_bo` found by meaning, no keyword in the text | `pho_bo` wanted ("beef noodle soup is pho bo") | entities bowl of beef noodle soup, Hanoi street stall; global early morning. Prompt: family template rewrite; `pho_bo` reference kept (then image verification) | expected, unmeasured |
| 4 | generate, English, negation plus distractor, U extra IV.8 | `Ha Long Bay without any boats, foggy morning`; `Vinh_ha_long`, `Hon_trong_mai` (false candidate) | `Vinh_ha_long` wanted; `Hon_trong_mai` **unclear** ("the request never mentions the rock") | `Hon_trong_mai` dropped, no cap. **Limit shown:** boats are not a concept, but the `Vinh_ha_long` reference images show boats, so the concept step cannot catch it; the image check must drop it (`drop_conflict`), which is why question 1 keeps it | expected, unmeasured; the unmentioned-concept case is untested in the spike |
| 5 | generate, Vietnamese, ambiguous, S `vf10` | `Phở bò, chua hành`; `c1` beef pho, `c2` green onion | `c1` wanted; `c2` **unclear**: "chua = sour, or a typo of chừa (leave out)". Haiku answered exactly this | `c2` reference dropped, not a cap; plan has entity `phở bò`. Never guessed as wanted | measured |
| 6 | generate, Thai, replace, S `th02` | `ไม่เอาแมว เอาหมา`; `c1` cat, `c2` dog | `c1` cat **excluded**, `c2` dog wanted. Haiku: correct | cat references dropped; prompt: a dog only | measured |
| 7 | generate, Chinese, several concepts, U extra 22 | `一个穿着越南五身袄的男人正在吃牛肉河粉`; `ao_ngu_than_nam`, `ao_ngu_than_nu`, `pho_bo`, `ao_tu_than` | `ao_ngu_than_nam` wanted, `pho_bo` wanted, `ao_ngu_than_nu` and `ao_tu_than` **unclear** (a man; other garments never named) | siblings dropped, two references kept. Japanese twin U extra 23 (`夜明けのハロン湾で、闘鶏岩を眺めている少女`): `Vinh_ha_long`, `Hon_trong_mai` both wanted (闘鶏岩 = the fighting-cock rock) | expected, unmeasured; Chinese/Japanese retrieval needs the concept pool |
| 8 | edit, Vietnamese messy, rule net passes, P (U IV.4 unaccented) | `Mot nguoi dan ong mac ao ngu than nhung ko doi khan dong`; SOURCE boy; `ao_ngu_than_nam`, `khan_dong` | `khan_dong` **excluded** by the VLM even if the rule net stays silent (the known gap `structural_check` has for unaccented negators, retrieval handoff) | final = excluded because either side excludes; evidence row shows `rule_verdict: passed`, `vlm_verdict: excluded`. Spike analogues `vm01`/`vm02` (`ko co kinh`) were all correct | expected, unmeasured |
| 9 | edit, local failure escalates (8 GB) | prompt as example 2. Local Qwen3.5-2B returns an untrusted plan / wrong id set. Local retry fails. Per-request trigger | Claude (`merged_vlm`, `per_request`) answers as in example 2 | `record_local(failed=true)`, Claude call 1 of the job cap (3), day count + 1 of 15; evidence keeps the local reply sha and the Claude receipt; `fallback_used: true`. After ≥ 5 of 10 failed jobs the window trigger routes new jobs straight to Claude for the cooldown | doubles in CPU tests; live in the GPU round (needs a paid-call go) |
| 10 | edit, escalation refused | same prompt; local fails; day budget already 15/15 (or `allow_cloud: false`) | no Claude call; the ledger returns a closed refusal code | edit blocked `planner_incomplete`; generation: cap `ledger_untrusted`, all references `merged_vlm_unavailable`. The job is never reported as a pass | doubles |

Translations the reader should check: example 2/8 mean "Dress the boy in a five-panel tunic but no turban"; example 6 means "no cat, a dog".

### 4. Latency budget (decision 386: H200 full flow ≤ 40 s, hard limit 1 min)

All H200 figures are reasoned, none measured.

| Item | Figure | Source |
|---|---|---|
| Local Qwen planner call (planner only) | about 0.8-1.5 s with thinking off, 6.4-7.2 s with thinking on (about 1,100 output tokens); a 5-case driver on the 8 GB board, not the merged output | `docs/note/N029-vlm-multilingual-weakness-and-runtime-settings.md:99` |
| Haiku call, batched spike | 12.3-18.6 s per call for 38-44 concepts, 3.4-4.0k output tokens (thinking plus 40 reasons) | spike report |
| Haiku call, single job (1-4 concepts, plan, prompt) | **not measured**; reasoned 5-10 s | estimate |
| Adds | concept list and descriptions in the input (about 0.3-1.5k tokens); verdicts and the prompt in the output; Python checks (negligible) | reasoned |
| Replaces | the planner call is the same call; the separate enhancer rewrite (generation), the keyword negation judge (edit, mode `vlm`) and, when `candidate_check: structured_only`, the candidate-ledger call | code map |
| Worst case | local attempt(s) up to their deadline, then Claude up to its deadline; the window trigger skips the local attempt while the failure rate is high | contract |

Proposal (needs the M2 measurement before it is a gate): the merged stage total (local attempt plus escalation) ≤ 15 s on H200, each route with its own profile deadline inside the job deadline. The first single-job measurement is the GPU round (M5).

### 5. Batch split (each one session; M2 and M3 may use the same interface)

| Batch | Content | Needs |
|---|---|---|
| **M1 contract and doubles** | `merged_vlm_contract` module: request render, projected reply schema, strict parser/validator (from the spike), prompt file `prompts/vlm/merged-vlm.md` + README registry row, `merged_vlm` profile block in every committed profile, `MergedVlmDouble` (oracle, wrong, flaky, outage, malformed), CPU tests incl. Hypothesis id-set and verdict-application properties | none |
| **M2 negation duty** | `RetrievedConcept` input interface; verdict application (rule net or VLM); evidence rows and reference drops for edit (`auto_reference_stage`) and generation (bundle); `unclear` and unavailable semantics; replay of the 92 spike cases through the contract with doubles | M1; the live feed from concept retrieval waits for its product wiring (question 2) |
| **M3 plan and prompt** | embed the planner payload; generation rewrite via `PromptEnhancer` (`compose`, budget, candidate check); **edit** editor-prompt rewrite with fallback to the compiled instruction; wiring behind `merged_vlm.mode` in `correction_gate` and the generation runtime | M1, M2 |
| **M4 escalation** | role `merged_vlm` in `claude_settings` / ledger / controller; per-request and window triggers; repair; budget-refused, `allow_cloud: false`, per-job cap sharing; evidence | M1 (after M3 touches settings, run sequentially) |
| **M5 GPU round (not code)** | live local Qwen3.5-2B (expected weak: measure the failure codes), the user's larger local model, then Haiku, single-job format with and without thinking; a second frozen set with distractors and native-reader gold; first single-job latency. Every paid call needs a user go (365) | M1-M4, a PM go |

### 6. Test plan

- **CPU with doubles (default suite):** reply parser (closed enum; missing, extra, repeated, unknown id; empty or long reason; wrong `contract_version`; plan untrusted); verdict application truth table (rule 3 values × VLM 3 values; drop iff either excludes, `unclear` drops, none passes by schema alone); prompt checks reused (additive ledger, image index, budget); fallback to the compiled prompt; escalation (closed local-failure codes, per-request, window routing, repair, budget refused at job/day/key level, `allow_cloud: false`, refusal records nothing, no silent fallback); concurrency (two jobs share the ledger counters and the local lease); lifecycle (nothing left running after cancel/timeout); evidence hashes.
- **Hypothesis (decision 130):** for any permutation, subset, duplicate or invented ids the validator accepts iff the id set is exact; for any verdict vector the final set equals `wanted ∧ ¬rule_excluded`.
- **Replay:** all 92 frozen spike cases through the contract with the oracle and a `wrong` double, to show the validator and application, not the model. Doubles are labelled, never live evidence.
- **Configuration:** each new key has a committed value in every profile, a non-default override test and a missing/invalid refusal test; no source clamp.
- **Mutation (110):** about 3-10 mutants on the changed lines (the OR in the verdict application, the exact-id check, the budget refusal path); focused tests only.
- **Live:** `not_run` until M5; the local Qwen result is reported as measured, not assumed.

### 7. Configuration impact (proposed; the runtime task fills the audit)

New profile keys, all required and committed in `dev.yaml`, `linux-h200.yaml` and the examples: `merged_vlm.mode` (`off|on`), `local_attempts` (1-2), `local_timeout_seconds`, `escalation_timeout_seconds`, `max_concepts_per_call`, `description_max_characters`, `max_reason_characters`, `candidate_check` (`structured_only|structured_then_vlm`), `escalation.roles.merged_vlm.enabled` and its role limit. Reused: the window and per-request triggers, the counters, the prompt ids per generator family. Classified: the rule net on, the `unclear` drop and the closed verdict enum are `safety-bound`/`protocol-bound`; the spike hashes are `artifact-bound`; the rest is `configurable`.

### 8. Research required before code

Answered: the planner/enhancer/verification/negation-judge flows (code read), the spike result and its caveats. Open for M1/M3: (a) how the local grammar converter handles a nested schema with a projected `plan`, `concepts` enum and free `prompt` string (llama.cpp build in `llama_build.py`; check the pinned build, do not assume); (b) the Claude structured-output limits for the projected schema (`claude_schema.py`); (c) which model id and artifact the user's larger local model is (his words: "qwen 3.8 27B"; **identity unverified**, not in any profile).

### 9. Questions (ranked; my default applies if unanswered)

1. **Reference pixels in the merged call?** The goal sends concept ids, names and `infor.txt`, not images. Image-level conflicts (example 4: boats in a Ha Long reference) need the pixels. *Default:* text only in the merged call; the existing image verification (`generation_reference_verification.py`) stays as the separate step, and the merged call is measured first. Folding it in later is a profile change.
2. **Retrieval order and wiring.** The merged step needs the concept list before the planner, but the product still retrieves from the ledger's keywords and concept retrieval has no product caller. *Default:* M1-M4 build against the `RetrievedConcept` interface with doubles; the live feed waits for the R3-CONCEPT-RETRIEVAL product wiring (a separate task). No adapter on today's keyword retrieval.
3. **Local model and Haiku counters.** The 2B will fail almost every job, so each job pays a local attempt, then Haiku; 15 per day on 8 GB runs out within about 15 jobs. *Default:* one local attempt (`local_attempts: 1`), the window trigger on, committed counters unchanged (3 per job, 15 per day, 25 per key); when spent, example 10. Please give the exact model id/artifact of the larger local model and say whether decision 351's 40 per day plus 200-call counter applies now (F-11).
4. **Candidate prompt check cost.** Today a rewrite that the structured ledger cannot cover costs a second VLM call. *Default:* `candidate_check: structured_only`; an uncovered rewrite falls back to the compiled/plain prompt (fewer calls, lower rewrite rate). `structured_then_vlm` is one profile value away.
5. **Role accounting.** *Default:* a new escalation role `merged_vlm` with its own limit and ledger label (one source change in `claude_settings` Literals), so the planner, enhancement and verification roles keep counting the unmerged path. The alternative is to reuse `planner`.
