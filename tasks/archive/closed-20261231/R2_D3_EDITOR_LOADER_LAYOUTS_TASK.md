> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 D3: Diffusers snapshot and single-file safetensors editor loading

## Task brief

- **Task name:** R2-D3 editor loader layouts.
- **Responsible role:** AI Engineer.
- **Task difficulty and assigned model:** moderately hard. Tier 2, Codex GPT-6.1 Sol (`gpt-6.1-sol`), launched through the Codex desktop app CLI 0.159.2. Sonnet 5.5 (`sonnet-implementer-high`) is the second tier-2 model if Sol uses its two attempts.
- **Reasoning effort and reason:** high. The change touches evidence-bound model identity and checkpoint closure, where a silent misload breaks qualified routes.
- **Preloaded skills:** `config-audit`, `handoff-report` (read `.claude/skills/*/SKILL.md` yourself).
- **Objective:** close audit item D3 (`tasks/R2_CAPABILITY_AUDIT_REPORT.md`). AGENTS.md section 10 and the user-confirmed requirement in N011 say self-hosted editor loading must accept a complete Diffusers repository/snapshot layout and an architecture-specific single-file component layout (supported safetensors and GGUF). Today `src/image_correction/editor_model_packages.py` registers runtime adapters only for the FLUX.2 Klein 4B GGUF component bundle (`flux2_klein_gguf_descriptor`, line 534) and the Qwen-Image-2.1 component package. `schema_only_editor_model_packages()` (line 649) refuses every other layout.
- **Current status:** the audit, user decisions 105 and 106 (`tasks/STATUS.md`).
- **What was already done:** the GGUF component path for FLUX.2 Klein 4B and the Qwen-Image-2.1 component mapping (`qwen21_component_mapping.py`) exist and are qualified. N011, N039 and N030 record the loader research.
- **Scope and affected files:** `editor_model_packages.py`, `flux2_artifacts.py`, `flux2_editor.py`, `qwen21_component_mapping.py`, `qwen21_editor.py`, the related config models in `config.py`, example profiles in `configs/`, tests, `docs/editors.md`, `docs/model-storage.md`, N011 and the note index. Inspect callers first; keep the change within the implemented identities:
  - FLUX.2 Klein 4B (the implemented variant), image edit task: the Diffusers snapshot layout (`model_index.json` plus component subfolders with safetensors) and the single-file safetensors transformer with its companion configuration, tokenizer, text encoder, VAE and scheduler closure.
  - Qwen-Image-2.1, the implemented edit task: the same two layouts.
  - Other FLUX.2 variants and other Qwen tasks stay truthful `unsupported` descriptors.
- **Approach (user decision 106):** download nothing. Build on the loaders the pinned libraries already support (for example Diffusers `from_pretrained` for snapshots and `from_single_file` at component level). Verify every function and argument in the pinned `.venv` source and record the evidence. Do not use a pipeline-level GGUF load. The served path must actually load the new layout: confirm how the WeeLLM listener (pinned runtime `weellm:de0fa799329d24448fbdad65fcea57eaa6d653ba`) and the Diffusers path consume the model. If a layout cannot be loaded by the pinned runtime, implement it through the pinned Diffusers loaders inside the editor service, behind the same descriptor and preflight; never relabel or convert a checkpoint.
- **Expected output:** registered descriptors and adapters for the layouts above; preflight that checks the companion closure, the original key convention, the exact remapped tensor names and shapes, and complete required-key coverage before any compute; precise refusal codes for incomplete or mismatched packages; documentation and an implementation-notes entry.
- **Acceptance criteria:**
  - Tiny synthetic safetensors fixtures (headers plus small tensors written by the tests under the worktree `.tmp`) cover, for each family and layout: a complete package passes preflight; a missing companion, a wrong key convention, a shape mismatch, a missing required key, an extra unknown key, and a mislabelled extension each refuse with their exact code.
  - File extension or filename alone never decides the format.
  - Existing GGUF-component behavior, its hashes and its evidence binding are unchanged (run the existing FLUX and Qwen package tests).
  - Live loading of a layout absent from `models/` is reported `not_run`, never claimed.
  - Ruff, mypy and the focused suites pass. Run the canonical full suite once at the end.
- **Constraints and security cautions:** no installs, downloads, network, GPU, model or provider calls. Never touch `.secrets`. All temporary files stay under the worktree `.tmp`. Windows and Linux path handling must stay platform-neutral. Do not commit, push, stash or merge.
- **What must not be repeated:** do not re-run the capability audit; do not reopen the GGUF component design; do not infer a model from a filename.

### Configuration impact

- Attempt 2: retain `SafetensorsEditorPackageSettings` and both commented profiles; no new deployment defaults. Correct serialized text-encoder closure using validated companion `tie_word_embeddings` and pinned Transformers declarations; retain all unique canonical keys. Existing `weellm_ram_budget_gb`, `weellm_vram_budget_gb` and `weellm_vram_reserve_gb` independently constrain materialization. Add failure evidence for provenance, links, companion identity and all offline flags. Restrict Qwen components to the official pinned manifest source. Refuse safetensors served startup until identity-specific qualification tooling exists. Restore GGUF-only capability gates. Preserve backend wire field names and document their layout-dependent meaning. Mirror Qwen discarded logits before device transfer; precise unsupported dtype refusal. No timeout, topology, inference-quality or lifecycle default changes.

- `editor.local` package settings in `config.py`: new layout and format selections for the FLUX.2 Klein and Qwen-Image-2.1 bindings (layout, per-component paths, expected identities). Each must be validated, appear in a commented example profile, and have a non-default override and a failure test.
- Profiles: `configs/dev.yaml` keeps its current GGUF/component selections unchanged; add commented examples (or a new example profile) for the snapshot and single-file layouts.
- No device, concurrency, timeout or lifecycle defaults change.
- Attempt 1 implementation inventory: `SafetensorsEditorPackageSettings` defines the six explicit selection fields under `editor.local.safetensors_package`; matching LocalEditorSettings package identity fields are validated together. QwenImageRouteSettings permits all eight legacy artifact fields to be explicit null only for the safetensors binding. New paths are projected through the existing backend dataclasses as `safetensors_package_json`, with path agreement checked on worker reconstruction. Existing RAM/VRAM settings also bound the new materialized loader. Both family example profiles contain validated commented overrides; dev.yaml is unchanged. The task template was read and copied to ignored `.tmp/d3-task-template.md` before runtime edits.

## Completion report

### Attempt 1 historical report (superseded by Attempt 2 below)

Both independent reviewers subsequently returned NOT READY; the Attempt 1 statements below describe its original snapshot only. Attempt 2's completion report, corrected audit and explicit P4 limitations are authoritative for the current candidate.

- **Work completed:** added `editor_safetensors.py` and its synthetic regression matrix; extended package identities/configuration; connected selected layouts through editor_service and the existing backend/worker wire; preserved the GGUF branches; added commented overrides to the Klein/Qwen profiles and updated N011/index, editor/storage docs, README, implementation plan/notes, lessons and project state. Extended affected evidence source scopes to include the new module. No artifact manifests, model files, dependency lists, secrets, historical evidence, Git index or commits were modified. D5's pre-existing brief change is preserved and included in the candidate inventory, but is not D3 implementation work.
- **Result and evidence:** unit/mock_contract: final focused suites **374 passed, 6 skipped** in 29.07 s; new D3 suite alone **74 passed** in 18.00 s. Unit/source/evidence-scope: **47 passed** in 47.62 s. Ruff check and format --check passed; configured mypy passed on **151 source files**. The single full suite returned **5313 passed, 64 failed, 45 skipped, 14 errors, 3 warnings**, exit 1, in 584.57 s. No independent review has occurred. Ignored command logs and API/literal evidence are under `.tmp/`; freeze inventory is `.tmp/review/candidate-manifest.json`.
- **Important changes and reasons:** pinned WeeLLM safetensors seekers do not map BFL/ComfyUI single-file keys, so these new layouts use pinned Diffusers task-specific from_pretrained/from_single_file inside the same editor service. They advertise distinct provider/runtime/model identities and `not_live_qualified` descriptors. Original conventions and duplicate remap targets are checked with real pinned converters on meta. Official companion hashes prevent a differently configured family/variant from becoming an accepted self-consistent package. A header-only inspection found the approved FLUX VAE's I64 scalar counter; the new bounded parser supports its exact buffer role while rejecting integer weights. Stored F16/BF16/F32 floating tensors are loaded into the explicitly selected BF16 compute profile. No checkpoint is converted on disk or substituted.
- **Problems, risks and remaining work:** the broader process subset had **13 failed, 99 passed** because its worktree-local `.venv` prerequisite is absent; the authorized shared interpreter does not satisfy those tests' existing root assumptions. No duplicate environment or runtime workaround was created. New safetensors artifacts/manifests are absent and their live load, GPU fit/activation budgets, performance, overlap, Images Edit qualification and visual quality are `not_run`. Materialized weight admission is a minimum footprint check, not proof of peak fit. Existing qualification tools/reports use GGUF identities; PM must qualify the new identities separately rather than reuse those reports. The candidate needs fresh independent same-family and cross-family agent review before integration. Source hash changes stale affected historical qualification; retain old bytes and inventory/requalify in the PM's planned stage. No Linux/CI result is inferred from Windows.

### Actual commands

All Python commands used `. ./.tmp/d3-env.ps1` first, which contains the user-prescribed PYTHONPATH, user-site/bytecode disabling, project-local TMP/TEMP/TMPDIR and mypy cache, offline flags and canonical interpreter path. It additionally keeps Ruff's cache in `.tmp/ruff-cache`. `.tmp/d3-env-check.py` asserted the application import origin under the worktree src, isolated sys.prefix, and recorded interpreter/package versions. `.tmp/d3-provenance.py` verified pip's origin and WeeLLM's exact PEP 610 commit. No installs occurred.

