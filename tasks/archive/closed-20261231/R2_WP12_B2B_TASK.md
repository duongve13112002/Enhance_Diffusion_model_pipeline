> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP12-B2b: compact FLUX reference prompt, reference pixel cap and a capacity-one Qwen 2048 route

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP12-B2b. It implements user decisions 54, 55 and 56 on top of WP12-B2, sets the `r1-private` FLUX window from measured gaps, and closes QA findings P3-2, P3-5 and P3-6 of [WP12-B2](R2_WP12_B2_LIVE_REQUAL_TASK.md).
- **Responsible role:** AI Engineer and Developer (delegated implementer and live runner).
- **Task difficulty and assigned model:** hard. Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`.
- **Reasoning effort and reason:** xhigh. The task changes the evidence-hashed served driver, the Images Edit evidence schema, `config.py` and the correction pipeline. A mistake can silently stale or weaken already-qualified routes.
- **Preloaded skills:** `gpu-live-run`, `config-audit`, `handoff-report`.
- **Objective:**
  - **Decision 54.**
    - Compact the FLUX reference instruction so that three ordered references fit the pinned 512-token FLUX.2 Klein text-encoder limit.
    - Never truncate. The worst case either fits or fails closed with `prompt_too_long`.
  - **Decision 55.**
    - Add a validated per-reference pixel cap: it keeps the aspect ratio, respects the size multiple and never upscales.
    - Provenance records the original size, the sent size and the sent SHA-256.
    - Qwen-Image-2.1 refuses the cap at load.
  - **Decision 56.**
    - Add a separate Qwen-Image-2.1 2048x2048 listener and Images Edit route with capacity one.
    - A concurrent second request gets a real HTTP 429 `overloaded`.
    - The route is outside the correction ordered routes; WP8 keeps 1536x1024.
  - **Evidence.** Re-run exactly the evidence these changes stale, and persist every quoted measurement.
- **Current status:** see the completion report below.
- **What was already done:**
  - WP12-B2 qualified FLUX dev and Qwen dev (base, service, private HTTP and served), and bound the r1-private FLUX base and service reports.
  - WP12-B2 found that the V06 instruction counts 482, 552 and 622 tokens for one, two and three references on the r1-private route. The three-reference HTTP run failed with `prompt_too_long`.
  - WP12-B2 also measured a single-request Qwen 2048x2048 base run (unbound): about 579.5 s of inference.
- **Scope and affected files:**
  - New modules:
    - `src/image_correction/flux_reference_prompt.py` (decision 54);
    - `src/image_correction/reference_downscale.py` (decision 55);
    - `src/image_correction/qwen21_capacity_one.py` (the decision 56 listener binding);
    - `src/image_correction/images_edit_capacity_one_qualification.py` (the decision 56 served driver).
  - Changed modules:
    - `config.py`, `openai_images_editor.py`, `external_openai_services.py`;
    - `correction_pipeline.py`, `correction_composition.py`, `openai_images_correction_route.py`, `candidate_coordinator.py`;
    - `images_edit_qualification.py`, `flux2_private_http.py`, `managed_service_server.py`, `cli.py`.
  - Not edited, because these files are hashed by base or service evidence that stays valid:
    - `edit_compiler.py`, `editor_contracts.py`, `local_editor.py`;
    - `flux2_editor.py`, `flux2_smoke.py`, `flux2_service_concurrency_smoke.py`;
    - `editor_service.py`, `images_edit_endpoint.py`;
    - `qwen21_qualification.py`, `qwen21_editor.py`;
    - `editor_process.py`, `editor_worker.py`, `concurrency.py`.
  - Tests: new and existing unit tests under `tests/unit/`.
  - Profiles:
    - tracked: `configs/dev.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, and the two `configs/external-vllm-omni-flux2-klein*.example.yaml` examples;
    - ignored: the four locals rebound in B2.
  - Evidence: the ignored `runs/r2-wp12b2b/`.
  - Documentation: `docs/editors.md`, `configs/README.md`, `implementation-notes.md`, `tasks/STATUS.md` and this record.
- **Expected output:**
  - Code and tests.
  - Passing `gpu_live` reports, bound and recomputable.
  - Token counts before and after, persisted.
  - A 1 MP versus 512x512 reference comparison, the Qwen 2048 results, and the r1-private window with its measured gaps.
  - This record, a STATUS entry and a handoff.
- **Acceptance criteria:**
  - The compact projection fits three references under the pinned tokenizer. The worst case fails closed with `prompt_too_long`. V06 and the SDXL projection bytes are unchanged.
  - The reference cap has an override test, a validation-failure test (including the Qwen-Image-2.1 refusal and the no-op refusal) and a provenance test.
  - The capacity-one route returns a real 429 `overloaded` to a concurrent second request, live and in a CPU test.
  - The CPU suite passes with coverage of at least 86.77 %.
  - `ruff check`, `ruff format --check` (src, tests, scripts), `flake8` (src, tests) and bare `mypy` are clean.
  - `git diff --check` is clean, and every changed file uses LF.
  - Every profile loads, every bound digest recomputes, and the hash-scope snapshot is unchanged between the first live run and the end.
  - The GPU is at baseline, and no process is left running.
- **Constraints and security cautions:**
  - Environment:
    - Use `.venv\Scripts\python.exe` only.
    - `TEMP` and `TMP` are under `.tmp/wp12b2b/os-temp`.
    - `CUDA_VISIBLE_DEVICES` is never exported.
    - PowerShell only.
    - No heredoc, here-string or `sed -i`.
  - Live runs:
    - One heavy model at a time.
    - Record `nvidia-smi` before each heavy step.
    - If another project holds VRAM, run a bounded wait, then report `BLOCKED`. Never stop another project's process (decision 44).
    - No pytest while a live run holds the GPU.
    - Mutants run only on an isolated copy under `.tmp/`.
  - Security and delivery:
    - `.secrets/` is never read.
    - No cloud or paid call.
    - No commit.
    - The VLM is not re-run; its manifest `af347642…` hashes `config.py` and is listed as stale.
- **What must not be repeated:**
  - Retrying the V06 three-reference HTTP run (it fails deterministically at 622 tokens).
  - Re-binding stale reports.
  - Writing evidence by hand.
  - Claiming an edit is correct from an HTTP 200.

### Design decisions (implementer, pending PM review)

- **Decision 54: a route-specific projection.** The compact text is a new, separate projection named `flux_reference_compact_v1`, compiled by `flux_reference_prompt.compile_flux_reference_instruction`. The shared V06 compiler (`edit_compiler.py`) is not edited, so the bytes of every other route are unchanged.
  - **What the text keeps:** everything that is required and ordered — required outcomes, changes, protected items, the ordered references with their allowed and forbidden cues, the viewpoint and no-copy rules, and the output line.
  - **What the text drops:** the opaque identifiers and repeated boilerplate.
  - **Where it applies:** it is valid only for `flux2-klein-4b` and `flux2-klein-9b` bindings with `max_reference_images >= 1`, and those bindings must use it. A FLUX runtime would otherwise silently truncate a long V06 reference prompt; the pinned diffusers pipeline truncates to `max_sequence_length`.
  - **Where the limit is enforced:**
    - The managed listener still counts tokens with the pinned tokenizer and refuses `prompt_too_long`; nothing truncates.
    - The private HTTP reference case sends the compact text as `transport_prompt`. Its report schema moves to `0.3` and records the projection, the prompt SHA-256 and its character count. The token counts are persisted separately by the measurement script (`runs/r2-wp12b2b/flux-reference-prompt-tokens.json`).
    - The served capability evidence records which projection its reference edit exercised.
- **Decision 55: correction-side placement.** The cap applies in the correction pipeline, after the deferred preflight and before any transport.
  - **Why:**
    - The same bytes reach a managed or a remote Images Edit provider, so the cap works for any provider.
    - The sent image is what the provenance check compares.
    - ~~The pinned FLUX pipeline already downscales references above 1,048,576 pixels, so at that cap the model's tensors are unchanged.~~ **Corrected by the live phase:** that pipeline resize is a no-op for the managed adapter's list of references (`VaeImageProcessor.resize` returns a list unchanged, the same no-op N032 found for the source). So on the managed route the cap is what bounds the reference geometry: at 1,048,576 it sends 1248x832 instead of 1536x1024. The source comment in `config.py` and the r1-private example were corrected before any HTTP report was produced (Completion report, "Blocked").
  - **Resize:** `reference_downscale.planned_reference_size` computes `floor(side * sqrt(cap / pixels) / m) * m` and never upscales. The resize is LANCZOS, the filter of the pinned pipeline's own reference-resize branch.
  - **Refusals:**
    - A side that would round to zero is refused.
    - A reference that already fits is sent unchanged.
    - The client refuses any reference above the cap (`openai_images_reference_too_large`).
  - **Provenance:** the result and the candidate summary record, per reference, the original image ID, SHA-256 and size, and the sent image ID, SHA-256, size and bytes.
- **Decision 55: which profiles carry the cap.**
  - The r1-private example and the two vLLM-Omni FLUX examples use 1,048,576.
  - `configs/dev.yaml` has no FLUX reference route (its FLUX route has zero references), so a cap there would be a refused no-op. This is a PM decision pending review.
