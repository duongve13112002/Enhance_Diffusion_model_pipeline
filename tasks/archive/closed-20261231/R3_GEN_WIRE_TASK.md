> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-WIRE: reference-conditioned generation on Images Edit without a canvas

## Task brief

- **Task name:** R3-GEN-WIRE a1 (brief `.tmp/codex-prompts/r3-gen-wire-a1-sonnet.md`).
- **Responsible role:** Developer.
- **Task difficulty and assigned model:** high-risk; Claude Code, Sonnet 5.5, `sonnet-implementer-high`.
- **Reasoning effort and reason:** high; wire protocol, identity binding, editor backends inside evidence hash scopes.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Objective:** `POST /v1/images/edits` with the declared extension field `canvas=none` selects capability `reference_generation`: `image[]` is the ordered reference list only (image 1..N, no SOURCE, no mask), `size` is required, `n`, `seed`, `prompt`, `model` are sent. FLUX.2 Klein and Qwen-Image-2.1 backends pass the ordered list as the pipeline `image=` list with explicit height/width. A new `ReferenceGenerationClient` uploads real bytes in order and binds provider/runtime/model identity. Text-only generation stays on `/v1/images/generations`.
- **Requirements:** R-002, R-003, R-206, R-219..R-233; decisions 223-227. User words: "service sinh anh va service edit ... chung y ... chi khac them anh input" (generation and edit services are the same idea; the only difference is an added input image) and "anh reference neu co (ko thi van generate)" (reference images if any; none still generates).
- **Current status:** see Handoff.
- **Scope and affected files:** see Completion report.
- **Acceptance criteria:** multipart order preserved to the pipeline list; no SOURCE semantics on `canvas=none`; missing `size` refused; over-limit refused; batches never mix requests with different references; external capability not advertised unless qualified; unchanged edit and generation behaviour without the field; pre-mortem table tracked; Hypothesis property for multipart order and field parsing.
- **Constraints and security cautions:** brief footer in full. No docs edits in this attempt (docs once at acceptance).
- **What must not be repeated:** nothing yet.

### Research required before code

1. Diffusers FLUX.2 Klein and Qwen-Image-2.1 `__call__` signatures and image-list semantics at the installed version.
2. openai SDK Images Edit multipart shape for a list of images.

### Configuration impact

| Setting | Schema / source | Profiles |
|---|---|---|
| `editor.local_services.<name>.reference_generation.enabled` (bool, default off) | `ReferenceGenerationListenerSettings` in `config.py`, optional sibling field on `LocalEditorSettings` | `configs/dev.yaml` and example profiles: block present and disabled (decision 227c) |
| `editor.local_services.<name>.reference_generation.max_reference_images` (int, 1..backend cap) | same; validated against the backend cap (`QWEN21_MAX_CONDITION_IMAGES`, FLUX per profile limit) | same |
| `generation.<client>.reference_generation.{enabled,max_reference_images,qualified}` for the external-runtime client | `ReferenceGenerationClientSettings` in `image_generation_client.py` (excluded from `deployment()` so existing generation evidence is unchanged) | example profiles (disabled) |
| `size` required (per request) | wire rule on `canvas=none` | n/a (protocol) |
| per-call `n` bound | reuses `max_n` (protocol-bound 8, `MAX_BATCH_ITEMS`) | unchanged |
| `QWEN21_MAX_CONDITION_IMAGES = 10` | artifact-bound constant (model card), distinct from existing `QWEN21_MAX_REFERENCE_IMAGES = 9` which counts the SOURCE | n/a |

Evidence hash scopes: backend modules (`flux2_image_backend.py`, `qwen21_editor.py`, `editor_worker.py`, `editor_process.py`, `editor_service.py`, `images_edit_endpoint.py`, `config.py`) are in generation and/or edit import closures. The new setting is excluded from `edit_evidence_projection()` and `GenerationClientSettings.deployment()` so profile-derived digests do not change; code-closure digests do (see Completion report for the requalification list).

## Completion report

### Result

`canvas=none` on `POST /v1/images/edits` now selects `reference_generation` on the managed listener; the FLUX.2 Klein and Qwen-Image-2.1 backends run one request with the ordered reference list as the pipeline `image=` list and explicit height/width; `ReferenceGenerationClient` uploads real bytes in order and binds provider/runtime/model identity. Without the field every edit and text-generation path is unchanged (existing tests unchanged apart from the six listed under "Existing tests touched").

- **Fail-closed invariant (stated before code):** a request is reference generation if and only if the form declares exactly `canvas=none` (no case-folding or trimming) and every other field is in the named allowlist; there is no mask or `strength`; `size` is present; `1 <= images <= listener limit <= backend ceiling`; `n`, `seed`, `output_format` go through the unchanged text-generation normalizer; every image is bound as `ImageRole.REFERENCE` in arrival order (positions 1..N) with no SOURCE and no preservation binding; each admitted request gets a unique scheduler key, so two requests never share a pipeline call; the capability is advertised only while the listener (or the external-runtime client block) is enabled and, for external runtimes, qualified by a recorded limit. Anything else is a typed refusal before any worker or pipeline work.
- **Scope (files):** new `src/image_correction/reference_generation.py` (constants, models, builder, batch payload, client), `tests/unit/test_reference_generation.py` (99 tests). Edited: `images_edit_endpoint.py` (declared `canvas` field, edit builder refuses it, public `parse_seed_text`/`build_image_payload`), `image_generation.py` (two vocabulary codes), `image_generation_client.py` (optional client block, excluded from `deployment()`), `config.py` (`ReferenceGenerationListenerSettings`, validator, evidence-projection exclusion), `editor_service.py` (route branch, `reference_generate`, reference admission, service-info key), `editor_process.py`, `editor_worker.py` (framed `run_reference_generation`, transient child), `flux2_image_backend.py`, `flux2_editor.py`, `qwen21_editor.py` (`validate_reference_generation`, `reference_generate_batch`), `managed_service_server.py` (passes the block), `images_edit_served_evidence.py` (legacy snapshot tolerance), `flux2_smoke.py`/`qwen21_qualification.py` (base config digests exclude the new field), six evidence manifests, eight profiles, `tests/conftest.py`, `tests/fixtures/r3_depth_inventory.json`, `tests/unit/test_auto_reference_off_golden.py`.
- **Existing tests touched:** `test_auto_reference_off_golden.py` (four profile digests recomputed by design, decision 227c: each committed profile gains a disabled block), `test_image_generation.py` (optional client field list), `test_image_generation_followup.py` (projection pop and two status rows), `tests/conftest.py` (new file in the precision-fixture allowlist), `r3_depth_inventory.json` (two BOUNDED rows).