```powershell
& $py -m pytest -p no:cacheprovider tests/unit/test_editor_safetensors.py tests/unit/test_editor_model_packages.py tests/unit/test_flux2_artifacts.py tests/unit/test_flux2_editor.py tests/unit/test_flux2_multireference.py tests/unit/test_qwen21_artifacts.py tests/unit/test_qwen21_component_mapping.py tests/unit/test_qwen21_editor.py tests/unit/test_qwen21_routes.py tests/unit/test_editor_service.py tests/unit/test_editor_worker.py -q --tb=short --basetemp=.tmp/pytest-d3-focused-final
& $py -m pytest -p no:cacheprovider tests/unit/test_evidence_hash_scopes.py -q --tb=short --basetemp=.tmp/pytest-d3-scopes
& $py -m ruff check src tests
& $py -m ruff format --check src tests
& $py -m mypy --no-incremental
& $py -m pytest -p no:cacheprovider -q --tb=short --basetemp=.tmp/pytest-d3-full
```

Focused skip reasons: one unavailable pinned FLUX tokenizer, four unavailable pinned Qwen processor cases, one unsupported Windows test symlink. These are optional live/local-asset checks, not synthetic successes. Earlier fixture debugging is recorded in the lessons entry; the final focused runs supersede those results. The first Qwen-specific parser probe of the real FLUX VAE header refused I64; the bounded standard-header probe then confirmed the counter, and the final new parser regression passed. No real weight payload or real model inference was read/run by those probes.

### Configuration audit

Profiles below mean the commented D3 blocks in `configs/flux2-klein-native-mask.example.yaml` and `configs/qwen-image-2-1.example.yaml` (both validated by `test_comment_examples_validate`). Source-of-truth schema is `config.py`; pinned artifact/API identities are also carried by `editor_safetensors.py` and the existing official manifests. Every required selection is explicit. Operational device, GPU topology, concurrency, deadlines, inference quality and lifecycle defaults are unchanged.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Optional safetensors selection | editor.local.safetensors_package | Supported managed family only; absence retains explicit existing GGUF binding | Both D3 blocks | test_configuration_rejects_unsupported_backend_and_streaming; test_local_configuration_nondefault_selection | configurable |
| Snapshot versus component layout | safetensors_package.layout | Literal and transformer-path cross-field check | Both | test_package_configuration_refuses_invalid; test_loader_consumes_selected_layout | configurable |
| Companion root | safetensors_package.snapshot_path | Project-relative models containment; immutable destination and unsafe-link refusal | Both | test_package_configuration_refuses_invalid; test_artifact_closure_failure; test_service_worker_wire_and_backend_loader | configurable |
| Selected transformer file | safetensors_package.transformer_path | Explicit null on snapshot, required inside component closure | Both | test_direct_diffusers_single_file; test_artifact_closure_failure; test_loader_consumes_selected_layout | configurable |
| Selected manifest path | safetensors_package.manifest_path | configs containment and existing strict ArtifactManifest schema | Both | test_package_configuration_refuses_invalid; test_layout_preflight_matrix | configurable |
| Selected canonical manifest digest | safetensors_package.manifest_sha256 | Lowercase SHA-256; exact manifest identity, marker and file bytes | Both | test_layout_preflight_matrix[digest]; test_companion_identity_positive_and_digest_change | configurable |
| Original key convention | safetensors_package.source_key_convention | Diffusers snapshots; Diffusers/BFL Klein; official Diffusers Qwen components (ComfyUI refused) | Both | test_layout_preflight_matrix[convention]; test_direct_diffusers_single_file; test_original_qwen_fused_gate_coverage | configurable |
| Model package identity | editor.local.model_package_id | Exact identity tuple and selected descriptor | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| Family | editor.local.model_family | Exact supported identity tuple | Both | test_local_configuration_nondefault_selection; test_layout_preflight_matrix | configurable |
| Variant | editor.local.model_variant | Klein 4B distilled/Qwen 2.1 only; official companion hashes bind architecture | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_immutable_companion_identity_refusal | configurable |
| Editing task | editor.local.model_task | Native mask/reference edit exact tuple | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| Outer layout declaration | editor.local.model_package_layout | Must equal selected package layout | Both | test_local_configuration_nondefault_selection; test_comment_examples_validate | configurable |
| Outer format declaration | editor.local.model_primary_format | Safetensors exact tuple, byte-level format proof | Both | test_local_configuration_nondefault_selection; test_layout_preflight_matrix[bytes]; test_snapshot_mislabelled_shard_extension | configurable |
| Compute profile | editor.local.model_quantization_profile | Explicit bfloat16 profile and existing dtype validator | Both | test_local_configuration_nondefault_selection; test_loader_consumes_selected_layout | configurable |
| Outer key convention | editor.local.model_source_key_convention | Must equal selected package convention | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_local_configuration_nondefault_selection | configurable |
| Implemented support declaration | editor.local.model_package_support_status | Implemented adapter only; descriptor remains not_live_qualified | Both existing declaration | test_layout_preflight_matrix; test_comment_examples_validate | configurable |
| artifact_repository | editor.local.artifact_repository | Explicit null on new layout; pinned official identity moves to manifest proof | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| artifact_revision | editor.local.artifact_revision | Explicit null on new layout; pinned official identity moves to manifest proof | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| artifact_manifest_path | editor.local.artifact_manifest_path | Explicit null on new layout; pinned official identity moves to manifest proof | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| model_snapshot_path | editor.local.model_snapshot_path | Explicit null on new layout; pinned official identity moves to manifest proof | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| transformer_artifact_repository | editor.local.transformer_artifact_repository | Explicit null; conflicting binding rejected | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_local_configuration_nondefault_selection | configurable |
| transformer_artifact_revision | editor.local.transformer_artifact_revision | Explicit null; conflicting binding rejected | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_local_configuration_nondefault_selection | configurable |
| transformer_artifact_manifest_path | editor.local.transformer_artifact_manifest_path | Explicit null; conflicting binding rejected | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_local_configuration_nondefault_selection | configurable |
| transformer_gguf_path | editor.local.transformer_gguf_path | Explicit null; conflicting binding rejected | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_local_configuration_nondefault_selection | configurable |
| text_encoder_artifact_repository | editor.local.text_encoder_artifact_repository | Explicit null; new path is inside selected closure | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| text_encoder_artifact_revision | editor.local.text_encoder_artifact_revision | Explicit null; new path is inside selected closure | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| text_encoder_artifact_manifest_path | editor.local.text_encoder_artifact_manifest_path | Explicit null; new path is inside selected closure | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| text_encoder_gguf_path | editor.local.text_encoder_gguf_path | Explicit null; new path is inside selected closure | Both | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| Qwen legacy text-encoder repository | editor.local.qwen_image.text_encoder_artifact_repository | Null only for new package; partial legacy binding refused | Qwen D3 blocks | test_local_configuration_nondefault_selection; test_comment_examples_validate | configurable |
| Qwen legacy text-encoder revision | editor.local.qwen_image.text_encoder_artifact_revision | Same all-null/exact-old cross-field gate | Qwen | test_local_configuration_nondefault_selection; test_comment_examples_validate | configurable |
| Qwen legacy text-encoder manifest | editor.local.qwen_image.text_encoder_artifact_manifest_path | Same gate; selected package owns file hashes | Qwen | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| Qwen legacy text-encoder directory | editor.local.qwen_image.text_encoder_directory | Null on new layout; projected selected root/text_encoder | Qwen | test_service_worker_wire_and_backend_loader | configurable |
| Qwen legacy VAE repository | editor.local.qwen_image.vae_artifact_repository | All-null/exact-old cross-field gate | Qwen | test_local_configuration_nondefault_selection; test_comment_examples_validate | configurable |
| Qwen legacy VAE revision | editor.local.qwen_image.vae_artifact_revision | Same gate | Qwen | test_local_configuration_nondefault_selection; test_comment_examples_validate | configurable |
| Qwen legacy VAE manifest | editor.local.qwen_image.vae_artifact_manifest_path | Same gate; selected package owns file hashes | Qwen | test_local_configuration_nondefault_selection; test_service_worker_wire_and_backend_loader | configurable |
| Qwen legacy VAE directory | editor.local.qwen_image.vae_directory | Null on new layout; projected selected root/vae | Qwen | test_service_worker_wire_and_backend_loader | configurable |
| weellm_prefetch | editor.local.weellm_prefetch | False on materialized loader, never ignored | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_service_worker_wire_and_backend_loader | configurable |
| weellm_cache_to_ram | editor.local.weellm_cache_to_ram | False on materialized loader, never ignored | Both | test_configuration_rejects_unsupported_backend_and_streaming; test_service_worker_wire_and_backend_loader | configurable |
| weellm_ram_budget_gb | editor.local.weellm_ram_budget_gb | Existing validated envelope; both limits checked before device placement | Existing profile values | test_independent_materialized_budgets_before_loader_or_device[ram/vram/nondefault_reserve]; test_integer_counter_buffer_and_parameter_dtype | configurable |
| weellm_vram_budget_gb | editor.local.weellm_vram_budget_gb | Existing validated envelope; both limits checked before device placement | Existing profile values | test_independent_materialized_budgets_before_loader_or_device[ram/vram/nondefault_reserve]; test_integer_counter_buffer_and_parameter_dtype | configurable |
| weellm_vram_reserve_gb | editor.local.weellm_vram_reserve_gb | Existing validated envelope; both limits checked before device placement | Existing profile values | test_independent_materialized_budgets_before_loader_or_device[ram/vram/nondefault_reserve]; test_integer_counter_buffer_and_parameter_dtype | configurable |
| Worker selection/path projection | safetensors_package_json in existing backend dataclasses | Typed JSON and agreement of every projected path, no new resource default | Both | test_service_worker_wire_and_backend_loader | protocol-bound |
| Provider/model/runtime label | Selected descriptor plus outer package identity | Separate from GGUF; local-only provider cannot be claimed by external project editor | Both comments | test_service_worker_wire_and_backend_loader; existing route/config contracts | protocol-bound |
| Official companion identities and model classes | Existing immutable metadata manifests and pinned Diffusers classes | Companion size/hash plus exact meta class closure | N011 and both comments | test_immutable_companion_identity_refusal; test_companion_identity_positive_and_digest_change; test_pinned_meta_component_classes | artifact-bound |
| Distilled Klein mode | Validated Klein 4B distilled identity | Explicit is_distilled=True passed by this exact adapter | Klein comments | test_loader_consumes_selected_layout | artifact-bound |
| Shard/key mapping and safetensors widths | Versioned loader/header protocol, explicit convention | Exact raw and mapped names/shapes; no duplicate targets; byte widths and scalar buffer role | N011 | test_sharded_component_binding; test_remapping_rejects_duplicate_targets; test_integer_counter_buffer_and_parameter_dtype | protocol-bound |
| Parser bounds, project containment and remote-code refusal | Existing metadata bounds; models/configs containment | Bounded JSON/header reads, exact offset coverage, no links/junctions or model code | N011/storage docs | test_package_configuration_refuses_invalid; test_artifact_closure_failure | safety-bound |
| Qualification/source hash scopes | Existing qualifier manifests | New transitive module included; historical bytes preserved | N011 | test_evidence_hash_scopes.py: 47 passed | safety-bound |

