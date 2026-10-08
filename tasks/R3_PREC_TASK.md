# Agent Task and Configuration Audit Template

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** R3-PREC attempt 1, user decision 179.
- **Responsible role:** Model-loading implementer; PM owns independent review.
- **Task difficulty and assigned model:** High-risk; Codex GPT-6.1 Sol requested; no Claude agent definition.
- **Reasoning effort and reason:** High, requested; artifact identity, compute precision, resource admission and process globals.
- **Preloaded skills:** None invoked; repository configuration audit and handoff template used.
- **Objective:** User-selectable model precision, independent SDXL variant, explicit TF32 with observed evidence.
- **Current status:** REVIEWING: uncommitted CPU/source candidate; independent review and live requalification pending.
- **What was already done:** Read all PM inputs fully, rules, lessons digest, template, PM policy, entry documentation and affected source/config/tests. Inventory DINO and TF32 errors corrected; attack numbering discrepancy recorded.
- **Scope and affected files:** Config/profiles, artifact verification, SDXL/FLUX/Qwen, SAM, managed embedding, resource utilities, precision evidence, bounded tests and docs.
- **Expected output:** One uncommitted candidate and this handoff.
- **Acceptance criteria:** Applicable attacks tracked; allowlist properties; override/refusal tests; 3-10 targeted mutants; touched/config/hash-scope tests; Ruff/format/flake8/mypy; stale scopes/not_run.
- **Constraints and security cautions:** No installs, GPU, model loading, downloads, provider calls, secrets inspection, Git writes, evidence-pin edits or PM live-file edits. Official documentation reads only. Read-only canonical venv, worktree source, disabled user site/bytecode; TEMP/basetemp below .tmp/r3prec; <=2 workers.
- **What must not be repeated:** Dtype-derived variants, ambient TF32 claims, DINO changes or live qualification.

### Research required before code

- Installed loader signatures, dtype propagation, supported per-family precisions.
- SDXL variant selection versus compute casting and VAE force_upcast.
- Installed Torch TF32 defaults, setter/readback and E3 semantics.
- Admission accounting, worker serialization and precision evidence binding.

### Configuration impact

- editor.local and editor.local_services.<id>: dtype remains explicit; FLUX/Qwen admit BF16/F32, reject FP16 absent primary support. BF16 default unchanged.
- SDXL weights_variant (fp16/none), pinned manifest metadata/digest and exact disk closure: independent of dtype, no fallback or invented hashes. Tracked fp16 snapshot stays selected; none requires matching manifest.
- segmentation.allow_tf32, editor.local/local_services.allow_tf32, knowledge.embedding.allow_tf32: strict bool, false documented default; both matmul/cuDNN set and read back. Shared-library scopes restore state; concurrent incompatible policies refuse.
- Runtime dataclasses, assembly and serialized launch payloads carry settings. SAM/candidate/embedding evidence records requested and observed flags.
- Safetensors compute_dtype/materialized bytes follow dtype; stored quantization stays artifact-bound. Newly selectable GGUF F32 must prove conservative capacity before load.
- All affected YAML profiles and test factories, config docs. Embedding dtype defaults unchanged, Gemma FP16 refusal stays.
- No model/provider/revision, geometry, worker count, retry/deadline/path or lifecycle default changes. N4/DINO/VLM GGUF/GPU excluded by user.

## Completion report