- **Decision 56: a capacity-one listener mode.**
  - **Listener setting:** `LocalEditorSettings.concurrency_mode: micro_batch | capacity_one` is an optional key; its absence means `micro_batch`.
  - **What `capacity_one` requires:**
    - a managed-local Qwen-Image-2.1 listener on one CUDA GPU;
    - batch, concurrency and queue depth of 1, and a 0 ms window;
    - references disabled, and an enabled Images Edit endpoint.
  - **How it runs:** the listener binds only its base report. `qwen21_capacity_one.py` mints `EditorCapabilities` with `CAPACITY_ONE` and builds the service directly. The service-concurrency factory refuses capacity one, and no concurrency evidence exists for it.
  - **Evidence:**
    - The served evidence moves to `openai_images_edit_probe_v4`, which adds `capacity_rejection_observed` and `reference_prompt_projection`.
    - `CAPACITY_ONE` evidence requires exactly one observed request and an observed rejection.
    - A client binding may set `max_concurrent_requests: 1` only against `CAPACITY_ONE` evidence.
    - Ordered correction routes refuse a capacity-one binding at load.
  - **Driver:** `images_edit_capacity_one_qualification.py` is outside the micro-batch driver's hash scope and reuses its refactored runner. It runs refusals and one edit. It polls `active_endpoint_requests` until the edit holds the only admission, waits one poll interval, then sends a second request and expects 429 `overloaded`.
  - **Uvicorn slots:** uvicorn counts the arriving connection against `limit_concurrency`, so a limit of `n` serves `n - 1` connections. A capacity-one listener therefore uses `max_concurrent_requests + 2` (`CAPACITY_ONE_LISTENER_RESERVED_SLOTS`): the held edit plus one more connection, the status read or the refused request. A micro-batch listener keeps `+ 1`. A status read that fails while the edit is held ends the run as a qualification error.
- **The r1-private window.**
  - It is set to 100 ms from the B2 dev FLUX gaps (31, 16 and 15 ms, Windows tick 15.625 ms).
  - It is then confirmed by the gaps the r1-private served run records. The service report is re-run because the window is hashed into it (QA P3-5).
- **QA P3-6.** A test injects a wrong served backend into the refactored runner and asserts the `served backend differs` failure. It kills the `served_backend_id_unchecked` mutant.

### Configuration impact

- **Prompt projection (protocol-bound values, configurable choice):**
  - The field is `editor.openai_images_routes.<id>.prompt_projection` (`OpenAIImagesEditorSettings`), which gains the value `flux_reference_compact_v1`.
  - Validation: the compact projection is valid if and only if the variant is `flux2-klein-4b` or `flux2-klein-9b` and `max_reference_images >= 1`. The SDXL rule is unchanged.
  - Profiles: the r1-private example `flux2-klein-images-edit` route, and the two vLLM-Omni FLUX examples.
  - Override and failure tests are required.