The literal scan over changed runtime ASTs records **443 new literal occurrences**, each classified with location/reason in `.tmp/review/runtime-literal-audit.json`. Schema/API/format names and error messages are protocol-bound; pinned classes, family/task identities, BF16 compute, the distilled flag and the BatchNorm buffer role are artifact-bound; metadata limits, root/remote-code rules and evidence closure are safety-bound. There are no added operational resource/concurrency/quality/time/lifecycle literals or material source defaults. Test fixtures, dummy all-zero manifest examples and test-owned shapes are test-only and never live artifact approval. No known unclassified runtime literal remains; independent review may return findings.

## Handoff

- **Current status:** BLOCKED for release; source candidate frozen for independent review. Focused/static gates passed, but the single full-suite gate failed on worktree prerequisites.
- **What was already done:** four offline layout/family adapters; typed configuration and validated examples; byte/header/manifest/meta remapping proof; service/worker selection; GGUF-focused regressions; real pinned meta-class checks; source hash-scope checks; documentation and literal audit. No live model/service or GPU work ran.
- **What the next agent must do:** PM inspect the frozen candidate and pre-existing D5 brief delta; obtain fresh same-family Sol and cross-family high-risk review under section 13; resolve the existing worktree/shared-venv test prerequisite without installing or duplicating the environment; review full-suite findings; integrate only accepted source work; inventory stale qualification and plan separately authorized real manifests, GPU/Images Edit/concurrency/quality evidence for each new identity.
- **What must not be repeated:** no downloads, installs, network, GPU/provider calls or secret access under decision 106; do not infer format/model from filenames, relabel/convert/substitute checkpoints, reopen the GGUF design, fabricate a reviewed manifest, duplicate the shared venv, rebind old reports, claim synthetic/meta evidence as live loading/quality, or commit/push/stash/merge this candidate. Do not rerun the full suite merely to hide its environment failures; preserve its single-run result.

### Final full-suite findings and freeze scope

The one full run had 5313 passed, 64 failed, 45 skipped, 14 errors and 3 warnings (584.57 s, exit 1). The complete output is `.tmp/d3-full-suite.txt`; the failed/error node IDs are also recorded in `.tmp/review/full-suite-findings.json`. The dominant direct trace is `ProjectPathError: Required project path does not exist` at the root `.venv` resolver. CLI doctor, operator registration, editor/SAM process and worker, acquisition and Windows launcher tests require a worktree-local environment or matching sys.prefix. The registration wrapper returns `correction_review_registration`; code inspection confirms it calls `_require_project_environment` before reading a decision. Fourteen Qwen prompt fixture errors report that the approved processor is unavailable or changed in the worktree; seven dependent copied-source control/mutation tests cannot establish their intended proofs. They are failures, not successful mutation kills. No full run of b677008 was performed, so this report does not claim a measured baseline comparison.

The focused D3 suites and source-scope suite passed; all 74 D3 synthetic/meta tests passed. No source changes were made after starting the full run. Only task/documentation recording followed it. Parent AGENTS.md is byte-identical to the worktree file, and worktree AGENTS.md/CLAUDE.md hashes match. `git diff --check` passed.

Candidate hashes cover exact current working-tree bytes of every tracked delta and nonignored new repository file against b677008, including the pre-existing untouched D5 brief modification. Ignored temporary test/API/literal/full-suite logs and the self-referential manifest itself are excluded from that repository-file inventory. The manifest is not a release authorization or a Git commit. Branch remains `codex/d3-loaders-20261001`; HEAD remains `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge occurred. All tool-started command sessions completed; no development model server or compute worker was started for D3.
## Attempt 2 completion report

**Current status:** REVIEWING — CPU/source repair candidate, awaiting fresh independent review. Release remains blocked by qualification and environment gates.

**Work completed, per finding:**

1. **P1 tied embeddings:** `editor_safetensors.py` derives canonical serialized text keys from validated companion `tie_word_embeddings` and pinned Transformers `all_tied_weights_keys`, checks actual parameter identity on meta, requires canonical tensors, accepts alias-present or canonical-only serialization, checks alias shape/dtype and counts tied storage once. Twelve real tiny pinned Qwen3 cases cover both FLUX layouts, both forms, missing canonical, undeclared tie and bad alias shape/dtype; `_expected_shapes` is not mocked in these cases.
2. **P2 VRAM:** independent RAM, insufficient VRAM and non-default reserve tests use validated production schema values and a labelled 5 GiB footprint double, and refuse before loader imports/device transfer; audit rows now name the correct cases.
3. **P2 guard mutants:** tracked tests cover symlink/junction resolution doubles, foreign repository/revision with refreshed test manifests, companion identity through real `_expected_shapes`, and each offline flag missing or set to zero. All 15 Opus and five Sol mutants are killed with copied import-origin assertions. An existing reviewer-created real Windows junction probe also passes; no junction was created or removed by this attempt.
4. **P2 stale evidence:** the scope and concrete report inventory below identifies FLUX/Qwen base/service/HTTP, served micro-batch/capacity-one and SDXL service impacts. Currently qualified GGUF routes will refuse to start until P4 requalification. No report, digest binding or authorization was rebound.
5. **P2 Qwen provenance:** Qwen ComfyUI selection is not advertised and is refused in configuration and preflight. Only official pinned Diffusers-convention Qwen single-file selection remains implemented. The ComfyUI converter remains a tested mapping primitive, not an advertised loader route; community files cannot be labelled official.
6. **P2 qualification path:** the new identities load in workers but cannot become served routes until qualification code supports them. The managed listener and normal/concurrency service factories return `qualification_required` before credential/resource/model loading. Four family/layout cases test all three entry points. P4 must implement identity-specific qualification, then produce fresh evidence.
7. **P3:** restored both GGUF-only capability gates; Qwen discards unused `lm_head`/logits before device transfer while admission conservatively counts its initial weight; FP8/F64/I32 receive precise unsupported-dtype results. Retained private `*_gguf_path` names are documented compatibility projections, with existing strict worker path agreement; no public schema rename or alias was needed. Heavy imports remain lazy, but direct registry preflight still incurs unmeasured parent RSS/startup and repeated worker hashes. Served startup refuses before that path today; P4 must measure/restructure the cost before enablement.

Changed files include the loader/tests, `config.py`, `editor_service.py`, `managed_service_server.py`, the Qwen commented profile, N011/index, editor/storage/README docs and task/state/implementation/lesson records. Attempt 1's other candidate files remain in the inventory; D5's pre-existing change remains untouched. No dependency, model, historical evidence or credential changes occurred.

**Commands and results:** all Python commands first sourced `.tmp/d3-a2-env.ps1`, using the canonical read-only `.venv`, worktree `src`, user-site/bytecode disabling, worktree TMP/TEMP/TMPDIR/mypy/Ruff/HF/Torch paths and all three offline flags. `sol61-origin.py` confirmed application/interpreter origins and pinned versions. Evidence is unit/mock_contract/source inspection, never live inference.

| Actual command | Result |
|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_editor_safetensors.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_managed_service_server.py -q --tb=short --basetemp=.tmp/pytest-d3-a2-final-scopes-01` | 165 passed, 104.72 s; includes 111 D3, 47 evidence-scope and 7 managed-server tests |
| `& $py -m pytest -p no:cacheprovider @files -q --tb=short --basetemp=.tmp/pytest-d3-a2-regression-final` | 569 passed, 10 skipped, 6 failed, 40.53 s; exact 18-file list in `.tmp/d3-a2-regression-files.txt` |
| `& $py -m pytest -p no:cacheprovider tests/unit/test_config.py tests/unit/test_config_r1_edges.py tests/unit/test_config_preservation.py tests/unit/test_editor_route_profiles.py tests/unit/test_wp12_service_profiles.py tests/unit/test_wp12_a2_profiles.py tests/unit/test_noncomposable_profiles.py -q --tb=short --basetemp=.tmp/pytest-d3-a2-profiles-01` | 394 passed, 11 skipped, 28.94 s; skips are profiles without editor sections |
| `& $py -m pytest -p no:cacheprovider tests/unit/test_editor_safetensors.py -q --tb=short --basetemp=.tmp/pytest-d3-a2-budget-final` | 111 passed, 20.83 s; final schema-valid budget cases; refreshed Opus control/budget and Sol VRAM mutants retain 4/2 killing failures |
| `& $py -m ruff check src tests`; `& $py -m ruff format --check src tests` | Passed; 361 files formatted |
| `& $py -m mypy --platform win32 --no-incremental src` | Passed, 151 source files |
| `& $py .tmp/review/opus-mutants-a2.py` | Copy of reviewer `opus-mutants.py` with only output directory changed: control 112 passed; 15/15 killed. Final control with validated budget cases: 112 passed, 18.74 s |
| `& $py .tmp/review/sol61-mutants-a2.py`; `& $py .tmp/review/sol61-budget-mutant-a2.py`; `& $py .tmp/review/sol61-a2-run.py` | Reviewer mutation definitions, new output directories: 5/5 killed; refreshed missing/shape mutants admit invalid fixtures, while original refuses with exact codes |
| `sol61-api-probe.py`, `sol61-tied-probe-a2.py`, `sol61-junction-probe.py`, `opus-scope-probe.py`, `d3-a2-inventory.py` | Passed inspection/probes; tied probe checks approved config digest and uses updated canonical contract. Scope probe itself passes; a separate combined shell search for an absent task filename returned exit 1, not a probe failure |