- **Work completed:** Scope 1-5 implemented; applicable attacks, allowlist properties, explicit configuration and observed precision evidence tracked.
- **Result and evidence:** Bounded CPU/unit/contract/source evidence and seven killed mutants; exact check results below. No live acceptance claim.
- **Important changes and reasons:** Artifact variant no longer follows compute dtype; F32 admission counts expanded tensors; TF32 applies both flags and restores shared state; run identities bind the policy.
- **Problems, risks and remaining work:** Eleven owned editor-process probes failed before spawn because this worktree lacks its own .venv. No workaround used. PM must obtain fresh independent reviews and requalify stale evidence; F32 working-set and numeric behavior remain unmeasured.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Installed APIs | canonical .venv metadata: torch 2.14.0+cu130, diffusers 0.41.0.dev0, transformers 5.17.0, weellm 0.1.0; pip 25.0.1, hypothesis 6.168.3 | raw | Canonical interpreter and worktree import origin verified | source-verified |
| TF32 defaults | installed torch/include/ATen/Context.h:499-514 | raw | Matmul HIGHEST unless TORCH_ALLOW_TF32_CUBLAS_OVERRIDE; cuDNN true. Explicit false removes ambient asymmetry, does not promise determinism | source-verified |
| TF32 semantics | E3 scripts/r3_e3_compare_embeddings.py:541-552 in r3-a2-digest-v2 | raw | allow_tf32 controls both flags; requested_allow_tf32, cuda_matmul_allow_tf32, cudnn_allow_tf32 readback | source-verified |
| SDXL variant/VAE | https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1 ; installed pipeline_stable_diffusion_xl_inpaint.py:1687-1717 | raw page/source | variant and torch_dtype separate; force_upcast casts VAE/latents and restores FP16. Preserve behavior | documented/source-verified |
| FLUX precision | https://huggingface.co/black-forest-labs/FLUX.2-klein-4B ; installed pipeline_flux2_klein_inpaint.py | raw page/source | BF16 card default; dtype-generic execution supports F32 by source inspection, not live qualification. No primary FP16 support found: refuse | documented/source-verified |
| Qwen Image precision | https://huggingface.co/Qwen/Qwen-Image-2.1 ; installed pipeline_qwenimage21.py:483,808,829 | raw page/source | BF16 default; dtype-generic execution, latents.to(vae.dtype) supports F32. FP16 unsupported by reviewed primary sources: refuse | documented/source-verified |
| Qwen embedding | https://huggingface.co/Qwen/Qwen3-Embedding-0.6B ; Transformers 5.17.0 from_pretrained | raw page/source | BF16 tensors, card FP16 example, default F32 and explicit dtype. Preserve profile defaults | documented/source-verified |
| Gemma safety | https://huggingface.co/google/embeddinggemma-2 Numerical Precision | raw page | BF16 recommended; F32 elsewhere; FP16 may return NaN/degraded embeddings | documented |
| Loader API selection | installed diffusers/pipelines/pipeline_utils.py:640,785-801; transformers/modeling_utils.py:3819,4068-4069 | raw | Diffusers accepts torch_dtype/variant/local_files_only/use_safetensors; Transformers uses dtype (torch_dtype compatibility only) | source-verified |
| WeeLLM dtype/VAE/budgets | installed weellm/pipelines/weebasepipeline.py:289-350,396-408,568-595, version 0.1.0 | raw | Explicit F32 honored; unsupported BF16 would auto-substitute F32: adapter now refuses. Retain upstream VAE F32 behavior. Loader budgets are GB | source-verified |
| Selected GPU probe | installed torch/cuda/__init__.py:704-721, version 2.14.0+cu130 | raw | torch.cuda.device(str) selects/restores device; pinned resolver support probe targets configured GPU. Double only, no CUDA run | source-verified |
| Inputs | all three PM input files | raw files; N064 upstream summaries | N4 neural DINO exists, out of scope; N064 unconfirmed cells do not establish support | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.


### Configuration audit (decision 179)

