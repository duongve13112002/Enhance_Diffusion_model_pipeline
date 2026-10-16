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
