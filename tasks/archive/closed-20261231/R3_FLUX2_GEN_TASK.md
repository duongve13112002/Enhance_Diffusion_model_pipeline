> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FLUX2-GEN a1

## Task brief

- **Task name:** R3-FLUX2-GEN a1 (GEN-1/2/3/4/6/7/8; R-164/166/167).
- **Responsible role:** implementer, Codex; PM owns integration and independent reviews.
- **Task difficulty and assigned model:** high-risk; user assigned Sol, high. No delegated agents.
- **Reasoning effort and reason:** high; backend identity, GPU ownership and protocol binding.
- **Preloaded skills:** repository config-audit and handoff-report.
- **Objective:** one FLUX listener for Generations, mask and unmasked reference/global Edit; qualification gates advertising only.
- **Current status:** REVIEWING; CPU implementation candidate, independent review pending.
- **What was already done:** N073/N074 research and corrected Gemini pre-mortem supplied by PM; installed source and existing service inspected.
- **Scope and affected files:** flux2_editor, image_generation, config, editor_service/process/worker, profiles, CPU tests. GEN-5/9/10/11 excluded.
- **Expected output:** real offline adapter, CPU evidence, audit and reviewable diff.
- **Acceptance criteria:** user brief; unchanged native-mask/Qwen regressions, property tests, 5-10 mutants, scoped Ruff/mypy.
- **Constraints and security cautions:** no installs/network/models/GPU/provider calls; no credential inspection; no Git writes or PM-owned file edits; scratch only inside worktree; one test command at a time (sandbox slot exception).
- **What must not be repeated:** no synthetic mask global edit, fallback identity/precision, duplicated resident models or CPU-to-GPU qualification promotion.

### Research required before code

Regular Klein arguments/references; inpaint component compatibility and ownership; Qwen-only service gates; generation evidence structure. Answered below before runtime edits.

### Configuration impact

| Settings | Schema/source | Profiles |
|---|---|---|
| Generation enable/evidence, size/steps/guidance/count/seeds/precision, encoder and prompt bounds | GenerationSettings in image_generation.py; LocalEditorSettings in config.py; Flux2BackendConfig | flux2-klein-native-mask.example.yaml, dev.yaml FLUX listener, linux-h200.yaml FLUX listener |
| Global enable/evidence, references and instruction semantics | explicit flux_global_edit block; geometry/steps/guidance/prompt/deadlines inherited from shared listener, validated against native regular pipeline | same three profiles |
| Model family/variant/task/format/quantization, artifacts/provider | existing validated package identity and offline bundle verification; precise unsupported for unimplemented selections | existing selections preserved |
| GPU IDs/workers/batch/admission, RAM/VRAM and leases | existing LocalEditorSettings/resource envelope/process owner; generation shares scheduler and lease | dev one worker; H200 separately declared topology |
| Deadlines, shutdown, cache/temp/output and residency | existing shared listener/process configuration; one transient child per compatible batch, unload before lease release; no retries added | existing explicit values retained |

## Completion report

- **Work completed:** GEN-1/2/3/4/6/7/8. Backend-neutral Generations endpoint/client; regular Klein generation and ordered reference/global editing beside native inpainting; explicit policies, effective seed receipts, real encoders; shared admission, compatible generation batches, dynamic device workers and transient leased ownership. No dev route-order change.
- **Result:** CPU/source candidate PASS, ready for independent review. Release/GPU/quality/performance READY is **not established**. The collector's generic client is exercised against this FLUX listener through its existing OpenAI-compatible protocol; collector code remains owned by its worktree.
- **Important choices:** same verified component loader, one pipeline per child, unload/reload rather than unqualified mutable component sharing. Global edits use `MaskTransport.NONE`, semantic preservation only; source/reference conditioning is never merged across unrelated requests. Global capability reports capacity one and inherits no native concurrency proof.
- **Changes:** 18 source files (two new), `tests/unit/test_flux2_generation.py`, five profiles, this task, README/config/editor guides, operation note/index, implementation notes and lessons. Full source hash closures include both new modules; JSON-depth inventory unchanged because new policy parsing reuses the bounded parser.
- **Setup:** installed Diffusers is `0.41.0.dev0`; installed WeeLLM is `de0fa799`, while approved managed profiles require `f9330d1edf9c93424ba156b278245f153abd6cf7`. PM must deploy its approved pin and verified artifacts before live qualification. No dependencies changed.
- **H200 profile assumption:** `[0,1]` is an explicit two-device template selection, not detected server hardware. PM must configure the actual inventory (one or many) before deployment; absent selected GPUs refuse. The existing SDXL route remains ordered as before.
- **Evidence pins:** [five-profile digest report](../.tmp/flux2-gen/profile-digests.md) attributes HEAD/current YAML, runtime, generation policy, shared listener and global policy digests. New explicit disabled blocks and the H200 listener cause these changes. Historical reports/digests were not rebound. H200 native/concurrency/HTTP evidence uses explicit all-zero setup placeholders, never an acceptance claim.
- **Final CPU source delta:** config/FLUX loader/safetensors device dispatch and CPU service resource/registry handling changed after the original source freeze. Only those changed paths were rechecked: CPU pipeline/resource regression, existing affected refusal/loader cases, two new mutants, Ruff and win32/linux mypy. Unchanged checks were not replayed.
- **Git:** `r3-flux2-gen-20261009`, HEAD `4b673bd84c075d783edd963226f13cefaa90bbe9`; no stage/commit/push or PM-owned task-file edit.

### Research evidence

| Question | Source/version | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Klein call/refs/outputs | installed Diffusers 0.41.0.dev0 pipeline_flux2_klein.py:179-205,587-596,616-637,762-807,918-929 | raw | image=None T2I; list images ordered conditioning shared across prompt batch; no mask or negative text; distilled ignores CFG >1; explicit size/steps/generators/PIL | source-verified |
| Shared components | Klein regular :179-198; inpaint :214-237; pipeline_utils.py:2100-2199 | raw and N073 summary | same five component types; from_pipe reuses objects but no proof of WeeLLM hook ownership or concurrent safety | source-verified / sharing unqualified |
| WeeLLM construction | installed WeeLLM de0fa799 weeimagetoimagepipeline.py:28-74; weebasepipeline.py:289-543,867-1238; pinned f933 behavior summarized in N072/N073; flux2_editor.py loader | raw installed source and pinned-note summary | builder selects exact pipeline and calls it directly; component/scheduler hooks mutate objects; transient reload. Installed revision is rejected by the approved pin; f933 raw archive is absent here | source-verified installed / summary-derived pinned / live not_run |
| Service binding | editor_service.py:435-494,704-768,1360-1382; editor_process.py:595-650; editor_worker.py:371-426 | raw | queue/lease already shared; app, child and result identity gated to Qwen need generalisation | source-verified |
| Generation evidence | image_generation.py:175-230,565-641; N072 | raw and summary | policy/implementation/deployment/runtime hashes, GPU-live passed record; separate operation qualification | source-verified |
| Encoders/transport | N072; existing image_generation_client and images_edit_endpoint | summary and raw | preserve generic OpenAI-compatible client and actual ordered image bytes; real Pillow encoding | source-verified |
| CPU/device selection | installed WeeLLM de0fa799 pipelines/weebasepipeline.py:307-309,568-583; existing generator/worker resource adapters | raw | CPU supported on Windows/Linux; CPU honors requested dtype. New operations implement the shared service's float32 CPU contract, null GPU ID/lease, zero selected GPUs and configured CPU workers. GPU dtype fallback is refused by component checks. Approved f933 live behavior still unqualified | installed-source verified / pinned live not_run |