| Operational value / behavior | Configuration path | Validation | Example/profile | Override / refusal test | Literal class |
|---|---|---|---|---|---|
| SDXL compute dtype | editor.local.dtype; editor.local_services.<id>.dtype | Canonical FP16/BF16/F32; CPU F32 only; no aliases/null | dev, linux-h200, services/editor-sdxl*.example | strict_sdxl_loader; dtype_alias_case_and_missing; CPU precision | configurable |
| FLUX compute dtype | Same path for flux2_klein_native_mask | BF16/F32; FP16 not source-qualified; CUDA topology unchanged | flux2-klein-native-mask.example, dev | family_nondefault_dtype; unqualified_float16; dtype_allowlist_property | configurable |
| Qwen compute dtype | Same path for qwen_image_2_1 | BF16/F32; FP16 refused; CUDA topology unchanged | qwen-image-2-1.example, dev | Same family tests | configurable |
| SDXL weight file variant | editor.local.weights_variant; editor.local_services.<id>.weights_variant | fp16/none; mandatory explicit managed field; exact manifest equality | SDXL examples declare fp16; other backends null | variant_allowlist_property; exact_manifest_variant; variant_never_falls_back | configurable |
| Selected SDXL manifest / digest | artifact_manifest_path; new artifact_manifest_sha256 | Project-contained configs; lowercase 64-hex; approved repository/revision and complete selected file closure | All SDXL examples, reviewed artifact JSON | strict_sdxl_loader; malformed_values; exact_manifest_variant; hash/pin failures | configurable |
| Approved default SDXL artifact digest / metadata | SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256; manifest.weights_variant | Canonical digest now binds fp16 metadata; existing file pins unchanged | configs/artifacts/sdxl-inpaint-115134*.json | test_config pinned manifest; editor_artifacts exact closure | artifact-bound |
| SAM TF32 | segmentation.allow_tf32 | Strict boolean false default; external true refused; both flags read/restored | dev, linux-h200, SAM service/external examples | sam_tf32_nondefault_override; strict_refusal; scope/child tests | configurable |
| Editor TF32 | editor.local.allow_tf32; editor.local_services.<id>.allow_tf32 | Strict boolean false default; external true refused; both flags read/restored | Every managed/external editor profile | family_nondefault_dtype_and_tf32; malformed_values; scope/child tests | configurable |
| Managed embedding TF32 | knowledge.embedding.allow_tf32; ManagedEmbeddingSettings.allow_tf32 | Strict bool false; non-managed true refused; assembler passes value | All affected embedding/knowledge profiles | embedding_run_digest; sam_and_embedding_tf32_strict_refusal; backend results | configurable |
| Family embedding dtypes | Existing knowledge.embedding.dtype | Qwen BF16/FP16/F32; Gemma BF16/F32, FP16 refusal unchanged | Existing dtype defaults retained byte-for-byte | embedding_run_digest; embedding_families; backend admission tests | configurable |
| Safetensors compute proof | dtype argument derived from selected editor settings | Allowlist before proof; FLOAT32 descriptor with stored BF16 identity retained | Selected editor profiles | safetensors_proof_float32_scales_and_keeps_stored_identity | configurable |
| Materialized parameter width | Derived from selected dtype | Two/four bytes per floating parameter; int64 VAE counter eight | Existing RAM/VRAM budget fields, no new budget default | proof scaling; float32_budget_refuses_before_pipeline_loader | protocol-bound |
| GGUF F32 admission | Derived dtype plus weellm_ram/vram_budget/reserve_gb | Full expanded metadata count, explicit reserve; refuse over budget before loader | Existing FLUX/Qwen budgets | float32_streaming_budget_counts_expanded_tensors | configurable |
| Execution/cast precision evidence | RawCandidateProvenance.execution_precision; SAM tf32; embedding backend result | Typed precision/strict matching flags; fp16 -> BF16/F32 cast explicitly recorded | Runtime evidence, not a profile setting | candidate_records_observed_flags_and_cast; execution_precision_refuses; Images Edit response | protocol-bound |
| WeeLLM hardware dtype | Selected dtype and configured GPU ID | Exact resolver result; unsupported BF16 substitution refused before loader | Existing FLUX/Qwen GPU profiles | weellm_hardware_dtype_substitution_is_refused_before_loading | safety-bound |
| Embedding identity TF32 | EmbeddingRunIdentity.allow_tf32 | Required strict flag, digest includes false/true; missing old flag refused | Derived from managed configuration | embedding_run_digest; identity_never_assumes_missing_tf32 | protocol-bound |

