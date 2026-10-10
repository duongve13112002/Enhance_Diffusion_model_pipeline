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

Hash scopes whose digest changes (a byte change in a listed module stales the evidence): `prompt_enhancement.py`, `vlm_prompts.py`, `config.py` and `image_generation_client.py` are listed by the scopes of `flux2_private_http` (flux-http, also flux-service for `image_generation_client.py`), `gemini_reference_smoke`, `images_edit_served_evidence` (served and capacity-one), `qwen21_qualification` (qwen-http). `config.py` is also in `gemini_smoke` and `embedding_live_smoke`; `image_generation_client.py` also in `editor_concurrency_smoke` and `flux2_service_concurrency_smoke`. `prompt_enhancement.py` now imports `reference_prompt_compiler.py`, which the four top scopes already list; `test_evidence_hash_scopes.py` (closure equality) passes. The PM schedules requalification.

## Completion report

- **Work completed:**
  - `prompt_enhancement.py`: `enhance(..., references, generator_family, compose)`; `PromptEnhancer(..., generation=...)`, `.mode`; `ledger_additive_mismatch`, `ledger_added_details`, `image_index_refusal`, `prompt_budget_refusal`; `_untrusted_ledger`, `_values`, `_bindings` extracted unchanged from `ledger_mismatch`; the strict path is untouched.
  - `vlm_prompts.py`: `GENERATION_ENHANCER_PROMPT_IDS`, `VlmPromptRenderer.generation_enhancer_system(prompt_id)`, three approved templates, revision read from the ID suffix (V06 suite unchanged).
  - `config.py`: `GenerationEnhancementSettings`, `GenerationPipelineSettings` (only `enhancement`), `RuntimeSettings.generation_pipeline` (omitted from dumps when absent or off, so no profile digest changes), cross-field validator.
  - `image_generation_client.py`: mode comes from `enhancer.mode`; `caller_or_vlm` admits a caller prompt (ATK-ENH-PROT-01).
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
  - **Index tokens (interpretation of "that do not bind to a supplied reference").** Allowlist: a candidate (VLM-written or caller-supplied) with any recognised index token is refused, because the code roster is the only source of tokens; the reason says whether the token names no supplied reference (`candidate_image_index_unbound`) or collides with one (`candidate_contains_image_index`). An original prompt that already names an index makes no VLM call (`original_prompt_*`), and a reference label that names an index is refused. This is stricter than "unbound only"; PM please confirm.
  - **Added kinds.** COUNT, NEGATIVE and IDENTITY are never added; ENTITY, ATTRIBUTE, RELATION, EVENT, GLOBAL may be (recorded `mandatory: false`). IDENTITY is my decision (a name read off an image is an identity claim, not a detail); reversible.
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

## Handoff

- **Current status:** `REVIEWING` (implementation and self-review done; not committed).
- **What was already done:** see Completion report; 15 of 15 mutants killed; delta suites green.
- **What the next agent must do:** review per `tasks/PM_POLICY.md` (Opus and Gemini). The PM merges the `generation_pipeline` classes with GEN-RETRIEVAL, confirms the index-token interpretation and the IDENTITY rule, updates docs once at acceptance, and schedules requalification of the four hash scopes. GEN-PIPELINE wires `references`, `generator_family` and `compose` and reads `lineage.composed_prompt_fits`.
- **What must not be repeated:** the wire-path research; broad suite replays (CI is canonical); a deterministic numeral or negation text scan.
- **Not run:** the full suite (worktrees never run it); live VLM, GPU, network and provider calls; Windows-versus-Linux comparison (CPU Windows only); a quality review of the template wording.
- **Lessons:** Windows PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM (found in a source file, removed); a Bash `cd` outside the worktree changed the session working directory, so use absolute paths.