### PM decision pending user review (FLUX limit)

The brief says "FLUX per profile hard/soft limit". The per-profile value is configurable (`max_reference_images`), but the ceiling constant `FLUX2_MAX_CONDITION_IMAGES = 4` is an addition of this attempt: Diffusers sets no cap for Klein; 4 is the vLLM-Omni Klein documented limit quoted in N078 and the conservative 8 GB choice. It lives in `reference_generation.py`, is validated in `Flux2BackendConfig` and `LocalEditorSettings`, and can be raised in one place. PM: confirm 4 or give the Klein limit to use. Until then a profile above 4 is refused (test `test_flux_listener_override_and_refusals`).

### Pre-mortem mapping (`.tmp/pm-state/gen-w1-premortem-gemini-20261009.md`)

| Attack | Test (tests/unit/test_reference_generation.py) | Note |
|---|---|---|
| WIRE-UNI-01 canvas casing | `test_builder_requires_exact_canvas_none`, `test_edit_builder_never_accepts_a_canvas_field`, `test_property_field_parsing_is_an_exact_allowlist` | code `canvas_unsupported` (catalogue: `unsupported_canvas_mode`) |
| WIRE-UNI-02 prompt budget | `test_listener_refuses_before_any_pipeline_work` | refused at admission by the text normalizer |
| WIRE-NEG-01 zero references | `test_listener_refuses_a_mask_zero_images_and_mixed_field_names` | deviation: `invalid_multipart` (existing parser rule), not `reference_required`; still 400 before any work |
| WIRE-NEG-02 limit overflow | `test_builder_over_limit_is_refused_never_truncated`, `test_flux_backend_refuses_mixed_batches_and_over_cap_without_loading`, `test_qwen_backend_refuses_mixed_over_cap_disabled_and_size_policy` | refused at builder, service and backend (three layers) |
| WIRE-NEG-03 n bounds, seeds | `test_builder_n_within_policy_and_seed_sequence`, `test_listener_n_greater_than_one_runs_in_one_pipeline_call` | `n` stays `1` only for edit |
| WIRE-ID-01 canvas hijack | `test_builder_binds_every_image_as_an_ordered_reference_with_no_source`, `test_text_work_item_and_text_payload_refuse_a_reference_request` | |
| WIRE-ID-02 batch contamination | `test_concurrent_reference_requests_never_share_a_batch`, `test_reference_digest_binds_the_ordered_references`, both backend mixed-batch tests | |
| WIRE-ID-03 order | `test_property_multipart_order_reaches_the_bound_request`, `test_listener_reference_generation_order_geometry_seeds_and_receipt`, backend list tests | |
| WIRE-ID-04 unqualified external | `test_unqualified_endpoint_never_advertises_the_capability`, `test_external_runtime_without_a_field_mapping_is_refused` | |
| WIRE-ID-05 model mismatch | `test_builder_allowlist_refusals` (`model_mismatch`) | |
| WIRE-CON-01 FLUX single use | `test_flux_backend_passes_the_ordered_list_with_explicit_geometry_in_one_call` | `n` images in one call |
| WIRE-CON-02 pixel budget | `test_builder_refuses_an_oversized_reference_pixel_count`, `test_listener_pixel_budget_is_enforced_at_admission`, `test_flux_backend_refuses_an_expired_deadline_and_a_pixel_overrun` | |
| WIRE-CON-03 disconnect cleanup | existing reader tests (unchanged code path) | `not_run` as a new test: reader not modified |
| WIRE-PROT-01 size required | `test_builder_requires_explicit_size_and_never_takes_reference_geometry` | |
| WIRE-PROT-02 Windows filename | `test_listener_refuses_unsafe_filenames_and_truncated_streams` | python-multipart reduces `C:\x\y.png` to its basename before the allowlist, so it is accepted; `../x` is refused |
| WIRE-PROT-03 mixed field names | `test_listener_refuses_a_mask_zero_images_and_mixed_field_names` | |
| WIRE-FAIL-01 mask | `test_builder_refuses_a_mask_and_an_unlisted_seed_field` | code `mask_unsupported` (catalogue: `mask_unsupported_for_canvas_none`) |
| WIRE-FAIL-02 disabled | `test_listener_disabled_capability_is_refused_and_edit_is_unchanged` | 503 `reference_generation_disabled` |
| WIRE-FAIL-03 truncation | `test_listener_refuses_unsafe_filenames_and_truncated_streams` | `invalid_multipart` |
| Open questions 1, 2, 5 | answered: `canvas` is a route discriminator added to the parser allowlist; zero references refused; `n` up to policy `max_n` only on `canvas=none` | |