Precision literal inventory: selector strings and documented false defaults are configurable;
variant names in manifest/file closure and stored BF16/GGUF/ConvRot/F32 component identity
are artifact-bound; IEEE widths (2/4/8), canonical enum/JSON names and response extension
are protocol-bound; FP16 Gemma rejection, CPU F32, numeric normalization to F32,
SDXL force_upcast and observed-policy equality/restore are safety-bound; synthetic tensors,
flags, time bounds and dummy identities in tests are test-only. No retained defect precision
literal is accepted. Inference geometry, steps, guidance, strength, seed, topology, resource
budgets, deadlines, directories and lifecycle values remain their existing validated settings.

### Pre-mortem tracked matrix

IDs below use the 29-row summary table (the input calls it 27). Detailed 2.3 maps to
summary 2.4; detailed 2.4 maps to summary 2.5. Every supplied scenario is accounted for.
Names without a filename refer to tests/unit/test_r3_precision.py.

| ID | Applicability / tracked test | Evidence / limit |
|---|---|---|
| 1.1 | managed_sdxl_precision_keys_must_be_explicit; dtype_alias_case_and_missing | Omitted/null compute refuses before load. |
| 1.2 | test_config profile sweep; test_wp12_service_profiles; test_wp12_a2_profiles | Every affected tracked profile declares settings; registered noncomposable profile remains refused. |
| 1.3 | Excluded: DINO resource profile | User explicitly excludes any DINO service; no N4 files changed. |
| 1.4 | dtype_alias_case_and_missing; dtype_allowlist_property | Aliases refused. |
| 1.5 | Same property and case tests | Case/Unicode/whitespace never normalized into permission. |
| 1.6 | embedding_run_digest_binds_tf32_and_gemma_refusal_stays; embedding_gemma2_config | Gemma FP16 refusal retained. |
| 2.1 | precision_config_changes_stale_backend_qualification; qualification stale-report tests | Configuration digests bind dtype/TF32/variant/manifest. |
| 2.2 | sdxl_candidate_records_observed_flags_and_cast; execution_precision_refuses_unverified_flags_and_records_cast | Typed raw provenance. |
| 2.3 | images_edit_discloses_observed_precision_in_response | Managed response extension records active precision; no external-provider precision claim. |
| 2.4 | Excluded: N4 environment provenance | DINO/N4 excluded; no GPU run. |
| 2.5 | embedding_run_digest_binds_tf32; identity_never_assumes_missing_tf32_is_false | False/true differ; missing flags refuse. |
| 3.1 | strict_sdxl_loader_separates_dtype_variant_and_applies_flags | All 3 compute dtypes x 2 explicit variants; no fallback. |
| 3.2 | safetensors_proof_float32_scales_and_keeps_stored_identity | Compute proof and stored identity separate. |
| 3.3 | Same proof + candidate evidence | GGUF quantization remains fixed; F32 refers to compute, never relabelled weights. |
| 3.4 | sdxl_variant_never_falls_back; exact_manifest_variant_and_disk_closure; test_r3_precision_attacks.py | Missing/wrong/extra variant, casing, hash and pin refuse. |
| 4.1 | installed_pipeline_keeps_documented_vae_alignment_and_upcast | Source/static only; tiny synthetic architecture fixtures/doubles are not selected models. Real VAE finite-output experiment not_run (model/GPU prohibited). |
| 4.2 | Same installed-source test | Qwen source casts latents to VAE dtype; live decoder test not_run. |
| 4.3 | cpu_precision_remains_explicit_float32; weellm_hardware_dtype_substitution_is_refused_before_loading | No implicit CPU or unsupported-GPU dtype fallback; selected-GPU context restored. |
| 4.4 | tf32_applies_both_flags_and_restores_on_every_exit; concurrent_same_policy | Failure/KeyboardInterrupt/nesting/concurrency state restoration. |
| 4.5 | Same flags tests; readback_failure_restores_partial_application | Both matmul and cuDNN; ignored setters refuse. |
| 5.1 | proof_float32_scales; float32_budget_refuses_before_pipeline_loader | F32 doubles floating storage; no load on refusal. |
| 5.2 | Excluded: N4 memory admission | DINO out of scope. |
| 5.3 | test_qwen_embedding_backend admission; test_embedding_gemma2_backend per-modality_weight_bytes_before_any_load | Existing BF16/F32 factors preserved; tested refusal before loading. |
| 6.1 | Existing close/release tests in both embedding backend modules | No cleanup weakening: missing APIs remain fail-closed; a cache clear is not release proof. DINO portion excluded. |
| 6.2 | worker_launch_serializes_explicit_precision; child_process_applies_and_reports_verified_tf32 | Actual fresh CPU process flags and asdict launch payload; full owned-worker lifecycle is environment-limited. |
| 6.3 | sdxl_variant_never_falls_back[case] | Exact path spelling independent of Windows case-insensitive lookup. |
| 7.1 | strict_sdxl_loader_separates_dtype_variant_and_applies_flags; existing loader argument assertions | Dtype token identity asserted. |
| 7.2 | strict SDXL keyword-only loader; SAM runtime_loader_uses_verified_local_safetensors_arguments; pinned-source tests | Diffusers torch_dtype / Transformers dtype verified in installed versions. |
| 7.3 | child_process_applies_and_reports_verified_tf32; scope readback and provenance tests | Real Torch flags, fresh interpreter, source-origin assertion; no model load. |

