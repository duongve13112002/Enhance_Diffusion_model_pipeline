> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FLUX2-GEN a1: independent Sol review

**Verdict: FAIL.** Independent pass: one reproduced P1 and three reproduced P2 bug classes. Post-pass comparison additionally confirms Claude's Qwen batching and disabled-policy regressions; see the separate comparison below. Commit `c2305c0327b82dd1cecd4b12eea94edef7354785` against its parent; branch `r3-flux2-gen-20261009`. Review only: no worktree source edits, dependency changes, Git writes, GPU, models, downloads, provider calls or network.

## Independent findings

The independent pass was frozen in [.tmp/flux2-sol-review/independent-pass.md](../.tmp/flux2-sol-review/independent-pass.md) before checking for the Claude review. Reproduction source is [sol-review-probes.py](../.tmp/flux2-sol-review/sol-review-probes.py). Every probe uses synthetic data or labelled doubles; a synthetic `gpu_live` record exercises validation and is **not** GPU evidence. Commands and selections: [commands.md](../.tmp/flux2-sol-review/commands.md).

### S1 — P1: generation qualification survives a different safetensors artifact manifest

- **Location:** `src/image_correction/config.py:2025` newly admits FLUX safetensors generation; `src/image_correction/managed_service_server.py:519` inventories the generation binding but never includes `safetensors_package` (`:587-613`).
- **Bug class/root cause:** incomplete immutable artifact identity at an operation qualification boundary. The loader consumes this package (`src/image_correction/editor_safetensors.py:880-885,907-914`), while generation records bind only policy, implementation, labels and deployment (`src/image_correction/image_generation.py:660-674`). Deployment contains `generation_listener_digest(local)` (`src/image_correction/managed_service_server.py:291-296`), and package labels stay fixed for the layout (`src/image_correction/config.py:2122-2135`). Thus different verified packages of one layout can retain generation qualification.
- **Exact probes:** `test_generation_digest_binds_safetensors_package` varies snapshot path, manifest path and manifest SHA256 across both complete snapshots and architecture components: six assertions fail because each changed selection retains the original digest. Complete-snapshot digest: `d3806266d132b46d3b85b62d5416c10373f60acd1ab7e266e144cc292daa0eab`; component-layout digest: `85f60a6b1c6f65adb2ececc559af52d2470fabe33b40cd410fe7a645f31c206b`.
- **Observed versus expected:** `test_generation_record_refuses_other_safetensors_manifest` creates a synthetic record for manifest `1*64`, changes the validated selection to `2*64`, and calls `require_generation_evidence` with the changed listener deployment. It returns the old record; expected `GenerationError("generation_evidence_invalid")`. [Digest/null/prompt/budget log](../.tmp/flux2-sol-review/probes.txt), [record acceptance log](../.tmp/flux2-sol-review/record-probe.txt). **Reproduced.** No artifact is loaded.
- **Sibling sweep:** both layouts and all three fields above; global configuration uses the full listener projection and therefore retains the package (`src/image_correction/managed_service_server.py:616-634`); native served evidence independently checks package identity (`src/image_correction/images_edit_served_evidence.py:820,849-865`). Generation runtime identity describes installed libraries, not the selected package (`:653-695`). Component `transformer_path` belongs to the same omitted object; that sibling is source-reasoned, not separately probed.
- **Minimal fix:** bind the complete safetensors selection/immutable package identity into generation deployment and qualification, including manifest digest and component paths. Add refusal tests for each material field in both layouts and for actual old-record rejection. Do not rebind old evidence to make it pass.

### S2 — P2: null operation blocks are accepted and can silently discard an enabled global route