### Checks

| Check | Result |
|---|---|
| `tests/unit/test_reference_generation.py` | 99 passed (`-n 2`, slot limiter) |
| `ruff format --check src tests scripts` | `632 files already formatted` |
| `ruff check src tests scripts` | `All checks passed!` |
| `mypy src` | `Success: no issues found in 229 source files` |
| Broader sweep (24 existing file patterns plus the new file, `-n 2`) | 2964 passed, 97 failed, 2 errors, 31 skipped; every failing id also fails on the pristine base copy except 10 that fail identically when the six files containing them are rerun alone on the base copy (24 failed, 2 errors in both trees, process-spawning tests that need the canonical `.venv` the worktree does not have, plus `test_json_depth` inventory rows that are not mine) |

Pre-existing failures (base copy `7686879`, same ids): `ProjectPathError` without a worktree `.venv`; `unsupported_precision_baseline` for test files outside the conftest allowlist; `'failed' == 'not_run'` in `test_qwen_condition_size`; `test_json_depth::test_closed_capability_inventory` (five non-mine rows); `test_editor_smoke_validation` precision owner.

### Mutants (copied allowlist tree `src tests prompts configs contracts scripts tasks`, focused tests, `-n 2`, slot limiter)

All 11 killed (`.tmp/r3-gen-wire-mutants.txt`): M1 lenient canvas value, M2 size not required, M3 limit off by one, M4 reference order reversed, M5 first image becomes SOURCE, M6 compatibility key ignores references, M7 mask accepted, M8 FLUX backend accepts a second request, M9 Qwen backend passes references reversed, M10 scheduler key shared across requests, M11 edit builder accepts a `canvas` field.

### Evidence hash scopes changed (requalification list)

- **Manifests that gained `reference_generation.py` (8 tuple sites in 6 files, closure rule: manifests equal the AST import closure of their roots):** `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`, `flux2_private_http.IMPLEMENTATION_FILES`, `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence` (implementation tuple), `qwen21_qualification` (`BASE_`, `SERVICE_`, `HTTP_IMPLEMENTATION_FILES`).
- **Code-closure digests that change (source bytes edited inside them):** Qwen-Image-2.1 base, service and HTTP qualification scopes; FLUX private-HTTP, FLUX service-concurrency and editor-concurrency smoke scopes; the Images Edit served-evidence scope; the Gemini reference smoke scope (it imports `image_generation_client`). Every recorded live evidence bound to these scopes needs requalification before it is cited for a build containing this change.
- **Profile-derived digests:** four committed-profile digests changed on purpose (the disabled block, decision 227c); recomputed in `test_auto_reference_off_golden.py`.
- **Unchanged by construction:** `edit_evidence_projection()`, `GenerationClientSettings.deployment()` and the FLUX/Qwen base config digests exclude the new fields (`flux2_smoke._config_sha256`, `qwen21_qualification._base_config_sha256` pop `reference_generation_max_images`), so edit and text-generation evidence bytes do not change; `images_edit_served_evidence` pops the block from a recorded legacy listener snapshot.
- **Not touched:** SDXL-base scopes, FLUX-base native-mask scope.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| FLUX.2 Klein `__call__` image list and height/width | `.venv/Lib/site-packages/diffusers/pipelines/flux2/pipeline_flux2_klein.py:616-637,763-787` | raw | `image: list[PIL.Image] \| PIL.Image \| None` first positional; a non-list is wrapped; each image is area-capped to 1024*1024, floored to a multiple of `vae_scale_factor*2` and cropped; `height = height or image_height` so explicit height/width win; condition latents are prepared for `batch_size * num_images_per_prompt`, so one list is shared by every prompt in the batch | source-verified |
| Qwen-Image-2.1 `__call__` image list and height/width | `.venv/Lib/site-packages/diffusers/pipelines/qwenimage21/pipeline_qwenimage21.py:505-633` | raw | `image` second argument; list normalised to PIL; nested lists raise ValueError ("one flat set ... applies to every prompt in the batch"); height/width derive from the LAST image only when omitted (`image[-1]`), explicit values win; `output_resolution` sizes the condition images | source-verified |
| openai SDK Images Edit multipart shape | `.venv/Lib/site-packages/openai/resources/images.py:1574-1594`, `openai/_utils/_utils.py:51-67` (openai 3.13.0) | raw | a list `image` is sent as repeated `image[]` multipart parts in list order; `extra_body` entries are plain text parts | source-verified |
| Design | `docs/note/N078-generation-pipeline-design.md` (main), `tasks/GEN_PIPELINE_TASK_SPLIT.md` | raw | canvas=none contract, limits, shared-conditioning rule | documented (project) |

### Configuration audit

Tests are in `tests/unit/test_reference_generation.py` unless named otherwise. Literal classes: `configurable`, `protocol-bound`, `artifact-bound`, `safety-bound`, `test-only`, `defect`.

