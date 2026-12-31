> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 WP12-B1: live GPU re-qualification of SAM 3, managed llama.cpp and SDXL

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

## Task brief

- **Task name:** R2 WP12-B1, live GPU re-qualification of SAM 3, managed llama.cpp and SDXL, including the served `POST /v1/images/edits` endpoint of `editor-serve` (B1 of the WP12-B brief in [R2 WP12](R2_WP12_INDEPENDENT_SERVICES_TASK.md)).
- **Responsible role:** AI Engineer / QA (delegated live runner).
- **Task difficulty and assigned model:** hard. Claude Code, Claude Opus 5.5, `.claude/agents/opus-implementer-high.md`.
- **Reasoning effort and reason:** high. Live GPU work plus evidence binding, where a mistake silently breaks qualified routes.
- **Preloaded skills:** `gpu-live-run`, `config-audit`, `handoff-report`.
- **Objective:** regenerate current SAM 3, managed llama.cpp VLM and SDXL (base capability, editor smoke, service concurrency, served Images Edit endpoint) evidence on the current stack, and bind the new digests into the profiles that reference them. Measure the P2-A batch-window arrival gaps for SDXL under the real HTTP transport.
- **Current status:** see the completion report.
- **What was already done:** WP2 and WP5 established the SDXL and SAM procedures; WP10 added the VLM driver `scripts/wp10_vlm_live_requalification.py`; WP12-A2 added the served endpoint and the P2-A admission timestamps. Every SDXL service and HTTP report and the WP10 manifest are stale.
- **Scope and affected files:** new evidence under ignored `runs/r2-wp12b1/`; SDXL evidence paths and digests in `configs/dev.yaml`, `configs/services/editor-sdxl.example.yaml`, the four `configs/r1-*.example.yaml` profiles and the ignored `configs/evaluation/*.local.yaml` profiles that bind them; the `sdxl-images-edit` capability evidence path and digest in `configs/dev.yaml`; a served-endpoint qualification driver (new module) with CPU tests; `service-info` batch observations for every managed backend (`editor_service.py`), if needed to measure HTTP arrival gaps; documentation.
- **Expected output:** passing `gpu_live` reports, bound digests, the measured arrival gaps, this record and a handoff.
- **Acceptance criteria:** each live harness passes; `editor-serve` composes with the new SDXL evidence; the `sdxl-images-edit` route loads with its live evidence; the GPU returns to baseline after each heavy step; the CPU gates in the brief pass.
- **Constraints and security cautions:** one heavy model at a time; bounded waits; stop every process started; outputs under `runs/`; no download, cloud or paid call; never read `.secrets/`; no commit; no heredoc, here-string or `sed -i`; mutants only on an isolated copy under `.tmp/wp12b1/`; `config.py` is owned by the concurrent WP9-A agent and is not edited here.
- **What must not be repeated:** re-binding stale reports; writing evidence by hand; claiming an edit is correct from an HTTP 200.

### Configuration impact

- **Evidence bindings (artifact-bound):**
  - SDXL `editor.local.service` and `editor.local_services.sdxl.service` `capability_evidence_path`/`capability_evidence_sha256` and `concurrency_evidence_path`/`concurrency_evidence_sha256` (`LocalEditorServiceSettings` in `config.py`). Profiles: `configs/dev.yaml` (one YAML anchor), `configs/services/editor-sdxl.example.yaml`, `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`, and the ignored `configs/evaluation/*.local.yaml` profiles that bind the same reports. `configs/linux-h200.yaml` keeps its fail-closed placeholder (Windows evidence is never bound to the Linux host).
  - `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path`/`capability_evidence_sha256` (`OpenAIImagesEditorSettings`) in `configs/dev.yaml`. `configs/services/correction.example.yaml` binds a hypothetical remote HTTPS endpoint (`editor.internal.example`), so loopback evidence does not apply there and its placeholder stays.
  - Failure tests: an existing mismatched-digest test for each binding kind (cited in the audit).
