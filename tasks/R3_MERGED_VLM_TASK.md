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

## M1 (plan, head d91f560d)

Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16. The Step 0 contract (section 2) is followed without deviation. PM answers from the brief: Q2 `RetrievedConcept` interface, Q3 `local_attempts: 1`, Q4 `structured_only`, Q5 new role in M4 (not now). Decision 407 (user, relayed by the PM mid-task) approves the 10 examples as written, Q1 (text-only merged call; image verification stays separate) and the Haiku counters (3 per job, 15 per day on 8 GB); it names the large VLM of the GPU round as `unsloth/Qwen3.8-27B-GGUF` `UD-Q2_K_XL` (not in any profile; M5). No change to the M1 scope.

Reused, verified in this worktree:
- Planner text and wire schema: `render_requirement_planner_prompt_for_envelopes` (`requirement_planner.py:1590`) gives the planner `system_text` and the wire-v4 schema; `project_requirement_planner_wire_schema` (`planner_wire_schema.py:110`). The merged `plan` is that schema without `contract_version`/`stage`.
- Plan authority: `RequirementPlannerPayload` (`requirement_ledger.py:487`), fed the nested `plan` plus `contract_version: "3"` and `stage`. Source binding, coverage and `_trusted` stay in the planner/ledger path (M3 feeds the validated payload to `ledger_from_planner_payload`, `requirement_ledger.py:900`).
- JSON parse: `parse_single_json_object` (`qwen_client.py:1824`; one finite object, no duplicate keys, size bound).
- Spike validator: `scripts/negation_vlm_spike.py:249` `make_validator` (exact id set, closed verdicts, bounded non-empty reason).
- Prompt precedent: code-owned template mirrored by a `.md` and a test (`generation_reference_verification.py:59`, `tests/unit/test_generation_reference_verification.py:906`).

New files:
- `src/image_correction/merged_vlm_contract.py`: constants (`merged-vlm-v1`, template id), `RetrievedConcept`, `MergedVlmLimits`, `build_merged_request`, `render_merged_request` (system text, user JSON, projected reply schema, sha256), `parse_merged_reply` / `validate_merged_payload` (closed error codes, no reply text in errors), `apply_merged_verdicts` (`final = wanted AND NOT rule_excluded`; `unclear` drops).
- `prompts/vlm/merged-vlm.md` plus a `MERGED_VLM_V01` row in `prompts/README.md`.
- `tests/support/merged_vlm_double.py` (`MergedVlmDouble`, labelled test double), `tests/unit/test_merged_vlm_contract.py`, `tests/unit/test_merged_vlm_config.py`.
- Block `merged_vlm` in `config.py` (`MergedVlmSettings`; optional field of `RuntimeSettings`; explicit in the loader for full and correction profiles like `placement_planning`; optional section of the `correction` standalone profile) and in the committed profiles with `service_profile: null|correction` (24 files). The other standalone service profiles do not host the call and forbid the section.
- Config-effect ratchet: nothing outside the new module (unreachable until M3) reads the keys, so `tests/support/config_effect_allowlist.py` gets one reviewed `REVIEWED_UNREACHABLE` row and `known-defect:R3-MERGED-VLM` rows, listed in `docs/note/R3-config-effect-findings.md`. `mode: on` is refused by a validator until M3 wires it.

Rule-net input: two values per concept (`excluded` / `passed`), as in section 2 ("wanted only if the rule net does not exclude it and the VLM says wanted"). Section 6 says "rule 3 values", which section 2 does not define, so the truth table is 2 x 3.

## M1 report (Sonnet 5.5 `claude-sonnet-5-5`, 2026-10-16, head `d91f560d`, not committed)

**Result.** The M1 contract, prompt, profile block and doubles exist; nothing is wired (mode `off`, `on` is refused by the profile until M3). No Git write, no network, no GPU, no paid call.

**Changes.**
- `src/image_correction/merged_vlm_contract.py`: request build/render, per-request projected reply schema, `parse_merged_reply` / `validate_merged_payload` (13 closed codes, no reply text in errors), `apply_merged_verdicts`, `kept_concept_ids`.
- `config.py`: `MergedVlmSettings` (8 required keys), `RuntimeSettings.merged_vlm`, loader requirement (`merged_vlm:` declared, null allowed) for `service_profile` null or `correction`, optional section of the `correction` standalone profile, dump round trip. 24 committed profiles carry the block with `mode: "off"`; the 24 other profiles with a `vlm_diagnostic` key (standalone services) do not host the call and refuse the section (test).
- `prompts/vlm/merged-vlm.md`, `prompts/README.md` row `MERGED_VLM_V01`; the `.md` mirrors the code-owned texts (test).
- `tests/support/merged_vlm_double.py` (`MergedVlmDouble`: oracle, wrong, flaky, outage, malformed x11 kinds; a labelled test double); `tests/unit/test_merged_vlm_contract.py`, `tests/unit/test_merged_vlm_config.py`.
- Ratchet bookkeeping: `tests/support/config_effect_allowlist.py` (one `REVIEWED_UNREACHABLE` row, one validation gate, 8 `known-defect:R3-MERGED-VLM` rows), `docs/note/R3-config-effect-findings.md` (new section), and the nine pinned profile digests in `tests/unit/test_auto_reference_off_golden.py` (re-pinned; every pin moved by the block alone).

**Choices to review.**
- The plan sub-object is checked by `RequirementPlannerPayload` plus the wire-v4 `minItems 1`; segment-index membership, source binding and coverage stay in the ledger build (M3), exactly as for a planner reply.
- Rule net input is two-valued (`excluded` / `passed`).
- `local_attempts`, the deadlines and `max_concepts_per_call` have no source ceiling (decision 315); Step 0's "1-2" is not enforced. H200 deadlines 6.0 / 9.0 s add up to the 15 s proposal and are unmeasured placeholders; 8 GB 60.0 / 30.0 s.
- `candidate_check` is stored only (Q4 default `structured_only`); M3 reads it.