| Value | Config path | Validation | Example / profile | Override or failure test | Class |
|---|---|---|---|---|---|
| Listener switch | `editor.local_services.<name>.reference_generation.enabled` | `ReferenceGenerationListenerSettings`: `StrictBool`, every key required, no extras; `LocalEditorSettings.validate_reference_generation_listener` requires managed WeeLLM FLUX/Qwen listener with Edit, `seed` extension, enabled generation policy, `micro_batch`, Qwen `runtime_default` size policy, worker frame large enough | `dev.yaml` (`flux2-klein`, `qwen-image`, `qwen-image-2048`), `linux-h200.yaml`, `flux2-klein-native-mask`, `qwen-image-2-1`, two `r1-*` examples: block present, disabled | `test_flux_listener_override_and_refusals`, `test_qwen_listener_override_and_refusals`, `test_listener_settings_validation`, `test_committed_profiles_declare_the_capability_off`, `test_profile_without_the_block_still_loads_and_the_block_is_optional_key`, `test_listener_disabled_capability_is_refused_and_edit_is_unchanged` | configurable |
| Listener limit | `...reference_generation.max_reference_images` | `StrictInt`, `1 <= n <= QWEN21_MAX_CONDITION_IMAGES`; FLUX `<= FLUX2_MAX_CONDITION_IMAGES` | `dev.yaml`: 4 (FLUX), 10 (Qwen); `linux-h200.yaml` and examples likewise | override `limit=2` accepted, FLUX 5 and Qwen 11 refused, advertised limit test `test_listener_advertises_the_configured_limit_only_when_enabled` | configurable |
| Backend cap | `Flux2BackendConfig`/`Qwen21BackendConfig.reference_generation_max_images` (derived from the listener, `0` = off) | `0 <= n <= ceiling`, `type is int` | derived | `test_flux_config_ceiling_and_qwen_config_ceiling`, `test_flux_backend_cap_zero_is_disabled`, `test_edit_base_digests_ignore_the_reference_generation_cap` | configurable (derived) |
| Worker frame | existing `worker_max_frame_bytes` (no new key) | must hold Base64 references: `minimum_reference_request_frame_bytes(max_request_body_bytes, max_batch_size)` | `dev.yaml` values unchanged; docstring says to raise it before enabling | frame refusal row in `test_flux_listener_override_and_refusals` (default 128 MiB refused), `test_worker_child_refuses_two_requests_in_one_frame` | configurable |
| Client switch and limits | `generation.reference_generation.{enabled,max_reference_images,max_reference_bytes,max_reference_pixels}` | `ReferenceGenerationClientSettings`: strict types, every key required, `max_reference_bytes <= MAX_REFERENCE_IMAGE_BYTES`, pixels `<= 64Mi`; client refuses when absent or disabled | `dev.yaml`, `linux-h200.yaml`, `qwen-image-2-1.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`: disabled, 10 / 16 MiB / 16 Mpx | `test_client_settings_validation_and_evidence_stability`, `test_client_override_of_the_per_endpoint_limit_and_byte_bound`, `test_unqualified_endpoint_never_advertises_the_capability`, `test_example_profiles_declare_the_client_block` | configurable |
| External-runtime field map | existing `generation.extension_map` (no new key) | missing mapping refuses (`runtime_field_unsupported`) | external SGLang example | `test_external_runtime_without_a_field_mapping_is_refused`, `test_external_runtime_sends_no_private_field_and_is_not_receipt_verified` | configurable |
| Size, steps, guidance, formats, `n` bound, seed, prompt bounds | existing `images_generations` policy / client `generation` policy (no new key) | reused through `normalize_generation`; `size` required on the wire; `seed` needs the `seed` extension field | unchanged | `test_builder_requires_explicit_size_and_never_takes_reference_geometry`, `test_builder_n_within_policy_and_seed_sequence`, `test_builder_allowlist_refusals` | configurable (reused) |
| Deadline, workers, concurrency, dtype, devices, cache/temp/output paths | existing listener keys (`end_to_end_deadline_seconds`, `worker_count`, `max_batch_size`, `dtype`, ...); reference admission = `worker_count` permits | unchanged validators | unchanged | `test_reference_capacity_is_bounded_by_the_worker_count_and_released` | configurable (reused) |
| `QWEN21_MAX_CONDITION_IMAGES = 10` | `reference_generation.py` | ceiling of every Qwen limit | model card (N078) | `test_listener_settings_validation`, Qwen config test | artifact-bound |
| `FLUX2_MAX_CONDITION_IMAGES = 4` | `reference_generation.py` | ceiling of every FLUX limit | N078 (vLLM-Omni Klein) | `test_flux_listener_override_and_refusals` | safety-bound, provisional (PM decision pending above) |
| `CANVAS_FIELD = "canvas"`, `CANVAS_NONE = "none"`, `REFERENCE_GENERATION_CAPABILITY`, `REFERENCE_RUN_KIND`, `REFERENCE_ERROR_CODES`, `_REFERENCE_TEXT_FIELDS`, `_N_TEXT`, upload names `NNN-reference.<ext>`, `_FILENAME_SUFFIX` | `images_edit_endpoint.py`, `reference_generation.py` | wire/schema constants, exact match | n/a | `test_builder_requires_exact_canvas_none`, property tests, `test_client_uploads_real_bytes_in_order_and_binds_the_receipt` | protocol-bound |
| Test sizes, colours, ids, limits in tests | `tests/unit/test_reference_generation.py` | n/a | n/a | n/a | test-only |

No literal is classified `defect`. No value is ignored: every new key is read by the validator, the service-info advertisement, the backend config or the client, and each has a refusal test.

## Handoff

- **Current status:** attempt 1 complete, ready for review (`opus-qa-high` + Gemini). Nothing committed; nothing running.
- **What was already done:** all acceptance criteria implemented and tested (99 new tests, 11/11 mutants killed); ruff and mypy clean; evidence scopes updated; profiles carry disabled blocks; pre-mortem table tracked.
- **What the next agent must do:** review the diff (no README/docs edits yet: docs once at acceptance: README/docs, N078 section references, `implementation-notes.md`, `LESSONS_LEARNED.md`); requalify the evidence scopes listed above before citing live evidence; PM confirms the FLUX ceiling (4); wave 2 (config registry, retrieval, enhancement wiring, acceptance, orchestrator) consumes `ReferenceGenerationClient`; no live GPU or external-runtime qualification was run.
- **What must not be repeated:** do not re-derive the digests (recomputed in `test_auto_reference_off_golden.py`); do not add `reference_generation` to `edit_evidence_projection()`, `deployment()` or the base config digests (breaks edit/text evidence bytes); do not run the full suite in the worktree (the 10 base failures are environmental: no worktree `.venv`).

