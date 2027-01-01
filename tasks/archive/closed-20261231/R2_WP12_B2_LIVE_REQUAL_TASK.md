> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP12-B2: FLUX.2 Klein and Qwen-Image-2.1 live re-qualification

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP12-B2, live re-qualification of FLUX.2 Klein and Qwen-Image-2.1 (base, service concurrency, private HTTP and the served `POST /v1/images/edits` endpoint), plus the WeeLLM extension of the served-endpoint driver (the WP12-B2 brief in [R2 WP12](R2_WP12_INDEPENDENT_SERVICES_TASK.md)).
- **Responsible role:** AI Engineer and Developer (delegated implementer and live runner).
- **Task difficulty and assigned model:** hard. Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`.
- **Reasoning effort and reason:** xhigh. The task edits the evidence-hashed served-endpoint driver and the Images Edit evidence schema, and re-qualifies two WeeLLM backends whose evidence binds `config.py`, `editor_service.py` and the driver bytes.
- **Preloaded skills:** `gpu-live-run`, `config-audit`, `handoff-report`.
- **Objective:**
  - Extend `src/image_correction/images_edit_qualification.py` to the WeeLLM FLUX.2 Klein and Qwen-Image-2.1 listeners: WeeLLM runtime identity, ordered references uploaded as bytes, the source-size canvas, maskless (Qwen) and native-mask (FLUX) refusals and edits, and concurrent micro-batched rounds whose candidates are now locality-checked.
  - Record the listener's WeeLLM budgets in the Images Edit capability evidence and check them on the correction side.
  - Produce and bind live evidence for FLUX.2 Klein (dev route, and the three-reference evaluation route at 1536x1024) and Qwen-Image-2.1 (the largest size that fits the 8 GB profile), then re-run the SDXL served qualification once on the final driver.
  - Size each WeeLLM batch window from measured served-HTTP arrival gaps.
  - Make the flaky `test_serial_rounds_are_measured_but_never_qualify` deterministic.
- **Current status:** see the completion report below.
- **What was already done:**
  - B1 added the served-endpoint driver for SDXL only, with a known gap: round candidates were not locality-checked.
  - WP5 and WP4 established the FLUX and Qwen base, service and private HTTP procedures.
  - All FLUX.2 and Qwen-Image evidence is stale (A2, the WeeLLM pin bump, the `config.py` edits) and must never be re-bound.
- **Scope and affected files:**
  - Code: `images_edit_qualification.py` (driver), `openai_images_editor.py` (evidence schema), `external_openai_services.py` (correction-side budget check).
  - Tests: `tests/unit/test_images_edit_qualification.py` and the evidence fixtures in the Images Edit client tests.
  - Profiles: `configs/dev.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, and the ignored `configs/evaluation/{r1-claude-greedy,r1-qwen-5120-c06,r1-qwen-official-vl-c06,r2-wp3-tags-mug-no-cloud}.local.yaml`.
  - Evidence: new, ignored `runs/r2-wp12b2/`.
  - Documentation: `docs/editors.md`, `configs/README.md`, `implementation-notes.md`, this record.
- **Expected output:** passing `gpu_live` reports, bound digests, measured arrival gaps with the chosen windows, this record and a handoff.
- **Acceptance criteria:**
  - Live base, service and served HTTP evidence for FLUX.2 Klein and Qwen-Image-2.1, bound and recomputable against HEAD.
  - The round-candidate locality check is live.
  - Full CPU suite with coverage of at least 86.77 %, and `ruff check`, `ruff format --check`, `flake8` and `mypy` clean.
  - GPU at baseline, and no process left running.
- **Constraints and security cautions:**
  - `.venv` only. `TEMP`/`TMP` under `.tmp/wp12b2/os-temp`. `CUDA_VISIBLE_DEVICES` is never exported.
  - One heavy model at a time: FLUX, then Qwen-Image, then the SDXL served re-run. Record `nvidia-smi` before each heavy step. Never stop another project's process.
  - No pytest while a live run holds the GPU. Mutants only on an isolated copy under `.tmp/wp12b2/`.
  - `.secrets/` is never read. No cloud or paid call. No commit.
  - No heredoc, here-string or `sed -i`. `config.py` is not edited (it would stale the VLM manifest `af347642…`).
- **What must not be repeated:** re-binding stale reports; writing evidence by hand; claiming an edit is correct from an HTTP 200; labelling Qwen-Image `unsupported`.

### Design decisions (implementer, pending PM review)

