> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Generation pipeline task split

Design: [N078-generation-pipeline-design.md](N078-generation-pipeline-design.md) (section numbers below refer to it). Code base: INT `r3-integration-20261008` @ `0b2b79e`. Mode (decision 209): Sonnet implements; Opus (`opus-qa-high`) plus Gemini (agy) review high-risk tasks; one fresh reviewer otherwise. Every brief copies the Configuration impact below, cites its R-IDs and quotes, and ends with the agent brief footer. High-risk tasks get a pre-mortem attack catalogue first (decision 130).

## Dependency order and waves

| Wave | Tasks (parallel within a wave) | Depends on |
| --- | --- | --- |
| 1 | GEN-SMALL-R164, GEN-PLANNER, GEN-WIRE, IDEOGRAM-NOTE | none |
| 2 | GEN-CONFIG (after GEN-WIRE), GEN-RETRIEVAL (after GEN-PLANNER), ENHANCE-WIRING (after GEN-PLANNER) | wave 1 |
| 3 | GEN-SELECT-ACCEPT, GEN-GEMINI (after GEN-CONFIG) | wave 2 |
| 4 | GEN-PIPELINE (orchestrator, API, CLI) | GEN-CONFIG, GEN-RETRIEVAL, ENHANCE-WIRING, GEN-SELECT-ACCEPT |
| 5 | GEN-CORRECT | GEN-PIPELINE |
| 6 | GEN-E2E-LIVE (PM, gpu-live-run; R-216) | all code tasks accepted and integrated |

Shared-file hotspots: `src/image_correction/config.py` and `configs/dev.yaml` (plus `configs/h200*.yaml`, `tests/config_factories.py`). Each task owns a named block (below); the PM merges sequentially in wave order and resolves only textual conflicts. GEN-RETRIEVAL and ENHANCE-WIRING both touch `config.py` (different blocks) and may run in parallel; GEN-CONFIG and GEN-GEMINI touch the same `generation_pipeline.generators` block and must not overlap.

## Tasks

### 1. GEN-SMALL-R164 (low risk, wave 1)

- **Objective:** dev edit order FLUX.2 first (R-164; audit G7).
- **Files:** `configs/dev.yaml:1686` `ordered_service_ids`; one profile test.
- **Configuration impact:** `...ordered_service_ids` order in dev only; override test (Qwen first still loads).
- **Acceptance:** dev order `[flux2-klein-images-edit, qwen-image-images-edit, sdxl-images-edit]`; quote Q-5 "FLUX.2 Klein trên 8 GB".
- **Implementer / reviewers:** `sonnet-implementer-low` / `sonnet-qa-medium`. PM may do it directly.

### 2. GEN-PLANNER (high risk, wave 1)

- **Objective:** text-only planner invocation and a generation planner facade, one call per job (R-206; design 3.1; G3).
- **Files:** `requirement_planner.py` (invocation type), `qwen_requirement_provider.py:84-110`, `gemini_flash_lite_planner.py:193-197,310`, `claude_requirement_provider.py` (tests), typed callers `vlm_diagnostic.py:1542`, `sprint4_evaluation.py:846`, `correction_production.py:893`; new `generation_planning.py`.
- **Configuration impact:** none new; existing `include_source_image` gains a refusal (true without an image). Evidence: planner modules are in correction hash scopes -> list requalification.
- **Acceptance:** planner runs with `source_image=None` on each provider; `include_source_image=true` without image refused; correction behaviour byte-identical (existing tests unchanged); one planner call per job ledger reused (spy). Quote Q-4 "lấy prompt user truy vấn vi6 database".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` + Gemini.

### 3. GEN-WIRE (high risk, wave 1)

- **Objective:** reference-conditioned generation on Images Edit with no canvas (design 2): managed listener `canvas=none` capability, FLUX.2 and Qwen-Image-2.1 `reference_generate_batch`, `ReferenceGenerationClient`, per-endpoint qualification flag (R-002, R-003, R-219, R-220).
- **Files:** `images_edit_endpoint.py`, `editor_service.py:1618-1681` (route branch), `flux2_image_backend.py`, `qwen21_editor.py`, `editor_contracts.py`, `config.py` (listener `reference_generation` block, constant `QWEN21_MAX_CONDITION_IMAGES`), new `reference_generation.py`, `configs/dev.yaml` listener blocks (disabled).
- **Configuration impact:** `...reference_generation.enabled`, `...max_reference_images` per listener and per client; `size` required; per-call `max_n` reused (protocol-bound 8). Literals: `QWEN21_MAX_CONDITION_IMAGES=10` artifact-bound (model card). Evidence: backend modules are in generation/edit hash scopes -> FLUX/Qwen edit and generation evidence goes stale; PM schedules requalification.
- **Acceptance:** multipart `image[]` order preserved to the pipeline `image=` list; no SOURCE semantics; missing `size` refused; references over limit refused; requests with different references never share a batch; external runtime capability not advertised unless qualified. Quote Q-4 "+ ảnh reference nếu có (ko thì vẫn generate)".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` + Gemini. Pre-mortem required (protocol/platform, identity/binding).