- **Location:** `src/image_correction/config.py:1912-1920,1930-1939`; `src/image_correction/managed_service_server.py:283-305`.
- **Bug class/root cause:** required-key presence is mistaken for a validated explicit operation policy. Both fields permit `None`; the managed FLUX gate checks key presence only. The global validator (`src/image_correction/config.py:2019-2023`) does not require a non-null generation block.
- **Exact probe:** `test_managed_flux_requires_explicit_operation_objects` sets each block independently to null in the committed dev FLUX listener. Both `LocalEditorSettings.model_validate` calls succeed; expected configuration refusal because explicit operation objects/modes are mandatory. Two `DID NOT RAISE ValueError` failures in [probes.txt](../.tmp/flux2-sol-review/probes.txt). **Reproduced validation defect.**
- **Concrete wrong result/full path:** with `images_generations: null`, `flux_global_edit.mode: qualification`, and effective global guidance `1.0`, the validators allow the selection, but `serve_editor_service` supplies neither global settings nor generation options because its entire options block is guarded by `generation_settings is not None` (`src/image_correction/managed_service_server.py:284-305`). `create_editor_app` then has no global capability (`src/image_correction/editor_service.py:1370,1446-1451`) and the enabled unmasked operation cannot be selected (`:1629-1644`). Null generation also removes the Generations route (`:1670`). This route consequence is **full-path reasoned**, not a live listener experiment.
- **Sibling sweep:** both nullable blocks reproduced; absent-key refusal exists but does not cover null (`tests/unit/test_flux2_generation.py:563-572`). Enabled policies on unrelated backends are separately refused (`src/image_correction/config.py:2013-2018,2029-2034`).
- **Minimal fix:** require non-null `FluxGenerationSettings` and `FluxGlobalEditSettings` objects for managed FLUX, including disabled modes; test null and wrong-policy forms through `LocalEditorSettings`, not only direct policy construction. Either remove the accidental composition dependency or validate it explicitly.

### S3 — P2: global editing ignores the configured shared character budget

- **Location:** `src/image_correction/flux2_image_backend.py:133-139,177-224,238-241,343-358`.
- **Bug class/root cause:** the new operation bypasses an existing request invariant. Global editing validates geometry/reference policy and token count but never compares its effective prompt with `config.max_prompt_characters`.
- **Exact probe:** `test_global_edit_honors_shared_prompt_character_budget` selects budget `1024` and submits a valid transport prompt containing `x` plus `1024` spaces. The labelled tokenizer/pipeline double isolates character policy from token policy. The adapter completes instead of raising, producing `DID NOT RAISE LocalEditorError` in [probes.txt](../.tmp/flux2-sol-review/probes.txt). **Reproduced CPU adapter defect**, not a claim about real tokenizer output.
- **Observed versus expected:** a 1025-character effective prompt reaches the pipeline with budget1024; expected refusal before loading/inference. Transport schema's separate protocol ceiling does not enforce the smaller configured budget (`src/image_correction/editor_contracts.py:538-546`); `request_prompt_text` passes transport text verbatim (`src/image_correction/local_editor.py:618-623`).
- **Sibling sweep:** native raw inference enforces this exact setting (`src/image_correction/flux2_editor.py:379-396`); generation normalizes its configured character budget (`src/image_correction/image_generation.py:394-401`) and binds it to the listener (`src/image_correction/config.py:2044`). Global token checking still works (`src/image_correction/flux2_image_backend.py:241`; `tests/unit/test_flux2_generation.py:387-412`). The compiled-instruction branch uses the same missing global check; source-reasoned, not a second probe.
- **Minimal fix:** validate the effective global prompt against the shared character limit in parent admission and the worker before loading/inference. Test exact boundary, overflow, transport and compiled prompts, independently of token-limit tests.

### S4 — P2: CPU safetensors admission still applies an unrelated GPU VRAM allowance

- **Location:** CPU is newly admitted by `src/image_correction/config.py:2517-2527` and moved to CPU by `src/image_correction/editor_safetensors.py:921`; the directly affected loader still computes `min(RAM, VRAM-reserve)` at `:886-893`.
- **Bug class/root cause:** platform/device-specific resource policy is reused without adapting the materialized loader. CPU service admission correctly omits GPU budgets (`src/image_correction/editor_service.py:1050-1056`), but the registry passes the configured GPU budget on CPU (`:1202-1208`) and the loader treats it as a CPU weight ceiling.
- **Exact probe:** `test_cpu_safetensors_loading_does_not_consume_vram_budget` supplies a labelled preflight proof of 6 GiB, `device="cpu"`, RAM16 GiB, VRAM6 GiB and reserve1 GiB. A sentinel replaces the first runtime import, so no runtime/model is imported or loaded by this probe.
- **Observed versus expected:** `EditorModelPackageError: Materialized safetensors weights exceed the configured RAM/VRAM budget.` Expected admission through the RAM check to the intercepted loader boundary, because6 GiB fits16 GiB and no GPU is selected. [probes.txt](../.tmp/flux2-sol-review/probes.txt). **Reproduced.**
- **Sibling sweep:** applies to both safetensors layouts through their shared loader; CPU service envelope/registry regression passes (`tests/unit/test_flux2_generation.py:1124-1211`). GPU's RAM/VRAM minimum remains appropriate. The budget branch is inherited, but this commit makes the FLUX CPU path reachable; it is directly affected, not an unrelated unchanged-code residual.
- **Minimal fix:** use the validated per-worker host RAM allowance on CPU; retain the device RAM/VRAM intersection on CUDA. Add layout-specific CPU tests where weights lie above the unused GPU budget and below host RAM, plus host-RAM overflow and GPU refusal tests.

