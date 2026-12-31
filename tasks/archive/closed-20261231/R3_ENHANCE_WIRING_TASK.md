> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ENHANCE-WIRING task (attempt 1)

## Task brief

- **Task name:** R3-ENHANCE-WIRING a1 (the enhancer sees references; per-generator prompts; additive ledger check). Task 7 of `GEN_PIPELINE_TASK_SPLIT.md`.
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** high-risk; Claude Code, Sonnet 5.5, `sonnet-implementer-high`. Reviewers: `opus-qa-high` and Gemini.
- **Reasoning effort and reason:** high; negation and quantity checks, evidence binding, `prompt_enhancement.py` sits in four evidence hash scopes.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** modes `off`, `caller`, `vlm`, `caller_or_vlm` by configuration; references reach the VLM and their hashes enter the lineage; one template per generator family; an additive ledger check for generation only; index-token refusal; budget on the composed prompt.
- **Current status:** implemented, self-reviewed, tested; awaiting review.
- **What was already done:** base `432b11b` (GEN-PLANNER integrated). No retrieval or orchestrator code is touched.
- **Scope and affected files:** `src/image_correction/prompt_enhancement.py`, `vlm_prompts.py`, `config.py` (only the `generation_pipeline.enhancement` block and its cross-field validator), `image_generation_client.py` (two lines), `prompts/vlm/prompt-enhancer-{flux2,qwen-image,gemini}.md`, `configs/dev.yaml`, `configs/linux-h200.yaml`, `tests/unit/test_generation_enhancement.py`.
- **Expected output / acceptance:** see the brief; checked in the completion report.
- **Constraints:** no commit; no PM-owned file edited; no network, GPU or model load.
- **What must not be repeated:** do not re-derive the wire path or the `InlineImageAttachment` contract (Research evidence).

### The user's own words (acceptance)

- "có thể nhờ con VLM từ những bức ảnh reference + prompt để tạo ra final prompt cho từng model nha"
- "sau đó đưa prompt/enhance prompt (với enhance prompt lấy từ enhance prompt input (nếu có) còn ko lấy prompt + reference để VLM nó edit ok hơn)"
- "Cho thêm chi tiết không bbắt buộc" (enhancement may add non-mandatory details)
- "Thêm chế độ caller_or_vlm (Recommended)" (decision 227a, R-231)

### Research required before code

- The `enhance` signature and callers at `432b11b`; how `request_inline_completion` sends images with the installed `openai` SDK.

### Configuration impact

| Setting | Schema class and file | Profiles | Notes |
|---|---|---|---|
| `generation_pipeline.enhancement.mode` (`off`, `caller_supplied`, `vlm`, `caller_or_vlm`) | `GenerationEnhancementSettings` in `config.py` | `configs/dev.yaml`, `configs/linux-h200.yaml` (`"off"`) | replaces the role's `vlm.enhancement.mode` for the generation pipeline only |
| `...verify_caller_supplied` | same | both `false` | one ledger call on a caller prompt |
| `...ledger_check` (`strict`, `additive`) | same | both `additive` | `additive` exists only in this generation block; `vlm.enhancement` has no such field, so correction stays strict |
| `...prompt_ids.{flux2,qwen_image,gemini}` | same, checked against `GENERATION_ENHANCER_PROMPT_IDS` in `vlm_prompts.py` | both name the V01 templates | one approved template per family |
| `...max_reference_images` | same, plus fit rule in `RuntimeSettings._validate_generation_enhancement` | both `4` | references the enhancer role sees |
| Unchanged, reused | `vlm.enhancement.{calls_per_request,verification_calls_per_request,call_timeout_seconds,timeout_seconds,max_output_tokens}` | | budgets and deadlines of the enhancer role |

Hash scopes whose digest changes (a byte change in a listed module stales the evidence): `prompt_enhancement.py`, `vlm_prompts.py`, `config.py` and `image_generation_client.py` are listed by the scopes of `flux2_private_http` (flux-http, also flux-service for `image_generation_client.py`), `gemini_reference_smoke`, `images_edit_served_evidence` (served and capacity-one), `qwen21_qualification` (qwen-http). `config.py` is also in `gemini_smoke` and `embedding_live_smoke`; `image_generation_client.py` also in `editor_concurrency_smoke` and `flux2_service_concurrency_smoke`. `prompt_enhancement.py` now imports `reference_prompt_compiler.py`, which the four top scopes already list; `test_evidence_hash_scopes.py` (closure equality) passes. The PM schedules requalification. **The complete list is in Attempt 2 (F6); this paragraph was incomplete.**