## Attempt 2 (brief `.tmp/codex-prompts/r3-gen-wire-a2-sonnet.md`; Sonnet 5.5, `sonnet-implementer-high`)

Starts from `731ce07` (a1 plus both reviews). Requirements: R-002, R-003, R-235 (decision 229, user words: "Cứ để tạm 4 nha config dc cho cái này nha"). Nothing committed, nothing running. Docs are not edited (docs once at acceptance). This section supersedes a1's "PM decision pending (FLUX limit)", "FLUX2_MAX_CONDITION_IMAGES" rows and the a1 statements that `flux2_smoke._config_sha256` and `flux2_editor.py` changed.

### Configuration impact (a2)

| Setting | Schema / source | Profiles |
|---|---|---|
| `editor.local_services.<name>.reference_generation.max_reference_images` (1..10, no FLUX source ceiling) | `ReferenceGenerationListenerSettings`; bound only by the wire/Qwen artifact bound `REFERENCE_WIRE_MAX_IMAGES = QWEN21_MAX_CONDITION_IMAGES = 10` | committed: FLUX 4, Qwen 10 (unchanged) |
| `...reference_generation.max_total_pixels` (new, required, 1..`REFERENCE_TOTAL_PIXELS_LIMIT`) | same | committed: FLUX `4 * 4096^2 = 67108864`, Qwen `10 * 4096^2 = 167772160` |
| `generation.reference_generation.max_total_pixels` (new, required) | `ReferenceGenerationClientSettings` | committed: `167772160` (10 x the 16 Mpx per-image bound) |
| Backend-side limits | `ReferenceGenerationLimits(max_images, max_total_pixels)` derived from the listener block, carried on `EditorProcessConfig.reference_generation` and the worker launch, NOT in `Flux2BackendConfig`/`Qwen21BackendConfig` | derived |

The FLUX limit is the configured value, bound into the generation evidence through `service-info` (`reference_generation.max_reference_images/max_total_pixels`) and the client result (`configured_max_reference_images`, `configured_max_total_pixels`). BFL documents four references (N018 line 28, N072 line 14); Diffusers `pipeline_flux2_klein.py:766-782` has no count cap, only the per-image 1024x1024 area cap, so a value above 4 is allowed and is an operator choice that BFL does not document.

### Fix list and class sweeps

| # | Finding | Result | Class and sibling sweep |
|---|---|---|---|
| 1 | Gemini FIND-WIRE-01 (P1) Qwen listener refused by `create_editor_app` | **Not reproduced as a defect**: on `731ce07` the guard variable `flux_backend` already tested `_WEELLM_SERVICE_BACKENDS = {FLUX2, QWEN21}`; the name misled. New test `test_qwen_listener_starts_and_serves_canvas_none` (real `create_editor_app`, Qwen service double, `canvas=none` served, over-limit refused, service-info limit) passed before and after. Fixed the class (parallel backend-set definitions): `config.WEELLM_EDITOR_BACKENDS` is the single definition; `editor_service._WEELLM_SETTINGS_BACKENDS` is that object and `_WEELLM_SERVICE_BACKENDS` is derived through `_SETTINGS_BACKENDS`; the variable is `weellm_backend`; `config.py` inline `{"flux2_klein_native_mask", "qwen_image_2_1"}` (offload check) now uses the constant. Test `test_weellm_listener_backend_sets_are_one_shared_definition` | Swept `editor_service`, `config`, `managed_service_server` (single-backend branch, fine), `images_edit_qualification:312` (settings->backend map, fine). `editor_process.py:1101` keeps its own `{QWEN21_BACKEND_ID, FLUX2_BACKEND_ID}` (lower layer, cannot import `editor_service`; equal membership, P3 residual). |
| 2 | Claude F1 (P1) `reference_generation` key refused by the closed `_INFO_OPTIONAL_KEYS` | Typed projections `_project_reference_generation` (exact keys, fixed capability/path/declared-extension values, strict int bounds, mode set) and `_project_global_edit` (`None` or a validated `EditorCapabilities` document); both keys added to the optional set. Tests: `test_service_info_projection_types_both_listeners_keys` (real FLUX and Qwen listener documents accepted), `test_service_info_projection_refuses_malformed_reference_generation_and_global_edit` (17 malformed blocks plus 4 global_edit cases refused) | The sibling `global_edit` key is **pre-existing**: base `create_editor_app` already emits it for a FLUX listener with a global policy, and the base closed set refused it. Consumers swept: `project_service_info` is the only closed (exact-key) reader; `flux2_private_http`, `qwen21_qualification` use `.get` on named keys; `served_report_views` re-types only the keys it lists. |
| 3 | Claude F2 (P2) evidence scopes | `flux2_editor.py` and `flux2_smoke.py` are byte-identical to base (`git diff 7686879` empty). The FLUX limit moved out of `Flux2BackendConfig` into `ReferenceGenerationLimits` on `Flux2ImageBackend` (kw-only field, not in `asdict(config)`), with the same mechanism for Qwen (`Qwen21BackendConfig` field also removed, so its dataclass field list equals base). `qwen21_qualification._base_config_sha256` pops the new `EditorProcessConfig.reference_generation` key with a strict `pop` (FIND-WIRE-03 class: both pops are now strict, no `pop(..., None)`). Complete digest lists below | Swept every `implementation_*`, `*_IMPLEMENTATION_FILES`, hand-listed `_implementation_sha256`, `_files_sha256` and profile-derived digest (probe `.tmp/gen-wire-a2/digest_probe.py`, base vs worktree). |
| 4 | Decision 229 / R-235 FLUX limit configurable | `FLUX2_MAX_CONDITION_IMAGES` removed (source and tests). Listener, client and backend limits are validated settings; values above 4 are accepted up to the wire bound 10; evidence reports configured values. Tests: `test_flux_limit_is_configured_not_a_source_constant` (6 refs run in one call; limit 4 refuses 6), `test_flux_listener_override_and_refusals` (6 accepted, 11/0/over-budget refused), `test_limits_object_refuses_values_outside_the_protocol_bounds`, `test_limits_launch_wire_is_an_exact_allowlist`, `test_launch_wire_carries_the_limits_to_the_worker_exactly` | Swept all former uses of the constant and of `reference_generation_max_images` (src, tests, scripts, configs: none left). |
| 5a | F3 mutant M2 (listener evidence without `seed`) | `test_qualified_listener_refuses_a_field_its_evidence_does_not_cover` (three omitted fields; positive control served) | Gate is the route's `supported_fields` check; killed by mutant M11. |
| 5b | F4 total reference-pixel budget | `max_total_pixels` enforced at four layers: builder, service `reference_generate`, both backends (`ReferenceGenerationLimits.require`) and the client; tests `test_builder_enforces_the_total_pixel_budget_and_counts_every_reference`, `test_total_pixel_budget_is_enforced_by_both_backends_before_any_work`, `test_service_refuses_mismatched_bytes_disabled_and_over_limit`, `test_client_total_pixel_budget_is_configured_and_enforced_before_upload` | exact budget accepted, one pixel less refused. |
| 5c | F5 `32_768` audit row; `IMAGES_EDIT_PATH`, `CANVAS_NONE` | `REFERENCE_MAX_SIDE` documented protocol-bound with its descriptor source, `test_reference_literals_are_classified_named_constants`; `reference_generation_advertisement` uses `IMAGES_EDIT_PATH`; the route uses `CANVAS_NONE` | |
| 5d | FIND-WIRE-03 `payload.pop` | strict pops (see row 3) | |