## Non-blocking test finding

**N1 — P3, stale test configuration after the final CPU delta.** `src/image_correction/editor_safetensors.py:921` now consumes `config.device`; `tests/unit/test_editor_safetensors.py:292-302` supplies no device. All four `test_loader_consumes_selected_layout` cases fail with `AttributeError: 'types.SimpleNamespace' object has no attribute 'device'`, across FLUX/Qwen and both layouts; the other127 selected service/loader tests pass. [service.txt](../.tmp/flux2-sol-review/service.txt). Production config carries the field, so this is a fixture/verification defect, not proof of production failure. Add an explicit CUDA selection to the existing fixtures and CPU fixtures for the new path; do not add a hidden runtime default. The author's earlier loader success claims (`tasks/R3_FLUX2_GEN_TASK.md:157,173`) do not establish that these final bytes pass.

## Single-pass coverage

| Dimension | Independent result and evidence |
|---|---|
| Correctness / APIs / effective parameters | Generation and unmasked byte transport execute real adapter code with labelled pipeline doubles (`tests/unit/test_flux2_generation.py:183-216,301-324,464-500,586-629,632-679`); S2/S3 block completeness. Installed regular signature verified at canonical `.venv/Lib/site-packages/diffusers/pipelines/flux2/pipeline_flux2_klein.py:616-637`. |
| Edge / failure / parser / properties | Geometry/count/seed and advertisement properties exercised with `--hypothesis-profile=explore` (`tests/unit/test_flux2_generation.py:219-277,505-560`); finite/output/OOM/variant/dtype failure table passed (`:359-384`). S2 exposes null boundary missing from the author's tests. |
| Security / secrets / transport | No additional finding: shared key checks and bounded multipart path retained (`src/image_correction/editor_service.py:1463-1476,1619-1668`); input bytes and limits covered by selected endpoint tests. No credentials accessed; no network sockets/listeners started. |
| Evidence / identity / qualification | **FAIL S1**. Global evidence strictly binds operation configuration/deployment/source (`src/image_correction/flux2_operations.py:91-120`), and its tamper table passed (`tests/unit/test_flux2_generation.py:958-1036`). Exact request/model/seed binding tests passed (`:183-216,797-843`); no CPU result promoted to GPU qualification. |
| Configuration / literals | **FAIL S2/S3/S4**, plus missing safetensors binding row S1. Row-by-row audit below; class inventory in `tasks/R3_FLUX2_GEN_TASK.md:135` checked against changed code. |
| GPU residency / leases / unload | No additional source finding: one operation is selected before worker load (`src/image_correction/editor_worker.py:288-310,391-419`); shared leased batches unload before lease release (`src/image_correction/editor_service.py:734-790`). CPU scheduler test proves both slots overlap and unload before dummy lease release (`tests/unit/test_flux2_generation.py:681-743`). Real GPU residency/closure **not_run**. |
| Admission / micro-batching / capacity | Compatible generations share one call (`tests/unit/test_flux2_generation.py:440-461`); distinct global conditioning gets a unique queue key and cannot share a call (`src/image_correction/editor_service.py:422-424`; `src/image_correction/flux2_image_backend.py:331-339`). **Post-pass FAIL C-F1:** that unique-key gate also serializes compatible Qwen edits. Global projection clears native concurrency proof (`src/image_correction/flux2_operations.py:62-69`). |
| Process lifecycle / cancellation / deadlines | Shared service failure tests passed; transient worker finally unload remains (`src/image_correction/editor_worker.py:418-419`; `src/image_correction/editor_service.py:782-790`). Existing child owner path reviewed (`src/image_correction/editor_process.py:597-670,1026-1047`); fresh real process suite **not_run**. No child process crash/hang observed in this review. |
| Windows / Linux / device neutrality | New target dispatch uses device selection (`src/image_correction/editor_safetensors.py:921`; `src/image_correction/flux2_editor.py:868`); CPU double reaches configured device/registry slots (`tests/unit/test_flux2_generation.py:1124-1211`). **FAIL S4**; Linux runtime **not_run**. |
| Tests / mutations / source scopes | Baseline737 passed/5 skipped; service127 passed/4 fixture failures; 11 deliberate expected-correctness probes fail. Evidence import-closure tests passed; new modules appear in changed scope inventories (`src/image_correction/editor_concurrency_smoke.py:962`, `src/image_correction/qwen21_qualification.py:246,268`). Mutants below. |
| Docs / scope / handoff | Operations remain explicitly disabled in changed profiles (`configs/dev.yaml:604-617`; `configs/linux-h200.yaml:363-375`). CPU/live limits are honest (`docs/note/flux2-image-operations.md:3,23-27`). S1/S3/S4 contradict the completeness claim in `tasks/R3_FLUX2_GEN_TASK.md:133-135`; N1 qualifies its test claims. No additional documentation-only blocker. |