The six regression failures are the same nodes and failure mode recorded by Opus: the FLUX Windows launcher, four Qwen acquisition child-environment/lifecycle tests, and Qwen capacity-one CLI selection require the absent worktree `.venv` (`ProjectPathError`). No environment duplication, source workaround, skip or weakened assertion was introduced. Ten skips cover missing local tokenizer/processor/diagnostic artifacts, Windows symlink privilege and Linux-only checks. This is a known remaining validation limit, not an all-green regression claim. Initial development runs exposed fixture dataclass misuse, swallowed dtype refusal and mypy narrowing; each was corrected before the final gates.

**Mutant table:** failed counts are killing tracked assertions; origin tests passed. Sol's refreshed-manifest missing/shape probes additionally establish semantic admission differences.

| Reviewer mutant | Result |
|---|---|
| Opus: suffix trusts invalid bytes | Killed, 6 failures |
| Opus: extension check removed | Killed, 3 |
| Opus: required-key guard removed | Killed, 6 |
| Opus: unknown key accepted | Killed, 4 |
| Opus: shape guard removed | Killed, 4 |
| Opus: outside models accepted | Killed, 1 |
| Opus: symlink/junction guard removed | Killed, 1 (labelled junction double) |
| Opus: unselected weights accepted | Killed, 1 |
| Opus: integer dtype-role guard removed | Killed, 1 |
| Opus: official repository/revision guard removed | Killed, 4 |
| Opus: companion-identity call removed | Killed, 1 |
| Opus: offline guard removed | Killed, 6 |
| Opus: original convention guard removed | Killed, 1 |
| Opus: duplicate remap accepted | Killed, 1 |
| Opus: materialized budget guard removed | Killed, 4 |
| Sol: suffix trusts invalid bytes | Killed, 4 |
| Sol: required-key guard removed | Killed, 4; refreshed invalid fixture accepted |
| Sol: shape guard removed | Killed, 4; refreshed invalid fixture accepted |
| Sol: containment removed | Killed, 1 |
| Sol: VRAM/reserve ignored | Killed, 2; RAM control still passes |

### Configuration audit — Attempt 2 additions and corrections

The carried-forward row-by-row selection audit above remains applicable, with Qwen convention and budget evidence corrected. Schema source is `config.py`; profiles are the Klein/Qwen commented D3 overrides. No topology, device, concurrency, inference-quality, timeout, directory or lifecycle default changed. The literal inventory has 467 classified occurrences against b677008 in `.tmp/review/runtime-literal-audit-a2.json`; no unclassified operational literal or hidden material default was found in self-review.