Removed as dead code with no test possible: the Qwen-specific `count > QWEN21_MAX_CONDITION_IMAGES` guards in `qwen21_editor.validate_reference_generation` and `LocalEditorSettings.validate_reference_generation_listener` (`REFERENCE_WIRE_MAX_IMAGES` is that constant and already bounds every settings and limits object). `test_wire_bound_is_the_qwen_artifact_ceiling` pins the identity.

### Evidence digests, complete before/after (base `7686879` vs worktree; probe output `.tmp/gen-wire-a2/digests-{base,after}.json`)

Unchanged (bytes equal): `flux2_smoke._implementation_sha256` (FLUX native-mask Edit evidence, `e38ce35e968fb1f8`), `editor_smoke._implementation_sha256` (SDXL base, `657ee40889b86385`); `edit_evidence_projection()` for every local service of `dev.yaml` and `linux-h200.yaml` (flux2-klein `bf215c6c32e0453a`/`ebff096738e5c9cd`, qwen-image `63d2096454e3434c`, qwen-image-2048 `396afc2bc1521176`, sdxl `15af79f1adccb629`/`2037bad0bbd29e47`); `images_generations.policy_digest()` for the same services; `generation_listener_digest()` and `global_edit_listener_projection()` of every FLUX/Qwen service; `GenerationClientSettings.deployment()` (`c3e13047a46a69fd`, `f81ac3dcb0244ec7`) and `request.policy_digest()`; dataclass field lists of `Flux2BackendConfig`, `Qwen21BackendConfig`, `SdxlBackendConfig` (the Edit config digests hash `asdict` of these, so those bytes equal base); `EditorProcessConfig` gained only `reference_generation`, popped from the Qwen Edit digest.

Changed (code-closure, first 16 hex, base -> after). All of them contain `editor_service.py`, `editor_process.py`, `editor_worker.py`, `images_edit_endpoint.py`, `image_generation*.py`, `config.py` or the new `reference_generation.py`, which this feature must edit:

| Digest | Base | After |
|---|---|---|
| `image_generation.implementation_digest` (Qwen and FLUX text-generation evidence) | `dfd1d092ea087e5d` | `6ab487b762be3803` |
| `images_edit_qualification.implementation_sha256` (micro-batch served Images Edit evidence; capacity-one lists extend it) | `ddaf8d96930ec0dc` | `c62e05c4579b68fc` |
| `qwen21_qualification` BASE / SERVICE / HTTP | `03c12dba3ea0a879` / `bbd0afba0cb4ab66` / `6818aa9f101c0163` | `abdf711ee89fd06b` / `5dd825bd186d2d40` / `8ea474790b121127` |
| `flux2_private_http.implementation_sha256` | `96dedf1b8da5f6c0` | `9d42effe79ad29c9` |
| `flux2_service_concurrency_smoke._service_implementation_sha256` | `69cc10cb780080e9` | `cfdd137d27424401` |
| `editor_concurrency_smoke._service_implementation_sha256` | `cc4bc5e109e10783` | `f21c50cdc14373b5` |
| `gemini_reference_smoke._implementation_hash` | `d682b41d3d57fe03` | `3e19d201eab015a5` |
| `gemini_smoke._implementation_sha256` (lists `config.py`) | `fb5f334c90a38b58` | `064415d03a915016` |
| `embedding_live_smoke._implementation_sha256` (lists `config.py`) | `38054611d9b183ea` | `ff4986f3c71b9f40` |
| `reviewed_placement.placement_implementation_sha256`, `wp8_evaluation.implementation_closure` (whole package, any source edit) | `45f656755dfd5e86`, `1aa4707ad649e520` | `01cf20f40ed3d093`, `daabdaf7066b31a6` |