## Completion report

- **Work completed:**
  - `prompt_enhancement.py`: `enhance(..., references, generator_family, compose)`; `PromptEnhancer(..., generation=...)`, `.mode`; `ledger_additive_mismatch`, `ledger_added_details`, `image_index_refusal`, `prompt_budget_refusal`; `_untrusted_ledger`, `_values`, `_bindings` extracted unchanged from `ledger_mismatch`; the strict path is untouched.
  - `vlm_prompts.py`: `GENERATION_ENHANCER_PROMPT_IDS`, `VlmPromptRenderer.generation_enhancer_system(prompt_id)`, three approved templates, revision read from the ID suffix (V06 suite unchanged).
  - `config.py`: `GenerationEnhancementSettings`, `GenerationPipelineSettings` (only `enhancement`), `RuntimeSettings.generation_pipeline` (omitted from dumps when absent or off, so no profile digest changes), cross-field validator.
  - `image_generation_client.py`: mode comes from `enhancer.mode`; a generation-pipeline enhancer is refused at admission (Attempt 2, F8; the a1 `caller_or_vlm` admission was removed).
  - New templates, profile blocks, 91 tests.
- **Result and evidence (all unit / mock_contract; no live inference):**

| Check | Command (all through `test_slot.py`, `-n 2`, `ANTHROPIC_*` removed) | Result |
|---|---|---|
| New tests | `pytest tests/unit/test_generation_enhancement.py -q` | 91 passed |
| Delta suites | enhancement modes, vlm selection (2), vlm prompts, image generation (3), config (2), wp12 profiles (2), noncomposable profiles, b3 setup, hash scopes, auto-reference config, automatic config, reference prompt compiler, prompts | 1296 passed, 22 skipped (all in `test_wp12_a2_profiles.py`: "profile has no editor section", pre-existing) |
| Final re-run | new file + `test_prompt_enhancement_modes.py` + `test_evidence_hash_scopes.py` | 211 passed |
| Ruff | `ruff format --check` on the 5 changed Python files | `5 files already formatted`; `ruff check`: `All checks passed!` |
| mypy | `mypy src` | `Success: no issues found in 229 source files` |
| Mutants (copied tree, allowlisted dirs) | 15 mutants on the changed lines, focused tests `test_generation_enhancement.py` + `test_prompt_enhancement_modes.py` | 15 killed, 0 survived |

  Mutants: M1 count rule drops-only; M2 added negation allowed; M3 dropped negation allowed; M4 missing requirement ignored; M5 identity addable; M6 binding check reversed; M7 script check removed; M8 role call without images; M9 reference bound +1; M10 `caller_or_vlm` not a caller mode; M11 candidate index tokens not refused; M12 composed budget on candidate; M13 details labelled mandatory; M14 additive mode runs strict; M15 verify option accepted in `vlm` mode.
