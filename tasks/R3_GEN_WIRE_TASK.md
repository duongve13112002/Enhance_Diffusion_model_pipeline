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
