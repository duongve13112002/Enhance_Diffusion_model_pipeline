# N062: N4 archive CPU pilot implementation evidence

Owner: R3-P implementer. Date: 2026-10-08. Status: CPU contracts tested;
pretrained DINO inference and archive scores **not_run**. Decisions 170a/173.

## Question and purpose

Implement revision-2 DINO/MS diagnostics with protected patch assignment,
verified local weights and generic immutable archive ingestion. Definitions,
freeze, audit and commands are owned by the
[task handoff](../../tasks/R3_BOUNDED_DRIFT_TASK.md#n4-pilot-option-b).

## Sources and evidence

| Source/version, inspected 2026-10-08 | Finding | Evidence class |
|---|---|---|
| Accepted [revision 2](../../tasks/R3_N4_PREREGISTRATION_DRAFT.md), both Gemini reviews and metric options | DINO patch cosine/maxima; conditional protected-crop MS; global nearest-rank quantiles. Archive option has no fitted gate or confirmation result. Paper/licence links and weight hash reused from reviewed draft, not fresh metadata verification. | Reviewed specification/reused research |
| Canonical `.venv/Lib/site-packages/transformers/models/dinov2/modeling_dinov2.py`, 5.17.0, lines 433-476; inspected signature | `forward(pixel_values, bool_masked_pos=None, **kwargs)` returns `BaseModelOutputWithPooling`; final layernorm precedes `last_hidden_state`. Exclude CLS, select eval/CPU/FP32/eager, no processor resize/crop, local-files-only safetensors. | Installed source, no pretrained inference |
| Canonical `.venv/Lib/site-packages/pytorch_msssim/ssim.py`, 1.0.0, lines 164-240; inspected signature | Explicit range/window/sigma/weights/K; five-scale side assertion >160 at window 11; nonnegative terms, parity pooling, per-image result. | Source plus real CPU library calculation on generated pixels |
| `model_artifacts.py`, `paths.py`, current base commit | `verify` checks marker, complete file set, size/hash; `ensure` is separate explicit acquisition. Downloader scopes Hub/Xet/temp caches into project root. Bind parsed manifest to sealed bytes. | Source and synthetic byte-closure tests |
| Canonical package metadata | Python 3.12.10; pip 25.0.1; torch 2.14.0+cu130, transformers 5.17.0, NumPy 2.5.3, Pillow 12.3.0, pytorch-msssim 1.0.0. No installation; CUDA wheel used on CPU only. | Current metadata |
| HF pinned revision API via web and sandbox HTTP | Both access attempts failed; exact sizes and companion hashes unavailable. Null manifest entries refuse before acquisition/load. Draft's advertised weight hash is retained; no local artifact verification claimed. | Failed read-only metadata access |

## Findings and limitations

Patch-local doubles verify mathematics and direct mask exclusion. They do not
prove DINO attention ignores inside edits or that learned distances respond
monotonically to arbitrary image perturbations. MS library tests cover generated
CPU pixels only. The archive has 36 roles, 27 raw identities, five sources and
three bads; no new questions, labels, thresholds or independent test pool exist.

## Decision impact and validation still required

Use the isolated evaluation profile and prospective CPU requirements file.
Do not change production preservation profiles or SDXL seam acceptance.
PM must fill manifest metadata, bootstrap weights, seal artifact/profile digests
and resume the one CPU archive run. Learned feasibility, semantic sensitivity,
CPU timing/RSS, GPU/quality/E2E/CI and Linux acceptance remain not_run.
See [decision entry](../../implementation-notes.md#n4-archive-pilot-build-stage-2026-10-08).