| Value/behavior | Configuration/source path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| Declared text tie | Selected snapshot `text_encoder/config.json:tie_word_embeddings` | Approved companion hash, expanded pinned tie declaration and actual parameter identity | Official Klein companion; N011 | `test_real_pinned_tied_serialization[undeclared_tie]` | artifact-bound |
| Optional alias serialization and unique footprint | Same metadata plus pinned `all_tied_weights_keys` | Canonical required; a stored alias must equal the canonical shape, dtype and payload bytes (Attempt 3: otherwise `tied_alias_value_mismatch`); an equal alias shares storage and is counted once (Attempt 4: unless it contains NaN, then `tied_alias_nan_payload`) | N011 | `test_real_pinned_tied_serialization` (16 cases), `test_tied_alias_budget_boundary`, `test_tied_payload_comparison_reads_every_byte` | artifact-bound |
| RAM admission | `editor.local.weellm_ram_budget_gb` | Existing validated envelope; minimum materialized footprint | Existing Klein/Qwen values | `test_independent_materialized_budgets_before_loader_or_device[ram]` | configurable |
| VRAM admission | `editor.local.weellm_vram_budget_gb` | Independent usable VRAM comparison | Same | Same test `[vram]` | configurable |
| Non-default reserve | `editor.local.weellm_vram_reserve_gb` | Reserve deducted independently of host RAM | Same | Same test `[nondefault_reserve]` | configurable |
| Qwen component convention | `safetensors_package.source_key_convention` and outer model convention | Official Diffusers only; ComfyUI refused | Qwen D3 blocks updated to diffusers | `test_qwen_community_convention_is_not_advertised`; `test_foreign_manifest_provenance`; examples validate | configurable |
| Official repository/revision | Selected manifest plus pinned family constants | Exact source/revision equality with refreshed outer digest | Both D3 blocks | `test_foreign_manifest_provenance`, four cases | artifact-bound |
| Companion identity before meta derivation | Existing approved metadata manifest | Size/hash before construction | N011 | `test_expected_shapes_checks_companion_identity` | artifact-bound |
| Link/junction containment | Selected snapshot path | Refuse before descent; ProjectPaths containment retained | Storage docs | `test_unsafe_link_resolution_double`; real existing junction probe | safety-bound |
| Offline flags | Worker environment `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `DIFFUSERS_OFFLINE` | All must equal 1, before preflight/import | `.tmp/d3-a2-env.ps1`; setup docs | `test_offline_guard_before_preflight_or_import`, six cases | safety-bound |
| Served identity qualification | Selected package identity and existing qualification evidence | Listener and both factories refuse qualification_required pending P4 | Editors/N011 | `test_served_layout_requires_qualification_tooling`, four family/layout cases | safety-bound |
| GGUF capability gates | Existing provider/capability evidence identity | Both gates restored to pre-D3 GGUF-only checks | Existing GGUF profiles | Existing editor-service/route regressions | safety-bound |
| Qwen unused output head | Exact Qwen reference-edit architecture | Discard before transfer; conservative initial weight admission | Editors/N011 | `test_loader_consumes_selected_layout`, Qwen snapshot/components | artifact-bound |
| Unsupported stored dtype | Header dtype plus BF16 compute profile | Precise unsupported FP8/F64/I32 refusal | Editors/N011 | `test_unsupported_dtype_precise_refusal`, four cases | protocol-bound |
| Retained private path names | Backend `*_gguf_path` plus `safetensors_package_json` | Equality with explicit package projections; public legacy fields null | Editors; both D3 blocks | `test_service_worker_wire_and_backend_loader` | protocol-bound |

**not_run:** full suite (explicitly excluded); loading absent real layouts; official Klein text-encoder index read (absent); model inference, GPU, providers/cloud, downloads/installs, physical multi-GPU, live concurrency/lifecycle/fit/peak memory, startup/RSS/throughput measurements, image quality, Linux/CI, P4 requalification and live registry/authorization revalidation. Synthetic real-class CPU serialization is test fixture work, not live model loading.

**What was already done:** per-finding repairs, corrected configuration audit, pinned-source/header-only inspection, CPU/static/mutation gates, N011/docs/state updates and concrete stale inventory. Manifest is refrozen with SHA-256 for every candidate file; 27 entries, including unchanged pre-existing D5 and the newly changed managed listener. Branch `codex/d3-loaders-20261001`, HEAD/base `b677008c940ce79e317f805a6d6a028e09b1c552`. No commit, push, stash or merge; no development server or compute worker was started. All command sessions completed.

**What the next agent must do:** obtain fresh same-family Sol and cross-family Opus high-risk review of the new manifest; resolve the six canonical-environment test contracts; extend qualification tooling for new identities; then perform separately authorized P4 requalification of all affected GGUF/SDXL/served evidence and dependent approvals before enabling routes. Review the unmeasured parent import/hash startup cost. This handoff does not authorize runtime calls.

**What must not be repeated:** no downloads under decision 106; no real credential inspection, model/provider/GPU calls, full-suite repeat, shared-environment duplication, checkpoint conversion/substitution, community provenance relabelling, alias-only canonical substitution, historical evidence rebinding, or Git delivery under this assignment. Do not claim CPU serialization, header proof or mutation kills as live loading, served qualification or visual acceptance.
### Stale hash scopes and operational consequence

Current source-scope membership was inspected and the 47 exact import-closure/evidence-scope tests passed. These are source/configuration staleness conclusions, not live validation of the ignored reports. No evidence bytes or bindings were modified.

| Hash scope | Affected qualification/routes |
|---|---|
| `flux2_smoke._implementation_sha256` | FLUX base dev/reference reports; includes changed `flux2_editor.py`, `flux2_smoke.py`, new `editor_safetensors.py` |
| `flux2_service_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` | FLUX service dev/reference; loader/service/source-scope changes |
| `flux2_private_http.IMPLEMENTATION_FILES` | FLUX HTTP dev/reference/native-mask/C06; transitive CLI/service scope includes changed config/loader/managed listener |
| `qwen21_qualification.BASE_IMPLEMENTATION_FILES` | Qwen base 1536x1024, 2048/capacity-one and reference; loader/base qualifier changes |
| `qwen21_qualification.SERVICE_IMPLEMENTATION_FILES` | Qwen service 1536x1024/reference; service/loader changes |
| `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` | Qwen HTTP dev/reference; transitive scope including changed managed listener |
| `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES`; `images_edit_qualification.IMPLEMENTATION_FILES` / `MICRO_BATCH_IMPLEMENTATION_FILES` | Served SDXL, FLUX dev/reference, Qwen dev reports and capability JSON companions |
| `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES`; `images_edit_capacity_one_qualification.IMPLEMENTATION_FILES` | Qwen 2048 capacity-one served report/capability; base-only listener prerequisite also stale |
| `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` / `_service_implementation_sha256` | SDXL service evidence becomes stale through changed `editor_service.py`; SDXL base `_implementation_sha256` is unchanged and is not independently declared stale |
| `reviewed_authorizations.runtime_config_sha256` | `settings.model_dump(mode="json")` includes the new `safetensors_package` field, even when null; previous whole-settings approvals cannot be reused under the new serialized configuration |

The currently qualified GGUF FLUX and Qwen routes will refuse startup until P4 requalification; affected SDXL service and every dependent served capability also refuse their current bindings. Extending support for new safetensors identities in P4 is necessary before those workers can be offered as a served route. This attempt neither creates a new qualification path nor rebinds old evidence.

Concrete dependent authorization/evaluation records from the existing project documentation are `auth-r2-tags-mug-reauth-20260928-e`, its review record `runs/wp10-reauth/tags-mug-20260928-reauth-e/packet/PM_REVIEW.md`, the subsequent `r2-tags-mug-reauth-20260928-f` job review/authorization context, and `runs/wp13-vlm-requalification/evidence-manifest.json`. The `-e` authorization was already consumed; the `-f` candidate run already failed. They must not be revived regardless of D3. Every previous registry authorization whose whole-settings hash uses the pre-D3 schema is configuration-stale, and every approval depending on the listed route evidence requires fresh resolution/review after P4. Exact live registry enumeration and revalidation are `not_run`: the ignored authoritative registry/evaluation artifacts are not supplied in this worktree. No current usable authorization or exact uninspected `-f` authorization ID is invented. PM must inventory that live registry before integration/release.

Historical B2f predecessor reports under `runs/r2-wp12b2f/g1-sol3-20260927-2359/` (`flux-http-c06`, `flux-http-dev`, `flux-http-native-mask`, `flux-http-reference`, `flux-images-edit-dev`, `qwen-http-dev`, `qwen-images-edit-dev`, `sdxl-images-edit`) and `runs/r2-wp12b2f/g1-astra1-20260928-020149/` (`flux-images-edit-reference`, `qwen-2048-images-edit`) remain stale; each directory contains the respective `flux2-http-qualification.json`, `qwen21-http-qualification.json` or `images-edit-qualification.json` and capability companion previously inventoried in the D76 task. D3 also stales the three previously narrower-current Qwen base/service reports listed in the concrete table. Historical bytes remain evidence of their original runs only.
### Concrete stale report inventory

Derived from tracked profiles, not a live revalidation of ignored report/registry bytes. Every Images Edit capability below also depends on its sibling `images-edit-qualification.json`. Historical B2f HTTP/served predecessor reports remain stale; no predecessor is rebound.

| Bound report or capability | Binding profiles |
|---|---|
| `runs/linux-h200-sdxl-requal/service-concurrency/sdxl-editor-service-concurrency.json` | `configs/linux-h200.yaml.editor.local.service.concurrency_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json` | `configs/r1-c06-three-route-evaluation.example.yaml.editor.services.flux2-klein.http_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/flux-http-dev/flux2-http-qualification.json` | `configs/dev.yaml.editor.services.flux2-klein.http_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json` | `configs/flux2-klein-native-mask.example.yaml.editor.services.flux2-klein.http_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json` | `configs/r1-private-flux-evaluation.example.yaml.editor.services.flux2-klein.http_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-capability.json` | `configs/dev.yaml.editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json` | `configs/r1-private-flux-evaluation.example.yaml.editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-capability.json` | `configs/dev.yaml.editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/qwen-http-dev/qwen21-http-qualification.json` | `configs/dev.yaml.editor.services.qwen-image.http_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-capability.json` | `configs/dev.yaml.editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` |
| `runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-capability.json` | `configs/dev.yaml.editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` |
| `runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json` | `configs/r1-white-mug-e2e.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/r1-private-flux-evaluation.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/r1-private-flux-evaluation.example.yaml.editor.local_services.sdxl.service.concurrency_evidence_path`; `configs/r1-gemini-planner-e2e.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/r1-c06-three-route-evaluation.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/r1-c06-three-route-evaluation.example.yaml.editor.local_services.sdxl.service.concurrency_evidence_path`; `configs/dev.yaml.editor.local.service.concurrency_evidence_path`; `configs/dev.yaml.editor.local_services.sdxl.service.concurrency_evidence_path` |
| `runs/r2-wp12b2/flux-base-dev/flux2-qualification.json` | `configs/r1-c06-three-route-evaluation.example.yaml.editor.local_services.flux2-klein.service.capability_evidence_path`; `configs/flux2-klein-native-mask.example.yaml.editor.local.service.capability_evidence_path`; `configs/flux2-klein-native-mask.example.yaml.editor.local_services.flux2-klein.service.capability_evidence_path`; `configs/dev.yaml.editor.local_services.flux2-klein.service.capability_evidence_path` |
| `runs/r2-wp12b2/flux-base-reference/flux2-qualification.json` | `configs/r1-private-flux-evaluation.example.yaml.editor.local_services.flux2-klein.service.capability_evidence_path` |
| `runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json` | `configs/r1-c06-three-route-evaluation.example.yaml.editor.local_services.flux2-klein.service.concurrency_evidence_path`; `configs/flux2-klein-native-mask.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/flux2-klein-native-mask.example.yaml.editor.local_services.flux2-klein.service.concurrency_evidence_path`; `configs/dev.yaml.editor.local_services.flux2-klein.service.concurrency_evidence_path` |
| `runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json` | `configs/r1-private-flux-evaluation.example.yaml.editor.local_services.flux2-klein.service.concurrency_evidence_path` |
| `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json` | `configs/dev.yaml.editor.local_services.qwen-image.service.capability_evidence_path` |
| `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json` | `configs/dev.yaml.editor.local_services.qwen-image-2048.service.capability_evidence_path` |
| `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` | `configs/dev.yaml.editor.local_services.qwen-image.service.concurrency_evidence_path` |
| `runs/r2-wp4-qwen-base-reference-v2/qwen21-qualification.json` | `configs/qwen-image-2-1.example.yaml.editor.local.service.capability_evidence_path`; `configs/qwen-image-2-1.example.yaml.editor.local_services.qwen-image.service.capability_evidence_path` |
| `runs/r2-wp4-qwen-http-reference-v3/qwen21-http-qualification.json` | `configs/qwen-image-2-1.example.yaml.editor.services.qwen-image.http_evidence_path` |
| `runs/r2-wp4-qwen-service-reference-v2/qwen21-service-concurrency.json` | `configs/qwen-image-2-1.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/qwen-image-2-1.example.yaml.editor.local_services.qwen-image.service.concurrency_evidence_path` |
| `runs/r2-wp4-sdxl-service/sdxl-editor-service-concurrency.json` | `configs/services/editor-sdxl.example.yaml.editor.local.service.concurrency_evidence_path`; `configs/services/editor-sdxl.example.yaml.editor.local_services.sdxl.service.concurrency_evidence_path` |

**Current status:** REVIEWING. Attempt 2 repairs are implemented; release awaits fresh independent review and P4 qualification. The completion report contains the full configuration audit, commands and concrete stale-evidence inventory.

Changes per finding:

- **P1:** validated tie metadata and pinned library declarations now determine canonical serialized keys. Both FLUX layouts accept either alias form, require the canonical tensor, check alias shape/dtype and count shared storage once. Twelve real tiny pinned serialization cases pass.
- **P2 VRAM:** independent RAM/VRAM/reserve tests use schema-valid budgets and a labelled footprint double; refusal precedes loader/device transfer.
- **P2 mutants:** all four previously surviving guards now have tracked killing tests. All 15 Opus and five Sol mutants are killed; refreshed-manifest Sol probes demonstrate semantic admission differences.
- **P2 staleness:** inventoried FLUX/Qwen base/service/HTTP, served micro-batch/capacity-one and SDXL service scopes, 23 concrete profile bindings and dependent authorization limits. Currently qualified GGUF routes refuse startup until P4 requalification. No evidence was rebound.
- **P2 provenance:** Qwen ComfyUI selection is refused; only official pinned Diffusers-convention Qwen components are advertised.
- **P2 qualification:** new identities load only in workers. Listener and normal/concurrency factories return `qualification_required` until qualification tooling supports them.
- **P3:** restored GGUF-only gates, discarded Qwen logits before transfer, added precise unsupported-dtype refusal, documented retained private path names and unmeasured parent import/hash cost.

All commands used the prescribed offline worktree environment and canonical read-only interpreter; import origins were asserted.

| Commands | Results |
|---|---|
| `pytest -p no:cacheprovider` on D3/evidence-scope/managed-server files, `--basetemp=.tmp/pytest-d3-a2-final-scopes-01` | 165 passed |
| Final D3 rerun, `--basetemp=.tmp/pytest-d3-a2-budget-final` | 111 passed, including schema-valid budget cases |
| Requested 18-file selection, `--basetemp=.tmp/pytest-d3-a2-regression-final` | 569 passed, 10 skipped, 6 known missing-worktree-`.venv` failures |
| Configuration/profile selection, `--basetemp=.tmp/pytest-d3-a2-profiles-01` | 394 passed, 11 skipped |
| `python -m ruff check src tests`; `python -m ruff format --check src tests` | Passed, 361 files |
| `python -m mypy --platform win32 --no-incremental src` | Passed, 151 source files |
| Reviewer mutation scripts/probes with new output directories | 20/20 mutants killed; final copied control 112 passed |

The six regression failures match Opus's recorded nodes and `ProjectPathError` prerequisite failures. No environment workaround or weakened assertion was introduced. Exact expanded commands, filenames, skip reasons and logs are recorded in the report.

| Mutant | Killing failures |
|---|---:|
| Opus: suffix trusts invalid bytes | 6 |
| Opus: extension check removed | 3 |
| Opus: required-key check removed | 6 |
| Opus: unknown key accepted | 4 |
| Opus: shape check removed | 4 |
| Opus: outside path accepted | 1 |
| Opus: link/junction check removed | 1 |
| Opus: unselected weights accepted | 1 |
| Opus: dtype-role check removed | 1 |
| Opus: official repository/revision check removed | 4 |
| Opus: companion-identity call removed | 1 |
| Opus: offline guard removed | 6 |
| Opus: original convention check removed | 1 |
| Opus: duplicate remap accepted | 1 |
| Opus: budget check removed | 4 |
| Sol: suffix trusts invalid bytes | 4 |
| Sol: required-key check removed | 4 |
| Sol: shape check removed | 4 |
| Sol: containment removed | 1 |
| Sol: VRAM/reserve ignored | 2 |

**Configuration audit:** the full carried-forward selection audit and exact test names are in the completion report. The following summarizes every Attempt 2 audit row. Both profiles means the Klein/Qwen commented D3 examples; no operational defaults changed.

| Value/behavior | Configuration/source | Validation | Profile/document | Override/failure evidence | Class |
|---|---|---|---|---|---|
| Text tie | Companion `tie_word_embeddings` | Approved hash, pinned declaration, parameter identity | Klein/N011 | Declared/undeclared real-class cases | artifact-bound |
| Alias/unique storage | Pinned tied-key map | Canonical required, alias shape/dtype and stored payload bytes equal (Attempt 3) | N011 | Both layouts/forms; missing/bad/unequal aliases; budget boundary | artifact-bound |
| RAM | `weellm_ram_budget_gb` | Independent footprint admission | Both | Valid 4 GiB refusal | configurable |
| VRAM | `weellm_vram_budget_gb` | Independent usable VRAM | Both | Valid 5 GiB total refusal | configurable |
| Reserve | `weellm_vram_reserve_gb` | Deduct configured reserve | Both | Non-default 2 GiB refusal | configurable |
| Qwen convention | Package/outer convention | Official Diffusers only | Qwen | ComfyUI refusal; example validation | configurable |
| Source/revision | Package manifest/pinned constants | Exact equality | Both | Four refreshed-manifest refusals | artifact-bound |
| Companion identity | Approved metadata manifest | Size/hash before meta construction | N011 | Real expected-shape entry refusal | artifact-bound |
| Links/junctions | Snapshot path | Refuse before traversal | Storage docs | Labelled doubles; existing real junction probe | safety-bound |
| Offline flags | Three offline environment flags | Each equals 1 before preflight | Environment/N011 | Six unset/zero refusals | safety-bound |
| Served qualification | Selected identity/evidence | Listener and both factories refuse | Editors/N011 | Four family/layout cases at all three entries | safety-bound |
| GGUF capability gates | Existing provider/capability identity | Original checks restored | GGUF profiles | Service/route regressions | safety-bound |
| Qwen logits | Exact Qwen architecture | Discard before transfer | Editors/N011 | Both mocked loader layouts | artifact-bound |
| Unsupported dtype | Header dtype/BF16 profile | Precise refusal | Editors/N011 | FP8/F64/I32 cases | protocol-bound |
| Private path names | Package JSON/projected backend paths | Strict path agreement | Both/editors | Worker wire/layout tests | protocol-bound |

**not_run:** full suite; absent real-layout loading; absent official Klein text-encoder index; inference, GPU/provider/cloud calls, downloads/installs, live fit/concurrency/lifecycle/performance/quality, Linux/CI, P4 qualification and live registry enumeration. Parent RSS/startup and repeated hashing remain unmeasured.

**What was already done:** repairs, CPU/static/mutation validation, documentation/audit/stale inventory and refrozen SHA-256 manifest for 27 files. Branch `codex/d3-loaders-20261001`, HEAD `b677008c940ce79e317f805a6d6a028e09b1c552`; pre-existing D5 bytes preserved. No commit, push, stash or merge. All started command sessions completed; no development server or compute worker was started.

**What the next agent must do:** fresh same-family Sol and cross-family Opus reviews; canonical-environment verification; P4 qualification tooling and fresh evidence/approval work before enabling routes.

**What must not be repeated:** downloads under decision 106, credential inspection, unauthorized runtime calls, full-suite repeats, environment duplication, checkpoint/provenance substitution, historical evidence rebinding or Git delivery. CPU serialization and mutation evidence do not establish live or visual acceptance.

## Attempt 3 completion report

Claude Sonnet 5.5 (`claude-sonnet-5-5`, agent `sonnet-implementer-high`, effort high), tier 2 attempt 3 on `codex/d3-loaders-20261001`, base `b677008c940ce79e317f805a6d6a028e09b1c552`. Scope: the Sol re-review P1 and the residual P3 items of both Attempt 2 re-reviews. Attempt 2's 27 frozen hashes were verified before editing (27/27). Evidence below is unit/mock_contract on CPU with synthetic fixtures; live loading, GPU, provider calls and served qualification are `not_run`.

**Current status:** REVIEWING. Attempt 3 source/test/doc candidate, awaiting fresh independent review. Release stays blocked by P4 qualification, stale-evidence requalification and the six canonical-environment test failures.

### Configuration impact (Attempt 3)

No new user-controlled setting. The stored-alias comparison, the pinned-weight verification and the route-factory guard are loader/protocol safeguards. Existing settings consulted: `editor.local.weellm_ram_budget_gb`, `weellm_vram_budget_gb`, `weellm_vram_reserve_gb` (budget boundary tests only) and `editor.local.safetensors_package`. No profile or example changes.

### Work completed, per finding

1. **Sol P1 / Opus P3-1, alias with different values.** `editor_safetensors.py` adds `_tensor_extent` (locates a tensor payload in a single file or any shard from its already-validated header) and `_tied_payloads_equal` (streams both payloads in `_IO_CHUNK_BYTES` blocks). Preflight refuses a stored alias whose bytes differ from the canonical tensor with the new `PreflightCode.TIED_ALIAS_VALUE_MISMATCH` (`tied_alias_value_mismatch`); weights are never replaced. Equal bytes keep the alias out of the footprint (shared storage, counted once); an absent alias is unchanged. Reason: installed Transformers 5.17.0 `modeling_utils.py:2547-2573` untie unequal weights and keep two storages. Residual: a NaN-bearing identical payload is admitted although `torch.equal` would untie it; documented in N011.
2. **Opus P3-2, identity check without a killing test.** Tracked tests with labelled doubles: a tied meta Qwen3 whose `lm_head.weight` is replaced by a distinct parameter after construction, and two forged `all_tied_weights_keys` declarations (distinct parameters; absent canonical). Removing the identity check is now killed (2 failures).
3. **Opus P3-3, official FLUX VAE hash.** `_verify_companion_identity` no longer skips `.safetensors` manifest entries; every file of the approved companion manifest (including the pinned `vae/diffusion_pytorch_model.safetensors`) is size/hash-verified with a streaming digest, and a missing one is `missing_companion`. The Qwen metadata manifest pins no weight file; the separate Qwen F32 VAE manifest is not applied here (P4 item).
4. **Sol P3, factory guard coverage.** `editor_service._require_route_layout_qualification(resolved, route_id)` checks both `editor.local` and `editor.local_for_route(route_id)` and is called first in `flux_service_from_settings`, `qwen21_service_from_settings` and `qwen21_capacity_one_service_from_settings`. Evidence readers and checks are unchanged. Direct-entry tests: 3 factories x 2 layouts x 3 modes (both, default local only, named route only) with a labelled evidence-reader sentinel.
5. **Opus P3-4 / Sol P3, literals and ordering.** Named constants `_BYTES_PER_GIB` (protocol-bound unit conversion), `_IO_CHUNK_BYTES` (safety-bound); comments classify `local_files_only=True` as safety-bound and `is_distilled=True` as artifact-bound; tests now assert both kwargs and that the Qwen head is replaced before `pipeline.to(...)` (labelled `move` double records the head at transfer). `.tmp/a3/runtime-literal-audit-a3.json` (copied to `.tmp/review/runtime-literal-audit-a3.json`) replaces the value-keyed A2 audit: 499 new constant occurrences against base, classified from their source line (441 protocol-bound, 37 artifact-bound, 21 safety-bound, 0 unclassified or defect), with the four flagged occurrences verified.

Files changed in this attempt: `editor_safetensors.py`, `editor_model_packages.py` (one new enum member), `editor_service.py`, `private_flux_evaluation.py`, `qwen21_capacity_one.py`, `qwen21_qualification.py`, `tests/unit/test_editor_safetensors.py`, `docs/editors.md`, `docs/model-storage.md`, N011, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, this brief, STATUS and PROJECT_CONTEXT. The reverted GGUF-only gates and both GGUF loaders remain structurally identical to base (`.tmp/a3/gguf-gates-check.py`).

### Commands and results

Environment: `.tmp/a3/env.ps1` (worktree `src`, canonical read-only `.venv`, user-site and bytecode disabled, TMP/TEMP/TMPDIR/MYPY/RUFF caches under the worktree `.tmp`, three offline flags). Import origin asserted: `image_correction` from the worktree `src`, `sys.prefix` the canonical `.venv`.

| Command | Result (label) |
|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_editor_safetensors.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_managed_service_server.py tests/unit/test_private_flux_evaluation.py tests/unit/test_flux_reference_listener.py -q --tb=short --basetemp=.tmp/a3-final-scopes` | 241 passed, 72.78 s (unit/mock_contract): 144 D3, 47 evidence-scope, 7 managed-server, 43 private-FLUX/reference-listener |
| `& $py -m pytest -p no:cacheprovider @files -q --tb=line --basetemp=.tmp/a3-final-regression` with `$files=Get-Content .tmp/d3-a2-regression-files.txt` (the 18 files) | 602 passed, 10 skipped, 6 failed, 43.22 s; the 6 are the known missing-worktree-`.venv` failures (FLUX Windows launcher, four Qwen acquisition child tests, Qwen capacity-one CLI), no workaround |
| `ruff check` / `ruff format --check` on the 15 changed Python sources and `src tests` | passed; 361 files formatted |
| `& $py -m mypy --platform win32 --no-incremental src` | passed, 151 source files |
| `& $py .tmp/a3/a3-mutants.py` | control 145 passed (D3 plus origin test); 39/39 mutants killed (20 earlier reviewer, 19 new) |
| reviewers' probes, once each: `sol61-rereview-tie-tests.py`, `opus_rr_tie_value_probe.py`, `sol61-rereview-factory-probe.py` | now refused as intended: the two Sol P1 reproductions and the Opus value probe raise `tied_alias_value_mismatch` where they previously admitted; the factory probe raises `qualification_required` before the evidence reader |
| `.tmp/a3/scope-probe.py`, `.tmp/a3/gguf-gates-check.py`, `.tmp/a3/literal-audit-a3.py`, `git diff --check` on changed paths | passed |