## Requirements and research boundary

The authoritative requirement rows are `.tmp/pm-input/REQUIREMENTS.md:27-30,42-43,152-155`; PM corrections are in `.tmp/pm-input/r3-flux2-gen-sol.md:13-19`. They remain required scope. R-002/003/022/166 have implemented service adapters with the defects above; R-004 fails the safetensors generation qualification boundary (S1). Backend selection for R-005 is exercised by `tests/unit/test_flux2_generation.py:762-794`. Dev route order and collector integration for R-023/164 are expressly PM integration work (`.tmp/pm-input/r3-flux2-gen-sol.md:7`; `tasks/R3_FLUX2_GEN_TASK.md:194`). R-167 is not fully delivered by this commit: H200 selects managed4B (`configs/linux-h200.yaml:425-431`); managed9B refuses precisely (`tests/unit/test_flux2_generation.py:792-794`), as permitted by PM correction1. External9B selection and H200 licence/qualification still require their integration task; this review does not mark R-167 met or remove9B from scope.

| Research claim checked | Source / version | Evidence class / result |
|---|---|---|
| No-mask T2I/global signature; distilled guidance | Installed Diffusers `0.41.0.dev0`, canonical `.venv/Lib/site-packages/diffusers/pipelines/flux2/pipeline_flux2_klein.py:587-596,616-637` | Raw installed source: accepts `image=None`/ordered list, no mask or negative text argument; CFG above1 ineffective when distilled. |
| Reference conditioning and geometry | Same installed file `:762-811` | Raw source: one ordered conditioning list shared across prompts; factor*2 geometry. Supports isolating unrelated sources; does not prove reference influence or quality. |
| Component sharing / chosen lifecycle | `tasks/R3_FLUX2_GEN_TASK.md:49-54`; installed regular pipeline `:179-198` and inpaint `pipeline_flux2_klein_inpaint.py:214-237` | Author's research table present; source declarations share component types. Actual implementation reloads under transient ownership (`src/image_correction/editor_worker.py:288-310,391-419`). Hook-sharing safety remains unqualified. |
| CPU dtype and GPU fallback | Installed WeeLLM `de0fa799`, canonical `.venv/Lib/site-packages/weellm/pipelines/weebasepipeline.py:568-586` | Raw installed source preserves CPU dtype and may upcast unsupported GPU BF16. Regular loader checks selected transformer/text-encoder dtype (`src/image_correction/flux2_image_backend.py:163-170`). Approved `f9330d1` live behavior not tested; pin gap disclosed (`tasks/R3_FLUX2_GEN_TASK.md:39`). |
| Package/evidence consumers | `src/image_correction/editor_safetensors.py:880-914`; `src/image_correction/image_generation.py:628-679`; `src/image_correction/managed_service_server.py:515-634` | Raw repo source plus independent synthetic-record probe: S1 reproduced. No remote documentation consulted, as network is prohibited. |

## Configuration audit of the author's rows

Review configuration impact: **None**; only review artifacts added. `G=editor.local_services.flux2-klein.images_generations`, `U=...flux_global_edit`; other paths are in the same listener. Profile values/validation details remain in the author's owning table (`tasks/R3_FLUX2_GEN_TASK.md:63-131`), avoiding duplication. C=configurable, A=artifact-bound; protocol/safety/test-only inventory is checked below. Every row below identifies its author line, test and reviewer disposition. PASS here means bounded CPU/source evidence, never deployment/GPU qualification.

Test names refer to `tests/unit/test_flux2_generation.py` unless prefixed. Shorthands are the author's definitions (`tasks/R3_FLUX2_GEN_TASK.md:59`); all new-module tests and `test_image_generation.py` ran in the baseline. `H200` and CPU/resource tests are labelled contract doubles. Native/HTTP historical report consumers were inspected, not requalified.