- **Batch window (configurable):** `editor.local*.batch_window_milliseconds` (`LocalEditorSettings`, `StrictInt`, 0-1,000). Changed only if the measured HTTP arrival gaps justify it, with an override test. Outcome: the measurements justified it, and the SDXL value moved from 10 to 100 ms (see the audit).
- **Served-endpoint qualification driver:** new operator inputs are command arguments validated by the driver: profile, route, source image and its SHA-256, output directory, prompt, seed, strength, round count and poll interval. Every timeout comes from the listener and binding settings: readiness from `worker_startup_timeout_seconds`; teardown and settle from `graceful_shutdown_seconds + worker_shutdown_seconds + worker_kill_seconds`; requests from the binding's `request_timeout_seconds`. Only the poll interval is an argument. No new profile key.
- **`service-info` batch observations:** protocol-bound disclosure change (no setting), if made.
- **Not affected:** `config.py` (owned by the concurrent WP9-A agent), model identity, device, dtype, geometry, steps, guidance, strength, seeds in profiles, lifecycle settings.

## Completion report

**Current status:** done. Every live harness in scope passed on the current stack. The SDXL base, service and served-HTTP evidence is bound, and the VLM manifest is written. All CPU gates pass. Nothing is committed.

**Host and pins:**
- Host: Windows 11 (10.0.26200), NVIDIA GeForce RTX 5070 Laptop GPU 8,151 MiB, driver 616.92, Python 3.12.10.
- Runtime: torch 2.14.0+cu130 (CUDA 13.0); Diffusers 0.41.0.dev0 at `e0118ade2f60234c41bacf40330a7e2f61108849` (label `diffusers-0.41.0.dev0-e0118ade2f60`); transformers 5.17.0; openai 3.13.0; uvicorn 0.52.4; starlette 1.6.0; python-multipart 0.0.32; managed llama.cpp b10883 (`91f6a6cf361385700bbe15981f0f39909df77498`).
- WeeLLM was not used; FLUX and Qwen are B2/B3.

`nvidia-smi` read 0 MiB before and after every heavy step (`runs/r2-wp12b1/gpu-log/`) and at the end (`final-baseline.txt`). No `llama-server`, `editor-serve` or worker process remained.

### Per-component results

| Component | Evidence (under `runs/r2-wp12b1/`) | SHA-256 | Result |
|---|---|---|---|
| SAM 3 live smoke | `sam3-live/sam3-live-smoke.json` | `ea2b0c3e3e29…` | Passed, 7 cases; concurrent overlap observed, max batch 2. Startup 8.6-10.0 s, inference 1.5-3.0 s per case. Peak board 2,994 MiB, then 0. transformers 5.17.0, `facebook/sam3` rev `3c879f39…`, bfloat16. 16:02:43-16:04:14 local. No profile binds SAM 3 evidence. |
| SDXL base capability and editor smoke | `sdxl-base/sdxl-editor-qualification.json` (manifest `sdxl-base-request.json`) | `36020fa60bf9…` | Passed, 5 cases at 1536x1024. Single calls: 31.6 s (empty), 22.6 s (full), 23.7 s (partial). Two-item batch 42.2 s. Partial inside/outside MAE 5.67/1.95; full 25.47. Peak 7,254 MiB, then 0. `config_sha256 31f7ffec…`, implementation `d3c9c61f…`. 16:12:34-16:15:07. |
| SDXL service concurrency (bound) | `sdxl-service-4/sdxl-editor-service-concurrency.json` | `4c5ac5bedcc1…` | Passed at the 100 ms window. Two requests were admitted in the same tick and coalesced into one batch of 2. Startup 8.3 s, inference 25.7 s, batch 55.3 s wall. Deadline sibling isolated. Peak 7,254 MiB, then 0. Service config `b3e6e808…`, implementation `504f2617…`. 17:07:05-17:09:12. |
| SDXL served `POST /v1/images/edits` (bound) | `sdxl-images-edit-4/images-edit-qualification.json` and `images-edit-capability.json` | report `a040ced85037…`, evidence `6fe487cadc04…` | Passed; see below. 10:11:43-10:18:32 UTC. |
| Managed llama.cpp VLM | `vlm/evidence-manifest.json` (schema `r2-wp10-live-evidence-manifest-v2`, 6 files, 13 per-call records) | `112b2ab1f9c3…` | All passed; see below. 10:20:25-10:22:10 UTC. **Superseded:** stale after the WP9 `config.py` change. The current manifest is `vlm-post-wp9/` (`af34764208c2…`); see the last section. |