### 4. IDEOGRAM-NOTE (low, wave 1)

- **Objective:** interface note: Ideogram 4.5 as a future `GeneratorSettings` kind (R-224; G12).
- **Files:** one `docs/note/` section (PM numbers it). **Configuration impact:** none (no code).
- **Acceptance:** states inputs, reference path unknown, JSON prompt deferred, no implementation claimed.
- **Implementer / reviewers:** `sonnet-researcher-medium` / PM.

### 5. GEN-CONFIG (medium-high, wave 2, after GEN-WIRE)

- **Objective:** generator registry with profile default and per-request choice, no reroute; product `n` default 2 with per-profile limit and chunking (R-005, R-220, R-221, R-228, R-217 slot; G5, G6).
- **Files:** `config.py` (root `generation` -> `generation_pipeline.generators` + `default_generator` + `n`; migration refusal), `image_generation_client.py:203` (`from_resolved` per generator id), `image_generation.py` (doc of per-call `max_n` as protocol-bound), `configs/dev.yaml:1856-1911`, `configs/h200*.yaml`, `tests/config_factories.py`.
- **Configuration impact:** `generation_pipeline.enabled`, `default_generator`, `generators.<id>`, `n.default`, `n.max`; dev default `flux2-klein`, h200 `qwen-image-2.1`; Turbo slot Vast-only. Each with override and refusal tests.
- **Acceptance:** unknown/disabled generator refused, never rerouted; n above `n.max` refused with `n_exceeds_profile_limit`; n=5 with per-call 2 produces 3 calls with consecutive seeds; quotes Q-3 "Không có tối đa nha chỉ có mặc dịnh là 2 nha", Q-5 "Mặc định 2, giới hạn theo máy trong config", "FLUX.2 Klein trên 8 GB".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` (+ Gemini if the PM rates it high).

### 6. GEN-RETRIEVAL (high risk, authorization; wave 2, after GEN-PLANNER)

- **Objective:** generation retrieval under a new principal, keyword-source option, generation allocator, roster compiler (R-219, R-225, R-227, R-229; G1).
- **Files:** `knowledge_auto_bundles.py:102,173`, `knowledge_api.py:1661-1710`, `config.py` (`knowledge.auto_bundle.principals`, `generation_pipeline.retrieval` block), `auto_reference_client.py:107-160,530-558`, `auto_reference_keywords.py:105-174` (optional `removed_requirement_ids`), `reference_prompt_compiler.py` (add-only), new `generation_references.py`, `configs/dev.yaml` (retrieval `off`).
- **Configuration impact:** principal map with credential refs (`.secrets/` names only), `retrieval.mode`, k, m, total limit, `keyword_source`, `enhanced_keyword_budget_calls`, `pre_check`. Evidence: correction retrieval modules change -> correction auto-reference evidence stale; `allocate_references` is not edited.
- **Acceptance:** wrong principal refused both ways (correction key cannot read a generation bundle and vice versa); allocator property test equal to correction ordering; >=1 per keyword by score, lowest dropped with `dropped_by_cap`, still generates; no match -> text-only not capped; service down -> text-only, `retrieval_unavailable`, capped (R-229, "Tui ok với solution này nha"); enhanced keywords ranked after original. Quotes Q-4 "lấy top k keyword trong từng keyword lấy top m ảnh reference", Q-5 "Như bước sửa: ≥1 ảnh/keyword theo điểm", "optional nha default prompt gốc".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` + Gemini. Pre-mortem required (identity/binding, Unicode, negation).

### 7. ENHANCE-WIRING (high risk, wave 2, after GEN-PLANNER)