- **Important changes and reasons:**
  - **Where the settings live.** The brief names `generation_pipeline.enhancement`, which is a new block; `vlm.enhancement` keeps the role budgets and the legacy (correction and root `generation`) behaviour, so nothing existing changes. The generation block owns mode, verify option, ledger check, templates and reference count, and wins inside the generation pipeline (`PromptEnhancer.from_resolved(..., generation=...)`). Without it every behaviour is byte-identical.
  - **Merge note for the PM.** GEN-RETRIEVAL defines its own `GenerationPipelineSettings` (field `retrieval`, `_omit_off_generation_pipeline`) and the `generation_pipeline:` YAML key in the same files. Mine has only `enhancement`. Merge as one class with both required sections, and make the omit rule `retrieval.mode == "off" and enhancement.mode == "off"`. In `RuntimeSettings` both add a `generation_pipeline` field next to `generation:`.
  - **Index tokens (interpretation of "that do not bind to a supplied reference").** Allowlist: a candidate (VLM-written or caller-supplied) with any recognised index token is refused, because the code roster is the only source of tokens; the reason says whether the token names no supplied reference (`candidate_image_index_unbound`) or collides with one (`candidate_contains_image_index`). An original prompt that already names an index makes no VLM call (`original_prompt_*`), and a reference label that names an index is refused. This is stricter than "unbound only"; PM please confirm. Attempt 2 widens the phrasing the enhancer refuses (F5).
  - **Added kinds.** COUNT, NEGATIVE and IDENTITY are never added; ENTITY, ATTRIBUTE, RELATION, EVENT, GLOBAL may be (recorded `mandatory: false`). IDENTITY is my decision (a name read off an image is an identity claim, not a detail); reversible. Attempt 2 adds the scope rule (no ENTITY beside a NEGATIVE or COUNT; bound additions only to entities no NEGATIVE binds).
  - **Cause names.** `lineage.reason` is the precise code (`requirement_dropped`, `requirement_changed`, `count_changed`, `negation_added`, `identity_added`, `binding_changed`, `script_changed`, `candidate_*_untrusted`); `lineage.rejection_class` is `ledger_additive_mismatch` for every additive rejection.
  - **Composed budget.** `compose(candidate)` is supplied by the orchestrator (candidate plus code roster). An overflow does not reject the candidate; the lineage records `composed_prompt_fits: false` and `roster_over_budget: true` so the orchestrator drops references and the roster (design 3.3 item 4) and caps the outcome. A candidate that overflows alone is still refused. The plain-prompt-plus-roster case is the orchestrator's; `prompt_budget_refusal` is public for it.
  - **Committed `max_reference_images`.** 4 in both profiles. N078 suggested 9 for H200, but the committed H200 VLM slot context (16384 / 2 slots, 1024 tokens per image, 2048 output) fits at most 5, and the validator now refuses larger values (override test with a bigger context).
  - **Rejected alternatives.** A deterministic text scan for numerals or negation words in added details (language-bound denylist, false rejections; the original ledger verifies the final image anyway). Rewriting reference labels inside the enhancer (would alter evidence); labels are refused instead. A third settings copy in `vlm_selection.py` (state each fact once).