| Path | Author line / class | Test or consumer reviewed | Disposition |
|---|---|---|---|
| G.mode | 65 / C | same-listener; discovery property; null probe | **FAIL S2** |
| G.geometry_multiple | 66 / C | boundary/property; regular VAE mismatch | PASS |
| G.guidance_mode | 67 / A | malformed/ineffective fields; managed binding | PASS |
| G.min_seed | 68 / C | seed-floor boundary/property | PASS |
| G.size | 69 / C | exact geometry/property | PASS |
| G.num_inference_steps | 70 / C | exact; bounds; missing-G | PASS |
| G.true_cfg_scale | 71 / A | ineffective CFG refusal | PASS |
| G.negative_prompt | 72 / A | negative refusal | PASS |
| G.seed | 73 / C | exact; floor/ceiling/property | PASS |
| G.n | 74 / C | exact count; boundary/property | PASS |
| G.output_format | 75 / C | real PNG/JPEG/WebP encoders | PASS |
| G.precision | 76 / C | float32; dtype mismatch | PASS |
| G.min_side | 77 / C | boundary; generic overrides/property | PASS |
| G.max_side | 78 / C | boundary; H200 envelope | PASS |
| G.max_pixels | 79 / C | property; H200 envelope | PASS |
| G.min_steps | 80 / C | `test_image_generation.py::test_configuration_overrides`; missing-G | PASS |
| G.max_steps | 81 / C | same override/bounds | PASS |
| G.min_cfg | 82 / A | binding/ineffective refusal | PASS |
| G.max_cfg | 83 / A | binding/ineffective refusal | PASS |
| G.max_seed | 84 / C | boundary/property | PASS |
| G.max_n | 85 / C | count override/binding | PASS |
| G.max_prompt_characters | 86 / C | generic override; normalization | PASS for generation; shared global budget **S3** |
| G.max_prompt_tokens | 87 / C | exact argument; token-budget mutant | PASS |
| G.output_formats | 88 / C | encoder table; generic override | PASS |
| G.encoding.png_compress_level | 89 / C | encoding override; missing encoder key | PASS |
| G.encoding.jpeg_quality | 90 / C | encoding override; missing encoder key | PASS |
| G.encoding.jpeg_subsampling | 91 / C | encoding override; missing encoder key | PASS |
| G.encoding.webp_quality | 92 / C | encoding override; missing encoder key | PASS |
| G.encoding.webp_lossless | 93 / C | encoding override; missing encoder key | PASS |
| G.encoding.webp_method | 94 / C | encoding override; missing encoder key | PASS |
| G.evidence_path | 95 / C | loader/corruption tests; other-manifest record probe | **FAIL S1**, package context missing |
| G.evidence_sha256 | 96 / C | loader/corruption tests; other-manifest record probe | **FAIL S1**, correct bytes do not establish artifact identity |
| U.mode | 97 / C | discovery property; null probe | **FAIL S2** |
| U.reference_hard_limit | 98 / C | four-reference HTTP/overflow | PASS |
| U.reference_soft_limit | 99 / C | warning/strict refusal | PASS |
| U.reference_overflow_mode | 100 / C | warning reason; strict refusal | PASS |
| U.max_total_reference_pixels | 101 / C | 256 accept/255 refusal | PASS |
| U.evidence_path | 102 / C | record path/tamper/missing-U | PASS |
| U.evidence_sha256 | 103 / C | material-field record/tamper table | PASS |
| model_family | 104 / C | managed binding; package validation | PASS supported managed selection |
| model_variant | 105 / C | managed9B precise refusal | PASS refusal; H2009B fulfillment not established |
| model_task | 106 / C | config selected package tuple (`config.py:2124-2135`) | PASS source; alternate task not implemented |
| model_primary_format | 107 / C | two layouts; digest probe; legacy loader cases | **FAIL S1**; N1 fixture limitation |
| model_quantization_profile | 108 / C | package tuple; GGUF tests | PASS selection validation; immutable package gap S1 |
| device | 109 / C | CPU selection; CPU safetensors budget probe | **FAIL S4** |
| dtype | 110 / C | float32/CPU and component mismatch | PASS |
| max_cpu_workers | 111 / C | CPU two-registry resource test | PASS contract |
| gpu_sharing | 112 / C | CPU null lease; two-slot lease test | PASS contract/source; actual GPU not_run |
| source_max_side | 113 / C | H200 override; source geometry | PASS |
| source_max_pixels | 114 / C | H200 override; source geometry | PASS |
| gpu_ids | 115 / C | H200 override; dynamic two-slot test | PASS contract; actual GPUs not_run |
| gpu_count | 116 / C | H200 override/mismatch | PASS contract |
| max_gpu_workers | 117 / C | H200 topology override/missing keys | PASS contract |
| max_batch_size | 118 / C | H200 override; generation microbatch | PASS contract |
| max_concurrent_requests | 119 / C | H200 override; admission/service tests | PASS contract |
| weellm_vram_budget_gb | 120 / C | H200 override; CPU loader probe | **FAIL S4** on CPU |
| weellm_vram_reserve_gb | 121 / C | H200 override; CPU loader probe | **FAIL S4** on CPU |
| weellm_ram_budget_gb | 122 / C | H200 override; CPU envelope/loader | **FAIL S4**: valid host allowance is capped by unused VRAM |
| minimum_host_ram_gb | 123 / C | H200 override/CPU envelope | PASS contract |
| minimum_device_vram_gb | 124 / C | H200 override/CPU envelope | PASS contract; actual inventory not_run |
| request_deadline_seconds | 125 / C | H200 override; service failure tests | PASS contract; real child deadline suite not_run |
| worker_startup_timeout_seconds | 126 / C | H200 override; service failure tests | PASS contract; real child startup suite not_run |
| worker_cpu_threads | 127 / C | H200 override; worker tests | PASS contract |
| service.capability_evidence_path | 128 / C | shared package/source consumer reviewed | Source checked; historical live composition not_run |
| service.capability_evidence_sha256 | 129 / C | same; H200 zero placeholder | Source checked; historical live composition not_run |
| service.concurrency_evidence_path | 130 / C | package/source consumer; concurrency tests | Source/contract checked; live requalification not_run |
| service.concurrency_evidence_sha256 | 131 / C | same; H200 zero placeholder | Source/contract checked; live requalification not_run |
| safetensors_package.* (omitted separate binding row) | 133 shared-settings claim / C | six selection probes + old-record probe | **FAIL S1** |
| max_prompt_characters for global operation (omitted effective row) | 133 shared-settings claim / C | global prompt probe | **FAIL S3** |

