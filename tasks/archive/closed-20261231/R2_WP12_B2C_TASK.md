> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP12-B2c: fail-closed FLUX reference cap on the listener, capped references on every qualified path, and the B2b QA follow-ups

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP12-B2c. It implements user decision 59 (listener refusal plus client and harness downscale) and the decision 60 comparison, and closes QA findings P3-1 and P3-3 to P3-6 of [WP12-B2b](R2_WP12_B2B_TASK.md). P3-2 stays a documented known gap by PM decision.
- **Responsible role:** AI Engineer and Developer (delegated implementer and live runner).
- **Task difficulty and assigned model:** hard. Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-xhigh.md`.
- **Reasoning effort and reason:** xhigh. The task edits `config.py`, `openai_images_editor.py`, the FLUX HTTP harness and the managed FLUX listener, which are hashed by several bound reports. A mistake can silently stale or weaken already-qualified routes.
- **Preloaded skills:** `gpu-live-run`, `config-audit`, `handoff-report`.
- **Objective:**
  - **Decision 59, listener.** The managed FLUX.2 Klein reference listener refuses, fail-closed with the code `reference_too_large`, any reference above its configured per-reference pixel cap. It never resizes on the provider side. The cap is validated configuration with a non-default override test and a failure test.
  - **Decision 59, client and harnesses.** The private HTTP harness, the served Images Edit harness and correction downscale references with `reference_downscale` before sending, and record the original size, the sent size and the SHA-256 of the sent bytes in provenance and evidence. The cap must be effective on the path correction uses for references in `r1-private`; if that needs the `openai_images_edit` reference route to be ordered instead of `project_editor_v1`, order it, record the reason and add a composition test.
  - **vLLM-Omni.** The original PM decision (no downscale there, P3-2 a known gap) is superseded by user decisions 63 and 64, recorded in STATUS during this task:
    - **Decision 63.** Split the raw reference decode ceiling `max_raw_reference_pixels` (at least `reference_max_pixels`) from the downscale target, and use it for `SourceGeometryBounds.max_reference_pixels` and `ReferenceCap.max_decode_pixels`. A reference between the target and the ceiling is downscaled; one above the ceiling is refused. Qwen routes keep refusing the cap. External routes stay `not_run`.
    - **Decision 64.** Before calling an external FLUX route, correction counts the compiled prompt's tokens with the pinned, hash-verified FLUX.2 Klein tokenizer. A prompt over 512 tokens fails closed as `prompt_too_long`; a missing or mismatched artifact is a precise setup error, never an estimate or a skip. `docs/editors.md` records N041's finding that vLLM-Omni truncates at 512 tokens.
  - **QA P3-1.** Production validators refuse any report produced with a bypassed memory-budget check, through an explicit report marker rather than the file name. The existing never-bind diagnostics are marked or refused, with a failure test.
  - **QA P3-3.** `reference_max_pixels` becomes a required key with no source default in `config.py` and `openai_images_editor.py`; an explicit `null` stays only where configuration requires the value to be absent.
  - **QA P3-4.** An explicit refusal of a capacity-one route in the `_TransportGate` waiting gate of `openai_images_correction_route.py`, with a test.
  - **QA P3-5.** Configuration refuses a route that combines `reference_max_pixels` with composite `max_resolution`, with a test.
  - **QA P3-6.** Document that the pinned pipeline center-crops every reference to the first reference's size (`diffusers/pipelines/flux2/image_processor.py:125-153`, verified here) in `docs/editors.md`, an addendum to N032 and the note index.
  - **Live.** Run the r1-private three-reference case at 1,048,576 pixels per reference (private HTTP, then served Images Edit), set the window from the measured served arrival gaps (decision 45), bind the evidence, run the decision 60 comparison at 262,144 (diagnostic, not bound), and re-run every other served or HTTP report the hashed-file changes stale. Decision 53 bounds every generation call.
- **Current status:** see the completion report below.
- **What was already done:**
  - WP12-B2b added the compact FLUX projection, the correction-side reference cap (decision 55) and the capacity-one Qwen 2048 route, and bound the r1-private FLUX base (`f682397f…`) and service (`5e566fbf…`) reports.
  - Its full-size three-reference r1-private HTTP run needed 7,272 MiB against the 6,144 MiB budget; that route was left `BLOCKED` pending decision 59.
  - The B2b diagnostics under `runs/r2-wp12b2b/diag-flux-http-reference-*` ran with the budget check bypassed; only their file name marked them.
- **Scope and affected files:**
  - Runtime modules: `config.py`, `private_flux_evaluation.py`, `flux2_private_http.py`, `openai_images_editor.py`, `openai_images_correction_route.py`, `images_edit_qualification.py` (hash scope only), `reference_downscale.py` (docstring).
  - Not edited, because base or service evidence that stays valid hashes them: `editor_service.py`, `images_edit_endpoint.py`, `editor_contracts.py`, `editor_client.py`, `local_editor.py`, `flux2_editor.py`, `flux2_smoke.py`, `flux2_service_concurrency_smoke.py`, `concurrency.py`, `editor_process.py`, `editor_worker.py`, `editor_worker_protocol.py`, `edit_compiler.py`, `runtime_pins.py`, `editor_concurrency_smoke.py`, every `qwen21_*.py`. No field is added to `EditorServiceConfig` or `Flux2BackendConfig`.
  - Tests under `tests/unit/`.
  - Profiles: every tracked profile with a local editor block or an Images Edit binding, and the ignored locals under `configs/evaluation/` that have either.
  - Evidence: the ignored `runs/r2-wp12b2c/`.
  - Documentation: `docs/editors.md`, `configs/README.md`, `docs/note/N032-flux-klein-source-geometry.md`, `docs/note/README.md`, `implementation-notes.md`, `tasks/STATUS.md` and this record.
- **Expected output:** code and tests; bound, recomputable `gpu_live` reports; the 1 MP versus 262,144 comparison with image paths; the stale list; this record, a STATUS entry and a handoff.
- **Acceptance criteria:**
  - Every changed operational value has a non-default override or failure test.
  - The CPU suite passes with coverage of at least 86.77 %; decision-62 known flakes are reported, not fixed.
  - `ruff check`, `ruff format --check` (src, tests, scripts), `flake8` (src, tests) and bare `mypy` are clean; `git diff --check` is clean and every changed file uses LF.
  - Every profile loads, every bound digest recomputes, and a hash-scope source snapshot is unchanged between the first bound report and the end.
  - The GPU is back at baseline and no process is left running.
- **Constraints and security cautions:**
  - `.venv\Scripts\python.exe` only; `TEMP` and `TMP` under `.tmp/wp12b2c/os-temp`; every cache and output under the project root; `CUDA_VISIBLE_DEVICES` is never exported.
  - Record `nvidia-smi` and the compute processes before each heavy step. If another project holds VRAM, wait with a bound and report `BLOCKED`; never stop another project's process (decision 44).
  - Decision 53: stop any single generation call at 15 minutes, or when it runs slower than 3 times the single-request seconds per step.
  - No pytest while a live run holds the GPU. Mutants only on an isolated `.tmp` copy with an import-origin assertion.
  - No heredocs, here-strings or `sed -i`; scripts are written with the Write tool in LF.
  - Never read `.secrets/`. No cloud call. No commit.
- **What must not be repeated:**
  - Do not re-run the r1-private three-reference HTTP case with full-size references.
  - Do not re-run the VLM manifest (WP13 owns it).
  - Do not re-verify the B2b token counts or the diffusers list-resize behaviour; P3-6 is the only new pinned-source check.

### Configuration impact

| Setting or behaviour | Schema (source of truth) | Profiles |
|---|---|---|
| New listener per-reference cap `max_pixels_per_reference` (required key; an integer in `[source_size_multiple², 1,048,576]` and at most `max_total_reference_pixels` on a managed FLUX.2 Klein listener with references; `null` everywhere else) | `LocalEditorSettings` in `config.py`; enforced by the managed FLUX reference listener (`private_flux_evaluation.py`) and bound into the FLUX reference capability identity | every tracked and ignored profile with a local editor block; `1048576` on the r1-private FLUX listener |
| Binding cap cross-check: an Images Edit binding to a managed listener with a per-reference cap must declare a `reference_max_pixels` at most that cap | `EditorSettings.validate_managed_images_edit_bindings` | r1-private |
| `reference_max_pixels` made a required key (QA P3-3): an integer on a FLUX.2 Klein route with references, explicit `null` on every other route; the `None` source defaults are removed | `OpenAIImagesEditorSettings` (`config.py`), `OpenAIImagesEditConfig` (`openai_images_editor.py`) | every tracked and ignored profile with an Images Edit binding |
| QA P3-5: a route with a non-null `reference_max_pixels` cannot have a composite `max_resolution` | `RuntimeSettings` correction composition (`config.py`) | none combines them |
| QA P3-4: a capacity-one route never gets a correction executor or a waiting transport gate | `openai_images_correction_route.py` (defence in depth behind the existing load-time refusal) | none orders one |
| r1-private correction route order: `[flux2-klein-images-edit]` instead of `[flux2-klein, sdxl]`, with its technical verification and preservation entries, because correction refuses `project_editor_v1` routes and only an `openai_images_edit` executor applies the cap | `correction.candidate_policy`, `correction.technical_verification`, `correction.preservation` | r1-private |
| r1-private FLUX listener `batch_window_milliseconds`, set from the measured served arrival gaps (decision 45) | `LocalEditorSettings` | r1-private (the service report is re-run only if the value changes) |
| QA P3-1 report marker: the FLUX HTTP report records `memory_budget` (`check`, VRAM limit, RAM limit); the production validator refuses any check other than `enforced`, recomputes both limits from the profile and refuses a peak above them | `FluxHttpReport` (`flux2_private_http.py`, schema 0.4) | none (report field) |
| Decision 63: new raw reference ceiling `max_raw_reference_pixels` (required key; an integer in `[reference_max_pixels, 67,108,864]` exactly when `reference_max_pixels` is set, `null` otherwise), used as the route preflight's reference bound and the downscale decode bound | `OpenAIImagesEditorSettings` (`config.py`), `OpenAIImagesEditConfig` (`openai_images_editor.py`), `openai_images_correction_route.py`, `images_edit_qualification._sent_reference` | every profile with an Images Edit binding; `16777216` on r1-private and both vLLM-Omni examples |
| Decision 64: new `prompt_tokenizer_path` (required key; a project-local directory exactly on a FLUX.2 Klein binding whose `runtime_id` is not `editor-serve`, `null` otherwise), verified against the approved component manifest and used to count every prompt before transport (limit 512, artifact-bound) | `OpenAIImagesEditorSettings` (`config.py`), `flux_prompt_tokens.py`, `external_openai_services.openai_images_prompt_token_counter`, `correction_production` | both vLLM-Omni examples (the 4B path; the 9B example names a 9B path and fails closed) |
| Decision 64: a binding to a managed listener in the same profile must name `runtime_id: editor-serve` (`PROJECT_EDITOR_RUNTIME_ID`, protocol-bound), so it cannot opt out of the listener's own token refusal | `EditorSettings.validate_managed_images_edit_bindings` | every tracked profile with a managed Images Edit binding (all already name it) |
| Every re-bound evidence path and digest (served, HTTP) | route and listener evidence bindings | `configs/dev.yaml`, the tracked examples, the ignored locals |

## Completion report (2026-09-27)

Host: Windows 11, RTX 5070 Laptop GPU with 8,151 MiB, driver 616.92, `.venv` Python 3.12.10. WeeLLM runtime `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`. HEAD `357c045` plus this working tree; nothing committed.

- Every live step ran through `.tmp/wp12b2c/run_step.ps1`. It logs `nvidia-smi` and the compute-process list before and after to `runs/r2-wp12b2c/logs/<step>.log`. Every step started and ended at 0 MiB with no compute process; no other project held the GPU, so no wait was needed.
- All evidence is under the ignored `runs/r2-wp12b2c/`.
- **Hash-scope snapshot.** `.tmp/wp12b2c/source-before-live.json` (all 144 runtime source files) was saved before the first live run. No source file changed after it: `source_snapshot.py check` gives `changed []` at the end (Final gates).

### Code changes

- **Decision 59, listener.** `LocalEditorSettings.max_pixels_per_reference` is a required key: an integer in `[source_size_multiple², 1,048,576]`, at most `max_total_reference_pixels`, exactly on a managed FLUX.2 Klein listener with references, and `null` everywhere else. `FluxReferenceListenerService` (`private_flux_evaluation.py`) refuses a larger reference before admission with 422 `reference_too_large` (not retryable) on `/v1/edit` and `/v1/images/edits`, and never resizes. The cap is part of the route's capability identity. An Images Edit binding to that listener must set `reference_max_pixels` no larger than the cap. No field was added to `EditorServiceConfig` or `Flux2BackendConfig`, and no file on the do-not-edit list changed.
- **Decision 59, clients.** Correction's Images Edit executor already downscaled (decision 55). The private HTTP harness (report schema `0.4`) now downscales its three references to the listener cap, keeps the original and sent PNGs, records `sent_references`, and proves the refusal with one uniform square reference one size multiple above the cap (`reference_cap_refusal`). The served Images Edit harness downscales each operator reference with the binding's cap and records the original and sent size and SHA-256.
- **r1-private correction order** `[flux2-klein-images-edit]` instead of `[flux2-klein, sdxl]`, with its technical-verification and preservation entries. Correction refuses `project_editor_v1` routes, so only the Images Edit executor applies the cap on this profile; the profile serves no SDXL Images Edit route. Composition test: `test_production_composition_builds_the_executor_from_bound_evidence`.
- **Decision 63.** `max_raw_reference_pixels` (required key; `[reference_max_pixels, 67,108,864]` exactly when a cap is set) is the route preflight's reference bound and the downscale decode bound. 16,777,216 on r1-private and both vLLM-Omni examples.
- **Decision 64.** `prompt_tokenizer_path` (required key; a project-local directory exactly on a FLUX.2 Klein binding whose `runtime_id` is not `editor-serve`). `flux_prompt_tokens.py` verifies the directory against the approved component manifest (exact file set, size and SHA-256, before and after the library load) and counts the exact projected prompt with the pinned chat template. The adapter refuses more than 512 tokens before transport (`openai_images_prompt_too_long`); a missing or changed artifact is a setup error. A binding to a managed listener must name `runtime_id: editor-serve`.
- **QA P3-1.** `FluxHttpReport.memory_budget` (`check`, VRAM limit, RAM limit). The validator refuses any check other than `enforced`, recomputes both limits from the profile, and the report model refuses an enforced report whose peaks exceed them. The three WP12-B2b diagnostics now carry `bypassed_diagnostic` (`.tmp/wp12b2c/mark_bypassed_diagnostics.py`) and are refused whatever their file name.
- **QA P3-3.** `reference_max_pixels` is a required key with no source default.
- **QA P3-4.** `_TransportGate` refuses a capacity below `_MIN_TRANSPORT_CAPACITY = 2`, and the executor refuses a capacity-one route.
- **QA P3-5.** Configuration refuses a route that combines `reference_max_pixels` with a composite `max_resolution`.
- **QA P3-6.** `docs/editors.md`, the N032 addendum and the note index document the pinned center-crop to the first reference's size.

### Evidence and digests

| Evidence | Report | SHA-256 | Bound in | Key figures |
|---|---|---|---|---|
| FLUX private HTTP, r1-private, three references at 1,048,576 | `flux-http-reference/flux2-http-qualification.json` | `7581adca3d8c917f473d395bb88625374f2386d0e0f4c22fb5b46874b4dc6991` | `r1-private-flux-evaluation.example.yaml` (replaces the WP4 `5a55d7d4…`) | schema 0.4; capability `flux2-references-5092f4f106e2c100ca0e9450`; references 1536x1024 sent at 1248x832; reference request 104.4 s; two-caller batch 95.1 s; peak 6,110 MiB (the batch); RSS 3,182,432,256 B; 1040x1040 probe refused with 422 `reference_too_large`, admission unchanged; budget `enforced` (6,144 MiB, 16 GiB) |
| Served Images Edit, r1-private | `flux-images-edit-reference/images-edit-capability.json` (report `73bd6bfef5860b0d9d99c99df6763bdf0603e13912d4008fa89109960b2bdee3`) | `e33d1cf02ff9e16c894693f587e2058dcd04af710eb8ad049ae969634fdf7d7f` | r1-private `flux2-klein-images-edit` (replaces the placeholder) | 5 refusals; full 57.0 s (worker startup 13.1 s, inference 42.8 s, 10.7 s per step), partial 56.4 s, partial at strength 0.6 48.8 s; reference 104.5 s (13.2 s + 90.2 s, 22.5 s per step), 5,988 MiB, MAE 94.4 inside and 2.6 outside the box; 3 of 3 rounds batched, 89.1-89.7 s (inference 75.3-75.8 s); gaps 16, 16, 16 ms; 6,110 MiB rounds; RSS 3,360,657,408 B |
| FLUX private HTTP, dev | `flux-http-dev/flux2-http-qualification.json` | `8e80038de9f5ee9801c023b87d00cfb20196510c145977adffeda72b771abba0` | dev, 4 locals (replaces `8479046b…`) | schema 0.4; one two-caller batch 89.0 s; wrong capability rejected; 6,110 MiB; RSS 3,108,519,936 B |
| FLUX private HTTP, native-mask example | `flux-http-eval/flux2-http-qualification.json` | `d9590e311e26e8901ebb5cf1cb8f48c292098ba65a3dbeb3ee7fb10b410b9355` | `flux2-klein-native-mask.example.yaml` (replaces `265fb234…`) | batch 90.0 s; 6,110 MiB; RSS 3,140,796,416 B |
| FLUX private HTTP, C06 example | `flux-http-c06/flux2-http-qualification.json` | `65b428c162141e49737fd197a5fec4874e67a167d179dc40166f86003a4e4a09` | `r1-c06-three-route-evaluation.example.yaml` (replaces `fedeeeb2…`) | batch 89.1 s; 6,110 MiB; RSS 3,140,395,008 B |
| Qwen private HTTP, dev | `qwen-http-dev/qwen21-http-qualification.json` | `aa88750d966edc49054a52c3f526ac95ceca760b3b68ff674156f60c138edf39` | dev, 4 locals (replaces `d5ae0abb…`) | one two-caller batch 429.4 s; wrong capability rejected; 5,514 MiB; RSS 4,720,381,952 B |
| SDXL served Images Edit, dev | `sdxl-images-edit/images-edit-capability.json` (report `1f35d38de4a4ee51a30c509a7bd8a08d8f50133ed0dc3dc6db4828645a45a827`) | `2bad7248a98a5eb45cd406f1f43d3d284163e772ff64ed1b4e3fc1b8589b135a` | dev `sdxl-images-edit` (replaces `c5a78feb…`) | 5 refusals; full 37.6 s (10.2 s + 25.9 s), partial 33.2 s (MAE 6.8 inside, 1.5 outside), partial at strength 0.75 30.0 s; 5 of 5 rounds batched, 50.9-51.3 s (inference 42.0-42.1 s); gaps 32, 16, 32, 15, 16 ms; 6,414 MiB single, 7,254 MiB rounds; RSS 9,587,765,248 B |
| FLUX served Images Edit, dev | `flux-images-edit-dev/images-edit-capability.json` (report `264ef4ec8ab1370807e11899bc790c220fc27639f8eaaa2f6bbead651e20d1fe`) | `7c67a7d0a7c8ba7a014cf449c023836a7df3545a6dea0472f36a600f64bea438` | dev `flux2-klein-images-edit` (replaces `27f38896…`) | 5 refusals; full 58.0 s (14.3 s + 42.7 s, 10.7 s per step), partial 55.9 s (MAE 85.6 inside, 2.5 outside), partial at strength 0.6 47.6 s; 3 of 3 rounds batched, 88.9-89.0 s (inference 75.0-75.2 s); gaps 0, 15, 31 ms; 3,564 MiB single, 6,110 MiB rounds; RSS 3,362,414,592 B |
| Qwen served Images Edit, dev (1536x1024) | `qwen-images-edit-dev/images-edit-capability.json` (report `447377751137a9f4b816933f15d11f8c5ed9bf2968c4fdd1196028dfd798ffa1`) | `0f57220b5725c7014db34147143184c99b15eb4e95aa44cd5f4e444f794d4bc9` | dev `qwen-image-images-edit` (replaces `c5fd4db8…`) | 4 refusals; instruction edit 245.2 s (startup 12.8 s, inference 230.7 s, 11.5 s per step), MAE 33.8; 2 of 2 rounds batched, 409.8 and 410.5 s (inference 398.3-398.9 s, 19.9 s per step); gaps 0, 0 ms; 3,808 MiB single, 5,684 MiB rounds; RSS 4,764,352,512 B |
| Qwen served Images Edit, 2048x2048 capacity one | `qwen-2048-images-edit/images-edit-capability.json` (report `51350c7b4154f0fb38f23c049080b6c2f687594e39bce11911095adeee1d46fb`) | `a99fb37fc7c93555d9d890de6c55d9ec4b05f203dbd9eab5dcbea78fdf24f9e8` | dev `qwen-image-2048-images-edit` (replaces `9e661a9d…`) | 4 refusals; held instruction edit 589.3 s (startup 12.2 s, inference 575.8 s, 28.8 s per step; WP12-B2b 33.6 s per step), MAE 47.0, candidate byte-identical to WP12-B2b (`ada9fdc6…`); a second request 0.33 s into the held edit got 429 `overloaded`; scheduler admitted 1, completed 1; 6,032 MiB; RSS 4,747,747,328 B; every call under decision 53's 15 minutes |

Not bound: the decision 60 comparison, `compare/flux-images-edit-262144/images-edit-capability.json` (`39f952f0830056acb9820ccbcdb078c79b8c2a70b74892c82d0c3e54c46edc5d`, report `cc441fc677946ee60859bfd418d51da2993cfe38881559765cc30e7307edef71`), produced from the ignored copy `configs/evaluation/r2-wp12b2c-flux-reference-262144.local.yaml`, which keeps the placeholder digest so it never composes a route.

Inputs: the SDXL and FLUX source is `runs/e2e-white-mug-20260923/source.png` (`61188190…`); the three FLUX served references are `runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png` (`65dd1a61…`, `0079b741…`, `3b93a8bf…`: a mirror, a hue rotation and a vertical flip of the source); the Qwen sources are `runs/r2-wp12b2/inputs/qwen-source-1536x1024.png` (`681b5748…`) and `qwen-source-2048x2048.png` (`37f89937…`). The prompt is "Paint the mug cobalt blue." everywhere.

### Decision 60 comparison: 1,048,576 versus 262,144 pixels per reference

Both served runs used the same listener, HTTP report, inputs, seed (20260926) and strength; only the binding's `reference_max_pixels` differs. The 262,144 run is an unbound diagnostic with one concurrent round instead of three (rounds carry no references).

| | 1,048,576 (bound) | 262,144 (diagnostic) |
|---|---|---|
| Sent reference size | 1248x832 | 624x416 |
| Reference edit, client wall time | 104.5 s | 66.6 s |
| Worker startup | 13.2 s | 13.3 s |
| Inference | 90.2 s | 52.2 s |
| Seconds per step (4 steps; includes text encoding, VAE decoding and PNG encoding) | 22.5 | 13.1 |
| Board peak during the reference edit | 5,988 MiB | 4,294 MiB |
| Single-edit inference for reference (full mask) | 42.8 s (10.7 s per step) | 42.9 s (10.7 s per step) |
| Served run wall time | 570.6 s (3 rounds) | 352.3 s (1 round) |
| MAE inside / outside the box | 94.4 / 2.6 | 98.6 / 2.7 |
| Candidate | `runs/r2-wp12b2c/compare/served-1048576/candidate-reference.png` (`22954a0b…`) | `runs/r2-wp12b2c/compare/flux-images-edit-262144/candidate-reference.png` (`04b6e636…`) |
| Sent references | `compare/served-1048576/reference-{0,1,2}.png` | `compare/flux-images-edit-262144/reference-{0,1,2}.png` |

- **Visual check (implementer, one seed, not a quality review):** at 1 MP the mug is cobalt blue inside the box with its one handle. At 262,144 the mug is equally blue, but a second, cut-off handle appears on the left, transferred from the mirrored reference; the prompt forbids layout transfer. WP12-B2b's HTTP diagnostics showed that artifact at every size, so one seed does not establish a trend.
- **Speed and memory:** 262,144 is 36 % faster for the reference edit (42 % less inference) and needs 1,694 MiB less. Both fit the 6,144 MiB budget (1 MP leaves 156 MiB headroom above the 0 MiB baseline).
- Profiles keep 1,048,576 until the user decides (decisions 60 and 66).

### Windows and measured gaps

Admission gaps come from `service-info` `recent_batches`, timed by Windows `time.monotonic` (15.625 ms tick).

| Listener | Window | Served gaps (ms) | Rounds batched | Note |
|---|---|---|---|---|
| FLUX reference route (r1-private) | 100 ms, unchanged | 16, 16, 16 | 3 of 3 | first measurement on this listener (decision 45); the window stays, so the service report `5e566fbf…` stays valid and was not re-run |
| SDXL, dev | 100 ms | 32, 16, 32, 15, 16 | 5 of 5 | |
| FLUX.2 Klein, dev | 100 ms | 0, 15, 31 | 3 of 3 | |
| Qwen-Image-2.1, dev (1536x1024) | 500 ms | 0, 0 | 2 of 2 | |
| Qwen 2048 capacity one | 0 ms (required) | none | not applicable | capacity one never batches |

### Stale evidence: what, why and what was done

| Evidence | Why it was stale | Action |
|---|---|---|
| r1-private FLUX HTTP (WP4 `5a55d7d4…`) | stale since WP12-B2 (capability and hash scope changed); the listener cap is now part of the capability identity | re-run and bound (`7581adca…`) |
| r1-private served route (placeholder) | never qualified (B2b blocked on memory) | qualified and bound (`e33d1cf0…`) |
| FLUX HTTP dev `8479046b…`, native-mask `265fb234…`, C06 `fedeeeb2…` | the FLUX HTTP scope hashes `config.py`, `flux2_private_http.py` (schema 0.4), `private_flux_evaluation.py`, `openai_images_editor.py`, `openai_images_correction_route.py`, `correction_production.py`, `external_openai_services.py`, `reference_downscale.py` and the new `flux_prompt_tokens.py`; the harness also refuses an existing output directory | output directories moved to `runs/r2-wp12b2c/`; re-run and bound |
| Qwen HTTP dev `d5ae0abb…` | the Qwen HTTP scope hashes `config.py`, `correction_production.py`, `flux2_private_http.py`, `openai_images_correction_route.py` and `openai_images_editor.py` | output directory moved; re-run and bound |
| Served dev SDXL `c5a78feb…`, FLUX `27f38896…`, Qwen `c5fd4db8…` | the served driver's report hashes `images_edit_qualification.py`, `openai_images_editor.py`, `private_flux_evaluation.py`, `reference_downscale.py` and `flux_prompt_tokens.py`. The evidence itself still composed (correction binds the endpoint evidence and the report digest, not the driver's implementation digest), so these were stale by the recorded-digest rule only | re-run and bound |
| Qwen 2048 capacity one `9e661a9d…` | the capacity-one driver hashes the same served files | re-run and bound |
| Stay valid (their hash scopes and configuration digests are unchanged; every listener composes) | SDXL base and service, FLUX dev base and service, the r1-private base `f682397f…` and service `5e566fbf…`, the Qwen 1536 base and service, the Qwen 2048 base `105c4c82…` | none |
| Stale and not re-run | the VLM manifest `af347642…` (hashes `config.py`; WP13 owns it); `configs/qwen-image-2-1.example.yaml` (WP4 reports, stale before this task); the ignored `wp9-*` and `wp10-*` locals (their served and FLUX/Qwen bindings were stale before this task); the `linux-h200.yaml` SDXL route (placeholder; no H200 run); the three WP12-B2b diagnostic copies (never bound) | recorded only |

### Decisions taken (implementer, pending PM review)

1. **r1-private order `[flux2-klein-images-edit]`.** SDXL is no longer ordered there: the profile serves no SDXL Images Edit route, and correction refuses `project_editor_v1`. References still need an accepted binding decision (support assembly), and human review stays on.
2. **Listener cap on `LocalEditorSettings` plus a `FluxReferenceListenerService` subclass.** The do-not-edit list rules out `editor_service.py`, `EditorServiceConfig` and `Flux2BackendConfig`, which the base and service reports hash.
3. **`max_raw_reference_pixels: 16777216`** on r1-private and both vLLM-Omni examples: the bound references had before the split (`max_input_pixels`).
4. **Tokenizer loader.** transformers 5.17 `Qwen2TokenizerFast` imports torch: about 3.0 s and 600 MiB of RSS in a correction process of about 110 MB. The torch-free alternative (Rust `tokenizers` plus the Jinja renderer, with a parity test) is a follow-up.
5. **The 9B vLLM-Omni example fails closed** at composition: no approved 9B tokenizer artifact exists.
6. **Cap probe:** one uniform 1040x1040 square (one size multiple above the cap) through the live listener, with admission sampled before and after.
7. **The comparison used one concurrent round** instead of three; rounds carry no references.
8. **The r1-private window stays at 100 ms** (gaps 16 ms), so its service report was not re-run.
9. **HTTP output directories moved to `runs/r2-wp12b2c/`** in dev, the native-mask and C06 examples and the four locals (both harnesses refuse an existing directory; the FLUX HTTP configuration digest covers the value).
10. **Qwen HTTP scope gap (recorded, not fixed):** `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` does not list `flux_prompt_tokens.py`, `reference_downscale.py` or `flux_reference_prompt.py`, although `openai_images_editor.py` imports them. Every `qwen21_*.py` is on the do-not-edit list.
11. **A parser pre-bound written as a literal:** `LocalEditorSettings.max_pixels_per_reference` uses `Field(le=67_108_864)` instead of the named `EDITOR_SOURCE_MAX_PIXELS_LIMIT`. The validator then applies the real bound (`FLUX_REFERENCE_MAX_PIXELS`), so behaviour is correct. Replacing the literal would stale every bound FLUX HTTP report again, so it is left for the next change to `config.py`.

### Configuration audit

| Value or behaviour | Configuration path | Validation | Example or profile | Non-default override or failure test | Retained literal |
|---|---|---|---|---|---|
| Listener per-reference cap (decision 59) | `editor.local_services.<id>.max_pixels_per_reference` | required key; integer in `[source_size_multiple², 1,048,576]`, at most `max_total_reference_pixels`, only on a managed FLUX.2 Klein listener with references, `null` elsewhere; bound into the capability identity | 1048576 on r1-private (and its 262,144 copy); `null` in every other profile | override `test_listener_reference_cap_accepts_a_non_default_value[262144]`; failure `test_listener_reference_cap_refuses_an_invalid_value`, `test_listener_reference_cap_cannot_exceed_the_aggregate_budget`, `test_listener_reference_cap_is_required_as_a_key`, `test_listener_reference_cap_is_refused_where_it_does_not_apply`, `test_listener_refuses_an_invalid_cap`, `test_listener_cap_needs_a_reference_route`; runtime `test_listener_refuses_a_reference_above_its_cap_before_admission`, `test_both_endpoints_refuse_an_oversized_reference_with_422` (mutant `listener_cap_not_enforced` killed); identity `test_route_capability_binds_the_listener_cap`; live 1040x1040 probe refused with 422 | configurable; the upper bound `FLUX_REFERENCE_MAX_PIXELS` is artifact-bound; `REFERENCE_TOO_LARGE_CODE` is protocol-bound; `Field(le=67_108_864)` is a protocol-bound parser pre-bound spelled as a literal (decision 11) |
| Binding cap at most the listener cap | `editor.openai_images_routes.<id>.reference_max_pixels` against the listener | `validate_managed_images_edit_bindings` | r1-private 1048576 = 1048576 | `test_binding_cap_above_the_listener_cap_is_refused` (mutant `binding_cap_above_listener_admitted` killed) | none |
| `reference_max_pixels` required, no source default (QA P3-3) | `editor.openai_images(_routes).*.reference_max_pixels` | required key in `OpenAIImagesEditorSettings` and `OpenAIImagesEditConfig`; integer exactly on a FLUX.2 Klein binding with references | every Images Edit binding declares it (1048576 or `null`) | `test_reference_cap_keys_are_required_without_a_source_default[reference_max_pixels]`, `test_a_flux_reference_route_refuses_the_v06_projection`; non-default 262,144 in the live comparison copy; `test_plan_sends_references_under_the_binding_cap` (mutant `harness_downscale_skipped` killed) | none |
| Composite `max_resolution` refused with a reference cap (QA P3-5) | `correction.preservation.<route>.max_resolution` with `reference_max_pixels` | configuration refusal | none combines them | `test_reference_cap_and_composite_max_resolution_are_exclusive` (mutant `p35_composite_refusal_removed` killed) | none |
| Capacity-one refusal in the transport gate (QA P3-4) | route `max_concurrent_requests` / `concurrency_mode` | `_TransportGate` refuses a capacity below 2; the executor refuses a capacity-one route | none orders one | `test_transport_gate_and_owned_call_are_bounded_and_idempotent`, `test_executor_refuses_identity_drift_and_changed_controls` (mutant `capacity_one_gate_allowed` killed) | `_MIN_TRANSPORT_CAPACITY = 2` safety-bound |
| r1-private correction order | `correction.candidate_policy.ordered_service_ids`, `correction.technical_verification`, `correction.preservation` | load-time order and budget rules | r1-private `[flux2-klein-images-edit]` | `test_production_composition_builds_the_executor_from_bound_evidence`, `test_reference_example_is_local_and_evaluation_only`, `test_development_and_evaluation_profiles_order_flux_before_sdxl`, `test_profile_orders_its_intended_routes_and_backends`, `test_r1_private_listener_and_binding_declare_the_b2c_values` | none |
| r1-private listener window (decision 45) | `editor.local_services.flux2-klein.batch_window_milliseconds` | existing bounds; hashed into the service report | r1-private 100 (unchanged) | live: served gaps 16, 16, 16 ms, 3 of 3 rounds batched; service report `5e566fbf…` still recomputes | none |
| FLUX HTTP memory-budget marker (QA P3-1) | report field `memory_budget` (limits from `weellm_vram_budget_gb`, `weellm_ram_budget_gb`) | validator refuses any check other than `enforced` and recomputes both limits; the model refuses peaks above them | none (report field); the three WP12-B2b diagnostics carry `bypassed_diagnostic` | `test_report_requires_two_overlapping_callers_and_actual_batch` (above VRAM, above RAM, unmarked, unknown marker, old schema), `test_reference_route_rejects_evidence_without_its_exercised_references`, `test_marked_wp12b2b_diagnostics_are_refused`, `test_reference_cap_probe_requires_the_listener_refusal` (mutants `memory_budget_marker_unchecked` and `cap_probe_code_unchecked` killed) | `MEMORY_BUDGET_CHECK = "enforced"` safety-bound; `REPORT_SCHEMA_VERSION = "0.4"`, `order_index le=2`, `max_length=3`, the sent-reference file names and `Literal[422]` protocol-bound; probe colour `(96, 128, 160)` protocol-bound (probe content); `1_024` MiB conversion protocol-bound |
| Raw reference ceiling (decision 63) | `editor.openai_images(_routes).*.max_raw_reference_pixels` | required key; integer in `[reference_max_pixels, 67,108,864]` exactly when a cap is set, `null` otherwise | 16777216 on r1-private and both vLLM-Omni examples; `null` elsewhere | override `test_raw_reference_ceiling_accepts_a_non_default_value`; failure `test_raw_reference_ceiling_refuses_an_invalid_value`, `test_raw_reference_ceiling_is_refused_without_a_cap`, `test_raw_reference_ceiling_is_required_with_the_cap_and_bounded`, `test_reference_cap_keys_are_required_without_a_source_default[max_raw_reference_pixels]`; behaviour `test_raw_reference_ceiling_is_split_from_the_downscale_target`, `test_oversized_reference_is_an_advanceable_refusal_before_transport`, `test_reference_within_the_budget_still_reaches_the_server` (mutant `raw_ceiling_ignored` killed), `test_route_executor_refuses_a_reference_cap_that_drifted_from_the_binding`, `test_vllm_examples_bind_the_decision_63_and_64_values` | upper bound `EDITOR_SOURCE_MAX_PIXELS_LIMIT` protocol-bound |
| Prompt-token guard (decision 64) | `editor.openai_images(_routes).*.prompt_tokenizer_path` | required key; project-local directory exactly on a FLUX.2 Klein binding whose `runtime_id` is not `editor-serve`; exact file set, size and SHA-256 against the approved manifest before and after the load | the 4B tokenizer path on the 4B vLLM-Omni example; a 9B path that fails closed on the 9B example; `null` elsewhere | override `test_prompt_tokenizer_path_accepts_a_non_default_project_path`; failure `test_prompt_tokenizer_path_is_refused_where_it_does_not_fit`, `test_prompt_tokenizer_path_is_required_exactly_for_an_external_flux_binding`; all 18 tests in `test_flux_prompt_tokens.py` (mutant `tokenizer_extra_files_admitted` killed; `test_the_real_approved_tokenizer_counts_a_prompt` uses the real artifact); `test_external_flux_prompt_token_guard_refuses_before_transport` (mutant `prompt_guard_skipped` killed); `test_production_composition_wires_qualified_route_and_review_callbacks` | `FLUX2_PROMPT_TOKEN_LIMIT = 512` artifact-bound; `_MAX_TOKENIZER_FILE_BYTES` (64 MiB) protocol-bound |
| Managed binding names `runtime_id: editor-serve` | `editor.openai_images_routes.<id>.runtime_id` | `validate_managed_images_edit_bindings` | every tracked managed binding already names it | `test_managed_binding_must_name_the_project_listener_runtime` (mutant `managed_runtime_id_unchecked` killed) | `PROJECT_EDITOR_RUNTIME_ID = "editor-serve"` protocol-bound |
| HTTP qualification output directories | `editor.services.<id>.http_qualification.output_directory` | project-local path; the harness refuses an existing directory; covered by the FLUX HTTP configuration digest | `./runs/r2-wp12b2c/{flux,qwen}-http-dev` (dev and the 4 locals), `flux-http-eval` (native-mask), `flux-http-c06` (C06) | live: each harness created its new directory; the rebound digests recompute | none |
| Rebound evidence paths and digests | `capability_evidence_path/_sha256`, `http_evidence_path/_sha256` | digest recomputed at composition | dev, r1-private, native-mask, C06, the 4 locals | `test_reference_example_images_edit_route_is_bound_and_fails_closed_without_evidence` (tampered digest refused), `test_bound_served_evidence_refuses_a_mismatched_digest`; `verify_bindings.py` 82 OK, 0 mismatches | none |
| Error-body read bound | none (protocol) | bounded read of 4,096 bytes of a refusal body | none | covered by the listener 422 tests | `4_096` protocol-bound |

No setting was left unconfigured and no configured field is ignored. The tokenizer loader's cost (about 3.0 s and 600 MiB RSS through torch) is a pending-review performance finding, not a hidden setting.

### Commands

Every command used `.venv\Scripts\python.exe` with `TEMP` and `TMP` set to `.tmp\wp12b2c\os-temp`. Each live step ran through `.tmp\wp12b2c\run_step.ps1`, which records `nvidia-smi` and the compute processes before and after, and waits up to 20 x 30 s for a free GPU (exit 97 means `BLOCKED`).

| Step | Command (arguments after `python -m`) | Exit, wall |
|---|---|---|
| 01 | `image_correction flux2-http-qualification --config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein --prompt "Paint the mug cobalt blue." --seed-a 11 --seed-b 12 --confirm-live` | 0, 242.4 s |
| 02 | `image_correction.images_edit_qualification --project-root . --config configs/r1-private-flux-evaluation.example.yaml --route-id flux2-klein-images-edit --source runs/e2e-white-mug-20260923/source.png --reference runs/r2-wp12b2/inputs/flux-reference-{0,1,2}-1536x1024.png (each with --reference-sha256) --output-dir runs/r2-wp12b2c/flux-images-edit-reference --seed 20260926 --strength 0.6 --concurrent-rounds 3 --poll-milliseconds 200` | 0, 583.4 s |
| 03 | the same with `--config configs/evaluation/r2-wp12b2c-flux-reference-262144.local.yaml --output-dir runs/r2-wp12b2c/compare/flux-images-edit-262144 --concurrent-rounds 1` | 0, 364.6 s |
| 04-06 | `image_correction flux2-http-qualification --config {configs/dev.yaml, configs/flux2-klein-native-mask.example.yaml, configs/r1-c06-three-route-evaluation.example.yaml} --route-id flux2-klein --seed-a 11 --seed-b 12 --confirm-live` | 0, 129.7 / 130.2 / 128.7 s |
| 07 | `image_correction qwen21-http-qualification --config configs/dev.yaml --route-id qwen-image --seed-a 7 --seed-b 8 --confirm-live` | 0, 500.4 s |
| 08 | `image_correction.images_edit_qualification ... --config configs/dev.yaml --route-id sdxl-images-edit --output-dir runs/r2-wp12b2c/sdxl-images-edit --strength 0.75 --concurrent-rounds 5` | 0, 392.9 s |
| 09 | the same for `flux2-klein-images-edit`, `--output-dir runs/r2-wp12b2c/flux-images-edit-dev --strength 0.6 --concurrent-rounds 3` | 0, 463.6 s |
| 10 | the same for `qwen-image-images-edit`, `--source runs/r2-wp12b2/inputs/qwen-source-1536x1024.png --output-dir runs/r2-wp12b2c/qwen-images-edit-dev --concurrent-rounds 2` | 0, 1,132.5 s |
| 11 | `image_correction.images_edit_capacity_one_qualification --project-root . --config configs/dev.yaml --route-id qwen-image-2048-images-edit --source runs/r2-wp12b2/inputs/qwen-source-2048x2048.png --output-dir runs/r2-wp12b2c/qwen-2048-images-edit --seed 20260926 --poll-milliseconds 200` | 0, 653.9 s |

Every served step used `--prompt "Paint the mug cobalt blue." --seed 20260926` and passed the source SHA-256. The full command lines are in `runs/r2-wp12b2c/logs/`. After steps 01, 02 and 04-11 the matching profiles were rebound with `.tmp/wp12b2/rebind.py` (the new digest is recomputed from the file on disk, and the expected pair count is asserted).

Gate commands: `.tmp\wp12b2c\run_suite.ps1` (`pytest -q -p no:cacheprovider --cov=image_correction --cov-fail-under=86.77`); `ruff check src tests scripts`; `ruff format --check src tests scripts`; `flake8 src tests`; `mypy`; `git diff --check`; `.tmp/wp12b2c/check_lf.py` over `.tmp/wp12b2c/lf_targets.py`; `.tmp/wp12b2c/load_profiles.py`; `.tmp/wp12b2/verify_bindings.py`; `.tmp/wp12b2c/check_composition.py`; `.tmp/wp12b2/source_snapshot.py check .tmp/wp12b2c/source-before-live.json`; `.tmp\wp12b2c\run_mutants.ps1`; `nvidia-smi`.

### Final gates (after every live run; GPU idle)

| Gate | Result |
|---|---|
| Full CPU suite with coverage (`.tmp/wp12b2c/suite-2.log`) | 4,501 passed, 28 skipped (platform and symlink-privilege skips), 1 warning, 515.7 s; coverage 87.39 % (required 86.77 %). No decision-62 flake occurred in this run; an earlier run in this task without coverage (`suite-1.log`) also passed (4,499 passed, 28 skipped). |
| `ruff check src tests scripts` | clean |
| `ruff format --check src tests scripts` | 339 files already formatted |
| `flake8 src tests` | clean |
| `mypy` (bare) | no issues in 144 source files |
| `git diff --check` | clean |
| LF (`check_lf.py` over every changed and untracked text file plus the four locals and the 262,144 copy) | all clean; re-run after the final documentation edits |
| Profiles (`load_profiles.py`: tracked, service and ignored local profiles) | 58 of 58 load |
| Bound digests (`verify_bindings.py` over dev, r1-private, native-mask, C06, both vLLM-Omni examples, the four locals and the 262,144 copy) | 82 OK, 0 mismatches; 3 intentional placeholders (both vLLM-Omni examples, the 262,144 copy) |
| Composition (`check_composition.py` over dev, r1-private, native-mask, C06 and the four locals) | 26 of 26 listener and route checks OK, including r1-private `flux2-references-5092f4f106e2c100ca0e9450 +http` and its `flux2-klein-images-edit` route |
| Hash-scope snapshot (`source_snapshot.py check .tmp/wp12b2c/source-before-live.json`) | `changed []`: no runtime source file changed between the snapshot before the first bound report and the end |
| Mutants (`run_mutants.ps1`, fresh isolated copy under `.tmp/wp12b2c/mutant-copy` per mutant, `-o pythonpath=<copy>/src`, import-origin test in every run) | baseline 19 passed; 11 of 11 mutants killed |
| GPU | 0 MiB, no compute process, no project Python process left |

### Not run

- Linux and the H200 (every route).
- External routes (vLLM-Omni FLUX.2 Klein 4B and 9B, SGLang Qwen-Image-2.1): `not_run` live, by decision 63.
- A live mixed-aspect reference case (the crop documented for P3-6).
- The VLM manifest (WP13) and `configs/qwen-image-2-1.example.yaml`.
- A quality review of any candidate; the comparison images are for the user (decision 60).

## Handoff

### Current status

- **WP12-B2c:** `DONE` by the implementer, pending independent review (decision 65: an Opus QA and a Codex review for a hard Claude-implemented task). Nothing is committed.
- **Evaluation route:** the r1-private three-reference FLUX.2 Klein route is qualified and bound at 1,048,576 pixels per reference, through private HTTP and served Images Edit. It is evaluation-only and correction reaches it only through `flux2-klein-images-edit`.
- **Re-runs:** every other HTTP or served report that this task staled was re-run and rebound. All 11 live steps passed, and the GPU is at 0 MiB.
- **Reference cap:** the final value is the user's decision (decisions 60 and 66). Profiles keep 1,048,576.

### What was already done

- **Code:**
  - Decision 59: listener refusal with 422 `reference_too_large`, and a client and harness downscale with provenance.
  - Decision 63: `max_raw_reference_pixels`.
  - Decision 64: the pinned-tokenizer prompt guard, with a setup error when the artifact is missing.
  - The r1-private order `[flux2-klein-images-edit]`.
  - QA P3-1 and P3-3 to P3-6.
  - Tests, profile rebinds and documentation (`docs/editors.md`, `configs/README.md`, the N032 addendum and index, `implementation-notes.md`, STATUS).
- **Live:** the r1-private HTTP and served runs; the decision 60 comparison at 262,144 (unbound); the FLUX HTTP runs for dev, native-mask and C06; the Qwen HTTP run for dev; the SDXL, FLUX and Qwen served runs for dev; the Qwen 2048 capacity-one served run.
- **Gates:** the suite with coverage, lint, mypy, LF, profiles, digests, composition, the hash-scope snapshot, 11 mutants and the GPU baseline, as listed under "Final gates".

### What the next agent must do

- **QA:** review the evidence-hashed changes independently, following decision 65's reviewer rule. The main risks:
  - the listener refusal before admission (`private_flux_evaluation.py`);
  - the new `config.py` validators;
  - the token guard and its tokenizer verification (`flux_prompt_tokens.py`, `openai_images_editor.py`);
  - the harness downscale and cap probe (`flux2_private_http.py`, `images_edit_qualification.py`);
  - the rebinds.

  Reproduce any finding by test before acting on it.
- **PM:** review decisions 1-11 above. Open follow-ups for:
  - the torch-free tokenizer loader;
  - the Qwen HTTP hash-scope gap. This needs a task allowed to edit `qwen21_qualification.py`, followed by a Qwen HTTP re-run;
  - the `Field(le=67_108_864)` literal, at the next planned `config.py` change;
  - served-evidence composition that does not recheck the driver's implementation digest (design question);
  - approval of a 9B tokenizer artifact before the 9B vLLM-Omni example can compose.
- **User:** choose the reference cap from the images under `runs/r2-wp12b2c/compare/`.
- **WP8** may run the r1-private FLUX three-reference route on the cases that have references (decision 69).
- **WP13** re-qualifies the VLM manifest `af347642…`.

### What must not be repeated

- **Re-runs to skip:**
  - The r1-private HTTP and served runs at 1,048,576, unless a hashed file changes.
  - The r1-private service report `5e566fbf…`: the window is unchanged and the gaps are 16 ms.
  - The Qwen 2048 base `105c4c82…`: its hash scope is unchanged.
- **Re-verification to skip:** do not re-verify the WP12-B2b token counts, the Diffusers list resize or the P3-6 center-crop. They are recorded in N032.
- **Do not bind** the 262,144 copy or the WP12-B2b diagnostics.
- **Hashed files that stale evidence again:**
  - A change to `config.py`, `correction_production.py`, `flux2_private_http.py`, `openai_images_correction_route.py` or `openai_images_editor.py` stales every FLUX and Qwen private HTTP report again.
  - A change to `external_openai_services.py`, `private_flux_evaluation.py`, `reference_downscale.py` or `flux_prompt_tokens.py` also stales the FLUX ones.
  - A change to the served driver's files stales the served reports by the recorded-digest rule.
  - Plan such changes together with their re-runs.

## Independent QA (agent review under user delegation)

- **Reviewer:** Claude Code, Opus 5.5, dispatched as `general-purpose` with `model: opus` and adopting `.claude/agents/opus-qa-high.md`. The review skills were applied by hand with PowerShell `git diff`, because Bash is broken in this session.
- **Difficulty and effort:** hard, high.
- **Parallel review:** a separate Codex adversarial review ran under decision 65; this review did not coordinate with it.
- **Scope:** the uncommitted diff against HEAD `357c045` (42 tracked files and 7 untracked files) and the ignored `runs/r2-wp12b2c/`.
- **Constraints kept:** no GPU work, no cloud call, `.secrets/` never read, nothing committed.

### Verdict: PASS WITH FIXES

The claims hold. The listener refusal, the raw ceiling, the prompt-token guard and the P3-1 and P3-3 to P3-6 closures behave as described. Every bound digest recomputes from the current bytes, and no source file changed after the pre-live snapshot.

- **No P0 or P1 finding.**
- **One P2:** a latent performance issue that recurs a recorded lesson. It does not block B2c, but it must be fixed before any external FLUX route is qualified.
- **Fixes:** the ones QA made are documentation and tests only. No hash-scoped source file or profile was touched.

### Findings

**P2-1: the token guard imports torch into the long-lived correction process (`flux_prompt_tokens.py:135-144`).**

- **Evidence:** `_load_tokenizer` loads `transformers.Qwen2TokenizerFast`. QA measured each loader twice in a fresh interpreter (`.tmp/qa-wp12b2c/qa_loader_cost.py`):

  | Loader | RSS added | Load time | Imports torch |
  |---|---|---|---|
  | transformers (current) | 612.6 MiB | 3.0 s | yes |
  | Rust `tokenizers` plus a sandboxed Jinja render of the same `chat_template.jinja` | 39.1 MiB | 0.3 s | no |

  The two loaders gave the same count and the same rendered text on 25 of 25 prompts. The set covered English, Vietnamese (NFC and NFD), Chinese, emoji, CRLF, literal `<|im_start|>`, `<think>` and `<|endoftext|>`, and 511, 512, 512 and 513 tokens (`qa_token_parity.py`).
- **Precedent:** the project already made this move for Qwen admission (`qwen21_editor._PinnedPromptTokenizer`, `qwen21_editor.py:884-943`, R2 WP4 QA).
- **Why it matters:** `correction-serve` keeps the counter for its whole lifetime. This recurs the lesson "An eagerly loaded helper can make a light parent process heavy". QA appended a recurrence note to `tasks/LESSONS_LEARNED.md`.
- **Not a violation of section 6:** a clean import wrote nothing to `TEMP`.
- **Scope today:** only profiles with an external FLUX.2 Klein route, which are the two vLLM-Omni examples. Both are unqualified, `not_run` and bound to placeholders.
- **Fix:**
  - Replace `_load_tokenizer` with `tokenizers.Tokenizer.from_file(tokenizer.json)` plus `jinja2.sandbox.ImmutableSandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, extensions=[loopcontrols])` over the verified `chat_template.jinja`.
  - Keep the before-and-after file verification.
  - Keep QA's new parity test as the gate.
- **Cost:** `flux_prompt_tokens.py` is in the FLUX HTTP and served hash scopes. The fix therefore re-runs 4 FLUX HTTP reports and 5 served reports plus the capacity-one report. Schedule it before the first external FLUX qualification, bundled with the next planned change to a hash-scoped file.

**P3-1: the Qwen HTTP hash scope omits modules that its scoped files import (`qwen21_qualification.py:214`).**

- **Evidence:** QA confirmed the three modules the implementer named (`flux_prompt_tokens.py`, `reference_downscale.py`, `flux_reference_prompt.py`). It also found `external_openai_services.py`, which `correction_production.py` imports and which is in scope.
- **Severity:** low. None of these modules runs on the Qwen private HTTP path:
  - Qwen bindings refuse `reference_max_pixels`;
  - Qwen uses the `edit_instruction_v06` projection;
  - the token guard runs only for FLUX variants.

  A change to these modules can therefore alter the Qwen HTTP result only by breaking the import, which fails loudly.
- **Scope design:** hash scopes are curated by design. A fresh-interpreter probe (`.tmp/qa-wp12b2c/qa_scope.py`) shows that the Qwen HTTP driver loads 49 project modules it does not hash, for example `private_flux_evaluation.py` and `qwen21_component_mapping.py`.
- **Fix:** in the next task allowed to edit `qwen21_*.py`, add the four modules to keep the scope consistent with the FLUX HTTP scope, or write down the scope rule ("modules on the exercised call path"). Pair it with a Qwen HTTP re-run of about 500 s.

**P3-2: the token-guard exemption is keyed on an operator-declared label (`config.py:2483-2493`, `openai_images_editor.py:485-491`).**

- **Reproduction:** QA took the 4B vLLM-Omni example and changed its binding to `runtime_id: editor-serve` with `prompt_tokenizer_path: null`. The result validates (`.tmp/qa-wp12b2c/qa_runtime_label.py`: `ACCEPTED`).
- **Why it matters:** only a binding whose `base_url` is a managed listener in the same profile must be `editor-serve`. Nothing ties an `editor-serve` label to the project listener, and served evidence copies `runtime_id` from the binding. A mislabelled vLLM-Omni route would therefore truncate silently at 512 tokens.
- **Fix:** exempt a FLUX binding from the guard only in one of two cases:
  - it resolves to a managed listener in the same profile (`managed_listener_for`);
  - its evidence carries a WeeLLM `runtime_revision` and `managed_listener_budget`.

  Otherwise require `prompt_tokenizer_path`. This change touches `config.py`, so bundle it with P2-1.

**P3-3: the 9B setup error gives a wrong instruction (`external_openai_services.py:298-301`).**

- **Behaviour:** the fail-closed behaviour is correct under decision 64. It is documented in `docs/editors.md:291`, `configs/README.md:288` and the example's comment.
- **Not a regression:** the 9B example already failed composition on its all-zero evidence digest.
- **Defect:** the top-level message says to install the approved tokenizer files at the configured `prompt_tokenizer_path`. No files can fix the 9B case, because no approved manifest exists. The precise cause ("no approved FLUX.2 Klein tokenizer artifact exists for this model variant") is only in `__cause__`, and `CorrectionProductionError` wraps it again.
- **Fix:** give the unapproved-variant case its own message.

**P3-4: the live proof of the 422 refusal covers `/v1/edit` only (`flux2_private_http.py:1867`).**

- `/v1/images/edits` is covered by the real ASGI app with a test backend (`test_both_endpoints_refuse_an_oversized_reference_with_422`), not by a live call.
- The code path is shared (`service.edit` then `_validate_request`), so the risk is low.
- **Fix:** optionally add an oversized-reference case to the served driver at its next change.

**P3-5: the Configuration audit table omits some retained literals.**

- The omitted literals are `_TOKENIZER_PREFIX`, `PROMPT_TOO_LONG_CODE`, `PROMPT_TOKENIZER_SETUP_CODE`, `_APPROVED_TOKENIZER_MANIFESTS` and `REFERENCE_CAP_PROBE_ID`.
- Each is correctly classified in its source comment (artifact-bound or protocol-bound). The gap is in the audit table only.
- **`Field(le=67_108_864)` (`config.py:1699`):** QA agrees with implementer decision 11.
  - It is a protocol-bound parser pre-bound, equal to `EDITOR_SOURCE_MAX_PIXELS_LIMIT` and to the literal that the neighbouring pre-existing fields use.
  - The validator enforces the real bound.
  - Replace it at the next change to `config.py`. It is not a defect.

**P3-6: a new timing flake outside the diff.**

- **Failure:** `test_qwen_requirement_provider.py::test_planner_deadline_cancels_qwen_and_exits_context_before_returning` failed once in QA's first full run: `exited.is_set()` was false with `cleanup_timeout_seconds=0.002`.
- **Reruns:** the test passed 10 of 10 alone, the file passed 24 of 24, and the second full run passed. Neither the test nor its sources are in the diff.
- **Action:** add it to the decision-62 flaky-test task.

### Implementer decisions (1-11)

- **Four need a user decision; QA recommends recording each as "PM decision pending user review" (decision 58):**
  - **Decision 1 (r1-private orders only `flux2-klein-images-edit`).** It is technically required: correction refuses `project_editor_v1` routes. But it removes the SDXL fallback from an evaluation profile.
  - **Decision 3 (a 16,777,216-pixel raw ceiling).** This resource value lets correction decode up to 16.7 MP before the downscale.
  - **Decision 4 (when to pay the P2-1 re-qualification).**
  - **Decision 5 (approving a 9B tokenizer artifact).** The 9B tokenizer may be byte-identical to the 4B one, but that is unverified offline, and the 9B model carries a non-commercial license.
- **Sound and PM-level:** 2, 6, 7, 8 and 9.
- **Assessed above:** 10 as P3-1 and 11 as P3-5.

### Token guard trace (source evidence)

- **Pipelines:** the pinned Diffusers `Flux2KleinPipeline._get_qwen3_prompt_embeds` (`.venv/.../pipelines/flux2/pipeline_flux2_klein.py:208-263`) and vLLM-Omni `59db6a42` (`.cache/research/vllm-omni-src/.../pipeline_flux2_klein.py:301-335`) do the same thing. Each wraps one `str` prompt as `[{"role": "user", "content": prompt}]` and renders `apply_chat_template(tokenize=False, add_generation_prompt=True, enable_thinking=False)`. It then calls `tokenizer(text, padding="max_length", truncation=True, max_length=512)`.
- **Guard:** the guard renders the same template and counts `tokenizer(text, truncation=False)`, the same as `flux2_editor.require_prompts_within_encoder_limit`.
- **Tokenizer class:** in transformers 5.17, `Qwen2Tokenizer` rebuilds its BPE with its own NFC normalizer and split pre-tokenizer (`tokenization_qwen2.py:36-98`). It takes the vocabulary, merges and post-processor from `tokenizer.json` (`tokenization_utils_tokenizers.py:122-199`). Rust `tokenizers` parity is therefore an empirical property of this pinned file, which is why the parity test is required.
- **Result:** on the real artifact, the guard's count equals the number of tokens the pinned call keeps, whenever it fits. At 513 tokens the pipeline truncates and the guard refuses. Counting differences: none found.

### Fixes QA made (documentation and tests only; no hash-scoped file)

- `tests/unit/test_flux_prompt_tokens.py`: new `test_the_real_tokenizer_count_matches_the_pinned_encoder_call`.
  - It loads the approved 4B tokenizer independently.
  - It pins the exact count of 19 for "Paint the mug cobalt blue."
  - It asserts that the guard equals the pinned encoder call, which truncates, on multilingual and special-token prompts, and on prompts of exactly 512 and 513 tokens.
  - It is skipped when the artifact is absent.
- `docs/note/N041-external-backend-reference-image-handling.md`: an addendum that marks Q1 as historical, records the implementation and adds the QA parity evidence. `docs/note/README.md`: the N041 row is updated.
- `tasks/LESSONS_LEARNED.md`: a recurrence note under "An eagerly loaded helper can make a light parent process heavy".

### Gates (run by QA in the main checkout; `TEMP` and `TMP` under `.tmp/qa-wp12b2c/os-temp`)

| Gate | Result |
|---|---|
| Full suite with coverage, run 1 (`.tmp/qa-wp12b2c/suite.log`) | 4,500 passed, 1 failed (P3-6 flake), 28 skipped; coverage 87.41 % |
| Full suite with coverage, run 2, after QA's test (`suite-2.log`) | 4,502 passed, 28 skipped, 0 failed; coverage 87.42 % (gate 86.77 %) |
| New B2c test files (`test_flux_prompt_tokens`, `test_flux_reference_listener`, `test_wp12_b2c_settings`) | 58 passed, then 19 of 19 in `test_flux_prompt_tokens` after QA's addition |
| `ruff check src tests scripts`; `ruff format --check src tests scripts` | clean; 339 files formatted |
| `flake8 src tests`; bare `mypy` | clean; no issues in 144 source files |
| `git diff --check`; LF (`qa_lf.py`, changed, untracked and all `configs/evaluation/*.local.yaml`) | clean; 83 files, no CRLF |
| Profiles (`load_profiles.py`) | 58 of 58 load |
| Composition (`check_composition.py`, 8 profiles) | 26 of 26 listener and route checks OK |
| Implementation digests (`qa_digests.py`) | every FLUX HTTP (4), Qwen HTTP (1), served (5) and capacity-one (1) report matches the current bytes of its scope, file by file for the served ones; every capability file's `report_sha256` recomputes; every file SHA-256 matches the completion table |
| Hash-scope snapshot (`source_snapshot.py check .tmp/wp12b2c/source-before-live.json`) | `changed []`; the snapshot (08:13) predates the first report (08:18) |
| Mutants (`qa_mutants.py`, isolated copy under `.tmp/qa-wp12b2c/copy` with `-o pythonpath=<forward-slash>/src` and an import-origin test in every run; the copy was removed afterwards) | baseline 485 passed and 1 root-venv test failed as expected (lesson); **15 of 15 QA mutants killed**, all different from the implementer's 11. They covered: `fits` off by one; listener cap inclusive; the raw-ceiling lower bound dropped; the budget limits unchecked; the enforced-peak check off; a probe not above the cap; the served raw ceiling unchecked; the tokenizer re-verify removed; the setup code mapped to unsupported; the executor counter variant unchecked; a binding cap equal to the listener cap refused; the sent-reference digest unchecked; the executor admitting capacity one; the adapter cap check removed; a truncated count |
| Processes | no project Python process left |

### Not verified by QA

- Any live GPU run. The 11 live results are verified through their recomputed evidence, not re-run.
- The decision 60 images; the quality of any candidate.
- Linux and CI.
- `test_correction_production.py` under mutants: it is slow and needs the root venv, and it passed in both main-checkout suites.
- The actual transformers version inside a vLLM-Omni deployment.
- Whether the 9B tokenizer equals the 4B one.

### Current status

WP12-B2c passes independent Opus QA with fixes. Nothing is committed. The Codex review (decision 65) is separate, and its result is not known to this reviewer.

### What was already done

- Every implementer claim was re-verified: digests, scopes, the snapshot, profiles, composition, gates, and 15 new mutants.
- The token guard was traced through the pinned Diffusers and vLLM-Omni source and proven equal to the encoder call on the real tokenizer.
- The loader cost and the torch-free parity were measured.
- Documentation and test fixes were made, as listed above.

### What the next agent must do

- **PM:**
  - Put decisions 1, 3, 4 and 5 before the user.
  - Open one bundled follow-up for P2-1, P3-2 and P3-3 before any external FLUX qualification. It edits hash-scoped files, so plan the FLUX HTTP and served re-runs with it.
  - Add P3-1 to the next task that may edit `qwen21_*.py`.
  - Add P3-6 to the decision-62 task.
- **Codex reviewer and PM:** reconcile the two reviews by runnable evidence.

### What must not be repeated

- Do not re-derive the token parity or the loader cost; the scripts are under `.tmp/qa-wp12b2c/`.
- Do not re-run the full suite for this diff unless code changes.
- Do not edit hash-scoped source or profiles to fix P2-1, P3-2 or P3-3 without scheduling the re-runs.
