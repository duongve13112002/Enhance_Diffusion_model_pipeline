# N031 R2 editor runtime pins: WeeLLM df785ea5 and Diffusers e0118ade

Status: installed and verified in the project Windows `.venv` on 2026-09-25 (R2 WP1). The evidence is installed-source inspection, import and signature checks, CPU tests and a throwaway CPU CI replica. No model was loaded, no GPU inference ran and Linux was not run. Owner: Claude (agent work under user delegation). Task: [R2 WP1](../../tasks/R2_WP1_DEPENDENCY_MIGRATION_TASK.md). Extends [N027](N027-configurable-editor-backends-flux-default.md).

## Question and purpose

R2 needs a Diffusers build that exports the Qwen-Image-2.1 classes and `Flux2KleinInpaintPipeline`, plus a current WeeLLM with the new GGUF support. SDXL, SAM 3 and CPU CI must keep working. This note records the exact identities selected, why they were selected, how they were installed, the runtime gates that bind them, and the source changes that make earlier SDXL and FLUX evidence stale. WP2, WP3 and WP4 use it.

## Selected identities

| Package | Exact identity | Date (UTC) | Reason |
|---|---|---|---|
| WeeLLM | `git+https://github.com/Jit-Roy/WeeLLM.git@df785ea5ed87b6bc3ef070e528ce1442157b9e35` (0.1.0) | 2026-09-24T14:27:38Z | `main` HEAD when researched. Replaces `0a60b4d1335d` (2026-09-10). |
| Diffusers | `git+https://github.com/huggingface/diffusers.git@e0118ade2f60234c41bacf40330a7e2f61108849` (`0.41.0.dev0`) | 2026-09-24T03:03:09Z | The latest PyPI release is still 0.40.0 (`pip index versions diffusers`, 2026-09-25), and it lacks the Qwen-Image-2.1 classes. `e0118ade` was `main` when the WeeLLM pin was committed. Its `src/` tree is identical to the later `main` `4295ee3ec58e`, which changed documentation only. |
| huggingface_hub | 1.32.0 | PyPI | The minimum that satisfies both Diffusers (`>=1.32.0,<2.0`) and WeeLLM (`>=1.32.0`). 2.0.0 exists but is excluded by Diffusers. This also moves the foundation pin in `requirements.txt`. |
| torchao | 0.18.0 (`py3-none-any`) | PyPI | WeeLLM requires `>=0.18.0`. It is the latest release. |
| av | 18.1.0 (`cp311-abi3-win_amd64` on Windows) | PyPI | WeeLLM declares `av` without a version. Pinned so `pip check` stays clean. |
| peft | not installed | n/a | N027 listed it from the WeeLLM repository requirements file. It is not in the installed WeeLLM package metadata, WeeLLM does not import it, and it only serves LoRA, which is out of scope. |

Torch 2.14.0+cu130, TorchVision 0.29.0+cu130, Transformers 5.17.0, Accelerate 1.15.0, Safetensors 0.8.0 and GGUF 0.19.0 are unchanged.

Wheel SHA-256 values (`wheelhouse/r2-wp1/`, ignored):
- the Diffusers wheel built from the commit is `f98a49c90170435902e3e62893816ef8744a5eb2930aaec1e30b0af2c72c4bd5`;
- the WeeLLM wheel is `3db1ef5a2756ee9abe588f119b8fbea996fb840729cb8835ff7b592c932bf656`;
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

`config.WEELLM_REVISION` is `df785ea5ed87…`, and the FLUX profiles must name exactly that value.

The runtime labels changed:
- SDXL: `diffusers-0.41.0.dev0-e0118ade2f60`.
- FLUX: `weellm-0.1.0-df785ea5ed87-diffusers-0.41.0.dev0-e0118ade2f60[-private-evaluation]`.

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
- `QWEN21_WEELLM_REVISION = "d833211e…"` in `qwen21_artifacts.py` is WP4 code that nothing uses. It was left unchanged, as the brief requires, and is stale relative to this pin.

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

## Index update

Row N031 added to [README.md](README.md).