- **Problems, risks and remaining work:**
  - The additive check trusts the candidate ledger's kinds. A detail the extractor classes as ATTRIBUTE but that carries a number or a negation is not caught by the ledger rules. Protection: verification judges only the original ledger, and additions are non-mandatory.
  - A detail added inside an original requirement's span changes that requirement's text and is rejected as `requirement_changed` (conservative, falls back to the plain prompt).
  - Template writing guidance per family is unmeasured (assumption); the R3-E2E quality review decides.
  - Docs not updated by design (docs once, at acceptance): `prompts/README.md` registry rows, N078 section 3.3/4 status, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`.
  - ATK-ENH-ID-03 (final verification uses the original ledger) belongs to GEN-SELECT-ACCEPT; here the lineage keeps `original_ledger_sha256` and labels additions non-mandatory.

### Research evidence

| Question | Source (file plus version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| `enhance` signature and callers at `432b11b` | `prompt_enhancement.py:325-336` (signature), `:372-390` (modes), `:480-488` (`images=()`), `:559-567` (ledger call `images=()`), `:436-454` (budget); `image_generation_client.py:234-245`, `:253`, `:319-328`; `vlm_prompts.py:129`, `:226`; `vlm_selection.py:48`, `:167-210` | raw | one caller (`ImageGenerationClient`), no references, one prompt, strict check, caller prompt only in `caller_supplied` | source-verified |
| How images reach the SDK | `qwen_client.py:984-1129` (`request_inline_completion`, `_build_inline_messages`): per attachment `{"type":"text","text":"IMAGE_LABEL: <label>"}` then `{"type":"image_url","image_url":{"url":"data:<media>;base64,..."}}`, then the user text; `:539-595` `chat.completions.create(messages=...)` on `AsyncOpenAI`; openai 3.13.0 `types/chat/chat_completion_content_part_image_param.py:10-40` (`image_url.url` is a URL or base64 data, `type` `image_url`) | raw | references are real image bytes in the chat message; max 66 images and unique `image_id` (`:1042-1048`) | source-verified |
| `InlineImageAttachment` contract | `qwen_client.py:365-446` | raw | label 1..256 chars without CR/LF/NUL, sha256 must equal the bytes, media type allowlist; accepts `AutomaticReferenceImage` carriers | source-verified |
| Index-token grammar | `reference_prompt_compiler.py:114-121`, `:293-302` | raw | NFKC, format characters removed, casefold; `<imageN>`, `image N`, `img N`, `picture N`, `reference N` | source-verified |
| Ledger kinds and bindings | `audit_plan.py:41-49`; `requirement_ledger.py:222-248` | raw | eight kinds; `depends_on` and `binding_evidence` carry bindings | source-verified |
| VLM context fit | `config.py` `VisionSettings` (`context_size`, `image_max_tokens`, `server_parallel_slots`); existing rule near `_validate`'s `largest_output + images * image_max_tokens` | raw | per-slot context bounds output plus images | source-verified |
| Mode and ledger design | N078 sections 3.3, 4, 5, 6; `GEN_PIPELINE_TASK_SPLIT.md` task 7; pre-mortem section 2 | summary | design inputs (Q1 answered by decision 227a) | documented |
| Per-family writing style in the templates | none | n/a | stylistic guidance only | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Enhancement mode | `generation_pipeline.enhancement.mode` | `Literal` of 4; non-string (YAML `off`) refused | `dev.yaml`, `linux-h200.yaml`: `"off"` | `test_invalid_enhancement_settings_are_refused[mode False]`, `[mode auto]`; mode matrix: `test_off_mode_never_calls_the_role_even_when_the_role_setting_is_vlm`, `test_caller_supplied_mode_uses_only_the_caller_prompt`, `test_caller_or_vlm_prefers_the_caller_prompt_and_never_calls_the_role`, `test_caller_or_vlm_without_a_caller_prompt_asks_the_role_with_references`, `test_modes_without_a_caller_prompt_refuse_one`; `test_from_resolved_takes_the_generation_mode_over_the_role_mode` | configurable |
| Verify a caller prompt | `...verify_caller_supplied` | bool; true needs `caller_supplied` or `caller_or_vlm`; planner profile required | both `false` | `test_a_verified_caller_prompt_uses_one_additive_ledger_call_and_no_rewrite`; refusals in `test_invalid_enhancement_settings_are_refused[...admits a caller prompt]`; `test_an_enabled_enhancement_needs_the_planner_profile_for_its_ledger_check` | configurable |
| Ledger check | `...ledger_check` | `Literal["strict","additive"]` | both `additive` | strict: `test_the_strict_setting_in_the_generation_block_keeps_r187_exactly`; additive: `test_a_non_mandatory_addition_is_accepted_and_labelled`; refusal `[ledger_check loose]` | configurable |
| Template per family | `...prompt_ids.<family>` | every family present, ID in `GENERATION_ENHANCER_PROMPT_IDS[family]` | both name the V01 IDs | `test_each_generator_family_uses_its_own_template[flux2/qwen_image/gemini]`; refusals `[prompt_ids ...]` (missing family, unknown family, legacy ID, foreign-family ID); `test_unregistered_or_legacy_template_ids_are_refused` | configurable within the artifact-bound registry |
| Reference images shown to the role | `...max_reference_images` | `StrictInt` 0..32; fit against the enhancer role's slot context | both `4` | override 2/0/7: `test_references_reach_the_rewrite_call_and_their_hashes_enter_the_lineage`, `test_a_zero_reference_limit_shows_the_role_no_image`, `test_non_default_enhancement_settings_are_accepted_and_visible`; refusals `[-1]`, `[33]`, `[True]`, `test_references_must_fit_the_enhancer_roles_slot_context` | configurable; 32 protocol-bound parser bound |
| Required keys, no hidden default | all five keys | explicit-profile validator | both profiles declare all five | `test_every_enhancement_setting_is_required[...]` | configurable |
| Block absent or off leaves digests | `RuntimeSettings.generation_pipeline` | `exclude_if` when absent or off | both profiles | `test_committed_profiles_declare_enhancement_off_and_keep_their_digest_inputs` | safety-bound (evidence stability) |
| Role budgets and deadlines (reused, unchanged) | `vlm.enhancement.*` | existing | unchanged | existing `test_prompt_enhancement_modes.py` (unchanged, passing) | configurable (not changed) |
| Addable requirement kinds | `_ADDABLE_KINDS` | n/a | n/a | `test_property_non_mandatory_additions_are_accepted_and_labelled`, `test_property_a_new_identity_is_never_a_detail` | safety-bound (allowlist) |
| Caller-admitting modes | `_GENERATION_CALLER_MODES`; client check set | n/a | n/a | mode matrix above; `test_caller_or_vlm_is_admitted_by_the_legacy_generation_client_check` | protocol-bound |
| Template IDs, files, version suffix | `GENERATION_ENHANCER_PROMPT_IDS`, `_APPROVED_FILES`, `_PROMPT_VERSION_SUFFIX` | file must start with its ID and hold one fenced block | n/a | `test_the_registry_names_one_template_file_per_family` | artifact-bound |
| Lineage keys and reason codes | `enhance` lineage | n/a | n/a | asserted across the new tests | protocol-bound |

## Handoff (Attempt 1, superseded by Attempt 2 below)

- **Current status:** `REVIEWING` (implementation and self-review done; not committed).
- **What was already done:** see Completion report; 15 of 15 mutants killed; delta suites green.
- **What the next agent must do:** review per `tasks/PM_POLICY.md` (Opus and Gemini). The PM merges the `generation_pipeline` classes with GEN-RETRIEVAL, confirms the index-token interpretation and the IDENTITY rule, updates docs once at acceptance, and schedules requalification of the four hash scopes. GEN-PIPELINE wires `references`, `generator_family` and `compose` and reads `lineage.composed_prompt_fits`.
- **What must not be repeated:** the wire-path research; broad suite replays (CI is canonical); a deterministic numeral or negation text scan.
- **Not run:** the full suite (worktrees never run it); live VLM, GPU, network and provider calls; Windows-versus-Linux comparison (CPU Windows only); a quality review of the template wording.
- **Lessons:** Windows PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM (found in a source file, removed); a Bash `cd` outside the worktree changed the session working directory, so use absolute paths.

## Attempt 2

Inputs: `R3_ENHANCE_WIRING_A1_REVIEW_CLAUDE.md` (FAIL: F1 P2, F2-F8 P3) and `..._GEMINI.md` (PASS: FIND-ENH-01/02 P3). One deduplicated list, fixed as classes. Label for everything below: unit / mock_contract (labelled doubles, CPU, no live inference).

### Findings fixed (class, fix, tests)

| ID | Class | Fix (file) | Tracked tests (`test_generation_enhancement.py`) |
|---|---|---|---|
| F1 | negation and quantity: an addition is not checked against the original's negation and count scope | `ledger_additive_mismatch` calls the new `_addition_scope_refusal` (`prompt_enhancement.py`). **PM rule, "PM decision pending user review":** (a) any original NEGATIVE or COUNT means no ENTITY may be added: `entity_added_in_negation_scope` (NEGATIVE wins) or `entity_added_beside_count`; (b) an added ATTRIBUTE, RELATION or EVENT binds only to entities (`addition_binding_not_entity`) that no original NEGATIVE binds (`addition_bound_to_negated_entity`); (c) binding to a counted entity is allowed because the COUNT multiset must be equal (`Counter`, so a duplicated value is `count_changed`). `lineage.reason` is the sub-reason, `rejection_class` stays `ledger_additive_mismatch`, fallback to the plain prompt | `test_an_addition_beside_a_negation_or_a_count_is_refused_by_the_ledger[9 cases]`, `test_additions_inside_the_scope_allowlist_are_accepted[4]`, `test_the_reviewer_probes_fall_back_to_the_plain_prompt[2]` (end to end), `test_an_addition_may_bind_only_to_entities_that_no_original_negation_binds`, `test_a_duplicated_count_value_is_a_changed_count`, Hypothesis `test_property_no_entity_is_ever_added_beside_a_negation_or_a_count` and `test_property_an_unbound_non_entity_addition_stays_allowed_beside_either` |
| F2 | failure paths: one callable, two behaviours | the trusted-caller path wraps `_record_composition` and returns `result(self._failure_reason(error))` (same mapping as the VLM path: `invalid_output` for `ValueError`, `enhancer_failed` otherwise) | `test_a_failing_composer_on_the_trusted_caller_path_is_a_recorded_fallback[2]` |
| F3 | protocol: an unmeasured budget was recorded as `None` | `_record_composition` (generation mode only) records `composed_prompt_fits: false` and `composed_prompt_refusal: composed_prompt_unmeasured` when `compose` or `budget` is missing. `fits` is true only for a measured fit; GEN-PIPELINE rule: `fits is not True` means drop the roster | `test_an_unmeasured_composed_prompt_is_never_recorded_as_fitting` |
| F4 | evidence binding: lineage finalised before the last fallible step | `_calls` measures the composition first, then sets `verified` and `added_details` (both accepted paths); `result()` also resets `verified`, `added_details` and the `composed_*` fields on every fallback | `test_a_failing_composer_leaves_no_accepted_looking_lineage`, `test_a_proven_unchanged_rewrite_is_measured_composed_too` |
| F5 | Unicode and spelling: index phrasing beyond the compiler grammar | new `enhancer_image_indexes` (NFKC, format characters removed, casefold): the compiler grammar plus `image two`, `image-1`, `image_4`, `photo 1`, `pic 2`, `photo no. 5`, ordinal then noun (`the first image`, `2nd picture`), Vietnamese (`ảnh 1`, `hình 2`, `hình ảnh thứ ba`, also NFD), CJK (`图1`, `照片 2`, `第三张图`), fullwidth digits. It replaces the compiler call at every enhancer site (candidate, trusted caller prompt, original, labels, lineage). `reference_prompt_compiler.py` and the correction grammar are unchanged | `test_reference_phrasing_beyond_the_compiler_grammar_is_an_index[21]`, `test_ordinary_prose_is_not_an_index[8]`, `test_the_shared_compiler_grammar_that_correction_uses_is_unchanged`, Hypothesis `test_property_a_blind_phrase_is_refused_wherever_it_sits`, `test_a_vlm_candidate_with_wider_phrasing_is_refused_before_any_ledger_call[3]`, `test_wider_phrasing_in_a_trusted_prompt_a_label_or_the_original_is_refused` |
| F6 | claim: hash-scope list incomplete | list below | `test_evidence_hash_scopes.py` passes |
| F7 | test gaps (3 surviving reviewer mutants) | assertions added | duplicate scope: `test_the_duplicate_check_covers_every_supplied_reference_not_only_those_sent`; `preservation_proven` composition: `test_a_proven_unchanged_rewrite_is_measured_composed_too`; duplicated count: `test_a_duplicated_count_value_is_a_changed_count` (mutants A6, A7, A8 killed) |
| F8 | protocol: admission wider than execution | the a1 `caller_or_vlm` admission is reverted (`mode != "caller_supplied"` again) and `_validate_before_admission` refuses a generation-pipeline enhancer with `GenerationError("enhancer_requires_generation_pipeline", 503)`, because this client passes no family, references or composer (new `PromptEnhancer.generation_pipeline`) | `test_the_legacy_client_refuses_a_generation_pipeline_enhancer_at_admission[4 modes]` (through `generate()`), `test_the_legacy_client_still_admits_a_role_mode_enhancer` |
| FIND-ENH-01 | type robustness | explicit `RequirementKind(kind) == RequirementKind.IDENTITY` | `test_property_a_new_identity_is_never_a_detail` (unchanged, passes) |
| FIND-ENH-02 | format sensitivity | `_bindings` compares `binding_evidence` through `_value()`; `ledger_mismatch` shares the helper and is unchanged for validated ledgers (the field is a two-value Literal) | `test_binding_evidence_drift_in_format_is_not_a_binding_change` (drift passes; `explicit_agrees` to `explicit_no_inference` still `binding_changed`; strict still refuses it); existing swapped-binding test |
| Merge note | profile tests relied on `yaml.safe_load` duplicate-key behaviour | all profile reads in the new tests use `UniqueKeySafeLoader` | `test_the_committed_profiles_load_with_the_strict_loader_and_one_generation_block` (also asserts the loader rejects a duplicated `generation_pipeline:`) |

Happy-path fixtures now use a negation-free, count-free original (`CLEAN`); the a1 `ORIGINAL` ("no hat") accepted an added entity, which the PM rule refuses. The premortem table targets were updated (NEG-02/03, ID-01, PROT-01, PROT-02, FAIL-01).

### Sibling sweeps

- **F1 (addition vs negation or count).** Probed forms: reviewer probe 1 (entity "a straw hat" with "on its head"), reviewer probe 2 ("another apple"), a worded count as ENTITY ("two more pears"), "several" as ENTITY and as COUNT, "pair of" as COUNT, double negation as NEGATIVE ("not lacking a rug"), an ENTITY beside a negation, negation plus count together, an event bound to an original entity, a relation bound to a counted entity, a global beside a negation, an addition bound to a negated entity or to a non-entity, a duplicated count value, NFD/NFC (existing). Accepted by design: GLOBAL, and ATTRIBUTE, RELATION, EVENT bound to non-negated original entities. **Residuals (disclosed, tested where stated):** a negation word inside an *unbound* ATTRIBUTE ("without a tail") passes (pinned by `unbound_attribute_with_a_negation_word_residual`); a count the extractor files as ENTITY ("three crows") passes when the original has neither a negation nor a count; both are bounded by non-mandatory labelling and by verification judging the original ledger only.
- **F2.** Every place that runs a caller-supplied callable: `compose` (VLM path inside the `enhance` try; trusted path now guarded; both fallbacks use `_failure_reason`) and `budget.count` (inside `prompt_budget_refusal`'s own `except`). Pre-existing, unchanged: `budget.identity` and `budget.limit` attribute reads on the VLM path happen before the lease.
- **F3.** All writers of `composed_prompt_*`: `_record_composition` (measured, unmeasured) and the `result()` reset on fallback. Legacy (non-generation) lineage gets none of them (asserted by the unchanged `test_prompt_enhancement_modes.py`).
- **F4.** Every `lineage[...]` write before a fallible step: `verified`, `added_details` fixed; `candidate_ledger_sha256` and `reference_images` record what was truly extracted or sent, so they stay; `composed_*` reset on fallback.
- **F5.** The five enhancer call sites of the index grammar now share one function; script forms covered: Latin, Vietnamese (NFC and NFD), CJK, fullwidth, zero-width. Tradeoff: a plain prompt that happens to contain `photo one` or `reference two` also skips enhancement (fail closed; the plain prompt is generated).
- **F8.** The other admission-versus-execution pairs in `AsyncImageGenerationClient`: a caller prompt with no enhancer (refused in both, at `_validate_before_admission` and `_generate_admitted`), and the role-mode check (unchanged).

### Hash scopes changed (F6: complete list; membership computed from the code, not from memory)

Changed Python modules in a1+a2: `prompt_enhancement.py`, `vlm_prompts.py`, `config.py`, `image_generation_client.py`. Not changed: `reference_prompt_compiler.py`. Every `implementation_*` definition was swept (grep for `implementation_`, `IMPLEMENTATION_FILES`, `_digest`, `_sha256`, plus the scope lists):

| Digest or file list | Contains | Evidence it stales |
|---|---|---|
| `flux2_private_http.IMPLEMENTATION_FILES` and `implementation_sha256()` | all four | FLUX.2 private HTTP report |
| `gemini_reference_smoke.IMPLEMENTATION_FILES` | all four | Gemini reference smoke |
| `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (also `images_edit_qualification.IMPLEMENTATION_FILES`) | all four | served micro-batch and Images Edit qualification |
| `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` (also `images_edit_capacity_one_qualification.IMPLEMENTATION_FILES`) | all four | capacity-one qualification |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` | all four | Qwen-Image-2.1 HTTP qualification |
| `qwen21_qualification.BASE_IMPLEMENTATION_FILES` | `image_generation_client.py` | Qwen21 base evidence (**missing in a1**) |
| `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES` | `image_generation_client.py` | Qwen21 service evidence (**missing in a1**) |
| `image_generation.implementation_files()` / `implementation_digest()` | all four (import closure) | qualified-generation evidence gate (`require_generation_evidence`) and the `flux2_operations` report field `implementation_sha256` (**missing in a1**) |
| `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` | `image_generation_client.py` | editor concurrency smoke |
| `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` | `image_generation_client.py` | FLUX.2 service concurrency smoke |
| `embedding_live_smoke._IMPLEMENTATION_FILES` | `config.py` | embedding live smoke |
| `gemini_smoke` closure (`GEMINI_DIRECT_SCOPE` in the scope test) | `config.py` | Gemini smoke |
| `wp8_evaluation.implementation_closure` | every `image_correction` module and every prompt file (so the three new templates too) | WP8 evaluation run closure |

The PM schedules requalification; none was run here (`not_run`).

### Checks (all through `test_slot.py`, `-n 2`, `ANTHROPIC_*` removed, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted by `test_import_origin_is_this_worktree`)

| Check | Result |
|---|---|
| `pytest tests/unit/test_generation_enhancement.py -q` | 157 passed |
| delta: new file, `test_prompt_enhancement_modes`, `test_vlm_selection`, `test_vlm_selection_a2`, `test_vlm_prompts`, `test_image_generation`, `_fix_round`, `_followup`, `test_config`, `test_config_preservation`, `test_config_r1_edges`, `test_wp12_a2_profiles`, `test_wp12_service_profiles`, `test_noncomposable_profiles`, `test_b3_correction_setup`, `test_evidence_hash_scopes`, `test_auto_reference_config`, `test_automatic_config`, `test_reference_prompt_compiler`, `test_prompts` | 1508 passed, 22 skipped (all `test_wp12_a2_profiles.py:38`, "profile has no editor section", pre-existing) |
| new file + `test_prompt_enhancement_modes` + `test_evidence_hash_scopes` (last run, after the final edit) | 277 passed |
| `ruff format --check` (5 changed Python files) / `ruff check` | `5 files already formatted` / `All checks passed!` |
| `mypy src` | `Success: no issues found in 229 source files` |
| Mutants (8, allowlisted copy, focused tests `test_generation_enhancement` + `test_prompt_enhancement_modes`, `-x`) | 8 killed, 0 survived: A1 entity beside a negation allowed; A2 compiler grammar only; A3 trusted composer failure escapes; A4 unmeasured recorded as fit; A5 legacy client admits a generation enhancer; A6 duplicate check over sent only; A7 preservation path skips composition; A8 count compared as a set |
| `tests/unit/test_json_depth.py` | 147 passed, **1 failed (`test_closed_capability_inventory`), pre-existing**: with `src` extracted from `432b11b` the same 222-versus-217 inventory mismatch occurs (stale `prompt_enhancement.py` function names `preserved_prompt` and `enhance`, plus unrelated rows in `automatic_review.py`, `candidate_coordinator.py`, `correction_review_operator.py`). Not caused by this task; `tests/fixtures/r3_depth_inventory.json` is not edited here. The PM should refresh it at integration |

### Configuration audit (Attempt 2)

No setting is added or changed: the a1 rows still hold (`generation_pipeline.enhancement.{mode, verify_caller_supplied, ledger_check, prompt_ids, max_reference_images}`, tests unchanged and passing). New retained literals in the changed path:

| Literal | Class | Reason and test |
|---|---|---|
| `_BOUND_ADDITIONS` (ATTRIBUTE, RELATION, EVENT) and the scope rule in `_addition_scope_refusal` | safety-bound | allowlist that keeps an addition from contradicting a negation or a count; `test_an_addition_beside_a_negation_or_a_count_is_refused_by_the_ledger`, Hypothesis properties |
| number words, noun lists and regexes of `enhancer_image_indexes` | protocol-bound | the code-owned roster is the only source of index tokens; `test_reference_phrasing_beyond_the_compiler_grammar_is_an_index`, `test_ordinary_prose_is_not_an_index` |
| new reason codes (`entity_added_in_negation_scope`, `entity_added_beside_count`, `addition_bound_to_negated_entity`, `addition_binding_not_entity`, `composed_prompt_unmeasured`) and `enhancer_requires_generation_pipeline` with status 503 | protocol-bound | lineage and error vocabulary; asserted in the tests above |

### Decisions pending user review (for the PM to log in `tasks/STATUS.md`)

1. F1 rule as given by the PM, with two readings I chose conservatively: an addition with no `depends_on` is inside the allowlist (nothing to bind); in a negation-free, count-free original an added ENTITY is allowed and later additions may bind to it. A stricter variant (in a restricted scope, require a non-empty binding to original entities) is one condition away; I did not take it, to avoid narrowing generation without a request.
2. The wider index grammar refuses some ordinary phrases (`photo one`); a plain prompt that contains one skips enhancement.
3. `enhancer_requires_generation_pipeline` uses status 503 (setup error class) because the cause is how the service is composed, not the request.

### Handoff (Attempt 2)

- **Current status:** `REVIEWING` (all 11 items fixed; not committed).
- **What was already done:** the a1 list in full plus items 1-11 above; 8 of 8 mutants killed; delta green apart from the pre-existing depth-inventory failure.
- **What the next agent must do:** delta re-review of the changed lines only (single-pass rule 5). The PM merges `generation_pipeline` with GEN-RETRIEVAL (one class, both sections, omit when both are off), refreshes `r3_depth_inventory.json`, records the pending decisions, updates docs once at acceptance, and schedules requalification of the scopes above. GEN-PIPELINE passes `generator_family`, `references` and a `compose` that raises only for failures it can tolerate as a fallback, and treats `lineage.composed_prompt_fits is not True` as "drop the roster".
- **What must not be repeated:** the a1 research; a text scan for numerals or negation words; replaying the a1 15-mutant set (its targets are covered by the tracked tests and the 8 a2 mutants).
- **Not run:** the full suite (CI is canonical); live VLM, GPU, network and provider calls; Linux; a quality review of template wording; requalification of any hash scope; mutants for F4's `result()` reset and F1's negated-binding branch (their tests exist; the reset and the reordering are redundant by design, so a single-line mutant of either is equivalent).
- **Lessons:** (1) a shell heredoc that builds a Python file turns `\n` escapes into real newlines; write scratch scripts with the file tool. (2) Tests named in a pre-mortem table must be re-pointed when a rule changes (the a1 table kept naming tests whose expectation the new rule reversed).