Per-file bytes changed vs base inside those lists: `config.py`, `editor_concurrency_smoke.py`, `editor_process.py`, `editor_service.py`, `editor_worker.py`, `flux2_image_backend.py`, `flux2_private_http.py`, `flux2_service_concurrency_smoke.py`, `gemini_reference_smoke.py`, `image_generation.py`, `image_generation_client.py`, `images_edit_endpoint.py`, `images_edit_qualification.py`, `images_edit_served_evidence.py`, `managed_service_server.py`, `qwen21_editor.py`, `qwen21_qualification.py`, new `reference_generation.py`. The profile pins in `test_auto_reference_off_golden.py` changed again for the four profiles that carry the blocks (only `max_total_pixels` was added): dev `a62b09ff..` -> `1fec157d1a10fe8b..`, linux-h200 `9274a38a..` -> `2146b41b29e7541c..`, r1-c06 `e35de330..` -> `f96a890a2b8ff14b..`, r1-private `82dc8317..` -> `effffec28b8b90cb..`.

**Requalification list (compared with a1):** the FLUX native-mask Edit evidence (`flux2_smoke` scope) and SDXL base evidence are no longer touched (a1 changed the FLUX base config digest and `flux2_editor.py`; a2 does not). Still invalidated: Qwen Edit base/service/HTTP, Images Edit served evidence, FLUX private HTTP and service-concurrency, editor-concurrency, text-generation evidence for both backends, Gemini smoke and Gemini reference smoke, embedding live smoke (the last three hash `config.py`, so any new configuration key invalidates them; this is inherited from the listener setting living in `config.py`), and the whole-package placement/WP8 digests. No new live evidence was run.

### Research evidence (a2)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| FLUX.2 Klein reference count cap | `.venv/Lib/site-packages/diffusers/pipelines/flux2/pipeline_flux2_klein.py:762-787` | raw | loop over every image, per-image 1024x1024 area cap and multiple-of crop, no count check | source-verified |
| BFL documented count | `docs/note/N018-editor-reference-limits-and-evidence.md:28`, `docs/note/N072-flux2-editing-variant-h200.md:14` (main checkout; N072 is not in this worktree snapshot) | grep of the cited line | BFL Klein guide: up to four reference images; unsettled whether an edit source consumes one | documented (vendor, via project notes) |
| Qwen-Image-2.1 ten inputs | a1 table (model card N078) | summary | ten input images, no SOURCE on `canvas=none` | documented |

### Configuration audit (a2 rows; a1 rows for unchanged values stand)

Tests in `tests/unit/test_reference_generation.py` unless named.

| Value | Config path | Validation | Example / profile | Override or failure test | Class |
|---|---|---|---|---|---|
| FLUX/Qwen reference count | `editor.local_services.<n>.reference_generation.max_reference_images` | `StrictInt` 1..10 (`REFERENCE_WIRE_MAX_IMAGES`), no FLUX ceiling | dev/h200/examples: FLUX 4, Qwen 10 | `test_flux_listener_override_and_refusals` (6 accepted, 11 refused), `test_listener_settings_validation`, `test_flux_limit_is_configured_not_a_source_constant`, `test_committed_profiles_declare_the_capability_off` | configurable |
| Listener total reference pixels | `...reference_generation.max_total_pixels` | `StrictInt` 1..`REFERENCE_TOTAL_PIXELS_LIMIT` | FLUX 67108864, Qwen 167772160 | `test_listener_settings_validation` (0, over-limit, float, bool), `test_flux_listener_override_and_refusals` (0, over-limit, 6 x 4096^2 accepted), `test_total_pixel_budget_is_enforced_by_both_backends_before_any_work`, `test_service_refuses_mismatched_bytes_disabled_and_over_limit` | configurable |
| Client total reference pixels | `generation.reference_generation.max_total_pixels` | `StrictInt` 1..`REFERENCE_TOTAL_PIXELS_LIMIT`, required | dev/h200/qwen/sglang examples: 167772160 | `test_client_settings_validation_and_evidence_stability`, `test_client_total_pixel_budget_is_configured_and_enforced_before_upload` | configurable |
| Backend limits object | `EditorProcessConfig.reference_generation` -> launch key `reference_generation` | `ReferenceGenerationLimits.__post_init__` (`type is int`, bounds), exact-key `from_wire`, `EditorProcessConfig` requires the type and `None` for SDXL | derived from the listener block | `test_limits_object_refuses_values_outside_the_protocol_bounds`, `test_limits_launch_wire_is_an_exact_allowlist`, `test_launch_wire_carries_the_limits_to_the_worker_exactly` (absent / exact / four tampered forms), `test_process_config_refuses_foreign_limits_and_an_sdxl_listener` | configurable (derived) |
| Evidence binding of the configured values | `service-info.reference_generation.{max_reference_images,max_total_pixels}`; client result `configured_max_*` | typed projection, fixed capability/path/extension | n/a | `test_service_info_projection_*`, `test_client_total_pixel_budget_is_configured_and_enforced_before_upload` | configurable |
| `REFERENCE_WIRE_MAX_IMAGES = QWEN21_MAX_CONDITION_IMAGES = 10` | `reference_generation.py` | bounds every settings and limits object | Qwen model card | `test_wire_bound_is_the_qwen_artifact_ceiling` | artifact-bound |
| `REFERENCE_MAX_SIDE = 32_768` | `reference_generation.py` | `ReferenceBinding` side bound, matches the descriptor | n/a | `test_reference_literals_are_classified_named_constants` | protocol-bound |
| `REFERENCE_IMAGE_PIXELS_LIMIT = 67_108_864`, `REFERENCE_TOTAL_PIXELS_LIMIT` | `reference_generation.py` | parser bounds above every configured pixel value | n/a | same test, settings tests | protocol-bound |
| `IMAGES_EDIT_PATH`, `CANVAS_NONE`, `CANVAS_FIELD` in advertisement, route, projection | `images_edit_endpoint.py`, `reference_generation.py` | exact match | n/a | service-info tests, `test_listener_refuses_before_any_pipeline_work` | protocol-bound |
| `FLUX2_MAX_CONDITION_IMAGES` | removed | | | grep: no occurrence in src, tests, scripts, configs | (removed; was a1 safety-bound, provisional) |