### Mutant table (copied-source runs with import-origin test; killing failures)

| Mutant | Result |
|---|---|
| 15 Opus mutants and 5 Sol mutants, definitions verbatim from `opus-rr-mutants.py` | all 20 killed (6,3,6,4,4,1,1,1,1,4,1,6,1,1,6 and 6,6,4,1,2) |
| A3: alias payload equality removed | killed, 6 |
| A3: comparison reads only the first chunk | killed, 2 |
| A3: comparison ignores tensor offsets | killed, 8 |
| A3: comparison ignores tensor length (prefix alias) | killed, 2 |
| A3: alias in another shard not located | killed, 1 |
| A3: equal alias still counted twice | killed, 4 |
| A3: parameter-identity check removed (Opus P3-2) | killed, 2 |
| A3: pinned companion weight skipped | killed, 1 |
| A3: companion digest not compared | killed, 2 |
| A3: oversize companion file undetected | killed, 1 |
| A3: guard removed from each of the 3 route factories | killed, 6 each |
| A3: guard checks only default local / only named route | killed, 6 each |
| A3: Qwen head discarded after the device move | killed, 2 |
| A3: Qwen head never discarded | killed, 2 |
| A3: `is_distilled` dropped | killed, 2 |
| A3: `local_files_only` dropped | killed, 4 |

