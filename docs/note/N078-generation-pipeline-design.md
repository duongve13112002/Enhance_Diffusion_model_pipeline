# N078: Generation pipeline design (planner, retrieval, enhancement, generate, select, correct)

- **Status:** design proposal, not approved; no runtime code changed. Task split: [task-split.md](task-split.md).
- **Scope:** the full generation product flow requested by the user (R-219..R-229 and the rows listed in section 12), designed against the integrated R3 code at `.tmp/worktrees/r3-integration` (branch `r3-integration-20261008`, HEAD `0b2b79e`; "INT" below). Every `file:line` is in INT `src/image_correction/` unless a path is given.
- **Evidence classes:** `code` (INT source read), `lib` (installed library source in the project `.venv`), `doc` (project note or official document already in `docs/note/`), `assumption` (not verified; listed in section 13).

## 0. The user's own words (acceptance is checked against these)

| # | Date | Quote (verbatim) |
| --- | --- | --- |
| Q-1 | 2026-10-01 | "dùng enhance_prompt (nếu có) còn ko dùng prompt thường + truy vấn thêm đối tượng nếu có từ prompt/enhance prompt (nếu có trong cơ sở dữ liệu) kết hợp lại để tạo ra output" |
| Q-2 | 2026-10-01 | "có thể nhờ con VLM từ những bức ảnh reference + prompt để tạo ra final prompt cho từng model nha" |
| Q-3 | 2026-10-01 | "nếu dc bạn sinh nhiều ảnh mỗi request nếu dc nha"; "Không có tối đa nha chỉ có mặc dịnh là 2 nha"; best image chosen automatically with a manual option; "còn độ đo này tui muốn bạn làm auto nha"; "Có nha nhưng tui cần chạy thử alone trước ra ảnh như thế nào và sau khi thêm edititing nó có ok ko nha (có option chọn nha)" |
| Q-4 | 2026-10-09 | "Tui tưởng đường generate là làm 2 điều lấy prompt user truy vấn vi6 database lấy top k keyword trong từng keyword lấy top m ảnh reference sau đó làm ảnh reference cùng với prompt để làm input (có thể qua một cái VLM enhance hoặc ko) sau đó đưa prompt/enhance prompt (với enhance prompt lấy từ enhance prompt input (nếu có) còn ko lấy prompt + reference để VLM nó edit ok hơn)+ ảnh reference nếu có (ko thì vẫn generate) để generate luôn" |
| Q-5 | 2026-10-09 | over-cap "Như bước sửa: ≥1 ảnh/keyword theo điểm"; enhancement "Cho thêm chi tiết không bắt buộc"; Gemini "Có, tùy chọn qua cấu hình"; E2E 8 GB "FLUX.2 Klein trên 8 GB"; keyword source "optional nha default prompt gốc"; n "Mặc định 2, giới hạn theo máy trong config" |
| Q-6 | 2026-10-09 | R-229 (decision 225): "Tui ok với solution này nha" (retrieval unavailable: text-only, `retrieval_unavailable`, capped) |

## 1. Flow (text diagram)

```
POST /v1/generation/jobs  (generation-v1; correction service hosts the orchestrator, N077 pattern)
  request: prompt, [enhanced_prompt], [generator_id], [n], [selection], [correction], [size], [seed]
  |
  0. admission: generator_id in profile map and enabled (else refuse, no reroute); no profile n
  |   maximum (decisions 278, 282a; N083); cloud generator needs policy.allow_cloud + budget;
  |   caller enhanced_prompt only if enhancement.mode admits it (R-188; see Q1)
  |
  1. PLAN (R-206): one text-only planner call on the ORIGINAL prompt -> RequirementLedger
  |   ledger untrusted -> skip 3 (unless untrusted_ledger allows it); 2 runs from the planner's ENTITY quotes (section 5), cap `ledger_untrusted`
  |
  2. RETRIEVE (R-219/R-225/R-227): keywords from ledger (default "prompt gốc");
  |   option: + keywords of the caller-supplied enhanced prompt, ranked after
  |   -> knowledge auto-bundle (principal generation_retrieval) -> frozen bundle
  |   -> top-k keywords above threshold, top-m images each; over cap: >=1 per keyword by score,
  |      drop lowest keywords (`dropped_by_cap`), still generate
  |   no match -> text-only (not capped);  service unavailable -> text-only, capped (R-229)
  |
  3. ENHANCE (R-226/R-188): caller enhanced prompt first; else mode vlm: VLM sees
  |   original prompt + allocated reference images -> per-generator final prompt;
  |   additive ledger check (may add non-mandatory details; must not drop/change/negate);
  |   rejected -> plain prompt, cause recorded (not capped)
  |   code appends the reference roster (image 1..N tags) after the check
  |
  4. GENERATE (R-220/R-221/R-223): selected generator only;
  |   refs present -> POST /v1/images/edits (multipart image[] = references only, no mask,
  |                   canvas=none extension on managed listener), size explicit
  |   no refs      -> POST /v1/images/generations (unchanged)
  |   n split into calls of <= per-call max_n with consecutive seeds, batch.parallel_calls
  |   in flight, the rest queued (N083)
  |
  5. SELECT + ACCEPT (R-221/R-222/R-165/R-218): every candidate verified against the ORIGINAL
  |   ledger (no SOURCE) + identity judgement vs references (+ DINO cosine, report-only)
  |   -> deterministic ranking -> best first + ranked list; selection automatic | manual
  |   unverifiable never passes; each candidate = one automatic pass verdict
  |
  6. CORRECT (optional, R-008/R-165): correction.mode after_generation; generation-only
      output is always retained; correction job receives chosen bytes + SAME frozen bundle +
      SAME original prompt and ledger; never re-retrieves
```

## 2. Wire contract recommendation (objective 4, open question Q1 of the brief)

**Recommendation: reference-conditioned generation uses OpenAI Images Edit with no canvas.** Text-only generation keeps `POST /v1/images/generations`. This is an engineering choice that does not change product semantics, so it is not a user question.