### Configuration audit

Paths below are relative to `editor.local_services.flux2-klein` (and the example's primary listener alias). `G` = `images_generations`, `U` = `flux_global_edit`. All rows are explicit in **dev**, **flux2-klein-native-mask.example**, **linux-h200**, and the two changed R1 evaluation profiles. H200 has its own envelope. `C/A/P/S` classify retained literals as configurable/artifact-bound/protocol-bound/safety-bound; test fixtures are test-only. There are no known defect-class literals in the changed path.

Test shorthand, all in `tests/unit/test_flux2_generation.py` unless qualified: `missing-G` = `test_generation_missing_key_refusal`; `missing-U` = `test_global_policy_every_key_required`; `property` = `test_request_policy_property`; `exact` = `test_generation_exact_arguments_count_seed_precision_and_output`; `boundary` = `test_seed_floor_and_geometry_count_boundary_overrides`; `profile` = `test_profiles_explicit_modes_missing_keys_and_h200_topology`; `binding` = `test_managed_flux_generation_configuration_binding_and_unsupported_variant`; `H200` = `test_h200_topology_budget_overrides_and_missing_keys`; `record` = `test_global_qualification_record_binds_every_material_field`; `warning` = `test_global_warning_override_and_pixel_budget_are_effective`; `encoding` = `test_generation_encoder_overrides_reach_real_encoder`; `generic-overrides` = existing `test_image_generation.py::test_configuration_overrides`. Artifact/protocol invariants cannot accept an alternate value; the test must refuse that override.

| Configuration path | Validation / effective consumer | Profile value (dev; H200 if different) | Override / failure evidence | Class |
|---|---|---|---|---|
| G.mode | strict three-state mode; discovery/dispatch qualification | disabled | same-listener qualification dispatch and withheld advertisement; missing-G | C |
| G.geometry_multiple | integer, bounds, shared envelope and loaded VAE factor*2 agreement | 16 | boundary divisor override; regular VAE mismatch; missing-G | C |
| G.guidance_mode | distilled artifact contract | distilled | ineffective CFG/negative refusal; missing-G | A |
| G.min_seed | strict signed-64 floor <= max, list endpoints | 0 | boundary floor 10; missing-G/property | C |
| G.size | ASCII size grammar, divisor/envelope/pixels | 1024x1024 | exact 48x32; property/missing-G | C |
| G.num_inference_steps | strict configured step interval, real call | 4 | exact 7; malformed/missing-G | C |
| G.true_cfg_scale | strict effective distilled guidance | 1.0 | alternate 2 refused; missing-G | A |
| G.negative_prompt | no effective negative-text argument in pinned distilled Klein | null | supplied negative prompt refused; missing-G | A |
| G.seed | strict floor/ceiling including n-1 | 42 | exact 17/18; property/missing-G | C |
| G.n | strict positive count and configured batch capacity | 1 | exact 2; property/missing-G | C |
| G.output_format | configured implemented encoding choice | png | actual jpeg/webp output; missing-G | C |
| G.precision | explicit dtype agreement, verified components | bfloat16 | float32 reaches call; mismatch refuses; missing-G | C |
| G.min_side | strict aligned lower bound | 64 | boundary 16 and generic-overrides; property/missing-G | C |
| G.max_side | strict aligned upper bound/shared envelope | 1536; 2048 | boundary/generic-overrides/H200; property/missing-G | C |
| G.max_pixels | positive pixel ceiling/shared envelope | 1572864; 4194304 | boundary/generic-overrides/H200; property/missing-G | C |
| G.min_steps | positive interval | 1 | generic-overrides 2; missing-G/bounds | C |
| G.max_steps | bounded interval | 100 | generic-overrides 10; missing-G/bounds | C |
| G.min_cfg | interval plus distilled effective value | 1.0 | binding rejects ineffective alternate; missing-G | A |
| G.max_cfg | interval plus distilled effective value | 1.0 | binding rejects ineffective alternate; missing-G | A |
| G.max_seed | signed-64 wire ceiling, effective list bounds | 2147483647 | boundary/property and seed mutant; missing-G | C |
| G.max_n | configured output ceiling <= shared max batch | 2; 4 | boundary/generic-overrides; binding/property/missing-G | C |
| G.max_prompt_characters | bounded strict character budget | 16384 | generic-overrides 128; prompt refusal/missing-G | C |
| G.max_prompt_tokens | bounded tokenizer budget <= artifact ceiling | 512 | exact configured limit, generic-overrides64; prompt/missing-G | C |
| G.output_formats | nonempty unique implemented choices | png/jpeg/webp | real encoding each format; generic-overrides onlywebp; missing-G | C |
| G.encoding.png_compress_level | Pillow 0..9, actual encoder argument | 6 | encoding 2; encoder missing-key refusal | C |
| G.encoding.jpeg_quality | Pillow 1..100 | 95 | encoding 81; encoder missing-key refusal | C |
| G.encoding.jpeg_subsampling | explicit Pillow vocabulary | 0 | encoding 2; encoder missing-key refusal | C |
| G.encoding.webp_quality | finite Pillow 0..100 | 95.0 | encoding 82.0; encoder missing-key refusal | C |
| G.encoding.webp_lossless | strict boolean | true | encoding false; encoder missing-key refusal | C |
| G.encoding.webp_method | Pillow 0..6 | 4 | encoding 1; encoder missing-key refusal | C |
| G.evidence_path | pair; contained existing runs report in qualified mode | null | existing generation evidence tests; missing-G | C |
| G.evidence_sha256 | lowercase SHA256, exact bytes and bound record | null | existing generation corruption/identity/config tests; missing-G | C |
| U.mode | strict three-state; qualification does not advertise | disabled | real unmasked qualification route; disabled/qualified property/missing-U | C |
| U.reference_hard_limit | strict 0..protocol MAX_REFERENCES; actual transport cap | 0 | four refs through actual multipart HTTP; overflow/missing-U | C |
| U.reference_soft_limit | strict <=hard; warning/refusal consumer | 0 | three/four refs; warning soft0; invalid/missing-U | C |
| U.reference_overflow_mode | strict/warning, never drops references | strict | warning emits reason; strict refuses/missing-U | C |
| U.max_total_reference_pixels | positive bounded decoded pixels | 1 | warning256 accepts/255 refuses; invalid/missing-U | C |
| U.evidence_path | paired, project-contained runs record | null | record nondefault path; absent/property/missing-U | C |
| U.evidence_sha256 | SHA256 plus exact identity/config/source/deployment/passed | null | record corruption/each field; missing-U | C |
| model_family | separate strict identity, supported package tuple | flux2 | managed9B precise unsupported; config relabel regressions | C |
| model_variant | separate strict identity, verified implemented closure | flux2_klein_4b_distilled | managed9B unsupported, external selection preserved | C |
| model_task | separate selected identity, validated package | native_mask_edit | existing config relabel tests | C |
| model_primary_format | separate format, snapshot/components/GGUF verifiers | gguf | unchanged safetensors loader fixtures and unsupported tests | C |
| model_quantization_profile | separate selection; no inference from filename | Q4_K_M transformer/Q5_K_M text | config relabel and exact GGUF coverage regressions | C |
| device | explicit CPU or CUDA selection for enabled new operations; legacy native-only qualification restrictions preserved | cuda | CPU/float32 real policy/adapter/resource/factory test; invalid device existing refusal | C |
| dtype | shared precision must match generation and pipeline components; CPU contract float32 | bfloat16 | CPU/float32, GPU-shaped float32 doubles, dtype mismatch refusal | C |
| max_cpu_workers | explicit CPU worker count; one registry per worker, bounded host admission | 1 | CPU2 resource admission and factory slots0/1; existing config override/refusal tests | C |
| gpu_sharing | CPU has no GPU lease; GPU uses validated host-local lease | host_lease | CPU null lease with no VRAM admission; incompatible sharing refused | C |
| source_max_side | shared global/native envelope | 1536; 2048 | H2001536/bounds | C |
| source_max_pixels | shared decoded pixel envelope | 1572864; 4194304 | H2002359296/bounds | C |
| gpu_ids | unique explicit selected devices, dynamic slots | [0]; [0,1] | H200[1,2]/missing; two-operation dynamic dispatch | C |
| gpu_count | equals selected device count | 1; 2 | H2001/missing; existing mismatch refusal | C |
| max_gpu_workers | one worker for every selected device, no ignored device | 1; 2 | H2001 with one selected GPU; mismatched2GPU/1worker refuses/missing | C |
| max_batch_size | positive <=admission and frame/output capacity | 2; 4 | H2003/missing; compatible generations microbatch | C |
| max_concurrent_requests | positive >=batch, bounded admission | 2; 4 | H2008/missing; admission overlap/backpressure regressions | C |
| weellm_vram_budget_gb | positive selected worker budget | 6; 64 | H20032/missing; resource envelope regressions | C |
| weellm_vram_reserve_gb | validated reserve within resource policy | 1; 4 | H2005/missing; resource refusal regressions | C |
| weellm_ram_budget_gb | positive worker RAM budget | 16; 64 | H20032/missing; actual process RAM watchdog | C |
| minimum_host_ram_gb | positive prerequisite budget | 4; 64 | H20048/missing; resource refusal regressions | C |
| minimum_device_vram_gb | positive prerequisite inventory | 1; 80 | H20064/missing; resource refusal regressions | C |
| request_deadline_seconds | bounded startup+inference deadline; shared operations | 300; 600 | H200700/missing; actual Windows deadline/reap tests | C |
| worker_startup_timeout_seconds | explicit separate startup budget | 180; 300 | H200200/missing; Windows startup/reap tests | C |
| worker_cpu_threads | positive explicit worker budget | 2; 8 | H2006/missing; existing worker environment tests | C |
| service.capability_evidence_path | native operation binding, contained runs file | historical dev; H200 own path | profile composition/missing evidence tests | C |
| service.capability_evidence_sha256 | bound native source/config record | historical dev; H200 zero placeholder | no absent evidence advertised; composition tests | C |
| service.concurrency_evidence_path | independent native scheduling qualification | historical dev; H200 own path | profile composition tests | C |
| service.concurrency_evidence_sha256 | source/config/deployment binding | historical dev; H200 zero placeholder | composition/refusal tests | C |

**Unchanged settings reused by the new service:** model package/layout/key convention/support status, exact repository/revision/manifests/component paths and prompt contract; provider/endpoints/TLS/service credentials; `device`, `dtype`, shared source_min_side/size_multiple, inference_steps/guidance_scale/strength, VAE controls and prefetch/cache flags; per-image/body/output/frame/prompt budgets; RAM/VRAM fractions/probe timeout; native reference envelope; queue depth/batch window; CPU workers/shutdown/kill; host lease directory/timeout; HTTP listener/server settings; cache/temp roots and HTTP qualification output directory. They retain explicit validated values in all affected profiles and their existing configuration, artifact, service/process, profile-composition and failure tests. No new retry policy or persistent residency is introduced. Family/variant/format unsupported selections refuse precisely, never relabel. Warm residency remains explicitly forbidden by the existing safety invariant.

**Literal inventory:** configurable values are the rows and reused settings above, including configured H200 source/topology/resources. Protocol-bound: endpoint/operation/schema/error vocabulary, signature field names, output format vocabulary, signed-64 seed envelope, role/reference wire ceiling, boolean/positive/count arithmetic and fixed result fields. Artifact-bound: approved package pins/key-count/shape closure, Klein class names and distilled guidance1/no negative text, VAE factor*2 packing, PIL RGB output, one image per explicitly repeated prompt, finite-guard tensor names. Safety-bound: bounded JSON/file/decode/parser maxima inherited from existing validators, fail-closed exact evidence equality, no pixel-exact/global masks, single-use child, no incompatible conditioning batch, no warm pool, validated root containment. Test-only: synthetic images, dummy identities/credentials, synchronization deadlines, fake dtypes/generators, synthetic GPU-shaped record, all-zero H200 setup placeholders. Global internal capacity1 is a conservative evidence invariant, not an implemented worker cap. No filename-format inference, hidden fallback or unclassified deployment literal was introduced.

### Corrected pre-mortem: tracked test table

PM corrections supersede the catalogue's proposed hardcoded model/device/size/count/worker restrictions. The invariant is: validated selection and complete pinned closure, exact effective request policy, one owner per leased batch, qualified advertisement only, explicit refusal before unsupported compute.

| Attack class / catalogue scenario | Tracked test / sibling sweep | Evidence |
|---|---|---|
| Identity/closure: mutable component sharing, other variant, wrong keys | no from_pipe route; managed selection binding/unsupported9B; existing GGUF exact coverage/keymap/slice/shape tests | CPU contract/source |
| Capability: pixel exact, mask leakage into global, stale operation evidence | global mask/strength/pixel_exact refusals; same-listener route; record every material field; native/global binding regression | CPU contract, preservation mutant |
| Capability: inherited native concurrency or unqualified advertisement | global projection clears concurrency evidence/capacity1; qualification advertisement test/property | CPU contract, advertisement mutant |
| Grammar: Unicode/leading zero/unknown/coerced geometry fields | ineffective/malformed fields table; geometry/count/seed Hypothesis property | CPU property, geometry mutant |
| Geometry/count/seeds: configured bounds, overflow and effective receipt | exact call/seed receipt; boundary floor/divisor/count; worker identity/results | CPU contract, seed-bound/effective-seed mutants |
| References: cap, ordering, pixel budget, batch contamination | actual 4-ref HTTP upload/overflow; ordered3-ref call; warning/pixels; isolated global sources | CPU contract, order/global-binding mutants |
| Prompt/negation/quantity: preserve user prompt; ineffective negative CFG | enhanced prompt selected exactly, unchanged prompt transport; negative/CFG refusal; configured token/character limit | CPU contract; semantic image correctness not_run |
| Protocol/model identity: shared endpoint remains Qwen-bound | generic SDK client to FLUX; wrong model HTTP refusal; worker receipts | CPU contract |
| Lifecycle/residency: operation overlap on one device, many-device dispatch | shared queue/admission compatible gen batch; two device operations overlap/release; single-use owner; actual Windows child reaping | CPU scheduler/Windows process |
| Precision: setting ignored or silent conversion | float32 selected path, wrong component dtype refusal, result/request binding | CPU contract, precision mutant |
| Failure: finite tensors, wrong output size/count, OOM, deadlines, death | regular failure table; legacy finite hooks; real Windows crash/malformed/OOM/hang recovery and descendant closure | CPU contract/process |
| Platforms/resources: ignored GPU, bad workers, invalid budgets, paths | H200 topology overrides/missing keys, GPU mismatch refusal, existing resource/path tests; mypy win32/linux | CPU/static; Linux runtime not_run |

### Checks and actual commands

All pytest commands used canonical interpreter `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONFAULTHANDLER=1`, worktree source-only `PYTHONPATH`, matching forward-slash `-o pythonpath`, owned TEMP/TMP and basetemp. Serial test commands, no xdist, sandbox shared-slot-lock exception. Parent and copied-source import origins asserted before acceptance. `.venv` contained bootstrap was used only by real process tests: byte-identical canonical launcher/config plus a read-only site-packages junction; canonical interpreter/dependencies untouched. The bootstrap is retained for PM review and must never be recursively deleted through its junction.

| Check | Actual selection / command suffix | Result and report |
|---|---|---|
| Backend regressions | `-m pytest ... -q` test_flux2_generation, flux2_editor, flux2_multireference, qwen21_editor, image_generation, image_generation_followup, image_generation_fix_round | 631 passed, 5 skipped, one legacy wording failure resolved by focused compatibility check; [log](../.tmp/flux2-gen/backends-final.txt) |
| Service/config/profiles/scopes | `-m pytest ... -q` editor_service, editor_service_failure_contracts, editor_worker, editor_process, managed_service_server, images_edit_endpoint, wp12_a2_profiles, wp12_service_profiles, config, editor_route_profiles, noncomposable profiles, evidence_hash_scopes, json_depth, editor_safetensors, new FLUX tests | 883 passed, 19 skipped, 18 failures classified below and all fixed; [log](../.tmp/flux2-gen/service-final.txt) |
| Compatibility fixes only | external editor identity profile, four loader wire variants, existing FLUX reference mode | 6 passed; [log](../.tmp/flux2-gen/compat-final.txt) |
| Windows process fixture lane | `process_runner.py -o pythonpath=<worktree>/src -o cache_dir=.tmp/flux2-gen/pytest-cache --basetemp .tmp/flux2-gen/pytest-process -q tests/unit/test_editor_process.py` | 25 passed; [log](../.tmp/flux2-gen/process-final.txt) |
| Final source delta | `-m pytest -o pythonpath=<worktree>/src -o cache_dir=.tmp/flux2-gen/pytest-cache --basetemp .tmp/flux2-gen/pytest-freeze -q tests/unit/test_flux2_generation.py tests/unit/test_flux2_smoke.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_config.py::test_external_editor_rejects_local_execution_claims` | 180 passed; [log](../.tmp/flux2-gen/freeze-final.txt) |
| Added audit probes | five named audit tests (warning/pixels, record, encoder missing/override, H200 topology) at `--basetemp .tmp/flux2-gen/pytest-audit`; then only corrected test delta at `pytest-audit-fixed` | final unique 22 cases pass: 7 untouched plus 15 corrected; [initial](../.tmp/flux2-gen/audit-final.txt), [delta](../.tmp/flux2-gen/audit-fixed.txt) |
| Discovery property delta | same environment, `--basetemp .tmp/flux2-gen/pytest-discovery-property -q tests/unit/test_flux2_generation.py::test_capability_without_qualification_never_advertised` | 1 passed; actual service-info and generation capability responses covered for disabled/qualification with and without a supplied record path; qualified missing/invalid record refuses; [log](../.tmp/flux2-gen/discovery-property.txt) |
| Targeted mutants | copied src/tests/configs; canonical `-m pytest -o pythonpath=<copy>/src -o cache_dir=<copy>/.tmp/pytest-cache --basetemp <copy>/.tmp/pytest-<mutant> -q --tb=short tests/unit/test_flux2_generation.py::<focused-test>` | unmutated baselines7+1 pass; **8/8 KILLED** at intended assertions; [table/log links](../.tmp/flux2-gen/mutants.md) |
| Ruff format | canonical `-m ruff format --check` on 18 changed/new source files and one new test; only the test rechecked after new audit probes | exact outputs: **`19 files already formatted`**, then **`1 file already formatted`**; [source freeze](../.tmp/flux2-gen/ruff-format-final.txt), [test delta](../.tmp/flux2-gen/ruff-format-audit.txt) |
| Ruff lint | canonical `-m ruff check` same 19 files; then only the changed audit test | each `All checks passed!`; [freeze](../.tmp/flux2-gen/ruff-check-final.txt), [delta](../.tmp/flux2-gen/ruff-check-audit.txt) |
| Mypy | canonical `-m mypy --platform win32` and `--platform linux`, owned caches, 18 changed/new source files | each `Success: no issues found in 18 source files`; [Windows](../.tmp/flux2-gen/mypy-freeze-win.txt), [Linux](../.tmp/flux2-gen/mypy-freeze-linux.txt) |
| Earlier source typing | canonical mypy src on both platforms, before final binding delta | each210 source files clean; final scoped check supersedes it |
| CPU selection/resource delta | configured CPU generation/global calls, real CPU envelope and two registry slots; existing native invalid-device table and four safetensors wire loader cases | new CPU test1 passed, prior unchanged regressions12 passed; two affected float32/config cases passed; [final CPU/registry](../.tmp/flux2-gen/cpu-registry.txt), [legacy](../.tmp/flux2-gen/cpu-device.txt), [config](../.tmp/flux2-gen/cpu-fixed.txt) |
| CPU static delta | Ruff format/check four changed files, then only service/test after resource fix; mypy three source files then service on both platforms | exact format outputs `4 files already formatted`, `2 files already formatted`; lint clean; mypy3 and1 files clean each platform; device/resource reports under the retained report directory |
| Diff/bytes/instructions | scoped `git diff --check`; LF scan changed hash-scoped Python/YAML; AGENTS/CLAUDE byte equality | PASS; [32-file SHA256 inventory](../.tmp/flux2-gen/final-bytes.md); protected PM files unchanged |

Counts overlap across selections; they must not be added into a unique full-suite count. No full suite ran.

**Mutation final delta:** two additional changed-line mutants cover CPU admission (restored CUDA-only gate) and no-GPU resource admission (restored VRAM request). Each copied-source baseline1 passed and each intended refusal broke the valid selection. Final total **10/10 KILLED**; no prior mutant replayed. The earlier eight-mutant check row records its original bytes; the [mutant report](../.tmp/flux2-gen/mutants.md) includes both final logs.

**Failures diagnosed, not hidden:** generic schema expansion initially broke required-field contracts; FLUX-specific fields moved into its subclass, legacy tests unchanged. External FLUX missing-key enforcement incorrectly ran on legacy external profiles; limited to managed listeners. Safetensors native loader unnecessarily gained a new keyword; legacy call restored. A legacy error wording expectation was preserved. Fifteen Windows process failures came from the absent contained `.venv`; the approved read-only bootstrap and explicit child origin/faulthandler guards fixed the runner without bypassing path validation. Added audit probes initially reused a one-shot fixture directory and treated two-device/one-worker topology as valid; fresh backend instances reuse fixture config, and mismatched topology is explicitly refused. A mistyped final test selector caused collection exit4/no tests and was corrected. Mutation report classifiers omitted pytest assertion renderings; logs proved intended failures and were counted without replays.

**Windows runner guards:** its pytest collection plugin prefixes `_FIXTURE_PROGRAM` and `_OWNED_DESCENDANT_PROGRAM` with `faulthandler.enable()` plus `image_correction` origin assertion against exact `PYTHONPATH`; nested descendant enables faulthandler. No backend, path security, termination or cleanup API was replaced. It invokes `pytest.main` on the existing process suite. Child cache/temp environment roots were owned scratch. No access violation or unresolved hang occurred.

**CPU correction:** self-review caught inherited CUDA-only admission despite source support for CPU. The validated CPU selection now reaches the real adapter, configured generator, safetensors device target, host RAM envelope and all configured CPU registry slots; VRAM admission/lease is absent. Test setup initially retained dev geometry/GPU lease values and tried an invalid sharing vocabulary; it now selects the actual CPU contract (`gpu_sharing: null`). No CPU model was loaded; the installed/pinned runtime gap still applies. This is covered by the CPU delta checks and final two mutants, not by older source-freeze results.

### Single-pass self-review

| Dimension | Verdict / evidence |
|---|---|
| Correctness, interfaces, API version | PASS CPU: exact regular pipeline signature, loader guards, generic SDK endpoint, ordered bytes, real encoder; managed pin mismatch setup is explicit |
| Edge/failure paths and platform | PASS CPU/static: property/parameter tables, deadline/OOM/finite/output errors; real Windows owner tests; Linux execution pending |
| Identity/evidence/security | PASS candidate: exact model/runtime/source/profile/deployment, seed receipt; synthetic record tamper checks; operation evidence independent, global reference policy bound; no credential inspection/model payloads |
| Configuration/literals | PASS rows above: explicit blocks, required keys and effective override/refusal tests, existing validated shared policies; no hidden new residency setting |
| Concurrency/lifecycle | PASS CPU scheduling/process: one owner per leased batch; no unsafe source mixing; compatible generation microbatch; two slots overlap; unload before lease release; no live GPU concurrency claim |
| Tests/docs/hash scopes | PASS scoped: native/Qwen fixtures unchanged, closed scope equality and bounded JSON inventory; note/index/profiles/guides aligned; historical report bytes preserved |
| Scope/requirements | GEN-1/2/3/4/6/7/8 implemented; 9B external remains selectable, managed unsupported precise; no route reordering, no multi-pass or quality-scope expansion |

### not_run and remaining work

- **GPU qualification:** GEN-9/10, both 8 GB and H200, generation/global/reference/native requalification, per-operation concurrency, residency/VRAM/memory limits, genuine component lifecycle, throughput and latency: `not_run`, explicitly out of scope/no GPU authorization. All new committed operation modes remain disabled.
- **Quality/semantic correctness:** GEN-11, image quality, reference influence, preservation judgments, R3-E2E real generation: `not_run`; CPU doubles are not model evidence. Backend-neutral multi-pass GEN-5 belongs to R3-A3-MULTIPASS.
- **Pinned tokenizer/processor tests:** one FLUX tokenizer and four Qwen processor cases skipped because artifacts absent; no downloads. Nineteen profile cases skipped because profiles contain no editor section.
- **Linux/H200 runtime/CI:** `not_run`, unavailable host/not authorized here. Windows process proof does not establish Linux execution. No dependency install, cloud/provider/network call or training. System process inventory via CIM was denied by the sandbox; all owned tool sessions completed and real process fixtures assert descendant closure, with no detached server started.
- **Independent reviews:** `not_run`, PM schedules two fresh high-risk reviewers. No replays of already killed mutants; wider suites/unrelated mutation replays `not_run` by scope/no-redundant-verification rule.
- **Deployment:** PM binds fresh evidence after source/profile freeze, installs approved project-local runtime if approved, chooses collector FLUX generation profile and changes dev route order after qualification. These actions were not performed here.

### Cleanup

Owned source/mutant copies, pytest basetemps, temp/cache trees and helper scripts removed: initial pass **820.53 MiB**, final CPU/static/mutation pass **401.19 MiB**, plus the small property-probe scratch (about **1.19 GiB** total). Only small cited reports and [Windows runner provenance](../.tmp/flux2-gen/process-runner.md) remain; [cleanup record](../.tmp/flux2-gen/cleanup.md). The contained read-only `.venv` bootstrap stays for PM review; model/evidence/PM-input trees and canonical dependencies were preserved. No child/server/test runner remains owned by this task.

## Handoff

- **Current status:** REVIEWING; CPU candidate PASS; GPU/release acceptance not established.
- **What was already done:** real implementation, explicit disabled profiles, scoped CPU/property/process/static checks, ten killed mutants, operation binding/device/resource regressions and audit; no Git writes.
- **What the next agent must do:** read research table first; review only final delta, audit and remaining limits; PM integrates, deploys approved pin, qualifies each operation/host before advertising and selects collector/dev routes.
- **What must not be repeated:** passed checks for identical bytes, completed mutants, historical report rebinding, GPU/provider calls in this CPU attempt, concurrent heavy dev residencies, synthetic-mask global editing or silent fallback.

# Agent brief footer (append verbatim to every brief; decision 183)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler`; a worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.

10. **Test concurrency (decision 197):** run every pytest, mutant or probe test command through the machine-wide slot limiter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/test_slot.py -- <absolute interpreter path> -m pytest ...` (absolute paths only). It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run test commands in parallel outside it. Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tests directly (one test command at a time, -n at most 2) and the PM enforces the limit by scheduling at most 4 test-running agents (2 during GPU jobs).

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; if the task is ambiguous, write the question instead of guessing; report truthfully and list what you could not check; leave nothing running.

## Attempt 2

Implementation brief: fresh Sol, high, user-authorized A-F and listed non-blocking repairs; no subagents. PM owns Git and independent delta review. HEAD at start: bff4d5d. Constraints: canonical read-only environment; no installs, network, GPU, models or PM-owned state edits.

### Configuration impact (completed before runtime edits)

- `FluxGlobalEditSettings.guidance_scale` and `.inference_steps`: required strict effective distilled guidance 1.0 and bounded positive steps; own pipeline consumers and global evidence projection. Explicit in dev, H200, native-mask example and both existing evaluation examples; missing/invalid/override tests.
- `LocalEditorSettings.images_generations` / `.flux_global_edit`: non-null explicit FLUX policies including disabled; foreign FLUX policies rejected; no native inference changes.
- `safetensors_package.*`: complete immutable selection enters generation digest (manifest hash/path, snapshot and transformer paths, identity/layout/key convention). Prior records refused, never rewritten.
- Shared `max_prompt_characters`: global effective transport/compiled prompt enforced in parent and worker before load; existing setting/profile values retained.
- RAM/VRAM budgets and device: CPU loader uses host allowance; CUDA retains intersection; no new default or allowance.
- Concurrency, seed receipt, evidence recheck/discovery: repair existing contracts, no new deployment setting. Paths, endpoints, topology, dtype, geometry, retries, deadlines, lifecycle remain as declared in a1; no new choice.

### Research evidence (before code)

| Question/root cause | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| A: batching isolation | editor_service.py:422-424; concurrency.py:477-485; Claude review F1 | raw | NONE isolation also affects compatible Qwen; restrict to explicit FLUX global operation | source-verified |
| B: immutable package | managed_service_server.py:519-614; editor_safetensors.py:880-914; image_generation.py:628-679 | raw | selected package omitted from generation digest although loader consumes it | source-verified |
| C: operation blocks | config.py:1912-1939,2010-2065; managed_service_server.py:283-305 | raw | nullable/foreign disabled policies admitted; composition tied to generation presence | source-verified |
| D: actual arguments | installed Diffusers 0.41.0.dev0, pipeline_flux2_klein.py:616-637,587-596; pipeline_flux2_klein_inpaint.py:825-850,798-807 | raw | both accept explicit num_inference_steps/guidance_scale; distilled CFG >1 ineffective; independent global settings are real arguments | source-verified |
| E: effective prompt | flux2_image_backend.py:177-224,343-358; local_editor.py:618-623; flux2_editor.py:379-396 | raw | global path lacks character check; shared function returns transport verbatim or compiled V06 | source-verified |
| F: device budget | editor_safetensors.py:886-893,921; editor_service.py:1050-1056 | raw | loader intersects GPU allowance even on CPU; shared service does not | source-verified |

Plan: fix class gates and independent global policy; add barrier/package/null/prompt/layout/seed/evidence regressions; run directly affected CPU tests serially, 5-10 copied-tree mutants, scoped Ruff/mypy; correct contradictory a1 wording, append audit/results and clean owned scratch. Independent review and live qualification remain PM work.

# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Template copied before code; attempt-2 impact and raw-source research are recorded above. Unchanged API/lifecycle research remains in a1.

## Task brief

- **Task name:** R3-FLUX2-GEN a2; implementer under user delegation.
- **Task difficulty and assigned model:** high-risk; user assigned fresh Sol/high, no subagents or Claude definition.
- **Reasoning effort and reason:** high; exact package evidence, independent inference and qualified Qwen regression.
- **Preloaded skills:** repository config-audit and handoff-report, read this attempt.
- **Objective / expected output:** all triaged A-F class fixes and requested non-blocking repairs; tracked regressions, CPU evidence and audit.
- **Scope:** six runtime files; five profiles; three test modules; corrections to the existing operation note/index; this handoff.
- **Acceptance criteria / constraints:** user a2 brief and footer; canonical interpreter, no Git writes, PM-owned state, installs, model/GPU/provider/network work or full suite.
- **Prior work / prohibited repetition:** a1 and both reviews supplied; retain failed/history evidence and never rebind qualification records.

### Research required before code

A-F roots and D's installed regular/inpaint guidance and step arguments; answered in the pre-code Research evidence above. No new external API.

### Configuration impact

See completed pre-code impact above; unchanged dimensions reuse a1's audit. The delta below owns every changed setting/behavior.

## Completion report

- **Work completed:** A-F and listed non-blocking repairs implemented; detailed checks/final status follow below.
- **Important changes:** global policy owns guidance/steps; CPU uses host RAM; immutable package selection binds generation; Qwen compatibility grouping restored. Old evidence bytes unchanged.
- **Limits:** contract doubles/synthetic records only. Canonical installed WeeLLM remains the unapproved de0fa799 pin; approved-pin live behavior, 8 GB/H200 quality and R-167 managed9B remain unqualified and outside this fix.

### Research evidence

See the pre-code table above (file:line for every class root cause and raw installed Diffusers 0.41.0.dev0 signatures). Source inspection supports this implementation; no live inference experiment.

### Configuration audit delta

`G=images_generations`, `U=flux_global_edit`, paths relative to the FLUX listener. New tests are in test_flux2_generation_a2.py unless named otherwise. Profiles: dev, linux-h200, flux2-klein-native-mask example and both existing R1 FLUX evaluation examples.

| Operational value | Configuration path | Validation/consumer | Profile | Override/refusal test | Literal class |
|---|---|---|---|---|---|
| Global guidance | U.guidance_scale | required StrictFloat, exactly effective distilled1; actual regular call; global projection | all five:1.0 | global_inference_independent_of_native_projection; global_inference_invalid_values_refused; test_flux2_generation::global_policy_every_key_required | configurable value, artifact-bound singleton1 |
| Global steps | U.inference_steps | required StrictInt1..100; actual call; global projection | all five:4 | independent native8/steps11 vs global1/steps7; invalid0/bool/101; every-key-required | configurable; safety-bound parser range |
| Generation object/mode/policy | G | non-null FluxGenerationSettings on managed FLUX, even disabled; no Qwen policy | existing explicit disabled object | managed_flux_requires_nonnull_operation_objects; flux_refuses_legacy_qwen_generation_policy; nonflux_listener_refuses_foreign_operation_blocks | configurable / protocol-bound policy discriminator |
| Global object/mode/backend | U | non-null on managed FLUX; no foreign blocks; independent composition | existing explicit disabled object | same null/absent/foreign table; global_record_rechecked_per_request_native_discovery_survives constructs global with no generation | configurable / protocol-bound routing |
| Manifest bytes | safetensors_package.manifest_sha256 | entire selection in generation listener digest / deployment | unchanged explicit package fixtures; production GGUF profiles remain selected | generation_package_changes_refuse_old_record, both layouts; unchanged record bytes asserted | configurable immutable artifact binding |
| Manifest location | safetensors_package.manifest_path | same full selection binding | same | same test, both layouts | configurable |
| Snapshot location | safetensors_package.snapshot_path | same full selection binding | same | same test, both layouts | configurable |
| Transformer location | safetensors_package.transformer_path | same full selection binding; null in complete snapshot | same | same test, architecture components; existing snapshot-null validator tests | configurable |
| Layout/key convention | safetensors_package.layout/source_key_convention; model_source_key_convention | complete selection binding, existing identity equality and layout rules | unchanged separate validated identities | record tests across both layouts and alternate valid component convention; test_editor_safetensors selection tests | configurable |
| Global effective character budget | max_prompt_characters | effective transport/compiled prompt checked by parent's compatibility admission and worker prepare before load | unchanged explicit values | global_prompt_budget_before_load: exact boundary/overflow x transport/compiled x parent/worker | configurable |
| Host materialized allowance | weellm_ram_budget_gb / device | CPU loader host RAM only; RAM overflow refused before import | unchanged explicit budgets | safetensors_device_budget_before_runtime_import: RAM16/7 admit6, RAM5 refuses6; both models/layouts | configurable / protocol-bound GiB |
| GPU materialized allowance/reserve | weellm_vram_budget_gb / weellm_vram_reserve_gb / device | CUDA retains RAM/(VRAM-reserve) intersection | unchanged explicit budgets | same table CUDA over VRAM and over RAM; exact boundary; existing independent_materialized_budgets tests | configurable |
| Qwen batch grouping / global isolation | max_batch_size / U / backend | unique keys only for explicit global projection or inherited reference isolation | unchanged | compatible_concurrent_qwen_edits_form_one_batch_of_two; existing global cannot-batch/multi-slot tests | configurable / safety-bound conditioning isolation |
| Global evidence/discovery | U.evidence_path / evidence_sha256 / mode | recheck on each Images Edit; invalid global evidence withholds only global advertisement | unchanged paired fields | record deletion/replacement after startup gives503; native service-info200 | configurable / protocol-bound qualification |
| Effective seed receipt | G.seed / n | existing process check binds exact contiguous list; test gap closed | unchanged | process_generation_rejects_missing_or_wrong_seed_receipt: None/wrong count/wrong seed and positive decode | configurable / protocol-bound receipt |
| No-listener client identity | generation.identity / request discriminator | exact implemented Qwen or FLUX managed identity selected by policy; listener-bound safetensors retains package-aware check | unchanged generation identity selection | no_listener_generation_identity_check, Qwen/FLUX positive and mismatch refusal | configurable / artifact-bound implemented identity |
| Qwen divisor | G.geometry_divisor | named GEOMETRY_MULTIPLE replaces bare32 | unchanged | existing generation geometry/policy boundary tests | artifact-bound32 |

Retained literal inventory: new profile4 is configurable steps; distilled1 is artifact-bound (installed source above); step parser1..100 is safety-bound, matching the native step schema. Backend/policy/error/identity/digest field strings are protocol-bound; object() conditioning isolation is safety-bound. Test values/receipts/records/images are test-only. No hidden default or known defect literal remains. All other inference/topology/path/deadline/lifecycle settings and audit rows remain unchanged from a1.

### Finding-by-finding fixes and sibling sweeps

| Finding/class | Fix location | Tracked tests / sibling sweep | Result |
|---|---|---|---|
| A: overbroad conditioning isolation | editor_service.py:423-427 | reviewer barrier becomes compatible_concurrent_qwen_edits_form_one_batch_of_two; same Qwen source/two prompts form one batch2. Existing global distinct-source refusal, generation batch2 and dynamic slots retained; Qwen/native adapters unchanged | PASS CPU contract; A mutant kills with [1,1] != [2] |
| B: incomplete immutable package identity | managed_service_server.py:598-600 | generation_package_changes_refuse_old_record: snapshot/manifest path/hash in both layouts; component transformer/convention; positive control and old-record refusal, historical bytes unchanged. Both layout selection suites also pass | PASS; B mutant7 failures at digest mismatch (convention already separately bound) |
| C: presence vs validated operation identity | config.py:2013-2030; managed_service_server.py:285-300; editor_service.py:1385,1402,1633 | null/absent G/U; legacy disabled/qualification policy; Qwen foreign G/U disabled/qualification; global-qualified app with no generation independently checks evidence. App rejects foreign global objects at construction | PASS; null mutant kills |
| D: native/global inference coupling | flux2_operations.py:35-36; flux2_image_backend.py:352-361; managed_service_server.py:625-627 | required guidance1 and steps; override7 reaches actual regular call while native8/11 stays untouched; native projection canonical bytes equal; global projection differs; missing keys/invalid numeric/bool/NaN/step envelope | PASS; both guidance/steps mutants kill |
| E: effective prompt budget bypass | flux2_image_backend.py:209-212 | parent's registry compatibility path delegates through EditorProcessAdapter.compatibility_key (:537-538), before submit/load; worker prepare rechecks. Exact-boundary/one-char-overflow x transport/compiled x parent/worker; no loaded pipeline, queued observation or inference on refusal | PASS; prompt mutant kills4 overflow cases |
| F: CPU/GPU resource-policy conflation | editor_safetensors.py:886-890 | both families x both layouts x CPU host allowance/overflow/override and CUDA RAM/VRAM intersection/boundary. Sentinel runtime-import boundary proves admission/refusal without model import. N1 plus three sibling fixture sites declare device explicitly | PASS; CPU budget mutant kills8 cases |
| N: evidence/receipt test gaps | test_flux2_generation_a2.py | deletion/replacement after startup refuses each request503; service-info200 retains native capability and withholds global. Process decoder refuses None/wrong-length/wrong-seed receipts; positive decode tested | PASS; both surviving reviewer mutants now killed |
| N: no-listener identity / named32 / docs | config.py:5628,2057; existing operation note/index | Qwen/FLUX policy selects its exact implemented managed identity even without a local listener; mismatch refused. Bare32 replaced by artifact-bound GEOMETRY_MULTIPLE. Existing note corrected for independent global inference, complete package and shared prompt gate; no new docs | PASS bounded source/contract |

### Checks and limits

Full selections, actual options, failed fixture iterations and exact subprocess arguments: [commands](../.tmp/flux2-gen-a2/commands.md). No full suite.

| Check / evidence class | Actual result |
|---|---|
| Changed three modules, incremental CPU contract checks | initial318 passed/35 failed (missing profile fields/stale fixtures/new fixture errors); corrected351 passed/2 failed (new fixtures only); final package8 passed, no-listener/global-bound/missing-key delta16 passed, strengthened byte projection1 passed. Failures retained, passing unchanged cases not replayed |
| Unchanged native/Qwen + affected generation/service/profile suites | **785 passed,24 skipped,1 failed**; regression-tests.txt. Failure: test_qwen21_capacity_one::test_cli_selects_a_capacity_one_listener_by_its_local_services_key, cli.py:594 requires absent worktree `.venv`. This environment prerequisite is unchanged; no venv/junction or guard bypass was added |
| Targeted copied-source mutants | **9/9 KILLED**, actual failures at intended assertions; [mutant inventory/logs](../.tmp/flux2-gen-a2/mutants.md). Source origin asserted each run; original tree never mutated |
| Ruff format/check | Exact `ruff format --check`: **`9 files already formatted`**; after the only subsequent test assertion change: **`1 file already formatted`**. Final checks **`All checks passed!`**; logs linked from commands |
| Mypy, changed runtime files | **`Success: no issues found in 6 source files`**, mypy-final.txt; no claim of strict mypy checking untyped test helpers |
| Profile digest attribution | [five-profile digests](../.tmp/flux2-gen-a2/profile-digests.md): required global keys change YAML/runtime/global pins; GGUF generation policy/listener digests unchanged. Safetensors selection now changes listener digest. No historical record or evidence pin rebound |
| Self-review | All A-F and non-blocking acceptance items, arguments/effective settings, sibling/failure paths, Qwen compatibility, containment/auth/evidence, resource/lifecycle ownership, Windows-neutral dispatch, literal inventory, profile/note consistency checked. No additional code defect identified; live limits and CLI environment failure retained |

Versions observed: CPython3.12.10; pytest9.1.1; Diffusers0.41.0.dev0; Pydantic2.13.5; Hypothesis6.168.3; Pillow12.3.0; Ruff0.16.7; mypy2.3.1. Import/pip origins verified, source-only child PYTHONPATH in mutants; no dependency writes.

**not_run:** full suite (forbidden); Windows/Linux CI and real Linux execution; live CPU/GPU/model/provider/network/download work, 8GB/H200 inference/residency/concurrency/quality/performance and operation qualification (not authorized); approved f933 streamed dtype behavior (installed pin differs); real editor_process/private-HTTP process suites (no lifecycle code delta, worktree environment unavailable, no listener/network permission); five pinned tokenizer/processor artifact cases (absent),19 profiles without editor sections; Linux mypy (no platform-dependent change); strict mypy on test modules (repository runtime scope); extra mutants/replays (nine sufficient and targets unchanged). The original CLI test is **failed**, not relabelled skipped/not_run. GEN-5/9/10/11 and H2009B fulfillment remain PM integration/qualification work; managed9B is still precisely unsupported by the existing loader, not removed from required scope.

**Procedural deviation:** a running lastfix test session was mistakenly followed by the regression command, briefly overlapping two CPU commands contrary to the brief. The next poll showed lastfix completed; an attempted stop via CIM was sandbox-denied. No crash/hang, detached process or later overlap occurred. Consequently this is **not a clean acceptance handoff** despite the class fixes and mutant results. Failed lastfix evidence was replaced only by the affected serial finaldelta checks; see commands.md. The PM must explicitly assess this deviation and the environment limitation rather than treating this as an unconditional PASS.

**Lessons for PM at acceptance:** profile field order is not stable: assert edit match counts (the unasserted initial regex matched0), then load each changed profile before tests. New refusal fixtures must satisfy unrelated schema minima and remove all linked route bindings. Treat every returned running session as active until its completion is observed; never start another pytest based on elapsed time. Record these in the owning lessons file at acceptance; no new documentation added here.

## Handoff

- **Current status:** REVIEWING — A-F CPU/source fixes implemented; clean acceptance **not established** (CLI environment failure and disclosed scheduling deviation). Independent delta review and all live qualification pending.
- **What was already done:** six runtime fixes, five explicit profiles, tracked class/survivor regressions, nine killed copied-tree mutants, scoped static checks, existing note correction, complete research/audit/digest attribution. Branch r3-flux2-gen-20261009; HEAD bff4d5d unchanged; no stage/commit/push or PM-owned state edits.
- **What the next agent must do:** review this delta against both a1 findings, assess disclosed deviation, and run the unchanged CLI environment test in a PM-approved canonical checkout. Coordinate approved WeeLLM pin/artifacts before separate live qualification; retain required external/H2009B and collector integration work. No code defect from A-F remains known.
- **What must not be repeated:** no recreated worktree venv/junction, identity substitution/evidence rebinding, ineffective native-guidance change, dropped references, full-suite/worktree live inference, redundant passing-byte replay or parallel test command. Keep failed a1/fixture/environment evidence distinct from final contract passes and GPU qualification.
- **Cleanup:** owned copied tree, test basetemps, mypy/pytest caches and temp redirects removed after all sessions completed; only small cited reports/helpers remain. Pre-existing root Ruff cache is retained (created before this attempt), not claimed as owned. Reclaimed-byte evidence is in cleanup.txt; no server or detached process started.