- **Reference pixel cap (configurable):**
  - The field is `editor.openai_images_routes.<id>.reference_max_pixels`, an optional key whose absence means null.
  - Validation:
    - It must be explicitly declared (a value or null) for a FLUX variant with references.
    - When set, it lies in `[source_size_multiple**2, 1,048,576]`. The upper bound is artifact-bound: the reference area the pinned pipeline targets (its own resize does not run for the managed adapter's list input, see the correction above).
    - It is refused for `qwen-image-2.1`, whose pipeline resizes references to the output area.
    - It is refused for `sdxl-inpaint-0.1` and `operator-declared`, and as a no-op when `max_reference_images` is 0.
  - Profiles:
    - r1-private and the vLLM-Omni FLUX examples use 1,048,576.
    - The 262,144 run uses an ignored `configs/evaluation/*.local.yaml` copy and is not bound.
  - Tests: override, validation-failure and provenance tests are required.
- **Capacity-one listener (configurable):**
  - `editor.local_services.<id>.concurrency_mode` (`LocalEditorSettings`) is an optional key; its absence means `micro_batch`.
  - `max_queue_depth`, `max_batch_size` and `max_concurrent_requests` now accept 1. A validator keeps them at 2 or more unless `capacity_one`.
  - Profile: `configs/dev.yaml` adds `editor.local_services.qwen-image-2048`:
    - port 8103;
    - `source_max_side` 2048 and `source_max_pixels` 4,194,304;
    - `request_deadline_seconds` set from the measured single request, with a margin, within decision 53's 15-minute bound;
    - startup 180 s;
    - every other value copied from `qwen-image`.
  - Tests: override and failure tests are required.
- **Capacity-one route (configurable):**
  - `configs/dev.yaml` adds `editor.openai_images_routes.qwen-image-2048-images-edit` with:
    - `max_concurrent_requests: 1`;
    - `request_timeout_seconds` equal to the listener deadline plus startup;
    - `production_qualification: live_endpoint`.
  - It also adds an `editor.services` entry, `evaluation_only: false`, and keeps the route out of `correction.candidate_policy.ordered_service_ids`.
  - Failure tests are required: concurrency 1 against a micro-batch listener, a capacity-one route in ordered routes, and v4 evidence mismatches.
- **r1-private window (configurable):** the FLUX listener's `batch_window_milliseconds` in `configs/r1-private-flux-evaluation.example.yaml` goes from 500 to 100 ms. The existing window validator and override test cover it.
- **Evidence schemas (protocol-bound):**
  - `openai_images_edit_probe_v4`;
  - FLUX HTTP report `0.3`;
  - the new capacity-one served report `images_edit_capacity_one_qualification_v1`;
  - the served report `images_edit_served_qualification_v3`, which adds per-case worker timings and GPU peaks (P3-2).
- **Evidence bindings (artifact-bound):**
  - Every FLUX and Qwen private HTTP binding and every served route binding in `configs/dev.yaml`, the three FLUX examples and the four locals.
  - The new r1-private served route.
  - The Qwen 2048 base report and served route.
  - Failure tests: the existing mismatched-digest tests.
- **Driver inputs:** command arguments only. Every timeout comes from the listener and binding settings.
- **Not affected:**
  - model identity, device, dtype, steps, guidance, seeds and lifecycle settings;
  - the FLUX and Qwen base and service configuration dataclasses, so the r1-private base report `f682397f…` stays valid;
  - `EditorServiceConfig`, so the service configuration digests stay valid.

## Completion report (2026-09-27)

Host: Windows 11, RTX 5070 Laptop GPU with 8,151 MiB, driver 616.92, `.venv` Python 3.12.10. WeeLLM runtime `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`; SDXL runtime revision `diffusers:e0118ade2f60234c41bacf40330a7e2f61108849`.

- Every live step ran through `.tmp/wp12b2b/run_step.ps1`, which logs `nvidia-smi` and the compute-process list before and after to `runs/r2-wp12b2b/logs/<step>.log`. Every step started and ended at 0 MiB with no compute process. No other project held the GPU, so no wait was needed.
- All evidence is under the ignored `runs/r2-wp12b2b/`.
- **Hash-scope snapshot.** The first snapshot (`.tmp/wp12b2b/source-before-live.json`) was taken before the first live run. The only file that changed after it is `config.py`, and only a comment: the false claim that the pipeline caps references at 1 MP was corrected ("Blocked", below). That happened before any report that hashes `config.py` was produced; the scopes of the reports produced before it (FLUX service, Qwen base, capacity-one served) do not contain it. The snapshot was re-saved as `.tmp/wp12b2b/source-before-http.json`, and `source_snapshot.py check` against it gives `changed []` at the end.

### Evidence and digests

| Evidence | Report | SHA-256 | Bound in | Key figures |
|---|---|---|---|---|
| FLUX reference prompt tokens (decision 54) | `flux-reference-prompt-tokens.json` | `7042406a267c0b1bb8e58c38b495c5deed08ea4d1dcee1a1a9c1f6d4ae2e719f` | not bound (a measurement) | pinned tokenizer and chat template; V06 482/552/622 and compact 201/239/277 tokens for 1/2/3 references; limit 512 |
| FLUX service, reference route (100 ms window, QA P3-5) | `flux-service-reference/flux2-service-concurrency.json` | `5e566fbfd6770b8c3b030822f70f844c4a285bafe75e40bcac1a2a51a7338735` | `r1-private-flux-evaluation.example.yaml` (replaces `694019e1…`) | one coalesced two-request batch; startup 42.5 s, inference 97.9 s |
| FLUX private HTTP, dev | `flux-http-dev/flux2-http-qualification.json` | `8479046b821d2a4f4e39dad2336a3d53a574a727f642f5f746d9e692fa3fc83f` | dev, 4 locals (replaces `758e30c6…`) | schema 0.3; one two-caller batch 135.0 s; wrong capability rejected; 6,110 MiB; process-tree RSS 3,280,711,680 B |
| FLUX private HTTP, native-mask example | `flux-http-eval/flux2-http-qualification.json` | `265fb2349bef1c41d5883a27ef1feb8fe8c81e70ca87b752c69abe1482674afa` | `flux2-klein-native-mask.example.yaml` (replaces `1e65f37e…`) | batch 135.9 s; 6,110 MiB |
| FLUX private HTTP, C06 example | `flux-http-c06/flux2-http-qualification.json` | `fedeeeb266f3410cee9c8c47ac8d5016c5fe551d956b45bb8284d8e2fe8e10fa` | `r1-c06-three-route-evaluation.example.yaml` (replaces `63280745…`) | batch 134.4 s; 6,110 MiB |
| Qwen private HTTP, dev | `qwen-http-dev/qwen21-http-qualification.json` | `d5ae0abb7d2c50a48cff4f959a922695aee328df91339d060765318baf7c52b2` | dev, 4 locals (replaces `278de5ce…`) | one two-caller batch 490.3 s; wrong capability rejected; 5,464 MiB; process-tree RSS 4,732,657,664 B |
| Qwen base, 2048x2048 (decision 56) | `qwen-base-2048/qwen21-qualification.json` | `105c4c821e959768f8d33bc158a0011c899d22ef9dcad42cd9baa87380aba199` | dev `qwen-image-2048` listener | startup 96.5 s, inference 671.0 s (33.6 s per step); 6,074 MiB; child RSS 4,594,413,568 B; MAE 47.4; `prompt_too_long` refused before any child; candidate byte-identical to the unbound WP12-B2 run (`27ad4f9c…`) |
| Qwen served Images Edit, 2048x2048 capacity one | `qwen-2048-images-edit/images-edit-capability.json` (report `images-edit-qualification.json` `93c20bfa84c5404ca06ce1e7e77af3f382e042ab1df28f3d6b979f7a79906180`) | `9e661a9d5f2a50513175e00bd3d652323c8cd1176942787853e53a386ec8e763` | dev `qwen-image-2048-images-edit` | 4 refusals; held instruction edit 703.2 s (startup 28.5 s, inference 672.3 s, 33.6 s per step), MAE 47.0; a second request 0.547 s into the held edit got 429 `overloaded` with no candidate; admitted 1, completed 1; 5,708 MiB; RSS 4,735,905,792 B |
| SDXL served Images Edit, dev | `sdxl-images-edit/images-edit-capability.json` (report `c55261b134f38d089d7e62f29d6a368a4465c46b49785ea532f55f0f9057b562`) | `c5a78febd12a7f8a17d264e3e66031b12a90f3d08561beae6ce4a7025ae85777` | dev `sdxl-images-edit` (replaces `c44fc12a…`) | 5 refusals; full 59.2 s (startup 20.1 s, inference 35.7 s), partial 53.2 s (15.6 s + 33.9 s; MAE 6.8 inside, 1.5 outside), partial at strength 0.75 49.0 s (15.8 s + 29.6 s); 5 of 5 rounds batched, 69.3-70.7 s each (inference 51.1-52.4 s); 6,414 MiB single, 7,254 MiB rounds; RSS 9,588,736,000 B |
| FLUX served Images Edit, dev | `flux-images-edit-dev/images-edit-capability.json` (report `e520573c12340b9448b0aa68748c04f005b0265fa64923840971f78b60378d8d`) | `27f3889685ae21831f7fc96b60ba0705e3c9d381385099912d7cf3b7a8ece0a1` | dev `flux2-klein-images-edit` (replaces `d4941070…`) | 5 refusals; full 101.1 s (startup 37.4 s, inference 61.3 s, 15.3 s per step), partial 97.8 s (35.0 s + 60.3 s; MAE 85.6 inside, 2.5 outside), partial at strength 0.6 87.4 s (35.6 s + 49.4 s; MAE 4.3 inside); 3 of 3 rounds batched, 134.1-136.6 s each (inference 96.4-98.1 s); 3,566 MiB single, 6,110 MiB rounds; RSS 3,432,292,352 B |
| Qwen served Images Edit, dev (1536x1024) | `qwen-images-edit-dev/images-edit-capability.json` (report `7e5bb8785ae4c8a817ba8074c9c51d0f986ade748c2412e61305a1c63b33d8bc`) | `c5fd4db83cb93aac1eb0333eafd6a7b06e36c296cd66eeeb9e7310ad74b0d23b` | dev `qwen-image-images-edit` (replaces `ce4d4ae8…`) | 4 refusals; instruction edit 325.5 s (startup 30.8 s, inference 292.0 s, 14.6 s per step), MAE 33.8; 2 of 2 rounds batched, 474.9 and 475.2 s (inference 446.3-446.4 s, 22.3 s per step); 3,808 MiB single, 5,684 MiB rounds; RSS 4,792,778,752 B |

Not bound:

- `flux-http-reference-failed-1/http-failure.json` (`e6dec449468a84e982406dbb903f6f573a5de74086173b120e0dbb1be704f9a7`): the r1-private three-reference HTTP failure (below).
- The three diagnostic timelines, `diag-flux-http-reference-{full,1048576,262144}-timeline.json` (`77742f14…`, `d47020e5…`, `63d2cfbf…`), and their harness reports, renamed `flux2-http-qualification.DIAGNOSTIC-budget-check-bypassed-never-bind.json` so they cannot be bound.

Inputs: the SDXL and FLUX source is `runs/e2e-white-mug-20260923/source.png` (`61188190…`); the Qwen sources are `runs/r2-wp12b2/inputs/qwen-source-2048x2048.png` (`37f89937…`) and `qwen-source-1536x1024.png` (`681b5748…`). The prompt is "Paint the mug cobalt blue." (`78010bc4…`) everywhere.

Visual checks (implementer, not a quality review): the Qwen 2048 capacity-one candidate recolours the mug blue and keeps the scene, with faint vertical streaks as in WP12-B2. The FLUX served partial edit turns the mug blue inside the box, fading to white at the box edge. The three diagnostic FLUX reference candidates recolour the mug blue inside the box and all pick up a second handle from the mirrored synthetic references (below).

### Token counts (decision 54)

Measured offline by `.tmp/wp12b2b/measure_reference_tokens.py` with the pinned FLUX.2 Klein tokenizer and chat template (`enable_thinking: false`, `add_generation_prompt: true`) on the r1-private reference request; persisted in `runs/r2-wp12b2b/flux-reference-prompt-tokens.json`.

| References | V06 tokens (characters) | Compact tokens (characters) | Limit |
|---|---|---|---|
| 1 | 482 (2,343) | 201 (888) | 512 |
| 2 | 552 (2,678), does not fit | 239 (1,057) | 512 |
| 3 | 622 (3,015), does not fit | 277 (1,228) | 512 |

The three-reference compact prompt (`5c1f997f…`) is what the diagnostics sent. A CPU test with the pinned tokenizer checks the fit and that a longer compact prompt is refused as `prompt_too_long` (`test_three_reference_compact_prompt_fits_the_pinned_encoder`, `test_a_long_compact_prompt_fails_closed_instead_of_truncating`).

### Reference size comparison (decision 55): 1 MP versus 262,144 pixels

The served comparison was not possible (Blocked, below). The figures come from an unbound in-process diagnostic, `.tmp/wp12b2b/diag_flux_http_peak.py`. It runs the same private HTTP harness on ignored copies of the r1-private example that differ only in their output directory. It records every GPU sample instead of stopping at the budget, and it sends the three references through the decision 55 helper at the given cap. Decision 55 asked for 512x512. The cap keeps the aspect ratio, so the same area (262,144 pixels) on the 3:2 references is 624x416.

| References sent | Board peak during the reference request | Above the 6,144 MiB budget | Reference request (cold worker start included) |
|---|---|---|---|
| 1536x1024 (no cap) | 7,272 MiB | 75.6 s | 179.0 s |
| 1248x832 (cap 1,048,576) | 5,988 MiB | 0 s (156 MiB headroom) | 146.0 s |
| 624x416 (cap 262,144) | 4,298 MiB | 0 s | 108.0 s |

- The two-caller batch before the reference request peaked at 6,110 MiB in all three runs.
- Per-step time was not separable: the harness reports the request's wall time, which includes the cold worker start (the FLUX.2 Klein distilled route runs its fixed step count once per request).
- **Quality:** at this box size the three candidates look alike. All three show layout transfer from the mirrored synthetic references (a second handle), which the prompt forbids; that is a model-quality finding, not a transport one.
- **Speed:** 262,144 is about 26 % faster than 1 MP for the reference request and needs 1,690 MiB less. The user chooses the final value (decision 55).

### Qwen-Image-2.1 2048x2048 capacity one (decision 56)

- **Base:** passed and bound (table). Inference 671.0 s, 33.6 s per step. The WP12-B2 run on the same input took 579.5 s (29 s per step), so the step time varies by about 16 % between runs. The candidate is byte-identical to that run's.
- **Served, capacity one:** passed and bound. The refusals, one held edit and a real 429 `overloaded` for a second concurrent request, with no candidate and no second admission. Board peak 5,708 MiB.
- **Deadline:** `request_deadline_seconds: 900` is decision 53's 15-minute bound. It keeps about 1.3x margin over the measured 672 s and stops a request slower than 45 s per step, which is inside the 3x per-step rule. The route timeout is 1,080 s (900 + 180 s startup; measured startup 28.5-96.5 s).
- WP8 keeps 1536x1024 (decision 46). The route is outside `ordered_service_ids`, and config refuses a capacity-one route there.

### Windows and measured gaps

Admission gaps come from `service-info` `recent_batches`, timed by Windows `time.monotonic` (15.625 ms tick).

| Listener | Window | Served gaps (ms) | Rounds batched | Note |
|---|---|---|---|---|
| SDXL (dev) | 100 ms | 46, 62, 46, 32, 47 | 5 of 5 | larger than WP12-B2's 16 ms; still within the window |
| FLUX.2 Klein, dev | 100 ms | 31, 62, 47 | 3 of 3 | larger than WP12-B2's 15-31 ms; still within the window |
| Qwen-Image-2.1, dev (1536x1024) | 500 ms | 16, 15 | 2 of 2 | as in WP12-B2 (32, 0 ms) |
| FLUX reference route (`r1-private-flux-evaluation.example.yaml`) | 100 ms (was 500) | not measured | not run | set from the WP12-B2 dev FLUX gaps (31, 16, 15 ms); the service report was re-run for it (P3-5); served gaps blocked |
| Qwen 2048 capacity one | 0 ms (required) | none | not applicable | capacity one never batches |

### Blocked: FLUX.2 Klein three-reference route (decision 4)

- **The prompt limit is fixed.** Three references now take 277 tokens.
- **The route now fails on memory.** The r1-private private HTTP run (`flux-http-reference-failed-1/`) failed with "FLUX HTTP GPU exceeded VRAM budget". The harness requires board use to stay within `weellm_vram_budget_gb` (6,144 MiB) above the baseline.
- **Cause (code inspection, pinned `pipeline_flux2_klein_inpaint.py`, lines 1037-1056):**
  - The pipeline's own resize of references above 1,048,576 pixels is a no-op for the managed adapter's input. `flux2_editor.py` line 390 passes the references as a list, and `VaeImageProcessor.resize` returns a list unchanged — the same no-op N032 found for the source.
  - Every reference is then preprocessed at the first reference's size, rounded down to 16.
  - So the harness's three 1536x1024 references reach the transformer at full size (6,144 tokens each) and need 7,272 MiB.
- **This corrects decision 55's premise** that the pinned pipeline already resizes references above 1 MP. On the managed route, only the correction-side cap bounds reference geometry. The source comment in `config.py`, the r1-private example comment, `docs/editors.md` and this record were corrected.
- **Why the cap does not unblock the route:**
  - The cap runs in the correction pipeline, so only correction's Images Edit calls are capped.
  - The private HTTP harness, like any direct client of the listener, may send up to the listener's `max_total_reference_pixels` (4,718,592, three full 1536x1024 references).
  - 7,272 MiB is above the budget and above the listener's `maximum_vram_fraction` of 0.85 (6,928 MiB), so no budget the schema admits can fit it.
  - Lowering `max_total_reference_pixels` would not help either: it is an aggregate, and every reference is resized to the first one's size.
- **Consequences:** `editor-serve` refuses a reference listener without current HTTP evidence (`managed_service_server.py`). So the served 1 MP and 262,144 runs and the served arrival gaps were not run. The r1-private HTTP binding stays on the stale WP4 report (`5a55d7d4…`), and its `flux2-klein-images-edit` route keeps the all-zero placeholder.
- **Options for the PM or user:**
  1. Add a listener-side per-reference pixel bound on the FLUX reference listener that refuses a larger reference before compute. Make the private HTTP harness send references at that bound, then re-qualify HTTP and served at 1 MP (5,988 MiB, fits with 156 MiB headroom) or at 262,144 (4,298 MiB). This is a code change to hash-scoped files (`config.py`, `flux2_private_http.py`, the listener), so the FLUX HTTP reports would re-run again.
  2. Keep the route blocked.
  3. Fewer references: not measured.
- It is not a WeeLLM bug (decision 51): the pipeline behaves as its code says.

### Decisions taken (implementer, pending PM review)

1. **No reference cap in `configs/dev.yaml`.** Decision 55 says dev uses 1 MP, but dev's FLUX route sends no references (`max_reference_images: 0`), and config refuses a cap on a route without references as a no-op. The cap is 1,048,576 in the r1-private example and both vLLM-Omni FLUX examples.
2. **The 512x512 comparison used a 262,144-pixel cap.** It keeps the aspect ratio as decision 55 requires, so the references were 624x416. The comparison ran as an unbound diagnostic because the served route is blocked.
3. **Decision 55's premise corrected** (Blocked, above). `config.py`'s comment changed after the first snapshot. No bound report that hashes `config.py` existed yet, so the snapshot was re-saved.
4. **Qwen 2048 deadline 900 s.** It is decision 53's bound rather than a 2x margin; a measured 672 s leaves about 1.3x.
5. **Capacity-one uvicorn slots.** A capacity-one listener reserves two uvicorn slots above `max_concurrent_requests`, because uvicorn counts the arriving connection. Otherwise the held status read and the refused request get uvicorn's 503 instead of the application's 429 (CPU test).
6. **HTTP report output directories** moved to `runs/r2-wp12b2b/...` in dev, the two examples and the four locals. `http_qualification.output_directory` is inside the FLUX HTTP configuration digest, so this changed nothing that was not already stale.
7. **Diagnostics kept, renamed.** The diagnostic harness reports passed only because the budget check was bypassed, so they carry a never-bind suffix.

### Configuration audit

| Value or behavior | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| Prompt projection `flux_reference_compact_v1` (new value) | `editor.openai_images_routes.<id>.prompt_projection`, `editor.openai_images.prompt_projection` | valid if and only if the variant is `flux2-klein-4b` or `-9b` with `max_reference_images >= 1`, and then required; bound to the evidence's `reference_prompt_projection` | r1-private example, both vLLM-Omni FLUX examples | `test_a_flux_reference_route_must_declare_projection_and_cap[prompt_projection]`, `test_a_flux_reference_route_refuses_the_v06_projection`, `test_vllm_omni_examples_declare_the_compact_projection_and_cap`, `test_projection_and_cap_are_refused_where_they_do_not_apply` (FLUX without references, Qwen), `test_prompt_projection_is_bound_to_the_model_variant`; mutants `compact_projection_not_sent` and `evidence_projection_binding_unchecked` killed | configurable choice; the projection text is protocol-bound |
| Compact projection token fit | `FLUX2_MAX_SEQUENCE_LENGTH = 512` (unchanged) | the listener counts tokens and refuses `prompt_too_long`; nothing truncates | none | `test_three_reference_compact_prompt_fits_the_pinned_encoder`, `test_a_long_compact_prompt_fails_closed_instead_of_truncating` | artifact-bound (unchanged) |
| Reference pixel cap 1,048,576 | `editor.openai_images_routes.<id>.reference_max_pixels`, `editor.openai_images.reference_max_pixels` (optional key; absent means null) | `StrictInt` in `[source_size_multiple**2, 1,048,576]`; must be declared for a FLUX reference binding; refused for Qwen, SDXL, `operator-declared` and a route without references; the route executor refuses a cap that differs from the binding | r1-private and both vLLM-Omni FLUX examples; dev has none (decision 1 above) | override: `test_r1_private_reference_cap_accepts_a_non_default_value[256, 262144, 1048576]`, `test_a_non_default_cap_changes_what_is_sent`; failure: `test_r1_private_reference_cap_refuses_an_invalid_value` (255, 1,048,577, string, float, bool), `test_pipeline_and_request_cap_refuse_an_invalid_cap`, `test_reference_pixel_bound_is_validated`, `test_route_executor_refuses_a_reference_cap_that_drifted_from_the_binding`, `test_a_reference_that_cannot_be_capped_stops_before_the_editor`; provenance: `test_pipeline_sends_the_capped_reference_and_records_its_provenance`; mutants `pipeline_reference_cap_skipped` and `route_reference_cap_dropped` killed | configurable |
| Cap upper bound 1,048,576 | `FLUX_REFERENCE_MAX_PIXELS` in `config.py` | schema bound | none | `test_r1_private_reference_cap_refuses_an_invalid_value[1048577]` | artifact-bound (the reference area the pinned pipeline targets; its comment now states that the pipeline's resize is a no-op for list input) |
| Reference resize filter LANCZOS, rounding down to the size multiple | `reference_downscale.py` | never upscales; refuses a side that rounds to zero | none | `test_planned_size_keeps_aspect_and_multiple_and_never_upscales`, `test_planned_size_never_exceeds_the_cap_and_refuses_an_empty_side`, `test_downscale_is_a_deterministic_lossless_png_of_the_target_size` | artifact-bound (the pinned pipeline's own reference-resize filter) |
| Client refusal of a reference above the cap | `openai_images_reference_too_large` | before transport | none | `test_reference_above_the_route_cap_is_downscaled_before_transport` | protocol-bound error code |
| Listener concurrency mode | `editor.local_services.<id>.concurrency_mode: micro_batch \| capacity_one` (optional; absent means `micro_batch`) | `capacity_one` needs managed Qwen-Image-2.1 on one CUDA GPU, batch/concurrency/queue 1, window 0, references off and an Images Edit endpoint; binds only its base report; no `project_editor_v1` route | dev `qwen-image-2048` | `test_dev_capacity_one_listener_and_route_load`, `test_capacity_one_listener_refuses_other_shapes` (queue 2, window 10, references, batch 2, `micro_batch`, `single`), `test_an_omitted_concurrency_mode_is_a_micro_batch_listener`, `test_capacity_one_listener_binds_only_its_base_report`, `test_capacity_one_listener_has_no_project_editor_route`, `test_capacity_one_local_refuses_every_other_listener_shape` | configurable |
| Queue depth, batch size and concurrency of 1 | `max_queue_depth`, `max_batch_size`, `max_concurrent_requests` | 1 is accepted only under `capacity_one`; otherwise at least 2 | dev `qwen-image-2048` | `test_an_omitted_concurrency_mode_is_a_micro_batch_listener` ("needs a queue, batch and concurrency of at least 2"), `test_capacity_one_listener_refuses_other_shapes` | configurable |
| Qwen 2048 listener geometry 2048 / 4,194,304 | `editor.local_services.qwen-image-2048.source_max_side`, `.source_max_pixels` | schema bounds; the base report's geometry must cover the profile | dev | override: `test_capacity_one_deadline_geometry_and_port_accept_non_default_values` (1536 / 1,572,864); failure: `test_capacity_one_deadline_and_geometry_failures_are_refused[source_max_side]` (8,193) | configurable |
| Qwen 2048 request deadline 900 s | `editor.local_services.qwen-image-2048.request_deadline_seconds` | `le=3600`; startup plus deadline at most 3,600 s; the route timeout must cover it | dev | override 600 s in `test_capacity_one_deadline_geometry_and_port_accept_non_default_values`; failures 1,000 s ("timeout undercuts its managed editor") and 3,500 s ("startup plus request deadline exceeds 3600") | configurable |
| Qwen 2048 route timeout 1,080 s | `editor.openai_images_routes.qwen-image-2048-images-edit.request_timeout_seconds` | must cover the listener end to end | dev | override 780 s in the same test | configurable |
| Qwen 2048 port 8103 | `editor.local_services.qwen-image-2048.service.port`, `.base_url` and the route's `base_url` | the route must target its listener | dev | override 8104 in the same test | configurable |
| Capacity-one route concurrency 1 | `editor.openai_images_routes.qwen-image-2048-images-edit.max_concurrent_requests` | 1 only against a capacity-one listener and `CAPACITY_ONE` evidence; ordered routes refuse it | dev | `test_capacity_one_binding_and_listener_capacity_agree` (2 against capacity one, 1 against micro-batch), `test_candidate_policy_cannot_order_the_capacity_one_route`; mutant `capacity_one_ordering_allowed` killed | configurable |
| r1-private FLUX window 500 -> 100 ms | `editor.local_services.flux2-klein.batch_window_milliseconds` in `r1-private-flux-evaluation.example.yaml` | `StrictInt` 0-1,000 | that example | `test_r1_private_reference_route_declares_the_projection_cap_and_window`; the existing `test_weellm_batch_windows_load_through_the_yaml_loader` covers the field | configurable |
| HTTP report output directories | `*.http_qualification.output_directory` | project-root containment | dev, 2 examples, 4 locals | existing path-containment tests; the FLUX HTTP digest covers the value | configurable |
| Uvicorn reserved slots 1 and 2 | `LISTENER_RESERVED_SLOTS`, `CAPACITY_ONE_LISTENER_RESERVED_SLOTS` | not user settings | none | `test_capacity_one_listener_reserves_a_second_uvicorn_slot`, `test_without_the_second_reserved_slot_uvicorn_refuses_the_held_status_read`; mutant `capacity_one_status_read_unwrapped` killed | protocol-bound (uvicorn counts the arriving connection) |
| Capacity-one hold wait of one poll interval | `--poll-milliseconds` (validated argument) | bounded; every timeout comes from the listener and binding | command line | `test_capacity_one_exercise_observes_a_real_429_and_derives_evidence`, `test_held_edit_failures_are_named` | configurable (command argument) |
| Evidence schemas `openai_images_edit_probe_v4`, FLUX HTTP `0.3`, served `images_edit_served_qualification_v3`, `images_edit_capacity_one_qualification_v1` | evidence and report schemas | v3 evidence and older no longer load; `CAPACITY_ONE` needs one observed request and an observed rejection | produced by the live runs | `test_capacity_one_evidence_claims_only_what_was_observed`, `test_verify_served_exercise_binds_the_listener_backend` (P3-6; mutant `served_backend_id_unchecked` killed), `test_case_timings_report_only_new_batches_and_generations`, `test_sampler_attributes_peaks_to_the_running_case` | protocol-bound |
| Evidence bindings (every path and digest in the evidence table) | `editor.services.*.http_evidence_*`, `*.service.{capability,concurrency}_evidence_*`, `editor.openai_images_routes.*.capability_evidence_*` | SHA-256 recomputed at load | dev, 3 examples, 4 locals | the existing mismatched-digest tests; `verify_bindings.py` recomputes every pair | artifact-bound |

The WP12-B2b code audit of retained literals is unchanged by the live phase except the `config.py` comment.

### Commands and results

Live steps, each through `.tmp/wp12b2b/run_step.ps1` (`.venv\Scripts\python.exe`, `TEMP` and `TMP` under `.tmp/wp12b2b/os-temp`, never `CUDA_VISIBLE_DEVICES`), one at a time:

- `python -m image_correction flux2-service-qualification --config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein --base-report runs/r2-wp12b2/flux-base-reference/flux2-qualification.json --output-dir runs/r2-wp12b2b/flux-service-reference --confirm-live`: passed.
- `python -m image_correction flux2-http-qualification --config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live`: failed, exit 2 ("FLUX HTTP GPU exceeded VRAM budget").
- `python .tmp/wp12b2b/diag_flux_http_peak.py <diag profile> <timeline> [--reference-max-pixels 1048576 | 262144]`: three diagnostics, exit 0, unbound.
- `python -m image_correction qwen21-live-qualification --config configs/dev.yaml --route-id qwen-image-2048 --source-image runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --prompt "Paint the mug cobalt blue." --seed 7 --output-dir runs/r2-wp12b2b/qwen-base-2048 --confirm-live`: passed.
- `python -m image_correction.images_edit_capacity_one_qualification --project-root . --config configs/dev.yaml --route-id qwen-image-2048-images-edit --source runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --source-sha256 37f89937… --output-dir runs/r2-wp12b2b/qwen-2048-images-edit --prompt "Paint the mug cobalt blue." --seed 20260926 --poll-milliseconds 200`: passed.
- `python -m image_correction flux2-http-qualification --config <dev, native-mask example, C06 example> --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live`: passed, three runs.
- `python -m image_correction qwen21-http-qualification --config configs/dev.yaml --route-id qwen-image --prompt "Paint the mug cobalt blue." --seed-a 7 --seed-b 8 --confirm-live`: passed.
- `python -m image_correction.images_edit_qualification --project-root . --config configs/dev.yaml --route-id sdxl-images-edit --source runs/e2e-white-mug-20260923/source.png --source-sha256 61188190… --output-dir runs/r2-wp12b2b/sdxl-images-edit --prompt "Paint the mug cobalt blue." --seed 20260926 --strength 0.75 --concurrent-rounds 5 --poll-milliseconds 200`: passed.
- The same driver with `--route-id flux2-klein-images-edit ... --output-dir runs/r2-wp12b2b/flux-images-edit-dev ... --strength 0.6 --concurrent-rounds 3`: passed.
- The same driver with `--route-id qwen-image-images-edit --source runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --source-sha256 681b5748… --output-dir runs/r2-wp12b2b/qwen-images-edit-dev ... --concurrent-rounds 2`: passed. Each round's generation (446 s, 22.3 s per step, 1.5 times the single step) stays inside decision 53's bounds.

Offline and CPU steps: `.tmp/wp12b2b/measure_reference_tokens.py` (token counts); `.tmp/wp12b2/rebind.py` for every rebind; `.tmp/wp12b2/verify_bindings.py`, `.tmp/wp12b2/source_snapshot.py check`, `.tmp/wp12b2b/check_composition.py` and `.tmp/wp12b2b/load_profiles.py` after the live phase (Final gates). Every step log, and the mutant log, is under `runs/r2-wp12b2b/logs/`.

### Final gates

These ran after the last live run, with the GPU at 0 MiB and no compute process.

- **Bindings:** `verify_bindings.py` on dev, the r1-private, native-mask, C06 and both vLLM-Omni FLUX examples and the four locals: 74 pairs recompute, 0 mismatches, 3 expected placeholders (the r1-private served route and the two vLLM-Omni examples).
- **Composition:** `.tmp/wp12b2b/check_composition.py` (the WP12-B2 check plus the production `load_qwen21_capacity_one_binding` for the capacity-one listener). Every listener and route in dev, the native-mask and C06 examples and the four locals composes, including `qwen-image-2048` (capacity one, 2048x2048) and all four dev Images Edit routes on v4 evidence. The r1-private FLUX listener and its route fail as expected (stale WP4 HTTP report, placeholder route).
- **Profiles:** `load_profiles.py` loaded 51 of 51 (every `configs/*.yaml` and every `configs/evaluation/*.yaml` except the case lists; this includes the three ignored diagnostic copies).
- **Hash-scope snapshot:** `source_snapshot.py check .tmp/wp12b2b/source-before-http.json`: `changed []`.
- **Full CPU suite:** `pytest -q -p no:cacheprovider --cov=image_correction`, run twice with the GPU idle.
  - First run (`.tmp/wp12b2b/full-suite-3.log`): 4,429 passed, 28 skipped, 1 failed, branch coverage 87.34 %. The failure was `test_gemini_smoke.py::test_optional_ab_and_cumulative_budget_are_recorded_without_forcing_five_calls`: its two fake Gemini calls (0.1 s delay) did not overlap under load (`concurrent_overlap_observed=False`). The module passed alone (8 passed). This test is in a file this task did not touch, and the same flake is recorded in `tasks/R2_FLAKY_TIMING_TESTS_TASK.md`.
  - Second run (`.tmp/wp12b2b/full-suite-4.log`): 4,430 passed, 28 skipped, 1 known Starlette deprecation warning, in 955.8 s. Branch coverage 87.33 %, which meets the 86.77 % gate.
  - The two capacity-one listener tests added after the live phase pass (targeted run of six files: 159 passed).
- **Lint and types:** `ruff check src tests scripts` and `ruff format --check src tests scripts` (334 files) clean; `flake8 src tests` clean; bare `mypy` clean (143 source files).
- **Whitespace and line endings:** `git diff --check` is clean. Every changed tracked and new file, this record, the four locals and the three diagnostic copies are LF-only with one final newline and no trailing whitespace (`.tmp/wp12b2b/check_lf.py`, 49 of 49).
- **Mutants:** `.tmp/wp12b2b/mutants.py` via `run_mutants.ps1`, each on a fresh isolated copy under `.tmp/wp12b2b/` with `-o pythonpath=<copy>/src` and an import-origin test; baseline passing (9 passed). 7 of 7 killed: `served_backend_id_unchecked` (P3-6), `pipeline_reference_cap_skipped`, `route_reference_cap_dropped`, `compact_projection_not_sent`, `capacity_one_ordering_allowed`, `evidence_projection_binding_unchecked`, `capacity_one_status_read_unwrapped`. They ran before the live phase; the only later source change is the `config.py` comment.
- **GPU and processes:** 0 MiB and no compute process after the last step; every service, worker and check process this task started has exited.

### Not run

- The r1-private three-reference private HTTP run at a capped size, and the served r1-private runs at 1,048,576 and 262,144 pixels (blocked above). The planned unbound 262,144 served copy (`.tmp/wp12b2b/make_262144_local.py`) was therefore never created.
- The r1-private served arrival gaps, so its 100 ms window rests on the dev FLUX gaps.
- Re-runs of reports this task did not stale: the FLUX and Qwen base and service reports, the SDXL base and service reports (decision 45) and the r1-private FLUX base report.
- **Stale and not re-run:**
  - the VLM re-qualification manifest `af347642…`, which hashes `config.py` (not re-run, by instruction);
  - the r1-private HTTP binding (WP4 `5a55d7d4…`) and its served placeholder;
  - `configs/qwen-image-2-1.example.yaml` (WP4 evidence, already stale and out of scope).
- Linux, multi-GPU and H200 runs; any quality review beyond the implementer's visual checks.

## Handoff

### Current status

`REVIEWING`, pending independent QA. Nothing is committed. The GPU is at 0 MiB and no project process is running. The FLUX three-reference route stays `BLOCKED`, now on memory rather than prompt length.

### What was already done

- Code for decisions 54, 55 and 56 and QA P3-2, P3-5 and P3-6, with CPU tests, including two added after the live phase for the capacity-one listener's deadline, geometry and port.
- Live: the r1-private service at 100 ms; the FLUX HTTP reports for dev, the native-mask and the C06 examples; the Qwen HTTP report for dev; the Qwen 2048 base and capacity-one served runs; and the SDXL, FLUX and Qwen served dev runs. All are bound and recompute.
- The r1-private memory block, measured at three reference sizes, and the correction of decision 55's premise.
- Documentation: `docs/editors.md`, `configs/README.md`, `implementation-notes.md`, `tasks/STATUS.md`, `tasks/LESSONS_LEARNED.md` and this record.

### What the next agent must do

- Independent QA of the code, profiles, tests and this record.
- A PM or user decision on the r1-private route (options in "Blocked") and on the decisions pending review above.
- The VLM re-qualification, which the PM schedules (its manifest hashes `config.py`).
- Consider an addendum to `docs/note/N032-flux-klein-source-geometry.md` recording that the list no-op also applies to references; this task did not edit notes.
- The PM commits after QA.

### What must not be repeated

- Do not retry the r1-private three-reference HTTP run with full-size references: it deterministically exceeds the budget (7,272 MiB).
- Do not assume the pinned FLUX.2 Klein pipeline resizes references (or the source) for the managed adapter.
- Do not retry the V06 three-reference prompt (622 tokens).
- Do not re-run 2048x2048 Qwen batching on the 8 GB GPU (WP12-B2).
- Do not bind the diagnostic reports or the failed r1-private record.

### Lessons learned

One lesson was appended to `tasks/LESSONS_LEARNED.md` in this change set, because the mistake recurred (N032 for the source in R2 WP5, then decision 55 and this task's design for references):

- **A pinned pipeline's resize branch does not run for list inputs.**
  - Symptom: the reference-cap design assumed the pipeline already downscales references above 1 MP; three full-size references reached the transformer and needed 7,272 MiB.
  - Root cause: `VaeImageProcessor.resize` returns a list unchanged, and the adapter always passes lists.
  - Prevention: trace any library resize or cap into the helper with the adapter's exact input type, and confirm it with a test or a measurement before relying on it.

## Independent QA (agent review under user delegation)

- **Reviewer:** Claude Code agent (`general-purpose` with `model: opus`), following `.claude/agents/opus-qa-high.md`. Difficulty hard, effort high. Date 2026-09-27.
- **Scope:**
  - the uncommitted diff against `4985ae7`;
  - the ten new untracked files;
  - the ignored evidence under `runs/r2-wp12b2b/`;
  - this record.
- **Constraints:** no GPU work, no cloud calls, `.secrets/` never read, nothing committed.
- **User decisions 59 to 62:** they arrived during the review. The approved implementer decisions (decision 61) are not raised as findings; only how they are implemented was checked.

### Verdict

**PASS WITH FIXES.** Nothing blocks the commit.

- Every bound digest recomputes.
- No bound report hashes stale bytes.
- The new fail-closed paths hold.
- The capacity-one route does not serialize silently.

The review found no source defect. The fixes are four test additions and one documentation correction; none touches a hash-scoped file, so no evidence became stale.

- **Test gaps:** six of 24 QA mutants initially survived. The new tests kill all six.
- **Documentation:** a `configs/README.md` statement about the vLLM-Omni cap was wrong.

The P3 findings below are for the PM. Several of them are inputs to WP12-B2c (decision 59).

### Evidence verification

- **Record's evidence table:** every digest equals the SHA-256 of its file.
- **Profile bindings:** `.tmp/qa-wp12b2b/qa_verify.py` recomputed every path and digest pair in all 52 profiles under `configs/` and `configs/evaluation/`.
  - 455 pairs, 0 mismatches, 48 all-zero placeholders.
  - One missing path, pre-existing and outside `r2-wp12b2b`.
  - `.secrets/` paths were skipped, not opened.
- **Hash scopes against the current bytes:** `.tmp/qa-wp12b2b/qa_impl_hashes.py` recomputed each report's implementation map. All are current:
  - the FLUX HTTP reports for dev, the native-mask example and the C06 example;
  - the Qwen HTTP report for dev;
  - the FLUX service and base reports;
  - the Qwen 2048 base report;
  - the four served reports: SDXL, FLUX dev, Qwen dev and the Qwen 2048 capacity-one report.
- **Served reports:** every one is v4 evidence, and each evidence `report_sha256` matches.
  - The capacity-one report records `capacity_one`, one observed request and an observed rejection.
  - The 429 came at 0.547 s while the held edit was in flight.
  - The held edit took 672.343 s (33.617 s per step). Startup took 28.516 s and the case peak was 5,708 MiB.
- **`config.py` re-save:** `config.py` changed after the first snapshot. It is in scope only for the FLUX HTTP and Qwen HTTP reports, and all four were produced after the re-save and hash its current bytes (`4d8060c2…`). No bound report hashes the older bytes.
- **VLM manifest `af347642…`:** stale, as expected. `runs/r2-wp12b1/vlm-post-wp9/evidence-manifest.json` hashes `config.py` as `cb8597c4…`, which are the `4985ae7` bytes.
- **Profiles and composition:**
  - `.tmp/wp12b2b/load_profiles.py` loads 51 of 51.
  - `.tmp/wp12b2b/check_composition.py` reproduces the record: everything composes except the r1-private `flux2-klein` listener (stale WP4 HTTP report) and its placeholder route.
  - The dev `qwen-image-2048` listener composes as `qwen21-single-request-b5467325…`, capacity one, 2048x2048.
- **Token counts:** reproduced exactly with the pinned tokenizer: 482/201, 552/239 and 622/277.
- **Diagnostic timelines:** they match the record: 7,272, 5,988 and 4,298 MiB; 179, 146 and 108 s.
- **Library claim, checked in the pinned diffusers source:**
  - `pipeline_flux2_klein_inpaint.py` lines 1037–1056 and `image_processor.py` `resize` (lines 462–521): a list input passes through unchanged.
  - The adapter always passes a list (`flux2_editor.py:390`).

### Fail-closed cases built by QA

- **Prompt projection:**
  - The V06 projection is refused on a FLUX reference route.
  - A route without references, or a Qwen route, cannot declare the compact projection.
  - A compact prompt over 512 tokens is refused with `prompt_too_long` and is never truncated (managed listener).
  - Reference ordinals start at 2, the source being image 1. Mutants `projection_forbidden_dropped`, `projection_keep_dropped` and `projection_ordinals_shifted` are killed.
- **Reference cap:**
  - A cap outside `[multiple², 1,048,576]` is refused, as is a cap on Qwen or on a route without references.
  - A reference exactly at the cap is sent unchanged (new QA row).
  - Downscaling keeps RGBA, uses LANCZOS pixel for pixel (new QA test) and records provenance. The sent/compiled digest binding is checked.
  - The adapter itself refuses a reference above the cap before transport (new QA test).
- **Capacity-one admission:**
  - A capacity-one listener with a queue, a batch window, references, batch 2 or no Images Edit endpoint is refused. So is route concurrency 1 against a micro-batch listener, and ordering a capacity-one route.
  - Capacity-one evidence without a 429, with two requests, or advertising concurrency evidence is refused (new QA test).
  - A 429 that arrives after the held edit finished does not qualify (new QA test).

### Silent serialization on the capacity-one route

None was found.

- **Listener:** `_EndpointAdmission` (`editor_service.py:130`) is a non-blocking semaphore, so the second request gets 429 `overloaded` at once. The live report shows this at 0.547 s.
- **Client:** the adapter maps that response to `openai_images_overloaded` (`openai_images_editor.py:710`).
- **Correction path:** the only waiting gate is `_TransportGate` (`openai_images_correction_route.py:64-93`). It cannot be reached: config refuses to order a capacity-one route (`config.py:4241`), and executors are built only for ordered routes (`correction_production.py:223-242`). See P3-4.

### Findings

Ranked by severity. There is no P0, P1 or P2 finding.

**P3-1: a never-bind diagnostic report passes production validation.**
- `runs/r2-wp12b2b/diag-flux-http-reference-1048576/flux2-http-qualification.DIAGNOSTIC-budget-check-bypassed-never-bind.json` was produced with the budget check bypassed.
- When a transient scratch profile binds it, the production `validate_flux_http_report` (`flux2_private_http.py:409`) accepts it (`.tmp/qa-wp12b2b/qa_diag_bind.py`; the scratch profile was deleted).
- The full-size and 262,144-pixel diagnostics are refused ("identity or code changed").
- The only protection is the file name. Recommendation: move the diagnostics out of `runs/`, or give the harness a report marker that the validator refuses.

**P3-2: decision 54's fail-closed token check exists only on the managed listener.**
- The managed FLUX listener refuses `prompt_too_long` (`flux2_editor.py:597`).
- The external vLLM-Omni FLUX routes (both examples, three references, compact projection) have no client-side token count.
- It is not verified whether vLLM-Omni truncates at 512 tokens or refuses.
- Recommendation: before a vLLM-Omni FLUX reference route is qualified, either count tokens on the client with the pinned tokenizer or qualify that runtime's behaviour.

**P3-3: a hidden source-model default.**
- `reference_max_pixels: StrictInt | None = None` is declared at `openai_images_editor.py:349` and `config.py:2307`.
- This is safe today: config requires the cap on every FLUX reference binding and refuses it everywhere else, so omitting the key cannot silently drop a required cap.
- Recommendation: make the key required with an explicit `null` the next time these hash-scoped files are edited (B2c touches them anyway).

**P3-4: latent serialization in `_TransportGate`.**
- `openai_images_correction_route.py:64-93` waits for a slot. It would serialize if a capacity-one route ever got an executor.
- Recommendation: an executor-level refusal of `max_concurrent_requests == 1`, as defence in depth.

**P3-5: cap combined with composite `max_resolution`.**
- `_cap_references` (`correction_pipeline.py:714-726`) runs on the request as it is sent.
- A route that also had composite `max_resolution` would record the composite intermediate as the "original" and resample twice (BICUBIC, then LANCZOS).
- No profile combines the two. Recommendation: refuse the combination at load (B2c).

**P3-6: the pinned pipeline center-crops multiple references.**
- `Flux2ImageProcessor._resize_and_crop` (`diffusers/.../flux2/image_processor.py:125-153`) is a pure center crop, applied in `preprocess(..., resize_mode="crop")`.
- References of a different size are therefore cropped, or black-padded if smaller, to the first reference's size rather than resized.
- The cap does not change this. The record and `docs/editors.md` do not mention it, and it belongs in the N032 addendum the implementer proposed.
- The audit row calls LANCZOS "the pinned pipeline's own reference-resize filter". For list input that branch never runs, so LANCZOS is the filter the pipeline would use, not one it applies.

**P3-7: gaps in the configuration audit, fixed or completed by QA.**
- The LANCZOS row cited tests that did not pin the filter (mutant `cap_filter_bicubic` survived).
- The "client refusal" row cited `test_reference_above_the_route_cap_is_downscaled_before_transport`. The pipeline downscales first, so that test never reaches the adapter's refusal (mutant `client_cap_refusal_dropped` survived).
- The capacity-one evidence model was tested only through the driver.
- Retained literals were not listed row by row. The addendum below lists them.

**P3-8: a new load-dependent flake.**
- The first QA full run failed `test_knowledge_index.py::test_close_cancels_build_and_drains_embedding_within_configured_bound` (`KnowledgeApiError`, bounded cancellation under load).
- It passes alone (48 passed) and in the second full run. The file is untouched by this task.
- The test is not in decision 62's list. Recommendation: the PM adds it to that CPU-only task.

**Documentation defect, fixed:** `configs/README.md` said the vLLM-Omni cap downscales each reference before upload.
- In fact `max_input_pixels` is also 1,048,576, and the reference geometry preflight (`correction_pipeline.py:447-453`) runs before `_cap_references` (`:695`).
- A larger reference is therefore refused and the candidate policy advances. The example profiles' own comments were already correct.

### Notes for WP12-B2c (decision 59)

- **The cap is not yet effective on any ordered tracked correction route.** This is informational; decision 59 covers it.
  - On vLLM-Omni it is inert (see the documentation defect above).
  - In r1-private the capped route `flux2-klein-images-edit` is unordered and holds a placeholder digest. The ordered `flux2-klein` route is `project_editor_v1` (`r1-private-flux-evaluation.example.yaml:776`). Production correction refuses that protocol (`correction_production.py:206-216`), and the cap exists only on `openai_images_edit` executors (`openai_images_correction_route.py:227-230`).
  - The HTTP qualification harness sends full-size references. That is the 7,272 MiB run.
- **What B2c must add:**
  - a listener-side per-reference refusal;
  - a downscale in the harness and client on the path it actually qualifies;
  - a decision on whether vLLM-Omni should downscale, which means capping before the geometry preflight, or keep refusing.
- **Also for B2c:**
  - P3-5: refuse the cap combined with composite `max_resolution`.
  - P3-3: make the cap key required.
  - P3-6: record the center-crop.
  - P3-2: the vLLM-Omni token behaviour, if that route is taken forward.

### Implementation of the approved decisions (decision 61)

- **No cap in `dev.yaml`:** config refuses a cap on a route without references (`test_projection_and_cap_are_refused_where_they_do_not_apply`). Implemented as described.
- **900 s Qwen 2048 deadline:**
  - It is validated with `le=3600` and startup plus deadline at most 3,600 s. The route timeout (1,080 s) must cover it.
  - Tests cover the 600 s override and the 1,000 s and 3,500 s failures.
  - The live generation took 672 s, inside the per-generation bound.
- **Two reserved uvicorn slots:**
  - `CAPACITY_ONE_LISTENER_RESERVED_SLOTS = 2` (`managed_service_server.py:48`).
  - The real-loopback test shows one slot gives uvicorn's 503 on the held status read. Mutant `reserved_slots_single` is killed.
  - Informational: a third simultaneous connection still gets uvicorn's 503, not 429. That is outside the qualified shape.

### Fixes made by QA

No source file or profile was changed.

- **`configs/README.md`:**
  - Corrected the vLLM-Omni cap sentence (the documentation defect above).
  - Added two bullets: the preflight runs before the cap, and the cap exists only on `openai_images_edit` bindings (not on the r1-private `project_editor_v1` route).
- **`tests/unit/test_reference_downscale.py`:**
  - Added the boundary row `((1_000, 1_000), 1_000_000, 16, (1_000, 1_000))`.
  - Added `test_downscale_resamples_with_lanczos_like_the_pinned_pipeline`, which checks LANCZOS pixel for pixel and differs from BICUBIC and BILINEAR.
- **`tests/unit/test_openai_images_editor.py`:**
  - Added `test_evidence_binds_the_capacity_rejection_to_the_concurrency_mode`: the evidence model's capacity-one and overlap checks, and that a capacity-one endpoint advertises no concurrency evidence.
  - Added `test_reference_above_the_client_cap_is_refused_before_transport`: an 11-pixel cap refuses with `openai_images_reference_too_large` (status `FAILED`) and sends nothing; a 12-pixel cap sends.
- **`tests/unit/test_images_edit_capacity_one_qualification.py`:** added `test_a_429_after_the_held_edit_finished_is_not_a_capacity_refusal`. It waits on a thread join, not a wall-clock sleep.

### Configuration audit addendum (retained literals)

| Literal | Location | Classification | Test |
|---|---|---|---|
| `_MAX_PROMPT_UTF8_BYTES = 262_144` | `flux_reference_prompt.py:31` | safety-bound (parser bound before tokenization) | existing projection tests |
| Compact projection text and ordinal offset 2 | `flux_reference_prompt.py` | protocol-bound (`flux_reference_compact_v1`, bound in evidence) | `test_projection_renders_every_binding_in_reference_order`; 3 QA mutants killed |
| `FLUX_REFERENCE_MAX_PIXELS = 1_048_576` | `config.py:2248` | artifact-bound (reference area of the pinned pipeline) | `[1048577]` failure row |
| LANCZOS resample | `reference_downscale.py` | artifact-bound (the filter the pinned pipeline would use; see P3-6) | QA LANCZOS test; mutant `cap_filter_bicubic` killed |
| `_PNG_COMPRESS_LEVEL = 6` | `reference_downscale.py:48` | protocol-bound (lossless; changes bytes, not pixels; sent digest recorded) | deterministic-PNG test |
| `_SENT_IMAGE_SUFFIX = ".sent"`, `REFERENCE_DOWNSCALE_UNSUPPORTED` | `reference_downscale.py:43-45` | protocol-bound (identifier suffix and reason code) | provenance and refusal tests |
| `QWEN21_SINGLE_REQUEST_PREFIX` | `qwen21_capacity_one.py:52` | protocol-bound (package-identity prefix) | `test_qwen21_capacity_one.py` |
| `LISTENER_RESERVED_SLOTS = 1`, `CAPACITY_ONE_LISTENER_RESERVED_SLOTS = 2` | `managed_service_server.py:47-48` | protocol-bound (approved, decision 61) | reserved-slot tests; mutant killed |
| `OVERLOADED_STATUS = 429`, `OVERLOADED_CODE`, `HELD_CASE`, `REJECTION_CASE`, `_REQUIRED_CASES` | `images_edit_capacity_one_qualification.py:86-96` | protocol-bound | capacity-one driver tests |
| `REPORT_SCHEMA_VERSION`, `REPORT_TEST` | `images_edit_capacity_one_qualification.py:83-84`, `images_edit_qualification.py:172-173` | protocol-bound | report round-trip tests |
| `_REFERENCE_CASE*` probe content | `images_edit_qualification.py:194-197` | protocol-bound (qualification probe content, hashed in the report) | served qualification tests |
| `reference_max_pixels` default `None` | `openai_images_editor.py:349`, `config.py:2307` | configurable with a source default (P3-3) | refusal and requirement tests |

### Gates

| Gate | Command | Result |
|---|---|---|
| Full CPU suite, run 1 (before the QA test additions) | `.tmp/qa-wp12b2b/full_suite.ps1` (pytest `--cov=image_correction --cov-fail-under=86.77`, `TEMP`/`TMP` under `.tmp/qa-wp12b2b/os-temp`) | 4,429 passed, 28 skipped, 1 failed (P3-8 flake), 87.35 %, 1,157 s |
| Full CPU suite, run 2 (after all QA edits) | same, log `.tmp/qa-wp12b2b/full-suite-2.log` | **4,435 passed, 28 skipped, 0 failed**, 1 warning, coverage **87.34 %** (gate 86.77 %), 463.7 s |
| Lint | `ruff check src tests scripts`; `ruff format --check src tests scripts` | clean; 334 files formatted |
| flake8 | `flake8 src tests` | clean |
| Types | bare `mypy` | clean, 143 source files |
| Whitespace | `git diff --check` | clean |
| Line endings | `.tmp/qa-wp12b2b/qa_lf.py` (changed and new files, including this record) | 42 of 42 LF, one final newline, no trailing blanks |
| Profiles | `.tmp/wp12b2b/load_profiles.py` | 51 of 51 load |
| GPU and processes | `nvidia-smi` | 0 MiB, no compute process; no QA Python process left |

### Mutants

- **Harness:** `.tmp/qa-wp12b2b/qa_mutants.py` via `run_qa_mutants.ps1`.
  - Each mutant runs on a fresh copy under `.tmp/qa-wp12b2b/mut`, with `-o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/qa-wp12b2b/mut/src`.
  - A mandatory import-origin test asserts `image_correction` is imported from the copy.
  - Thirteen targeted test files run with `-x`. The root-venv CLI launcher test is deselected, because it cannot pass in a copy.
- **Baseline:** 384 passed before the QA tests; 388 passed after.
- **Result:** 24 of 24 killed after the QA tests. Six survived the first pass.

| Mutant | First pass | After QA tests | Killing test |
|---|---|---|---|
| `cap_boundary_strict` | survived | killed | new boundary row |
| `cap_filter_bicubic` | survived | killed | `test_downscale_resamples_with_lanczos_like_the_pinned_pipeline` |
| `client_cap_refusal_dropped` | survived | killed | `test_reference_above_the_client_cap_is_refused_before_transport` |
| `evidence_rejection_unchecked` | survived | killed | `test_evidence_binds_the_capacity_rejection_to_the_concurrency_mode` |
| `overlap_rejection_unchecked` | survived | killed | same |
| `capacity_one_advertises_overlap` | survived | killed | same |
| `rejection_after_hold_accepted` | invalid (its copy held an intermediate QA test), then survived | killed | `test_a_429_after_the_held_edit_finished_is_not_a_capacity_refusal` |
| the other 17 | killed | – | – |

The 17 already killed:
- **Reference cap and provenance:** `cap_rgba_dropped`, `sent_references_unbound`, `sent_references_not_attached`, `driver_cap_ignored`.
- **Settings:** `settings_cap_range_unchecked`, `settings_qwen_cap_allowed`.
- **Capacity-one config and binding:** `binding_capacity_unbound`, `capacity_one_references_allowed`, `capacity_one_window_allowed`, `config_capacity_evidence_unbound`, `capacity_one_base_references_allowed`.
- **Capacity-one driver and listener:** `capacity_one_completed_unchecked`, `served_capacity_unchecked`, `reserved_slots_single`.
- **Prompt projection:** `projection_forbidden_dropped`, `projection_keep_dropped`, `projection_ordinals_shifted`.

### Not verified by QA

- Any live GPU run, re-run of a report, or visual review of candidates. QA judged images only through the recorded hashes and metrics.
- vLLM-Omni behaviour (P3-2) and SGLang; Linux, multi-GPU and H200.
- The implementer's seven mutants (not re-run). QA's 24 cover the same areas and more.
- The WP4 r1-private HTTP report and the VLM manifest (both stale by design).

### Handoff

#### Current status

`REVIEWING` complete, verdict PASS WITH FIXES. Ready for the PM to commit.

- Nothing is committed.
- The GPU is at 0 MiB and no QA process is running.
- The r1-private FLUX three-reference route stays `BLOCKED` until WP12-B2c (decision 59).

#### What was already done

- Every digest and hash scope was recomputed; the evidence is current.
- Fail-closed cases were built, and the route was checked for silent serialization.
- 24 QA mutants run on isolated copies, all killed after four QA test additions.
- One `configs/README.md` correction.
- Two full CPU suite runs, with the second clean.
- All gates listed above.

#### What the next agent must do

- **PM:**
  - Commit the B2b change set, including the QA test and README edits.
  - Add `test_knowledge_index`'s bounded-cancellation test to decision 62's flaky-tests task (P3-8).
  - Decide P3-1: quarantine or mark the never-bind diagnostics.
- **WP12-B2c:** handle the items in "Notes for WP12-B2c", plus the N032 addendum (P3-6).
- **Before any vLLM-Omni FLUX reference route is qualified:** P3-2.
- **Later:** the VLM re-qualification (its manifest hashes `config.py`), when the PM schedules it.

#### What must not be repeated

- Do not re-verify the bindings, hash scopes, token counts or diffusers list behaviour recorded above; re-check only after files change.
- Do not re-run the r1-private three-reference HTTP run with full-size references.
- Do not raise decision 61's approved choices as findings.
- Do not run mutants in place. Use a fresh copy with an import-origin assertion.