Opus's three equivalent survivors (metadata gate forced, alias dtype check, chain check) were not re-run: they are equivalent under pinned Transformers 5.17 per that review.

### Configuration audit (Attempt 3)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Stored tied alias payload equality | Selected `text_encoder/config.json:tie_word_embeddings` plus pinned `all_tied_weights_keys` and stored bytes | Header equal and payload byte-identical; else `tied_alias_value_mismatch`; canonical always required | N011, editors.md | `test_real_pinned_tied_serialization[alias_values/alias_last_element x 2 layouts]`; `test_tied_payload_comparison_reads_every_byte`; `test_tied_payload_that_cannot_be_located_is_refused` | artifact-bound |
| Unique footprint with an equal stored alias | Same | Alias shares storage and is counted once only if its canonical payload has no NaN (Attempt 4; a NaN payload is refused, never counted) | N011 | `test_real_pinned_tied_serialization[with_alias]` asserts canonical bytes; `test_tied_alias_budget_boundary[with_alias]` admits at exactly the footprint and refuses one byte less | artifact-bound |
| Unequal alias at a budget between the footprints | `editor.local.weellm_ram_budget_gb` (RAM budget); VRAM and reserve unchanged | Refused before admission at both the canonical and the canonical-plus-alias budget | Existing Klein/Qwen values | `test_tied_alias_budget_boundary[alias_values]` x 2 layouts | configurable |
| Payload read block size | Module constant `_IO_CHUNK_BYTES` (1 MiB) | Bounds read size only; tests override with 5 and 7 bytes | n/a | `test_tied_payload_comparison_reads_every_byte`; `test_pinned_companion_weight_file_is_enforced` | safety-bound |
| GiB budget unit | Module constant `_BYTES_PER_GIB` | Converts configured GiB budgets to bytes | n/a | Exact-boundary assertions in `test_tied_alias_budget_boundary` | protocol-bound |
| Pinned official companion weights | Approved companion manifest (`FLUX2_KLEIN_COMPONENT_MANIFEST_*`) | Size and SHA-256 of every file incl. the VAE weight; missing is `missing_companion` | N011, model-storage.md | `test_pinned_companion_weight_file_is_enforced` (flip, longer, shorter, missing) | artifact-bound |
| Shared-parameter identity | Pinned library tie declaration and meta parameters | Alias must be the canonical parameter | N011 | `test_tied_declaration_requires_shared_parameter_identity`; `test_forged_tie_declaration_cannot_waive_storage` x 2 | artifact-bound |
| Route-factory qualification refusal | `editor.local.safetensors_package` on default and named-route settings | `qualification_required` before any evidence read | editors.md | `test_route_factories_refuse_layout_before_evidence`, 18 cases | safety-bound |
| Offline loading flag | Worker environment flags and `local_files_only=True` | Offline enforcement; no network or global cache | Environment docs | `test_loader_consumes_selected_layout` asserts the kwarg; `test_offline_guard_before_preflight_or_import` | safety-bound |
| Distilled Klein flag | Validated Klein 4B distilled identity | Passed only for the Klein adapter | Klein D3 block | `test_loader_consumes_selected_layout` asserts it for Klein and its absence for Qwen | artifact-bound |
| Qwen head discard ordering | Exact Qwen reference-edit architecture | Replaced before the device transfer | N011 | `test_loader_consumes_selected_layout` (head at transfer is the discarded one) | artifact-bound |
| `tied_alias_value_mismatch` code | `PreflightCode` | Stable refusal code | n/a | `test_real_pinned_tied_serialization` | protocol-bound |

All earlier Attempt 2 rows remain valid except the unique-footprint rows (corrected in place above). No hidden material default, ignored setting or unclassified literal was found.

### Stale-evidence inventory (Attempt 3)

`private_flux_evaluation.py` and `qwen21_capacity_one.py` now join the changed set. A scan of every `*IMPLEMENTATION*` tuple (`.tmp/a3/scope-probe.py`) shows both files belong only to scopes that already contain all 12 previously changed sources (FLUX HTTP, served micro-batch and capacity-one, both Images Edit qualification scopes, Qwen HTTP). No new scope, concrete report binding or authorization becomes stale; the 23-binding inventory and whole-settings-hash conclusion above are unchanged. The `editor_model_packages.py` enum addition lies in a file that was already changed. No evidence was rebound.

### Risks and remaining work

- The stored-alias comparison and companion hash add reads (about 0.78 GB per side for an official stored-alias Klein package, 168 MB for the VAE) in the parent preflight and again in the worker; unmeasured, together with the existing parent RSS/startup cost, and served startup refuses before this path until P4.
- `not_run`: full suite; live loading of any real layout; official Klein text-encoder index (absent); inference, GPU, provider/cloud, downloads/installs; live concurrency, lifecycle, peak-fit, quality; Linux/CI; P4 qualification and live registry enumeration; the three Opus-equivalent mutants.

**What was already done:** Attempt 3 repairs, tests, 39/39 mutant kills, corrected audit, docs and a refrozen manifest (`.tmp/review/candidate-manifest.json`, 29 entries, SHA-256 each). No commit, push, stash or merge; no server or worker was started; all started sessions (including the background mutation run) completed.

**What the next agent must do:** fresh same-family Sol and cross-family Opus review of the refrozen manifest; resolve the six canonical-environment test failures; P4 identity-specific qualification tooling and requalification of stale evidence before any served route; measure parent RSS, startup and hashing cost.

**What must not be repeated:** no downloads under decision 106; no credential inspection, model/GPU/provider calls, full-suite repeat, environment duplication, evidence rebinding, checkpoint conversion or alias value substitution; do not treat header equality or meta identity as proof of shared tied storage; do not count CPU synthetic or mutation evidence as live loading or served qualification.

## Attempt 4 (Claude Sonnet 5.5, 2026-10-01)

Claude Sonnet 5.5 (`claude-sonnet-5-5`, agent `sonnet-implementer-high`, effort high), the final tier-2 attempt on `codex/d3-loaders-20261001`, base `b677008c940ce79e317f805a6d6a028e09b1c552`. Scope: the fresh Sol 6.1 re-review of Attempt 3 (NOT READY; `.tmp/review/D3_A3_REVIEW_SOL61.md`): P1 identical NaN aliases defeat memory admission, and P3 the approved Qwen F32 VAE pin unused. Attempt 3's 29 frozen hashes were verified before editing (29/29). Evidence below is unit/mock_contract on CPU with synthetic fixtures; live loading, GPU, provider calls and served qualification are `not_run`.

**Current status:** REVIEWING. Attempt 4 source/test/doc candidate for both fresh reviewers (Sol and Opus). If it fails, the ladder goes to tier 3 (Opus). Release stays blocked by P4 qualification, stale-evidence requalification and the six canonical-environment test failures.

### Configuration impact (Attempt 4)

No new user-controlled setting and no profile change. The NaN scan, its layouts and the Qwen VAE pin are loader safeguards bound to approved artifacts (pinned Transformers tying rule; the approved F32 VAE manifest `QWEN21_VAE_MANIFEST_PATH`/`_SHA256` in `config.py`, which already existed). Consulted settings: `editor.local.safetensors_package` and the three budgets (boundary test only).

### Work completed, per finding