**Superseded or failed runs, kept as records:**
- `sdxl-service/` (run 1): passed, but may have overlapped the accidental spawn described in `tasks/LESSONS_LEARNED.md`.
- `sdxl-service-2/`: failed; resources did not return to baseline while a concurrent pytest was running.
- `sdxl-service-3/`: passed at the old 10 ms window; superseded by the window change.
- `sdxl-images-edit/` (HTTP run 1): every case passed, then failed teardown because of a single post-kill port probe, now a bounded poll.
- `sdxl-images-edit-2/`: failed, no round micro-batched at 10 ms.
- `sdxl-images-edit-3/`: passed at 10 ms with 1 of 3 rounds batched; superseded.

**Served endpoint (`sdxl-images-edit-4`):**
- **Listener:** `configs/dev.yaml` `editor.local` (`&sdxl_editor`), `sdxl-editor` on `http://127.0.0.1:8100/v1`, plaintext loopback, no inbound key. `images_edit` uses `openai_alpha` masks with `seed` and `strength` extensions. `max_concurrent_requests` 2, batch window 100 ms, GPU 0, `host_lease`.
- **Binding:** `sdxl-images-edit`, `openai-3.13.0`, extensions `[seed]`, concurrency 2, request timeout 480 s.
- **Refusals:** `model_mismatch`, `mask_invalid` and `mask_geometry_mismatch` (all 400), with no request admitted.
- **Edits:** full 35.5 s (inside MAE 20.61); partial 35.3 s (inside 6.42, outside 1.40); partial with strength 0.75, 32.3 s (inside 5.11, outside 1.44).
- **Concurrent rounds:** 5 rounds of 2 simultaneous callers, each on its own SDK client. Every round was one batch of 2, taking 54.3-57.3 s per batch.
- **Resources:** peak board 7,254 MiB and 0 MiB after. Peak owned-tree RSS 9,589,403,648 bytes. Whole-host CPU mean 19.8 % and max 57.9 %; another agent's pytest was running at the same time.
- **Teardown:** process and tree reaped; the endpoint refused on the second probe.
- **Implementation:** `87abb4dd…`, re-verified against the current bytes.

**Measured P2-A arrival gaps (served HTTP, SDXL, 1536x1024 PNG sources):**

| Run | Window | Gaps (ms) | Batched rounds |
|---|---|---|---|
| `sdxl-images-edit-2` | 10 | not recorded (the failure record did not yet keep rounds) | 0 of 3 |
| `sdxl-images-edit-3` | 10 | 46, 0, 31 | 1 of 3 |
| `sdxl-images-edit-4` | 100 | 0, 31, 0, 31, 16 | 5 of 5 |

`admitted_monotonic` comes from `time.monotonic()`, which ticks about every 15.6 ms on this Windows host, so every gap is a multiple of one tick and true gaps may be up to one tick larger (at most about 62 ms observed). The in-process service smoke admits both callers in the same tick (gap 0). HTTP transfer and multipart parsing of a 1.6 MB source are what spread the arrivals.

**Managed llama.cpp VLM** (per-run profiles `configs/evaluation/wp10-b1-*.local.yaml`, thinking off unless noted). `config.py` SHA-256 was `b6cbdf42…` before and after the runs.

| Run | Result | Peak board |
|---|---|---|
| `qwen-live-smoke` (fox/car) | passed; startup 9.5 s; calls 3.9 s and 0.7 s; fox orange and car blue | 2,340 MiB |
| `qwen-audit-smoke` (fox, "a red fox sitting in the snow") | passed schema; recommendation `unchanged`, with the snow requirement marked `not_applicable` although the image shows grass (quality observation, same as WP10) | 2,340 MiB |
| `qwen-concurrency-smoke` | passed; overlap 4.14 s within 4.22 s wall; 2 leases | 2,190 MiB |
| `stages` (`b1-off-stages`, token `c215a98b1ff0`) | planner 4 requirements; gate `awaiting_review` (`reviewed_replay_required`); verifier `reject`; 21.0 s wall | 2,340 MiB |
| `stages` thinking on, budget 1,024, reasoning persisted (`b1-on-probe`, token `a9d9463be1b0`) | gate `needs_review` (`observation_unresolved`); verifier `reject`; 33.7 s wall | 2,340 MiB |

Audit-plan digests equal WP10's (`14d46946…` off, `f527326f…` on).

