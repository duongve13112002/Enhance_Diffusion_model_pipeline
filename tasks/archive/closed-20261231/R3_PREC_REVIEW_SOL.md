> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PREC attempt 1: independent Sol first review

**VERDICT: FAIL.** One P1 and five P2 findings below. Passing unit tests do not close them.

- Reviewed `3312090` against `4d3bee1`, branch `r3-prec-20261008`, on native Windows.
- Assignment: fresh GPT-6.1 Sol, high effort; exhaustive first pass under decision 112. No delegation, implementation edits, Git writes, installs, model/GPU/provider calls or credential inspection.
- **Current status:** review complete; PM triage and independent Claude reconciliation pending.
- **What was already done:** inspected changed runtime/config/test bytes, callers, audit, N065, three PM inputs and installed sources; read primary documentation independently; ran bounded tests, probes and three copied-source mutants.
- **What the next agent must do:** deduplicate both reviews, fix the proven classes in one attempt, add tracked regressions, then review only the delta. Requalify the author's declared stale scopes at integration.
- **What must not be repeated:** do not widen dtype support from model names, change embedding defaults, rewrite evidence pins, load models to reproduce these CPU defects, or mutate shared tracked source for mutants. The Claude review file was not read.

## Coverage

| Dimension | Result / evidence |
|---|---|
| SDXL identity, variant/compute separation, manifest/disk closure | Core verifier checks manifest equality, exact role/name set, casing, size/hash and alternate weights. Existing file pins unchanged; no dtype-derived loader variant. Bootstrap/qualifier identity propagation fails F6. |
| Family allowlists, APIs, dtype propagation | FLUX/Qwen BF16/F32 allowlists agree with cards plus dtype-generic installed pipeline source; FP16 refusal is conservative. Loader keyword names checked. Hardware admission fails F2; selected WeeLLM version remains a research limitation. |
| Configuration, examples, defaults, override/refusal tests | Row audit below. Six YAML files duplicate all three editor precision keys: F5. Embedding dtype profile values unchanged. |
| TF32 before load/compute, readback, environment | Common scope wraps real loader/inference paths for editors, SAM and embeddings. Both flags read back. NVIDIA override omitted: F3. TORCH override behavior checked separately on installed Torch. |
| Shared globals, concurrency, cancellation, restoration | Matching policies overlap; conflicting policies refuse; normal/exception/partial-setter tests pass. Full matmul precision restoration fails F4. No await crosses these synchronous scopes. |
| Resource admission, component closure | Safetensors F32 widths and pre-load refusal pass; conservative GGUF F32 expanded-count admission inspected. Embedding F32 multipliers retained. Tiny integer-buffer accounting note below. No live fit claim. |
| Evidence identity, stale scopes, historical pins | Editor config hashes bind dtype/variant/manifest/TF32; embedding identities require TF32. Hash-scope tests pass. SAM expected/actual contract mismatch: F1. No qualification hash pin edited. |
| Callers, assembly, IPC, service boundaries | Launch serialization and adapter configuration carry settings. SAM expected identities/support equality fail F1; old SDXL verifier callers fail F6. Managed response extension exists; client retention note below. |
| Failures, security, secrets, filesystem containment | Artifact/refusal boundaries remain fail-closed; offline flags and configured containment inspected. No credential/model files inspected or changed. F2 violates the required pre-load refusal. |
| Tests, properties, pre-mortem, mutation | 795 passed, 6 skipped; 7-test mutant baseline and 3/3 kills. Pre-mortem inventory accounts for all 29 summary rows (input title says 27), but misses F1-F6 scenarios. |
| Windows/Linux, lifecycle/cleanup | Native Windows CPU only. Existing release/close contracts not loosened; no GPU release claim. All started foreground processes completed. Native Linux and live inference not_run. Cleanup recorded below. |
| Documentation, research, scope | Impact/audit/research tables exist; DINO/N4 excluded explicitly. N065/index updated. Claims about restoration and observed effective TF32 need F3/F4 corrections. No unrelated runtime edit found. |

## Blocking findings