1. **Sol P1, identical NaN aliases.** Installed Transformers 5.17.0 `modeling_utils.py:2564-2573` ties a stored alias only when `torch.equal` is true, and NaN is not equal to NaN, so a byte-identical NaN alias keeps two storages while Attempt 3 admitted it as one (probe: 326,006 admitted bytes against 1,024 more retained BF16 bytes; about 0.72 GiB for the approved Klein geometry). Decision: refuse, in code, with the new `PreflightCode.TIED_ALIAS_NAN_PAYLOAD` (`tied_alias_nan_payload`); counting the alias separately was rejected (a NaN embedding is an invalid checkpoint; the tied architecture declares one storage; justification in N011). `_payload_has_nan` streams the canonical payload (identical to the alias at that point) in `_IO_CHUNK_BYTES` blocks, carries leftover bytes across blocks so a split element is checked, and tests the dtype's NaN bit patterns with torch integer views: BF16 magnitude above `0x7F80`, F16 above `0x7C00`, F32 above `0x7F800000`, sign masked (`_NAN_LAYOUTS`, protocol-bound). It runs after the byte-equality check and before the alias leaves the footprint. Other dtypes, a big-endian host and a short or non-whole payload raise precise `EditorModelPackageError`s.
2. **Sol P3, Qwen F32 VAE pin.** `_verify_companion_identity` now verifies, for Qwen, both the metadata manifest and the approved F32 VAE manifest (manifest digest, then size and streaming SHA-256 of `vae/diffusion_pytorch_model.safetensors`). The Qwen package therefore requires the exact official VAE; a missing, renamed, sharded or changed VAE is refused (`missing_companion` or `artifact_identity_mismatch`) until P4. The single-pass FLUX path is unchanged.
3. **Corrected statements.** The unique-footprint audit rows above, N011 (the Attempt 3 sentence admitting NaN and the unapplied Qwen VAE manifest), `docs/editors.md`, `docs/model-storage.md`.

Files changed in this attempt: `editor_safetensors.py`, `editor_model_packages.py` (one enum member), `tests/unit/test_editor_safetensors.py`, `docs/editors.md`, `docs/model-storage.md`, N011, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md`, this brief, STATUS and PROJECT_CONTEXT. No other source changed, so no evidence scope or binding changed.

### Commands and results

Environment: `.tmp/a3/env.ps1` (as Attempt 3). Import origin asserted: `image_correction` from the worktree `src`, `sys.prefix` the canonical `.venv`.

| Command | Result (label) |
|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_editor_safetensors.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_managed_service_server.py tests/unit/test_private_flux_evaluation.py tests/unit/test_flux_reference_listener.py -q --tb=short --basetemp=.tmp/a4-final-scopes` | 297 passed, 108.59 s (unit/mock_contract): 200 D3 (144 at Attempt 3), 47 evidence-scope, 7 managed-server, 43 private-FLUX/reference-listener |
| `& $py -m pytest -p no:cacheprovider @files -q --tb=line --basetemp=.tmp/a4-final-regression` with `$files=Get-Content .tmp/d3-a2-regression-files.txt` (the 18 files) | 658 passed, 10 skipped, 6 failed, 58.42 s; the same 6 known missing-worktree-`.venv` failures (FLUX Windows launcher, four Qwen acquisition child tests, Qwen capacity-one CLI) |
| `ruff check src tests/unit/test_editor_safetensors.py` / `ruff format` | passed |
| `& $py -m mypy --platform win32 --no-incremental src` | passed, 151 source files (run before the final test-only edit) |
| `& $py .tmp/a3/a3-mutants.py` (one full run, log `.tmp/a3/mutant-run-a4.out`, per-mutant logs under `.tmp/a3/mutants`) | control 201 passed (D3 plus origin test); 53/53 mutants killed (20 earlier reviewer, 19 Attempt 3, 14 new). A later two-entry run (control plus the byte-order mutant, added with its test) overwrote `results.json`; both results are in the table |
| `a3-sol61-tie-probes.py` (the NaN undercount reproduction) | now refused, `tied_alias_nan_payload`, in both layouts (the other two probes in that file still pass) |
| `a3-sol61-qwen-companion-probe.py`, adapted as `.tmp/a3/a4-qwen-companion-probe.py` | the original patches `image_correction.config`, which the loader (like the FLUX and metadata pins) does not read at call time, so it fails on a missing manifest; with the loader-bound names patched, the same-size changed VAE is refused as `artifact_identity_mismatch` where it was previously accepted |
| `.tmp/a3/scope-probe.py`, `gguf-gates-check.py`, `literal-audit-a3.py` (copied to `.tmp/review/runtime-literal-audit-a4.json`), `git diff --check` on the changed Python/docs | passed; 529 new constant occurrences against base classified (471 protocol-bound, 37 artifact-bound, 21 safety-bound, 0 unclassified or defect) |

### Mutant table (copied-source runs with import-origin test; killing failures)

| Mutant | Result |
|---|---|
| 15 Opus and 5 Sol mutants, verbatim | all 20 killed |
| 19 Attempt 3 mutants | all killed (alias equality, offsets, length, shard, counted twice, identity, companion weights/digest/oversize, three factory guards, two guard-coverage mutants, head ordering, distilled flag, offline flag) |
| A4: NaN scan never reports | killed, 47 |
| A4: NaN scan call removed | killed, 26 |
| A4: BF16 / F16 / F32 infinity threshold wrong | killed, 15 / 15 / 17 |
| A4: sign bit not masked | killed, 33 |
| A4: no leftover-byte carry across chunks | killed, 15 |
| A4: scan reads only the first chunk | killed, 19 |
| A4: scan offset ignored | killed, 36 |
| A4: scan always as F32 | killed, 12 |
| A4: non-whole payload tail ignored | killed, 1 |
| A4: wrong refusal code | killed, 26 |
| A4: byte-order check removed | killed, 1 |
| A4: Qwen VAE pin skipped | killed, 2 |
| A4: pin manifest digest unchecked | killed, 1 |

Opus's three equivalent survivors from the Attempt 2 review were not re-run.

### Configuration audit (Attempt 4)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Identical stored alias with NaN | Selected `text_encoder/config.json:tie_word_embeddings`, pinned `all_tied_weights_keys`, stored payload | Refused as `tied_alias_nan_payload`; never counted | N011, editors.md | `test_identical_nan_alias_is_refused_for_every_dtype_and_layout` (3 dtypes x 2 layouts x 2 signs x first/last element); `test_tied_alias_budget_boundary[nan_alias]` at the canonical and canonical-plus-alias budgets; `test_nan_outside_the_tied_tensor_does_not_block_a_shared_alias` (no over-refusal) | artifact-bound |
| NaN bit layouts (`_NAN_LAYOUTS`) | Module constant | BF16 above `0x7F80`, F16 above `0x7C00`, F32 above `0x7F800000`, sign masked | n/a | `test_nan_scan_finds_every_position_across_chunk_boundaries` (positions, signs, chunk sizes 1, 3, 5, 7, 8 and 1 MiB), `test_nan_scan_ignores_infinities_zero_subnormals_and_extremes` | protocol-bound |
| NaN scan read block | `_IO_CHUNK_BYTES` (shared with comparison and hashing) | Bounds read size; leftover carried across blocks | n/a | Same tests with overrides | safety-bound |
| Host byte order and dtype scope for the scan | Module guard | Little-endian hosts and BF16/F16/F32 only; otherwise `unsupported_combination` | n/a | `test_nan_scan_rejects_unsupported_dtype_and_truncated_payload` (I64, big-endian double, short and non-whole payloads) | safety-bound |
| Unique footprint with a stored alias | Same | Counted once only for a byte-identical, NaN-free alias | N011 | `test_real_pinned_tied_serialization[with_alias]`, `test_tied_alias_budget_boundary[with_alias]` | artifact-bound |
| Qwen official F32 VAE pin | `QWEN21_VAE_MANIFEST_PATH`, `QWEN21_VAE_MANIFEST_SHA256` (`config.py`) | Manifest digest, size and streaming SHA-256 of `vae/diffusion_pytorch_model.safetensors`; other VAE refused until P4 | model-storage.md, N011 | `test_qwen_f32_vae_is_bound_to_its_approved_pin` (real pin: missing, renamed/sharded, changed bytes), `test_qwen_f32_vae_pin_accepts_exactly_the_pinned_identity` (labelled synthetic pin: exact accepted, same-size changed, longer, shorter and wrong manifest digest refused) | artifact-bound |
| `tied_alias_nan_payload` code | `PreflightCode` | Stable refusal code | n/a | Tests above assert it | protocol-bound |

No new user-controlled setting exists, so no example or profile changes. All earlier rows remain valid. No hidden material default, ignored setting or unclassified literal was found.

### Stale-evidence inventory (Attempt 4)

Only `editor_safetensors.py` and `editor_model_packages.py`, both already in every affected scope tuple since Attempt 2, changed. `.tmp/a3/scope-probe.py` reports no file outside the previously inventoried scopes. No new scope, binding or authorization becomes stale and no evidence was rebound.

### Risks and remaining work

- The NaN scan adds one read of the canonical payload (about 0.78 GB for the approved Klein text encoder) and the Qwen VAE hash reads 1.35 GB, in the parent preflight and again in the worker; unmeasured.
- The Qwen safetensors selection is now restricted to the official F32 VAE until P4 reviews other VAE identities.
- A missing approved manifest file raises the existing `ArtifactManifestError` rather than an `EditorModelPackageError` (pre-existing behavior for the other pins); not changed.
- `not_run`: full suite; live loading of any real layout; official Klein text-encoder index (absent); inference, GPU, provider/cloud, downloads/installs; live concurrency, lifecycle, peak-fit, quality; Linux/CI (the scan's byte-order guard is covered by a labelled double only); P4 qualification; the three Opus-equivalent mutants.

**What was already done:** Attempt 4 repairs, tests, 53/53 (plus the byte-order mutant) kills, corrected audit and docs, and a refrozen manifest (`.tmp/review/candidate-manifest.json`, attempt 4, SHA-256 per entry; the Attempt 3 manifest is kept as `candidate-manifest-a3.json`). No commit, push, stash or merge; no server or worker was started; the background mutation run completed.

**What the next agent must do:** fresh Sol and Opus reviews of the refrozen manifest; on failure, tier 3 (Opus); resolve the six canonical-environment failures; P4 qualification tooling and requalification of stale evidence before any served route; measure parent RSS, startup and hashing cost.

**What must not be repeated:** no downloads under decision 106; no credential inspection, model/GPU/provider calls, full-suite repeat, environment duplication, evidence rebinding, checkpoint conversion or alias value substitution; do not treat byte equality as proof of shared tied storage (NaN), nor header equality or meta identity; do not count CPU synthetic or mutation evidence as live loading or served qualification.
