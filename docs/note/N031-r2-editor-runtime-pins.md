# N031 R2 editor runtime pins: WeeLLM de0fa799 and Diffusers e0118ade

Status: installed and verified in the project Windows `.venv` on 2026-09-25 (R2 WP1). The evidence is installed-source inspection, import and signature checks, CPU tests and a throwaway CPU CI replica. No model was loaded, no GPU inference ran and Linux was not run. Owner: Claude (agent work under user delegation). Task: [R2 WP1](../../tasks/R2_WP1_DEPENDENCY_MIGRATION_TASK.md). Extends [N027](N027-configurable-editor-backends-flux-default.md).

Revised 2026-09-26 (R2 decision 39): the WeeLLM pin moved from the WP1 commit `df785ea5ed87` to `de0fa799329d`. The current-state statements below name the new commit. The reasons, the checks and the evidence consequences are in the [decision 39 addendum](#addendum-2026-09-26-weellm-de0fa799-r2-decision-39). Task: [R2 WeeLLM pin bump](../../tasks/R2_WEELLM_PIN_BUMP_TASK.md).

## Question and purpose

R2 needs a Diffusers build that exports the Qwen-Image-2.1 classes and `Flux2KleinInpaintPipeline`, plus a current WeeLLM with the new GGUF support. SDXL, SAM 3 and CPU CI must keep working. This note records the exact identities selected, why they were selected, how they were installed, the runtime gates that bind them, and the source changes that make earlier SDXL and FLUX evidence stale. WP2, WP3 and WP4 use it.

## Selected identities

| Package | Exact identity | Date (UTC) | Reason |
|---|---|---|---|
| WeeLLM | `git+https://github.com/Jit-Roy/WeeLLM.git@de0fa799329d24448fbdad65fcea57eaa6d653ba` (0.1.0) | 2026-09-25T09:58:09Z | `main` HEAD on 2026-09-26, selected by user decision 39. It is five commits after the WP1 pin `df785ea5ed87` (2026-09-24T14:27:38Z, `main` HEAD when WP1 researched it), which replaced `0a60b4d1335d` (2026-09-10). |
| Diffusers | `git+https://github.com/huggingface/diffusers.git@e0118ade2f60234c41bacf40330a7e2f61108849` (`0.41.0.dev0`) | 2026-09-24T03:03:09Z | The latest PyPI release is still 0.40.0 (`pip index versions diffusers`, 2026-09-25), and it lacks the Qwen-Image-2.1 classes. `e0118ade` was `main` when the WeeLLM pin was committed. Its `src/` tree is identical to the later `main` `4295ee3ec58e`, which changed documentation only. |
| huggingface_hub | 1.32.0 | PyPI | The minimum that satisfies both Diffusers (`>=1.32.0,<2.0`) and WeeLLM (`>=1.32.0`). 2.0.0 exists but is excluded by Diffusers. This also moves the foundation pin in `requirements.txt`. |
| torchao | 0.18.0 (`py3-none-any`) | PyPI | WeeLLM requires `>=0.18.0`. It is the latest release. |
| av | 18.1.0 (`cp311-abi3-win_amd64` on Windows) | PyPI | WeeLLM declares `av` without a version. Pinned so `pip check` stays clean. |
| peft | not installed | n/a | N027 listed it from the WeeLLM repository requirements file. It is not in the installed WeeLLM package metadata, WeeLLM does not import it, and it only serves LoRA, which is out of scope. |

Torch 2.14.0+cu130, TorchVision 0.29.0+cu130, Transformers 5.17.0, Accelerate 1.15.0, Safetensors 0.8.0 and GGUF 0.19.0 are unchanged.

Wheel SHA-256 values (under the ignored `wheelhouse/`):
- the Diffusers wheel built from the commit is `f98a49c90170435902e3e62893816ef8744a5eb2930aaec1e30b0af2c72c4bd5` (`wheelhouse/r2-wp1/`);
- the WeeLLM wheel built from `de0fa799` is `2d6b38e241d42a04b523feecadcb575d35ea12565bb1fa397eeced6d0632eaa3` (230,877 bytes, `wheelhouse/r2-weellm-de0fa799/`). It replaces the WP1 `df785ea5` wheel `3db1ef5a2756ee9abe588f119b8fbea996fb840729cb8835ff7b592c932bf656`;
- the binary wheels (hub `b0c7c805…c5c8`, torchao `5c2b4485…585e`, av `ea1480b7…87ff`) match the PyPI digests.

## Installation facts

- WeeLLM's metadata declares an unpinned `diffusers @ git+https://github.com/huggingface/diffusers`. pip cannot reconcile that with an exact commit URL for the same project. Install the editor profile first. Then install WeeLLM, `av` and `torchao` with `--no-deps --no-build-isolation`, and run `pip check`. That check passes because the pinned Diffusers satisfies the requirement's name.
- pip keeps an already installed VCS distribution whose version string is unchanged. Moving WeeLLM from `0a60b4d` to `df785ea5` with a plain install left `direct_url.json` at the old commit. You need `--force-reinstall --no-deps`, and you should always read `direct_url.json` back afterwards.
- Git builds use `--no-build-isolation` so the pinned `setuptools==84.0.0` from `requirements-dev.txt` builds them, with `TEMP`/`TMP` under `.tmp` and `PIP_CACHE_DIR` under `.cache/pip`.
- Install Diffusers and WeeLLM from their Git URL requirements, which needs network access or a warm project pip cache. Installing a built wheel file directly (for example from `wheelhouse/`) records an `archive_info` source instead of `vcs_info`. `runtime_pins.py` and the WeeLLM check then refuse it by design, and SDXL reports `setup_required` while FLUX reports `unsupported_runtime`. The check also refuses a lookalike or forked source URL, and a module imported from outside the verified distribution.
- pip caches the wheel it builds from a commit-pinned VCS URL. A later install reports `Using cached diffusers-0.41.0.dev0-py3-none-any.whl` and still records the VCS `direct_url.json`. A local test with a warm cache therefore does not prove that a clean CI runner can build the wheel. See the CI section.

## Runtime identity gates

`src/image_correction/runtime_pins.py` defines the artifact-bound constants and `verify_pinned_diffusers`, which checks three things:
- the distribution version is `0.41.0.dev0`;
- its PEP 610 `direct_url.json` is a `git` install of `github.com/huggingface/diffusers` at exactly `e0118ade…`, with `requested_revision` absent or equal to that commit;
- the imported module's `__version__` and `__file__` belong to that verified distribution.

The following call the gate:
- the SDXL loader, before `from_pretrained` (fails with `setup_required`);
- the FLUX loader, after the WeeLLM version check and before WeeLLM provenance (fails with `unsupported_runtime`);
- both smoke identity captures.

`config.WEELLM_REVISION` is `de0fa799329d…` (it was `df785ea5ed87…` from WP1 until decision 39). The FLUX and Qwen-Image-2.1 profiles must name exactly that value. The Qwen-Image-2.1 loader reuses the same provenance gate.

The runtime labels changed:
- SDXL: `diffusers-0.41.0.dev0-e0118ade2f60`.
- FLUX and Qwen-Image-2.1: `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`. WP1 introduced `weellm-0.1.0-df785ea5ed87-…` together with a `-private-evaluation` variant; the source no longer defines that variant.

The report schemas bind these labels as `Literal` values, so every SDXL and FLUX report produced on the old stack no longer validates as current evidence.

## Source changes that matter to adapters

Evidence comes from inspecting the Diffusers source (`git diff d035dcd7 e0118ade`, where `d035dcd7` is the v0.40.0 tag) and the WeeLLM source at the pinned commit.

- `models/transformers/transformer_flux2.py` is byte-identical between the two versions, so WP1 kept the FLUX tensor contract ID `flux2-klein-4b-distilled-diffusers-0.40.0-transformer-169-bfl-time-in-v1`. WP3 did review the tensor mapping again, because the WeeLLM key map changed (next bullets). It bumped the ID to `flux2-klein-4b-distilled-diffusers-0.41.0.dev0-transformer-169-bfl-weellm-flux2keymap-v2`.
- The only change in `pipeline_flux2_klein_inpaint.py` is device placement: inputs move to the execution device of the text encoder or VAE, and latents move back to the pipeline device. The per-sample reference-latent semantics recorded for 0.40.0 are unchanged in source. They are not live-verified.
- `pipeline_stable_diffusion_xl_inpaint.py` now sends text-encoder input IDs to that encoder's execution device. This affects the model CPU offload path used by the SDXL adapter, so WP2 must re-qualify SDXL.
- `auto_pipeline.py` adds mappings, `single_file_model.py` adds a `QwenImage21Transformer2DModel` single-file converter, and GGUF `utils.py` only adds a user agent to the optional remote `kernels` download. The `kernels` package is not installed, so that path stays inactive.
- `Flux2KleinInpaintPipeline.__call__` accepts `image`, `mask_image` and `image_reference`. `QwenImage21Pipeline.__call__` accepts `image` and has no `mask_image` parameter (signature dump in `runs/r2-wp1/09-verify-imports.json`).
- WeeLLM `df785ea5` selects `Flux2KeyMap` for the local Klein Q4_K_M GGUF (`general.architecture = flux`, 149 tensors). That key map maps BFL `time_in.*` directly to `time_guidance_embed.timestep_embedder.*`, as shown by a header-only probe in `runs/r2-wp1/10-flux-keymap-probe.json`. The project's exact `time_in` alias bridge in `flux2_editor.py`, which was written for `0a60b4d`, will find no alias and fail closed with `unsupported_runtime`. WP3 must re-qualify the adapter on this revision rather than keep the old bridge.
- WP3 result (2026-09-25): a header-only probe over the local Q4_K_M GGUF produced `runs/r2-wp3-keymap/keymap-probe.json` (SHA-256 `39abe973…cb0e6`). It found 149 GGUF tensors mapping to 169 target parameters with an exact cover: no missing, extra, duplicate or unmapped names and no shape mismatches. The difference comes from fused tensors that WeeLLM splits by `slice_info=(index, total)` along dimension 0. The bridge was removed. The loader now verifies this cover before compute from the pinned `GGUFSeeker._tensor_meta`/`weight_map`/`keymap_cls` metadata: key map `Flux2KeyMap`, 169 exact names and shapes, complete split groups, a weight map equal to the metadata, and every header tensor consumed exactly once. Silently overwritten duplicate targets are caught by the consumed-name check. `runs/r2-wp3-keymap/verifier-probe.json` (SHA-256 `49b23518…fe3b`) records the verifier passing on the real file and a negative control that fails with `unsupported_runtime`. The live base, service and HTTP qualifications on this revision passed (see [editors](../editors.md#flux2-klein-managed-route)).
- With torchao installed, touching any Diffusers pipeline imports `diffusers.quantizers.torchao.torchao_quantizer`. That import:
  - loads torchao;
  - calls `torch.serialization.add_safe_globals` for the unsigned integer dtypes;
  - logs "Unable to import `torchao` Tensor objects", because torchao 0.18 moved those classes;
  - emits torch `_pytree` deprecation warnings.

  This happens in every process that uses the shared `.venv`, SDXL included. The project loads only safetensors and GGUF with `use_safetensors=True`, so the extra `torch.load` allow-list entries are not exercised. The import time and log noise still count as a cold-start cost for WP2.
- At WP1 time, `QWEN21_WEELLM_REVISION = "d833211e…"` in `qwen21_artifacts.py` was unused code from the N016 plan and stale relative to this pin. R2 WP4 removed it (commit `cfca8a0`). The Qwen-Image-2.1 loader now reuses the FLUX `_verify_weellm_provenance` gate and `config.WEELLM_REVISION`. `tests/unit/test_weellm_runtime_pin.py` (decision 39) guards both facts and rejects any superseded full commit in `src/image_correction`.

## CI install

pip 25.0.1 applies `--only-binary=:all:` only to index candidates, in `index/package_finder.py` and the build-environment options. A direct VCS requirement is therefore cloned and built even under that flag. Diffusers has no `[build-system]` table. With build isolation, pip would fetch a floating setuptools, so `.github/workflows/cpu-ci.yml` now installs the editor profile with `--only-binary=:all: --no-build-isolation`, and the pinned setuptools 84.0.0 builds the commit.

A local Windows replica copied the Git-tracked and new files, excluding ignored files, into `.tmp/r2-wp1/ci-root`. It created that root's own `.venv` from the base Python 3.12.10 and ran the CI steps: CPU Torch 2.14.0+cpu from the PyTorch index, `requirements-dev.txt`, then the new editor command with `--no-cache-dir`, so it had to clone and build as a clean runner would. It then ran `-e .`, `pip check`, the full pytest suite with coverage, compileall and the rule sync. All steps passed: 2,715 passed, 18 skipped, 85.37% branch-aware coverage. The log is `runs/r2-wp1/11-ci-replica.log`.

In that CPU environment `diffusers.QwenImage21Pipeline` resolves to a dummy placeholder because CI installs no Transformers. The real class import is proven only in the project `.venv`.

The rebuilt wheel had the same size as the first build but a different SHA-256, `552b4884…c5ec`, so these builds are not byte-reproducible. The runtime gate therefore binds the commit, not a wheel hash.

An earlier replica placed its venv at `.tmp/r2-wp1/ci-venv`. It failed nine CLI and SAM worker tests only because those code paths require `sys.prefix == <root>/.venv`. That log is kept as `11a-ci-replica-wrong-venv-location.log`. The Ubuntu job was not run.

## Rollback

With `TEMP`, `TMP` and `PIP_CACHE_DIR` set under the project root:

```powershell
.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall diffusers==0.40.0 huggingface-hub==1.31.0
.venv\Scripts\python.exe -m pip install --no-deps --force-reinstall --no-build-isolation "weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@0a60b4d1335d4d79f11bc56d6c17d36be068dc5a"
.venv\Scripts\python.exe -m pip uninstall -y torchao av
.venv\Scripts\python.exe -m pip check
```

Then restore the changed source, test, profile and requirement files from Git. Compare `pip freeze --all` with `runs/r2-baseline/pip-freeze.txt`. The only expected difference is the editable-install line.

## Validation still required

- WP2 must re-qualify SDXL and SAM 3 live on this stack.
- WP3 re-qualified FLUX.2 Klein on WeeLLM `df785ea5` on Windows (done 2026-09-25); Linux FLUX live qualification remains `not_run`.
- WP4 must re-derive its WeeLLM and Qwen-Image-2.1 identity.
- The Ubuntu CPU CI job has not been run. Linux wheel resolution for `av` and `torchao` has not been run.
- No GPU, model-load or image-quality claim follows from this note.
- After decision 39, FLUX.2 Klein and Qwen-Image-2.1 need live re-qualification on WeeLLM `de0fa799` (see the addendum).

## Addendum 2026-09-26: WeeLLM de0fa799 (R2 decision 39)

Status: installed in the project Windows `.venv` and checked on CPU only. No GPU compute ran. The only models built were meta-device models for header checks. Nothing was downloaded apart from the WeeLLM Git source, and Linux was not run. Owner: Claude (agent work under user delegation). Task: [R2 WeeLLM pin bump](../../tasks/R2_WEELLM_PIN_BUMP_TASK.md).

### Upstream change

`gh api repos/Jit-Roy/WeeLLM/compare/df785ea5ed87…main` on 2026-09-26 returned `status=ahead`, five commits ahead and none behind:
- `e32c669f` (07:19:10Z);
- `1df39477`;
- `0a1b0aef`;
- `d23cfb06`;
- `de0fa799` (09:58:09Z, documentation only).

All five commits date from 2026-09-25 and change only the README, the MiniMax H3 video pipeline and its VAE, and `weellm/io/utils.py`.

A comparison of the two installed distributions found:
- 88 files in each, 85 of them byte-identical;
- three changed files, none added and none removed;
- the same version (0.1.0) and the same `Requires-Dist` list.

The changed files:
- `weellm/io/utils.py::resolve_model_path`: a `model_index.json` component check changed from `len(value) == 2` to `len(value) >= 2`. The line runs only after `snapshot_download` has fetched `model_index.json`, and that happens only when the given path is not an existing local directory. The project calls `WeeImageToImagePipeline.from_pretrained`, which reaches `resolve_model_path` through `weebasepipeline.py`. It passes a verified project-local component directory with `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` and `DIFFUSERS_OFFLINE` set, so the function returns in its local-directory branch before the changed line.
- `weellm/models/vaes/autoencoder_kl_minimax_h3.py`: the MiniMax H3 VAE decode now compiles each block with `torch.compile(mode="default", dynamic=True)`. Inside its decode path (`AutoencoderKLMiniMaxH3Streamer._stream_decode`) it also sets the process-global `torch._dynamo.config.suppress_errors = True`. The package imports this module whenever `weellm` is imported (`weellm/__init__.py` imports `AutoencoderKLMiniMaxH3Streamer`), but the project never calls the decode path that sets the flag. An import smoke of the project's image path, which imports `weellm`, showed the flag still `False`. A future route that runs MiniMax in the same process would change that flag for the whole process.
- `weellm/pipelines/video/adapters/minimax_h3_modular_pipeline.py`: download skip-components and in-place FFN memory changes, used only for video.

Every WeeLLM module the project uses is byte-identical:
- the key maps: `Flux2KeyMap`, `QwenImage21KeyMap`, the Qwen3-VL GGUF key map and the key-map selection packages;
- the GGUF seeker and dequantizer;
- ConvRot `comfy_dequant.py` and the safetensors seekers;
- `memory.py` and `seeker.py`;
- the transformer, text-encoder (including Qwen3-VL) and VAE streamers;
- `WeeImageToImagePipeline`, `WeeBasePipeline` and the package `__init__`.

The VRAM and RAM budget handling therefore did not change. No behavior the project depends on changed, so no adapter was changed.

### Installation

All temporary, cache, build and wheel paths were under the project: `TEMP`, `TMP`, `TMPDIR`, `PIP_CACHE_DIR` and `PIP_BUILD_TRACKER`. The steps were:
1. `pip wheel --no-deps --no-build-isolation` built the wheel from the Git URL into `wheelhouse/r2-weellm-de0fa799/`.
2. `pip install --no-deps --force-reinstall --no-build-isolation "weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@de0fa799329d24448fbdad65fcea57eaa6d653ba"` installed it. pip used the wheel it had cached under `.cache/pip/wheels/` for that commit.
3. Reading `direct_url.json` back showed a `git` install of `https://github.com/Jit-Roy/WeeLLM.git`, with `commit_id` and `requested_revision` both `de0fa799329d…`.
4. `pip check` reported no broken requirements.

The wheel SHA-256 is recorded in the identities section above. As in WP1, VCS wheel builds are not byte-reproducible, so the gate binds the commit, not the hash.

### CPU checks on the new build

The header-only checks ran with CUDA hidden. Every model was built on the meta device. The files were read through their headers, plus the bounded `*.comfy_quant` marker bytes. The scratch output, which is not `runs/` evidence, is `.tmp/weellm-bump/header-probes.json`.

FLUX.2 Klein Q4_K_M:
- `Flux2KeyMap` maps 149 GGUF tensors to 169 target parameters with an exact cover;
- `time_in.*` maps to `time_guidance_embed.timestep_embedder.linear_{1,2}.weight`;
- the expected key-set SHA-256 `85e31406…a25f` equals the WP3 value;
- the shipped `_verify_flux2_klein_gguf_coverage` passes;
- a negative control with one tensor removed fails with `unsupported_runtime`.

Qwen-Image-2.1 (`prove_qwen21_closure`), all equal to [N033](N033-qwen21-weellm-runtime-closure.md):
- the transformer covers 297 of 297 parameters through `QwenImage21KeyMap`: Q4_K 165, Q6_K 64, BF16 68, no split tensors;
- the text encoder expects 750 parameters and loads 748; the unused two are `lm_head.weight` and `model.language_model.norm.weight`;
- there are 254 int8 tensorwise ConvRot weights with group size 256;
- the VAE covers 238 of 238;
- the shipped `_verify_transformer_coverage` passes, and its negative control is rejected.

### Changed identities and gates

These moved to `de0fa799`:
- `requirements-flux-private-eval.txt`;
- `config.WEELLM_REVISION`;
- `FLUX2_RUNTIME_REVISION` and the `Flux2RuntimeRevision` `Literal`, now `weellm-0.1.0-de0fa799329d-diffusers-0.41.0.dev0-e0118ade2f60`, and `QWEN21_RUNTIME_REVISION`, which aliases it;
- the FLUX descriptor label in `editor_model_packages.py`;
- in the profiles, every `weellm_revision` and every served Images Edit route `runtime_revision: weellm:<commit>`.

Diffusers, Torch and every other pin are unchanged. The profile validators and the provenance gate refuse `df785ea5` and every earlier commit. Tests exercise each refusal.

An Images Edit route's `runtime_revision` label is operator-declared, and the route's capability evidence must carry the same label. Evidence alone cannot catch a profile and its evidence that both name a superseded build.

Following the PM ruling on this finding (a PM decision pending user review, fail-closed), profile loading now also refuses any route label with the `weellm:` prefix other than exactly `weellm:<config.WEELLM_REVISION>`:
- The rule lives in `config.validate_weellm_runtime_label`. It covers `OpenAIImagesEditorSettings.runtime_revision` and an external project-editor route's `expected_runtime_revision`.
- The prefix is compared without case, so `WeeLLM:<commit>` is refused as well.
- Other prefixes, such as `diffusers:`, `v0.30.0rc1:` and `main:`, and labels without a prefix keep their own checks.
- A label that names WeeLLM without the colon prefix, such as `weellm-0.1.0-<commit>-…`, is outside the rule.

`tests/unit/test_weellm_runtime_pin.py` covers the rule, and the tracked-profile scan remains as a second guard.

### Evidence consequences

No live evidence exists on `de0fa799`. Nothing under `runs/` was edited.

The report schemas bind the runtime label as a `Literal`. The following profile-bound reports now fail validation, on `runtime_revision` only:
- FLUX: `r2-wp5-flux-base-v2`, `r2-wp5-flux-base-reference-v2`, `r2-wp4-flux-service`, `r2-wp4-flux-service-reference`, `r2-wp4-flux-http-dev-v2`, `r2-wp4-flux-http-eval-v2` and `r2-wp4-flux-http-reference-v2`;
- Qwen-Image-2.1: `r2-wp4-qwen-base-v3`, `r2-wp4-qwen-base-reference-v2`, `r2-wp4-qwen-service-v3`, `r2-wp4-qwen-service-reference-v2`, `r2-wp4-qwen-http-dev-v2` and `r2-wp4-qwen-http-reference-v3`.

The implementation hash scopes cover changed files too, so those reports are stale by hash as well:
- `flux2_private_http` and `qwen21_qualification` hash `config.py` and `flux2_editor.py`;
- `qwen21_qualification` also hashes `runtime_pins.py`;
- the FLUX smoke, service-concurrency and reference-smoke scopes hash `flux2_editor.py`.

In total, 74 JSON files across the R2 WP3, WP4, WP5 and WP11-live FLUX and Qwen runs carry the old label.

The SDXL reports still parse, and this change does not stale them by hash. R2 WP12-A2 had already made them stale.

The served Images Edit capability evidence under `runs/capability-evidence/` does not exist yet. R2 WP12-B must produce it on this runtime, with `weellm:de0fa799…` route labels.

### Rollback

1. Run `pip install --no-deps --force-reinstall --no-build-isolation "weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@df785ea5ed87b6bc3ef070e528ce1442157b9e35"`, with the project-local temporary and cache variables set.
2. Restore the changed source, test, profile, requirement and documentation files from Git.
3. Restore the ignored local profiles from `.tmp/weellm-bump/local-backup/`.
4. Read `direct_url.json` back and run `pip check`.

### Still required

- Live re-qualification of FLUX.2 Klein and Qwen-Image-2.1 on `de0fa799`: base, service, HTTP and served Images Edit.
- A clean-runner Linux install of this commit.
- No GPU, quality or performance claim follows from this addendum.

## Index update

Row N031 added to [README.md](README.md) and revised for decision 39 on 2026-09-26.