**Checks (each run once on the final bytes unless noted).**
- Final slot (`test_slot`, `-n 2`): `test_merged_vlm_*`, `test_requirement_planner*`, `test_planner_wire*`, `test_prompt_enhancement*`, `test_config_key_effect`, `test_vlm_prompts`, `test_generation_reference_verification`, `test_negation_vlm_spike`, `test_auto_reference_off_golden`: 363 passed, 1 skipped (pinned research converter unavailable), 2 failed.
- The 2 failures are pre-existing at base `d91f560d` and not in M1's files: `test_config_key_effect.py::test_unreachable_modules_are_reviewed_exactly` (`concept_model_pool`, `entailment_check` unreviewed) and `::test_every_validated_model_is_a_scanned_root_or_a_skipped_root` (`concept_model_pool.ConceptModelPoolSettings`), both from `7b7a5656`.
- Earlier broader pass of config/profile tests (1058 tests): 3 further failures, all pre-existing and unrelated: `test_sqlite_driver.py::test_driver_import_chokepoint` (`scripts/retrieval_eval/build_concept_cards.py`), `test_vlm_diagnostic_config.py::test_every_tracked_runtime_profile_declares_the_key` (the spike profile `r3-negation-vlm-spike.example.yaml` has no `vlm_diagnostic`), `test_config.py::test_b3_acl_all_tracked_runtime_profiles_still_load` (the `concept-models.*` service profiles use another schema). Not fixed (outside M1).
- `ruff check src tests scripts`: "All checks passed!". `ruff format --check src tests scripts`: "1121 files already formatted". `flake8 src tests`: no output. `mypy --platform win32`: "Success: no issues found in 343 source files". `mypy --platform linux`: "Success: no issues found in 343 source files".
- Hypothesis (profile `ci`): id set accepted iff exact; final = wanted and not rule_excluded (any permutation, any rule subset); arbitrary JSON is accepted or refused with a closed code. Not run: the `explore` profile.
- Replay: 92 frozen spike cases (sha matches the spike profile) through request, double, strict parse and application. Oracle: kept = gold wanted. Wrong double: keeps every excluded concept alone, and the rule net on the gold excluded set drops them. This tests the contract, not a model.
- Mutants (12, scratch copy, focused tests, unmutated copy first passed 107 tests): all killed: M1 rule net ignored, M2 unclear keeps, M3 missing id allowed, M4 repeated id allowed, M5 reason bound off by one, M6 unexpected plan accepted, M7 contract version unchecked, M8 unknown rule id accepted, M9 description not cut, M10 concept cap off by one, M11 empty plan accepted, M12 verdict enum open. The brief asked for 3-10; the extra two cost nothing.
- Not run: the local grammar converter on the projected schema with a nested `plan` (research item (a): the pinned converter is unavailable on this checkout, so `test_planner_wire_schema` skips it) and the Claude structured-output projection of the merged schema (research item (b)); both open for M3. All live and paid calls: `not_run` (M5).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Merged step on/off | `merged_vlm.mode` | `Literal["off","on"]`, string only (unquoted `off` refused), `on` refused until M3 | all 24 profiles `"off"` | `test_mode_on_is_refused_until_the_runtime_path_is_wired`, `test_an_unquoted_off_is_refused_with_the_yaml_hint`; validation-gate row | configurable (gate is temporary, M3 removes it) |
| Local attempts | `merged_vlm.local_attempts` | `StrictInt >= 1`, no ceiling | 1 | `test_a_non_default_value_is_stored_and_the_rest_stay[local_attempts]`; refusal 0, true, 1.5, missing | configurable; not read before M3 (`known-defect:R3-MERGED-VLM`) |
| Local deadline | `merged_vlm.local_timeout_seconds` | `StrictFloat > 0`, finite | 60.0 (8 GB), 6.0 (H200) | override test; refusal 0, negative, inf, nan, "5", missing | configurable; not read before M3 |
| Escalation deadline | `merged_vlm.escalation_timeout_seconds` | `StrictFloat > 0`, finite | 30.0, 9.0 (H200) | override test; refusal 0, "30", missing | configurable; not read before M3 |
| Concepts per call | `merged_vlm.max_concepts_per_call` | `StrictInt >= 1` | 8 | `test_the_three_limits_change_what_the_contract_does` (refuses the second concept), mutant M10; refusal 0, missing | configurable |
| Description length | `merged_vlm.description_max_characters` | `StrictInt >= 1` | 600 | same test (cut to 5), mutant M9; refusal 0, missing | configurable |
| Reason length | `merged_vlm.max_reason_characters` | `StrictInt >= 1` | 160 (the spike's value) | `test_reason_prompt_and_entry_checks` (boundary 60 ok, 61 refused), M5; refusal 0, missing | configurable |
| Candidate prompt check | `merged_vlm.candidate_check` | `Literal["structured_only","structured_then_vlm"]` | `structured_only` | override test; refusal "always", None, missing | configurable; not read before M3 |
| Block declared per profile | `RuntimeSettings.merged_vlm` | loader requires the key (null = off) for `service_profile` null or `correction`; standalone service profiles refuse it | 24 profiles | `test_the_loader_refuses_a_profile_that_omits_the_block_and_accepts_null`, `test_a_standalone_service_profile_does_not_host_the_block` | configurable |
| Max reply size, atomic excerpt units, prompt budget, target family | function arguments (caller passes `requirement_planner.max_response_bytes`, `max_atomic_excerpt_units`, the target's token budget and family in M3) | positive int / family pattern refused at build (`test_request_build_refuses_instead_of_truncating_or_guessing`), size refused in `test_wire_level_refusals` | n/a in M1 | refusal tests listed | configurable (no source default) |
| Retained literals | `merged-vlm-v1`, the verdict enum, concept-id and family patterns, plan-wire key names | n/a | n/a | `test_malformed_replies_are_refused_with_a_closed_code` | protocol-bound |
| Template id and system texts | `merged_vlm_v01`, `_SYSTEM_WITH_PLAN`, `_SYSTEM_WITHOUT_PLAN` | digest recorded | `prompts/vlm/merged-vlm.md` | mirror test | artifact-bound |
| Prompt control-character refusal | `_PROMPT_CONTROL` | refuses C0/DEL except newline and tab | n/a | `test_reason_prompt_and_entry_checks` | safety-bound |
| Rule net always applies, `unclear` drops | `apply_merged_verdicts` | no switch | n/a | truth table, Hypothesis, M1, M2 | safety-bound |

No `defect` literal remains in the changed path; the seven unread keys and `RuntimeSettings.merged_vlm` are the planned `known-defect:R3-MERGED-VLM` rows (removed when M3 reads them).

### Handoff

- **Scope note:** the brief said "every committed profile"; I read it with Step 0 section 7 as every profile that can host the call (`service_profile` null or `correction`: dev, H200 and the examples). The standalone service profiles refuse the section; if the PM wants it everywhere, `STANDALONE_SECTIONS` and the 24 files change.
- **Current status:** M1 done and checked, uncommitted in the worktree; two named pre-existing test failures remain in `test_config_key_effect.py` plus three in other files (listed above).
- **What was already done:** everything under "Changes" and "Checks"; scratch `.tmp/mvlm-m1/` deleted.
- **What the next agent must do:** M2/M3 build on `MergedRequest`, `RetrievedConcept`, `MergedReply`, `apply_merged_verdicts` and `MergedVlmDouble`; M3 reads the eight keys, removes the `mode: on` refusal and the `known-defect:R3-MERGED-VLM` rows, adds `merged_vlm_contract` to the entry-point imports (and drops its `REVIEWED_UNREACHABLE` row), and checks research items (a) and (b); M4 adds the `merged_vlm` Claude role (the profile has no role key yet).
- **What must not be repeated:** do not re-derive the reply validator or the schema projection; do not re-pin the nine profile digests unless a profile changes again (the pins now include the block); do not treat the replay or the doubles as model evidence.

## Review M1 (fresh reviewer Sonnet 5.5, git diff d91f560d bb81b8a1)

Reviewer: Sonnet 5.5 `claude-sonnet-5-5`, read-only, 2026-10-16. No product edit, no Git write, no network, no GPU. Probes in `.tmp/m1-rev/` (deleted). Import origin asserted (worktree `src`). Checks run once: both M1 test files under `--hypothesis-profile=explore` (2000 examples per property): 107 passed. Probes (6 scripts, about 120 inputs) went through the real `parse_merged_reply`, `validate_merged_payload`, `render_merged_request` and `apply_merged_verdicts`. Not run: the live grammar converter, the wider config suites, mutants (the author's 12 were not replayed; no new mutants).

### Findings

| # | Sev | Where | Probe, observed, expected | Fix |
|---|---|---|---|---|
| F1 | P2 | `merged_vlm_contract.py:461` (through `qwen_client.py:1829`), `:469-471` | `parse_merged_reply('{"contract_version":"merged-vlm-v1","concepts":[...],"prompt":"<backslash>ud800"}', ...)` is accepted and `reply.prompt` is a lone surrogate that `.encode("utf-8")` rejects. A reply text that itself holds a lone surrogate (`parse_merged_reply("\ud800", ...)`) raises `UnicodeEncodeError` from the size check, before the `try`. Expected: every refusal is a `MergedReplyError` with a closed code (the docstring, the `.md` and the Hypothesis test name promise this); an unencodable prompt or reason is refused. Impact: an M3 caller that catches `MergedReplyError` to fall back or escalate crashes the job instead; evidence/hash/JSON writers crash on the accepted string. Fail-closed (no pass), but outside the closed-code contract, and the property test feeds only dicts, never text. `render_merged_request` has the same raw `UnicodeEncodeError` for a lone surrogate in prompt, name or description (probe: all three). | Catch `UnicodeError` in `parse_merged_reply` and map it to `not_json`. Refuse a lone surrogate in `prompt` and `reason` (one shared text check, e.g. `s.encode("utf-8")`). Validate prompt, name and description encodability at `build_merged_request`. Add a text-level Hypothesis property: `st.text()` incl. surrogates into `parse_merged_reply` gives accept or a closed code. |
| F2 | P3 | `:529-534` | `reason` of `"\x00"`, `"\x1b[31m"`, `"‮"`, `"​"`, or `'ok\n{"verdict":"wanted"}'` is accepted (`str.strip()` keeps these). Expected: a one-sentence English reason is evidence text; control characters and newlines forge log or evidence lines. The prompt gets a control check (`_PROMPT_CONTROL`) but the reason does not, and the brief's focus item names it. No verdict path is affected. | Refuse C0/C1/DEL (incl. newline and tab) and format characters (bidi, zero-width) in `reason`; a test per class. |
| F3 | P3 | `:564-573` | Hand-built `MergedReply` with `ConceptJudgement("ao","r","maybe")` is **kept** (`keep=True`, `drop_code=None`): the `else` branch means anything that is not `excluded`/`unclear` keeps. The validated path cannot produce this (verdict enum refused; probed 11 non-enum values), so nothing reachable in M1, but the stated invariant is a fail-closed allowlist (decision 130): keep only on `wanted`. A later refactor or a second constructor turns this into a false pass. Also `rule_excluded="ao"` (a str) is read as a set of characters: refused only by luck of the subset check (a one-character id would pass). | `elif verdict == "wanted": drop = None else: drop = "vlm_unclear"` (or raise on an unknown verdict); reject a `str` `rule_excluded`. One test with a forged judgement. |
| F4 | P3 | `build_merged_request` `:297-304` | `name` has no length bound (probe: a 2,000,000-character name renders a 2 MB user text); only `description` is cut by `description_max_characters`. Names are curated, but the contract refuses rather than truncates elsewhere. | Add a name bound (reuse `description_max_characters` or a new profile key) or refuse over-long names. |
| F5 | P3 | `_validate_plan` `:500-516`, prompt `_SYSTEM_WITH_PLAN` + planner text | (a) Plan segment membership and excerpt substring are not checked here (probe: `segment 9`, excerpt `zzz` accepted). Documented and deferred to `ledger_from_planner_payload`, but `MergedReply.plan` is typed as a validated planner payload, so M3 must add a test that an untrusted merged plan is refused at the ledger. (b) The embedded planner text still says "Use contract_version 3" and "Return exactly one JSON object matching OUTPUT_SCHEMA", while the merged head says the plan has no `contract_version` and OUTPUT_SCHEMA means the schema of plan; the payload key `output_schema` is the whole merged schema. A small model may emit `contract_version: "3"` in `plan` (refused as `plan_invalid`, safe but a failure source). | (a) M3 test. (b) Measure in M5 and, if the 2B trips on it, replace the two sentences in the planner text for the merged render. |

No P0 or P1. Not findings: confusable, case-folded, fullwidth, trailing-space, NUL and duplicate ids (all `concept_id_set`); 11 non-enum verdicts and 6 wrong `contract_version` values (refused); 1,000,000-character reason (`concept_reason`); depth 5,000 arrays and objects, depth inside `concepts` (`not_json`, no `RecursionError`); a plan with 5,000 requirements or 100,000 `depends_on` (`plan_invalid`); extra plan keys (`plan_invalid`). Forged prompt, name and description (`"}],"prompt":"HACK",...` plus newline, U+2028, `SYSTEM:`) stay inside their JSON string: the user text re-parses to the expected top-level keys, and the code-owned system text never contains them.

### Focus answers

1. **Validator:** strict and closed for ids, enum, version, keys, depth, size and plan model (explore run: no counterexample; probes above). Gaps: F1, F2.
2. **Verdict application:** through the validated path `unclear`, an outage (the double raises before any reply exists), a refused reply and a rule-net exclusion never keep a concept; `apply_merged_verdicts` raises on a foreign reply. A schema-valid reply alone keeps nothing. The only fail-open spot is F3 (unreachable today).
3. **Prompt render:** cannot break the structure or forge reply fields (probed). Raw `UnicodeEncodeError` on lone surrogates (F1), unbounded name (F4).
4. **Configuration:** all eight keys required (`require_explicit_profile`), `StrictInt`/`StrictFloat` with only positivity bounds, no source ceiling (315); override, missing and invalid-value refusal tests exist per key (`test_merged_vlm_config.py:141,181,211`), plus a loader test for the block. The scope choice is sound: only `service_profile` null or `correction` can host the call (`correction` is the only standalone profile that lists `generation_pipeline` and `requirement_planner`); the VLM service profile is the callee. `mode: on` refused until M3 is a recorded, temporary gate (allowlist row `validation-gate`), not a hidden clamp. The deadlines (H200 6.0/9.0, 8 GB 60.0/30.0) are recorded truthfully as unmeasured placeholders (profile comment, report, findings note); the H200 sum equals the 15 s proposal only by construction.
5. **Double:** lives in `tests/support/`, docstring says test double / never live evidence; imported only by `tests/unit/test_merged_vlm_contract.py`; no `src`, `scripts` or config references it.
6. **Tests:** the id-set and `final = wanted and not rule_excluded` properties are meaningful (all permutations and rule subsets; a closed-code property over arbitrary dicts). The 92-case replay checks the plumbing with an oracle and a flipping double, labelled as contract-only. Gaps: no text-level property (F1), replay covers generate/no-plan only, the reason has no control-character case (F2).

### Coverage table

| Dimension | Result |
|---|---|
| Validator ids, enum, version, keys | clean (probed) |
| Validator text encoding, reason content | F1, F2 |
| Plan model, depth, size | clean; binding deferred (F5a) |
| Verdict application | clean on the validated path; F3 |
| Prompt render injection | clean |
| Render bounds | F4 |
| Configuration, scope, refusal tests | clean |
| Placeholder deadlines recorded | clean |
| Double isolation | clean |
| Prompt text consistency | F5b (P3) |
| Docs (`.md`, README row, findings note) | consistent with the code; mirror test passes |
| Lifecycle, GPU, concurrency | not applicable (no process, model or I/O in M1) |

### Verdict

**RETURN** (one P2 blocks: F1). The author fixes F1 and, in the same pass, F2-F4 (small); F5 is a note for M3/M5. Re-review: the delta only (the parse and render error mapping, the reason and prompt text check, the allowlist branch, and their tests).

## M1 fix round 1 (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `bb81b8a1`)

Findings fixed by bug class (decisions 112, 130, 406, 407), one pass. Gemini's four P3 are folded in.

| Class | Findings | Fix |
|---|---|---|
| Text encodability and safety | Sonnet F1 (P2), F2; Gemini C0/DEL/null | One shared check `_text_is_safe(text, layout, invisible)` (`merged_vlm_contract.py`): encodable UTF-8 (no lone surrogate), no `Cc` control except the field's layout characters, no `Cf`/`Zl`/`Zp` (bidi, zero-width, separators) unless the field allows them. Reply `reason`: no layout, no invisible (`concept_reason`). Reply `prompt`: newline and tab only, invisible allowed because ZWJ/ZWNJ belong to Persian, Hindi and emoji text (`prompt_invalid`; C1 now refused too). `parse_merged_reply`: non-str or unencodable text is `not_json`. Plan strings: the planner model (pydantic) already refuses a lone surrogate, so `plan_invalid`; pinned by a test (my extra walk was redundant, mutant survived, removed). Request side: new closed `MergedRequestError` (`request_text`, a `ValueError` subclass): concept `name` (one line, at most 200) and `description` (layout `\n\t\r`) checked in `RetrievedConcept.__post_init__`; original prompt encodability in `build_merged_request`; `render_merged_request` maps any `UnicodeError` to the same error, so a hand-built request cannot leak a codec error. |
| Unbounded field | Sonnet F4 | `_MAX_NAME_CHARACTERS = 200`, protocol-bound (a name is the one-line label, the description has its own profile bound; refused, never cut). Swept: concept id (regex, 64), family (regex, 32), prompt (`PromptEnvelope` 65,536), description (profile), reason (profile), reply (`max_response_bytes`), concept count (profile) are bounded; the reply `prompt` is bounded only by the reply size. |
| Allowlist | Sonnet F3, Gemini bare string | `apply_merged_verdicts` raises on a verdict outside `CONCEPT_VERDICTS` (first branch) and keeps only the exact `wanted`; `rule_excluded` must be a `set`/`frozenset` (`TypeError` otherwise, signature `Set[str]`). |
| Argument validation | Gemini x2 | `max_atomic_excerpt_units` positive int checked with or without a plan; `validate_merged_payload` refuses a non-mapping with `reply_keys`. |
| Prompt text | Sonnet F5b | The merged render replaces two sentences of the shared planner text for this render only ("Use contract_version 3. " removed; "Return exactly one JSON object matching OUTPUT_SCHEMA." becomes "Return the plan field as one JSON object matching output_schema.properties.plan."); `_merged_planner_rules` raises if the planner text changes. The planner prompt is untouched (test). `_SYSTEM_WITH_PLAN` now says the plan schema is `output_schema.properties.plan`; the `.md` mirrors both (template SHA changes by design; recorded by the mirror test). |

**Note F5a for M3.** `MergedReply.plan` is checked by the planner payload model only. M3 must add a test that an untrusted merged plan (segment 9, excerpt not in the segment, uncovered words) is refused at the ledger build (`ledger_from_planner_payload`) and yields the capped/unavailable path, never a trusted ledger. Not done in M1 (no ledger wiring).

**Tests added** (`tests/unit/test_merged_vlm_contract.py`, 75 tests in the file, 141 with the config file): lone surrogate in every reply field, key and plan string; request surrogate at concept build, prompt build (with and without plan) and hand-built render; name one-line and 200/201 bound, description controls; reason refusal for 15 characters x 3 positions; reply prompt controls; letters of five scripts plus ZWJ/ZWNJ pass; forged verdicts (5) with and without a rule exclusion; rule net input types (6 refused, 3 accepted); excerpt units (5 values x 2 modes); non-mapping payloads and `None` content; planner sentences. Hypothesis properties (profile `ci`; the four new ones also under `explore`, 6 passed): any text in the four reply fields (escaped and raw) and any reply text give a reply or a closed `MergedReplyCode`; any JSON-like value gives the same at the payload validator; any prompt/name/description at build and render gives a render or exactly `ValueError`/`MergedRequestError` (a `UnicodeEncodeError` is a `ValueError` subclass, so the assertion checks the exact type).

**Checks (final bytes).** `test_slot`, `-n 2`, `-k "merged_vlm or requirement_planner or planner_wire or config_key_effect"` over `tests/unit` (247 selected): 245 passed, 2 skipped (embedding runtime, pinned grammar converter), 2 failed: the same two pre-existing `test_config_key_effect.py` failures as at base (`test_unreachable_modules_are_reviewed_exactly`, `test_every_validated_model_is_a_scanned_root_or_a_skipped_root`; `concept_model_pool`, `entailment_check`). After the last test-only edits the two M1 files alone: 141 passed. `ruff check src tests scripts`: "All checks passed!". `ruff format --check src tests scripts`: "1121 files already formatted". `flake8 src tests`: no output. `mypy --platform win32`: "Success: no issues found in 343 source files"; `--platform linux`: the same. Note: `ruff format` rewrote `​`-style escapes of invisible characters into literal characters; the test file now builds them with `chr()` (`INVISIBLE`, `ZWNJ`, `ZWJ`) and a grep finds no invisible character in the three changed files.

**Mutants (12, scratch copy `.tmp/mvlm-fix1/copy`, focused tests, all killed on the final bytes):** N1 reason allows invisible, N2 reason allows newline, N3 parse without the encodable guard, N4 plan model errors not mapped (replaces the removed redundant walk), N5 `rule_excluded` accepts any collection, N6 verdict vocabulary unchecked, N7 name bound off by one, N8 excerpt units unchecked, N9 non-mapping unchecked, N10 render codec error leaks, N11 planner sentences not replaced, N12 reply prompt allows C1. One earlier survivor (the redundant plan walk) led to removing that code.

**Configuration audit (delta).**

| Value or behavior | Path | Validation / test | Class |
|---|---|---|---|
| Concept name length 200 | source literal `_MAX_NAME_CHARACTERS` | refusal at 201, ok at 200, mutant N7 | protocol-bound (label, not description) |
| Text classes (controls, invisible, surrogates) | `_text_is_safe` | per-field tests, properties, N1, N2, N3, N12 | safety-bound |
| Planner sentence replacement | `_PLANNER_*_SENTENCE` | test, N11, guard raises on drift | artifact-bound |
| `max_atomic_excerpt_units` | build argument | refusal test x2 modes | configurable (caller value) |
| `rule_excluded` type | argument | refusal and accept tests, N5 | safety-bound |

No new profile key and no `defect` literal.

**Handoff.**
- **Current status:** all findings of both reviews fixed; committed state below; the two named pre-existing config-effect failures remain.
- **What was already done:** everything above; scratch `.tmp/mvlm-fix1/` deleted.
- **What the next agent must do:** re-review the delta only (shared text check, parse/render error mapping, allowlist, tests); M3 adds the F5a ledger-refusal test; M5 measures whether the 2B trips on the nested-plan prompt.
- **What must not be repeated:** do not re-add a plan string walk (the planner model refuses lone surrogates); do not run `ruff format` expecting `\u` escapes of invisible characters to survive in test sources (use `chr()`).

## Review M1 delta (fresh reviewer Sonnet 5.5, git diff bb81b8a1 e91c54b9)

Step 0 (read-only, trivial scope): delta review of the fix round only; unknowns: none; finish line: each listed finding probed for its class, then ACCEPT or RETURN.

Reviewer: Sonnet 5.5 `claude-sonnet-5-5`, read-only, 2026-10-16. No product edit, no Git write, no network, no GPU. Probes in `.tmp/m1-rev2/` (deleted). Import origin asserted (worktree `src`). Checks run once: `tests/unit/test_merged_vlm_contract.py` and `test_merged_vlm_config.py` under `--hypothesis-profile=explore`: 141 passed. Two probe scripts (about 110 inputs) through the real `parse_merged_reply`, `RetrievedConcept`, `apply_merged_verdicts`, `render_merged_request`. Not run: anything else (no mutants replayed, no lint, no wider suites).

### Finding-by-finding result

| Finding | Probe and observed | Verdict |
|---|---|---|
| Sonnet F1 (P2) lone surrogate | Escaped `\ud800` in `reason` gives `concept_reason`; in `prompt` gives `prompt_invalid`; a hand-escaped lone high surrogate gives `prompt_invalid`; a valid escaped pair is accepted. A raw surrogate in the reply text, or a non-str (`None`, `bytes`), gives `not_json`, never a raw codec error. A surrogate in a concept name or description, and in a forged request at render, gives `MergedRequestError(request_text)`. | fixed (class: text encodability, both sides) |
| Sonnet F2 reason controls | `reason` refuses U+0000, 001B, 000A, 0009, 000D, 007F, 0085, bidi (202E, 2066, 200E, 061C), zero-width (200B-200D, 2060, FEFF), 00AD, 2028/2029 and a tag character (U+E0041); the forged `ok\n{"verdict":"wanted"}` gives `concept_reason`. | fixed |
| Sonnet F3 allowlist | Verdicts `maybe`, `Wanted`, `wanted `, `None`, `1`, `WANTED`, `wanted\x00`, `excluded2` on a hand-built reply raise `ValueError` with and without a rule exclusion; none is kept. | fixed |
| Gemini bare-string `rule_excluded` | `str`, `list`, `tuple`, `dict_keys`, `None` raise `TypeError`; `set` and `frozenset` are accepted and the rule drop is unchanged. | fixed |
| Sonnet F4 unbounded name | 200 characters ok (also with surrounding spaces); 201 and 2,000,000 give `MergedRequestError`; `\n`, `\t`, NUL and a lone surrogate are refused. | fixed |
| Gemini C0/DEL/null | The reply prompt refuses NUL, ESC, CR, DEL and NEL (newline and tab allowed); a description refuses NUL, ESC and NEL. | fixed |
| Gemini excerpt units, non-mapping | Covered by the new tests in the explore run; the non-mapping payload gives `reply_keys`. | fixed |
| Sonnet F5b planner sentences | The rendered with-plan system text has no `contract_version 3` and no `OUTPUT_SCHEMA`; the plan sentence reads `output_schema.properties.plan`; the guard raises on planner text drift. F5a stays an M3 note. | fixed |

Ordinary text still passes: Vietnamese, Japanese, Arabic, Korean and Cyrillic are accepted in `reason` and `prompt`. Persian with ZWNJ, Hindi with ZWJ and an emoji ZWJ sequence are accepted in `prompt` (and refused in `reason`, which is English by contract).

### Findings (none blocking)

| # | Sev | Where | Note |
|---|---|---|---|
| D1 | P3 | `merged_vlm_contract.py` `_MAX_NAME_CHARACTERS` | A 200-character name cap is a source constant classified `protocol-bound`. It is a refusal bound on a label, not a safety invariant, so it is the one literal closest to the section 5 "limit" wording. Today's value is plausible; a profile key is the strict reading. Residual: the PM keeps it as classified or moves it to `merged_vlm` in M2. |
| D2 | P3 | `_text_is_safe` for a name | A name allows U+2028/2029, and a name of only U+200B passes `strip()`. The name is serialized as JSON data, so no structural effect; "one line" is slightly weaker than documented. |
| D3 | P3 | reply `prompt`, `invisible=True` | Bidi controls and tag characters (U+E0000 range) are accepted in the model-written prompt by design (the joiners must pass). They are not a verdict path. A later hardening could refuse only the tag block and bidi overrides. |
| D4 | note | `build_prompt_envelope` (outside the delta) | A lone surrogate in a user prompt raises a raw `UnicodeEncodeError` in the envelope builder (`prompts.py:237`) before the merged contract is reached; the contract's own check only covers a tainted envelope. The M2/M3 caller must treat it as a refusal. Pre-existing, not in the delta. |

### Coverage table

| Dimension | Result |
|---|---|
| Lone surrogate (raw, escaped, reply, request, render) | clean |
| `reason` controls, bidi, zero-width, separators | clean |
| Reply `prompt` controls; joiners and scripts | clean (joiners kept) |
| Verdict allowlist, `rule_excluded` type | clean |
| Name bound and one-line check; description controls | clean (D1, D2 are P3) |
| Planner-sentence replacement and drift guard | clean |
| Regression in the changed lines (`_text_is_safe`, parse/render mapping, `Set` signature, docs mirror) | none found; 141 tests pass under explore |
| Docs (`merged-vlm.md`) vs code | consistent (mirror test passes) |
| Lifecycle, GPU, concurrency | not applicable |

No P0, P1 or P2 in the delta.

**Verdict: ACCEPT.**

## M2 (plan, head 517fe26a)

Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16. Step 0 only: no product edit, no Git write, no network, no GPU, no paid call. Read: this file (Step 0, M1 report, both M1 reviews), the M1 contract, the edit reference stage and evidence, the generation retrieval, bundle and verification code, the concept decision and negation code. Decisions 406 (the VLM judges negation in every language; frozen rule tables; no new per-language rules) and 407 (10 examples approved; text-only merged call) apply. Everything stays behind `merged_vlm.mode: off`; the call itself is M3, routing and the Claude role are M4.

### 1. Code map (file:line, this worktree)

| Piece | Where | M2 use |
|---|---|---|
| Input and decision types (M1) | `merged_vlm_contract.py:216` `RetrievedConcept`, `:301` `ConceptJudgement`, `:308` `MergedReply` (`sha256`), `:318` `ConceptDecision` (`keep`, `drop_code`, `rule_disagrees`), `:643` `apply_merged_verdicts`, `:696` `kept_concept_ids` | reused unchanged; M2 consumes `ConceptDecision` |
| Rule net sources that exist | `concept_decision.py:196` `AcceptedConcept` (span), `:207` `VetoedMention` (per concept), `:280` `decide_concepts`; `concept_mentions.py:271` `ExcludedSpan`; `negation_checks.py:373` `structural_check` (plan-wide `passed`/`failed`, **not per concept**); edit `auto_reference_keywords.py:197-201` `AutoExcludedRequirement` (reasons `auto_reference_evidence.py:68`); generation `generation_retrieval.py:472` `_negated_texts`, `:522` `_overlaps_negated`, `GenerationExcludedRecord` `generation_references.py:201` | the per-concept rule verdict is an **input** (question 2); no new rule |
| Edit stage | `auto_reference_stage.py:201` `run` (explicit refs `:215`; keyword extraction `:243`; retrieve/frozen `:271-277`; resolutions `:282`; audit `:299-340`; `plan_reference_edits` `:363`; evidence build `:381`; result `:449`); `_use_frozen:530` | M2 inserts one optional step between the resolutions and the audit |
| Edit evidence | `auto_reference_evidence.py:364` `AutoReferenceEvidence` (optional `negation_judgement:395` with `exclude_if None`, so off-mode bytes do not change; validator `:457` is the precedent for binding verdicts to outcomes); `:148` `AutoKeywordOutcome`; `:44` `DecisionReason` + `_NO_REFERENCE_REASONS:100`; `:118` cap constants; `:618` `cap_reasons_for` (the evidence validator `:451` demands the exact cap set) | new optional `merged_concepts` field, new no-reference reason, new cap reason |
| Edit reply storage | `auto_reference_artifacts.py:57` `ReplyStage`, `:70` `StoredReply` (closed stage literal) | one new stage `merged_vlm` (reply text kept as a job artifact) |
| Editor overlay | `AutoReferenceOverlay:520` is computed per route from the frozen service bundle (`editor_entries`); the service bundle bytes and `bundle_sha256` are never rewritten | a dropped concept is a **keyword-level** `no_reference` decision, not a bundle edit |
| Generation bundle | `generation_retrieval.py:606` `retrieve_generation_references` (frozen outcome `:187`), `_body:717`; `generation_references.py:318` `GenerationReferenceBundleBody` (`keywords:343`, `excluded:344`, `references:345`, `allocations:346`, `reference_verification:350` with `exclude_if None`, `_validate_bindings:400`, `_validate_verification:441`), `AllocationOutcome:73`, `VERIFICATION_DROP_OUTCOMES:91`, `CAP_REASONS:127`, `REFERENCE_VERIFICATION_UNAVAILABLE:100` | new optional `merged_concepts` record; new allocation outcomes; new cap reason |
| Precedent to copy | `generation_reference_verification.py:194` `verify_generation_references`, `:249` `apply_reference_verdicts` (rebuild body, drop, renumber 1..N, `retrieved_bundle_sha256`; an unavailable call drops all and adds a cap); runtime `generation_pipeline_runtime.py:484` `verify_references` | M2 applies the concept decisions the same way, before image verification |
| Callers | edit: `correction_gate.py:598` (stage call); generation: `generation_pipeline_runtime.py:436-480`, `:484` | **not touched** (M3) |
| Concept ids in the product | `concept_id_for` in the knowledge import (`knowledge_infor_import.py`); **no bundle record, keyword or reference carries a concept id today** (grep of `knowledge_auto_bundles.py`, `generation_references.py`, `auto_references.py`) | a binding is needed (question 1) |

### 2. Design

**Fail-closed invariant (decision 130).** *A reference survives only if its concept is bound, the rule net does not exclude that concept, and the VLM verdict is exactly `wanted`; every drop is recorded with its reason.* Consequences, each tested: an unbound reference (no concept in the binding) drops as `concept_unbound`; a reference bound to several concepts survives only if all of them are kept; an unavailable, refused or malformed merged reply drops every reference as `merged_vlm_unavailable` (`parse_merged_reply` raises, so no verdict exists); `unclear` drops and is never a job cap; a schema-valid reply alone keeps nothing; a verdict row for a concept the request did not hold is refused (`apply_merged_verdicts` already raises).

**New module `merged_vlm_references.py`** (pure functions, no I/O):
1. `ConceptBinding`: `concept_id -> requirement ids` (edit) or `-> record ids of the frozen service bundle` (generation), plus the inverse used to find the concepts of a reference. Built by the caller (M3 or the retrieval wiring); M2 tests build it by hand. An ambiguous binding (a requirement or a record claimed by two concepts) is not guessed: it drops (`concept_binding_ambiguous`).
2. `RuleNetInput`: `Mapping[concept_id, RuleReason]` (closed code set: `vetoed_mention`, `excluded_span`, `ledger_negative`, `structural_failed`; adapters for the three sources that exist). An absent id means `passed`. It is converted to the `Set[str]` that `apply_merged_verdicts` takes, and the code is kept in the evidence row.
3. `MergedConceptEvidence` (pydantic, `extra=forbid`, frozen), the evidence-row schema:
   - record: `contract_version` (`merged-vlm-v1`), `template_id`, `template_sha256`, `request_sha256` (the original prompt sha, as the verification record), `ledger_sha256`, `render_sha256` (`RenderedMergedRequest.sha256`), `response_schema_sha256`, `status` (`applied` | `unavailable`), `failure` (closed code or null), `model` (string or null), `route` (`local` | `claude` | null, passed by the caller; routing is M4), `calls`, `reply_sha256s`, `retrieved_bundle_sha256` (generation: the bundle before drops), `rows`.
   - row, one per sent concept in request order: `concept_id`, `rule_verdict` (`excluded`|`passed`), `rule_reason` (code or null), `vlm_verdict` (`wanted`|`excluded`|`unclear`|`unavailable`), `reason` (English, at most `max_reason_characters`, text-safe as in the contract; null when unavailable), `keep`, `drop_code` (`both_excluded`, `rule_excluded`, `vlm_excluded`, `vlm_unclear`, `merged_vlm_unavailable`; references add `concept_unbound`, `concept_binding_ambiguous`), `rule_disagrees`, `bound` (the requirement ids or the `(reference_asset_id, blob_id)` pairs it governs).
   - model validator (allowlist, as `_validate_negation_judgement:457`): `keep` iff `rule_verdict == passed and vlm_verdict == wanted`; `unavailable` rows exist only in an `unavailable` record and then all rows are dropped; an `applied` record has `calls >= 1`, a bound reply digest and a model; the row set equals the request's concept set with no repeat.
4. `apply_concepts_to_keywords(...)` (edit) and `apply_concepts_to_bundle(...)` (generation) return the new decision plus the evidence; no network, no hidden defaults.

**Edit (`auto_reference_stage.py`).** `run` gets one optional argument `merged: MergedConceptInput | None = None` (decisions, evidence record, stored reply). `None` leaves every byte unchanged (golden digests stay). With it, after `resolutions` and before the audit: a keyword whose bound concept is dropped for `excluded`/`unclear` becomes `decision no_reference` with a new `DecisionReason` `concept_not_wanted` (added to `_NO_REFERENCE_REASONS`, kept out of `CAP_REASON_BY_DECISION`, so it never caps), and it is **not audited and not sent**. An unbound keyword or an unavailable call becomes `text_only` `merged_vlm_unavailable` / `concept_unbound`, which caps (new `CAP_REASON_BY_DECISION` entries) because a requested reference silently vanishing must reach review (question 3). `evidence.merged_concepts` carries the record; the evidence validator binds each dropped row to the keyword outcome it produced (as `negation_judgement` does), and `cap_reasons_for` stays exact. The reply is stored as `StoredReply(stage="merged_vlm")` before the evidence names it.

**Generation (bundle).** `apply_concepts_to_bundle(bundle, decisions, binding, ...)` rebuilds the body like `apply_reference_verdicts`: a dropped reference leaves `references` (renumbered 1..N), its `sent` allocation becomes `dropped_concept_excluded` | `dropped_concept_unclear` | `dropped_concept_unbound` | `dropped_concept_unavailable`; keywords stay `matched`; `merged_concepts` is added with `retrieved_bundle_sha256` of the pre-drop bundle; an unavailable call adds cap `merged_vlm_unavailable` (as `reference_verification_unavailable` works). `_validate_bindings` gains the matching rule (a sent reference needs a `keep` row for every concept bound to it; a concept drop needs its allocation outcome). A bundle that already carries `merged_concepts` is refused (applied once), and `verify_generation_references` runs on the kept set afterwards (its `keep` rule is untouched).

**Configuration impact.** None: no new profile key. The concept cap, the reason bound and the deadlines already exist in `merged_vlm` (M1). The drop-versus-cap choice for `unclear` is the brief's fixed semantics (a dropped `unclear` reference is a no-cap drop, like `unknown` in decision 286c) and stays a code-owned protocol rule, not a profile pass policy, unless question 3 says otherwise. New literals are classified in the audit: reason codes and outcomes `protocol-bound`, the cap reason strings `safety-bound`. The `merged_vlm` keys remain unread by `src` until M3 (`known-defect:R3-MERGED-VLM` rows stay).

### 3. Test plan (CPU, doubles only; a double is never model evidence)

The decision-407 examples, each as a double reply through contract parse, rule input, application, evidence validation and (where stated) the edit stage and the generation bundle:

| # | Test | Asserted |
|---|---|---|
| 1 | edit, `Cho bé cầm một tô phở`, `pho_bo` wanted | reference kept, keyword stays on the `reference_edit` path, no cap, row `keep` |
| 2 | edit, `...nhưng không đội khăn đóng`; `ao_ngu_than_nam` wanted, `khan_dong` excluded and the rule net also excludes | `both_excluded`, keyword `no_reference/concept_not_wanted`, `ao_ngu_than_nam` reference kept; the row holds both verdicts |
| 3 | generate, English synonym (no keyword in the text), `pho_bo` wanted | kept through the concept binding, not through a keyword match |
| 4 | generate, `Ha Long Bay without any boats`; `Vinh_ha_long` wanted, `Hon_trong_mai` unclear | `Hon_trong_mai` dropped (`vlm_unclear`), no cap; a test that image verification still runs on the kept reference and can add `drop_conflict` (the limit Step 0 names) |
| 5 | generate, `Phở bò, chua hành`; `c2` unclear | dropped, no cap, never kept |
| 6 | generate, Thai replace; cat excluded, dog wanted | cat dropped, dog kept |
| 7 | generate, Chinese four concepts; Japanese twin | two kept, two `vlm_unclear`; both Japanese kept |
| 8 | edit, unaccented messy; rule net silent, VLM excluded | row `rule_verdict passed`, `vlm_verdict excluded`, `vlm_excluded` |
| 9 | edit, a fallback reply (route `claude`, other model id) | same application; evidence keeps model and reply digest; the routing itself is `not_run` (M4) |
| 10 | edit and generation, budget refused / outage | `unavailable` record, every reference dropped `merged_vlm_unavailable`, cap present, job not blocked, never a pass; blocking on the planner is M3 |

Plus:
- **Replay of the 92 frozen spike cases** (sha pinned) through request, double, parse, rule input, application, then both reference paths on a synthetic one-reference-per-concept fixture: the oracle keeps exactly the gold `wanted` concepts; the `wrong` double keeps every excluded concept alone, and the rule net on the gold excluded set drops them; edit-mode and generation-mode variants; evidence validates and round-trips.
- **Truth table** 2 rule x 4 VLM verdicts (including `unavailable`) x bound/unbound/ambiguous.
- **Hypothesis (decision 130, `ci`; `explore` for hunting):** for any binding, rule subset and verdict vector the surviving reference set is exactly `{bound, rule-passed, wanted}`; unbound and ambiguous references never survive; evidence JSON round-trips and the digest is order-stable; an arbitrary mutated row (flipped `keep`, changed code, swapped reply sha) is refused by the validator.
- **Byte stability:** with `merged=None` (edit) and without `merged_concepts` (generation bundle) the evidence digest and the nine pinned profile digests are unchanged (golden test).
- **Binding and lifecycle:** a double apply is refused; a bundle with a forged `keep` for a dropped reference is refused; the stored reply digest equals the evidence digest; no file, process or model is touched.
- **Mutation (decision 110):** 3-10 mutants on the changed lines: the `keep` conjunction in the evidence validator, an unbound reference kept, `unclear` capping, `unavailable` keeping, renumbering off by one, the allocation outcome mapping, a double apply allowed.
- **Gates at the end:** ruff check and format, flake8, mypy on win32 and linux, focused tests through the slot limiter (`-n 2`); no full suite.

### 4. Open M1 notes carried

- D4 (a lone surrogate in a user prompt raises a raw `UnicodeEncodeError` at `prompts.py:237`) is an M3 caller refusal; M2 receives an envelope. F5a (an untrusted merged plan is refused at the ledger) is an M3 test.
- D1 (200-character name cap) stays as the PM classified it.
- The 5 pre-existing test failures stay out of scope.

### 5. Questions (ranked; my default applies if unanswered)

1. **Concept-to-reference binding.** No bundle record, keyword or reference carries a concept id today, and concept retrieval has no product caller. *Default:* the caller supplies a `ConceptBinding` (edit: concept to requirement id, so a drop is keyword-level and never edits the hash-bound service bundle; generation: concept to record ids of the frozen bundle). Anything unbound or claimed by two concepts drops and is recorded. No adapter on today's keyword retrieval, no guess from names.
2. **Per-concept rule net.** `structural_check` is plan-wide and retrieval windows never touch excluded spans, so no existing function says "concept X is rule-excluded". *Default:* a closed per-concept input (`vetoed_mention`, `excluded_span`, `ledger_negative`, `structural_failed`) built by the caller; M2 adds thin adapters only for what exists (`VetoedMention`, `AutoExcludedRequirement`, `GenerationExcludedRecord`) and no new rule (decision 406). `structural_failed` is supplied per concept by the caller, never applied to all concepts of a prompt.
3. **Cap versus drop.** `excluded` and `unclear` drop with no cap (like `unknown`, 286c). For `unavailable` and `concept_unbound`, does a lost reference cap the job at NEEDS_REVIEW? *Default:* yes, a new cap reason `merged_vlm_unavailable` (the job runs text-only, is never blocked and never passes on schema alone). If you prefer no cap for unavailable, it is a one-line change, but a requested reference then vanishes without review.
4. **Evidence placement and version.** *Default:* an optional `merged_concepts` field on `AutoReferenceEvidence` and on the generation bundle body, omitted when absent (as `negation_judgement` and `reference_verification`), so no schema version bump and every off-mode byte and the nine pinned digests stay; one new `ReplyStage` `merged_vlm`.
5. **Scope of the stage change.** *Default:* `AutoReferenceStage.run` gets one optional `merged` argument (None = unchanged) and the generation side gets one pure function; `correction_gate` and the runtime are not wired (M3). When `merged` is given while `negation_judgement.mode == "vlm"`, the stage refuses the combination (the two judges must not both decide); the profile-level exclusion is validated in M3.

### M2 progress log (in flight; the final report replaces it)

- PM answers: all 5 defaults accepted. Notes: Hypothesis "a reference survives only with exactly one bound concept whose final verdict is wanted"; a failed merged call in M3 also means no plan, so the job ends `planner_incomplete` (example 10), kept distinct from `merged_vlm_unavailable` in the record; `merged_concepts` is inside the evidence digest and one changed verdict changes it; Gemini pre-mortem at `.tmp/agy-work/merged-vlm-m2-pm/REVIEW.md` (read; map in the final report); source must not add a refusal of `merged_vlm.mode: on` (the M1 validator gate stays untouched until M3).
- Done (source): `merged_concept_evidence.py` (row and record models, `target_outcome`), `merged_vlm_references.py` (`ConceptBinding`, `MergedCallResult`, `MergedConceptInput`, `build_merged_evidence`, `build_merged_input`, `apply_concepts_to_bundle`, thin rule-net adapters), `auto_reference_evidence.py` (4 decision reasons, `merged_concepts` field and validator), `auto_reference_synthesis.py` (`PlannedKeyword.concept_drop`), `auto_reference_stage.py` (`merged` argument), `auto_reference_artifacts.py` (`merged_vlm` reply stage), `reviewed_authorizations.py` (stored merged replies verified), `generation_references.py` (5 allocation outcomes, 3 cap reasons, `merged_concepts` field, validator, `frozen_bundle_withheld`).
- Done (tests): `tests/unit/test_merged_vlm_references.py` and `tests/unit/test_merged_vlm_references_premortem.py`; lint, format, flake8 and mypy (both platforms) clean on the changed files. Finished: see the M2 report below.

### M2 pre-mortem map (Gemini catalogue `.tmp/agy-work/merged-vlm-m2-pm/REVIEW.md`)

`F1` = `tests/unit/test_merged_vlm_references.py`, `F2` = `tests/unit/test_merged_vlm_references_premortem.py`.

| Class | Item | Status | Test or reason |
|---|---|---|---|
| 1 identity | 1.1 several references of one concept | covered | F2 `test_all_references_sharing_concept_id_drop_when_concept_excluded_or_unclear` (1-4 references x 3 verdicts); F1 bundle tests |
| 1 | 1.2 permuted reply | covered | F2 `test_a_permuted_reply_binds_verdicts_by_concept_id_not_by_position` (alien, repeated, missing id: whole refusal) |
| 1 | 1.3 unregistered reference or concept | covered | F2 `test_unregistered_reference_concept_id_fails_closed` |
| 1 | 1.4 stale verdict after a retry | covered for M2 | F2 `test_retry_invalidates_concept_verdicts_when_the_prompt_changes` (the record binds prompt, ledger, render and bundle digests; M2 has no cache); a real retry loop or cache is deferred to M3/M4 (no such code exists yet) |
| 1 | edit and generation parity | covered | F2 `test_edit_and_generation_reference_stages_agree_on_concept_verdicts` |
| 1 | identifier normalization | covered | F2 `test_identifiers_are_compared_exactly_without_case_slug_or_unicode_folding` |
| 1 | Property 1 | covered | F1 `test_a_reference_survives_only_with_exactly_one_bound_wanted_concept`, `test_the_bundle_keeps_exactly_the_references_the_survival_rule_keeps` |
| 2 negation | Ex 8, 5, 6, 7, 4 | covered | F1 `test_the_approved_examples_through_contract_rule_net_and_evidence` (9 cases), stage tests `..._examples_4_and_5`, `..._example_2` |
| 2 | scope isolation between coordinate concepts | covered | F2 `test_negation_scope_isolation_does_not_bleed_to_coordinate_concepts` |
| 2 | double negation, weak small-model syntax | deferred (M5) | needs a live model; doubles cannot measure it |
| 2 | Property 2 | covered | F2 `test_an_unclear_verdict_never_keeps_whatever_the_rule_net_says`. The catalogue says `vlm_unclear` always; the M1 contract gives `rule_excluded` when the rule net also excludes, so the test asserts that order |
| 3 evidence | complete drop accounting | covered | F2 `test_every_dropped_reference_has_a_verifiable_evidence_row_with_its_exact_drop_code` |
| 3 | contradictory states | covered | F2 `test_row_invariants_reject_every_contradictory_state` (exhaustive 2x2x4x2x6x2 product, exactly 8 consistent rows) and F1 `test_a_forged_evidence_record_is_refused` (29 forgeries) |
| 3 | rule disagreement | covered | F1 `test_the_rule_net_drops_a_concept_the_vlm_wants_and_records_the_disagreement`, F2 `test_the_rule_disagreement_is_recorded_on_the_edit_stage_too` |
| 3 | reply digest over raw bytes; template identity | covered | F2 `test_the_reply_digest_binds_the_raw_transport_text_not_a_reserialization`; F1 `test_the_evidence_contract_version_is_the_wire_contract_version` |
| 3 | Property 3 | covered | F1 `test_a_reference_survives_only_with_exactly_one_bound_wanted_concept` (round trip), F2 row product |
| 4 failure | outage, malformed (11 kinds), partial set | covered | F2 `test_a_vlm_outage_drops_all_references_without_blocking_the_job`, `test_a_malformed_reply_drops_all_references_and_records_the_closed_failure_code` (all 11 kinds, both paths, caps, job not blocked) |
| 4 | timeout abort, GPU lease release, retries | deferred (M3) | call path; M2 only fixes the result shape (a failed call is a closed failure code) |
| 4 | escalation budget refusal, `planner_incomplete` | deferred (M3/M4) | M2 records `merged_vlm_unavailable` and the cap; the planner block belongs to M3 (PM note: a failed call also means no plan) |
| 4 | mode `off` unchanged | covered | F1 `test_without_the_merged_input_the_edit_evidence_is_unchanged`, F1 bundle digest test, pinned profile digests (`test_auto_reference_off_golden`) |
| 4 | Property 4 | covered | F2 `test_any_failure_code_leaves_no_surviving_reference` |
| 5 image verification | Ex 4 boat conflict, order, no resurrection, distinct drop reasons | covered | F2 `test_a_wanted_concept_does_not_bypass_the_downstream_image_verification_example_4`, `test_a_dropped_concept_never_reaches_the_image_verifier`, `test_an_image_keep_cannot_override_a_concept_exclusion`; F1 `test_the_merged_step_runs_once_and_before_the_image_verification` |
| 5 | Property 5 | covered | F2 `test_a_reference_is_in_the_final_bundle_only_with_concept_wanted_rule_passed_image_keep` |
| 6 labels | keep flag, unclear, schema-valid, degraded is not a pass | covered | F2 `test_the_caller_reads_the_keep_flag_never_the_rule_verdict_alone`, `test_a_schema_valid_reply_with_only_unclear_or_excluded_keeps_nothing`, `test_an_outage_or_exhausted_escalation_is_never_a_clean_pass` |
| 6 | Property 6 | covered | F1 survival property (`keep` row = wanted and rule passed) and F2 row product |
| 7 concurrency | opposing jobs, frozen structures, checkpoint, cancellation | covered | F2 `test_concurrent_jobs_with_conflicting_verdicts_do_not_leak_state` (threads; the functions are pure), `test_concept_and_reference_data_structures_are_strictly_frozen`, `test_a_checkpoint_round_trip_revalidates_every_decision_invariant`, `test_a_cancelled_stage_does_not_call_the_audit_with_a_merged_input` |
| 7 | asyncio cancellation releasing VLM resources | deferred (M3) | M2 holds no VLM resource |
| 7 | Property 7 | partly covered | the threaded test compares concurrent with sequential output; a full asyncio job comparison is M3 |
| 8 configuration | profiles keep `mode: off`, missing keys, overrides | covered by M1 | `test_merged_vlm_config.py` (`test_every_committed_profile_declares_the_complete_block_with_mode_off`, refusal and override tests). Per PM note, M2 adds no source refusal of `mode: on`; the M1 validator gate stays until M3 |
| 8 | no source ceiling | covered | F2 `test_the_record_bounds_have_no_source_ceiling_for_profile_values` (300 concepts, 5,000-character reasons) |

## M2 report (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `517fe26a`, not committed)

**Result.** The merged verdicts now decide which references survive, on the edit side (stage) and the generation side (bundle), behind the optional `merged` input. Mode stays `off` everywhere; nothing calls the VLM (M3). A reference survives only with exactly one bound concept, no rule exclusion and the VLM verdict `wanted`; every drop is a recorded row. No Git write, network, GPU or paid call.

**Changes.**
- New: `merged_concept_evidence.py` (row and record models, `target_outcome`, drop codes), `merged_vlm_references.py` (`ConceptBinding`, `MergedCallResult`, `MergedConceptInput`, thin rule-net adapters, `build_merged_evidence`, `build_merged_input`, `apply_concepts_to_bundle`).
- Edited: `auto_reference_evidence.py` (4 decision reasons, caps, optional `merged_concepts` + validator), `auto_reference_synthesis.py` (`concept_drop`), `auto_reference_stage.py` (`merged` argument; refuses the negation judge and a foreign ledger/prompt; a dropped keyword is never audited), `auto_reference_artifacts.py` and `reviewed_authorizations.py` (stored `merged_vlm` replies verified), `generation_references.py` (5 allocation outcomes, 3 cap reasons, optional `merged_concepts` + validator, `frozen_bundle_withheld` also withholds the frozen bundle after a concept drop).
- Tests: `test_merged_vlm_references.py`, `test_merged_vlm_references_premortem.py`; fixtures `tests/unit/test_generation_correction_adapter.py` (bundle double gets `merged_concepts=None`), `tests/unit/test_generation_references.py` (cap-reason set +3); ratchet `tests/support/config_effect_allowlist.py` (the `merged_vlm_contract` unreachable row and the three request-bound `known-defect` rows removed: the module is now reachable and those keys are read) and `docs/note/R3-config-effect-findings.md` (section updated, 5 rows remain).
- Off mode is byte-identical: optional fields use `exclude_if None`; the nine pinned profile digests and `test_auto_reference_off_golden` pass.

**Choices to review.**
- `merged_vlm_unavailable` caps the job (PM default 3). **M3 must also end such a job `planner_incomplete`** (a failed call returns no plan, example 10); M2 keeps the two reasons distinct in the record.
- With a rule exclusion and `unclear` together the contract's order gives `rule_excluded`, not `vlm_unclear` (the pre-mortem text says `vlm_unclear`; the test asserts the contract's order).
- Edit drops are keyword-level (the hash-bound service bundle is never rewritten); generation drops are reference-level and renumber 1..N like `apply_reference_verdicts`.
- Ambiguity: the PM note "source must not refuse `on`" is kept: M2 adds no refusal. M1's validator gate on `mode: on` remains until M3 and is untouched.
- Not provided: a `GenerationExcludedRecord` rule-net adapter (nothing produces that record yet; the closed per-concept input takes it).

**Checks (each once on the final bytes unless noted).**
- Neighbouring slot run (`test_slot`, `-n 2`, 50 files: merged_vlm, auto_reference*, auto_references, correction_negation_judgement, generation_reference*/retrieval*/correction_*, config_key_effect, json_depth, reviewed_authorization*): first run 2681 passed, 1 skipped, 9 failed (1521 s). Five of the 9 were mine (three causes) and are fixed: `test_config_key_effect` x2 (stale ratchet rows), `test_generation_correction_adapter` x2 (the `SimpleNamespace` bundle lacked `merged_concepts`), `test_generation_references::test_every_cap_reason_is_an_allowlisted_protocol_name` (3 new cap names). Rerun of those files plus the M2 and config files: 362 passed.
- Still failing, not caused by M2 (reasoned, not rerun on base): `test_auto_reference_authority.py::test_revocation_leaves_no_derived_candidate_bytes` x4. The test calls `CandidateCoordinator._persist_candidate` with `SimpleNamespace(_store=store)` as `self`, and `candidate_coordinator.py:3141` reads `self._recorded_reason_codes`; neither file is in the diff. Not fixed (outside M2). The M1-noted pre-existing failures (`test_sqlite_driver`, `test_vlm_diagnostic_config`, `test_config`) were not in this run's file set.
- Hypothesis (profile `ci`): the survival property (exactly one bound concept, no rule exclusion, verdict `wanted`), the bundle property, and the any-single-forged-field property. Not run: the `explore` profile.
- Replay: the 92 frozen spike cases through both reference paths with `MergedVlmDouble` (oracle keeps gold `wanted`; wrong double and outage drop as recorded). A double tests the application, not a model.
- Mutants (12, scratch copy, focused M2 tests, unmutated copy first passed): 11 killed on the first run (M1 ambiguous owner as one, M2 unbound kept, M3 unavailable falls to rows, M4 row `keep` not re-derived, M5 rule exclusion ignored in the drop code, M6 edit evidence skips the keyword outcome, M8 unavailable adds no cap, M9 dropped keyword still audited, M10 frozen bundle reused after an unavailable call, M11 unclear drop capped, M12 second application allowed). **M7 (bundle accepts a sent reference without a kept concept) survived**: no test forged a reference whose `record_id` differs from its sent allocation. Added `test_a_sent_reference_must_name_a_record_with_exactly_one_kept_concept`; M7 rerun: killed. The brief asked for 3-10; the extra two were cheap.
- `ruff check` (changed src, new tests, edited fixtures): "All checks passed!". `ruff format --check` on the 10 changed src/test files: "10 files already formatted"; on the 4 files edited after that: "4 files already formatted" (the allowlist file alone: "1 file already formatted"). `flake8`: no output. `mypy --platform win32` and `--platform linux` on the changed `src` files: clean before the last test-only edits; no `src` byte changed since. `mypy` on the test files reports hundreds of errors in unrelated test files (tests are not in the project's mypy scope).
- Not run: all live and paid calls, GPU, the asyncio full-job comparison, the retry/timeout/escalation/lease paths (M3/M4/M5).

### Configuration audit

No profile key is added; `merged_vlm.*` stays as audited in M1 (all 24 profiles `mode: "off"`). The three request-bound keys are now read by the evidence and bundle code through the contract; the five others remain `known-defect:R3-MERGED-VLM` until M3.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Merged step on/off | `merged_vlm.mode` | M1 `Literal`, `on` refused until M3 | all profiles `"off"` | M1 tests; the `merged` argument is optional, `None` leaves every byte unchanged (`test_without_the_merged_input_the_edit_evidence_is_unchanged`, bundle digest test) | configurable |
| Concept cap, description and reason length | `merged_vlm.max_concepts_per_call`, `description_max_characters`, `max_reason_characters` | M1 `StrictInt >= 1`; the evidence record stores `max_reason_characters` and checks every row reason against it | 8 / 600 / 160 | `test_the_record_bounds_have_no_source_ceiling_for_profile_values` (300 concepts, 5,000 characters), reason-bound forgery in `test_a_forged_evidence_record_is_refused` | configurable |
| Concept-to-reference binding | caller-supplied `ConceptBinding` | closed ids; unbound or two owners drop | n/a | `test_the_binding_and_rule_inputs_are_validated`, `test_unbound_and_ambiguous_keywords_drop_and_cap`, survival property | configurable (input, no source default) |
| Per-concept rule net | caller-supplied closed input (`vetoed_mention`, `excluded_span`, `ledger_negative`, `structural_failed`) | closed set, refused otherwise | n/a | `test_rule_net_adapters_are_thin_and_closed`, truth table | safety-bound (the rule net always applies, decision 406) |
| Cap on unavailable, unbound, ambiguous | cap reasons `merged_vlm_unavailable`, `concept_unbound`, `concept_binding_ambiguous` | validators re-derive caps from the rows | n/a | cap tests on both sides, M8 | safety-bound (never pass on schema alone); the three names protocol-bound |
| `unclear` drops with no cap | `vlm_unclear` / `concept_not_wanted` | derived, no switch | n/a | `test_an_unclear_concept_is_a_no_cap_drop_examples_4_and_5`, M11 | safety-bound (decision 286c) |
| Edit and generation reason or outcome names | `concept_not_wanted`, `merged_vlm_unavailable`, `concept_unbound`, `concept_binding_ambiguous`; `dropped_concept_*` outcomes | closed sets | n/a | `test_the_merged_drop_outcomes_are_exactly_the_closed_set`, cap-reason set test | protocol-bound |
| Row and bound-target limits | `MAX_MERGED_ROWS=1024`, `MAX_BOUND_TARGETS=4096` | record validators | n/a | forgery tests | protocol-bound (parser limits for stored evidence; far above the profile concept cap) |
| Contract version, template id and sha, `max_reason_characters` binding | `merged-vlm-v1`, `merged_vlm_v01` | digests checked | `prompts/vlm/merged-vlm.md` | `test_the_evidence_contract_version_is_the_wire_contract_version` | artifact-bound |
| Local attempts, deadlines, `candidate_check` | `merged_vlm.*` | M1 | M1 profiles | M1 tests | configurable; unread until M3 |

No `defect` literal remains in the changed path. The `explore` Hypothesis profile and live behaviour are `not_run`.

### Handoff

- **Current status:** M2 is implemented, linted and tested; uncommitted in the worktree. Remaining failures in the run: 4 pre-existing `test_auto_reference_authority` cases (not mine, reasoned) plus the M1-listed ones outside this file set.
- **What was already done:** the contract-level verdict application (M1); M2 adds the survival rule, evidence rows and drops on both reference paths, the digest binding, the ratchet bookkeeping, the pre-mortem tests (map above: covered, or deferred with a reason) and 12 mutants (all killed after one new test).
- **What the next agent must do (M3):** call the merged step from `correction_gate` and the generation runtime and fill `MergedCallResult`; a failed call ends the job `planner_incomplete` and also records `merged_vlm_unavailable` (two distinct reasons); read the five remaining keys and remove their `known-defect` rows; drop the M1 `mode: on` gate; add the `GenerationExcludedRecord` adapter when the generation rule net exists, the F5a untrusted-plan ledger test and the D4 lone-surrogate prompt refusal; the retry, timeout, lease and escalation tests deferred in the map; a full asyncio job comparison for Property 7.
- **What must not be repeated:** do not rewrite the hash-bound service bundle on the edit side (keyword-level drops); do not re-derive row `keep` in callers (read `keep`); do not add a source refusal of `on` or a source cap on a profile value; do not rerun the 50-file slot run in full (about 25 minutes) for a delta, rerun only the changed files.

## M2 review (fresh reviewer Sonnet 5.5, git diff 517fe26a e1ed7654)

Single pass, read-only on product code, no Git write, no network, no GPU. Probes in `.tmp/m2-rev/` (deleted). Commands through `test_slot`: changed tests + golden (`test_merged_vlm_references*`, `test_generation_references`, `test_generation_correction_adapter`, `test_auto_reference_off_golden`) 284 passed; Hypothesis `explore` on the six property tests 35 passed; my probes 56 + 24 (parity matrix) + 3 passed. The 4 `test_auto_reference_authority` failures were ignored as briefed.

### Findings (none blocking; no P0-P2)

| # | Sev | Where | Probe, observed vs expected |
|---|---|---|---|
| F1 | P3 | `merged_vlm_references.py:~330` (`outcome_of` keyed by `(asset, blob)` from `item.record_id` of the reference only) vs `generation_references.py:512` (validator checks every sent allocation's own `record_id`) | The allocator merges a second keyword into an existing reference by `reference_asset_id` (`generation_references.py:~815 try_send`, `prior`), keeping the first record's id while the second allocation keeps its own `record_id`. Probe: one reference shared by two keywords whose records are bound to `cat_c wanted` and `hat_c excluded`, `apply_concepts_to_bundle` raises `ValidationError: an allocation differs from its concept verdict` (same in the opposite order). Expected: a recorded drop (a shared reference survives only if every governing record is kept). Fail closed (no wrong survivor, nothing built) but an unhandled exception on a rare shared-asset input. Fix: derive the reference outcome as the worst over all its sent allocations' records and let the validator accept the drop outcome for each of them; or document and catch in M3. |
| F2 | P3 | `merged_vlm_references.py` `MergedCallResult.__post_init__` | `reply.judgements` are trusted: a `MergedReply` built by hand with `verdict wanted` but `sha256` of a stored reply that says `excluded` gives a row `wanted/keep=True` (probe `test_result_trusts_the_parsed_reply_object`). The registry (`reviewed_authorizations.py:1170`) checks the stored reply digest exists, not that the rows equal its parse. Same trust as the negation record, caller bug rather than outside attack. Hardening for M3: re-parse `replies[-1].content` against `rendered.request` and require equal judgements. |
| F3 | P3 | `docs/note/R3-config-effect-findings.md` M1 section, `config_effect_allowlist.py`, report audit row | The three request-bound keys leave `known-defect` because the scanner now sees `merged_vlm_contract.py` as served (imported by the stage). No served code builds `MergedVlmLimits.from_settings(...)`, so the profile values still change nothing until M3; "read on a served module path" overstates. The ratchet forces the row removal, so keep it, but reword the note and keep the three keys on the M3 list. |
| F4 | P3 | `merged_concept_evidence.py:~60` `MAX_MERGED_ROWS=1024`, `MAX_BOUND_TARGETS=4096` | Parser limits on stored evidence, classified protocol-bound. A profile `max_concepts_per_call` above 1024 would fail closed at evidence build (no source ceiling on the profile itself). `test_the_record_bounds_have_no_source_ceiling_for_profile_values` tests 300, so its name overclaims. Acceptable; M3 should keep the retrieval under it or raise it. |
| F5 | nit | `test_merged_vlm_references_premortem.py:575` | `..._is_never_a_clean_pass` asserts the caps, not the label. The label path is generic (`deliverable_label.py:311` any `cap_reasons` blocks `passed`; `auto_references.py:716` any cap forces NEEDS_REVIEW), so the claim holds; the name is stronger than the assertion. |

### Focus answers

1. **Survival allowlist: no bypass found.** Probes (all refused or dropped as expected): reference `record_id` swapped to a dropped record; sent allocation `record_id` swapped; unregistered `ghost-1` on reference and allocation; allocation outcome flipped to `sent`; a second kept row claiming the same record (ambiguous, both drop); a concept claimed twice on the edit side and the generation side (`concept_binding_ambiguous`, cap); target spelled `T-a`, `t-a `, `t‐a` (unbound). Near-miss verdicts, 14 variants (`Wanted`, `WANTED`, trailing and leading space, `\n`, `\x00`, Cyrillic а/т/е lookalikes, fullwidth w, zero-width, `kept`, `yes`, empty) are refused by `parse_merged_reply` (`MergedReplyError`), by the row model (`Literal`) and by `apply_merged_verdicts` for a hand-built judgement; a `str` subclass equal to everything cannot keep an `excluded` verdict. The only survival path is `target_outcome == "keep"`, and both validators re-derive it.
2. **Evidence.** Every drop has an evidence row or a derived outcome: rows for every sent concept, unbound drops are the keyword reason (edit) or the `dropped_concept_unbound` allocation (generation); a removed record, flipped row, hidden drop or false cap is refused by the validators. A row flip with a consistent body but the old `sha256` is refused by `validate_digest`; a reason or reply-digest change changes `AutoReferenceEvidence.sha256`. Mode off: the `merged_concepts` key is absent from the edit dump and the bundle dump, golden tests green. Residual: F2.
3. **Labels.** `merged_vlm_unavailable`, `concept_unbound`, `concept_binding_ambiguous` are caps on both sides; any cap blocks `passed` generically (`deliverable_label.py:311`, `auto_references.py:716`). `excluded`/`unclear` drop without a cap, as decided. An unavailable record with no matched keyword adds no cap (nothing to lose); the job-level block is M3 (`planner_incomplete`), as the report says.
4. **Edit vs generation.** Probe over rule x 4 verdicts (incl. unavailable) x owners one/none/two: same keep/drop decision, same cap set on both paths (24 cases). Both call `target_outcome`; the only divergence is F1.
5. **Pre-mortem map.** All 26 named tests exist; spot-read the outage, cancel, parity, identity and image-verification ones. The deferrals (retry/timeout/lease/escalation/asyncio, weak-model negation) have no code in M2, so they are valid. The `rule_excluded` versus `vlm_unclear` order note matches the contract.
6. **Configuration.** No new key, no source clamp on a profile value (F4 note). The M1 validator refusal of `mode: on` is an acceptable guard until M3 (nothing reads the call); `rule_net` and `binding` are required keyword arguments with no default, so the rule net cannot be silently off. See F3 for the ratchet wording.

### Coverage table

| Dimension | Result |
|---|---|
| Correctness, survival rule | clean (probes above) |
| Edge and failure paths | F1 (shared reference); other paths clean |
| Security, evidence binding | F2 (hardening) |
| Configuration audit | F3, F4 (wording and note) |
| Lifecycle, cleanup | clean (pure functions, no I/O, nothing started) |
| Tests | F5 (name); coverage of the map confirmed |
| Docs | F3 |
| Mode-off bytes | clean (golden, key absence) |

**Verdict: ACCEPT.** No P0-P2. F1 and F2 are for the PM to route to M3 (or a delta fix); F3 is a wording correction for the findings note.

## M3 (plan, base 6f3ccba3)

Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16. **Step 0 only**: no product edit, no Git write, no network, no GPU, no paid call. Read: this file (Step 0, M1/M2 reports and reviews), the M1/M2 modules, the planner service, gate, runtime assembly, generation stages, enhancer, editor compiler. Decisions 186, 236, 315, 406, 407 and R-261 apply. Scratch: `.tmp/mvlm-m3/` (one offline probe, deleted at handoff).

### 1. Research answered (items (a), (b) of M1; notes reused first)

| Item | Answer | Source / class |
|---|---|---|
| (a) Local grammar converter, nested `plan` | The pinned converter (`.cache/research/llama-b10883/json_schema_to_grammar.py`, sha `574c9571…b545`, canonical checkout) compiles the projected merged schema with a nested wire-v4 `plan`, the `concepts` id enum and the free `prompt` (44 grammar lines, 4,014 bytes; `plan`, `concepts`, `prompt` and a concept id appear in it). Probe `.tmp/mvlm-m3/probe_schema.py` on a 2-concept edit request. Structural evidence only, not a live llama.cpp qualification (N025 states the same boundary); the live 2B behaviour on the nested schema stays M5 | experiment (offline converter) |
| (b) Claude projection | `claude_schema.project_claude_response_schema` accepts the merged schema and drops `maxLength`, `minLength`, `maxItems`, `pattern`, `minimum`, `maximum`; no `minItems > 1` is left (the concepts array has `minItems = len(ids)`). N069 documents these API limits. **Belongs to M4** (the Claude role and client); M3 sends nothing to Claude. The local validator stays the authority for everything the projection drops | experiment + N069 (documented) |
| Reuse | N025 (wire projection), N029:99 (latency figures), N069 (Claude structured output) | existing notes |

### 2. Unknowns and failure modes

1. **Edit rewrite has no slot today.** The editor instruction is a deterministic template filled from an `EditRequest` that the audit plan produces (`edit_compiler.py:110`; `correction_composition.py:394-402` refuses an instruction that differs from `compile_edit_instruction(request)`). The merged call runs before the audit, so a VLM-written prompt needs a new plan-bound slot. Question 1.
2. **No product concept feed** (Step 0 question 2, M1-M4 builds against `RetrievedConcept`). The merged call needs concepts and a binding to requirement ids (edit) or service-bundle record ids (generation, known only after retrieval). Question 2.
3. **Order inversion on generation.** The pipeline runs planning, then retrieval from the ledger keywords, then enhancement (`generation_pipeline.py:3023, 3059, 3379`). Merged mode folds the plan and the rewrite into one call; retrieval from the ledger keywords and the M2 bundle drop stay where they are.
4. **Failure meaning.** A failed call has no plan only when a plan was requested (the structured ledger was not complete). Question 3.
5. **D4:** a lone surrogate in the user prompt raises a raw `UnicodeEncodeError` (a `ValueError` subclass) at `prompts.py:237 _enforce_input_limits`, before any merged code. Question 4.
6. **Pre-existing red tests** (not mine, from M1/M2 reports): `test_config_key_effect` x2 (`concept_model_pool`, `entailment_check`), `test_sqlite_driver`, `test_vlm_diagnostic_config`, `test_config`, `test_auto_reference_authority` x4. CI-FIX9 (`6bf874de`, in my base) may have fixed some; I run each changed-neighbour file once at the start and record the baseline before editing.
7. **Concurrency and lease.** The merged call replaces the planner call, so it must keep the planner's bounded admission (`max_concurrent_requests`, `max_queue_depth`) and lease the same planner-stage Qwen client (one load on 8 GB), and release it on cancel and timeout.
8. **Reply text leaks.** Reply text is untrusted data: closed codes only in errors and telemetry, never text.
9. **Profile digests.** The nine pinned profile digests move only if a profile changes. This plan adds no profile key (question 5), so none is re-pinned.

### 3. Questions (ranked; the default applies if unanswered)

1. **Where does a rewritten edit prompt enter the editor instruction?** *Default:* one new optional, bounded field `EditRequest.rewritten_intent` (plan-bound text, `None` leaves every byte of today's compile identical). Each compiler (Qwen indexed, Gemini, FLUX compact; `edit_compiler.py`, `reference_prompt_compiler.py:317/345/356`, `flux_correction_prompt.py`) renders it in one extra section after the required outcomes, below the code-owned preservation, image roles and permitted support. It is carried from the gate through the review bundle and `support_assembly.py:1909`. Fallback = `None` = the compiled instruction. Rejected: `transport_prompt` (`editor_contracts.py:540`, bypasses the code-owned preservation and role text). *Blast radius:* three compilers, the review bundle, the assembly; if you prefer, split this into batch M3b and let M3 deliver everything else (the edit rewrite is then validated, stored as evidence and reported `not_wired_to_editor`).
2. **Concept source.** *Default:* a typed seam `MergedConceptSource` (concepts for a prompt; binding and rule net for a bundle or ledger), injected at assembly. `merged_vlm.mode: on` without an injected source is refused at assembly with a setup error; there is no empty-source fallback and no adapter on today's keyword retrieval. The product source is the R3-CONCEPT-RETRIEVAL task. M3 and the tests use a labelled double.
3. **Structured-trusted ledger and a failed call.** *Default:* only a call that was asked for a plan ends the job `planner_incomplete` (detail `merged_vlm_unavailable:<code>`). If the structured ledger was already trusted (no plan requested) and the call fails, the plan stands: every reference drops as `merged_vlm_unavailable` (M2 cap), the prompt falls back to the compiled (edit) or plain (generation) prompt, and the job runs capped, never a pass. The two reasons stay distinct in the record and telemetry.
4. **D4 location.** *Default:* fix at the source, `prompts.py` `_enforce_input_limits` raises a plain closed `ValueError("prompt is not valid text")` (mode-independent, valid input byte-identical, test on all five `build_prompt_envelope` callers' refusal paths). Alternative: refuse only at the merged entry (mode off keeps the raw `UnicodeEncodeError`, which today's callers already catch as `ValueError`).
5. **Stage budget.** *Default:* derived, no new key: `local_attempts * local_timeout_seconds + escalation_timeout_seconds` plus the planner cleanup reserve (H200: 1 x 6.0 + 9.0 = 15.0 s plus reserve; 8 GB: 90.0 s). This reads `local_attempts`, `local_timeout_seconds` and `escalation_timeout_seconds` on a served path (all eight keys then have a reader, so the five `known-defect` rows go). Alternative: a new `deadlines.merged_vlm_seconds` key (24 profiles, nine digest re-pins).

### 4. Code map (file:line, this worktree)

| Piece | Where | M3 use |
|---|---|---|
| Contract (M1) | `merged_vlm_contract.py:332` `build_merged_request` (`plan_required`), `:467` render, `:548` `parse_merged_reply`, `:643` `apply_merged_verdicts`; `config.py:8466` `MergedVlmSettings`, `:8502` `refuse_unwired_mode` | called by the new service; the refusal validator is removed |
| Reference application (M2) | `merged_vlm_references.py:100` `MergedCallResult`, `:209` `build_merged_evidence`, `:279` `build_merged_input`, `:294` `apply_concepts_to_bundle`; edit stage `auto_reference_stage.py` `run(..., merged=)` | the service fills `MergedCallResult`; F1 at `:324`, F2 at `:116` |
| Planner (authority stays) | `requirement_planner.py:531` `plan`, `:687` structured shortcut, `:1082` `_attempt`, `:1227` `resolve_planner_payload`, `:1252` `ledger_from_planner_payload`, `:1317` `_trusted`, `:1689` `_review_ledger`; `requirement_ledger.py:900, 705, 960` | one new public function in `requirement_planner.py` builds a `RequirementPlanningResult` from a merged plan with the same calls, so source binding, coverage and `_trusted` stay in one module |
| Qwen lease pattern | `qwen_requirement_provider.py:60-152` (`AsyncQwenClientContext`, `request_inline_completion`, closed failure mapping); `requirement_runtime.py:241-271` (planner client context) | a `QwenMergedTransport` with the same lease, deadline and mapping, new transport seam |
| Edit gate | `correction_gate.py:252` ctor, `:293` plan call, `:300` `planner_incomplete`, `:598-662` `_run_auto_references` | new optional `merged` step replaces `planner.plan`; its result feeds `stage.run(merged=)` |
| Edit assembly | `requirement_runtime.py:341` planner, `:395` coordinator, `:429` `auto_reference_stage_from_settings` (negation judge `:486`) | compose the service when `merged_vlm.mode == "on"`; refuse without a source |
| Generation stages | `generation_pipeline_runtime.py:407` `plan`, `:453` `retrieve`, `:484` `verify_references`, `:692-770` prompt stage (enhancer `:717`); `generation_pipeline.py:3023` planning stage, `:3059` retrieval, `:3379` enhancement stage, `_stage` timeline `:2870-2905` | `plan` runs the merged call (held in `PlanOutcome`), the prompt stage checks the merged candidate, a new timed stage `merged_vlm` |
| Enhancer checks | `prompt_enhancement.py:830` `enhance`, `:1249` `_calls` (candidate branch `:1306-1355`), `:1357` `_candidate_ledger` | a new public `check_candidate(...)` reuses `image_index_refusal`, `_budget_refusal`, ledger check, `_record_composition`; `candidate_check` decides whether `_candidate_ledger` may call the VLM |
| Edit prompt | `edit_compiler.py:110, 152`; `reference_prompt_compiler.py:317/345/356/427`; `editor_contracts.py:508` `EditRequest`; `correction_composition.py:394`; `support_assembly.py:1909` | question 1 |
| Ratchet | `tests/support/config_effect_allowlist.py:1117-1148`; `docs/note/R3-config-effect-findings.md:396` | remove the `mode` gate row and the five `known-defect` rows; the service is imported from `requirement_runtime.py` and `generation_pipeline_runtime.py` (the entry-point imports) |
| M2 P3 sites | `merged_vlm_references.py:116, 324`; `merged_concept_evidence.py:66-67, 117, 166`; `docs/note/R3-config-effect-findings.md:398`; `tests/unit/test_merged_vlm_references_premortem.py` (`..._record_bounds_have_no_source_ceiling...`, `..._never_a_clean_pass`) | inputs 5, 6 |
| M1 notes | `merged_vlm_contract.py:87` `_MAX_NAME_CHARACTERS`, `:195` `_text_is_safe` | input 7 |

### 5. Design (new modules and the change set)

- **`merged_vlm_service.py` (new).** `MergedVlmTransport` Protocol (`complete(rendered, owner_run_id, timeout_seconds)` returning text, digest and model id; closed `MergedTransportError` codes) and `QwenMergedTransport`. `MergedVlmService.run(step)` builds and renders the request, calls up to `local_attempts` times inside the stage deadline (question 5), parses every reply with `parse_merged_reply`, and turns an accepted plan into a ledger through the planner function above. A reply whose plan is not trusted is a failed attempt (closed code `plan_untrusted`), never a ledger. Returns `MergedStepOutcome` (`MergedCallResult`, `ledger`, `prompt` decision, closed failure codes, `seconds`). It owns bounded admission with the planner's `max_concurrent_requests` and `max_queue_depth` (`PlannerBusyError` when full), cancels and releases the lease on cancel, timeout and error. Escalation hooks are M4: after the local attempts fail the outcome is `unavailable`.
- **Prompt decision.** Generation: `PromptEnhancer.check_candidate` with the profile `ledger_check`, the token budget, `image_index_refusal` and `compose` (roster). Edit: the same checks with the strict ledger equivalence, no roster. `candidate_check: structured_only` means an uncovered rewrite falls back (no second VLM call); `structured_then_vlm` lets the check call the VLM through the transport lease. A rejected prompt keeps the plan and the verdicts and uses the fallback prompt with a recorded reason (generation: `CAP_ENHANCEMENT_UNAVAILABLE` as today).
- **Edit.** `RequirementAuditCoordinator` gets an optional merged step. It replaces `planner.plan(...)`; a failed call that requested a plan blocks `planner_incomplete` with the review ledger and detail `merged_vlm_unavailable:<code>`. The M2 `merged` input is passed to `stage.run`. `rewritten_intent` per question 1.
- **Generation.** `plan` stage runs the merged call before the keyword set is built; a failed plan-requesting call returns the untrusted review ledger (cap `ledger_untrusted`, retrieval skipped, plain prompt, all references dropped as `merged_vlm_unavailable` in the record); retrieval is unchanged; `apply_concepts_to_bundle` runs after retrieval and before the image verification (M2 order); the prompt stage replaces the enhancer rewrite call. The pipeline timeline gets a `merged_vlm` stage entry; the job record gets `merged_vlm: {seconds, attempts, status, failure}`. Edit: `seconds` is an observation on the gate outcome, kept out of every digest.
- **Config.** All eight `merged_vlm` keys read on a served path; `refuse_unwired_mode` removed; cross-field validator in `RuntimeSettings`: `merged_vlm.mode: on` with `correction.references.negation_judgement.mode: vlm` is refused (the two judges must not both decide); source ratchet rows removed.

### 6. Fail-closed invariant (decision 130)

*A merged-derived artefact is used only if it passed the authority that owns it: a ledger only through `ledger_from_planner_payload` and `_trusted`; a prompt only through the enhancer's ledger, index and budget checks; a reference only through the M2 survival rule (bound, rule-passed, exactly `wanted`). Every failure, refusal, timeout, cancel, busy queue, malformed or untrusted reply, unknown verdict and missing source ends in exactly the outcome mode `off` produces on a planner or enhancer failure (`planner_incomplete`, `ledger_untrusted` cap, compiled or plain prompt) plus the recorded `merged_vlm_unavailable` reason, never an uncapped pass. The rule net has no off switch and can only add exclusions.*

### 7. Latency (decision 386: H200 full flow 40 s, hard limit 60 s)

All H200 numbers are reasoned, none measured. The merged call **replaces** the planner call (edit and generation), the enhancer rewrite call and, with `structured_only`, the candidate-ledger call (generation), and the keyword negation judge call (edit, mode `vlm`; refused together with `on`). It **adds** concept text to the input and verdicts plus reasons to the output. Local planner call: about 0.8-1.5 s with thinking off, 6.4-7.2 s with thinking on (N029:99, a planner-only output of about 1,100 tokens); the merged output (plan, up to 8 reasons of at most 160 characters, a prompt) is larger, so I reason 2-6 s local on the H200 and 5-10 s for one Haiku call (spike: 12-19 s for a 38-44 concept batch). Stage budget in the profile: 6.0 s local plus 9.0 s escalation = **15 s of the 40 s** target, leaving 25 s for retrieval, generation and verification. The stage is timed (generation timeline entry and job record; edit gate observation). Whether 6.0 s suffices for the local route is M5's first measurement; 8 GB (60 s plus 30 s) is reported, not gated.

### 8. Test list (CPU, doubles only; a double is never model evidence)

| Source | Tests |
|---|---|
| Examples 1-10 (decision 407) | Each runs the real service with `MergedVlmDouble` and a labelled `MergedConceptSource` double: **1** `Cho bé cầm một tô phở` (kept reference, rewritten edit prompt used); **2** the negation prompt (khan_dong dropped, both verdicts recorded); **3** English synonym generation (kept through the binding); **4** Ha Long (`unclear` dropped, no cap; image verification still runs on the kept one); **5** `Phở bò, chua hành` (`unclear`, no cap); **6** Thai replace; **7** Chinese four concepts plus the Japanese twin; **8** unaccented, rule net silent; **9** local fail then (M4) Claude: M3 asserts the local-failed outcome and `route` handling only, escalation `not_run` (M4); **10** local fail with no escalation: edit `planner_incomplete` + `merged_vlm_unavailable:<code>`, generation `ledger_untrusted` + all references `merged_vlm_unavailable`, never a pass |
| Input 1 (F5a) | untrusted merged plan (segment 9, excerpt not in its segment, uncovered words) refused at the ledger build, attempt fails `plan_untrusted`, outcome capped or `planner_incomplete`, never a trusted ledger; Hypothesis: any plan that `ledger_from_planner_payload` does not trust yields no trusted `MergedStepOutcome.ledger` |
| Input 2 (D4) | lone surrogate in the user prompt: closed `ValueError` at `build_prompt_envelope`, edit and generation entry give a closed refusal, no `UnicodeEncodeError` |
| Input 3 | plan-requested failure: `planner_incomplete` + detail; structured-trusted failure: references dropped + cap + compiled/plain prompt; the two codes distinct in record and telemetry |
| Input 4 | profile: `on` + `negation_judgement.mode: vlm` refused; `on` + `off` accepted; `on` without a concept source refused at assembly |
| Input 5 | F1 shared reference (one wanted, one excluded record) is a recorded drop; F2 `MergedCallResult` re-parses the stored reply and refuses a hand-built `judgements` that differ; F3 wording; F4 below; F5 rename |
| Input 6 | `unavailable` record with empty rows refused; generation bundle without references keeps `merged_concepts` None (documented, tested) |
| Input 7 | name cap classified; U+2028/2029 refused in a name (test and mutant) |
| Input 9 | the stage is timed (timeline entry, record `seconds` from an injected clock); stage deadline equals the derived sum; the local deadline bounds a hanging transport |
| Concurrency and lifecycle | N jobs overlap and share admission, busy gives `PlannerBusyError`, cancel and timeout release the lease, nothing is left running |
| Configuration | override test per key now on a served path (`local_attempts` 2 gives a second call; the three deadlines change the stage deadline; `candidate_check` changes the enhancer call count; the three request-bound keys already tested); refusal tests stay; ratchet rows removed and the ratchet test green |
| Byte stability | `mode: off`: gate, generation record and the nine pinned profile digests unchanged (golden tests) |
| Mutation (110) | about 3-10 mutants on the changed lines: untrusted plan accepted, failed call keeps a plan, prompt check skipped, `unavailable` reasons mixed, lease not released, stage deadline sum, `on` + judge accepted |

**F4 (rows and bound-target limits):** `MAX_MERGED_ROWS = 1,024` becomes the record's stored `max_concepts_per_call` (a profile value, so no source ceiling on a profile value; digest change only for merged records); `MAX_BOUND_TARGETS = 4,096` stays a stored-evidence parser limit, classified `protocol-bound` with its reason; the premortem test is renamed. **Name cap:** `_MAX_NAME_CHARACTERS = 200` stays `protocol-bound` (the label is the first line of `infor.txt`; a deployment choice is the description bound, which is already a profile value).

### 9. Configuration impact

No new profile key (question 5 default). Read now: `mode`, `local_attempts`, `local_timeout_seconds`, `escalation_timeout_seconds` (stage deadline), `candidate_check`, plus the three request-bound keys. New cross-field refusal (`on` + negation judge `vlm`) and an assembly refusal (`on` without a source). Reused: planner admission, cleanup reserve, response-size bound, atomic-excerpt limits and coverage thresholds (`requirement_planner.*`), enhancer `ledger_check`, token budget, Qwen planner-stage lease. Classes: closed failure codes and the stage name `protocol-bound`; the lone-surrogate refusal `safety-bound`; everything else `configurable`. The full row-by-row audit comes with the report.

### 10. PM answers (plan read and approved)

1. **Split.** M3a (now): service, wiring behind `merged_vlm.mode`, planner payload through the ledger (F5a), generation prompt rewrite, D4, the `planner_incomplete` / `merged_vlm_unavailable` distinction, the profile exclusion with the negation judge, the carried P3s, the timed stage. M3b (separate batch after M3a merges): the edit-prompt slot. In M3a the edit-side rewrite is validated, stored as evidence and reported `not_wired_to_editor`; the editor receives the compiled instruction.
2. **Concept seam:** injected; `mode: on` without a source is refused at assembly; no empty fallback, no silent off.
3. **Failure meaning:** as the default of question 3 (`planner_incomplete` only when the call was asked for the plan).
4. **D4:** closed refusal in every mode at `prompts.py`; prove the off-mode digests and goldens unchanged for valid prompts.
5. **Budget:** derived from existing keys, no new key. F4: derive the row limit from an existing key if possible; a new profile key is allowed only with the full audit (every committed profile, override and refusal tests, digest impact note).

### 11. M3b scope (handoff, not part of M3a)

- **Goal:** the VLM-written edit prompt reaches the editor, with fallback to the compiled instruction.
- **Slot (default, user decision pending only if changed):** optional bounded `EditRequest.rewritten_intent` (`editor_contracts.py:508`), `None` = byte-identical compile. Not `transport_prompt` (`:540`).
- **Touch:** `edit_compiler.py:110, 152`, `reference_prompt_compiler.py:317/345/356/427`, `flux_correction_prompt.py`, `correction_composition.py:394` (the identity check recompiles from the request, so the field is part of the compared request), `support_assembly.py:1909`, the review bundle (the rewrite and its check evidence are bound into the bundle digest, optional field omitted when absent), `correction_gate` (carry the M3a edit-rewrite evidence).
- **Must hold:** the rewrite may not widen edit permission (pixel-integrity rule); strict ledger equivalence from M3a stays the admission check; every compiler renders the field in one section below the code-owned preservation, roles and support; goldens of the three templates unchanged with `None`; a tracked test per compiler and per family; template ids and digests recorded (artifact-bound).
- **M3a leaves ready:** `MergedStepOutcome.edit_prompt` (checked candidate or `None` plus a closed reason) and the evidence record; M3b only consumes them.


### 12. M3a build record (design decisions made while building; the report follows)

Catalogue: `.tmp/agy-work/merged-vlm-m3-pm/REVIEW.md` (READY; 8 attack classes, 8 properties, 10 mutant targets). Baseline at `6f3ccba3` before edits: 530 passed, 0 failed (config_key_effect, config, prompts, json_depth, correction_gate(+prior), requirement_runtime, generation_pipeline_runtime, auto_reference_off_golden), so the earlier red tests are fixed in this base.

- **S1 done:** D4 `prompts.py` `_enforce_input_limits` raises plain `ValueError("prompt is not valid text")` for a lone surrogate (all modes).
- **S2 done (src):** D2/D3 `merged_vlm_contract.py` `_name_is_safe` (no U+2028/2029, needs a visible character) and tag block U+E0000-E007F refused in every field; F2 `MergedCallResult` re-parses `replies[-1].content`; F1 `reference_outcome` + `generation_references.reference_record_ids` (worst outcome over the records of a shared reference, validator and `apply_concepts_to_bundle`); F4 `MergedConceptEvidence.max_concepts_per_call` (stored profile value) replaces `MAX_MERGED_ROWS`; `unavailable` record with empty rows refused. Tests for S1-S2 are written with the S8 test pass.
- **Design decisions made during the build (all inside the approved plan):**
  - Edit target: `MergedTarget(family, max_prompt_tokens)` is an injected, validated input of the edit step (no hidden default; M3b replaces it with the route compiler budget). Edit rewrite = structured-only candidate check, evidence only, `not_wired_to_editor`; `candidate_check` governs the generation path (a VLM second call needs an enhancer instance; `structured_then_vlm` without one is refused at assembly).
  - Generation candidate check reuses `PromptEnhancer.enhance(..., merged_candidate=...)` so `compose`, budget, index and ledger checks stay in one place; a structured-only check takes no lease.
  - `local` attempt kinds: first `NORMAL`, retry `REEVALUATION` (as the planner).
  - Stage deadline (derived, no key): `local_attempts * local_timeout_seconds + escalation_timeout_seconds` plus the planner cleanup reserve; M4 spends the escalation share.
  - Edits that wrote CRLF via a scripted rewrite were fixed with `eol_check.py --fix`; use Edit/Write only.
- **S3 done (src, not yet linted/tested):** enhancer `merged_candidate` path; `requirement_planner.bind_merged_plan` / `merged_review_ledger`; `qwen_requirement_provider.run_qwen_inline_completion` + `planner_provider_error_from_qwen`; `merged_vlm_service.py` written (transport, `MergedPlanningLimits`, `MergedStep`, `MergedStepOutcome`, `MergedVlmService.run`, `merged_stage_seconds`, `MergedConceptSource`).
- **S4-S6 done (src + config, lint/mypy clean, config tests green):** `merged_vlm_edit.py` (`MergedEditPlanner`, `MergedEditRewriteEvidence` status `not_wired_to_editor`), `merged_vlm_generation.py` (`MergedGenerationStep/Plan`), gate `merged=` (replaces `planner.plan`; `planner_incomplete` + detail `merged_vlm_unavailable:<code>` only when the plan was requested; ValueError/busy/other -> `planner_execution_failed` + detail `request_refused|busy|execution_failed`; outcome fields `merged_edit_rewrite` (omitted when off) and in-process `merged_seconds`), `best_effort_edit._AUDIT_DETAIL` accepts the merged detail, `requirement_runtime` composes the service (refuses without source/target/local-only chain; `RequirementAuditRuntime.merged_service/merged_concept_source`), generation stages (`PlanOutcome.merged`, `plan` merged branch, `retrieve` applies verdicts before verification, `_prepare_prompt` merged candidate through `enhance(merged_candidate=)`; failed call or resumed job = plain prompt + `CAP_ENHANCEMENT_UNAVAILABLE`; job record `merged_vlm` + `merged_reply` artifacts), `MergedVlmSettings.stage_seconds` (single sum), `RuntimeSettings.validate_merged_vlm` (negation vlm excluded, local_vlm-only chain, stage budget fits planning deadlines), `refuse_unwired_mode` and the six ratchet rows removed. Deviation: timeline entry stays `planning` (no separate `merged_vlm` name); the stage is timed in `record["merged_vlm"].seconds` and `PreEditorOutcome.merged_seconds`.
- **S7 status:** M2 test files, config tests, key-effect ratchet, goldens, gate, enhancer modes all green after the src changes (706 + 71 passed). Test helpers to reuse: `tests/support/merged_vlm_double.py` (`MergedVlmDouble.oracle/wrong/outage/malformed/flaky`, options `plan`, `prompt`, `script`), `tests/unit/test_auto_reference_config.py::_with_references/_references`. Run helper: `.tmp/mvlm-m3/run.sh <files>` (test_slot, scratch under `.tmp/mvlm-m3`).
- **Added in S8 (src, beyond the S1-S6 list):** `MergedGenerationPlan.candidate_prompt` refuses a model-written prompt that repeats a retrieved concept's internal id (a non-alphabetic id) or its description when the user's own prompt does not contain it (`REFERENCE_TEXT_LEAK`, safety-bound, R-261 zero reference text leaks); the stage records the reason `merged_reference_text_leak` and caps `CAP_ENHANCEMENT_UNAVAILABLE`. Catalogue note: the pre-mortem said an added entity fails the additive closure, but `ledger_check: additive` (R-226) admits and labels non-mandatory additions by design; the strict check and negation/count restrictions are what reject (tests say so).

## M3a report (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `6f3ccba3`, not committed)

**Result.** `merged_vlm.mode: on` now runs end to end on CPU doubles: one merged call replaces the planner call (edit gate and generation `plan` stage), its `plan` is bound only through the planner authority (`bind_merged_plan` → `ledger_from_planner_payload` + `_trusted`), its concept verdicts reach the M2 survival rule (edit stage and `stages.retrieve`, before image verification), and its generation prompt reaches the generator only through `PromptEnhancer.enhance(merged_candidate=)`. Edit-side prompt is checked and recorded, `not_wired_to_editor` (M3b). Mode `off` is unchanged (goldens). No Git write, network, GPU or paid call. Live behaviour of the 2B model, latency and Claude escalation are not covered (M5, M4).

**Defects found by the new tests and fixed.** (1) `merged_vlm.local_attempts: 3` passed validation and then crashed at runtime in the ledger (`planner attempts must be unique per provider and attempt kind`); now `le=PLANNER_LOCAL_MAX_ATTEMPTS` (capability-bound like the planner's chain member), refusal test added. (2) A model-written generation prompt that repeats a retrieved concept's internal id or description (text the user did not write) is refused (`merged_reference_text_leak`, safety-bound, R-261 zero leaks) → plain prompt + `enhancement_unavailable`. (3) Mutant M03 (below) showed the gate's own coverage check had no test; added.

**Deviations from the catalogue (reasons).** (a) The catalogue says an added entity fails the additive closure; `ledger_check: additive` admits and labels non-mandatory additions by design (R-226), so the tests assert that and use `strict` / negation / count restrictions for rejection. (b) With a merged plan the ledger is the model's plan, not the tags' own structure, so a changed tag prompt is not provable by `structured_only`: it falls back with `candidate_ledger_structured_incomplete` + cap; only the unchanged original is accepted without a model call (`structured_then_vlm` asks a model; covered with the enhancer harness). (c) Tag prompts have no planner-less shortcut in generation (decision 247), so "structured-trusted ledger + failed call" exists on the edit gate only; the generation analogue is an untrusted review ledger. (d) The generation timeline stage stays `planning`; the stage is timed in `record["merged_vlm"].seconds` and `PreEditorOutcome.merged_seconds` (observation, outside every digest). (e) Resume restores no merged state: a resumed job uses the plain prompt + `enhancement_unavailable` (`merged_state_not_restored`).

### Catalogue map (`.tmp/agy-work/merged-vlm-m3-pm/REVIEW.md`; every item `covered` unless marked)

Test files: `S`=`test_merged_vlm_service.py`, `PA`=`..._plan_authority.py`, `PE`=`..._prompt_enhancer.py`, `U`=`..._envelope_unicode.py`, `GW`=`..._gate_wiring.py`, `GN`=`..._generation_wiring.py`, `A`=`..._assembly.py`, `C`=`..._config.py`, `EH`=`..._evidence_hardening.py`, `PM`=`..._references_premortem.py` (all `tests/unit/`).

| Class | Catalogue tests | Covered by |
|---|---|---|
| 1 plan authority | untrusted plan; invalid segment; phantom excerpt; coverage threshold; stale plan; structured shortcut; missing plan; contradiction | same names in `PA`/`S` (`..._missing_plan_key_fails_closed_with_the_plan_code`; `test_a_plan_untrusted_first_attempt_does_not_bleed_into_a_trusted_retry`); property 1 `test_plan_authority_is_strictly_gated_by_the_trusted_predicate` |
| 2 prompt candidate | hallucinated entity (strict), negation inversion/omission, reference metadata leak, token budget, image index, zero VLM calls, fallback + cap, plan and verdicts preserved | same names in `PE`; fallback/cap/plan kept: `GN::test_candidate_rejection_falls_back_to_plain_prompt_with_cap_enhancement_unavailable`, `GN::test_the_verdicts_are_applied_after_retrieval_and_before_any_later_stage`; leak into the generator: `GN::test_a_prompt_that_repeats_reference_text_never_reaches_the_enhancer`; property 2 `test_candidate_check_is_strictly_subsumed_by_the_ledger`. Deviation (a), (b) above |
| 3 Unicode | D4 all modes, U+2028/2029, invisible names, 200 boundary, reason bidi/zero-width, reply prompt controls, multilingual | same names in `U` (+ `GN::test_a_lone_surrogate_prompt_is_a_closed_input_refusal_in_every_mode` for the stage in on and off mode); property 3 `test_text_is_safe_rejects_all_lone_surrogates_and_unauthorized_controls` |
| 4 failure and availability | outage, stage deadline, 11 parser codes, partial reply, retry loop, `planner_incomplete` block, structured-trusted failure, distinct telemetry, mode-off goldens | same names in `S`/`GW`; generation side `GN::test_a_failed_merged_call_is_an_untrusted_ledger_and_a_recorded_failure`, `..._makes_no_second_vlm_call_and_caps`, `..._is_recorded_on_the_job_without_its_reply`, resume `..._a_resumed_job_has_no_merged_state...`; goldens: `GW::test_mode_off_gate_has_no_merged_fields`, `GN::test_mode_off_stages_do_not_pass_a_merged_candidate_to_the_enhancer`, `GN::test_a_job_without_the_merged_step_has_no_merged_record_and_no_artifact`, existing `test_auto_reference_off_golden` and the nine profile digest tests (run, green); property 4 `test_any_transport_or_parse_failure_leaves_zero_surviving_references_and_no_trusted_ledger` |
| 5 evidence | F2 re-parse, F1 shared reference, row tampering, F4 profile bound, seconds excluded, digest binds raw reply | `EH::test_merged_call_result_reparses_stored_reply_and_refuses_mismatched_judgements` (+3 siblings), `EH::test_shared_reference_with_conflicting_allocations_records_drop_cleanly` and the shared-image tests, `EH::test_evidence_record_respects_profile_max_concepts_without_source_ceiling`, `GW::test_gate_observation_seconds_excluded_from_evidence_digests`, existing `PM::test_the_reply_digest_binds_the_raw_transport_text_not_a_reserialization`; property 5 `EH::test_property_tampered_evidence_row_always_fails_digest_validation` (row tampering is that property, plus the forged-record tests of M2) |
| 6 labels | outage, candidate failure, ambiguous/unbound, all-excluded clean pass, F5 | `PM::test_an_outage_or_exhausted_escalation_caps_the_job_and_blocks_the_passed_label` (F5, asserts caps and label), `GN::test_a_clean_text_only_job_with_a_trusted_plan_and_no_caps_may_pass`, property 6 `GN::test_any_cap_reason_strictly_blocks_passed_deliverable_label` (includes `enhancement_unavailable`, `merged_vlm_unavailable`, `concept_unbound`, `concept_binding_ambiguous`, `ledger_untrusted`) |
| 7 concurrency | cancellation releases lease, crash releases lease, bounded admission, state isolation | same names in `S`; property 7 `test_gpu_lease_strictly_released_under_all_exit_conditions` |
| 8 configuration | `on` + vlm judge refused, assembly refuses no source, override and refusal per key, scanner | `C::test_a_runtime_profile_refuses_mode_on_next_to_the_vlm_negation_judge`, `A::test_mode_on_without_a_concept_source_is_refused_at_assembly` (+ no target, cloud chain), per-key override tests in `A` (`local_timeout`, `escalation_timeout`, `local_attempts`, `max_concepts`, `description`, `reason`, `candidate_check`, `mode`), refusal tests `C::test_a_missing_key_is_refused` / `test_an_invalid_value_is_refused` (now incl. `local_attempts: 3`), scanner `test_config_key_effect` (zero `known-defect:R3-MERGED-VLM` rows); property 8 `C::test_property_the_stage_budget_is_accepted_exactly_when_it_fits_both_deadlines` |
| Examples 1-10 | | 1, 2, 8, 9, 10 edit: `GW::test_example_*`; 3-7 generation (+ Japanese twin): `GN::test_example_*`; 9 generation outage as 10. **Deferred to M4:** the Claude escalation half of example 9 (local failure is asserted). **Deferred to M3b:** "rewritten edit prompt used" of example 1 (checked and recorded, `not_wired_to_editor`). **Deferred to M5:** live 2B behaviour of every example |
| P3 table | D1 `U::..._200_character_boundary`; D2 `U::...separators`, `...only_invisible`; D3 `U::...tag_characters...`; D4 `U` + `GN`; F5a `PA::*untrusted*`; F1/F2/F4/F5 above; F3 note reworded (`docs/note/R3-config-effect-findings.md`) and `A` proves all eight keys read | |
| Not applicable | catalogue mutant M02 (skip additive check): the additive check is a deliberate admit-and-label rule (deviation a); `test_all_eight_*_have_*_tests` meta-tests: replaced by the concrete per-key tests in `A`/`C` | |
| Deferred | M3b: edit prompt slot (`EditRequest.rewritten_intent`), compiler tests, example 1 rewrite; M4: Claude escalation and route, example 9 second half, `escalation_timeout_seconds` spend; M5: live GPU/latency, 2B nested-schema behaviour, H200/8 GB numbers | |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Merged step on/off | `merged_vlm.mode` | `Literal`; cross-field rules in `RuntimeSettings.validate_merged_vlm` | all 24 profiles `"off"` | `A::test_mode_off_builds_no_merged_service...`, `A::test_mode_on_shares_one_service...`; `C` invalid/unquoted refusals | configurable |
| Concept source | injected `MergedConceptSource` (no key) | `require_merged_inputs` refuses missing source/target, non-local chain | n/a | `A::test_mode_on_without_a_concept_source...`, `..._prompt_target...`, `..._cloud_planner_chain...`; `C` cloud chain | configurable (input, no default) |
| Local attempts | `merged_vlm.local_attempts` | `1 <= n <= PLANNER_LOCAL_MAX_ATTEMPTS` | 1 | `A::test_local_attempts_is_the_number_of_calls...` (1, 2); `C` refuses 0 and 3 | configurable; the upper bound `2` is capability-bound (two attempt kinds in the ledger) |
| Local and escalation timeouts, stage deadline | `local_timeout_seconds`, `escalation_timeout_seconds`; stage = `attempts*local + escalation + planner cleanup` (derived, no key) | `StrictFloat > 0`; `validate_merged_vlm` refuses a stage over the planning deadlines | 60.0 / 30.0 | `A::test_local_timeout_reaches...`, `..._escalation_timeout...`; `C` property 8 and refusals | configurable |
| Concept cap, description and reason length | `max_concepts_per_call`, `description_max_characters`, `max_reason_characters` | `StrictInt >= 1`; stored in the evidence record (F4) | 8 / 600 / 160 | `A::test_max_concepts...`, `..._description...`, `..._max_reason...`, `EH` 1,500-profile bound; `C` refusals | configurable |
| Candidate check | `merged_vlm.candidate_check` | `Literal`; `structured_then_vlm` refused at assembly without a VLM-capable enhancer | `structured_only` | `A::test_candidate_check_is_read_by_the_generation_stage_assembly`, `GN::test_the_generation_step_follows_the_profile_mode_and_candidate_check`, `PE` second-call tests | configurable |
| Admission, response bound, atomic-excerpt and coverage limits, cleanup reserve | reused `requirement_planner.*` (`MergedPlanningLimits.from_settings`) | planner validation | existing | existing planner tests; `A` builds the limits from the profile | configurable (reused keys) |
| Model identity of the transport | the planner-stage Qwen client descriptor | reply model must equal it (`model_mismatch`) | n/a | `S::test_a_reply_from_another_model_is_refused_and_kept_as_evidence` | artifact-bound |
| Closed failure codes, record key `merged_vlm`, artifact kind `merged_reply` | code | closed sets | n/a | `S`, `GN::test_the_job_record_keeps...` | protocol-bound |
| `MAX_BOUND_TARGETS = 4096`, `_MAX_NAME_CHARACTERS = 200` | contract/evidence parsers | validators | n/a | `EH`, `U::..._200_character_boundary` | protocol-bound (stored-evidence and label limits; the description bound is a profile value) |
| Tag block U+E0000-E007F, separators, lone surrogate refusals; `REFERENCE_TEXT_LEAK` | code | validators | n/a | `U`, `GN` leak test | safety-bound |
| Rule net, survival rule, caps for unavailable/unbound/ambiguous | code (decision 406) | derived | n/a | M2 + `GN` property 6 | safety-bound |
| Generation `target` for the edit step | injected `MergedTarget(family, max_prompt_tokens)` | `__post_init__` | n/a | `A` target refusal | configurable (input; M3b replaces it with the route budget) |

No retained literal in the changed path is a `defect`. `test-only`: the doubles' values.

### Checks (each once on the final bytes unless noted)

- New/changed tests: nine new `test_merged_vlm_*` modules plus `merged_vlm_service_doubles.py`, edits to `test_merged_vlm_config.py` (property 8, `local_attempts: 3` refusal) and `test_merged_vlm_references_premortem.py` (F5), all in the neighbouring run below.
- Ruff check, `ruff format --check` and flake8 over the 30 changed Python files: clean. `mypy --platform win32` and `--platform linux` over the 18 changed `src` files: "Success: no issues found" both.
- Mutants (scratch copy `.tmp/mvlm-m3/mut`, focused tests, 2 workers): 11 run, 11 killed. M01 untrusted plan trusted, M02 lone surrogate escapes, M03 gate coverage conjunct removed (**survived first**; test `GW::test_a_complete_ledger_with_untrusted_coverage_from_the_step_is_still_blocked` added; then killed), M04 detail lost, M05 negation exclusion removed, M06 assembly accepts no source, M07 stored reply not re-parsed, M08 shared image uses own record only, M09 admission slot not released, M10 attempts cap removed, M11 leak check skipped.
- Neighbouring slot run (`test_slot`, `-n 2`): all `test_merged_vlm_*`, `test_auto_reference*`, `test_best_effort*`/`test_b3_best_effort`, `test_config_key_effect`, `test_correction_*`, `test_deliverable_label`, `test_generation_*`, `test_json_depth`, `test_prompt_enhancement_modes`, `test_prompts`, `test_vlm_prompts`, `test_requirement_planner`, `test_requirement_runtime`: **8832 passed, 2 skipped (host-specific), 0 failed** in 35 min. Two edits came after the run's start and were run alone: `test_merged_vlm_gate_wiring.py` (22 passed, with the added coverage test) and `test_merged_vlm_evidence_hardening.py` (18 passed, with the shared-image tests).
- Not run: live and paid calls, GPU, the Hypothesis `explore` profile, a full-suite run (CI), the asyncio full-job comparison.

### Handoff

- **Current status:** M3a implemented, linted, typed and tested on CPU doubles; uncommitted in the worktree. Open: nothing known failing in the files I ran; the PM commits.
- **What was already done:** services, wiring, config exclusion, D4 and P3 fixes, 8 attack classes / 8 properties / examples 1-10 mapped above, 11 mutants, `local_attempts` upper bound found and fixed, docs (`prompts/README.md`, `merged-vlm.md`, config-effect note).
- **What the next agent must do:** M3b: the edit-prompt slot per section 11 (`EditRequest.rewritten_intent`, compilers, review bundle, `MergedEditRewriteEvidence` → editor), replacing the injected `MergedTarget` by the route budget. M4: Claude escalation and `escalation_timeout_seconds`. M5: live latency and 2B nested-schema behaviour on 8 GB and H200. A product `MergedConceptSource` (R3-CONCEPT-RETRIEVAL) must be injected before a profile can set `on`.
- **What must not be repeated:** do not re-add a planner-less shortcut for generation tag prompts; do not make the edit rewrite reach the editor before M3b's slot; do not read `reply.judgements` without the stored text (F2 re-parse); do not add a source cap on a profile value; do not run two pytest jobs with the same `--basetemp` (it deletes the other's tmp).

## M3a review (fresh reviewer Sonnet 5.5, git diff 6f3ccba3 dcae3241)

**Step 0 (read-only role, decision 336).** Unknowns: does the model prompt reach the generator only through the enhancer and the leak check; is the `local_attempts` cap a real limit; is the edit rewrite evidence bound. Plan: read `git diff 6f3ccba3 dcae3241`, probe the trust boundary and fail-closed paths under `.tmp/m3a-rev/` (deleted), run the ten new or changed test files once, report. Finish line: every brief focus item has a coverage row and every finding a reproduction.

### Findings

**F1 (P2, reproduced, bug class: leak check by exact-token match; sibling forms probed) `src/image_correction/merged_vlm_generation.py:47-54,88-106`.** `leaks_reference_text` refuses a model prompt only if the folded concept description (or a non-alphabetic id) appears verbatim and delimited by `(?<!\w)...(?!\w)`. Two bypasses, both reaching `PromptEnhancer.enhance(merged_candidate=)` and then the generator with reference text (R-261 "zero reference text leaks"):
- *Scripts without spaces.* Probe `test_probe_leak_unicode.py`: description `红色的猫身材小巧毛发柔软`, reply prompt `一只红色的猫身材小巧毛发柔软坐在沙发上` → `candidate_prompt` is the leaked prompt (expected `None`, reason `merged_reference_text_leak`). Same for Thai (`ภาพแมวสีแดงตัวเล็กขนนุ่มบนโซฟา`) and Japanese. In these scripts every neighbouring character is `\w`, so the delimiter test never matches. The Vietnamese and English controls were refused, so the defect is script-specific and the existing tests (Latin only) cannot see it.
- *Description the model saw is bounded.* The request sends `description.strip()[:description_max_characters]`, but the check compares the full description. With `description_max_characters=30` and reply prompt `A stall. Beef noodle soup of Hanoi, ser` (exactly what the model saw) → `candidate_prompt` passes (expected refused). A first-sentence copy, a punctuation variant (`of Hanoi - served ...`) and a name-only copy also pass.
- Impact: reference description text reaches the image generator as prompt text whenever the model copies it; the enhancer's ledger check does not test for reference text. Not an authority escape (the prompt is still checked against the ledger), but a stated zero-tolerance gate.
- Minimal fix: compare against the bounded descriptions actually sent (`call.rendered.request.concepts`), and match by character n-gram (shingle) overlap on the folded text rather than the `\w` boundary, with the n sized per script (whole-run for CJK/Thai). Add a Hypothesis property: any substring of length >= k of a sent description, embedded in any text, is refused unless the user's original contains it. Add non-Latin parametrized cases.

**F2 (P3, reclassify) `src/image_correction/config.py:4342,8483`.** `local_attempts: le=PLANNER_LOCAL_MAX_ATTEMPTS` (2). The audit row calls it "capability-bound", which is not one of the six classes. The real limit is the ledger's attempt-kind vocabulary (normal, repair, reevaluation, fallback; unique per provider), so a third local attempt would have to reuse a kind and mislabel evidence; it mirrors the planner's existing source cap. Classify it `artifact-bound` with that reason. It does not clamp a user choice, the profile refuses 3 at load time, and no new key was added, so no profile needed editing. Not blocking.

**F3 (P3, defer to M3b) `src/image_correction/merged_vlm_edit.py`, `correction_gate.py`.** `merged_edit_rewrite` (digest plus closed reason) sits on `PreEditorOutcome` only and is bound into no plan or review digest; the rewrite text is not stored, so `prompt_sha256` cannot be re-verified. Authority is not affected (the editor never receives it). M3b must bind it into the review bundle digest when the slot exists. The merged ledger itself is bound through the planner attempt evidence.

**F4 (P3, observation for M5) `prompt_enhancement.py`.** With the default `candidate_check: structured_only`, every natural-language rewrite that differs from the original falls back with `candidate_ledger_structured_incomplete` and the `enhancement_unavailable` cap (deviation (b)). It fails closed, but the merged prompt is then effectively unused on natural-language input and the job is capped. Measure in M5 before relying on it.

**F5 (P3) `merged_vlm_edit.py` `MergedEditPlanner.plan`, `merged_vlm_generation.py` `MergedGenerationStep.plan`.** The concept source is awaited before the service stage timeout, so its time is outside the derived stage budget (the outer gate and planning deadlines still bound it). `escalation_timeout_seconds` is a reserved but unspent share until M4. `_AUDIT_DETAIL` accepts the `merged_vlm_unavailable:` prefix in every mode; harmless.

### Coverage

| Dimension | Result |
|---|---|
| Plan trust and ledger | Clean. `bind_merged_plan` is the planner's trust check and stricter than the old `accept_local`. Probes (5 prompts: Vietnamese, Thai, Chinese, English negation): phantom excerpt, wrong segment, first-word-only, NFD excerpt and a plan in a request that did not ask for one are all refused; the existing tests carry the covering-plan positive control. |
| Survival rule and verdicts | Clean. Concept verdicts apply only via `apply_merged_verdicts` before image verification; "unclear" drops the reference. |
| Enhancer checks | Clean apart from F1 (leak) and F4 (structured-only fallback). Image-index refusal, token budget, ledger check and composition are tested. |
| Unicode and negation | Clean for the envelope and contract (lone surrogate, tag block, bidi, BOM, fullwidth id, NFD). **F1 for the leak check on unspaced scripts.** |
| Fail-closed paths | Clean. 21 probes: deep nesting, lone surrogates, numeric id, bool verdict, trailing text, BOM, NaN, tag character, bidi reason, 200 KB prompt, duplicate key, fullwidth id, extra plan key, wrong version, stuck transport (ends at `stage_deadline`), cancel (slot and lease freed, slot reusable), queue contention, busy; all closed, no trusted ledger, no leaked lease or slot. Example 10 is covered by real-stage gate tests. |
| Mode `off` parity | Clean. No `configs/` or golden file in the diff; `test_config_key_effect` and `test_auto_reference_off_golden` pass (35). |
| Configuration (decision 315) | F2 only. No new profile key, so nothing to add to the 24 profiles; refusals (on without source, planner chain, negation `vlm`, budget over deadlines, `local_attempts` 3) are tested; the allowlist rows were removed. |
| Evidence binding | F3 (deferred). The merged call, ledger and verdict record are bound; the recorded edit prompt is not yet bound to a digest. |
| Catalogue map and deferrals | Meaningful tests with real-stage gate tests; the deferrals to M3b, M4 and M5 are valid. |
| Concurrency and lifecycle | Clean. Admission, stage deadline, cancellation and client release verified by probe and tests; a resumed job uses the plain prompt with a cap. |

### Checks run

- Ten M3a test files (`test_merged_vlm_service`, `_plan_authority`, `_prompt_enhancer`, `_envelope_unicode`, `_gate_wiring`, `_generation_wiring`, `_assembly`, `_config`, `_evidence_hardening`, `_references_premortem`) via `test_slot`, `-n 2`: 375 passed.
- `test_config_key_effect.py` + `test_auto_reference_off_golden.py`: 35 passed.
- Probes (deleted): fail-closed 21 passed; trust probes as above; leak probe 3 failed (zh, th, ja) and 2 passed (vi, en), confirming F1. Truncated-description probe confirmed the second F1 form.
- Not run: mutation sample (read-only role, F1 shows the leak check lacks a strong test), Ruff and mypy (author's), full suite (CI).

**Verdict: RETURN.** Fix F1 (P2) and re-review only that delta; F2 reclassification can ride along; F3-F5 are non-blocking.

## M3a fix round 1 (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `dcae3241`, not committed)

**Step 0.** The brief is the approved plan (fix round of the review above, M3 Step 0 stands): fix F1 as a class, reclassify F2, bound or record F5, leave F3/F4. Finish line: the F1 probes of the review (zh, th, ja, truncated, punctuation variant) are refused, naming and short common words are not, tests and checks below green.

**Result.** F1 fixed as a class. `merged_reference_leak.py` (new) replaces the `\w`-boundary match:

- **What it compares.** The concepts exactly as the call showed them (`call.rendered.request.concepts`, description cut by `description_max_characters`), not the full description.
- **Fold.** NFKC, case fold, then only letters, digits and combining marks by Unicode general category (`L*`, `N*`, `M*`), re-normalized until stable. Punctuation, spacing, width, invisible characters and NFC/NFD variants compare equal. No word model, no per-language rule.
- **Copy.** A span of the shown description of at least `min_span_bytes` UTF-8 bytes that the prompt holds and neither the user's prompt nor the concept name holds. Bytes are the script-neutral density proxy (24 bytes is about 4 Latin words, 8 Chinese, Japanese or Thai characters). Only each position's minimal window is tested, which covers any longer span.
- **Id.** Ids are ASCII keys (`_CONCEPT_ID`); a non-alphabetic id is matched between non-alphanumeric ASCII characters, so a neighbouring CJK or Thai letter no longer hides it (the old `\w` bounds did).
- **Refusal.** Unchanged fallback: `candidate_prompt` is None, `fallback_reason` is `merged_reference_text_leak`, plain prompt plus `enhancement_unavailable`.
- **Threshold = profile value (decision 315).** New required key `merged_vlm.reference_leak_min_span_bytes` (`StrictInt >= 1`), 24 in all 24 committed profiles that declare `merged_vlm`; read by `merged_generation_step` into `MergedGenerationStep(leak_min_span_bytes=)` and `MergedGenerationPlan`. The nine pinned profile digests are re-pinned with the key as the only change (old digests in the comment in `test_auto_reference_off_golden.py`); `configs/evaluation/r3-negation-vlm-spike.example.yaml` has its own schema and is untouched.
- **Value choice.** 24 comes from the examples (the 12-character Chinese clause and the Latin clause are caught; two-word names and short phrases are not). It is a first value, not a measurement; the GPU round (M5) and the messy-input set decide whether it moves. A description shorter than the span can never leak by span (it is no longer than a common phrase); the all-letter-id rule is as before.
- **Accepted limit.** An accent-stripped or transliterated copy of a description is not a copy by this check (no per-language rule); catching it needs a model, see residuals.

**F2.** `local_attempts` cap (`le=PLANNER_LOCAL_MAX_ATTEMPTS`) is `artifact-bound`: the ledger's attempt-kind vocabulary (normal, repair, re-evaluation, fallback; unique per provider) leaves one normal and one re-evaluation attempt for a local call. Code comment in `config.py` corrected; the M3a audit row "capability-bound" is superseded by this.

**F5 (residual).** Not bounded. The stage deadline starts inside `MergedVlmService.run` (`asyncio.timeout(stage_seconds)`), so a timeout around the concept-source await would grant the source a second full stage, not a share of one. A true shared bound needs `run()` to take the share already spent, a service API change that belongs with the M4 escalation spend of the same budget. Today the outer gate and planning deadlines still bound the call. Recorded for M4.

**F3, F4.** Untouched as instructed. F3 is M3b (bind the edit rewrite into the review bundle digest). F4 (`structured_only` falls back on every natural-language rewrite, capped `enhancement_unavailable`) is the user-approved default; the GPU round measures it. **Residual for the pipeline:** with `structured_only` the leak check only matters for prompts that pass the ledger check (tag prompts unchanged, or `structured_then_vlm`); both paths run it before the enhancer.

### Sweep (sibling forms)

| Site | Finding |
|---|---|
| `merged_vlm_generation.py` id and description check | Fixed (the class). |
| `merged_vlm_edit.py:132` edit rewrite (`plan.outcome.prompt`) | No leak check, and none is needed in M3a: the text is evidence only, `not_wired_to_editor`. **M3b must call `carries_reference_text` before the rewrite reaches the editor** (same function, same profile key, edit concepts); recorded in the M3b scope. |
| `prompt_enhancement.py` (`enhance`, rewrite and candidate-ledger calls) | The enhancer's own VLM calls never receive concept text (no `description`/`infor` reference in the module), so there is nothing to leak. The merged candidate reaches it only after `candidate_prompt`. |
| Reference description paths (`merged_vlm_references.py`, `merged_concept_evidence.py`) | They store the shown description's hash and rows, never place it in a prompt. No match. |
| `generation_acceptance.py:655` `(?<!\w)` | Not a leak check: it decides whether a verifier label needs an "(about: ...)" suffix; on unspaced scripts it only adds a harmless suffix. Left. |
| `prompt_enhancement.py:150-160` `(?<!\w)` | Image-index token grammar (Latin and Vietnamese ordinals), unrelated to reference text; owned by the enhancer's index check. Left. |

### Tests

New `tests/unit/test_merged_reference_leak.py` (44 tests): zh, th, ja, vi, en and mixed-script copies; punctuation, case, fullwidth, no-break space, zero-width and NFC/NFD/NFKC/NFKD variants; shown-versus-full description; user-wrote-it, name and short-common-word guards; id token cases including a CJK or Thai neighbour; span validation; larger span admits. Hypothesis properties: (1) any span of at least k bytes of a random multilingual description, embedded in random separator text with noise, case and normalization variants, is caught; (2) a span below k never is; (3) text the user wrote never is; (4) `minimal_spans` cover every longer span; (5) `letters_only` keeps only L/N/M and is idempotent and NFD-stable. Stage level in `test_merged_vlm_prompt_enhancer.py` (zh/th/ja leaks, truncated-description copies, profile span override and refusal, naming in four scripts) and `test_merged_vlm_generation_wiring.py` (the step reads the profile value). Config: key added to `BASE`, override (7) and refusals (0, `24.0`, `"24"`, missing) in `test_merged_vlm_config.py`; the committed-profile test covers all 24 profiles.

### Configuration audit (delta rows)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Shortest copied description span that is a leak | `merged_vlm.reference_leak_min_span_bytes` | `StrictInt >= 1`; the function refuses a non-int or `< 1` | 24 in all 24 committed profiles (dev, linux-h200, 22 examples) | `C::test_a_non_default_value_is_stored_and_the_rest_stay[reference_leak_min_span_bytes]` (7), `GN::test_the_generation_step_reads_the_leak_span_from_the_profile` (24 refuses, 1000 admits), `PE::test_the_leak_span_is_the_profile_value` (24, 500, 0 refused); refusals 0, `24.0`, `"24"`, missing key | configurable |
| Letters, digits, combining marks kept by category; ASCII id token boundary | code (`_KEPT_CATEGORIES`, `_CONCEPT_ID` grammar) | n/a | n/a | `test_merged_reference_leak.py` properties and id cases | safety-bound (R-261 zero leaks; the id grammar is protocol-bound) |
| `REFERENCE_TEXT_LEAK` closed reason | code | n/a | n/a | `GN`, `PE` | safety-bound |
| `local_attempts` upper bound | `le=PLANNER_LOCAL_MAX_ATTEMPTS` | refused at load | 1 | `C` refuses 3 | artifact-bound (F2) |

No retained literal in the changed path is a `defect`. The 24 in the profiles and the test doubles is a deployment value (`configurable`, `test-only` in the doubles).

### Checks (each once on the final bytes)

- `test_slot`, `-n 2`, changed and new files: `test_merged_reference_leak.py`, `test_merged_vlm_prompt_enhancer.py`, `test_merged_vlm_generation_wiring.py`, `test_merged_vlm_config.py`, `test_merged_vlm_assembly.py`, `test_config_key_effect.py`, `test_auto_reference_off_golden.py`: **248 passed, 0 failed** (53.8 s). One test case was added to `test_merged_vlm_prompt_enhancer.py` after that run (the G06 survivor); that file alone then ran **38 passed**.
- Hypothesis `explore` profile on the new file: 44 passed. The properties set their own `max_examples` (250), which takes precedence over the profile, so it did not enlarge the search.
- `ruff format --check`: "10 files already formatted"; `ruff check`: "All checks passed!"; `flake8`: clean; `mypy --platform win32` and `--platform linux` over the 4 changed `src` files: "Success: no issues found in 4 source files" both. The lint covers the 10 changed Python files.
- Mutants (scratch copy `.tmp/mvlm-m3fix/mut`, focused tests, 2 workers): 8 run, 8 killed. L01 punctuation kept, L02 id boundary back to `\w`, L03 name not exempt, L04 user's own words not exempt, L05 span counted in characters instead of bytes, R07 profile span ignored, L08 NFKC dropped: killed first time. **G06 (full description compared instead of the shown one) survived first**: the truncation test only copied text inside the cut. Added the tail-only case (`hidden` vs `full` in `test_candidate_check_compares_the_description_the_model_was_shown`); G06 then killed.
- Not run: full suite, GPU, live or paid calls, the `merged_vlm` neighbours beyond the files above (the previous 8,832-test slot run is superseded only for the changed files).

### Handoff

- **Current status:** F1 fixed as a class with a profile threshold; F2 done; F5 recorded as a residual; F3, F4 untouched. Uncommitted in the worktree; the PM commits.
- **What was already done:** `merged_reference_leak.py`; `MergedVlmSettings.reference_leak_min_span_bytes` and the 24 profiles; the nine digest re-pins; tests above; config-effect note updated.
- **What the next agent must do:** review the delta only (F1 probes, the key in all profiles, the re-pins). M3b: call `carries_reference_text` on the edit rewrite before it reaches the editor. M4: spend the escalation share and give `run()` the already-spent share to bound the concept source (F5). M5: measure the threshold 24 and F4 on the messy and multilingual sets.
- **What must not be repeated:** no `\w` word-boundary or exact-description match for reference text; no per-language list; do not compare the full description when the model saw the cut one; do not add a source ceiling on the span.

## M3a merge with batch: Step 0 (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, merge in progress, read-only so far)

**Read so far (no edits yet):** the three conflicted files (`UU`), the three hunks in `correction_gate.py` (imports, `PreEditorOutcome` fields, `RequirementAuditCoordinator.__init__`), the one hunk in `requirement_runtime.py` (~line 212), the auto-merged `_run` and `_replan_regions`.

1. **Unknowns and failure modes**
   - Composition: the merged call replaces the requirement planner (`self._merged.plan` instead of `self._planner.plan`, which yields the ledger). B4b's loop re-plans the AUDIT plan through `auditor.replan_region` after `reconcile` and never calls the planner. So the two touch different stages and compose without new behaviour. To confirm while editing: the loop's skip when `self._auto_references is not None`, and that the calls after the loop (`_blocked`, `_review_outcome`) keep `region_replan=` and the plan digest.
   - The auto-merge may have dropped a `region_replan=` or `merged_*` argument outside the marked hunks (`_blocked`, `_review_outcome`, `_synthesized_review`, `_automatic_placement_review`, bundle validation near line 1216). I will grep both names across the file after resolving.
   - `PreEditorOutcome` keeps both field sets (`merged_edit_rewrite`, `merged_seconds`, `region_replan`). `merged_seconds` is `exclude=True` and `merged_edit_rewrite` is `exclude_if None`, so old bytes and B4b digests stay unchanged. `run()` adds the evidence with `model_copy(update=...)`, which does not re-run the validator.
   - `requirement_runtime.py`: the exact GEMINI-CLOSE close (`asyncio.timeout(max(remaining, 0.0))`) must survive verbatim; I will diff the hunk against `r3-batch-20261011`.
   - Golden digests: both keys in every merged profile change each of the 9 pins; I recompute them with the repo's own digest function, then strip both keys and require the older pins to reproduce.
   - Evidence-hash scope manifests may lack the 4 new merged modules (`tasks/R3_CI_FIX11_TASK.md` shows the way).
   - Rule risks: no Git writes and no `merge --abort`; stdin or heredoc Python and shell writes outside `.tmp/` are blocked (use Edit/Write; scripts under `.tmp/`); pytest `-n` at most 2 through `test_slot`.

2. **Questions (none blocking; the brief already decides them)**
   - Q1: Do re-plans go through the merged call when `merged_vlm.mode: on`? Proposed answer: no. Re-plans are audit-plan re-plans (the auditor's `replan_region`), independent of the planner or merged call, and pass the same `reconcile_audit_plan` trust check as a first plan. No skip and no switch needed. If the code shows the merged path changes the audit plan, I fall back to skipping the loop under `mode: on` and record it as a residual.

3. **Plan**
   - S1 `correction_gate.py`: keep both imports, all three field groups in `PreEditorOutcome`, both `__init__` params (`merged`, `region_replan`). Grep for dropped arguments.
   - S2 `requirement_runtime.py`: take the GEMINI-CLOSE hunk exactly, keep M3a's wiring.
   - S3 golden test: take the union of both pin sets, recompute the 9 digests, prove the stripped-key reproduction of the older pins.
   - S4 run `test_evidence_hash_scopes.py`; add exactly the missing modules to the 4 manifests only if it fails.
   - S5 run the listed tests through `test_slot`; run ruff check, format, flake8 and mypy once on the changed files.
   - S6 write `## M3a merge with batch` here: resolutions, composition decision, checks, four labels.
   - Finish line: no conflict markers; the listed tests green (`test_json_depth.py` red only for `region_verdict_from_preview`, expected, B6); lint clean; no Git writes by me.
   - Configuration impact: None, no switch added (the fail-closed skip is the fallback and would be recorded, not configured).
   - Not run: full suite, M3a/B4b re-review, mutants (merge only, no new logic).

## M3a merge with batch (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, merge of `r3-batch-20261011` `b3c26472` into `4c7e9c7c`, not committed)

PM approval: GO; Q1 answered yes (re-plans stay independent of the merged call). Added one composition test as the PM asked.

**Conflicts and why**
- `correction_gate.py` (3 hunks, both sides kept): imports (`merged_vlm_edit`, `merged_vlm_service` plus `region_replan`); `PreEditorOutcome` fields (`merged_edit_rewrite`, `merged_seconds` plus `region_replan`); `RequirementAuditCoordinator.__init__` (`merged=` and `region_replan=`). Outside the markers git had already merged both behaviours: `git diff 4c7e9c7c` deletes one line only (the reformatted `_review_outcome` call), and `git diff r3-batch-20261011` touches no `region_replan` line. Every B4b post-loop outcome (`_blocked` after `_pre_review_check`, `_review_outcome`) still carries `region_replan=` and the final plan digest.
- `requirement_runtime.py` (1 hunk): the `requirement_audit_runtime_from_settings` parameter list now has `merged_concept_source`, `merged_target`, `merged_transport` and `region_replan`. The GEMINI-CLOSE close was not in the hunk; it is unchanged and identical to the batch: `remaining = max(deadline - loop.time(), 0.0)`, `async with asyncio.timeout(remaining)` (`requirement_runtime.py` ~753-755).
- `test_auto_reference_off_golden.py` (9 hunks): the nine pins now carry both keys (`correction.region_replan_max_attempts`, `merged_vlm.reference_leak_min_span_bytes`). Recomputed from the identity payload of each loaded profile (`runtime_settings_identity_payload`, the digest `runtime_config_sha256` uses; the scratch script's digest of the unstripped payload was asserted equal to `runtime_config_sha256`). Proof the pins cover only these two keys, all nine profiles: stripping BOTH keys gives the M1 digests (`545f57b9`, `eed66105`, `b017392d`, `6f58cff1`, `ea1dcfc9`, `45ebde3a`, `892ac134`, `575e3569`, `d6bc318b`); stripping only the re-plan key gives the M3a pins; stripping only the leak key gives the B4b pins. New pins: dev `110dbc61`, linux-h200 `a9702c44`, correction.example `5a17c9cd`, klein-9b `27839075`, klein `e9a4d1e8`, r1-c06 `063a6657`, r1-gemini `c6b4fcc2`, r1-private `13f43631`, r1-white-mug `95a5f9bd` (full values in the test). The pin comment records this.

**Composition decision (no new behaviour, no switch)**
- The merged call replaces the requirement planner call and yields the ledger. B4b's loop re-plans the AUDIT plan via `auditor.replan_region` on that ledger, after the first `reconcile`, and never calls the planner or the merged step. So with `merged_vlm.mode: on` the loop runs where B4b runs it, the merged call stays where M3a puts it, and a re-plan passes the same `reconcile_audit_plan` and `same_requirement_state` checks as a first plan. The fail-closed skip was NOT needed: the test shows the merged path does not change the audit plan.
- The loop keeps B4b's own skip when an auto-reference stage is composed (`self._auto_references is not None`), so the merged auto-reference concept path never meets the loop.
- New `tests/unit/test_merged_vlm_region_replan.py` (5 tests, labelled doubles: `TransportDouble` merged replies, `ReplanAuditor`, `FakeRegionCheck`; the planner provider double fails the test if called): the loop runs with `mode: on` (2 re-plans, 3 SAM checks, outcomes `out_of_region, out_of_region, in_region`); the merged call and the concept retrieval happen once (`transport.attempts == [NORMAL]`, `source.calls == ["gate-job"]`); every audit and re-plan invocation binds the same merged ledger object whose digest equals `outcome.ledger_sha256` and `bundle.ledger_sha256`; the accepted plan digest equals `outcome.audit_plan_sha256 == bundle.audit_plan_sha256 == region_replan.final_plan_sha256()`; exhausted re-plans keep the first plan with its records; a pre-review refusal after the loop (with and without an accepted re-plan) binds the plan it ends at, keeps `region_replan` and `merged_edit_rewrite`, and keeps `merged_seconds` out of the serialised bytes.

**Evidence scopes:** `test_evidence_hash_scopes.py` failed for 5 scopes (15 failures incl. the mutation cases) with `missing: merged_vlm_edit.py, merged_vlm_service.py`, no extras. `merged_reference_leak.py` and `merged_vlm_generation.py` are not in those import closures, so they were not added. Added exactly the two, in sorted position, to the four manifests (`flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`, `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`; capacity-one and global-edit inherit). No test, digest or fixture changed. These scopes' source hash changed (as in CI-FIX11): re-qualify at the GPU round; the PM records it.

**Checks (all through `test_slot`, `-n 2`, worktree `src`, once)**
- Run 1: region_replan x8, merged_vlm x13 + `test_merged_reference_leak.py`, golden, `test_correction_gate.py`, `test_requirement_runtime.py`, `test_gemini_flash_lite_planner.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_config_key_effect.py`: `16 failed, 1181 passed`. The 16: 15 evidence scopes (fixed below) and `test_json_depth.py::test_closed_capability_inventory`.
- `test_closed_capability_inventory`: red only for `correction_review_operator.py::region_verdict_from_preview` (scratch script: source-only `[region_verdict_from_preview]`, fixture-only `[]`). Expected; B6 fixes it. Not touched here.
- Run 2 after the manifest edit: `test_evidence_hash_scopes.py`, `test_flux2_private_http.py`, `test_gemini_reference_smoke.py`, `test_qwen21_qualification.py`, `test_images_edit_served_evidence.py`, `test_images_edit_capacity_one_qualification.py`, `test_images_edit_qualification.py`, `test_flux2_global_edit_qualification.py`, `test_json_depth.py`: `1 failed, 848 passed, 3 skipped` (the one failure is the B6 case above; skips: Linux procfs, canonical-`.venv` interpreter in a worktree, absent ignored diagnostic runs).
- New test: `5 passed` alone first, then again inside run 1 (the `test_merged_vlm_*.py` glob, 13 files with it).
- Lint on the 8 changed files (6 src, golden test, new test), once: `ruff check` `All checks passed!`; `ruff format --check` `8 files already formatted`; `flake8` no output; `mypy`: no error in any changed source file. The only error in a changed file is `tests\unit\test_auto_reference_off_golden.py:114: Cannot find implementation or library stub for module named "test_correction_gate"` (the unchanged import line from the base; mypy also reports 125 errors in other test modules it follows into, none mine, not touched).
- Scratch (`.tmp/m3a-merge`) deleted. No server or process left running. No Git writes; the index still shows `UU` for the three files (the PM stages and commits).

**Four labels**
- **Current status:** all three conflicts resolved, no markers; merge ready for the PM to stage and commit; one expected red (`test_closed_capability_inventory`, B6).
- **What was already done:** both sides' behaviour kept in the gate and runtime; nine golden pins recomputed with the strip proof; two modules added to four evidence manifests; composition test added.
- **What the next agent must do:** the PM stages (`git add` the three UU files, the new test, the four manifests) and commits the merge. B6 adds `region_verdict_from_preview` to `tests/fixtures/r3_depth_inventory.json`. Re-qualify the four evidence scopes at the GPU round. Residual: none from composition (no skip was needed).
- **What must not be repeated:** no full suite; no re-review of M3a or B4b; do not recompute the pins with a different procedure (use `runtime_config_sha256` on the loaded profile); do not add `merged_reference_leak.py` or `merged_vlm_generation.py` to the manifests unless the closure test names them.

**Configuration audit:** Configuration impact None. No new key, default, literal or switch. The two profile keys involved already exist in all nine pinned profiles (and the other profiles via their branches); no new override or refusal test was needed (their own tests ran green in run 1: `test_region_replan_config.py`, `test_merged_vlm_config.py`, `test_config_key_effect.py`). Retained literals in the changed path: manifest file names are `artifact-bound`; the test's scripted SAM texts and ids are `test-only`; none is a `defect`.

## M3b Step 0 (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `115c149b`, read-only so far)

No product edit, no Git write, no network, no GPU, no paid call, no test run. Read (code inspection only): this file (M3 plan, M3a report, fix round 1, merge), `merged_vlm_edit.py`, `correction_gate.py`, `edit_compiler.py`, `editor_contracts.py` (`EditRequest`), `reference_prompt_compiler.py`, `flux_correction_prompt.py`, `local_editor.py` (SDXL CLIP), `support_assembly.py:1981`, `reviewed_authorizations.py`, `openai_images_correction_route.py`, `edit_rounds.py`, `correction_production.py:399`, `best_effort_edit.py`. Not read: `.secrets/`. Requirements: R-261.

### 1. Where the edit prompt enters, route by route (code map, this worktree)

| Step | Today | M3b change |
|---|---|---|
| Gate | `merged_vlm_edit.py:123` `rewrite_evidence` returns digest + closed reason, `not_wired_to_editor`; `correction_gate.py:413-424` stores it on `PreEditorOutcome.merged_edit_rewrite`; the text is not kept | keep the admitted **text** and bind it into the bundle |
| Bundle and authorization | `CorrectionReviewBundle` (`correction_gate.py:106`); `reviewed_authorization_bundle_sha256` = sha256 of `bundle.model_dump_json()` (`reviewed_authorizations.py:2662`) is stored in every authorization (`:2712`) and re-checked by `_durable_review_bundle` | a new optional bundle field (`exclude_if None`) puts the rewrite into `review_bundle_sha256`, so a swap after minting changes the digest and the authorization no longer matches. `_validate_bundle_integrity` (`:1166`) rebinds it to ledger, audit plan and prompt digests |
| Route attempt | the route re-reads the authorization, then `replace(authorization.support_request, ...)` (`openai_images_correction_route.py:681`; Gemini `gemini_correction_route.py:489`), `prepare_auto_reference_support`, `composer.compose` → `support_assembly.py:1981` `EditRequest(...)` | route-attempt-only `SupportAssemblyRequest.rewritten_intent` (never stored: popped in `_encode_authorization` like `auto_references`, `:2698`), filled from a registry method that re-reads the durable bundle and requires its digest to equal `authorization.review_bundle_sha256` |
| `EditRequest` | no slot; `transport_prompt` (`editor_contracts.py:540`) bypasses code-owned text and stays rejected | `EditRequest.rewritten_intent: RewrittenIntent \| None` (text, `keep_pose`, `keep_layout`), dropped from serialization when `None` (the `_TRANSPORT_FIELDS` pattern at `:50`) so every old digest and golden is unchanged |
| FLUX.2 (Images Edit route) | `compile_images_edit_instruction` (`openai_images_editor.py:704`): `flux_reference_compact_v2` (`reference_prompt_compiler.py:345`) or `flux_correction_compact_v1` (`flux_correction_prompt.py:103`) | one shared renderer `rewritten_intent_lines(request)` appended after the code-owned preservation, roles and support |
| Qwen-Image | `qwen_image_indexed_v1` (`reference_prompt_compiler.py:317`), V06 template for plain requests (`edit_compiler.py:110`) | same renderer, after the roster and keep lines |
| Gemini (evaluation-only, decision 404) | `compile_gemini_instruction` (`:356`), captions bound to the text | same renderer (text only; captions unchanged); no new Gemini behaviour |
| SDXL inpaint | `sdxl_clip_v1` (`local_editor.py:764`) is a 77-token CLIP string that deliberately omits preservation text | **not applied**: no rewrite form; the route clears the field and records `rewrite_not_applied:route_has_no_rewrite_form` |
| Plan-side budget | `pre_review_check` (`correction_production.py:399`) counts the plan alone; the route guard `_prompt_budget_refusal` (`openai_images_correction_route.py:640`) counts the final text | a rewrite can turn an in-budget plan into a budget refusal at the route, so the route decides apply or drop **before** `compose`, by compiling plan fields plus the rewrite with the route's own counter (as `flux_prompt_preflight.compile_flux_plan_prompt`); unfit means drop and record, never a refusal |

### 2. Unknowns and failure modes

1. **Admission is nearly empty for natural language (the M3a F4, now visible).** `check_structured_edit_candidate` (`prompt_enhancement.py:612`) admits a rewrite only if it equals the original (`preservation_proven`) or its *structured* ledger equals the trusted one. A natural-language rewrite (the whole point) fails with `candidate_ledger_structured_incomplete`. Edit has no enhancer instance to ask a model (`requirement_runtime.py` composes none; the `candidate_check` docstring says generation only). So with today's authority M3b wires a complete path that admits few rewrites. Question 1.
2. **Re-edit rounds and reference passes.** `run_edit_rounds` and `run_reference_passes` rebuild requests from the same `support`; a field left in it would put the whole-job rewrite into a round that re-edits only the failed edits (a widening). Rounds, passes and automatic-reference routes must clear it.
3. **Reference roster and image indexes.** A model-written text cannot name `<image2>`; `_require_plan_texts_unindexed` (`reference_prompt_compiler.py:669`) refuses index tokens in plan text, so the rewrite is checked by the same function (closed `rewrite_image_index`), and rendered after the roster.
4. **Pose and layout (the brief's "decision 411").** `tasks/DECISIONS_INDEX.md` has no row 411 in this checkout; the pose and layout rule is row 409 (board `q-411`, applied for plan-less edits in `best_effort_edit.py:416-424`, constants `_KEEP_POSE_TEXT:125` and `_KEEP_LAYOUT_TEXT:127`). I read the brief's rule as that one. `CorrectionPolicy.allow_pose_change/allow_layout_change` default `False` (`contracts.py:105`). A rewrite may not widen them, so the code, not the model, appends the keep lines when a permission is false, and records both permissions with the rewrite. Question 4.
5. **Leak check inputs.** `carries_reference_text` needs the shown concept rows (`call.rendered.request.concepts`). They exist at the gate only, so the leak result is recorded in the bound record (`leak_check`, `min_span_bytes`) and is not recomputable from the bundle; every other check (hash, safe text, index, ledger and plan binding, size) is recomputed from the bundle. Residual: a forged durable bundle is outside the digest chain's threat model, as for the M2 evidence.
6. **Target budget.** `MergedTarget(max_prompt_tokens)` is injected and production passes none (`requirement_runtime.py:213`, no caller in `correction_production`). The route is unknown at the gate; the chain can hold several. Question 5.
7. **Order of checks.** `check_structured_edit_candidate` runs after the leak check, so a leaked text is refused with `merged_reference_text_leak` before it can be admitted.
8. **Bytes with the rewrite off.** `mode: off`, a refused rewrite, SDXL, rounds: every digest (bundle, authorization, `EditRequest`, compiled instruction, goldens) must stay byte-identical. Tested with goldens.

### 3. Fallbacks and the label guarantee

| Case | Result |
|---|---|
| No rewrite, leak, unsafe text, index token, strict check failed, over route budget, route without a form, round or pass | compiled instruction unchanged (the plan-derived text; the cap is none, because the plan stands); closed reason on the record. A refused rewrite adds **no** job cap and no VLM call |
| Rewrite admitted | additive section only; every code-owned requirement, preservation, role and support text stays; the editor can never lose a requirement or gain a permission |
| Durable bundle differs from the authorization digest | whole route attempt refused (closed `edit_rewrite_changed`), the same class as any bundle mismatch today; never a silent fallback to the compiled text |
| Label | the rewrite never changes verification: the post-edit verifier and the deliverable label read the plan's ledger, not the rewrite. `unverifiable` stays below `passed`; a test pins that a job with a rewrite and an unverified result is not `passed` |

### 4. Fixtures (the approved examples; the rewrite texts are scripted doubles, never model output)

| # | Input | Double reply and expected result |
|---|---|---|
| 1 | edit, vi, ex. 1 `Cho bé cầm một tô phở` (`pho_bo` kept) | rewrite `Add a bowl of beef pho held in the boy's hands` → `not_admitted: candidate_ledger_structured_incomplete`; compiled bytes equal the M3a bytes. Same example, double returns the user's own words → `preservation_proven`, section rendered with those words |
| 2 | edit, vi, ex. 2 negation (`khan_dong` excluded) | rewrite `Dress the boy in a five-panel tunic, no headwear` → not admitted as above. A rewrite that copies a `khan_dong` description span → `merged_reference_text_leak`, no section |
| 8 | edit, vi unaccented, ex. 8 | as ex. 2; the unaccented original is proven only by the structured check |
| 10 | edit, escalation refused | no plan, no rewrite, outcome `planner_incomplete` unchanged |
| P1 | ex. 2 with `allow_pose_change` false, `allow_layout_change` true | admitted double: section ends with the pose line only; both permissions are recorded and bound |
| P2 | a rewrite that says `make the boy sit down` with pose forbidden | the section still carries `Keep the pose ...`; the plan's own check (`audit_plan.py:765`) is unchanged |

No new user-visible behaviour: the user sees the same results unless an admitted rewrite adds the section; the section text is code-owned English.

### 5. Questions (ranked; my default applies if unanswered)

1. **Admission authority for edit.** *Default:* structural only (what M3a, the config docstring and the user-approved `structured_only` say), no second VLM call; expect a low admit rate for natural language until M5 measures it; the slot, binding and fallbacks are complete and a stronger check later is a change inside one function. *Alternative:* a separate batch M3c adds a model-checked edit admission (needs an enhancer-like candidate-ledger caller, one more call, lease and counters); or pause M3b until then. I recommend the default: the binding and compilers are needed either way.
2. **Section semantics.** *Default:* additive (restates the request, every plan text stays authoritative). *Alternative:* replace `REQUIRED OUTCOMES`, which I advise against (a model could drop a negative or a count).
3. **Where it applies.** *Default:* first full-plan pass on FLUX.2 and Qwen-Image Images Edit routes and Gemini; not SDXL, not rounds, not reference passes, not automatic-reference routes (an auto-reference synthesis rewrites the plan, so the rewrite no longer restates it).
4. **"Decision 411".** *Default:* it means row 409 (keep pose and layout, record the permission). Please confirm, or give the row if 411 is a new one.
5. **Target budget.** *Default:* no new key. `MergedTarget.max_prompt_tokens` for edit = the smallest token budget among the route chain's guarded routes (reuse `flux_budget_routes` / `qwen_budget_routes` inputs); a route without a counter uses its character bound; the route-time preflight is the final authority.

### 6. Plan and finish line

1. Pre-mortem first (high risk: authorization, evidence binding; decision 130): a fresh other-family agent catalogues the attack classes and I turn it into attempt-1 tests. Classes to include: swap of the rewrite after minting; bundle with and without the field (digest golden); round/pass leak of the field; index token and Unicode (zero-width, lone surrogate, tag block, bidi) in the text; leak in scripts without spaces; pose or layout widening; budget flip; SDXL; Gemini caption mismatch; concurrency of two attempts sharing one durable bundle.
2. S1 `EditRequest.rewritten_intent` + `rewritten_intent_lines` + the five compilers + SDXL refusal. S2 gate record: text + leak + strict check + permissions, `CorrectionReviewBundle.edit_rewrite`, `_validate_bundle_integrity`, `PreEditorOutcome` equality. S3 registry method, route-attempt field, clearing in rounds/passes/auto-reference, preflight with the rewrite, route record. S4 production target budget. S5 tests (Hypothesis: any text refused by `carries_reference_text`, index, unsafe or a flipped digest never reaches a compiler; properties on digest byte identity), goldens, docs. S6 checks and mutants.
3. **Finish line:** every Step 0 table row has a tracked test; with the field `None` or the route unsupported, bundle, authorization, `EditRequest` and compiled-instruction bytes equal the base (golden diff empty); a changed rewrite after minting is refused (test); rounds and passes never see the field (test); the leak check runs before anything reaches a compiler (test + mutant); ruff, format, flake8, mypy clean; 3-8 mutants killed; `## M3b report` written.
4. **Not in scope:** M4 escalation, M5 live, model-checked admission (question 1), the product concept source, any change to M3a behaviour except the bundle field and the `MergedTarget` source.

### 7. Configuration impact (CLAUDE.md section 5, decision 315)

No new profile key and no clamp. Reused: `merged_vlm.mode`, `merged_vlm.reference_leak_min_span_bytes` (leak span for edit, profile value), `merged_vlm.candidate_check` (unchanged: edit stays structural), `requirement_planner.*` atomic-excerpt limit, the route prompt budgets and counters (config-owned). New literals and their class: the rewrite section heading and closing line (`artifact-bound`: template text, hashed into `template_sha256`; the two keep-lines reuse the best-effort constants); the closed reasons `rewrite_image_index`, `route_has_no_rewrite_form`, `edit_rewrite_changed` and the rewrite record (`protocol-bound`); `RewrittenIntent` text bound reuses `MAX_TRANSPORT_PROMPT` (`protocol-bound` parser limit, the real limit is the route budget, a deployment value). Audit rows come with the report; override and refusal tests apply to the reused keys (leak span reaching the edit check; a missing/invalid span refused).

### 8. Not run

All checks, mutants and probes: not run (Step 0, read-only). Nothing is running; no scratch files created.

## M3b build record (GO from the PM read; PM answers Q1-Q5 as proposed; pre-mortem `.tmp/agy-work/merged-vlm-m3b-pm/REVIEW.md`)

**Fail-closed allowlist invariant (decision 130).** *A model-written edit prompt reaches an editor only as one single-line, visible-text additive section, and only if every one of these held: the text is safe (no control, separator, format or tag character except a joiner; whitespace collapsed to single spaces), it carries no shown reference text (`carries_reference_text`, first), no image index, it is the original or structurally ledger-equivalent to it, it fits every guarded route of the chain with the plan, it is bound into `review_bundle_sha256` and re-read from the durable bundle at the route attempt, the attempt is the first full-plan pass of a reference-free job on a route that has a rewrite form, and the code (never the model) appended the keep-pose and keep-layout lines for every permission that is false. Everything else, every refusal and every unknown, leaves the compiled instruction byte-identical to the base, with a closed reason on the record. A durable bundle that differs from its authorization refuses the attempt. The rewrite never enters verification or the deliverable label.*

**Deviation recorded up front (reason: exactness).** The route applies the rewrite only to a job with no reference at all (no explicit, curator or automatic reference). The pre-review token count equals the final prompt only without references (Qwen RoPE sizes depend on reference bytes), so the gate-time fit check is exact there and a later route refusal cannot flip a passing job. The compilers still render the section for any request (shared renderer); the route is what narrows it.

**Design choices made while building (inside the approved plan).**
- `RewrittenIntent` and the renderer live in `editor_contracts.py` (the leaf every compiler and evidence scope already imports; `flux_correction_prompt` cannot import `edit_compiler`), so no new module enters the evidence-hash scopes. The two keep-line texts move there; `best_effort_edit.py` imports them (same bytes, decision 409).
- The gate decides fit with a new optional `rewrite_fit_check` beside `pre_review_check` (all guarded routes of the chain, plan plus rewrite); `compile_flux_plan_prompt` takes the rewrite.
- The bundle carries `edit_rewrite` on the plain review path only; the synthesized (auto-reference) path carries none.

**Progress (written at the context nudge; sources only, nothing linted or tested yet).**
- Done in `src`: `editor_contracts.py` (`RewrittenIntent`, `normalize_rewrite_text`, `rewritten_intent_lines`, keep texts, `EditRequest.rewritten_intent` omitted when None); `edit_compiler.py` (V06 marker `REWRITTEN_INTENT_TEXT`, FLUX template flag); `flux_correction_prompt.py`; `reference_prompt_compiler.py` (qwen/flux-ref/gemini sections, template digest, index and reviewed-text checks); `flux_prompt_preflight.py` (`rewritten_intent` param); `local_editor.py` (SDXL refuses `route_has_no_rewrite_form`); `reference_multipass.py` (passes clear the field); `support_assembly.py` (`SupportAssemblyRequest.rewritten_intent` route-only, into `EditRequest`); `reviewed_authorizations.py` (wire None, popped, refused when set); `best_effort_edit.py` (keep texts imported); `merged_reference_leak.py` (`REFERENCE_TEXT_LEAK` moved here); `merged_vlm_edit.py` (`EditRewriteBinding`, `MergedEditRewrite`, `MergedEditPlanner.rewrite(policy=)`, `apply_rewrite_fit`, `leak_min_span_bytes` ctor arg, status `admitted` replaces `not_wired_to_editor`).
- Done since (still not linted/tested, import smoke passes): gate (`CorrectionReviewBundle.edit_rewrite` + integrity check, `_MergedTrace.result`, `rewrite_fit_check` ctor arg, `apply_rewrite_fit`/`withdraw_rewrite`, evidence status `bound` only when the bundle carries it, `admitted` otherwise); registry `edit_rewrite(authorization)` + `_stored_review_binding` key `edit_rewrite`; `edit_rewrite_execution.py` (`prepare_edit_rewrite_support`, `EditRewriteChangedError`) called by the openai-images and Gemini routes for the first pass only (rounds and passes keep the field-less `support`); production `rewrite_fit_check` (all guarded routes) and `_merged_edit_target` (smallest guarded budget; refuses a chain with no guarded route); `requirement_runtime` passes `leak_min_span_bytes` and the fit check.
- Test files being updated for the new ctor/status: `test_merged_vlm_gate_wiring.py` (done except two more asserts), `test_merged_vlm_region_replan.py` (import `LEAK_SPAN` from `tests/unit/merged_vlm_service_doubles.py`, pass `leak_min_span_bytes=LEAK_SPAN` to `MergedEditPlanner`).
- Test run helper: `.tmp/m3b/run.sh <files>` (test_slot, `-n 2`, scratch `.tmp/m3b`); import smoke `.tmp/m3b/smoke_import.py`.
- Tests written and green (run through `.tmp/m3b/run.sh`): `test_edit_rewrite_compilers.py` (55), `test_edit_rewrite_gate.py` (46), `test_edit_rewrite_route.py` (21), `test_edit_rewrite_production.py` (11), `test_edit_rewrite_isolation.py` (15); neighbours fixed for the new ctor/field (`test_flux_correction_prompt_budget.py`, `test_correction_production.py`, `test_openai_images_correction_route.py` doubles, `test_reviewed_authorization_bindings.py` inventory); the four evidence-hash manifests now name `edit_rewrite_execution.py` and `merged_reference_leak.py`.
- Done after that: ruff/format/flake8/mypy, 8 mutants, docs, catalogue map and the report below.

## M3b report (Sonnet 5.5 `claude-sonnet-5-5`, implementer, 2026-10-16, base `115c149b`, not committed)

**Result.** With `merged_vlm.mode: on`, an admitted model-written edit prompt now reaches the editor as one additive `REWRITTEN REQUEST` section of the compiled instruction on FLUX.2, Qwen-Image and Gemini, on the first full-plan pass of a job with no reference. It is bound into `review_bundle_sha256` (so into every authorization), re-read from the durable bundle at each route attempt, and refused with `edit_rewrite_changed` when the digest, plan, policy or recorded permissions differ. `carries_reference_text` runs first and again can never be skipped by admission; the keep-pose and keep-layout lines are written by the code for each permission that is false (row 409). Everything refused, dropped or unsupported leaves the instruction byte-identical and records one closed reason. SDXL never gets it; re-edit rounds, reference passes and automatic-reference routes clear it. The bundle carries it on the plain review path only. Mode `off` is unchanged (every template, digest and request dump; the nine profile digests and the off goldens are green). Because the edit admission is structural only (PM answer Q1), a natural-language rewrite is refused (`candidate_ledger_structured_incomplete`) until a model-checked admission is measured after M5; a rewrite equal to the original, or structurally equivalent for a tag prompt, is admitted. Production still passes no concept source, so `mode: on` stays refused there (R3-CONCEPT-RETRIEVAL). No Git write, network, GPU or paid call. Live behaviour, latency and the Claude escalation are not covered (M5, M4).

**Deviations (reasons).**
1. **Reference-free jobs only at the route.** The pre-review token count equals the final prompt only without references (Qwen RoPE sizes depend on reference bytes), so the gate-time fit check is exact only there. The compilers still render the section for any request; the route narrows it (`references_present`).
2. **Budget is checked at the gate, not dropped at the route.** The catalogue's route preflight drop (`rewrite_dropped:prompt_budget_exceeded`) became an optional `rewrite_fit_check` that needs plan plus rewrite to fit every guarded FLUX and Qwen route of the chain; a failed or erroring check withdraws the rewrite (`rewrite_budget_exceeded`) and never fails the job. Each route's own guards (transport gate, final recount) remain the last authority. Gemini counts as fitting (no token budget); SDXL never gets a rewrite.
3. **Route-side non-application reasons** (`merged_off`, `route_has_no_rewrite_form`, `no_rewrite`, `references_present`) are returned by the helper but have no new result field: they are deterministic from route and plan, and the instruction digest shows whether the section was sent. No evidence record, job state or schema was added.
4. **Evidence statuses** are `bound` (the bundle carries the text), `admitted` (checks passed, outcome has no bundle: no-op or blocked), `not_admitted` (closed reason), `not_produced`. `not_wired_to_editor` is gone.
5. **Catalogue facts corrected from the code:** the keep-line texts are the real `best_effort_edit` constants (moved to `editor_contracts`, same bytes), the image-index detector is `prompt_image_indexes`, and the safe-text rule is the new `normalize_rewrite_text` (collapse whitespace, refuse control, separator, format except joiners, surrogate, private-use and tag characters, and `{{` / `}}`). A tag-character reply is refused earlier by the merged service (`not_produced`, `prompt_invalid`).
6. **`merged_target` is built in production** from the route chain (smallest guarded budget, family of the first guarded route); a chain without a guarded route is refused when mode is on.

### Catalogue map (`.tmp/agy-work/merged-vlm-m3b-pm/REVIEW.md`)

Files (`tests/unit/`): `K`=`test_edit_rewrite_compilers.py`, `G`=`test_edit_rewrite_gate.py`, `R`=`test_edit_rewrite_route.py`, `P`=`test_edit_rewrite_production.py`, `I`=`test_edit_rewrite_isolation.py`.

| Class | Catalogue test / property | Status and where |
|---|---|---|
| 1 Unicode and spelling | 1 zero-width and bidi; 2 image index; property 1 | covered: `G::test_edit_rewrite_refuses_zero_width_bidi_tag_and_image_index_tokens`, `G::test_a_tag_block_reply_never_becomes_a_prompt_at_all`, `K::test_the_intent_record_refuses_unsafe_or_indexed_text`, `K::test_property_*` (normalizer fixed point and no hidden character), `G::test_property_a_reply_is_bound_only_when_it_is_safe_unindexed_and_equivalent`. NFD/NFC: not applicable, no folding (the leak check folds, M3a) |
| 2 Negation and quantity | 3 cannot override requirements; 4 row 409 lines; property 2 | covered: `K::test_the_rewrite_cannot_replace_or_reorder_a_plan_requirement`, `K::test_edit_rewrite_additive_section_appends_row_409_lines`, `K::test_the_keep_lines_follow_the_permissions_and_only_the_code_writes_them`, `R::test_an_allowed_permission_adds_no_keep_line_and_a_forbidden_one_adds_it`; divergence from the ledger: `G::test_a_rewrite_that_is_not_equivalent_to_the_ledger_is_refused_with_its_closed_reason` and the M3a structured-check tests |
| 3 Identity and binding | 5 digest; 6 rounds and passes; 7 SDXL; property 3 | covered: `G::test_modified_edit_rewrite_fails_bundle_sha256`, `G::test_a_bundle_whose_rewrite_belongs_to_another_ledger_or_prompt_is_refused`, `G::test_a_durable_binding_that_was_tampered_with_is_refused_on_reload`, `R::test_modified_edit_rewrite_fails_bundle_sha256_with_edit_rewrite_changed`, `R::test_a_binding_that_no_longer_matches_the_verified_request_fails_the_attempt`, `R::test_the_route_composes_the_first_pass_with_the_rewrite_and_rounds_without_it`, `K::test_re_edit_rounds_and_passes_clear_rewritten_intent`, `R::test_sdxl_clears_rewrite_and_records_route_has_no_rewrite_form`, `R::test_the_sdxl_route_never_receives_the_rewrite`, `K::test_sdxl_clips_the_rewrite_and_records_route_has_no_rewrite_form`, `R::test_a_job_with_references_gets_no_rewrite`, `G::test_an_automatic_reference_route_drops_the_rewrite`, `I::test_only_the_reviewed_modules_name_the_rewritten_intent` (fail-closed allowlist of readers) |
| 4 Reference-text leaks | 8 leak refused; 9 leak before admission; property 4 | covered: `G::test_edit_rewrite_with_shown_concept_description_refused_with_reference_text_leak`, `G::test_leak_check_runs_before_admission` (patched admitting check proves the order), `G::test_unspaced_script_leak_is_caught_by_the_byte_span`, `G::test_the_leak_span_is_a_profile_value_and_reaches_the_edit_path`; span boundary properties are the M3a `test_merged_reference_leak.py::test_property_*` |
| 5 Protocol and platform | 10 over budget dropped; 11 smallest budget; line endings; property 5 | covered: `G::test_rewrite_exceeding_route_token_budget_dropped_cleanly`, `G::test_a_fit_check_that_raises_withdraws_the_rewrite_and_never_fails_the_job`, `G::test_only_an_exact_true_from_the_fit_check_keeps_the_rewrite`, `P::test_smallest_guarded_route_budget_enforced_at_gate`, `P::test_the_fit_check_counts_the_plan_with_the_rewrite_on_every_guarded_route`, `P::test_the_plan_alone_fitting_does_not_make_the_rewrite_fit`, `K::test_cross_platform_line_endings_identical`. Deviation 2: the drop is at the gate |
| 6 Concurrency and lifecycle | 12 immutability; concurrent attempts; cancellation; property 6 | covered: `K::test_edit_request_and_rewritten_intent_are_strictly_immutable`, `K::test_the_compilers_render_the_same_bytes_under_concurrent_use` (32 calls over 8 threads). Not applicable: lease release on cancellation (M3b adds no lease; M3a `test_merged_vlm_service.py` covers it) |
| 7 Failure paths | 13 byte-identical; 14 label ignores rewrite; 15 unverifiable never passes; property 7; cloud fallback | covered: `K::test_the_unset_field_leaves_the_request_dump_and_every_digest_unchanged`, `G::test_a_refused_rewrite_leaves_the_bundle_bytes_as_they_were`, `I::test_refused_rewrite_leaves_compiled_instruction_byte_identical_to_base`, `I::test_post_edit_label_reads_plan_ledger_ignoring_rewrite`, `I::test_unverifiable_post_edit_result_never_yields_passed_label` (property over `edit_label_for`), plus the green off goldens and nine profile digest tests. Not applicable: cloud fallback (no route or provider choice changed) |
| Examples | 1, 2, 8, 10; P1 pose forbidden; P2 | covered as far as the structural-only admission allows: natural-language Vietnamese, Japanese, Hindi, Arabic and German prompts are never bound without proof (`G::test_a_natural_language_prompt_of_any_script_is_never_bound_without_proof`); the tag-prompt rewrite is bound with its permissions (`G::test_an_equivalent_rewrite_is_bound_into_the_review_bundle`). **Deferred to the model-checked admission (after M5):** a natural-language rewrite reaching the editor for examples 1, 2, 8, 10 |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Rewrite on/off | `merged_vlm.mode` (now also read by the route seam and the production merged target) | existing `Literal` and cross-field rules | all profiles `"off"` | `R::test_the_route_composes_the_first_pass_with_the_rewrite_and_rounds_without_it` (`on`) vs `..._when_the_step_is_off`; `P::test_there_is_no_target_while_the_step_is_off`; existing `test_merged_vlm_config.py` refusals | configurable |
| Leak span | `merged_vlm.reference_leak_min_span_bytes` (now read by the edit leak check; the binding records it) | existing `StrictInt >= 1`; planner refuses a non-positive or non-int | existing | `G::test_the_leak_span_is_a_profile_value_and_reaches_the_edit_path` (24 vs 4096); `G::test_the_planner_refuses_an_invalid_leak_span`; config refusals | configurable |
| Edit admission rule | none: structural only (PM answer Q1); `merged_vlm.candidate_check` stays generation-only | n/a | n/a | `G::test_a_rewrite_that_is_not_equivalent...`; a model-checked admission becomes a profile option after M5 | safety-bound (user-decided scope, recorded; not a hidden default) |
| Prompt budget | reused: route counter `limit` (FLUX), `qwen` contract `max_prompt_tokens`, `max_prompt_characters`; no new key | existing counter and route validation | existing | `P::test_smallest_guarded_route_budget_enforced_at_gate`, `P::test_the_plan_alone_fitting_does_not_make_the_rewrite_fit`; a chain without a guarded route is refused (`P::test_a_chain_without_a_guarded_route...`) | configurable (reused keys) |
| Route chain and per-route rewrite form | `correction.candidate_policy.route_chain`, route `prompt_projection` | existing | existing | `R::test_the_sdxl_route_never_receives_the_rewrite`, `P::test_the_family_follows_the_first_guarded_route_of_the_chain` | configurable (reused) |
| Pose and layout permissions | `CorrectionPolicy.allow_pose_change`, `allow_layout_change` (request policy), recorded in the binding | existing `StrictBool` | request field | `R::test_an_allowed_permission_adds_no_keep_line_and_a_forbidden_one_adds_it`; a differing permission fails the attempt (`R::test_a_binding_that_no_longer_matches...`) | configurable (request) |
| Atomic-excerpt limit of the structured check | reused `requirement_planner.max_atomic_excerpt_units` | existing | existing | M3a assembly tests | configurable (reused) |
| Rewrite text bound `MAX_TRANSPORT_PROMPT` (65,536) | code (the editor contract's own wire bound) | `RewrittenIntent` field | n/a | `K::test_the_intent_record_refuses_unsafe_or_indexed_text` (empty) and the contract tests | protocol-bound |
| Section heading, closing line, keep-pose and keep-layout texts | code, hashed into the template digest | fixed | n/a | `K::test_edit_rewrite_additive_section_appends_row_409_lines` | artifact-bound (the keep texts are the earlier row 409 bytes) |
| Closed reasons, statuses, bundle key `edit_rewrite` | code | closed sets | n/a | `G`, `R` | protocol-bound |
| Text safety categories, joiner allowance, brace refusal | code | `normalize_rewrite_text` | n/a | `K::test_property_*`, `G` Unicode parametrization | safety-bound |
| Models, providers, devices, dtype, workers, geometry, steps, seed, timeouts, retries, cache and output paths, lifecycle | none touched: no service or backend was added or changed, no new key | n/a | n/a | n/a | n/a (Configuration impact: one reused key now read on the edit path, one new route-only field, no new profile key) |

No retained literal in the changed path is a `defect`. `test-only`: the doubles' values (`LEAK_SPAN`, the SimpleNamespace route and registry doubles).

### Checks (each once on the final bytes unless noted)

- New tests: 5 modules, 154 test items at the first full run (`K` 55, `G` 46, `R` 21, `P` 11, `I` 15) and `K` now 61 after the line-ending test was added; Hypothesis under the derandomized `ci` profile: 3 properties in `K`, 1 in `G` (40 examples), 1 in `I`. Existing tests edited only for the new constructor argument, the renamed statuses, settings and request doubles that now carry `merged_vlm` / `rewritten_intent`, and the `qwen_dispatch` helper (two optional parameters).
- Slot run (`test_slot`, `-n 2`): the five new modules plus all `test_merged_vlm_*`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`, `test_edit_compiler`, `test_editor_contracts`, the FLUX/reference compiler and budget tests, `test_support_assembly`, `test_config_key_effect`, the authorization, gate, production and route tests and `test_deliverable_label`: **1566 passed, 3 skipped, 0 failed** (3 min 59 s). After it: `test_merged_vlm_contract.py` + `test_config_key_effect.py` + `test_merged_vlm_config.py` 177 passed (doc edits), `test_edit_rewrite_compilers.py` 61 passed (added test).
- The four evidence-hash manifests (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) now list `edit_rewrite_execution.py` and `merged_reference_leak.py`, exactly the two modules `test_evidence_hash_scopes.py` named.
- `ruff check`: All checks passed. `ruff format --check`: 35 files already formatted. flake8: clean (no output) on the 35 changed Python files. `mypy --platform win32` and `--platform linux` on the 23 changed `src` files (the project's mypy scope): "Success: no issues found" for both.
- Mutants (scratch copy `.tmp/m3b/mut`, focused tests, 2 workers): 8 run, 8 killed. M1 leak check skipped (killed by 2 `G` tests); M3 reference check removed in the seam (`R` case0/case1); M4 pose-permission check removed (`R` case0); M5 keep-pose condition inverted (`K`, 2 tests); M6 bundle ledger binding removed (`G` bundle test); M7 re-edit rounds receive the first-pass support (`R` route test); M8 an erroring fit check keeps the rewrite (`G` raising-check test); M9 registry digest comparison removed (`R` registry test). The first scratch run had `test_qwen_condition_size` assert against the repository `src`, so the scratch root carries copies of `src`, `tests`, `configs`, `contracts`, `prompts`, `docs` and `pyproject.toml`.
- Not run: live and paid calls, GPU, the Hypothesis `explore` profile, the full suite (CI is canonical), Windows-versus-Ubuntu CI, any model.

### Handoff

- **Current status:** M3b implemented, linted, typed and tested on CPU doubles; uncommitted in the worktree. No known failure in the files run. The PM commits. PM-owned files (`tasks/STATUS.md`, `tasks/DECISIONS_INDEX.md`) were not touched.
- **What was already done:** the slot (`EditRequest.rewritten_intent`, route-only `SupportAssemblyRequest.rewritten_intent`), the shared additive renderer and every compiler, the bundle-bound `EditRewriteBinding`, the registry re-read, the first-pass route seam for openai-images and Gemini, the gate fit check and production merged target, row 409 keep lines, 7 catalogue classes mapped, 154+ new tests, 8 mutants, docs (`prompts/README.md`, `prompts/vlm/merged-vlm.md`, config-effect note).
- **What the next agent must do:** M4 (Claude escalation and `escalation_timeout_seconds`); M5 (live latency and 2B behaviour on 8 GB and H200, and whether a model-checked edit admission is worth adding as a profile option, since structural admission refuses most natural-language rewrites); a product `MergedConceptSource` (R3-CONCEPT-RETRIEVAL) before any profile sets `mode: on`. If the PM wants rewrites on jobs with references, the fit check needs the reference sizes at the gate first.
- **What must not be repeated:** do not apply the rewrite on re-edit rounds, reference passes, automatic-reference routes or SDXL; do not store it in an authorization (it is read from the bundle per attempt); do not run the leak check after admission; do not add a single-value `Literal` or ceiling for the budget or the span; do not add a reader of `rewritten_intent` without extending the reviewed allowlist in `test_edit_rewrite_isolation.py`; type invisible characters in tests with `chr()` (the editing tool decodes `\u` escapes into literal characters).

## M3b review (Sonnet) (fresh reviewer Sonnet 5.5 `claude-sonnet-5-5`, 2026-10-16, git diff `115c149b..0479e595`, single pass, read-only)

**Verdict: READY.** No P0-P2 defect with a concrete wrong result. Eight P3 findings (test gaps, one report/doc overclaim, observations); none changes a runtime result of the shipped code. Fix F1-F4 at acceptance (one pass) or record them residual.

**What I ran** (all in a scratch under `.tmp/m3b-review`, removed; `test_slot`, `-n` not needed, no network, GPU or model): Hypothesis `--hypothesis-profile=explore` on the 5 new properties (5 passed, 10 s); five probes (text normalizer table, gate replies, structured check with and without `original_format`, bundle JSON round trip, a **real `CorrectionJobStore` + `ReviewedExecutionRegistry`** round trip of a bundle that carries a rewrite using `tests/registry_authority_fixtures.py`); 4 mutants (one above the cap of 3, because X2 and X4 ran in one batch), all survivors, none replaces a test.

### Findings

| # | Sev | Where | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P3 | `reviewed_authorizations.py:2367`; tests `test_edit_rewrite_route.py:213` | Mutant X1: `result["edit_rewrite"] = None`; 201 tests in the 4 new modules + `test_reviewed_authorization_bindings.py` | Survives. Expected: a test fails, because the durable path (store, `_stored_review_binding_uncached`, `registry.edit_rewrite`) is the whole binding claim, yet the route test stubs `_stored_review_binding` with a dict | The wiring could silently die (no rewrite ever applied; fail-safe, byte-identical) or break unnoticed. The **real path is correct**: probe with a real store gave rewrite carried, `record.sha256 == sha256(bundle.model_dump_json())`, `edit_rewrite()` returns it, a wrong `review_bundle_sha256` is refused (`authorization review bundle hash changed`) | One test with `review_registry` and a patched `review_bundle` fixture (what my probe did): rewrite round trip plus swapped digest refused | reproduced (mutant + probe) |
| F2 | P3 | `merged_vlm_edit.py:243` (call without `original_format`) | `check_structured_edit_candidate("global:twilight, entity:fox, attribute:red fox", original=ORIGINAL_TAGS, ...)`: default gives `(False, candidate_ledger_structured_incomplete)`; with `original_format=PromptFormat.TAGS` gives `(True, ledger_equivalence_verified)`. Through the gate: only the byte-identical reply binds (11 variants: space, tab, CRLF, case, newline, duplicate all refused) | Expected (report "structurally equivalent for a tag prompt, is admitted"; `merged-vlm.md` item 4): a reordered tag prompt is admitted. Observed: `ledger_equivalence_verified` is unreachable from the edit gate; the admitting set is `{original}` | Truthfulness of the report and of `prompts/vlm/merged-vlm.md` item 4; admit rate is lower than described; fail-closed, no unsafe result. Pre-existing from M3a (`rewrite_evidence` had the same call) | Pass the original prompt's declared format (`invocation.planning.original_prompt.declared_format`) and add a gate test for a reordered tag reply; or correct the two sentences | reproduced |
| F3 | P3 | `test_edit_rewrite_gate.py:539-566` | Same body with a counter, 150 examples | `bound 0 / total 150`. The property's strong assertions sit in the BOUND branch and are never reached; it proves only that random text is not bound | Hypothesis strength is nominal for the one gate property | Draw replies from the original with injected characters (zero-width, bidi, tag, an index token, braces) as well as random text, so both branches run | reproduced |
| F4 | P3 | `test_edit_rewrite_gate.py` (gate fixture policy at `_invocation`), `merged_vlm_edit.py:258` | Mutant X5: `allow_layout_change=policy.allow_pose_change`; 143 tests | Survives. Step 0 fixture P1 (pose forbidden, layout allowed) is never run through the real gate: the gate tests use `CorrectionPolicy` with both false; the route and compiler tests use stub bindings | Row 409 recording is untested at its source. A wrong record fails closed at the route (`edit_rewrite_changed`, permission cross-check), so no widening, but the job would fail | Gate test with `allow_pose_change=False, allow_layout_change=True`: binding `(False, True)`, section carries the pose line only | reproduced |
| F5 | P3 | `correction_gate.py:1272` (`bundle.auto_references is not None` in the rewrite integrity clause); `edit_rewrite_execution.py:91` (`auto_reference_use`) | Mutants X2, X4 | Both survive 143 tests. Both are defence in depth behind the gate withdraw and the route's other references checks | Untested guards | One parametrized case each | reproduced |
| F6 | P3 | `editor_contracts.py:71-96` | Table probe: U+034F (CGJ), U+FE0F, U+E0100 (variation selector supplement), U+3164, U+2800 pass `normalize_rewrite_text`; `<ima` + U+034F + `ge2>` gives `prompt_image_indexes == ()` and a valid `RewrittenIntent`. Joiner U+200D inside `<image2>` is caught (the detector strips `Cf`) | Expected: no invisible character survives. Observed: invisible `Mn`/`Lo`/`So` characters survive, and CGJ splits an index token | Same posture as the existing plan-text check (`_require_plan_texts_unindexed` uses the same detector). Not reachable today (only the user's own byte-identical prompt is admitted, and it must not name an index through the detector). Matters when a model-checked admission lets model text in | Refusing every `Mn` is too broad (it carries Vietnamese tone marks); refuse U+034F, U+FE00-FE0F, U+E0100-E01EF and the filler set in the same function, and run the index detector after dropping them | reproduced (normalizer table) |
| F7 | P3 | `tests/unit/test_reviewed_authorization_bindings.py:749` | `ls tests/unit/test_edit_rewrite_binding.py` | The comment cites a test file that does not exist; no test proves that `_encode_authorization` refuses a set `rewritten_intent` (`reviewed_authorizations.py:2708`) or that a decoded authorization with the key is refused | Stale evidence pointer; untested refusal (the mutation of that clause was not run) | Point to a real test and add the encode refusal test | reasoned (grep) |
| F8 | P3 | `correction_gate.py:381` with `edit_rewrite_execution.py:98-104` | Reasoned: explicit-reference job, rewrite admitted and fit | Evidence says `bound`, the route never sends it (`references_present`); statuses do not say "sent". Together with deviation 3 (no route-side record), M5 cannot tell admitted from reached except by the instruction digest | Measurement ambiguity, not a result error | Name the route-side reason in the job record at M5, or let the gate withdraw with a closed reason when `explicit_reference_ids` is non-empty | reasoned |
| F9 | P3 | `correction_production.py:1255` | Reasoned: chain `[sdxl]` or `[gemini]` with `mode: on` | Production composition raises; the merged call (plan, verdicts) needs no edit budget in principle. `MergedTarget.max_prompt_tokens` is required by M3a's contract, so this is a consequence of that contract, not new | An SDXL-only 8 GB deployment cannot turn the merged step on. Today `mode: on` is refused anyway (no concept source) | Decide at M5: allow a target with no budget for a non-guarded chain | reasoned |

### The three listed deviations

1. **Reference-free jobs only at the route: accept.** Reason holds (RoPE sizes depend on reference bytes, so the gate count is exact only there), the narrowing is fail-closed and stricter than the PM's Q3. Cost: no job with a retrieved reference (explicit or automatic) gets a rewrite, which is most of the product examples 1, 2 and 8 when the stage attaches a reference. F8 is the observability gap.
2. **Budget checked at the gate instead of a route drop: accept.** The check is exact where the rewrite is applied, an error or a non-`True` result withdraws (tested), and every route guard stays the last authority. Harm: a rewrite that fits the first route but not a fallback route is dropped although the first would run (conservative).
3. **No route-side result field: accept with F8.** The instruction digest shows whether the section was sent; no schema or state was added.

### Coverage table

| Dimension | Result |
|---|---|
| Rewrite reaches only the allowed routes and passes | clean: seam order is merged-off, no-form (SDXL), registry read, permission/plan check, references, apply; rounds, `edit_rounds.py:180-205` compose from `support` without the field; reference passes get `support` too (`reference_multipass.py` clears as a backstop); SDXL compiler refuses (`local_editor.py:762`) |
| `review_bundle_sha256` binds the rewrite; per-attempt re-read refuses a swap | clean in the real path (probe through a real store); the tests only stub it: F1 |
| `carries_reference_text` before admission and before the editor | clean: `merged_vlm_edit.py:226-238` runs after normalization only and before the index and structural checks; mutant M1 (implementer) kills; not recomputed at the route (acknowledged residual, bundle is hash-bound) |
| Row 409 keep lines | clean in code (`rewritten_intent_lines`, permissions from the policy, route cross-check); gate-level recording untested for differing permissions: F4 |
| Byte identity on refusal | clean: field omitted when `None` (`_TRANSPORT_FIELDS`), `exclude_if` on the bundle, template identical without a section, wire field popped; off goldens and the nine profile digests were green in the implementer's run |
| Deadlines, cancellation, retries | clean: the seam is bounded I/O, `CancelledError` is not swallowed (`except Exception`), a transient store error becomes `edit_rewrite_changed` (fail-closed), each attempt re-reads; the fit check is synchronous like `pre_review_check` |
| Concurrency | clean: frozen models, no shared mutable state, the durable bundle is read-only per attempt |
| Unicode | clean for NFC/NFD (no folding; only a byte-identical reply binds, an NFD/NFC difference refuses), zero-width, bidi, tag, surrogate, private-use, line separators, NEL, fullwidth `＜image2＞` (NFKC in the detector), `{{`; gap: invisible `Mn` and CGJ: F6; cross-script homoglyphs are not relevant while only the original binds |
| Evidence-hash manifests | clean: the four manifests name the two new modules; `test_evidence_hash_scopes` was in the implementer's run |
| Tests fail on the old code | yes, all new tests need the new field or function; strength gaps: F1, F3, F4, F5, F7. Hypothesis `explore` green |
| Configuration audit (decision 315) | clean: no new key, no clamp; reused keys named with override and refusal tests; literals classified; `MAX_TRANSPORT_PROMPT` is a wire bound; the "chain needs a guarded route" refusal is a contract consequence: F9 |
| Docs | consistent with the code except F2 (item 4) and F7; `implementation-notes.md` and AGENTS/CLAUDE are PM-at-acceptance (decision 113) |
| Secrets, network, cost | clean: no new call, key or provider |

### Judgement: the model-checked admission

Structural-only admission binds only the byte-identical reply (F2), so examples 1, 2, 8 and 10 never reach the editor rewritten, and the reference-free narrowing removes most of them again. The smallest safe design that follows:

1. **Free first step:** pass the declared prompt format (F2) so a reordered tag prompt is admitted without a model.
2. **Model-checked admission as a profile value:** extend the existing `merged_vlm.candidate_check` (today generation-only) to edit, values `structured_only` (today's default) and `model_checked`. For `model_checked`, after the unchanged order (safe text, leak check, index), one candidate-ledger extraction over the rewrite text through the same lease (the call `PromptEnhancer` already makes for generation), then the unchanged strict `ledger_mismatch(trusted, candidate) is None`. Nothing else changes: additive section, code-written keep lines, bundle binding, fallbacks. Every failure of the call (timeout, invalid JSON, mismatch) refuses with a closed reason and costs no job cap. Add F6's character set first, because model text now reaches the editor.
3. **Cost and risk:** one more VLM call on the critical path (decision 386: 40 s H200 target), and a 2B extractor can be wrong the same way as the rewriter, so its false-accept rate must be measured on the pre-registered set before the profile value is set to `model_checked` anywhere.

**Order: put this small step (items 1 and 2, default `structured_only`) before M5, and have M5 run both arms** (`structured_only` and `model_checked`) on the user-judged set. Reason: M5 is the expensive live round; with the current admission it cannot measure the rewrite at all, and the M3b report defers the decision to "after M5", which would need a second live round. If the PM prefers not to extend M3b's scope, the alternative is to run M5 on the conduit alone and accept that the rewrite arm is unmeasured. Independently, decide at M5 whether jobs with a reference deserve a route-time exact fit (deviation 1), because that, not the admission, bounds the reach on examples 1, 2 and 8.

**Not run:** full suite, GPU, network, paid calls, the other 8 mutants of the implementer, any replay. Scratch removed (`.tmp/m3b-review`, and the `.tmp/hypothesis` and `.tmp/tests` that the test runs created); no code, PM-owned file or Git state was changed.

## AUTO PROGRESS 2026-10-16T21:24:28+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-merged-vlm-m3b):
  - `## r3-merged-vlm-m3b-20261016`
  - `M src/image_correction/best_effort_edit.py`
  - `M src/image_correction/correction_gate.py`
  - `M src/image_correction/correction_production.py`
  - `M src/image_correction/edit_compiler.py`
  - `M src/image_correction/editor_contracts.py`
  - `M src/image_correction/flux_correction_prompt.py`
  - `M src/image_correction/flux_prompt_preflight.py`
  - `M src/image_correction/gemini_correction_route.py`
  - `M src/image_correction/local_editor.py`
  - `M src/image_correction/merged_reference_leak.py`
  - `M src/image_correction/merged_vlm_edit.py`
  - `M src/image_correction/merged_vlm_generation.py`
  - `M src/image_correction/openai_images_correction_route.py`
  - `M src/image_correction/reference_multipass.py`
  - `... 9 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/tests/unit/test_merged_vlm_region_replan.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/tasks/R3_MERGED_VLM_TASK.md`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/tests/unit/test_merged_vlm_gate_wiring.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/tests/unit/merged_vlm_service_doubles.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/src/image_correction/merged_vlm_edit.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/src/image_correction/correction_gate.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/.tmp/m3b/smoke_import.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/.tmp/m3b/run.sh`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/src/image_correction/requirement_runtime.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-merged-vlm-m3b/src/image_correction/correction_production.py`
- last assistant text: Writing progress to the task file now, then continuing.