- **Objective:** enhancer receives references, per-generator prompts, additive ledger check for generation, index-token refusal, budget on composed prompt (R-006, R-184, R-187, R-188, R-200 amendment, R-226; G2).
- **Files:** `prompt_enhancement.py` (`enhance` signature, :480-488, new `ledger_additive_mismatch` beside :143-199), `vlm_selection.py`, `vlm_prompts.py:129,226`, new `prompts/vlm/prompt-enhancer-flux2.md`, `-qwen-image.md`, `-gemini.md`, `config.py` (`generation_pipeline.enhancement` block), `image_generation_client.py:247,319-328`.
- **Configuration impact:** `enhancement.mode`, `ledger_check` (`additive` only in generation), `prompt_ids.<family>`, `max_reference_images`; committed `off`. Evidence: `prompt_enhancement.py` hash scope change.
- **Acceptance:** references reach `request_inline_completion` with hashes in lineage; additive Hypothesis tests (drop, change, negate, count/negation added, binding change rejected; non-mandatory addition accepted and labelled); strict unchanged for correction; caller prompt priority per R-188 (and `caller_or_vlm` only if the user approves Q1). Quotes Q-2 "có thể nhờ con VLM từ những bức ảnh reference + prompt để tạo ra final prompt cho từng model nha", Q-5 "Cho thêm chi tiết không bắt buộc".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` + Gemini. Pre-mortem required (negation/quantity, Unicode).

### 8. GEN-SELECT-ACCEPT (high risk, evidence; wave 3)

- **Objective:** generation verification without SOURCE, identity judgement and DINO metric, deterministic ranking, manual option (R-009 pass rule, R-218, R-221, R-222).
- **Files:** new `generation_acceptance.py`; `visual_verifier.py` (new request type and builder beside :522), `observation_verify.py` (new `GEN_OBSERVATION_VERIFY_V01`), `config.py` (`generation_pipeline.acceptance`).
- **Configuration impact:** `identity_metric` (`gate` refused without calibration), `selection`, `selection_deadline_seconds`. Evidence: `visual_verifier.py` scope change.
- **Acceptance:** unverifiable never passes; ranking deterministic for ties; best first plus ranked list; manual selection never changes a verdict; one verdict per candidate counted per automatic pass. Quote Q-3 "còn độ đo này tui muốn bạn làm auto nha".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` + Gemini.

### 9. GEN-GEMINI (medium-high, wave 3, after GEN-CONFIG)

- **Objective:** optional Gemini generator kind under `policy.allow_cloud` and the approved call budget (R-223; G11).
- **Files:** new `gemini_generator.py`, `config.py` (`gemini` generator kind), call-ledger wiring.
- **Configuration impact:** model id, image size, budgets, `cloud_references` (Q2; default `forbidden`). First step: verify text-only `interactions.create` input in google-genai 2.23.0 source (no network).
- **Acceptance:** refused without `allow_cloud`; budget exhaustion fails without fallback; no automatic reference sent unless Q2 approves `rights_checked`. Quote Q-5 "Có, tùy chọn qua cấu hình".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high`.

### 10. GEN-PIPELINE (high risk, architecture/lifecycle; wave 4)

- **Objective:** orchestrator, durable jobs, API, CLI; 8 GB stage ordering with lease release (design 1, 3.8, 5, 7; R-165, R-219).
- **Files:** new `generation_pipeline.py`, `generation_jobs.py`, `generation_jobs_api.py`; `cli.py`; `correction_production.py` (service wiring); `config.py` (`generation_pipeline.deadlines`, `enabled`).
- **Configuration impact:** job and stage deadlines, store directory (project-contained), idempotency TTL; committed `enabled: false`.
- **Acceptance:** full failure table (design 5) as tests; explicit terminal allowlist; cancel and deadline release every lease; concurrent admission with serialized GPU stages measured, not claimed parallel. Quote Q-4 in full.
- **Implementer / reviewers:** `sonnet-implementer-high` (Opus if Sonnet fails per ladder) / `opus-qa-high` + Gemini. Pre-mortem required (concurrency/lifecycle, failure paths).

### 11. GEN-CORRECT (high risk, evidence binding; wave 5)

- **Objective:** optional generate-then-correct with the same frozen bundle and original ledger, no re-retrieval (R-008, R-165; G4).
- **Files:** `correction_jobs.py`, `correction_jobs_api.py:293` (in-process submission with prior ledger and bundle), `auto_reference_stage.py` (pre-frozen bundle path), `generation_pipeline.py` (stage), `config.py` (`generation_pipeline.correction`).
- **Configuration impact:** `correction.mode`, `correct_when` (default `not_passed`, PM proposal pending user review). Evidence: correction stage scope change.
- **Acceptance:** `retrieve` never called (spy); same bundle id and ledger sha256 in both records; generation-only output always returned beside the corrected one; expired bundle -> `bundle_expired` capped. Quote Q-3 "Có nha nhưng tui cần chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha (có option chọn nha)".
- **Implementer / reviewers:** `sonnet-implementer-high` / `opus-qa-high` + Gemini.

### 12. GEN-E2E-LIVE (PM, wave 6)

- **Objective:** R-216 live run of about 5 R3-E2E prompts on the 8 GB GPU with FLUX.2 Klein (R-228), generation-only then generate-then-correct; sets dev `n.max` and per-call `max_n` from measurement.
- **Configuration impact:** evaluation profile `configs/evaluation/*.local.yaml` enabling pipeline and retrieval; no committed default changes without user review.
- **Acceptance:** artifacts and environment metadata; result classes kept distinct; shortfalls written with cause.

## Not split here

R-057 A4/A5 calibration (G9), automatic ADD (G10), register corrections (G8), external runtime qualification of `reference_generation` (later live task), DINO gate calibration.