No literal is `defect`; no value is ignored.

### Checks (a2)

| Check | Result |
|---|---|
| Delta run (one invocation, slot limiter, `-n 2`): `test_reference_generation`, `test_auto_reference_off_golden`, `test_evidence_hash_scopes`, `test_image_generation_followup`, `test_image_generation`, `test_json_depth`, `test_image_generation_fix_round`, `test_images_edit_qualification`, `test_qwen21_qualification` | `1 failed, 921 passed`; the failure is `test_json_depth::test_closed_capability_inventory` (fails on base too: five manifest rows unrelated to this task) |
| Earlier delta run: `test_editor_worker`, `test_editor_process`, `test_image_generation_fix_round`, `test_editor_safetensors`, `test_r3a1_prompt_settings` | 20 failed, 294 passed; all 20 are environmental and fail on base: 15 `ProjectPathError` (no worktree `.venv`) and 3 `unsupported_precision_baseline` in `test_editor_process`/`test_r3a1_prompt_settings`, plus 2 `worker_generation_failure` cases that were mine, fixed and passing |
| `ruff format --check` / `ruff check` (24 changed `.py` files incl. tests, run after the last source edit) | `24 files already formatted` / `All checks passed!` |
| `mypy src` | `Success: no issues found in 229 source files` |

### Mutants (copied allowlist tree `.tmp/gen-wire-a2/mut`, focused tests, `-n 2`, slot limiter, `.tmp/gen-wire-a2/mutate.py`)

| Mutant (changed line) | Focused tests | Result |
|---|---|---|
| M1 listener backend set drops Qwen | `shared_definition or qwen_listener` | KILLED |
| M2 total budget `>=` instead of `>` | `total_pixel or pixel_budget or service_refuses` | KILLED |
| M3 service-info optional keys drop `reference_generation` | `service_info` | KILLED |
| M4 Edit digest keeps the `reference_generation` process key | `edit_base_digests` | KILLED |
| M5 service checks the count only (no pixel budget) | `service_refuses` | KILLED |
| M6 parent omits the limits from the worker launch | `launch_wire` | KILLED |
| M7 worker ignores the launch limits | `launch_wire` | KILLED |
| M8 FLUX backend skips `limits.require` | `flux_limit or total_pixel or flux_backend` | KILLED |
| M9 listener `max_total_pixels` upper bound removed | `listener_settings_validation or flux_listener_override` | KILLED |
| M10 projection accepts a count above the wire bound | `service_info` | KILLED |
| M11 route ignores the evidence `supported_fields` | `evidence_does_not_cover` | KILLED |
| M12 route compares canvas loosely (`not value`) | `listener_refuses_before_any_pipeline_work` | SURVIVED, **equivalent**: `build_reference_generation_request` (`reference_generation.py:283`) applies the identical predicate `fields.get(CANVAS_FIELD) != CANVAS_NONE` and raises the same `canvas_unsupported` (400), so the route check is defence in depth and the observable response is identical for `None`, `source` and empty canvas (all three are parametrized cases). Not strengthened. |

Not run (equivalent, defence in depth): a route-level pixel-budget mutant, because the service-level `ReferenceGenerationLimits.require` gives the same observable 400.

### not_run

Live GPU/FLUX/Qwen/external-endpoint qualification and any requalification of the invalidated scopes; the full suite (CI is canonical); docs/README/notes/`implementation-notes.md`/`LESSONS_LEARNED.md` (docs once at acceptance); a Hypothesis `explore` profile run.

## Handoff (attempt 2)

- **Current status:** attempt 2 complete, ready for the delta re-review (the a1 findings fixed, no regression in the changed lines). Nothing committed, nothing running.
- **What was already done:** items 1-5 of the fix list with tracked tests, class sweeps and the complete digest list above; FLUX limit is a validated setting (decision 229); `flux2_editor.py` and `flux2_smoke.py` are back at base.
- **What the next agent must do:** review the delta against `731ce07`; at acceptance update README/docs/N078/`implementation-notes.md`/`LESSONS_LEARNED.md` (state that BFL documents four and values above four are an operator choice); requalify the invalidated scopes before citing live evidence; PM confirms the committed total-pixel values (FLUX 4 x 4096^2, Qwen and client 10 x 4096^2/16 Mpx).
- **What must not be repeated:** do not put the FLUX or Qwen limit back into a backend config dataclass; do not add `reference_generation` to `edit_evidence_projection()`, `deployment()` or the base config digests; do not use a non-strict `pop` in a digest; do not run the full suite in the worktree.