**Visually checked images:**
- **SDXL base:** `candidate-partial.png` (mug preserved, subtle local edit) and `candidate-full.png` (whole scene regenerated, as expected for a full mask).
- **SDXL service:** `sdxl-service-3/candidate-service-concurrency-a.png` and `sdxl-service-4/candidate-service-concurrency-b.png` (handle regenerated inside the box, outside preserved).
- **Served HTTP run 2:** `source.png`, `candidate-full.png` (light-blue mug, whole scene regenerated), `candidate-partial.png` and `candidate-round1-caller1.png` (local handle edits, outside preserved).
- **Served HTTP run 4:** `candidate-partial_strength.png` and `candidate-round3-caller1.png`. Its full and partial candidates are byte-identical to run 2's.
- **Observed limitation:** the partial edits do not recolour the mug to the prompt's "blue". That is SDXL inpainting quality inside a quarter-margin box, not a transport defect. An HTTP 200 is not treated as proof of a correct edit.

**Bindings:**
- **SDXL base and service evidence.** Base `36020fa6…` and service `4c5ac5be…` are bound in:
  - `configs/dev.yaml` (anchor);
  - the four `configs/r1-*.example.yaml`;
  - `configs/evaluation/{r1-claude-greedy,r1-qwen-5120-c06,r1-qwen-official-vl-c06,r2-wp3-tags-mug-no-cloud}.local.yaml`.

  All nine compose `sdxl-qualified-e23d53e4bb67282ee3186dfc` through `managed_service_server._load_editor_capabilities`.
- **Route evidence.** `sdxl-images-edit` evidence `6fe487ca…` is bound in `configs/dev.yaml` and loads through `openai_images_config_from_settings`. The FLUX and Qwen routes still fail closed.
- **`configs/services/editor-sdxl.example.yaml`** keeps its HEAD binding. It targets GPU 1, and both the old and the new reports were captured on GPU 0. It was already non-composable at HEAD (PM decision pending user review).
- **Deliberately unchanged:** `configs/linux-h200.yaml` keeps its placeholder and its 10 ms window. The WP10 per-run `wp10-*.local.yaml` profiles are historical and were not rebound.