Literal classes: endpoint/schema/signature/error fields are protocol-bound (`image_generation.py:42-46`; `flux2_operations.py:28-30`); regular class, distilled1/no-negative, factor2 and PIL/RGB behavior are artifact-bound (`flux2_image_backend.py:53-69,115-120,158-169,254-279` and installed source above). Parser/read maxima and single-use/conditioning isolation are safety-bound (`flux2_operations.py:97-101`; `flux2_image_backend.py:242-243,334-339`). Profile choices stay configurable (`tasks/R3_FLUX2_GEN_TASK.md:65-131`); CPU pipeline images, dtypes, seeds and synthetic records are test-only (`tests/unit/test_flux2_generation.py:93-174,958-977`). No new hardcoded deployment literal was independently found. **Defect-class behaviors:** omitted package binding, nullable required policies, ignored global character budget and CPU VRAM ceiling; therefore the author's overall no-defect/no-ignored-field assertion (`tasks/R3_FLUX2_GEN_TASK.md:135`) fails.

## Checks, mutants and limits

Canonical interpreter/pip/import origins verified before tests: project `.venv/Scripts/python.exe`, project `.venv/Lib/site-packages/pip`, candidate `src/image_correction/__init__.py`; copied-source origin verified again before acceptance. Versions read via metadata: pytest9.1.1, Diffusers0.41.0.dev0, Pydantic2.13.5, Pillow12.3.0, Hypothesis6.168.3. Tests used disabled user site/bytecode, source-only forward-slash `PYTHONPATH` and `-o pythonpath`, owned TEMP/TMP/cache/basetemp, `-X faulthandler`, no timer and no xdist. Serial commands used the explicitly authorized sandbox slot-lock exception.