### F1 — P1: valid managed SAM responses always mismatch configured provenance

- **Bug class / root cause:** additive evidence contract not propagated to equality consumers. `src/image_correction/sam3_adapter.py:321` now always supplies `tf32`, but `reviewed_placement.py:871` and `sam3_service.py:631` still construct expected/service identities with `tf32=None`. `support_assembly.py:797` compares the entire provenance object; `correction_review_operator.py:189` uses the unchanged configured factory for managed previews.
- **Reproduced:** CPU synthetic masks and labelled SAM executor; no model. `.tmp/review-prec-sol/reports/probes.txt` and `sam-control.txt`. Both false and true policies produce `needs_review / sam_provenance_mismatch`. Changing only the expected provenance to contain the same flags produces `ready / None`.
- **Exact steps:** use the canonical environment below and run this Python probe:

```python
from dataclasses import replace
from tests.unit.test_support_assembly import (
    SamExecutor, _mask, _request, _approved,
    assemble_correction_pipeline_input, NATIVE_ONLY_PRESERVATION,
)
class Executor(SamExecutor):
    def response_for(self, work_item):
        response = super().response_for(work_item)
        flags = {k: False for k in (
            "requested_allow_tf32", "cuda_matmul_allow_tf32", "cudnn_allow_tf32")}
        return response.model_copy(update={"provenance":
            response.provenance.model_copy(update={"tf32": flags})})
executor = Executor((_mask((1, 1, 5, 6)),))
request = _approved(_request(editor_seed=1), executor)
work = assemble_correction_pipeline_input(request, sam_executor=executor,
    preservation_strategy=NATIVE_ONLY_PRESERVATION)
print(work.support_status, work.support_reason_code)
```

- **Expected:** fresh, correctly configured SAM evidence passes this identity check and can build reviewed support. **Observed:** default-policy evidence is refused solely because of the new field, breaking every affected managed SAM support path. This is a correctness regression, although it fails closed.
- **Minimal fix:** update configured/advertised expected precision identities and all comparison/preview consumers coherently. Preserve strict matching and external provenance semantics; do not ignore or remove the field to make equality pass. Track false/true positive cases and wrong/missing-policy refusals end to end.
- **Sibling sweep:** managed service-info identity, reviewed placement publication/revalidation, operator preview/selection, frozen/live support responses and full-object equality at assembly. External expected identities remain operator-supplied and must not acquire fabricated observations.

### F2 — P2: direct loaders admit BF16 without checking the selected hardware

- **Bug class / root cause:** incomplete hardware admission across sibling loading routes. `src/image_correction/editor_safetensors.py:903` selects the dtype and immediately loads; `local_editor.py:478` and `sam3_adapter.py:134` likewise check only that Torch exposes the dtype token. Only the GGUF WeeLLM route uses `resources.py:467` to detect substitution.
- **Reproduced:** labelled Torch double exposes `bfloat16` and `cuda.is_bf16_supported(...) -> False`; no real CUDA calls. Feed it into `SdxlDiffusersBackend(..., torch_loader=...)` and `TransformersSam3RuntimeLoader(torch_module=..., processor_class=..., model_class=...)`. For both safetensors families, inject the same double at the Torch import and a tiny package-proof/pipeline double at the existing test seams. Run `load()`/loader entry points with CUDA BF16 configurations. See `reports/probes.txt`.
- **Observed:** all four direct paths reach `from_pretrained` and `to(cuda:...)`, and return a loaded pipeline/model. The hardware checker is never called: SDXL `[model_load, to(cuda:0)]`; SAM `[processor, model_load, eval, to(cuda:3)]`; FLUX/Qwen safetensors `[model_load, to(cuda:3)]`.
- **Expected:** a selected GPU without the required BF16 support is refused precisely before model loading/placement, without substitution or implicit emulation.
- **Minimal fix:** share a selected-device dtype/hardware validator across all real loading paths; check every selected GPU before allocating model handles. Validate the support API in the selected Torch version; decide explicitly whether emulation is supported (native-only is the conservative requirement here), and retain explicit F32 rather than substituting it. Add positive and negative per-route doubles asserting no loader call on refusal.
- **Sibling sweep:** both safetensors layouts/families, SDXL, SAM, Qwen/Gemma embedding `_validate_libraries` (also no BF16 support check), and selected/default GPU mismatch. Installed WeeLLM uses `is_bf16_supported()` with Torch's default `including_emulation=True`; that does not establish native BF16 support. Its missing-CUDA branch returns the requested dtype unchanged, so resolver equality alone is not universal admission proof.
- **Evidence limit:** the reproduced wrong result is bypass of the required admission gate; no unsupported-GPU inference or performance claim was made.