- **The fixed canvas.** A managed `editor-serve` serves only the source-size canvas (`CanvasRequest(mode=SOURCE_SIZE)` in `images_edit_endpoint.py`). The driver proves it with a `size_mismatch` refusal and by checking that every candidate, including maskless and reference edits, is a source-size PNG. A binding with `fixed_output_width/height` is still refused for a managed listener, because the endpoint refuses every size other than the source's.
- **References.** The operator passes the ordered reference PNGs (`--reference` and `--reference-sha256`, repeated). Their count must equal the binding's `max_reference_images`. One reference edit sends them as `image[]` bytes after the source, and a refusal probe sends one more than the listener advertises (`reference_limit_exceeded`). Concurrent rounds send no references, so the batching evidence stays comparable across routes and a two-item batch with three 1536x1024 references cannot exhaust the 8 GB profile.
- **Maskless routes (Qwen-Image).** Refusals: `model_mismatch`, `mask_unsupported` (a mask was sent), `size_mismatch` and `reference_limit_exceeded`. Edits and round candidates have no mask, so their check is that the candidate is a source-size PNG that differs from the source (overall MAE at least the base qualification's 0.5 edit floor).
- **Round-candidate locality.** On a native-mask route every round candidate must pass the same `require_mask_locality` bound as the single partial edit.
- **Listener budgets.** The capability evidence gains `managed_listener_budget` (the listener backend and its `weellm_vram_budget_gb`, `weellm_vram_reserve_gb`, `weellm_ram_budget_gb`, `weellm_prefetch` and `weellm_cache_to_ram`). It is required for a `weellm:` runtime label and null otherwise. The evidence revision moves to `openai_images_edit_probe_v3`, so a v2 file fails closed. When the correction profile also defines the managed listener behind a route's base URL, loading the route refuses evidence recorded with other budgets.

### Configuration impact

- **Evidence bindings (artifact-bound):**
  - FLUX `editor.local_services.flux2-klein.service.{capability,concurrency}_evidence_*` and `editor.services.flux2-klein.http_evidence_*` in `configs/dev.yaml`, `configs/flux2-klein-native-mask.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml` and the four ignored locals. The evaluation HTTP binding in the two examples is regenerated with its own run.
  - FLUX reference route in `configs/r1-private-flux-evaluation.example.yaml` (base, service and private HTTP).
  - Qwen `editor.local_services.qwen-image.service.*` and `editor.services.qwen-image.http_evidence_*` in `configs/dev.yaml` and the four locals.
  - `editor.openai_images_routes.{flux2-klein-images-edit,qwen-image-images-edit}.capability_evidence_*` in `configs/dev.yaml` (and the locals when they carry the routes), a new FLUX three-reference Images Edit route in `configs/r1-private-flux-evaluation.example.yaml`, and `sdxl-images-edit` after the SDXL served re-run.
  - `configs/linux-h200.yaml` keeps its fail-closed placeholders; the WP9 and WP10 per-run locals are historical and are not rebound.
  - Failure tests: an existing mismatched-digest test per binding kind plus a new mismatched-budget test.
- **Batch windows (configurable):** `editor.local_services.{flux2-klein,qwen-image}.batch_window_milliseconds` (`LocalEditorSettings`, `StrictInt` 0-1,000), sized from measured served-HTTP gaps; override test required.
- **Qwen-Image geometry and deadlines (configurable):** `source_max_side`, `source_max_pixels`, `request_deadline_seconds` and the matching `qwen-image-images-edit.request_timeout_seconds`, set to the largest size that fits the 8 GB profile (2048x2048 first). Override and failure tests required. The schema caps startup plus deadline at 3,600 s (`EDITOR_END_TO_END_LIMIT_SECONDS`), so the 2048x2048 attempt used the largest admissible deadline, 3,420 s with the 180 s startup. The final 1536x1024 profile uses 900 s and a 1,080 s route timeout (completion report).
- **WeeLLM budgets (configurable):** `weellm_vram_budget_gb`, `weellm_ram_budget_gb` only if an out-of-memory run needs them. `weellm_cache_to_ram` is `Literal[False]` in the schema; enabling it would need a `config.py` change, so it is out of scope and would be reported as a blocker instead. Outcome: unchanged at 6.0 / 1.0 / 16.0. The smallest admissible VRAM budget was probed and did not fit 2048x2048 batching (completion report).
- **Local correction budgets (configurable):** the four locals order Qwen third, so `correction.service.candidate_timeout_seconds` and `job_timeout_seconds` follow the Qwen end-to-end deadline.
- **FLUX reference route (configurable):** `r1-private-flux-evaluation.example.yaml` FLUX `source_max_side` 1536, `source_max_pixels` 1,572,864 and `max_total_reference_pixels` 4,718,592 (decision 4: three references at 1536x1024).
- **Driver inputs:** command arguments only (route, source, references and their SHA-256, output, prompt, seed, strength, rounds, poll). Every timeout comes from the listener and binding settings. No new profile key.
- **Evidence schema (protocol-bound):** `openai_images_edit_probe_v3` with `managed_listener_budget`.
- **Not affected:** `config.py`, model identity, device, dtype, steps, guidance, seeds in profiles, lifecycle settings.

## Completion report (2026-09-26)

Host: Windows 11, RTX 5070 Laptop GPU with 8,151 MiB, driver 616.92, `.venv` Python 3.12.10. WeeLLM runtime `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`; SDXL runtime revision `diffusers:e0118ade2f60234c41bacf40330a7e2f61108849`. Every live step logged `nvidia-smi` before and after to `runs/r2-wp12b2/logs/<step>.log`. Every step started and ended at 0 MiB with no compute process. All evidence is under the ignored `runs/r2-wp12b2/`. The hash-scoped sources (`images_edit_qualification.py`, `openai_images_editor.py`, `external_openai_services.py` and the rest of the snapshot in `.tmp/wp12b2/source-before-live.json`) did not change between the first live run and the end (`source_snapshot.py check`: `changed []`).

### Evidence and digests

| Evidence | Report | SHA-256 | Bound in | Key figures |
|---|---|---|---|---|
| FLUX base, dev | `flux-base-dev/flux2-qualification.json` | `e32d8264a55f5e2ca3b4d1935431fa442b3f679279e3c5ac65b7df9ff4027b5f` | dev, native-mask example (`local` and `local_services`), C06 example, 4 locals | 1536x1024; full 52.7 s, partial 49.3 s, empty 50.4 s; two-item batch 82.0 s; 6,110 MiB; child RSS 3,231,657,984 B |
| FLUX service, dev | `flux-service-dev/flux2-service-concurrency.json` | `6ac2ba3071c09fe88ad023acad21f669d4013823c95bd156f1ff0348d803bbb1` | same as base | 100 ms window; startup 60.2 s, inference 74.9 s |
| FLUX private HTTP, dev | `flux-http-dev/flux2-http-qualification.json` | `758e30c6e3f16d45688d518bca2198ef01830e6aea8d2766796344b9f4def0c4` | dev, 4 locals | one two-caller batch 92.3 s; 6,110 MiB |
| FLUX private HTTP, native-mask example | `flux-http-eval/flux2-http-qualification.json` | `1e65f37e4373a0678dac5d6299dfff1fd7e72fbf8976f1823ccce86d65fd33e2` | `flux2-klein-native-mask.example.yaml` | batch 89.1 s |
| FLUX private HTTP, C06 example | `flux-http-c06/flux2-http-qualification.json` | `63280745fff61148c0e57188ba6d78e754b47941f65bf9b7b2201611dc2ba04b` | `r1-c06-three-route-evaluation.example.yaml` | batch 89.5 s |
| FLUX served Images Edit, dev | `flux-images-edit-dev/images-edit-capability.json` (report `images-edit-qualification.json` `fe8925e90fa50e85bcefc50ec5f2c27eac375ed26e04f302ae75c0b68b94df86`) | `d4941070f1f1d721c67b4c242f4438b255f95caeb6bc3cc82db4db7bd8ac8d55` | dev `flux2-klein-images-edit` | 5 refusals; full 56.3 s, partial 55.8 s (MAE 85.6 inside, 2.53 outside), partial at strength 0.6 48.1 s (MAE 4.3 inside); 3 of 3 rounds batched, about 88.8 s each, every round candidate local; 6,114 MiB; RSS 3,372,621,824 B |
| FLUX base, reference route | `flux-base-reference/flux2-qualification.json` | `f682397f672d927df53e0b2affa2f7a7ef660a0e6d3ff4f212b5f4db6b199c52` | `r1-private-flux-evaluation.example.yaml` | 1536x1024; 6,110 MiB; RSS 3,231,301,632 B |
| FLUX service, reference route | `flux-service-reference/flux2-service-concurrency.json` | `694019e15d9602bfd14ac80a82802724af4c349d7b51a56a553a782a34686504` | same | 500 ms window; startup 13.8 s, inference 74.4 s |
| Qwen base, 1536x1024 | `qwen-base-1536x1024/qwen21-qualification.json` | `0171f57b94d698b5da8f2b2a84f10d7648aeeae6d1ccc1093efb9e7d74c9c9e8` | dev, 4 locals | startup 13.4 s, inference 251.9 s (about 12.6 s per step); 4,068 MiB; RSS 4,480,528,384 B; `prompt_too_long` refused before any child |
| Qwen service, 1536x1024 | `qwen-service-1536x1024/qwen21-service-concurrency.json` | `187aac8ef9e6da5690fcf1c277939bc8063cedebe1bf9d929e29fb0e0eda697b` | dev, 4 locals | 500 ms window; one two-request batch in 458.3 s (19.6 s per step); 5,802 MiB |
| Qwen private HTTP, dev | `qwen-http-dev/qwen21-http-qualification.json` | `278de5ce3db8b9bc9fd81af9ce45dfe647064a4d47a88092328c88264f3fb564` | dev, 4 locals | one two-caller batch 438.9 s; wrong capability rejected; 5,674 MiB; RSS 4,710,649,856 B |
| Qwen served Images Edit, dev | `qwen-images-edit-dev/images-edit-capability.json` (report `79becca4a4d352b21e0747e21dc1b17ba1ea3c9008983d48e6a029a927ff31f8`) | `ce4d4ae8091178ac8e69af627383fe7c39d4b7cdeee9a325372284a74fa72d06` | dev `qwen-image-images-edit` | 4 refusals; instruction edit 257.2 s with cold load (MAE 33.8); 2 of 2 rounds batched (424.7 and 425.8 s); round candidates byte-identical across rounds per seed; 5,332 MiB; RSS 4,762,116,096 B |
| SDXL served Images Edit, dev (decision 45: served only) | `sdxl-images-edit/images-edit-capability.json` (report `e6d3bccf9b4d73e37af6fb3ca352a770933fa002b1cdbd2b24f1e9042b4fa946`) | `c44fc12a4671c9e14e473c3cd126a32f3a8d3cf2bf9747ea604183495e719bf5` | dev `sdxl-images-edit` (replaces `6fe487ca…`) | 5 refusals; full 38.5 s, partial 34.8 s (MAE 6.8 inside, 1.5 outside), partial at strength 0.75 30.9 s; 5 of 5 rounds batched, 52.4-53.2 s; 7,254 MiB |

Not bound: `qwen-base-2048/qwen21-qualification.json` (`a57e8810dc6c154be62c8b1a79eb7da4fd7080ee54991e60847d5615a73ebd71`, single-request 2048x2048 pass, see below), the failure records `qwen-service-2048/qwen21-service-concurrency-failure.json` and `flux-http-reference-failed-{1,2,3}/http-failure.json`, and the two diagnostic probe logs.

Inputs (`runs/r2-wp12b2/inputs/`): `qwen-source-2048x2048.png` `37f899378923ff3596618030e64c9c98c0b215bdc3362c01d1d5986bfd7fd748`, `qwen-source-1536x1024.png` `681b5748acf0f35b0ac098ac0d63e6fdf5168db5f35e1b7a916ed4da109a496d`, `qwen-source-1024x1024.png` `cc74774ef5fd67084f19e73b246f5574b8561a4bbd152c5dc71db67d273334fb` and `qwen-source-768x768.png` `e9b4890f1ee603d3e1d3df4f589a5f1fa89e9753e3d6a9c5dc842485a2accd4b` (the last two unused), plus three 1536x1024 FLUX references. The SDXL and FLUX source is `runs/e2e-white-mug-20260923/source.png` (`61188190fad1f43a4ced71ea9bf4f8c7caa63ca916ee90edbfca5f783b171eb9`).

Visual checks (implementer, not a quality review): the FLUX partial edit turns the mug blue inside the box. The Qwen base, service and served candidates recolour the mug cobalt blue, or red for the second service prompt, and keep the scene. The Qwen 2048x2048 base candidate is blue with faint vertical streaks.

### Qwen-Image-2.1 size result (decisions 28, 34, 50, 53)

- **2048x2048, one request: passed.** `qwen-base-2048`: 579.5 s inference, about 29 s per step, 5,878 MiB peak.
- **2048x2048, two-request batch: does not fit the 8 GB profile (memory thrash, hardware; decision 53).**
  - The service run on the 6.0 / 1.0 GB budget ran at 1,034.8 and 1,215.5 s per step and failed on its 3,420 s deadline after 3,516.6 s (`Flux2ServiceConcurrencyError`).
  - Its compute child held 7,779 MiB dedicated plus 974 MiB shared GPU memory (Windows `\GPU Process Memory(*)` counters, read only).
  - The decision-34 lever was then tried at its admissible minimum, as a watchdog-bounded diagnostic of two steps (`.tmp/wp12b2/diag_qwen_batch_probe.py`, log `logs/probe-qwen-2048-min.log`): `weellm_vram_budget_gb` 2.0 with 1.0 reserve, a 1 GiB streamer budget. It reserved 8,188-8,414 MiB (device 8,123 MiB used) and ran at 213.4 s per step, more than 3 times the 29 s single-request step.
  - Code inspection of the pinned streamer (`weellm/models/transformers/base_transformer_streamer.py`) explains it. `_global_vram_budget_gb` controls only block pinning, double-buffering and the eager block-0 seed. The batch's activations are not bounded by it.
  - `weellm_ram_budget_gb` sets host prefetch depth only. `weellm_cache_to_ram` is `Literal[False]` in `config.py`, a blocker that was not needed because it is a host-RAM lever.
- **1536x1024: fits and is qualified end to end.** A two-step probe on the unchanged 6.0 / 1.0 budget (`logs/probe-qwen-1536-default.log`) ran at 18.8-19.0 s per step with 5,552 MiB reserved. Base, service, private HTTP and served runs then passed. The batch step, 19.6 s, is about 1.6 times the 12.6 s single step. 1024x1024 and 768x768 were therefore not needed.
- **Effective 8 GB topology.** The profiles run Qwen at 1536x1024 with batch 2 (`source_max_side` 1536, `source_max_pixels` 1,572,864). 2048x2048 is recorded as qualified for a single request only, with unbound evidence, and as not fitting the 8 GB profile for concurrency. It is left for the H200. The model is not labelled unsupported. No capacity-1 2048x2048 listener is configured; adding one is a PM decision (it would need its own base, service and served evidence).
- **Not a WeeLLM bug (decision 51 does not apply):** the single request is correct at 2048, and the batch is limited by device memory.

### Windows and measured gaps

Admission gaps come from `service-info` `recent_batches` and are timed by Windows `time.monotonic`, which ticks every 15.625 ms.

| Listener | Window | Served gaps (ms) | Rounds batched | Reason for the value |
|---|---|---|---|---|
| SDXL (dev, B1 value) | 100 ms | 16, 16, 16, 16, 16 | 5 of 5 | unchanged from WP12-B1 |
| FLUX.2 Klein, dev, locals, native-mask and C06 examples | 100 ms | 31, 16, 15 | 3 of 3 | about 3 times the largest gap; under 0.2 % of a 50-90 s edit |
| Qwen-Image-2.1, dev and locals | 500 ms | 32, 0 | 2 of 2 | about 0.1 % of a 250-430 s edit; room for slower correction callers |
| FLUX reference route (`r1-private-flux-evaluation.example.yaml`) | 500 ms | not measured | not run | provisional; its served run is blocked (below) |

The windows were set before the runs, because `batch_window_milliseconds` is hashed into the service evidence. The measured gaps confirm them.

### Blocked: FLUX.2 Klein three-reference HTTP (decision 4)

- The private HTTP reference request failed three times (`flux-http-reference-failed-{1,2,3}/`), with `EditorClientError: External editor instruction exceeds its token budget` before compute. The service refused it as `prompt_too_long`.
- Diagnostic (`.tmp/wp12b2/diag_reference_tokens.py`, pinned Qwen3 tokenizer and chat template, offline): the V06 compiled instruction for this route counts 482, 552 and 622 tokens for 1, 2 and 3 references. The pinned limit is `FLUX2_MAX_SEQUENCE_LENGTH = 512` (artifact-bound), so only one reference fits.
- The private HTTP gate keeps `editor-serve` from starting that listener, so the served three-reference run was not run.
- `r1-private-flux-evaluation.example.yaml` binds the new base and service reports. Its HTTP binding still names the stale WP4 report (`5a55d7d4…`), so the listener does not compose, and its `flux2-klein-images-edit` route keeps the all-zero placeholder. Its 500 ms window is unvalidated.
- This is a prompt-length product limit, not a WeeLLM defect. A shorter reference instruction or a different reference count needs a PM or user decision.

### Decisions taken (implementer, pending PM review)

1. **Local profiles synced with dev.** The four ignored locals gained dev's listener `images_edit` blocks: FLUX with `openai_alpha` and `[seed, strength]`, Qwen with `none` and `[seed]`. The FLUX HTTP `configuration_sha256` covers the listener block, and dev's HTTP report could not bind otherwise.
2. **C06 has its own HTTP run.** The C06 listener serves no Images Edit endpoint, so its route identity differs from the native-mask example.
3. **Windows chosen before measuring** (above).
4. **Qwen deadlines.** 2048x2048 used the schema's largest admissible deadline, 3,420 s. The final 1536x1024 profile uses `request_deadline_seconds: 900` (about 2 times the measured 425-460 s batch) and a 1,080 s route timeout. The locals use `candidate_timeout_seconds: 1400` (300 s + 1,080 s + 20 s) and `job_timeout_seconds: 4500` (240 s + 3 x 1,400 s + a 60 s margin). Their earlier values were 1,100 s and 3,600 s.
5. **SDXL served prompt.** The re-run used the FLUX prompt "Paint the mug cobalt blue." (`78010bc4…`), with seed 20260926, strength 0.75 and 5 rounds. B1's prompt digest was `d1a48c41…` and its text is not recorded, so the prompt differs from B1.
6. **Flaky B1 test** (added scope): `test_serial_rounds_are_measured_but_never_qualify` is serial by configuration (batch size one), not by arrival timing (`implementation-notes.md`).

### Configuration audit

| Value or behavior | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| FLUX listener batch window 10 -> 100 ms | `editor.local_services.flux2-klein.batch_window_milliseconds` (`editor.local` in the native-mask example) | `StrictInt` 0-1,000 (`LocalEditorSettings`) | dev, native-mask and C06 examples, 4 locals | `test_weellm_batch_windows_load_through_the_yaml_loader[flux2-klein-100-250]` (YAML loader to service config); invalid values: `test_sdxl_batch_window_invalid_values_fail_through_the_yaml_loader` (same field) | configurable |
| Qwen listener batch window 10 -> 500 ms | `editor.local_services.qwen-image.batch_window_milliseconds` | same | dev, 4 locals | `test_weellm_batch_windows_load_through_the_yaml_loader[qwen-image-500-750]` | configurable |
| FLUX reference listener window 500 ms (provisional) | same key in `r1-private-flux-evaluation.example.yaml` | same | that example | same validator; profile loads (`load_all_profiles.py`) | configurable |
| Qwen geometry 1024/1,048,576 -> 1536/1,572,864 | `editor.local_services.qwen-image.source_max_side`, `.source_max_pixels` | schema bounds plus `Qwen21BackendConfig`; the base qualification refuses a source that does not reach both limits | dev, 4 locals | `test_qwen_geometry_and_deadline_overrides_load_through_the_yaml_loader` (1024 reaches the backend config); `test_qwen_geometry_and_deadline_failures_are_refused_at_load[...source_max_side]` (8,193 refused); `test_base_runner_rejects_invalid_inputs_before_any_child` ("geometry ceiling") and `test_report_file_validators_fail_closed_on_stale_or_foreign_evidence` ("geometry exceeds") in `test_qwen21_qualification.py` | configurable |
| Qwen request deadline 600 -> 900 s | `editor.local_services.qwen-image.request_deadline_seconds` | `le=3600`; startup plus deadline at most 3,600 s; the binding timeout must cover it | dev, 4 locals | override 600 in the YAML test; failures 1,000 s ("timeout undercuts its managed editor") and 3,500 s ("startup plus request deadline exceeds 3600"); `test_dev_profile_defines_qwen_outside_the_production_order` asserts 900 | configurable |
| Qwen Images Edit route timeout 780 -> 1,080 s | `editor.openai_images_routes.qwen-image-images-edit.request_timeout_seconds` | `le=3600`; must cover the listener end to end | dev | override 780 in the YAML test; `test_candidate_budget_must_cover_the_slowest_editor_route` (undercut failure) | configurable |
| Locals' candidate and job budgets 1,100/3,600 -> 1,400/4,500 s | `correction.service.candidate_timeout_seconds`, `.job_timeout_seconds` | load-time budget rules | 4 locals; the README recipe for dev | `test_candidate_budget_must_cover_the_slowest_editor_route` and `test_job_budget_must_cover_every_ordered_candidate_stage` (both one second short fails); `load_all_profiles.py` | configurable |
| FLUX reference geometry 1536/1,572,864 and reference pixels 4,718,592 (decision 4) | `r1-private-flux-evaluation.example.yaml` FLUX listener | schema plus base-report geometry check | that example | `test_flux2_multireference.py` asserts 3 x 1536 x 1024; the base report binds 1536x1024 | configurable |
| WeeLLM budgets 6.0 / 1.0 / 16.0, prefetch, `cache_to_ram` false | `weellm_*` keys of both WeeLLM listeners | schema bounds; recorded in `managed_listener_budget` and compared at route load | dev, examples, locals | `test_managed_route_refuses_evidence_recorded_with_other_listener_budgets`, `test_listener_budget_is_required_exactly_for_a_weellm_label` and `test_evidence_without_the_budget_key_fails_closed` (`test_external_openai_services.py`); `test_live_runner_publishes_weellm_evidence_with_the_listener_budget` (`test_images_edit_qualification.py`) | configurable, unchanged (the 2.0 GB value was a diagnostic argument only) |
| Evidence bindings (every path and digest in the tables above) | `*.service.{capability,concurrency}_evidence_*`, `editor.services.*.http_evidence_*`, `editor.openai_images_routes.*.capability_evidence_*` | SHA-256 recomputed at load; report identity checks | dev, 3 examples, 4 locals | `test_bound_served_evidence_refuses_a_mismatched_digest[sdxl, flux2-klein, qwen-image]`, `test_serve_editor_refuses_qwen_without_current_evidence`, `_LIVE_BOUND_ROUTES` in `test_editor_route_profiles.py`, `test_openai_images_evidence_rejects_hash_and_size_before_parse` | artifact-bound |
| `managed_listener_budget` in `openai_images_edit_probe_v3` | evidence schema | required exactly for a `weellm:` label | produced by every WeeLLM served run | `test_weellm_evidence_records_the_listener_budget`, `test_listener_budget_is_required_exactly_for_a_weellm_label`; mutants `evidence_budget_presence_unchecked` and `listener_budget_unchecked_at_route_load` killed | protocol-bound |
| Driver constants: `OVERFLOW_REFERENCE_SIDE = 16`, `PARTIAL_MARGIN_DIVISOR = 4`, the reused `_EDIT_REGION_MIN_MAE` floor, budget bounds 1-64 / 0-16 / 4-512 GB | `images_edit_qualification.py`, `openai_images_editor.py` | not user settings | none | driver unit tests | test-fixture (`OVERFLOW_REFERENCE_SIDE`, `PARTIAL_MARGIN_DIVISOR`), artifact-bound (the SDXL base floor), protocol-bound (budget bounds mirror the schema) |
| FLUX text-encoder limit 512 tokens | `FLUX2_MAX_SEQUENCE_LENGTH` | refuses `prompt_too_long` | none | `test_prompt_limit_boundary_matches_the_pinned_flux_tokenizer`, `test_prompt_limit_needs_a_usable_tokenizer` (`test_flux2_editor.py`) | artifact-bound (unchanged; the cause of the reference block) |

No runtime source changed in the live phase; the retained-literal audit of the WP12-B2 code changes is unchanged.

### Commands and results

Live steps, each through `.tmp/wp12b2/run_step.ps1` (`.venv\Scripts\python.exe`, `TEMP`/`TMP` under `.tmp/wp12b2/os-temp`, never `CUDA_VISIBLE_DEVICES`) and detached with `Start-Process` plus a bounded `Wait-Process`:

- `python -m image_correction flux2-live-qualification`, `flux2-service-qualification` and `flux2-http-qualification` for the dev, evaluation, C06 and reference routes: passed, except the reference HTTP run (blocked above).
- `python -m image_correction.images_edit_qualification --route-id flux2-klein-images-edit ... --strength 0.6 --concurrent-rounds 3`: passed.
- `python -m image_correction qwen21-live-qualification` at 2048x2048: passed, not bound. `qwen21-service-qualification` at 2048x2048: failed (thrash).
- `.tmp/wp12b2/diag_qwen_batch_probe.py`: at 2048x2048 with a 2.0 / 1.0 GB budget, stopped by the 540 s watchdog (exit 3). At 1536x1024 with 6.0 / 1.0 GB it passed. Diagnostics only.
- At 1536x1024, `qwen21-live-qualification`, `qwen21-service-qualification`, `qwen21-http-qualification` and `images_edit_qualification --route-id qwen-image-images-edit --concurrent-rounds 2`: all passed.
- `images_edit_qualification --route-id sdxl-images-edit --strength 0.75 --concurrent-rounds 5`: passed.

CPU verification after the live phase:

- `.tmp/wp12b2/check_composition.py` on dev, the three examples and the four locals: every listener and route composes, except the blocked `r1-private` FLUX listener and its placeholder route.
- `.tmp/wp12b2/verify_bindings.py` on the same eight profiles: every bound digest recomputes (0 failures; one expected placeholder).
- `source_snapshot.py check`: `changed []`.
- Targeted tests (6 files): 230 passed.
- `ruff check src tests scripts`, `ruff format --check src tests scripts`, `flake8 src tests` and bare `mypy` (139 files): clean.
- Full suite, profiles, `git diff --check` and mutants: see "Final gates".

### Final gates

These ran after the last live run, with the GPU idle.

- **Full CPU suite:** `pytest -q -p no:cacheprovider --cov=image_correction` gave 4,334 passed, 28 skipped and 1 known Starlette deprecation warning in 457.5 s. Branch coverage is 87.20 %, which meets the 86.77 % gate. Output: `.tmp/wp12b2/full-suite.txt`.
- **Profiles:** `.tmp/wp12b1/load_all_profiles.py` loaded 54. It failed 4, the known non-profiles: `sprint4-cases.yaml`, `wp9-canary-cases.local.yaml`, `wp9-diagnostic-cases.yaml` and `hosts/gpu-host.example.yaml`.
- **Whitespace and line endings:** `git diff --check` is clean. Every changed tracked file, this record and the four locals are LF-only with a final newline.
- **Mutants:** `.tmp/wp12b2/run_mutants.py` killed 10 of 10 on an isolated copy under `.tmp/wp12b2/mutants/work`, with a passing baseline. The copy is the tracked tree without `.secrets/`, plus the three bound served capability reports. Each run used `-o pythonpath=<copy>/src` and an origin test asserting that the copy was imported. The mutants:
  - round candidates skip the locality check;
  - any `server_pid` accepted;
  - a missing `server_pid` accepted;
  - listener budgets unchecked at route load;
  - the evidence budget's presence unchecked;
  - the evidence hash unchecked;
  - the window not reaching the service configuration;
  - the Qwen geometry not reaching the backend configuration;
  - a route-timeout undercut allowed;
  - the 3,600 s editor cap unchecked.

### Not run

- The FLUX three-reference private HTTP and served runs (blocked above).
- 1024x1024 and 768x768 Qwen runs: not needed, because 1536x1024 fits.
- The SDXL base and service re-runs (decision 45).
- `configs/qwen-image-2-1.example.yaml` (the one-reference Qwen route): its WP4 evidence is stale and outside this task.
- `configs/linux-h200.yaml`: keeps its fail-closed placeholders. The WP9 and WP10 per-run locals are historical and not rebound.
- Linux and multi-GPU live runs; any quality review beyond the implementer's visual checks.

## Handoff

### Current status

`REVIEWING`, pending independent QA. Nothing is committed. The GPU is at 0 MiB and no project process is running.

### What was already done

- The driver extension, round locality check, listener-budget evidence and flaky-test fix (code phase).
- Live FLUX dev, evaluation and C06 chains, the Qwen 1536x1024 chain and the SDXL served re-run, all bound and recomputed.
- The Qwen size finding: 2048x2048 is single-request only.
- The FLUX three-reference block.
- Windows sized from the gaps.
- Documentation: `docs/editors.md`, `configs/README.md`, `implementation-notes.md`, `tasks/STATUS.md` and `tasks/LESSONS_LEARNED.md`.

### What the next agent must do

- Independent QA of the code, profiles, tests and this record.
- A PM or user decision on the FLUX three-reference prompt limit: shorten the V06 reference instruction, allow fewer references, or accept that the route is blocked.
- A decision on a capacity-1 2048x2048 Qwen listener (optional).
- The PM commits after QA. WP8 runs Qwen-Image at 1536x1024 (decision 46).

### What must not be repeated

- Do not re-run 2048x2048 Qwen batching on the 8 GB GPU: two runs, 3,516 s and 540 s, both thrashed.
- Do not re-bind the stale WP4 or WP5 reports.
- Do not retry the three-reference FLUX HTTP run without a prompt change, because it fails deterministically at 622 tokens.
- Do not re-run the SDXL base or service (decision 45).

### Lessons learned

Both lessons were appended to `tasks/LESSONS_LEARNED.md` in this change set.
- **PowerShell 5.1 ends a live-run wrapper on the first native stderr line.**
  - Symptom: the wrapper died when the Python child wrote to stderr.
  - Root cause: `$ErrorActionPreference = "Stop"` turns native stderr into a terminating error.
  - Prevention: the wrapper keeps `Continue` around native calls and checks `$LASTEXITCODE`.
- **Windows VRAM oversubscription shows up as a slowdown, not an out-of-memory error.**
  - Symptom: a batch of two at 2048x2048 ran about 40 times slower per step instead of failing.
  - Root cause: the WDDM driver pages VRAM into shared system memory.
  - Prevention: bound every heavy attempt (decision 53) and read the `\GPU Process Memory(*)\Shared Usage` counter.

## Independent QA (agent review under user delegation)

- **Reviewer:** Claude Code, Claude Opus 5.5, dispatched as `general-purpose` with `model: opus` and following `.claude/agents/opus-qa-high.md` (effort high). The preloaded review skill could not load because Bash is broken in this session, so its intent was applied by hand with PowerShell `git diff`. Date: 2026-09-27.
- **Scope:** the uncommitted diff against HEAD `ac0959c` and the ignored evidence under `runs/r2-wp12b2/`.
- **Verdict: PASS WITH FIXES.** The evidence is current and bound correctly, and the gates pass. QA added the missing audit rows below, one profile test and one documentation clarification. Two items need a user ruling before WP8 (P2-1 and P2-2).

### Independent verification

- **Digests (QA script `.tmp/qa-wp12b2/qa_bindings.py`):**
  - 73 evidence path and SHA-256 pairs were recomputed across `configs/dev.yaml`, the three examples and the four locals: 0 mismatches, 0 missing files. The one placeholder is the blocked `r1-private` `flux2-klein-images-edit` route.
  - Every listener, including `editor.local`, composed through the project's own loaders, and so did every Images Edit route. The only failures are the two documented `r1-private` FLUX items: the stale HTTP binding (`FLUX HTTP qualification is unavailable`) and the placeholder route.
  - The three served capability reports' `report_sha256` values equal the report files' hashes. The input hashes match the completion report.
- **Hash scopes (`.tmp/qa-wp12b2/check_impl_hashes.py`):** every implementation hash recorded in the B2 reports equals the current working-tree bytes. That covers:
  - `flux2_smoke`, the FLUX service scope and `flux2_private_http.implementation_sha256()`;
  - the Qwen base, service and HTTP scopes;
  - `images_edit_qualification.implementation_sha256()` and all 15 per-file digests.

  No hashed source changed after the first live run: the last `src/` write was at 19:35, and the first report was written at 20:22. No evidence is stale.
- **VLM manifest `af347642…`:** none of `wp10_vlm_live_requalification.IMPLEMENTATION_SOURCES` changed (`config.py` is not in the diff). All 17 implementation and profile hashes in the manifest recompute (`.tmp/qa-wp12b2/check_vlm_manifest.py`), so the manifest is **not stale**.
- **Locality check (`.tmp/qa-wp12b2/locality_probe.py`, the real `check_candidate`):** it is real.
  - It refuses a whole-canvas repaint and an inside edit plus a repainted top band.
  - It refuses an unchanged maskless candidate.
  - It accepts an inside-only edit.
  - The inverted test `test_round_candidates_are_locality_checked` fails a round candidate whose outside MAE is above 12.
  - Limit: see P3-1.
- **Flaky test:** `test_serial_rounds_are_measured_but_never_qualify` is serial by `max_batch_size: 1`, not by timing. It passed 15 of 15 repeated runs, together with the locality and real-endpoint tests.
- **Claims against recorded evidence:**
  - **FLUX served:** gaps 31/16/15 ms, 3 of 3 rounds batched at 88.7-88.9 s. Every round candidate had an outside MAE of about 2.55 and an inside MAE of 85.6-93.0. Peak 6,114 MiB.
  - **Qwen served:** gaps 32/0 ms, 2 of 2 batched at 424.7 and 425.8 s. Candidate MAE 33.8 and 30.1. Peak 5,332 MiB.
  - **SDXL served:** 16 ms gaps, 5 of 5 batched at 52.4-53.2 s. The largest outside MAE was 4.38.
  - **Qwen base:** 251.9 s at 1536x1024 and 579.5 s at 2048x2048, both 20 steps.
  - **Qwen service:** 458.3 s for the batch.
  - **Decision 53:** the 2048 probe was watchdog-bounded at 540 s, at 213.4 s per step. The thrash is recorded. The word `unsupported` is used only for refusal codes.
  - **GPU:** every step log shows 0 MiB before and after. GPU at 0 MiB now, with no project process.
- **Gates (main checkout, `.venv`, TEMP/TMP under `.tmp/qa-wp12b2/os-temp`, no `CUDA_VISIBLE_DEVICES`):**
  - **Full suite:** `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --cov=image_correction` gave 4,334 passed and 28 skipped, with 87.20 % branch coverage, which meets the 86.77 % gate. It ran before the QA test was added. After that, `tests/unit/test_editor_route_profiles.py` gave 29 passed.
  - **Static checks:** `ruff check src tests scripts`, `ruff format --check src tests scripts` (325 files), `flake8 src tests` and `mypy` (139 files) are clean. `git diff --check` is clean.
  - **Line endings:** all 27 changed or new files, including the four locals, are LF-only with a final newline.
  - **Profiles:** `.tmp/wp12b1/load_all_profiles.py` loaded 54. It failed 4, the known non-profiles.
- **Mutants (QA set, `.tmp/qa-wp12b2/qa_mutants.py`):** the isolated copy is under `.tmp/qa-wp12b2/mutants/work`. Each run used `-o pythonpath=<copy>/src`, and an origin test asserted that the copy's `src` was imported (it passed). The baseline passed. Result: 15 of 16 killed, on six test files.
  - Killed:
    - `visible_edit_unchecked`;
    - `served_reference_limit_unchecked`;
    - `observed_reference_count_unchecked`;
    - `binding_references_over_listener`;
    - `weellm_install_unverified`;
    - `references_sent_reversed`;
    - `reference_pixels_unchecked`;
    - `total_input_bytes_unchecked`;
    - `reference_png_unchecked`;
    - `maskless_mask_refusal_dropped`;
    - `weellm_listener_may_be_editor_local`;
    - `plan_runtime_label_unchecked`;
    - `budget_reserve_gap_unchecked`;
    - `budget_boundary_unchecked`;
    - `listener_lookup_inverted`.
  - Survived: `served_backend_id_unchecked` (see P3-6).

### Findings

- **P2-1: the Qwen size for WP8 is a user decision, not a settled fact.**
  - The handoff says "WP8 runs Qwen-Image at 1536x1024 (decision 46)".
  - Decision 46 asks for "the largest size WP12-B2 qualifies", and decision 53 keeps a single-request pass qualified at its size. 2048x2048 did pass as a single request (unbound).
  - Running WP8 at 2048 needs a capacity-1 listener. That conflicts with CLAUDE.md section 8 (every service must show non-sequential execution) unless the user approves it.
  - The implementer's choice, 1536x1024 with batch 2, is the conservative one. The user should confirm it or choose a capacity-1 2048 listener, which would need its own service and served evidence.
- **P2-2: the Qwen served run exceeded decision 53's 15-minute bound.**
  - `logs/qwen-images-edit-dev.log` records 1,175.3 s, about 19.6 minutes. Decision 53 predates this run: it cites the 3,516 s service run, and the later probe applied it.
  - The per-step time stayed healthy: 445.0 s of inference for 20 steps is about 22 s per step, under 3 x 12.6 s.
  - The implementer read the bound as applying to each batch attempt (the `LESSONS_LEARNED` wording). The user should rule whether "attempt" means one run or one batch.
  - The evidence stays valid either way, and it is not re-run.
- **P2-3: the Configuration audit was missing rows (CLAUDE.md section 5). Fixed** by the addendum below and a new test.
  - The table had no rows for three changes:
    - the new `r1-private` `openai_images_routes.flux2-klein-images-edit` binding and its `editor.services` entry;
    - the `images_edit` endpoint enabled on the `r1-private` listener and on the four locals;
    - the protocol-bound driver literals (`REPORT_SCHEMA_VERSION` v2, `_SERVED_BACKEND_IDS`, the added `weellm`/`gguf` runtime distributions).
  - The literal class "test-fixture" is not one of the six allowed classes.
- **P3-1: the round-candidate locality check is a mean bound, not pixel-exact.**
  - `require_mask_locality` (outside MAE at most 12) accepted an inside edit plus a 200x200 black patch outside the box, with an outside MAE of 6.24.
  - It is the SDXL base bound the brief asked for, and correction preservation comes from `deterministic_composite`. The claim "every round candidate local" means local under that bound.
  - Fixed: `docs/editors.md` now states the bound and its limit.
- **P3-2: some quoted measurements are not in persisted evidence.**
  - The 2048x2048 service thrash per-step times (1,034.8 and 1,215.5 s) and the 7,779/974 MiB `\GPU Process Memory` readings appear only in the documents and in STATUS decision 53. `qwen-service-2048/qwen21-service-concurrency-failure.json` records `error_reason: null` and no timing.
  - "19.6 s per step" for the 1536 batch is not derivable from the reports. Recorded figures: `last_inference_seconds` 445.0 s over 20 steps, about 22 s per step with encode and decode, a ratio of about 1.8 to the 12.6 s single step. The conclusion does not change.
  - The 482/552/622 token counts come from `.tmp/wp12b2/diag_reference_tokens.py`, and their output was not saved under `runs/`.
  - Recommendation: persist diagnostic outputs next to the failure record next time.
- **P3-3: the 2048 minimum-budget probe enforced only the total watchdog.** It enforced the 540 s total, not decision 53's per-step rule: the first step, 213 s, was already above 3 x 29 s, and the probe continued about 260 s more. Future probes should also stop on the first step over 3 times the single-request time.
- **P3-4: the historical WP9 and WP10 per-run locals now fail editor-route composition.** 18 `configs/evaluation/wp9-*` and `wp10-*` locals bind `openai_images_edit_probe_v2` SDXL evidence, which the v3 schema refuses. They are historical, and the VLM manifest's profile hashes are unaffected. The decision-52 VLM re-qualification must generate new per-run profiles from the current `dev.yaml` rather than reuse them.
- **P3-6: no test pins the served-backend check (`images_edit_qualification.py`, `run_images_edit_qualification`).** The check `capabilities.backend_id != _SERVED_BACKEND_IDS.get(...)` survives removal.
  - Other guards cover it in practice. A cross-runtime swap fails `verify_runtime_identity`. A FLUX/Qwen swap fails the evidence's `budget.backend != backend_id` check. The in-process endpoint also refuses the edit first: a QA attempt to reach the check gave `instruction edit failed with 400 invalid_request`, and that test was reverted.
  - It is defence in depth. A targeted unit test that feeds `run_images_edit_qualification` a stubbed exercise would pin it.
- **P3-5: the provisional 500 ms `r1-private` window is hashed into the new `flux-service-reference` report.** If a later measured window differs, that service report must be re-run too.

### User or PM decisions flagged

| Implementer decision | QA reading |
|---|---|
| Sync the four locals with dev's `images_edit` blocks | PM decision. It is consistent with user decision 9 and within the brief's local-profile scope. |
| Separate C06 HTTP run | Implementation detail; correct, because the route identity differs. |
| Different SDXL served prompt | Implementation detail. The B1 and B2 SDXL served results are not directly comparable. |
| No capacity-1 2048x2048 Qwen listener | **User decision** (P2-1): it decides the WP8 Qwen size. |
| Provisional `r1-private` 500 ms window | PM decision; see P3-5. The route is blocked anyway. |
| 15-minute bound applied per batch, not per run (implicit) | **User ruling** (P2-2). |
| FLUX three-reference prompt limit | Correctly escalated as `BLOCKED` for a user or PM decision. |

### Configuration audit addendum (QA)

| Value or behavior | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained-literal classification |
|---|---|---|---|---|---|
| New three-reference Images Edit binding (timeout 480 s, 3 references, concurrency 2, byte and pixel bounds, placeholder digest) and its evaluation-only `editor.services` entry | `r1-private-flux-evaluation.example.yaml` `editor.openai_images_routes.flux2-klein-images-edit`, `editor.services.flux2-klein-images-edit` | Binding bounds and timeout checked against the managed listener at load; the placeholder fails closed | that example | `test_reference_example_images_edit_route_fails_closed_until_bound` (QA; timeout 1 s under the listener end to end and concurrency above the listener both fail; the placeholder does not compose) | configurable; the digest is artifact-bound |
| `images_edit` endpoint enabled (`openai_alpha`, `[seed, strength]` for FLUX; `none`, `[seed]` for Qwen) | `editor.local_services.*.images_edit` in `r1-private` and the four locals | mask encoding must match the editor's mask capability; extension allowlist | `r1-private` example, four locals | `test_mask_encoding_must_match_the_editor_mask_capability`, `test_extension_fields_follow_the_route_allowlist`, `test_endpoint_is_absent_without_images_edit_settings` (`test_images_edit_endpoint.py`); the locals compose (QA `qa_bindings.py`) | configurable |
| `REPORT_SCHEMA_VERSION = images_edit_served_qualification_v2`, `_SERVED_BACKEND_IDS`, `weellm`/`gguf` in `_RUNTIME_DISTRIBUTIONS` | `images_edit_qualification.py` | not user settings | none | driver unit tests; mutant `served_backend_id_unchecked` | protocol-bound |
| `OVERFLOW_REFERENCE_SIDE = 16`, `PARTIAL_MARGIN_DIVISOR = 4` (reclassified from "test-fixture") | `images_edit_qualification.py` | not user settings: fixed probe geometry of the live qualification | none | driver unit tests | protocol-bound (qualification probe geometry) |

### QA changes

- `tests/unit/test_editor_route_profiles.py`: added `test_reference_example_images_edit_route_fails_closed_until_bound`.
- `docs/editors.md`: the served-driver list now states that "local" is the mean MAE bound and that it is not pixel-exact.
- This section. No source, profile or evidence file was changed.

### Not verified

- Anything on a GPU. No live run was repeated, and the visual correctness of candidates beyond the recorded metrics was not checked.
- Linux.
- The WeeLLM streamer code-inspection claim about `_global_vram_budget_gb`.
- The Windows `\GPU Process Memory` readings.
- The 622-token count, whose diagnostic output was not persisted.

### Current status

`REVIEWING` complete: QA passed with fixes. The work is ready for the PM to commit after the user rules on P2-1 and P2-2. The FLUX three-reference route stays `BLOCKED`.

### What was already done

- The B2 evidence, digests, hash scopes, VLM manifest, gates and mutants were verified independently (above).
- QA fixed the audit gap and clarified the locality documentation.

### What the next agent must do

- The PM relays P2-1 (the WP8 Qwen size) and P2-2 (the scope of the 15-minute bound) to the user and records the answers in STATUS.
- The PM decides the FLUX three-reference prompt limit.
- The PM commits: the tracked diff, the new task file and the QA test. The ignored locals and `runs/` are never committed.
- The decision-52 VLM re-qualification generates fresh per-run profiles from `dev.yaml` (P3-4).

### What must not be repeated

- Do not re-verify the B2 digests or hash scopes without a new change to a hashed file; they are current as of this review.
- Do not re-run the 2048x2048 Qwen batch on 8 GB.
- Do not retry the three-reference FLUX HTTP run without a prompt change.
- Do not reuse the WP9 or WP10 per-run locals for any editor-route work.