| Criterion | Extend Generations with images | Images Edit, references only (recommended) |
| --- | --- | --- |
| OpenAI shape (`lib`, openai 3.13.0) | `types/image_generate_params.py` has no image field; adding one is a private extension | `types/image_edit_params.py:15-23` `image` is an array, "up to 16 images" for GPT image models; mask optional and applies to the first image (:58-63); `n` 1-10 (:76-77); `size` |
| CLAUDE.md s10 | "no private managed-only protocol" forbids a managed-only image field on Generations | Standard multipart `image[]` |
| External runtimes (`doc`, N030 B.1/B.2) | Neither SGLang Diffusion nor vLLM-Omni accept images on generations | Both merge all `image`/`image[]` into one ordered conditioning list; no source/reference split at HTTP level; SGLang clamps n <= 10; vLLM-Omni `Flux2KleinPipeline` max 4 input images, `QwenImageEditPlusPipeline` 4 |
| FLUX.2 Klein (`lib`, Diffusers 0.41.0.dev0 `pipeline_flux2_klein.py`) | same pipeline call | `__call__(image=list[PIL]|None, prompt, height, width, num_images_per_prompt, ...)` :616-637; images over 1 MP resized and floored to `vae_scale_factor*2` multiples :763-787; height/width from the image only when not given; latents repeated over the batch :804-811 (shared conditioning). No count limit in the pipeline. INT `flux2_image_backend.py:236-298` `_regular_call(..., images)`, `generate_batch` passes `images=None` :322, `edit_batch` passes `[source, *references]` :377 |
| Qwen-Image-2.1 (`lib`, `pipeline_qwenimage21.py`) | same | `__call__(prompt, image, ..., height, width, output_resolution=1024)` :505-529; "A list is one set of images shared by every prompt in the batch"; height/width from `image[-1]` only if not given :598-627; t2i template when `image is None`, else `<image1>..<imageN>` vision tokens :211-220, :244-259. INT `qwen21_editor.py:507-606` `generate_batch(image=None)` :541; `infer_raw_observed(image=[source,*references])` :642,654 |
| Limits | n/a | Qwen card: up to 10 condition images (N018/N016/N058); INT `config.py:270-272` `QWEN21_MAX_REFERENCE_IMAGES=9` counts the SOURCE, so with no canvas the artifact-bound limit is 10 (new constant `QWEN21_MAX_CONDITION_IMAGES=10`, `artifact-bound`); FLUX: profile hard/soft limit (`flux2_image_backend.py:183-234`); vLLM-Omni Klein 4 (endpoint-qualified) |
| WeeLLM managed runtime (`lib`, `weellm/pipelines/image/weeimagetoimagepipeline.py:50-74`) | n/a | Refuses `image=None` and silently filters unsupported kwargs; the adapter calls Diffusers directly as today, so the filter is not on this path (`code`, `qwen21_editor.py:1298-1417`) |

Contract details:

- **Request:** `POST /v1/images/edits`, multipart; `image[]` = allocated references in roster order (image 1..N), no `mask`, explicit `size` (required: both pipelines otherwise take geometry from a reference), `n`, `seed`, `prompt` (final composed prompt), `model`. Managed listener only: declared extension field `canvas=none` selects the capability `reference_generation`; without it the listener keeps today's edit semantics (image 1 = SOURCE). External runtimes: no extension; the endpoint must be qualified for `reference_generation` before the capability is advertised (per-endpoint reference limit recorded).
- **Semantics:** no preservation goals, no source-pixel checks, output geometry from `size`. References of different requests are never batched together (shared conditioning in both pipelines); the n images of one request share a call.
- **Reuse:** `images_edit_endpoint.py:71` `_IMAGE_FIELDS`, `read_images_edit_upload` (route at `editor_service.py:1618-1681`), extended with a reference-generation request type instead of `build_images_edit_request` (which always creates a SOURCE EditRequest, `images_edit_endpoint.py:1-15`).

### `n` and the schema `le=8`

- `image_generation.py:204` `max_n: StrictInt = Field(ge=1, le=8)` mirrors `editor_worker_protocol.py:20` `MAX_BATCH_ITEMS = 8`, enforced again at `config.py:2160` (`gen.max_n > max_batch_size` refuses) and `config.py:2006` (`max_batch_size ... le=8`). **Justification: it is a per-call worker batch limit (`protocol-bound`), not a product limit.** It stays, renamed in docs as "per-call max_n".
- Product `n` (Q-3 "Không có tối đa nha chỉ có mặc dịnh là 2 nha"; Q-5 "Mặc định 2, giới hạn theo máy trong config") is decoupled: `generation_pipeline.n.default = 2`. The orchestrator splits n into ceil(n / per-call max_n) calls with consecutive seeds (`GenerationResult.effective_seeds = seed + i`, `image_generation.py:320`). **Superseded by decisions 278 and 282a (R3-FIX-282, [N083](N083-generation-n-batching-negation-scripts.md)):** there is no profile `n.max` and no `n_exceeds_profile_limit`; up to `generators.<id>.batch.parallel_calls` calls run at once and the rest queue. The only count refusals are `n_exceeds_request_parser_bound` (n above the 10,000 job request parser bound `MAX_CANDIDATES_PER_JOB`, `protocol-bound`) and `generation_deadline_infeasible` (only from a measured `batch.seconds_per_call`).

## 3. Modules and interfaces

### 3.1 Planner (R-206, G-gap "planner requires an image")

Reuse: `requirement_planner.py:292` `RequirementPlannerService`, `:399 plan()`, `:490 _plan_admitted`, `:884 render_requirement_planner_prompt_for_envelopes(original, enhanced, source_image=None, ...)` (already accepts `None`).

Change: `RequirementPlanningInvocation.source_image` (`requirement_planner.py:166-188`) becomes `PlannerImage | None`. Invariant (amended by decision 1069): with `include_source_image=True`, only an edit without its image is refused (`planner_source_image_missing`); text-to-image plans from text. Fix the unconditional consumers: `qwen_requirement_provider.py:84-93` (builds the attachment before checking `include_source_image`, :110), `gemini_flash_lite_planner.py:310` (validates media type unconditionally; :193-197 already conditional), `claude_requirement_provider.py:59-60` (already conditional; test only), and callers `vlm_diagnostic.py:1542`, `sprint4_evaluation.py:846`, `correction_production.py:893` (type only). All profiles already set `include_source_image: false` (e.g. `dev.yaml:1296`).

New `generation_planning.py`: `plan_generation_prompt(service, *, request_id, original_prompt, allow_cloud) -> RequirementLedger`. Exactly one planner call per job; the ledger object is passed to retrieval, enhancement, acceptance and correction. The ledger records only the enhanced-prompt identity; requirements come only from the original (`requirement_ledger.py:267-316`).

### 3.2 Retrieval (R-219, R-225, R-227, R-229)

Reused functions:

| Function | file:line | Use |
| --- | --- | --- |
| `extract_reference_keywords(ledger, plan, original, planner_settings, max_keywords)` | `auto_reference_keywords.py:105-174` | keyword extraction; exclusions negated/removed/count_zero/negation_scope_unproven (decision 538: an unreadable count excludes nothing; `count_unproven` is no longer produced and stays valid in old records) |
| `AutoBundleRequest`, `AutoBundleKeyword` | `knowledge_auto_bundles.py:173`; request built as in `auto_reference_stage.py:394-430` | request v1 |
| `AutoReferenceKnowledgeClient.retrieve(request, now, cancelled)` | `auto_reference_client.py:107`, `:134` | network call |
| `parse_stored_bundle`, `_verify_binding` | `auto_reference_client.py:524`, `:530-558` | frozen bundle and binding (owner, job, ledger hash, destination, request hash, keywords, expiry) |
| `knowledge_bearer_authorization` | `auto_reference_client.py:561` | auth header |
| `positive_verifier_entry`, `editor_entries` | `auto_references.py:189`, `:172` | entry shapes reused by the generation allocator |
| `_intent` classification | `auto_reference_synthesis.py:378-401` | reference: retrieval_unavailable -> text_only (capped), no_match_above_threshold -> no_reference |
| `reference_subject`, `prompt_image_indexes` | `reference_prompt_compiler.py:249`, `:293` | roster subject text and index-token detection |

Changes:

1. **Principal:** `knowledge_auto_bundles.py:102` `SERVICE_PRINCIPAL_ID = "correction_retrieval"` and `knowledge_api.py:1661-1677` `_require_service_scope` accept one principal. Add `generation_retrieval` as a second configured principal with its own key and the same scopes (create, read, blobs:read; `knowledge_api.py:1703-1710`); the bundle `owner_principal` binds it. `KnowledgeAutoBundleSettings` (`config.py:4509`) gains a principal map instead of a single `service_principal`.
2. **Client:** `AutoReferenceKnowledgeClient` takes `principal_id` (today hardcoded in the request hash at `auto_reference_client.py:156` and in `_verify_binding`). Destination stays `local` (refused otherwise at :143) for local generators; cloud generators see Q2.
3. **Keywords:** `extract_reference_keywords` uses the plan only for REMOVE edits (:125-130); add an optional `removed_requirement_ids` argument so generation passes none and no AuditPlan is needed. The docstring rule "the enhanced prompt never creates a keyword (decision D6)" (:26-27) stays for correction; generation gets `retrieval.keyword_source: original | original_plus_caller_enhanced` (default `original`, Q-5 "optional nha default prompt gốc"). Extra keywords come from a separate extraction of the caller-supplied enhanced prompt only (never from a VLM-written prompt: circular), deduplicated against original keywords by normalized query, ranked after all original keywords, and marked non-mandatory.
4. **Allocator:** new `generation_references.allocate_generation_references(material, *, generator_limits, total_reference_limit (m*k cap), per_keyword_max_references (m), max_keywords (k))`. It mirrors the correction order key of `auto_references.py:466-473` (fusion score, raw cosine, record id, requirement id): tops first (one per keyword, :535-542), then extras up to m per keyword (:543-572, same identity-key equality, ATK-NEG-04). Keywords whose top does not fit are `dropped_by_cap` with score recorded (Q-5 "≥1 ảnh/keyword theo điểm"). `allocate_references` (`auto_references.py:383-626`) is **not** refactored: it is coupled to AuditPlan/edits/CorrectionPolicy and its module is in correction evidence hash scope. A Hypothesis property test asserts both allocators give the same order and the same tops for equivalent inputs.
5. **Roster compiler:** add-only functions in `reference_prompt_compiler.py` (existing ones are canvas-bound, e.g. `:317`, `:339`, `:356`): `compile_generation_roster(entries, style)` where references are images 1..N (no canvas offset), styles FLUX "image N", Qwen `<imageN>`/"Picture N" (N058), Gemini caption. Invariant: the compiler is the only source of index tokens; a user or VLM prompt that already contains an index token (`prompt_image_indexes`) drops references with `prompt_image_index_conflict` (capped).
6. **Threshold:** the service-side threshold set (`min_dense_cosine`, `dev.yaml:1766`, 0.42 by decision 566, the user's N059 gate for VL-2B at 1024; false-accept upper bound 0.268 vs target 0.10 is a recorded shortfall) is shared with correction; k and m are generation client settings.
7. **Optional pre-generation consistency check:** `retrieval.pre_check: off | reference_audit_text` default `off` (correction `run_reference_audit`, `auto_reference_audit.py:251`, needs a SOURCE anchor and is not reused). Post-generation identity judgement (3.5) covers consistency.

### 3.3 Enhancement (R-226, R-188, R-200 amendment)

Reuse: `PromptEnhancer.enhance(original, *, supplied, ledger, budget, generator_identity, generator_limit, request_id, original_format)` (`prompt_enhancement.py:325`), mode logic :372-390, `_candidate_ledger` :517 (structured first, then one planner call with `source_image=None`), `qwen_client.request_inline_completion(..., images: Sequence[InlineImageAttachment])` (`qwen_client.py:744`, `:984`), `InlineImageAttachment(label, image_id, sha256, media_type, width, height, data)` (:365; `data` already accepts `AutomaticReferenceImage`).

Changes:

1. **References to the VLM (gap G2):** `prompt_enhancement.py:480-488` sends `images=()`. Add `references: Sequence[InlineImageAttachment]` to `enhance`; pass the allocated references (bounded by `enhancement.max_reference_images`, default = allocated count, validated <= VLM projector limit).
2. **Per-generator system prompt** (Q-2 "final prompt cho từng model"): `prompts/vlm/prompt-enhancer-flux2.md`, `-qwen-image.md`, `-gemini.md` (new, versioned IDs), selected by generator family; today one `PROMPT_ENHANCER_V06` (`prompts/vlm/prompt-enhancer.md`, `vlm_prompts.py:129,226`) says "Do not add requirements", which conflicts with Q-5 "Cho thêm chi tiết không bắt buộc" for generation only. The correction enhancer keeps V06.
3. **Ledger check mode:** `enhancement.ledger_check: strict | additive`. `strict` = today's `ledger_mismatch` (`prompt_enhancement.py:143-199`). Generation profiles use `additive`:
   - the original (kind, value) multiset is a subset of the candidate's (else `requirement_dropped` / `requirement_changed`);
   - COUNT and NEGATIVE requirements are never added and stay equal for original targets (`count_changed`, `negation_added`);
   - every original binding and dependency is preserved (`binding_changed`);
   - script set equal (`script_changed`);
   - additions are recorded as non-mandatory details (`added_details` in evidence) and never verified as mandatory.
   Rejection -> plain prompt used, cause recorded, outcome not capped. Additive also applies when no reference was found.
   The candidate ledger is obtained as today (`_candidate_ledger`, `prompt_enhancement.py:517-574`: structured parser first, else one ledger-extraction call recorded as `verification_calls=1`). With reference-derived additions the structured parser will rarely be COMPLETE, so that call is expected; it runs in the same VLM residency as the enhancer (no extra load) and stays inside the existing enhancement budget (R-184). It is a model reading the candidate, so its own failure means rejection (fail-closed), never acceptance.
4. **Index tokens:** the VLM output must contain no index token (`candidate_contains_image_index` -> rejected). The code roster is appended after the ledger check; the token budget (`generator_limit=request.max_prompt_tokens`, `image_generation_client.py:319-328`) is checked on the final composed prompt; over budget -> drop the roster and references (`roster_over_budget`, capped).
5. **Final verification always judges the original prompt's ledger** (section 3.5).

**R-200 amendment (generation only):** R-187/R-200 require the enhanced prompt to keep the exact requirement multiset. For the generation route (and only when `enhancement.ledger_check: additive`), the enhanced prompt may add non-mandatory details from references (Q-5 "Cho thêm chi tiết không bắt buộc"; R-226 "Amends R-187/R-200 for generation"); it is rejected only if it drops, changes or negates an original requirement. Correction keeps `strict`. Config validation refuses `additive` outside a generation profile block.

### 3.4 Generate (R-220, R-221, R-223, R-224, R-228)

- **Generator registry:** root `generation` (`config.py:5830`, single `GenerationClientSettings`, built by `ImageGenerationClient.from_resolved` at `image_generation_client.py:203`) becomes `generation_pipeline.generators: {id: GeneratorSettings}` plus `generation_pipeline.default_generator`. `GeneratorSettings` is a discriminated union: `openai_images` (existing `GenerationClientSettings`, runtime managed_weellm / sglang_diffusion / vllm_omni, `image_generation_client.py:40`) or `gemini` (3.6). Per request: `generator_id` optional; absent -> profile default; unknown or disabled -> refused; never rerouted (no fallback chain). Migration: the root `generation` key is refused with a message naming the new path (no silent alias).
- **Reference generation client:** new `reference_generation.py` with `ReferenceGenerationClient.generate(prompt, references, *, n, seed, size, ...)`, using `client.images.with_streaming_response.edit` analogous to `image_generation_client.py:412` (`generate`). Capability advertised only if the generator's endpoint is qualified for `reference_generation` and its per-endpoint reference limit is >= the allocated count; otherwise references are not sent (cap `references_not_supported_by_generator`).
- **Backends:** `flux2_image_backend.py` adds `reference_generate_batch(items, images)` calling `_regular_call(..., images=references)` with explicit height/width, sharing the global reference policy (`:183-234`, hard/soft limit, `max_total_reference_pixels`); `qwen21_editor.py` adds the same with `image=references` and explicit height/width (no SOURCE). Batch sharing requirement as in `qwen21_editor.py:636-640`.
- **Defaults (R-228, R-164, R-217):** `dev.yaml` default generator `flux2-klein` (Q-5 "FLUX.2 Klein trên 8 GB"); Qwen-Image-2.1 selectable; H200 profile default `qwen-image-2.1`; Turbo is a Vast-only optional profile slot (no design beyond the slot).
- **Ideogram 4.5 (R-224):** interface note only: it would be a third `GeneratorSettings` kind behind the same registry; JSON prompt format deferred; no implementation.

### 3.5 Select and accept (R-221, R-222, R-165, R-218)

- **Verifier:** `VisualVerificationRequest` (`visual_verifier.py:143-206`) requires a SOURCE distinct from the candidate and provenance `source_sha256` (:492); `observation_verify.py:62` `VERIFY_SYSTEM_TEXT` speaks of an edit. Add `GenerationVerificationRequest` (no source, no preservation goals, requirements from the ORIGINAL ledger, references with assignments) and a builder next to `build_observation_call` (`visual_verifier.py:522`) using a new system text revision `GEN_OBSERVATION_VERIFY_V01` ("You check a generated image ..."). Existing edit verification is unchanged.
- **Identity:** `run_identity_judgement` compares each candidate with its references, with `match`/`mismatch`/`unknown` and `reference_consistency` consistent/contradicts/unknown. [Decision 1253 prompt contract](../../prompts/vlm/reference-identity.md).
- **Automatic identity metric (Q-3 "còn độ đo này tui muốn bạn làm auto nha"):** DINO service `POST /v1/embeddings` (`dino_server.py:262`, N065, decision 190d) candidate-to-reference cosine. `acceptance.identity_metric: off | report | gate`, default `report`; `gate` refused by validation until a calibrated threshold artifact is configured (gap).
- **Ranking (deterministic):** verdict tier (passed > unverified > not passed) -> mandatory requirements satisfied (desc) -> unverifiable count (asc) -> identity matches (desc) -> DINO mean (desc, only when `report`; never overrides a verdict) -> seed order.
- **Pass:** every mandatory requirement satisfied, none unverifiable, every identity `match` and `consistent`, and no cap reason in the job. Otherwise `completed_unverified` / `needs_review` / `not_completed` (`result_gate.py:32-38`). Each candidate is one automatic pass with its own verdict (R-218).
- **Selection:** `selection: automatic | manual` (request may override). Response: best first plus the full ranked list with verdicts. `manual`: job waits in `awaiting_selection` until `POST /v1/generation/jobs/{id}/select` or the selection deadline; a manual choice never changes a verdict.

### 3.6 Gemini generator (R-223)

- `gemini_generator.py` reusing the `gemini_editor.py:203-221` request shape: `client.aio.interactions.create(model, input=blocks, response_format={"type":"image","image_size":..., "mime_type":...}, generation_config=..., background=False, store=False, stream=False, timeout=...)` (google-genai 2.23.0, `client.py:96`). **Text-only input is an assumption** (not verified in the SDK or by a live call; gap).
- Enabled only when `policy.allow_cloud: true` and the generator entry is enabled; one call per image counts against a configured call budget (`gemini.max_calls_per_job`, `gemini.max_calls_per_day`); exhausted -> `failed`, no fallback. Input-image limits `gemini_editor.py:261-265`.
- References to Gemini: see Q2 (default: not sent; capped when keywords matched).

### 3.7 Generate-then-correct (R-008, R-165)

- `correction.mode: off | after_generation` (profile), request override allowed; `correct_when: not_passed | always` (default `not_passed`, PM proposal pending user review). Q-3 "chạy thử alone trước ... sau khi thêm edititing nó có ok ko nha (có option chọn nha)": the generation-only output is always retained and returned beside the corrected one. Since decision 410, `not_passed` also skips a correction that only unliftable caps would leave pointless (`correction_skipped_capped`; `always` never skips), and a `needs_review` or `completed_unverified` verdict with no violated row (`correction_skipped_nothing_violated`, with `violated_count` and `unverifiable_count`): see [R3-always-image](R3-always-image.md).
- The orchestrator submits an in-process correction job (`correction_jobs_api.py:293` `submit(envelope, source, actor_id)`) with the chosen candidate bytes, the prior trusted ledger (no second planner call) and a pre-frozen bundle: `auto_reference_stage.py` gains a path that accepts `parse_stored_bundle` output verified by `_verify_binding` against the stored generation request; it never calls `retrieve`. Expired bundle -> affected keywords `bundle_expired`, text-only, capped.
- The current implementation documents decision 683 and the handoff evidence under [frozen-reference reuse](../generation-pipeline.md#frozen-reference-reuse-with-unproven-negation).

### 3.8 Orchestrator and API

- `generation_pipeline.py` (stage machine), `generation_jobs.py` (durable store, idempotency key, request hash), `generation_jobs_api.py` (`POST /v1/generation/jobs`, `GET .../{id}`, `POST .../{id}/cancel`, `POST .../{id}/select`), CLI command for the R-216 run. States: `accepted -> planning -> retrieving -> enhancing -> generating -> verifying -> [awaiting_selection] -> [correcting] -> terminal`, explicit terminal allowlist (lesson: terminal allowlists).
- Committed profiles: `generation_pipeline.enabled: false`, `retrieval.mode: off` (threshold provisional, A4); enabled in `configs/evaluation/*.local.yaml`. PM decision pending user review.

## 4. Configuration schema (new or changed)

| Path | Type | dev (8 GB) | h200 | Validation | Literal class |
| --- | --- | --- | --- | --- | --- |
| `generation_pipeline.enabled` | bool | false | false | required | configurable |
| `generation_pipeline.default_generator` | str | `flux2-klein` | `qwen-image-2.1` | must be a key of `generators` and enabled | configurable |
| `generation_pipeline.generators.<id>` | union `openai_images` / `gemini` | flux2-klein, qwen-image-2.1 | qwen-image-2.1, flux2-klein, turbo slot (Vast only) | id pattern; kind discriminator; no extra fields | configurable |
| `...generators.<id>.reference_generation.enabled` | bool | false until qualified | false until qualified | true requires a qualification record | configurable |
| `...generators.<id>.reference_generation.max_reference_images` | int | FLUX profile hard limit | Qwen 10 | 1..artifact limit (Qwen 10, external endpoint limit) | configurable within artifact-bound limit |
| `generation_pipeline.n.default` | int | 2 | 2 | 1..10000 | configurable |
| `generation_pipeline.n.max` | removed (decision 278) | - | - | a profile declaring it is refused with a migration message | - |
| `generators.<id>.batch` (`status`, `measurement_sha256`, `measured_binding_sha256`, `parallel_calls`, `seconds_per_call`) | block | provisional, 1 | provisional, 2 | N083 | configurable |
| per-call `max_n` (existing) | int | 2 | 8 | <= `MAX_BATCH_ITEMS` 8 | protocol-bound |
| `generation_pipeline.retrieval.mode` | `off`/`auto` | off | off | auto requires knowledge principal configured | configurable |
| `...retrieval.max_keywords` (k) | int | 4 | 8 | 1..service `max_keywords` | configurable |
| `...retrieval.per_keyword_max_references` (m) | int | 1 | 2 | 1..service per-keyword clamp | configurable |
| `...retrieval.total_reference_limit` | int | 4 | 9 | >= 1; <= generator limit (checked at admission) | configurable |
| `...retrieval.keyword_source` | `original`/`original_plus_caller_enhanced` | original | original | enum | configurable |
| `...retrieval.enhanced_keyword_budget_calls` | int | 0 | 1 | 0..1 | configurable |
| `...retrieval.pre_check` | `off`/`reference_audit_text` | off | off | enum | configurable |
| `...retrieval.untrusted_ledger.mode` (decisions 531, 532) | `off`/`on` | on | on | required in every profile; inert while `retrieval.mode` is `off` | configurable |
| `...untrusted_ledger.max_keywords` | int | 4 | 4 | >= 1, <= `retrieval.max_keywords` | configurable |
| `...untrusted_ledger.windows.*` (`max_words`, `max_unspaced_characters`, `max_windows`, `include_whole_prompt`) | the `word_windows_v1` settings (G5g: the three cue-table keys `negation_scope`, `unaccented_cue_spans`, `uncovered_script_negation` are retired, decisions 576, 577) | 4, 6, 256, false | same | a prompt over `max_windows` retrieves nothing (cap `retrieval_unavailable`) | configurable |
| `...untrusted_ledger.negation_judge.timeout_seconds` | int | 60 | 60 | >= 1, < `deadlines.retrieval_seconds` while `on` | configurable |
| `...untrusted_ledger.negation_judge.unknown_policy` | `exclude`/`retrieve_unverified` | exclude | exclude | enum | configurable |
| `knowledge.auto_bundle.principals.<id>` | map (key ref, scopes) | correction_retrieval, generation_retrieval | same | known ids; credential ref under `.secrets/` | configurable |
| `generation_pipeline.enhancement.mode` | `off`/`caller_supplied`/`vlm`/(`caller_or_vlm`, Q1) | off | off | enum | configurable |
| `...enhancement.ledger_check` | `strict`/`additive` | additive | additive | additive only in generation block | configurable |
| `...enhancement.prompt_ids.<family>` | str | per family | per family | must resolve to a prompt file with version ID | configurable |
| `...enhancement.max_reference_images` | int | 4 | 9 | <= VLM projector image limit | configurable |
| `generation_pipeline.acceptance.identity_metric` | `off`/`report`/`gate` | report | report | `gate` needs calibration artifact | configurable |
| `...acceptance.selection` | `automatic`/`manual` | automatic | automatic | enum | configurable |
| `...acceptance.selection_deadline_seconds` | int | 3600 | 3600 | >= 1 | configurable |
| `generation_pipeline.correction.mode` | `off`/`after_generation` | off | off | after_generation needs correction service configured | configurable |
| `...correction.correct_when` | `not_passed`/`always` | not_passed | not_passed | enum | configurable (PM proposal) |
| `...deadlines.job_seconds`, per-stage seconds | int | profile | profile | > 0, sum <= job | configurable |
| `generators.<gemini>.max_calls_per_job` / `max_calls_per_day` | int | n/a (allow_cloud false) | n/a | >= 1; needs `policy.allow_cloud` | configurable |
| `...gemini.cloud_references` | `forbidden`/`rights_checked` (Q2) | forbidden | forbidden | rights_checked needs destination cloud rights | configurable |

Every new field also updates `tests/config_factories.py` (lesson) and gets an override test and a refusal test.

## 5. Failure table

| Condition | Behaviour | Outcome cap | Evidence field |
| --- | --- | --- | --- |
| Planner ledger untrusted / incomplete | no enhancement under `enhancement.untrusted_ledger: skip` (every committed profile; `same_intent_check` admits one behind the same-intent verdict, decision 1071, [behaviour](../generation-pipeline.md#enhancement-deadline-and-scheduling-decision-250b-ruling-decision-254)). With `retrieval.untrusted_ledger.mode: on` (decisions 531, 532; S25 "references 0 = pipeline bug") retrieval still runs from the planner's own ENTITY quotes, merged or not: one text-only negation-judge call (a route-A pick sees only affirmed quotes), approved references sent, roster appended by code. No reply retrieves nothing. With `off`: no retrieval | capped `ledger_untrusted` (always, job stays `unverified`); `retrieval_unavailable` with no usable reading (`model_reading_missing`, `no_mentions`, `model_quote_unbound`) or more quotes than `windows.max_windows` | planner failure cause; `retrieval.untrusted` (ledger mode, segments, judge digest) |
| Negation scope unproven for a keyword | keyword excluded (the untrusted path: judge `unknown`, failure or timeout under `unknown_policy: exclude`, and always for a segment, because every segment is negation-exposed (G5g: no cue table marks a clause); a judge `negated` verdict excludes without a cap) | capped | `negation_scope_unproven` |
| Ledger has no entity | plain generation | not capped | `no_keywords` |
| No match above threshold (all keywords) | text-only generation ("ko thì vẫn generate") | not capped | `no_match_above_threshold` |
| Partial no match | those keywords omitted | not capped | per keyword |
| Retrieval unavailable (setup, transport, auth, binding, expiry) | text-only generation | capped unverified/NEEDS_REVIEW (R-229) | `retrieval_unavailable` + cause |
| Over cap | >=1 per keyword by score, lowest keywords dropped, generate | not capped | `dropped_by_cap` + scores |
| `query_unsupported` | keyword not retrieved | capped when an original query has an independent refusal. A judge's `not_plain` decision has no cap (1254). | `query_unsupported` when capped |
| `keyword_limit_exceeded` | top-k kept | not capped | `keyword_limit_exceeded` |
| Prompt already contains an index token | references dropped | capped | `prompt_image_index_conflict` |
| Enhancement rejected / VLM failure | plain prompt | not capped | cause (`requirement_dropped`, ...) |
| Final prompt over generator budget with roster | references dropped, text-only | capped | `roster_over_budget` |
| Untrusted-ledger rewrite over generator budget with roster (decision 1071), plain prompt with the same references within it | rewrite refused; plain prompt and references sent | as any enhancement fallback | `roster_over_budget` |
| References exceed generator hard limit | never sent beyond limit; extra dropped by score | capped if a keyword loses its top | `generator_reference_limit` |
| Soft limit exceeded | strict: refuse; warning: proceed and record | per policy | `reference_soft_limit` |
| Generator error / timeout | `failed`, no reroute | failed | generator cause |
| Some n-chunks fail | keep produced candidates | `n_incomplete` recorded, ranking over produced | chunk causes |
| Verifier unavailable | candidates unverified | `completed_unverified` | cause |
| Identity `unknown` / `mismatch` / `contradicts` | not passed | not passed | per candidate |
| Job deadline | best existing candidate as `completed_unverified`, else `failed` | capped | `deadline_exceeded` |
| Cancel | stop at next stage boundary, release resources | `cancelled` | stage |
| n > 10,000 (job request parser bound) or measured calls exceed the generation deadline | refused at admission | refused | `n_exceeds_request_parser_bound` / `generation_deadline_infeasible` |
| Unknown / disabled generator | refused | refused | `generator_unavailable` |
| Cloud generator without `allow_cloud` | refused | refused | `cloud_not_allowed` |
| Gemini budget exhausted | `failed`, no fallback | failed | `cloud_budget_exhausted` |
| Correction failure | generation outcome retained and returned | generation verdict | correction cause |
| Bundle expired before correction | text-only for affected keywords | capped | `bundle_expired` |

## 6. Evidence lineage

Per job record: original prompt sha256; caller enhanced prompt sha256 (if any); planner identity and ledger sha256; keyword list with source (original / caller-enhanced) and exclusions; bundle id, `request_sha256`, `owner_principal=generation_retrieval`, threshold_set_digest, expiry; per allocated reference: record id, blob sha256, score, keyword, roster index; dropped keywords with reason and score; enhancer prompt id and version, VLM identity, candidate prompt sha256, ledger-check mode and result, `added_details`; final composed prompt sha256 and roster; generator id, runtime, model identity, endpoint qualification id; request size, n, seeds, per-call grouping; per candidate: image sha256, verifier protocol and system text revision, verdicts, identity verdicts, DINO cosines; ranking key and selected candidate; correction job id and its bound input sha256 (= selected candidate) and the same bundle id. Hash scopes: new modules get their own `implementation_files` closure (`image_generation.py:544` pattern); changes to shared scoped modules stale existing evidence and are listed in task Configuration impact (lesson: hash scope = import closure).

## 7. Concurrency and lifecycle (8 GB: one heavy model at a time)

- Order on 8 GB: planner VLM -> release -> embedding lease (retrieval, `dev.yaml:1421-1480` CUDA0 host lease) -> release -> enhancer VLM -> release -> generator (all n chunks of the job in one residency) -> release -> verifier + identity VLM (all candidates in one residency) -> DINO lease -> release -> optional correction job (its own leases). VLM loads 2-3 times per job; `unload_when_idle`, `idle_grace 0` (`dev.yaml:1592-1614`).
- Concurrency: jobs are admitted concurrently; GPU stages are serialized by the host lease and CPU stages (keyword extraction, bundle verification, allocation, roster compile, ranking) overlap. Generator micro-batching only merges requests with identical conditioning (text-only requests by `compatibility_key`, `image_generation.py:292`; reference requests never merge). Real capacity reported, not claimed parallel.
- H200: same scheduler; generator and VLM may be co-resident only under an explicit approved warm profile.
- Cancel and deadline release every lease (tested).

## 8. Test plan

CPU unit/contract (default suite, labelled doubles):
- planner: invocation without image; refusal of an edit without its image when `include_source_image` (text-to-image plans from text, decision 1069); each provider path.
- retrieval: principal binding (wrong principal refused, both directions); keyword source option ordering; allocator property test vs correction allocator; over-cap >=1 per keyword; no match vs unavailable (cap only for unavailable); expiry.
- enhancement: references reach `request_inline_completion`; additive check property tests (dropped, changed, negated, count added, binding changed rejected; added detail accepted); index-token refusal; budget on composed prompt; strict unchanged for correction.
- wire: multipart `image[]` order, `canvas=none` capability selection, absent `size` refused, external endpoint unqualified -> capability not advertised; per-call n chunking and seeds; route splitting above the per-call limit; `n_exceeds_request_parser_bound`.
- acceptance: verification without source; ranking determinism; unverifiable never passes; manual selection never changes a verdict.
- correction chaining: no `retrieve` call (spy), same bundle id, original ledger reused.
- config: every field override + refusal; migration refusal for root `generation`.
- Targeted mutants per task (3-10).

Live (PM, gpu-live-run, after code): R-216 about 5 prompts on 8 GB with FLUX.2 Klein (R-228): at least one with matched references, one with no match, one with negation, one count, one with an enhanced caller prompt; n=2; generation-only then generate-then-correct; artifacts and environment metadata recorded. Qwen-Image-2.1 on H200 separately. External runtime qualification of `reference_generation` per endpoint.

## 9. Risks

- Evidence staleness: edits to `flux2_image_backend.py`, `qwen21_editor.py`, `prompt_enhancement.py`, `visual_verifier.py`, `auto_reference_client.py` change hashed closures of qualified routes; each task lists requalification needs.
- Shared files `config.py` and `configs/dev.yaml`: block ownership per task, sequential PM merge.
- Threshold `min_dense_cosine 0.42` (decision 566, user-chosen, N059 section 8.1): measured false-accept upper bound 0.268 vs target 0.10, a recorded shortfall; generation retrieval quality is remeasured in the GPU round, not proven.
- vLLM-Omni Klein 4-image cap and SGLang n clamp 10: per-endpoint limits must bind the allocator.
- Additive ledger check is weaker than strict: mitigated by verification against the original ledger and non-mandatory labelling of additions.
- 8 GB latency: 2-3 VLM loads per job; reported, not hidden.
- Gemini text-only request shape unverified.

## 10. Questions for the user (genuine conflicts only)

**Q1. Caller enhanced prompt while the mode is `vlm`.** R-188 (decision 212, register text): "The configuration chooses; a request cannot change the mode, and a request that sends an enhanced prompt when the mode is not `caller_supplied` is refused with a precise reason". Q-4: "với enhance prompt lấy từ enhance prompt input (nếu có) còn ko lấy prompt + reference để VLM nó edit ok hơn" (use the caller's enhanced prompt if present, else the VLM). Under R-188 a `vlm` profile refuses a caller prompt, so one profile cannot serve both halves of Q-4 (and Q-1 "dùng enhance_prompt (nếu có) còn ko dùng prompt thường"). **Recommendation:** add config mode `caller_or_vlm` (caller prompt has priority and is handled as `caller_supplied`, including its trust/verify option; else VLM with references); the mode is still config-chosen and the request cannot switch it; committed profiles stay `off`. Until answered, generation implements `off`, `caller_supplied`, `vlm` exactly as R-188.

**Q2. Automatic references to the cloud Gemini generator.** Q-5 "Có, tùy chọn qua cấu hình" and Q-4 "+ ảnh reference nếu có" vs correction rule D4 (automatic references never reach a cloud editor; `auto_references.py:421-423` `dropped_cloud_destination`). **Recommendation:** default `cloud_references: forbidden` (Gemini runs text-only, capped when keywords matched); optional `rights_checked` sends only references whose rights allow cloud use (`knowledge_auto_bundles.py:697` `may_send_to_cloud`).

Not questions: R-229 (approved, decision 225). PM proposals pending user review: `correct_when` default `not_passed`; committed pipeline and retrieval disabled.

## 11. Gaps (listed, not dropped)

- R-057 A4 threshold calibration and A5 comparison: out of scope; generation threshold provisional.
- Gemini text-only input shape: assumption until SDK source or live check.
- External runtime qualification of `reference_generation` (SGLang, vLLM-Omni): later live task.
- DINO `gate` calibration: future task; `report` only.
- Ideogram 4.5 JSON prompt: interface note only (R-224).
- Leading-product quality (CLAUDE.md s10, decisions 185/186/191) is measured by the R3-E2E criteria, not by this design.
- Audit G8 (register corrections, PM-owned), G9 (A4/A5), G10 (automatic ADD, own task): not designed here.
- dev per-call `max_n` (today 2) and `batch` are unmeasured on 8 GB; `scripts/generation_batch_measure.py` measures them (N083).

## 12. Requirement trace

| Row / quote | Design section |
| --- | --- |
| R-002 (one service per model exposes Generations and Edit) | 2 (reference generation rides the same service's Images Edit route; text-only stays on Generations) |
| R-003 (FLUX.2 parity with Qwen-Image-2.1) | 2, 3.4 (both backends get `reference_generate_batch`) |
| R-005 (select among generation backends by config) | 3.4 registry, 4 |
| R-006 (optional enhancement; VLM sees references) | 3.3 |
| R-008 (generate-then-correct flow) | 3.7 |
| R-009 (R3-E2E images from FLUX.2 Klein Generations path) | 3.4 (text-only Generations path unchanged, so the collector is unaffected), 8 |
| R-055 (automatic retrieval, image-index naming; met in correction) | 3.2 (reused, not refactored) |
| R-057 (threshold calibration A4/A5) | 3.2 item 6, 11 (gap: out of scope) |
| R-164 (8 GB: FLUX.2 first in dev order) | 3.4, task GEN-SMALL-R164 |
| R-165 (generate-then-correct is one request; separate APIs remain) | 3.7, 3.8 |
| R-184 (enhancement off in committed profiles, budget, plain fallback, validator-gated) | 3.3, 4 (committed `off`) |
| R-187 (strict ledger comparison) | 3.3 (kept for correction) |
| R-188 (modes config-chosen; caller prompt refused outside `caller_supplied`) | 3.3, 10 Q1 |
| R-200 (R-187 stays strict) | 3.3 amendment (generation only, via R-226) |
| R-206 (ledger once per request, shared, not charged to enhancement budget) | 3.1 |
| R-216 (5-prompt 8 GB live run before Vast) | 8 |
| R-217 (Turbo Vast-only optional) | 3.4 (profile slot only) |
| R-218 (verdict per automatic pass) | 3.5 |
| R-219 (generation retrieval, enhancement with references, reference-conditioned path, image-index naming) | 1, 2, 3.2, 3.3 |
| R-220 (per-request generator, profile default, no reroute) | 3.4, 5 |
| R-221 (n default 2, per-profile limit, ranking, manual option) | 2 (`n`), 3.5, 4 |
| R-222 (automatic acceptance incl. identity metric) | 3.5 |
| R-223 (Gemini optional under allow_cloud and budget) | 3.6, 10 Q2 |
| R-224 (Ideogram interface note) | 3.4 |
| R-225 (over-cap rule) | 3.2 item 4 |
| R-226 (enhancement with references, additive check) | 3.3 |
| R-227 (keyword source option) | 3.2 item 3 |
| R-228 (8 GB FLUX.2 Klein, Qwen main on servers) | 3.4, 4, 8 |
| R-229 (retrieval unavailable: text-only, capped) | 3.2, 5 |
| Q-1 | 1, 3.2, 3.3 |
| Q-2 | 3.3 items 1-2 |
| Q-3 | 2 (`n`), 3.5, 3.7 |
| Q-4 | 1, 2, 3.2, 3.3, Q1 |
| Q-5 | 3.2 items 3-4, 3.3, 3.4, 3.6, 2 (`n`) |
| Q-6 | 5 |

Audit gaps (`tasks/archive/closed-20261231/PIPELINE_REQUIREMENTS_AUDIT_2026-10-09.md`): G1 retrieval in generation -> 3.2; G2 enhancer without references -> 3.3 items 1-2; G3 no ledger caller -> 3.1; G4 no product flow or acceptance -> 3.5, 3.7, 3.8; G5 single-model config -> 3.4; G6 `n`/best-of-n -> 2, 3.5; G7 dev order -> task GEN-SMALL-R164; G11 Gemini -> 3.6 (budget: the approved Gemini call budget, ARCH:120 per the audit); G12 Ideogram -> 3.4. Out of scope here, listed in 11: G8 (register fixes, PM), G9 (A4/A5 calibration), G10 (automatic ADD, R3-AUTO-ADD).

## 13. Research evidence

| Source and version | Raw/summary | Finding | Class |
| --- | --- | --- | --- |
| openai 3.13.0 `types/image_generate_params.py`, `image_edit_params.py:15-23,50,58-63,76-77` | summary | Generations has no image input; Edit takes up to 16 images, mask on first, n 1-10 | lib |
| Diffusers 0.41.0.dev0 `pipeline_flux2_klein.py:616-637,763-787,804-811` | summary | flat shared condition list, 1 MP resize, explicit geometry wins, no count limit | lib |
| Diffusers 0.41.0.dev0 `pipeline_qwenimage21.py:211-259,505-529,598-627` | summary | t2i template when no image; shared list across prompts; geometry from last image unless given | lib |
| WeeLLM `weeimagetoimagepipeline.py:50-74` | summary | refuses image=None, filters unsupported kwargs | lib |
| N030 B.1/B.2 | summary | vLLM-Omni/SGLang merge `image[]` into one list; Klein 4, QwenEditPlus 4; SGLang n <= 10 | doc |
| N018 / N016 / N058 | summary | Qwen-Image-2.1 up to 10 condition images; per-editor index conventions | doc |
| N077 (branch `76ff3ce`) | summary | correction service owns generate-correct jobs; omits references | doc |
| INT `prompt_enhancement.py:143-199,325,480-488` | summary | strict check; VLM gets `images=()` | code |
| INT `requirement_planner.py:166-188`, `qwen_requirement_provider.py:84-93`, `gemini_flash_lite_planner.py:310` | summary | planner invocation needs an image; unconditional consumers | code |
| INT `auto_reference_client.py:134-156,530-558`, `knowledge_api.py:1661-1677` | summary | single hardcoded principal, local destination only | code |
| INT `auto_references.py:383-626` | summary | allocation order and caps coupled to correction plan | code |
| INT `image_generation.py:204`, `editor_worker_protocol.py:20`, `config.py:2006,2160` | summary | `le=8` = worker batch limit | code |
| INT `visual_verifier.py:143-206,492`, `observation_verify.py:62` | summary | verification needs SOURCE; edit-specific text | code |
| INT `gemini_editor.py:203-221,261-265`; google-genai 2.23.0 `client.py:96` | summary | interactions request shape; text-only generation unverified | code / assumption |
| INT `dino_server.py:262`, N065 | summary | `/v1/embeddings` usable as identity metric; uncalibrated | code / doc |
| `tasks/REQUIREMENTS.md` R-187/188/219..229; `tasks/archive/closed-20261231/PIPELINE_REQUIREMENTS_AUDIT_2026-10-09.md` G1-G12 | summary | rows and gaps traced in section 12 | doc |

## 14. Handoff

- **Current status:** design proposal complete; awaiting PM integration (note number) and user answers to Q1/Q2.
- **What was already done:** INT code, Diffusers/OpenAI/WeeLLM sources and project notes read; wire contract chosen; config, failure, lineage, lifecycle, tests and trace written; task split in `task-split.md`.
- **What the next agent must do:** implement tasks in `task-split.md` order; before GEN-WIRE confirm the managed listener extension name with the PM; verify the Gemini text-only shape in GEN-GEMINI before code.
- **What must not be repeated:** do not re-research OpenAI Edit/Generations shapes, pipeline reference handling or the `le=8` origin (section 13); do not refactor `allocate_references` (evidence stability).