### Sibling sweeps and self-review

- Config/backends: SDXL, both FLUX/Qwen package layouts, SAM and both embedding families;
  canonical aliases/case/null/unknown tokens, profile omissions and external/local separation.
- Artifact identity: selected manifest metadata/digest, exact files/casing/hash/size, marker,
  extra/missing alternate weights, variant versus compute cast; no new weight pin invented.
  A manifest relabelled none while all fp16 files/pin/marker match is separately refused.
- Caller/IPC sweep: service and qualifier factories, asdict worker launch, runtime loader
  and in-process/standalone embedding identity. Updated injected verifier lambdas and
  budget/global-state doubles across every discovered sibling.
- Resources/lifecycle: F32 metadata materialization and pre-load admission; restoring flags,
  same-policy overlap, conflicting-policy refusal, failed partial load and backend ownership.
  Existing release gates were not relaxed.
- Contracts: candidate and managed Images Edit precision evidence, SAM flags, managed
  backend execution results, embedding identity digest; old missing TF32 identity refuses.
- Scope/security: no automatic-reference module edits, evidence hash-pin edits, PM live-file
  edits, real credentials, provider/real-model/GPU calls or Git writes. Qualifier tests use labelled
  doubles; static source checks do not certify numerics/quality.

### Checks and actual commands