| Check | Actual result / retained evidence |
|---|---|
| New FLUX + native/reference FLUX + Qwen + generation/followup/fix + source scopes, explore properties | **737 passed, 5 skipped**, 299.26s; [baseline.txt](../.tmp/flux2-sol-review/baseline.txt). Five skipped tests need absent pinned tokenizer/processor artifacts; no downloads. |
| Service/failure/worker/server/Images Edit/profile + selected safetensors config/loader checks | **127 passed, 4 failed**, 15.65s; [service.txt](../.tmp/flux2-sol-review/service.txt). Four failures are N1, not ignored or retried. |
| Independent probes | **10 failed**, 4.50s, then additional record probe **1 failed**, 10.68s; all fail the intended expected-correctness assertions, constituting S1-S4 evidence. |
| Post-independent Claude comparison | **2 failed, 1 passed**, 4.51s; [claude-comparison.txt](../.tmp/flux2-sol-review/claude-comparison.txt). Separate probes confirm Qwen batch sizes `[1,1]` instead of `[2]`, disabled FLUX policy breaking Qwen with503, and factual shared-guidance coupling. |
| Reviewer mutant1: substitute shared512-token ceiling for selected generation32-token budget | **KILLED**: exact pipeline argument assertion `512 != 32`; [mutant-token-budget.txt](../.tmp/flux2-sol-review/mutant-token-budget.txt). |
| Reviewer mutant2: remove worker regular-pipeline selection | **INCONCLUSIVE / not counted killed**: diverted to native loader, stopped at offline guard before intended identity/output assertion; [mutant-worker-operation.txt](../.tmp/flux2-sol-review/mutant-worker-operation.txt). No model/network execution. No fourth mutant or replay. |
| Reviewer mutant3: replace new finite callback with identity callback | **KILLED**: nonfinite regression `DID NOT RAISE LocalEditorError`; [mutant-finite-callback.txt](../.tmp/flux2-sol-review/mutant-finite-callback.txt). |
| Author mutant sampling | Read effective-seed, global-binding and CPU-VRAM logs: failures occurred at intended seed assertion, projection assertion and no-GPU admission respectively (`.tmp/flux2-gen/mutant-effective-seed.txt`, `mutant-global-binding.txt`, `mutant-cpu-vram.txt`). Did not rerun. |
| Ruff/mypy | **not_run** by review scope; no concrete suspicion warranting repeat. Author formatter reports read verbatim: **`19 files already formatted`**, **`1 file already formatted`** (`.tmp/flux2-gen/ruff-format-final.txt`, `ruff-format-audit.txt`). These are author outputs, not reviewer runs. |
| Frozen source / Git | Scoped `git diff --name-only c2305c0 -- src tests configs docs README.md implementation-notes.md AGENTS.md CLAUDE.md tasks/LESSONS_LEARNED.md` empty. During finalization HEAD advanced externally to `7817c187fad5be977cdb5e1f63adb9b87d1c7d4c` (Claude review commit); the same scoped committed diff from c2305c0 remains empty. Branch unchanged; Sol review is untracked. AGENTS/CLAUDE SHA256 equal. Only requested review and ignored review scratch written. No stage, commit or push by this reviewer. |