Minimal exact SDXL replay, with the existing strict loader double (no actual model/GPU load):

```python
from pathlib import Path
from unittest.mock import patch
from tests.unit.test_r3_precision import test_strict_sdxl_loader_separates_dtype_variant_and_applies_flags
with patch("torch.cuda.is_bf16_supported", return_value=False) as hardware:
    test_strict_sdxl_loader_separates_dtype_variant_and_applies_flags(
        Path(".tmp/review-prec-sol/replay-sdxl"), "fp16", "bfloat16")
    print(hardware.call_count)  # 0; loader and CUDA placement double already succeeded
```

### F3 — P2: environment override can contradict TF32 evidence without refusal

- **Bug class / root cause:** backend flag readback is treated as the complete policy. `src/image_correction/resources.py:388` reads only two Torch properties; `resources.py:429` emits them as matching observed evidence. Neither the scope nor its callers inspect/bind `NVIDIA_TF32_OVERRIDE`.
- **Reproduced flag-level / reasoned kernel effect:** start a fresh canonical CPU interpreter with `NVIDIA_TF32_OVERRIDE=0` before importing Torch. Enter `torch_tf32_scope(torch, True)` and print its evidence. It returns all three values `True`, exactly as with the variable absent. `reports/tf32-probe.txt` records fresh children with neither override, TORCH-only, NVIDIA-only and both. The later child exit-1 is the independently reproduced F4 restore failure, not a failure to enter the policy scope.
- **Expected:** a conflicting effective override is refused before loading, or explicitly represented and bound as a different effective execution policy. **Observed:** execution is admitted with indistinguishable true-policy evidence even though NVIDIA disables TF32 irrespective of Torch flags. No GPU kernel was run; this consequence follows from [PyTorch 2.14's environment contract](https://docs.pytorch.org/docs/2.14/cuda_environment_variables.html) and [cuBLAS math-mode documentation](https://docs.nvidia.com/cuda/cublas/index.html#cublasmath-t).
- **Exact minimal probe:** fresh environment `NVIDIA_TF32_OVERRIDE=0`, then `from image_correction.resources import torch_tf32_scope; import torch;` and `with torch_tf32_scope(torch, True) as e: print(e)`.
- **Minimal fix:** preflight relevant overrides before any Torch/model initialization in the service process; conservatively refuse conflicting policy. Bind the allowed environment/effective policy into evidence without modifying ambient shared environment as a workaround. Test override combinations in fresh children and parent/worker propagation.
- **Sibling sweep:** common scope affects SAM, all local editors and both managed embedding families. Both requested policies and both environment variables checked. In this installed Torch, TORCH override changes startup matmul default to true/high, but explicit legacy setters still read back false/highest when requested false; do not infer persistent forcing from a generic documentation sentence. NVIDIA override is the proven omitted conflict.

### F4 — P2: boolean restoration corrupts a shared process's matmul precision

- **Bug class / root cause:** lossy snapshot of process-global numerical state. `src/image_correction/resources.py:410` saves two booleans; `resources.py:448` restores matmul by setting `allow_tf32`. Torch 2.14's setter also changes `float32_matmul_precision` to HIGH/HIGHEST. A prior MEDIUM state cannot be restored from its `True` boolean.
- **Reproduced, real Torch CPU:** `reports/restore-probe.txt`; exact probe:

```python
import torch
from image_correction.resources import read_tf32, torch_tf32_scope
torch.set_float32_matmul_precision("medium")
print(torch.get_float32_matmul_precision(), read_tf32(torch))
with torch_tf32_scope(torch, False):
    pass
print(read_tf32(torch))
print(torch.get_float32_matmul_precision())
```

- **Observed:** before: `medium`, `(True, True)`, MKLDNN matmul `bf16`. After: boolean pair still `(True, True)`, but `get_float32_matmul_precision()` raises a mixed-legacy/new-API `RuntimeError`. The CUDA setter has changed legacy MEDIUM to HIGH while MKLDNN retains BF16. Probe explicitly reset original `highest` afterward.
- **Expected:** successful or failed service work leaves the caller's complete prior precision state intact, with a usable precision API.
- **Minimal fix:** snapshot and restore the actual supported precision state, using a coherent API family for selected Torch. Preserve CPU/MKLDNN and inherited/per-operation precision semantics as well as CUDA/cuDNN flags. Add a real CPU MEDIUM baseline regression; boolean-only assertions cannot detect this defect.
- **Sibling sweep:** every common-scope caller, normal/failure exits, same-policy nesting/concurrency, first-user/last-user restoration and partial-application rollback. Existing highest/high boolean baselines pass; both boolean restore branches are lossy for MEDIUM. [Torch 2.14 Context setters](https://github.com/pytorch/pytorch/blob/v2.14.0/aten/src/ATen/Context.cpp) explain the reproduced state transition.

### F5 — P2: duplicate YAML precision declarations silently ignore user overrides

- **Bug class / root cause:** duplicated config keys survive last-value-wins YAML parsing. `configs/dev.yaml:513` repeats `allow_tf32`, `weights_variant` and `artifact_manifest_sha256` at lines 516-518. `config.py:6329` uses `yaml.safe_load`, so schema validation sees only the second values.
- **Reproduced:** read each affected YAML as text, replace only its first editor `allow_tf32: false` with `true`, then parse its `editor.local` section. The selected value remains false. A second probe validates the edited dev section with `LocalEditorSettings.model_validate`: true, none and an invalid first digest all silently retain the second declaration rather than honoring/refusing the edited input. No tracked YAML was edited. `reports/probes.txt` records the six-file sweep; `reports/config-probe.txt` records schema validation of all three overrides.
- **Exact minimal steps:** `text = Path('configs/dev.yaml').read_text(); text = text.replace('    allow_tf32: false', '    allow_tf32: true', 1); print(yaml.safe_load(text)['editor']['local']['allow_tf32'])` prints `False`.
- **Expected:** one authoritative declaration; a user override is honored or conflicting/invalid declarations are refused. **Observed:** a requested precision policy/variant/digest can be discarded before validation, contrary to the configuration audit gate.
- **Minimal fix:** remove repeated blocks in every sibling and add a duplicate-key/profile test at the actual YAML boundary, including aliased `local_services` entries. Prefer rejecting duplicate keys so conflicting configuration never silently validates.
- **Sibling sweep (each block repeats three keys; aliases expose the same physical duplicates twice):**

| File | First block | Second block |
|---|---:|---:|
| configs/dev.yaml | 513-515 | 516-518 |
| configs/external-editor.example.yaml | 177-179 | 180-182 |
| configs/flux2-klein-native-mask.example.yaml | 209-211 | 212-214 |
| configs/qwen-image-2-1.example.yaml | 220-222 | 223-225 |
| configs/r1-c06-three-route-evaluation.example.yaml | 235-237 | 238-240 |
| configs/r1-private-flux-evaluation.example.yaml | 308-310 | 311-313 |

### F6 — P2: SDXL bootstrap and concurrency qualification ignore selected artifact identity

- **Bug class / root cause:** newly configurable verifier arguments not propagated through old callers. `src/image_correction/cli.py:1189` and `editor_concurrency_smoke.py:393` call `verify_sdxl_inpaint_snapshot(paths)` or pass only `snapshot_path`. The new signature defaults to fp16, the canonical manifest and its approved digest, irrespective of `local.weights_variant`, `artifact_manifest_path` and `artifact_manifest_sha256`.
- **Reproduced boundary probe:** invoke `cli._editor_bootstrap` with `download=False`, `use_hf_token=False`, a labelled resolved-config double selecting SDXL `weights_variant='none'`, `artifact_manifest_path='./configs/custom-none.json'`, `artifact_manifest_sha256='a'*64`, and the standard snapshot path. Patch only the environment guard, settings loader and a recording verifier with the real signature defaults. `reports/bootstrap-probe.txt`: verifier receives **fp16 / canonical manifest / digest=None**; CLI returns **0 / artifact_verified=true**. No real artifact acquisition or model loading occurred.
- **Expected:** verify precisely the configured manifest/digest/variant, or refuse an unsupported setup operation. **Observed:** it verifies/claims success for a different artifact selection; a valid none snapshot is instead tested against the fp16 closure. Concurrency qualification likewise refuses a valid matching none/custom snapshot when it reaches this unchanged call.
- **Exact replay inputs/call:** `cli._editor_bootstrap(SimpleNamespace(config='configs/dev.yaml', project_root=str(ROOT), download=False, use_hf_token=False))`; settings loader returns `SimpleNamespace(project_paths=ProjectPaths(ROOT), settings=SimpleNamespace(editor=SimpleNamespace(local=LOCAL)))`; `LOCAL` contains the values above plus `deployment_mode='managed_local'`, `backend='sdxl_inpainting'`, and `model_snapshot_path=SDXL_INPAINT_MODEL_SNAPSHOT_PATH`. Recording verifier defaults are `weights_variant='fp16'`, `manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH`, `manifest_sha256=None`.
- **Minimal fix:** propagate all selected artifact settings through offline bootstrap and concurrency verification, and either implement selected-manifest acquisition or clearly refuse it before using the canonical downloader. Add strict argument assertions/non-default integration probes; loose `**_precision` test doubles currently swallow omissions.
- **Sibling sweep:** CLI offline default/alternate snapshot branches; CLI acquisition (`cli.py:1178`, `bootstrap_sdxl_inpaint_snapshot` still uses `_load_approved_manifest`); concurrency default/alternate paths (393/397); updated base smoke and managed-service/backend callers correctly pass the fields. Core verification itself does not fall back; these callers choose the wrong identity before it runs.

## Configuration audit review

Author rows are present. This table checks each row rather than accepting the inventory claim wholesale. Classes are the author's categories unless a residual explicitly disputes them.

| Changed value / config path | Validation / example | Override and refusal evidence | Review |
|---|---|---|---|
| SDXL dtype; editor.local/local_services.<id>.dtype | Canonical three-token enum, CPU F32; SDXL/dev/H200 profiles | strict loader 3 dtypes x 2 variants; alias/CPU refusal | Configurable; F2 hardware gap |
| FLUX dtype; same paths | BF16/F32, FP16 refused; FLUX example | family_nondefault; allowlist property; FP16 refusal | Configurable; F2 on direct loader, F5 example |
| Qwen dtype; same paths | BF16/F32, FP16 refused; Qwen example | Same family tests | Configurable; F2/F5 |
| SDXL weights_variant | fp16/none, explicit manifest equality; SDXL examples | strict loader, exact_manifest_variant, variant_never_falls_back, attack | Configurable; core identity tests pass, F5 text overrides, F6 callers |
| SDXL artifact_manifest_path / sha256 | Configured containment and 64-hex digest; SDXL profiles | alternate tiny fixture manifest; malformed digest, pin, hash, closure refusals | Configurable; F5 duplicate digest, F6 ignored selection |
| Approved manifest digest / weights_variant metadata | New metadata-bound digest, unchanged files/revision/sizes | real manifest inspection plus tiny manifest tests | Artifact-bound; legitimate artifact metadata pin change |
| SAM segmentation.allow_tf32 | Strict bool false; SAM/dev/H200/external profiles | sam_tf32_nondefault reaches adapter; strict refusal; scope/child tests | Configurable; F1/F3/F4 |
| Editor allow_tf32; local/local_services | Strict bool false; managed/external examples | family_nondefault; malformed values; strict loader/scope tests | Configurable; F3/F4/F5 |
| Managed embedding knowledge.embedding.allow_tf32 | Strict bool false, non-managed true refused; embedding/knowledge profiles | identity digest true/false; malformed bool; observed backend results | Configurable; F3/F4 shared scope |
| Existing family embedding dtype | Qwen three tokens; Gemma BF16/F32; existing defaults retained | family schema/refusal, backend F32 admission tests | Configurable; unchanged defaults verified; F2 sibling gap |
| Safetensors selected compute_dtype | Derives from editor dtype; selected package profiles | F32 descriptor/storage separation and budget refusal | Configurable; correct source proof; F2 loader |
| Materialized parameter widths | 2/4 floating bytes; 8 int64 counter; existing budgets | proof scaling and F32-before-loader refusal | Protocol-bound; proof tests pass |
| GGUF F32 expanded admission | Selected dtype + explicit RAM/VRAM/reserve | expanded-header count at exact boundary/over-budget | Configurable; conservative source estimate, no live fit; integer note below |
| Candidate/SAM execution evidence | Typed three matching strict flags; candidate optional backward field | observed flags/cast, bad flag set/mismatch, response extension | Protocol-bound; F1/F3; cast/client-retention notes below |
| WeeLLM exact selected hardware dtype | Resolver equality and selected GPU context | unchanged/substitution/missing-resolver tests | Safety-bound; F2 incomplete admission; wrong installed revision noted |
| EmbeddingRunIdentity.allow_tf32 | Required strict bool; digest includes value | true/false differ, missing old field refused | Protocol-bound; good staleness behavior |

Changed geometry, model/provider identity, worker counts, paths other than SDXL manifest selection, retry/deadline and lifecycle defaults are not introduced here. Stable selectors/schema keys are protocol-bound; stored BF16/GGUF/ConvRot identity is artifact-bound; CPU F32, Gemma FP16 refusal, normalization F32 and SDXL VAE upcast are safety-bound; synthetic fixtures are test-only. The hardcoded compute descriptor noted below is not an artifact precision invariant.

## Research evidence and non-blocking residuals

| Primary source / selected version | Independent finding / evidence class |
|---|---|
| [FLUX.2 Klein card](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B), installed Diffusers 0.41.0.dev0 `e0118ade2f60234c41bacf40330a7e2f61108849` | Card uses BF16. `pipeline_flux2_klein_inpaint.py:264,305,588,1080+` propagates text/latent dtype; no FP16-only execution gate. F32 support is source inference, not quality/fit qualification. No primary FP16 support established. |
| [Qwen Image 2.1 card](https://huggingface.co/Qwen/Qwen-Image-2.1), same installed Diffusers | Card uses BF16. `pipeline_qwenimage21.py:483,706,829` propagates selected embedding dtype and aligns decode to VAE. F32 source support; no live claim. |
| [SDXL card](https://huggingface.co/diffusers/stable-diffusion-xl-1.0-inpainting-0.1/raw/main/README.md), same Diffusers | FP16 variant and compute are separate args; installed pipeline 1687-1717 preserves force_upcast/decode/recast. `pipeline_utils.py` consumes `torch_dtype` and `variant`. Documentation/source. |
| [Qwen embedding card](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B), Transformers 5.17.0 `modeling_utils.py:4068` | FP16 card example and default-F32 route; BF16 stored weights. Loader uses `dtype`, retains torch_dtype compatibility. Existing defaults unchanged. Documentation/source. |
| [EmbeddingGemma 2 card](https://huggingface.co/google/embeddinggemma-2#4-numerical-precision) | Explicit BF16/F32, FP16 warning confirmed. Selected backend requires Transformers 5.19.0; canonical installed 5.17.0 does not qualify that runtime. No Gemma live/model API call. |
| [SAM card](https://huggingface.co/facebook/sam3), installed Transformers loader | BF16 examples are video; image loader dtype remains explicit/generic. TF32 assembly gap established separately. Documentation/source, not model execution. |
| Torch 2.14.0+cu130 installed `include/ATen/Context.h:499` and Python backend/CUDA source; [v2.14 Context.cpp](https://github.com/pytorch/pytorch/blob/v2.14.0/aten/src/ATen/Context.cpp) | Fresh default false/true confirmed; TORCH override startup true/true; setter and MEDIUM loss reproduced on CPU. Native BF16 check can exclude emulation. |
| WeeLLM installed 0.1.0 `direct_url.json` | Installed commit is **de0fa799329d24448fbdad65fcea57eaa6d653ba**, while this worktree selects **f9330d1edf9c93424ba156b278245f153abd6cf7** (`config.py:256`). Installed `_resolve_dtype` existence/signature and F32 behavior do not establish them at the selected revision. Two official-source fetch attempts for f933 failed; no install or pin change attempted. |

Non-blocking notes (P3 / limits, not additional failing findings):

- **Selected-version research:** N065/task use installed WeeLLM source as pinned-source evidence without recording its divergent commit. Recheck the selected f933 source/API; do not promote de0 observations to release evidence. Gemma's separately required runtime likewise remains unavailable here.
- **Precision sibling inventory:** `editor_model_packages.py:606` still hardcodes `compute_dtype=BFLOAT16` in the active FLUX GGUF descriptor/preflight; source-qualified F32 execution now has separate admission/config hashing. Pass the selected dtype into that descriptor or explicitly separate a historical BF16 qualification descriptor from active compute identity. Lines 669/683/703 are unsupported schema-only entries, not runnable loaders. `editor_package_identity.py` BF16 values describe stored safetensors identity and are artifact-bound; no `.half()` or other direct fixed model-load dtype was found outside the changed paths.
- **Cast evidence:** `local_editor.py:609` marks casts only for fp16 variants to another dtype. An unsuffixed F32 selection downcast to BF16/FP16 would still report `weights_cast=False`; record actual stored/component dtype or an honest unknown rather than deriving cast solely from the suffix selector. No real-model casting experiment run.
- **Retention:** managed Images Edit exposes `x_torch_execution_precision`, but `openai_images_editor.py` does not retain it in client candidate provenance. Managed embedding backend results contain execution_precision, but `managed_embeddings.py:650` consumes only vectors/token counts; the common scope logs the flags. Request-bound durable observed precision is therefore narrower than the backend-result/response evidence, while qualification/config identities do bind requested precision.
- **Tiny accounting sibling:** GGUF F32 expansion `editor_safetensors.py:957` multiplies every buffer by four, unlike the safetensors proof's eight-byte int64 counter. If FLUX component metadata includes `bn.num_batches_tracked`, its conservative full-closure estimate understates that buffer by four bytes. No practical OOM or live capacity claim established; keep integer storage width when reconciling the formulas.
- **Setup diagnostics:** all SDXL manifest/closure/missing/hash refusals collapse to the same `SdxlArtifactError` at `editor_artifacts.py:117`; conservative refusal works, but fixed non-sensitive reason codes would meet the requested precise setup diagnostics better.

Pre-mortem: all 29 summary IDs have an author disposition; DINO/N4 rows 1.3/2.4/5.2 are explicitly excluded, VAE numerical rows are source-only with live tests not_run. This is honest scope accounting. Existing tests cover canonical tokens, variants, both flags, serialized settings, budget widths and missing identity fields. Add tracked tests for configured-versus-response SAM identity, selected-GPU BF16 refusal on every route, fresh environment overrides, MEDIUM restoration, raw YAML duplicate overrides and bootstrap/qualifier selected artifact propagation; row existence alone did not cover those classes.

## Commands, results and evidence limits

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; metadata: pip 25.0.1, Torch 2.14.0+cu130, Diffusers 0.41.0.dev0, Transformers 5.17.0, WeeLLM 0.1.0. Imported `image_correction` was asserted to this worktree's `src/image_correction/__init__.py`, and to `src-copy` for mutants. Python user site and bytecode writes disabled.

```powershell
$reviewRoot = Join-Path (Get-Location) '.tmp/review-prec-sol'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = ((Join-Path (Get-Location) 'src') -replace '\\','/')
$env:TEMP = "$reviewRoot/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$reviewRoot/hypothesis"
$touched = @(git diff --name-only 4d3bee1 3312090 -- tests)
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -m pytest @touched tests/unit/test_evidence_hash_scopes.py -o "pythonpath=$env:PYTHONPATH" -o cache_dir="$reviewRoot/pytest-cache" --basetemp="$reviewRoot/basetemp" -n 2 --hypothesis-profile=explore -q
```

| Check | Actual result / retained report |
|---|---|
| 18 touched test files + hash-scope file, command above | **795 passed, 6 skipped**, 219.07 s; `reports/touched-tests.txt` |
| Skips | One Windows directory-symlink privilege case; one absent FLUX tokenizer; four absent Qwen processor cases. Two existing Starlette/AnyIO deprecation warnings. |
| Independent CPU/double probes | F1/F2/F4/F5/F6 reproduced (F2/F6 use labelled boundary doubles); F3 flags reproduced, driver consequence reasoned from primary sources; `reports/probes.txt`, `sam-control.txt`, `tf32-probe.txt`, `restore-probe.txt`, `config-probe.txt`, `bootstrap-probe.txt` |
| Copied-source mutant baseline | **7 passed**, 4.14 s; `reports/mutant-baseline.txt` |
| M1: remove manifest/configured variant equality | **Killed**, attack raises no longer occurred; `reports/M1.txt` |
| M2: F32 compute width 4 -> 2 | **Killed**, both family scaling assertions fail; `reports/M2.txt` |
| M3: force requested matmul policy false | **Killed**, true-policy readback fails; `reports/M3.txt` |
| Whitespace/Git read-only inspection | `git diff --check` exit 0; author bytes unmodified. Final status/cleanup below. |

Mutants ran sequentially with `PYTHONPATH` and `-o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-prec/.tmp/review-prec-sol/src-copy`, one worker, their own basetemps/cache. Baseline nodes: `test_r3_precision_attacks.py`, `test_r3_precision.py::test_safetensors_proof_float32_scales_and_keeps_stored_identity`, `test_r3_precision.py::test_tf32_applies_both_flags_and_restores_on_every_exit`. Exact mutant argv: `reports/mutants.json`. These sample the author's high-risk targets; no other mutants run.

**not_run:** Ruff/mypy (PM already clean, explicitly prohibited rerun); full suite/CI/owned-process suite (outside requested selection); native Linux; GPU/hardware probing, model loading, live SAM/editors/embeddings, VAE finite outputs, provider calls, fit/quality/performance and fresh release qualification. Author's eleven environment-failed owned-process cases remain failures in its handoff; this passing selection does not supersede them.

Stale scopes: author lists gemini-reference, FLUX/Qwen HTTP, served micro-batch/capacity-one, Qwen/FLUX/SDXL base and service scopes; embedding role/threshold/E3 identities and SAM provenance. Hash-scope closure tests pass. Existing file hashes/revisions in the SDXL manifest were preserved; the changed manifest digest binds added variant metadata. Historical evidence was not rebound. This is adequate CPU staleness disclosure, not live qualification.

## Cleanup and final workspace state

Automatic approval review rejected recursive deletion of `.tmp/review-prec-sol` as **blocked by policy**. No deletion occurred and no alternative deletion route was attempted. Read-only contained-tree inventory found **41,942,924 bytes**, 2,505 files, zero reparse points; space reclaimed: **0 bytes**. Basetemps, copied source, probe scripts and reports remain for PM-owned cleanup. The touched precision test also names `.tmp/r3prec/cpu-fixture` outside this review's ownership journal; that shared path was left untouched.

Final HEAD: `3312090a607540f33b2f3c63632d132264ab7c19`. Read-only `git diff 3312090 -- src configs tests` is empty. `git status --short` lists only untracked `tasks/R3_PREC_REVIEW_SOL.md` and the independently created `tasks/R3_PREC_REVIEW_CLAUDE.md`; the latter was not read or edited. No commit/push. Only this review file is my intended tracked change; PM inputs, canonical environment/model/evidence trees and other agents' scratch are preserved.