All runs used the read-only canonical Python
`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`,
`-B -s`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`,
`PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-prec/src`;
pytest had the identical forward-slash `-o pythonpath`. TEMP/TMP and basetemps were
under this worktree's `.tmp/r3prec`; Hypothesis ci was derandomized/database=None.
Worktree and copied-source child import origins were asserted. Maximum two workers.

| Check | Observed result | Evidence under .tmp/r3prec/reports |
|---|---|---|
| Final precision properties/attacks + evidence scopes | 151 passed, 111.49s; final source bytes | core-final.log |
| Configuration/artifact/precision selection | 609 passed, 1 failed, 1 skipped; failed SAM double omitted component_paths, corrected and green in final selection. All config/hash cases passed | fifth.log |
| 42-module bounded selection | 1543 passed, 10 failed, 7 skipped; aborted. Fixture kwargs/TF32 singleton/one missing flag were repaired. This is not claimed as a green aggregate | final-command.json, final-tests.log |
| Changed late editor/qualifier delta | 392 passed, 1 failed, 5 skipped; last missing-flag double then passed its exact test | final-delta.log, last-override.log |
| Remaining editor/profile/prompt selection | 513 passed, 3 failed, 23 skipped; three prompt-only verifier doubles fixed; complete prompt module then 25 passed | closure.log, a1-delta.log |
| Owned-process selection | 478 passed, 12 failed, 19 skipped; one Gemma schema expectation fixed, eleven editor-process cases blocked before spawn by missing worktree .venv | delta2.log |
| Ruff check changed 42 Python files | exit 0, exact stdout: All checks passed! | final-static.json |
| Ruff format --check changed 42 Python files | exit 0, exact stdout: 42 files already formatted | final-static.json |
| Initial Ruff format check | exit 1: attack test required formatting; formatted that file only, then final check green; exact initial stdout/stderr retained | static-checks.json |
| flake8 changed 42 Python files | exit 0, empty stdout/stderr | final-static.json |
| mypy project config, native Windows | exit 0: Success: no issues found in 183 source files | mypy-final.log |
| mypy project config, --platform linux | exit 0: Success: no issues found in 183 source files; type checking only | static-checks.json |
| Targeted mutants | 15-test unchanged baseline passed; 7/7 killed with intended assertion signatures | mutants.json, mutant-baseline.log, M1.log-M7.log |
| Tracked embedding defaults | HEAD/current YAML embedding dtype values identical; approved weight hash/size/revision unchanged | profile-and-artifact-audit.json |
| Scoped diff whitespace | git diff --check, exit 0 | final-inventory.json |

Do not add passing counts: selections overlap. Initial runtime/test-fixture failures were
fixed, not concealed or relabelled as skipped. Remaining process failures are environment
failures, not evidence of a passing lifecycle. Starlette emitted two existing AnyIO
deprecation warnings. Windows symlink privilege and absent pinned tokenizer/processor
files caused labelled skips; 18 A2 profiles have no editor section.

Final test command (canonical interpreter alias `P` above):
```text
P -B -s -m pytest -q -n 2 -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-prec/src --basetemp=.tmp/r3prec/core-final --tb=short tests/unit/test_r3_precision.py tests/unit/test_r3_precision_attacks.py tests/unit/test_evidence_hash_scopes.py
P -B -s -m mypy --cache-dir=.tmp/r3prec/mypy-final --no-incremental
P -B -s -m mypy --platform linux --cache-dir=.tmp/r3prec/mypy-linux --no-incremental
```
The 42-module command's exact argv is in final-command.json. Ruff/format/flake8 exact
argv and output are in final-static.json. Mutants' exact argv construction, substitutions,
source-origin assertions and focused node IDs are retained in mutant-method.txt.

### Targeted mutants

| ID | Changed line mutation / bug class | Focused regression | Result |
|---|---|---|---|
| M1 | F32 parameter width 4 -> 2; under-admission | safetensors_proof_float32_scales_and_keeps_stored_identity | killed, scaling assertion |
| M2 | Force cuDNN flag false; ignored setting | tf32_applies_both_flags_and_restores_on_every_exit | killed, apply readback |
| M3 | Restore cuDNN to request rather than baseline; global leakage | Same flag test | killed, restore readback |
| M4 | Remove variant metadata equality; artifact rebinding | test_r3_precision_attacks manifest_variant_label_is_authority_even_when_files_match | killed, expected refusal absent |
| M5 | Always select fp16; fallback/substitution | strict_sdxl_loader_separates_dtype_variant_and_applies_flags | killed, strict loader |
| M6 | Missing identity flag defaults false; implicit evidence authority | embedding_identity_never_assumes_missing_tf32_is_false | killed, missing-field refusal |
| M7 | Ignore WeeLLM resolved dtype mismatch; hardware substitution | weellm_hardware_dtype_substitution_is_refused_before_loading | killed, unsupported refusal |

Only changed lines mutated, focused single-worker runs sequentially; copied source isolated
under owned scratch. Unneeded old mutants and broad mutation replay: not_run.

### not_run and acceptance limits

- Full suite/CI/integration: not_run, worktree bounded scope and PM-owned batch freeze.
- GPU, model loading/downloads, actual editor/VAE/SAM/embedding inference, provider calls,
  paid calls, throughput, quality, finite-output validation and live multi-GPU scheduling:
  not_run, user prohibition and active GPU job.
- Native Linux execution: not_run; Linux mypy is static evidence only.
- Fresh independent high-risk reviews: not_run by implementer; PM assigns two fresh reviewers.
- Eleven owned editor-process cases: attempted and FAILED(environment), before spawn at
  editor_process.project_editor_python -> resolve_project_path(root, ".venv"). No local
  environment/junction/workaround introduced; PM must resolve this at integration.
- F32 GGUF admission deliberately conservative: complete expanded closure, not a measured
  streaming working set. A fitting configured byte budget is not a live fit/quality claim.

### Stale evidence scopes and setup needs

Do not alter evidence hash pins. Requalify gemini-reference, flux-http, qwen-http,
served micro-batch, capacity-one, qwen-base, qwen-service, flux-base, flux-service,
sdxl-base and sdxl-service. Exact changed-source intersections:
reports/stale-scopes.json. Managed embedding live/role/threshold evidence and E3 comparison
identity require regeneration because allow_tf32 is now in every identity (including false);
SAM qualification/configuration provenance is stale too. Broad static closures become stale
even where model execution was unchanged; no automatic-reference source changed.

SDXL manifest metadata digest is now
df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd.
This artifact metadata pin is intentionally updated; every approved weight/file hash,
size, repository and revision is unchanged. Existing disk markers need offline re-adoption
after complete exact verification by the bootstrapper. No canonical model files were touched.
A none variant is implemented but needs a user-pinned matching complete local manifest;
no invented full-precision hashes or download permission is provided.

### Owned scratch cleanup

Removed 695,920,441 bytes of owned test basetemps, copied mutant source,
TEMP redirects, caches and edit scripts; retained 153,267 bytes of small cited reports
under .tmp/r3prec/reports (plus cleanup.json). Paths were verified contained and every
entry checked for reparse points before recursive deletion; none found. PM inputs,
canonical models/venv, other task scratch and evidence were preserved. Foreground
pytest/child/mutant processes completed and joined; no background process was started.

## Handoff

- **Current status:** REVIEWING, ready for independent CPU/source review; not release-qualified. Branch r3-prec-20261008, base 4d3bee180c3962479133532db94880be4d2ab9cb; no commit/push.
- **What was already done:** Runtime, examples, artifact metadata, contracts, tests, N065 and configuration audit complete; source defaults verified, seven targeted mutants killed, scoped static checks complete.
- **What the next agent must do:** PM assigns two fresh high-risk reviews, reconciles the later A3 merge without broad edits, resolves the owned-process test environment, and requalifies the scopes below at batch integration. Before SDXL deployment, reverify/adopt the exact local files under the new variant-metadata marker; selecting none requires its own full pinned manifest.
- **What must not be repeated:** Do not edit evidence pins to hide staleness, widen precision allowlists without primary support, change embedding profile defaults, infer variants, substitute hardware dtype, claim GPU/VAE quality from CPU doubles, or rerun unchanged checks without a new reason.

## Implementation plan

1. Separate SDXL variant from compute and validate exact manifest/disk closure before loader.
2. Widen family allowlists and make package proofs/admission dtype-aware.
3. Apply/read back both TF32 flags inside restoring execution scopes; propagate through workers and evidence.
4. Update examples/docs, track all attack rows, run bounded CPU/property/mutant checks and self-review.

## Exact paths for one PM-owned commit

Candidate paths only; ignored reports/scratch and PM input files are excluded.

- configs/README.md
- configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json
- configs/dev.yaml
- configs/external-editor.example.yaml
- configs/external-knowledge.example.yaml
- configs/external-sam3.example.yaml
- configs/external-sglang-qwen-image-2-1.example.yaml
- configs/external-vllm-omni-flux2-klein-9b.example.yaml
- configs/external-vllm-omni-flux2-klein.example.yaml
- configs/flux2-klein-native-mask.example.yaml
- configs/linux-h200.yaml
- configs/qwen-image-2-1.example.yaml
- configs/r1-c06-three-route-evaluation.example.yaml
- configs/r1-gemini-planner-e2e.example.yaml
- configs/r1-private-flux-evaluation.example.yaml
- configs/r1-white-mug-e2e.example.yaml
- configs/services/correction.example.yaml
- configs/services/editor-sdxl-b3-single-gpu.example.yaml
- configs/services/editor-sdxl-b3.example.yaml
- configs/services/editor-sdxl.example.yaml
- configs/services/embedding-b3-single-gpu.example.yaml
- configs/services/embedding-b3.example.yaml
- configs/services/embedding-gemma2.example.yaml
- configs/services/embedding.example.yaml
- configs/services/knowledge.example.yaml
- configs/services/sam3-b3-single-gpu.example.yaml
- configs/services/sam3-b3.example.yaml
- configs/services/sam3.example.yaml
- docs/note/N065-explicit-model-precision.md
- docs/note/README.md
- implementation-notes.md
- src/image_correction/config.py
- src/image_correction/editor_artifacts.py
- src/image_correction/editor_contracts.py
- src/image_correction/editor_model_packages.py
- src/image_correction/editor_safetensors.py
- src/image_correction/editor_service.py
- src/image_correction/editor_smoke.py
- src/image_correction/embedding_families.py
- src/image_correction/embedding_gemma2_backend.py
- src/image_correction/embedding_server.py
- src/image_correction/flux2_editor.py
- src/image_correction/flux2_smoke.py
- src/image_correction/images_edit_endpoint.py
- src/image_correction/knowledge_production.py
- src/image_correction/knowledge_runtime.py
- src/image_correction/local_editor.py
- src/image_correction/managed_embeddings.py
- src/image_correction/model_artifacts.py
- src/image_correction/qwen21_editor.py
- src/image_correction/qwen21_qualification.py
- src/image_correction/qwen_embedding_backend.py
- src/image_correction/resources.py
- src/image_correction/sam3_adapter.py
- src/image_correction/sam3_contracts.py
- tasks/LESSONS_LEARNED.md
- tasks/R3_PREC_TASK.md
- tests/unit/test_editor_artifacts.py
- tests/unit/test_editor_concurrency_smoke.py
- tests/unit/test_editor_safetensors.py
- tests/unit/test_editor_service_failure_contracts.py
- tests/unit/test_editor_smoke.py
- tests/unit/test_editor_smoke_report_edges.py
- tests/unit/test_embedding_families.py
- tests/unit/test_embedding_server_gemma2.py
- tests/unit/test_flux2_editor.py
- tests/unit/test_flux2_smoke.py
- tests/unit/test_local_editor.py
- tests/unit/test_qwen21_editor.py
- tests/unit/test_qwen21_qualification.py
- tests/unit/test_qwen_embedding_backend.py
- tests/unit/test_r3_precision.py
- tests/unit/test_r3_precision_attacks.py
- tests/unit/test_r3a1_prompt_settings.py
- tests/unit/test_sprint4_cli.py