**Driver fixes found live.** Each fix is in `images_edit_qualification.py` with a CPU test:
- a bounded port-release poll replaces a single post-kill probe;
- the failure record keeps the measured rounds and gaps;
- inconsistent host-CPU counter pairs are discarded (one 165 % sample appeared in run 3's report).

### Tests run

- Full suite: `pytest -q -p no:cacheprovider --basetemp=.tmp/wp12b1/pytest-full2 --cov=image_correction --cov-branch --cov-fail-under=86.77`, with `TEMP`/`TMP` under `.tmp/wp12b1/os-temp` and no `CUDA_VISIBLE_DEVICES`. Result: 4,240 passed, 28 skipped, 1 warning; total branch coverage 87.09 %. A QA-WP9 full pytest ran concurrently.
- The first full run failed two gates: the route-profile placeholder assertion, and coverage at 86.72 %. The test was updated for the bound route (a fresh checkout without `runs/` must still fail closed), and runner, plan and sampler tests raised the new module from 63.65 % to 88.07 %.
- Static checks: `ruff check src tests scripts` clean; `ruff format --check` 325 files formatted; `flake8 src tests scripts` exit 0; `mypy` no issues in 139 source files.
- `tests/unit/test_images_edit_qualification.py`: 56 tests. The in-process runner tests use a fake Job that serves the real `create_editor_app` on a loopback thread; no OS process is started.
- `tests/unit/test_editor_route_profiles.py` updated.
- Mutants: 6 of 6 killed on an isolated copy (`.tmp/wp12b1/mutants/work`, `-o pythonpath=<copy>/src`, origin-assertion test). The six mutants were: micro-batch predicate, CPU upper bound, first-probe release, default-strength guard, poll lower bound, and evidence without batching.
- Profiles: 41 of 44 YAML files under `configs/` load. The other three are not runtime profiles: `evaluation/sprint4-cases.yaml`, `evaluation/wp9-diagnostic-cases.yaml` and `hosts/gpu-host.example.yaml`.
- Repository checks: `git diff --check` clean; LF only in all 63 changed, new and local-profile files; `AGENTS.md` and `CLAUDE.md` byte-identical; `runs/` has 163 entries (162 plus `r2-wp12b1/`).

### Tests not run

- SAM 3 parity.
- FLUX and Qwen served endpoints (B2/B3).
- The SDXL service example on GPU 1.
- Any Linux live run: the served-endpoint runner is Windows-Job only, and its in-process runner tests are skipped off Windows.
- vLLM and SGLang VLM live runs.
- Remote HTTPS listeners.

## Configuration audit

| Operational value or behavior | Configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| SDXL base and service evidence path and digest | `editor.local.service` / `editor.local_services.sdxl.service` `capability_evidence_*`, `concurrency_evidence_*` | exact digest and path verified before composition; the stored config and implementation hashes must match | dev anchor, four r1 examples, four evaluation locals (new); service example (HEAD binding, GPU 1) | `test_managed_service_server.py::test_editor_evidence_requires_exact_configured_digest`; live: after the window change, composition failed with "service concurrency evidence is stale" until the rebind | artifact-bound |
| `sdxl-images-edit` capability evidence | `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` / `_sha256` | `load_openai_images_capability_evidence` (size, hash, fields against the binding) | `configs/dev.yaml` | `test_external_openai_services.py::test_openai_images_evidence_rejects_hash_and_size_before_parse`; `test_editor_route_profiles.py::test_correction_reaches_managed_editors_only_through_images_edit` (the bound route loads; placeholders and missing evidence fail closed) | artifact-bound |
| SDXL batch window, 10 to 100 ms | `editor.local*.batch_window_milliseconds` for SDXL blocks | `StrictInt` 0-1,000; covered by the service evidence hash | dev anchor, four r1 examples, four evaluation locals, service example (all with a measurement comment) | `test_sdxl_batch_window_comes_from_the_profile_and_overrides_reach_the_service` (100 from the profile; a 250 override reaches `EditorServiceConfig` as 0.25 s and changes `_service_config_sha256`); live HTTP 5 of 5 batched | configurable (PM decision pending user review) |
| `service-info` `recent_batches` for every backend | `editor_service.py` response | — | — | `test_service_info_lists_sdxl_batches_with_admission_times_and_no_pid` | protocol-bound |
| Driver inputs: route, source, SHA-256, output, prompt, seed, strength, rounds, poll | command arguments | route must be a keyless loopback SDXL binding on one managed listener; source and output under `runs/` and output new; strength in (0, 1) and different from the profile default; prompt bounded by both envelopes | commands in this record | `test_plan_refuses_invalid_inputs_before_anything_starts` (16 cases); `test_plan_refuses_the_profile_default_strength`; `test_binding_selection_refuses_*`; CLI refusal test | configurable |
| Driver timeouts | derived: readiness `worker_startup_timeout_seconds`; teardown and settle `graceful_shutdown_seconds + worker_shutdown_seconds + worker_kill_seconds`; request `request_timeout_seconds` | from validated profile fields | `configs/dev.yaml` | `test_plan_derives_every_bound_from_the_profile` | configurable (profile-derived) |
| Rounds 1-8, poll 50-5,000 ms, seed bound, report and `service-info` byte caps, CPU sample cap | driver constants | parser bounds | — | plan refusal cases (0, 9, 49, 5,001, -1) | protocol-bound |
| Partial box margin divisor 4, mask-locality thresholds (0.5 inside, 12 outside) | driver constant; thresholds imported from `editor_smoke` | same box and criteria as the base smoke | — | `test_mask_locality_bounds_and_metrics` | protocol-bound (shared qualification criterion) |
| Wrong-model probe name and loopback placeholder key | driver constant; `OPENAI_IMAGES_LOOPBACK_PLACEHOLDER_KEY` | fixed | — | exercise tests (the refusal is `model_mismatch`) | protocol-bound |
| Port counts as free only on refusal; bounded release poll | `port_is_free`, `wait_for_port_release` | fail closed | — | `test_live_run_fails_closed_before_any_process_or_output`; `test_port_release_is_polled_until_refused_and_fails_closed_on_deadline` | safety-bound |
| VRAM return tolerance | `_VRAM_RETURN_TOLERANCE_MIB` (existing, from `editor_smoke`) | fixed | — | `test_sampler_tracks_peaks_and_summarizes_cpu` (`_gpu_returned`) | safety-bound |
| Inconsistent CPU counter pairs discarded | `_cpu_percent` | measurement validity | — | `test_host_cpu_discards_inconsistent_counter_pairs` | protocol-bound |
| Live runner is Windows-Job only | `run_images_edit_qualification` | clear refusal on other platforms | — | `test_live_run_fails_closed_before_any_process_or_output` (`linux`) | safety-bound |
| VLM per-run profiles | `configs/evaluation/wp10-b1-*.local.yaml` (ignored), written by the WP10 driver | WP10 validation | five local profiles | existing `test_wp10_requalification_script.py` | configurable |

No unclassified runtime literal remains in the changed path. One known limitation, not changed here because `editor_service.py` is in the SDXL, FLUX and Qwen hash scopes: `admitted_monotonic` uses `time.monotonic()`, whose Windows tick of about 15.6 ms limits gap resolution. `time.perf_counter()` would resolve it, but it would stale every editor service report.

In the QA fix round, the `batch_window_milliseconds` row gained YAML-loader tests: `test_sdxl_batch_window_non_default_loads_through_the_yaml_loader` (250 reaches the anchor and its alias, and 0.25 s reaches the service) and `test_sdxl_batch_window_invalid_values_fail_through_the_yaml_loader` (1001, -1, `"100"`, 100.0 and null are refused, with the chained cause asserted).

## QA fix round

QA (agent review under user delegation) returned **APPROVE WITH FIXES**, with the evidence intact (88 hash checks). Every fix is test-only or a comment. No hash-scoped file, no `runs/` content, no profile value and no live GPU work changed, and nothing is committed. WP9 was committed separately as `9d9b787`; these B1 changes stay uncommitted.

### Fixes

All fixes are in `tests/unit/test_images_edit_qualification.py`, now 68 tests, except P3-5.

| QA item | Fix | Test(s) | Mutant |
|---|---|---|---|
| P2-1 | a timed-out port probe fails closed in both `port_is_free` and `wait_for_port_release` | `test_a_timed_out_port_probe_fails_closed` | m2 killed |
| P2-2 | the in-process runner with `wait_for_port_release` returning `(False, 3, "accepted")` writes the failure record (`error_type: teardown`, `endpoint_gone: false`, measurements kept) and no report or evidence | `test_live_runner_refuses_to_publish_while_the_endpoint_still_accepts` | m5 killed |
| P3-1 | a test double repaints outside the partial box, so the exercise locality check (:804-805) refuses the partial edit. The round-candidate path (:904) is pinned as a known gap. | `test_exercise_refuses_a_partial_edit_that_changes_pixels_outside_its_mask`, `test_round_candidates_are_not_locality_checked_known_gap` | m1 killed |
| P3-2 | a refusal that reaches the scheduler (:779), and a service that is fresh by admission count but has a batch history (:733) | `test_exercise_refuses_a_refusal_that_reached_the_scheduler`, `test_exercise_refuses_a_service_that_already_reports_batches` | m4 and m7 killed |
| P3-3 | `batch_window_milliseconds` through the real YAML loader: 250 accepted; 1001, -1, `"100"`, 100.0 and null refused | the two YAML-loader tests above | — |
| P3-5 | a comment beside both SDXL evidence bindings in `configs/services/editor-sdxl.example.yaml`: they are GPU-0 placeholders from another configuration and fail verification until a GPU-1 run of this profile is bound. No value changed. | QA verifier: that example still fails closed ("stale for this configuration") | — |
| P3-7 | the autouse spawn guard records each `WindowsJob()` attempt and fails the test at teardown, because the runner's `except BaseException` would otherwise turn the assertion into a failure record. Fixture only; the module is unchanged. | Checked on the isolated copy: a scratch test that swallows the guard's `AssertionError` errors at teardown ("a CPU test tried to start editor-serve") | — |

### Known gaps and risks

These are recorded here; the PM carries them into STATUS.

- **Round candidates have no locality check (confirmed).** `_concurrent_round` writes `candidate-round{i}-caller{j}.png` after checking only status, candidate presence and (through `_call_edit`) source-size PNG geometry. `require_mask_locality` runs only on the single `partial` and `partial_strength` edits. A server that edits locally for single requests but not inside a micro-batch would still qualify.
  - The driver was deliberately not changed, because that would stale the bound HTTP evidence (`images_edit_qualification.py` is in its implementation hash).
  - The live run-4 round candidates I visually checked were local, which is visual evidence only.
  - The fix belongs to the next driver change (for example B2's WeeLLM extension), followed by a re-run. `test_round_candidates_are_not_locality_checked_known_gap` must then be inverted.
- **`recent_batches` exposure (low risk).** `service-info` now returns recent request IDs (`images-edit-<uuid>` or caller-supplied IDs) and admission times for every backend. On the keyless plaintext loopback listener any local process can read them. They carry no image or prompt content, but a caller-supplied request ID is visible to other local callers. Non-loopback listeners already require HTTPS and the inbound service key. Accepted as a known low risk (PM decision pending user review).
- **Linux has no served-endpoint runner (P2-3).** `run_images_edit_qualification` needs Windows Job ownership and refuses other platforms. The `configs/linux-h200.yaml` Images Edit routes therefore cannot be qualified yet and keep their fail-closed placeholder digests. A Linux runner needs a process-group and cgroup ownership adapter.

### QA fix-round evidence

All results below are CPU-only (unit, mock_contract and in-process loopback); no live GPU work was run.

- **Driver tests:** `pytest tests/unit/test_images_edit_qualification.py` passed, 68 tests.
- **Full suite:** `pytest -q -p no:cacheprovider --basetemp=.tmp/wp12b1/pytest-full3 --cov=image_correction --cov-branch --cov-fail-under=86.77`, with `TEMP`/`TMP` under `.tmp/wp12b1/os-temp` and no `CUDA_VISIBLE_DEVICES`. Result: 4,273 passed, 28 skipped, 1 warning; branch coverage 87.10 %.
- **Static checks:** `ruff check src tests scripts` clean; `ruff format --check` 325 files formatted; `flake8` exit 0; `mypy` no issues in 139 source files.
- **Mutants:** `.tmp/wp12b1/run_mutants.py` ran on an isolated copy (`.tmp/wp12b1/mutants/work`, `-o pythonpath=<forward-slash copy>/src`, with an import-origin test). 11 of 11 were killed, including QA's m1, m2, m4, m5 and m7 using QA's exact mutant strings.
- **Evidence re-verification:** `.tmp/qa-b1/verify_evidence.py` ran 88 checks and 86 passed. The 2 failures are the expected fail-closed composition of the GPU-1 `editor-sdxl.example.yaml`. The per-file HTTP implementation hashes are unchanged.
- **Composition:** `.tmp/wp12b1/check_sdxl_composition.py` shows all nine bound profiles composing `sdxl-qualified-e23d53e4bb67282ee3186dfc`.
- **Repository checks:** `git diff --check` clean; the changed files are LF with no trailing whitespace.

## VLM re-qualification after the WP9 ceiling change

**Why.** WP9-B raised `VLM_DIAGNOSTIC_PAID_CALL_CEILING` from 15 to 25 in `src/image_correction/config.py` (commits `f1e7f85` and `66f46bc`, user decisions 47 and 48). `scripts/wp10_vlm_live_requalification.IMPLEMENTATION_SOURCES` hashes the `config.py` bytes, so the B1 manifest `runs/r2-wp12b1/vlm/evidence-manifest.json` (`112b2ab1…`) is stale. Recomputed against HEAD, its only mismatch is `config.py` (39 of 40 entries still match). It is kept as a superseded record and must not be rebound.

**Procedure.** The procedure was identical to B1: same driver, base profile, inputs, timeouts and step order. Only the new `b1r-*` labels and a new output root differ, so the B1 evidence stays intact.
- **Code and host:**
  - Tree: HEAD `5282ef8`, clean. Its only change after `66f46bc` is in `docs/note/N029…` and `tasks/STATUS.md`, so source, scripts and configs equal `66f46bc`.
  - `config.py` SHA-256 was `cb8597c4…` before and after the run.
  - Host: RTX 5070 Laptop 8 GB, driver 616.92, managed llama.cpp b10883 (`91f6a6cf…`).
- **Commands**, with `TEMP`/`TMP` under `.tmp/wp12b1/os-temp` and `CUDA_VISIBLE_DEVICES` unset:
  - `scripts/wp10_vlm_live_requalification.py profile --base configs/dev.yaml --label <b1r-off-image|b1r-off-audit|b1r-off-concurrency|b1r-off-stages> --output-root runs/r2-wp12b1/vlm-post-wp9 --thinking off`;
  - `... profile --base configs/dev.yaml --label b1r-on-probe --output-root runs/r2-wp12b1/vlm-post-wp9 --thinking on --thinking-budget 1024 --persist-reasoning-text`;
  - `.tmp/wp12b1/run_vlm_sequence_rerun.py`, which runs in order:
    - `qwen-live-smoke` (fox/car);
    - `qwen-audit-smoke` (fox, "a red fox sitting in the snow");
    - `qwen-concurrency-smoke`;
    - `stages` for `b1r-off-stages` and `b1r-on-probe`, both with the same job, authorization and verifier directory as B1, `--gpu-sample-seconds 0.5 --confirm-live`, and a 900 s bound per step;
  - `... manifest --output-root runs/r2-wp12b1/vlm-post-wp9 --exclude logs --profile <each of the five b1r profiles> --evidence-class "gpu_live (managed llama.cpp b10883, R2 WP12-B1 re-run after the WP9 ceiling change): …"`.
- **GPU baselines:**
  - `runs/r2-wp12b1/gpu-log/vlm-post-wp9-before.txt` and `-after.txt`: 0 MiB of 8,151 MiB at both ends.
  - Every step also read 0 MiB before and after (`vlm-b1r-*-before.txt` and `-after.txt`).
  - No foreign GPU process or pytest was running, and no `llama-server` remained.
  - No paid or cloud call was made.

**Result (GPU live, 11:53:42-11:55:16 UTC; all passed):**

| Run | Result | Peak board |
|---|---|---|
| `qwen-live-smoke` | startup 2.7 s; calls 3.5 s and 0.7 s; fox orange, car blue | 2,340 MiB |
| `qwen-audit-smoke` | passed; recommendation `unchanged` (same snow/grass quality observation as B1) | 2,340 MiB |
| `qwen-concurrency-smoke` | overlap 4.02 s within 4.09 s wall; 2 leases | 2,190 MiB |
| `stages` thinking off (token `445ca874727b`) | 4 requirements; gate `awaiting_review` (`reviewed_replay_required`); verifier `reject`; 19.7 s | 2,340 MiB |
| `stages` thinking on, budget 1,024 (token `cc2d615a82f5`) | gate `needs_review` (`observation_unresolved`); verifier `reject`; 32.9 s | 2,340 MiB |

The audit-plan digests equal B1 and WP10 (`14d46946…` off, `f527326f…` on), and there were no cleanup errors.

**New manifest.** `runs/r2-wp12b1/vlm-post-wp9/evidence-manifest.json`, SHA-256 **`af34764208c29c2985a15226cde082be0f242d4b8e0c2118a52e40a803fd05cf`**. Schema `r2-wp10-live-evidence-manifest-v2`, with 6 evidence files, 13 per-call records, and `config.py` bound at `cb8597c4…`.

**Binding.** No profile or tracked configuration binds a VLM manifest digest. The WP10 manifest is a record, not an enforced gate, and a search of `configs/` for `112b2ab1`, `evidence-manifest` and the B1 VLM path found only the per-run `output_directory` of the `wp10-b1-*` local profiles.
- **Replacement.** The rerun is bound through the five new ignored per-run profiles, `configs/evaluation/wp10-b1r-*.local.yaml`, which the manifest hashes, and through this record, where the component row now points to the new manifest.
- **Unchanged.** The `wp10-b1-*` and `wp10-p2-*` profiles are historical run profiles and stay as they are.
- **For the PM.** `tasks/STATUS.md` still cites `112b2ab1…`; it is PM-owned and was not edited.

**Verification** (`.tmp/wp12b1/verify_vlm_manifest.py`, which recomputes every digest a manifest binds against the working tree):
- **New manifest:** 40 of 40 match HEAD (evidence, implementation sources including `config.py`, profiles, 13 records and the reasoning texts).
- **Old manifest:** 1 mismatch, `config.py`.
- **QA's script:** `.tmp/qa-b1/verify_evidence.py`, unedited, still checks the old manifest. It reports 88 checks with 3 expected failures: the old manifest's `config.py`, and the fail-closed GPU-1 `editor-sdxl.example.yaml` twice. Every SDXL base, service and HTTP binding and every profile composition still passes after the WP9 commits.

**Gates (CPU):**
- Full suite: `pytest -q -p no:cacheprovider --basetemp=.tmp/wp12b1/pytest-full4 --cov=image_correction --cov-branch --cov-fail-under=86.77`, with `TEMP`/`TMP` under `.tmp/wp12b1/os-temp` and no `CUDA_VISIBLE_DEVICES`. Result: 4,291 passed, 28 skipped, 1 warning; branch coverage 87.12 %.
- Static checks: `ruff check src tests scripts` clean; `ruff format --check` 325 files formatted; `flake8` exit 0; `mypy` no issues in 139 source files.
- Repository checks: `git diff --check` clean; this record and the five new local profiles are LF.

Nothing is committed.