**not_run:** full suite (forbidden); real GPU/model inference, downloads, network/provider calls, paid calls, 8GB/H200 memory/residency/concurrency/quality/performance, real Linux execution, Windows/Linux CI, live qualification and historical report rebinding (outside scope); fresh real subprocess suite (shared owner is inherited, reviewed and author's process evidence disclosed at `tasks/R3_FLUX2_GEN_TASK.md:158,170-186`); absent tokenizer/processor cases; extra mutants/replays (three-mutant limit/no redundant verification); Ruff/mypy (explicit restriction). Scope and proof classes remain distinct; CPU doubles do not qualify endpoints.

## Claude comparison

`tasks/R3_FLUX2_GEN_REVIEW_CLAUDE.md` was absent at the first two post-independent checks, then appeared during finalization. It was read only after the frozen independent pass and original probes/mutants/service checks. Its findings remain attributed to Claude; these are post-pass confirmation results, not retroactively claimed independent discoveries. Reproduction source: [sol-claude-comparison.py](../.tmp/flux2-sol-review/sol-claude-comparison.py).

| Claude finding | Position / own evidence |
|---|---|
| F1 P1: Qwen edits no longer micro-batch (`Claude review:10-21`) | **Agree, reproduced.** Barrier-synchronized two same-source reference-free Qwen edits returned two recorded batches `[1,1]`; expected `[2]`. `test_comparison_qwen_edits_preserve_microbatch` fails the exact batch assertion. Root cause is the backend-neutral `MaskTransport.NONE` uniqueness gate (`src/image_correction/editor_service.py:422-424`); scheduler batches only equal keys (`src/image_correction/concurrency.py:477-485`). Qwen supports batching same condition sets (`src/image_correction/qwen21_editor.py:417-440`). Minimal fix: isolate only the explicit FLUX global capability, preserving Qwen's compatibility key. Parent replay not_run; Claude's parent result is attributed, not adopted as my run. |
| F2(a) P2: disabled FLUX block breaks Qwen (`Claude review:23-30`) | **Agree, reproduced.** Dev Qwen plus disabled FLUX global policy validates. A valid Qwen ASGI Images Edit request returns503 `global_edit_disabled`, expected200; exact failure in `test_comparison_disabled_flux_policy_cannot_break_qwen`. Shared disabled-route gate is not backend-bound (`src/image_correction/editor_service.py:1621-1627`), and config rejects non-FLUX policy only when enabled (`src/image_correction/config.py:2013-2018`). Minimal fix: reject foreign operation blocks and scope the disabled global branch to FLUX. |
| F2(b) P2: enabled FLUX block dropped with null generation (`Claude review:29`) | **Agree.** Same class as independent S2, reproduced nullable admission and full composition path described there; do not count twice. |
| F3 P2: guidance change stales native evidence (`Claude review:32-40`) | **Agree with the reproduced coupling; severity needs PM triage.** `test_comparison_shared_guidance_coupling_is_explicit` passes: enabling global on dev guidance8 refuses, setting guidance1 validates and changes native projection. It also proves global mode changes alone preserve native projection once shared guidance is already1. Changing a genuinely shared inference value should invalidate native evidence; the author's design explicitly inherits global guidance/steps from the shared listener (`tasks/R3_FLUX2_GEN_TASK.md:31-32`). I confirm the setup/docs concern and do not independently establish that separate guidance settings are required by the authoritative brief. Actual native requalification not_run. PM should decide whether to split guidance or stage/qualify both operations with effective shared1; do not retain stale evidence. |

Non-blocking Claude notes are also classified, without extra mutants or broad test replays:

| Claude note (`review:44-54`) | Position / evidence |
|---|---|
| 1: two surviving mutants | **Not checked** as mutation results: Claude removed its scratch. Source agrees that `validate_for` only checks non-null seeds (`image_generation.py:343-346`); current FLUX parent requires exact seeds (`editor_process.py:653-659`). No additional mutant run. |
| 2: disabled legacy generation policy accepted | **Agree, source-reasoned:** union permits legacy policy (`config.py:1912`); enabled FLUX rejects wrong guidance/divisor (`:2055-2064`). Direct wrong-policy counterprobe not_run; fail-closed when enabled. |
| 3: identity check skipped with no listener | **Agree, source-reasoned:** no-listener branch returns without expected identity validation (`config.py:5593-5610,5652`); runtime result binding retained (`image_generation_client.py:365-378`). No endpoint/provider experiment. |
| 4: global evidence can take down service-info | **Agree, source-reasoned:** `editor_service.py:1496-1499` returns503 before native information. Availability coupling; no wrong pass proved. |
| 5: conservative global capacity | **Agree:** internal capacity1 (`flux2_operations.py:65-69`), shared slots/admission (`editor_service.py:347-357`), two-slot CPU overlap test passed (`test_flux2_generation.py:681-743`). |
| 6: early docs / missing coupling | **Agree on observable diff**, non-blocking workflow note. New docs are in this attempt; operation note describes shared policy but not the required native guidance change (`docs/note/flux2-image-operations.md:9-14`). No source severity inferred. |
| 7: retained bootstrap/junction/cache | **Not checked** by this review. Author explicitly discloses the retained bootstrap (`tasks/R3_FLUX2_GEN_TASK.md:150,196`); my cleanup touches only owned review scratch and never traverses reparse points. |
| 8: approved-pin streamed dtype behavior unverified | **Agree as a qualification limit**, already disclosed in research/not_run. Raw installed de0fa799 source is not evidence for f933 runtime behavior (`tasks/R3_FLUX2_GEN_TASK.md:49,54`). |
| 9: bare32 geometry literal | **Agree on source** (`config.py:2051`); artifact-bound Qwen divisor is named at `image_generation.py:46`. Replacing with the constant is a non-blocking consistency fix; no wrong behavior shown. |

## Handoff

- **Current status:** REVIEWING — **FAIL**, not ready for integration acceptance or GPU qualification.
- **What was already done:** independent source/API/config/lifecycle pass;737 baseline passes;127 additional passes;11 independent failing probes; two intended mutant kills and one inconclusive mutant; post-pass Claude comparison (two reproduced Qwen regressions, one coupling probe passes); complete audit and retained reproduction scripts/logs. No tracked implementation edits or Git writes.
- **What the next agent must do:** PM triages S1-S4 plus the attributed Claude findings, deduplicating S2/F2(b) and deciding F3 severity; fix each bug class and sibling forms, add tracked regressions, repair N1 fixtures, then obtain fresh delta reviews. Continue required parity/collector/H2009B work and separately qualify each operation/device after source freeze.
- **What must not be repeated:** no promotion of synthetic records/CPU doubles to live qualification; no rebinding old generation records around S1; no hidden CUDA default to repair N1; no unrelated/full-suite run in this worktree; no completed-byte test or mutant replay without a new reason.
- **Cleanup:** all owned copied trees, pytest/cache/temp trees removed after checks, keeping only small cited reports and reproduction scripts. No server or detached process started; all tool sessions completed. Actual reclaimed bytes are in [cleanup.txt](../.tmp/flux2-sol-review/cleanup.txt).
