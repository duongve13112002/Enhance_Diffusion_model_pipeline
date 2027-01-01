> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 WeeLLM pin bump to f9330d1 (user decision 158)

## Task brief

- **Task name:** R3-WEELLM-BUMP. **Role:** AI Engineer and DevOps.
- **Assignment:** Claude Code, Opus 5.5, `opus-implementer-xhigh`. Tier 3, attempt 1, Claude-only mode (Codex is unavailable until 2026-10-10).
- **Difficulty and effort:** hard. Effort xhigh: the pin is bound into the provenance gates, the profile validators, the report `Literal`s and the evidence hash scopes, so a mistake silently breaks the qualified FLUX.2 Klein and Qwen-Image-2.1 routes.
- **Skills:** `config-audit`, `handoff-report`.
- **Branch and worktree:** `r3-weellm-bump-20261006` at `.tmp/worktrees/r3-weellm-bump`, base `91177c5`.
- **User decision 158 (2026-10-06):**
  - R2 keeps `de0fa799329d24448fbdad65fcea57eaa6d653ba`. R3 moves to upstream `main` HEAD `f9330d1` (2026-10-01, "Implementing Auto Lora downloading logic From huggingface"); resolve and record the full 40-character SHA.
  - Installing `triton-windows` into the project `.venv` is approved, because WeeLLM now declares `triton-windows; sys_platform == 'win32'` and `triton; sys_platform == 'linux'`.
  - After the bump, FLUX Klein and Qwen-Image-2.1 are requalified on the GPU in the R3 batch.
- **Precedent:** [R2_WEELLM_PIN_BUMP_TASK.md](R2_WEELLM_PIN_BUMP_TASK.md) (decision 39). Reuse its site list, its rulings and its "must not be repeated" items. [N031](../docs/note/N031-r2-editor-runtime-pins.md) and its decision-39 addendum.
- **Current status:** PLANNING.

### Two phases (the shared `.venv` constraint)

Other agents are running tests from the shared canonical `.venv`, and `main` still binds `de0fa799` at runtime through the PEP 610 provenance gates (`runtime_pins.py`, `flux2_editor._verify_weellm_provenance`, `images_edit_served_evidence.py:638`). The installed package therefore must NOT change during this task.

- **Phase 1 (this attempt, CPU, no install).**
  - Research.
  - Source changes, profiles, tests and docs in the worktree.
  - The exact install commands, written as a script under `scripts/` or the task file. The PM runs them later.
  - Tests that do not need the new installed distribution.
  - Mark tests that read the installed distribution as `not_run (phase 2)`.
- **Phase 2 (PM, at the R3 batch integration, after the user-approved install):**
  - Install WeeLLM `f9330d1` with `--no-deps --no-build-isolation --force-reinstall`, plus a pinned `triton-windows`.
  - Read `direct_url.json` back, record the wheel SHA-256, and run `pip check`.
  - Run the phase-2 tests and the header-only closure checks, then the GPU requalification.

### Research required before code (the research gate)

Record a `Research evidence` table (source and commit, raw or summary, finding, class) before the first code change. Read the upstream source raw at both commits from a project-local clone under `<worktree>/.tmp/weellm-src/`; set git and any caches inside the project. The PM's comparison is `gh api repos/Jit-Roy/WeeLLM/compare/de0fa799...main`: ahead 17, behind 0, 23 files. The PM saved it at `.tmp/weellm-compare.json` in the main checkout (read-only).

1. **GGUF keymaps (highest risk).** `qwen21_component_mapping.py:330` imports `weellm.io.ggufs.keymaps`. Upstream refactored `keymaps/__init__.py` (+125 −101), added `keymaps/transformers/qwen_image.py`, and made `LongCatKeyMap` return tuples.
   - Prove whether every symbol, signature and return shape our Qwen-Image-2.1 mapping and the FLUX `Flux2KeyMap` path use is unchanged.
   - Check whether the new `qwen_image` keymap changes which map is selected for our artifacts.
   - Also check the changes to `gguf_dequant.py` and `gguf_seek.py`.
2. **Memory and offload.**
   - `weellm/io/memory.py`: `evict_module` no longer moves buffers to meta.
   - `qwen2_5_vl_for_conditional_generation.py`: the edit model no longer calls `_offload_visual_after_forward()`. Is this the text encoder that our Qwen-Image-2.1 route loads?
   - `weebasepipeline.py`: the VAE-decode defrag resets `_resident_loaded`, and pre-Ampere GPUs now disable flash SDP instead of xformers. Read the dev GPU compute capability from existing evidence; do not run a GPU.
   - Our code reads `_weellm_streamer` (`flux2_editor.py:437, 875`; `qwen21_editor.py:515, 1043, 1094, 1110`). Determine the expected VRAM and RAM effect on the 8 GB dev profile and on our lifecycle and shutdown code. State which resource-envelope evidence must be remeasured.
3. **LoRA.** `from_pretrained` pops `lora_weights` and `lora_scale` and may call `hf_hub_download` into the global HF cache.
   - Prove that our call sites never pass these keys.
   - Decide whether a guard test is needed to keep the global cache untouched.
4. **Dependencies.**
   - `huggingface_hub>=1.32.0,<2.0.0` (we pin 1.32.0).
   - `triton-windows` and `triton`: pick a `triton-windows` version compatible with torch `2.14.0+cu130` from the project's PyPI metadata, by reading only, without installing.
   - Check whether `torch` on Linux already brings `triton`.
   - Record whether the FLUX and Qwen paths import triton at all.
5. **Install mechanics.** Can a clean runner build `f9330d1`? Is the pip wheel cache key different? Does the Dockerfile, which installs `requirements-flux-private-eval.txt`, need a triton line?

If the upstream diff changes behaviour the project depends on in a way that cannot be handled by a pin, a guard or a documented requalification, stop and report instead of adapting.

### Scope (phase 1)

- Update every pin and label site from the R2 precedent:
  - `config.WEELLM_REVISION` and the runtime-label validator;
  - `requirements-flux-private-eval.txt`, with a pinned triton line using platform markers;
  - the FLUX and Qwen runtime-label `Literal`s;
  - `editor_model_packages.py`;
  - `configs/dev.yaml` and every tracked example profile that names the revision.
- Ignored local profiles: write a backup-first patch script for the PM. Do not run it on files outside the worktree.
- Tests:
  - `tests/unit/test_weellm_runtime_pin.py` must reject `de0fa799` as superseded;
  - restoring the old pin at any site fails a test;
  - a non-`weellm:` label still loads.
- Docs:
  - an N031 addendum (decision 158) with the research findings and the stale-evidence list;
  - `docs/dependencies-and-environments.md`;
  - the Dockerfile comment, if needed.
- Never edit `runs/`. List exactly which bound evidence becomes stale, using the composition and binding checkers in a read-only dry analysis. Classify each item as must-requalify on GPU or CPU-rebindable.

### Configuration impact

- The WeeLLM commit and the triton pin are artifact-bound dependency identities, not operator settings.
- Profile fields that carry `weellm_revision` or `weellm:` runtime labels: `src/image_correction/config.py` schema; `configs/dev.yaml`, `configs/linux-h200.yaml` and the example profiles under `configs/`.
- No new user setting is expected. If the research shows that one is needed (for example an attention backend switch on pre-Ampere GPUs), it must be validated, appear in every profile, have an override test, and be reported in the handoff.

### Acceptance criteria

1. The Research evidence table covers questions 1-5, with commit-pinned raw reads for every claim about code we call.
2. Delta tests pass in the worktree (at most `-n 2`); the phase-2 tests are listed precisely.
3. flake8, ruff check, ruff format --check and mypy are clean on the CI scope.
4. 3-10 targeted mutants on the changed pin and gate lines are killed, run on a copy with `-o pythonpath=<copy>/src` and an import-origin assertion.
5. Handoff contents:
   - the phase-2 command script;
   - the stale-evidence list;
   - the Configuration audit with literal classes;
   - the not_run items;
   - the four labels.

### Constraints and security cautions

- **Workspace and environment.**
  - Work only in this worktree. The main checkout and other worktrees are read-only.
  - Use the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Run pytest with `-o pythonpath=<worktree>/src`, `--no-cov -p no:cacheprovider`, and `--basetemp` with TEMP/TMP under `<worktree>/.tmp/`.
- **Forbidden actions.**
  - No pip install, uninstall or download into `.venv`.
  - No GPU, model calls or commits.
  - Never run the full suite.
  - Network is allowed only for a read-only `git clone` or `fetch` of `https://github.com/Jit-Roy/WeeLLM` and read-only PyPI metadata, with every cache kept inside `<worktree>/.tmp/`.
- **Secrets.** Never open, list or print `.secrets/`.
- **Processes.** Do not kill processes you did not start.

### Handoff

Append "Attempt 1" here, then delete your `.tmp/` scratch except the small reports you cite.

### What must not be repeated

- A plain reinstall that leaves `direct_url.json` at the old commit.
- Treating a cached wheel as proof that a clean runner can build the commit.
- Reusing `de0fa799` live evidence as proof for `f9330d1`.

## Attempt 1 (Claude Code, Opus 5.5, `opus-implementer-xhigh`, 2026-10-06)

### Research evidence

Recorded before the first code change.

- **Clone.** `.tmp/weellm-src/` is a no-checkout clone of `https://github.com/Jit-Roy/WeeLLM`, read-only, with its Git state inside the worktree.
- **Raw reads.** Every raw read is `git show <commit>:<path>`, `git diff <old> <new>` or `git grep` at the full SHAs `de0fa799329d24448fbdad65fcea57eaa6d653ba` (old) and `f9330d1edf9c93424ba156b278245f153abd6cf7` (new).
- **Probes.** The scratch probes live in `.tmp/r3wb/`. They read GGUF headers, metadata or meta-device modules only. In every probe that imports Torch, CUDA is hidden in that process alone and `torch.cuda.is_available()` is asserted false.

| Q | Source and version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| 0 | Clone `main` HEAD; `git log de0fa799..f9330d1` | raw | `main` HEAD is `f9330d1edf9c93424ba156b278245f153abd6cf7`, committed 2026-10-01T19:35:47+05:30 ("Implementing Auto Lora downloading logic From huggingface"). The range has 17 commits and 23 files (+810 −151), which matches the PM compare (ahead 17, behind 0). | upstream source inspection |
| 1a | `weellm/io/ggufs/keymaps/__init__.py`, old vs new | raw | The +125 −101 diff is a CRLF-to-LF rewrite plus 26 added lines: 8 imports and 8 registry entries. `LongCatKeyMap` and `AuraFlowKeyMap` are inserted between `Flux2KeyMap` and `FluxKeyMap`; `CogView4`, `ErnieImage`, `HiDream`, `Ideogram4`, `Lumina2` and `QwenImage` key maps are appended after `QwenImage21KeyMap`. `build_remap_fn(names, arch) -> (remap_fn, keymap_cls)` is unchanged. `keymaps/transformers/flux2.py`, `keymaps/transformers/qwen_image_21.py` and every `keymaps/text_encoders/*` file are byte-identical (`git diff --quiet`, exit 0). `LongCatKeyMap` returning tuples only aligns it with the existing remap contract. | upstream source inspection |
| 1b | `.tmp/r3wb/keymap_probe.py` with each commit's real exported `keymaps` package against the project GGUF headers (`keymap-probe-{old,new}.json`) | raw (probe JSON) | FLUX `flux-2-klein-4b-Q4_K_M.gguf` (arch `flux`, 149 tensors): `Flux2KeyMap` at both commits, 169 targets, 10 split tensors, remap SHA-256 `ff71e2c10baaa6ada7b2aa8d97bec6dec46829bfb8a0f92eda716ce39fdb744e` at both. At the new commit `LongCatKeyMap` and `FluxKeyMap` also detect, but `Flux2KeyMap` stays first in the first-match registry. FLUX text encoder `Qwen3-4B-Q5_K_M.gguf` (arch `qwen3`, 398 tensors): `LlamaKeyMap` at both, remap `1dd6e4cb96a3effa9fd4ec7cc60e30f6f28061e567958171c8cda9a54b522104`. `qwen-image-2.1-Q4_K_M.gguf` (297 tensors): `QwenImage21KeyMap` is the only detector at both commits, remap `4526fed613365c9b968464e99334d70e2c8f93780852860b02db310712343dc8`. The new `QwenImageKeyMap` does not detect it. | experiment (CPU, header-only) |
| 1c | `weellm/io/ggufs/gguf_seek.py`, old vs new | raw | Only the raw (`process_gguf=False`) branch changed: its `.gguf_meta` dict gains `orig_name` and `keymap_cls` (new lines 190-194). `_tensor_meta` (a 6-tuple), `weight_map`, `keymap_cls` and the processed branch, which already applied `postprocess_tensor` at old line 198, are unchanged. The project's coverage verifiers read only those unchanged members. | upstream source inspection |
| 1d | `weellm/io/ggufs/gguf_dequant.py` (new lines 407-409); `.tmp/r3wb/postprocess_probe.py` (`postprocess-probe-{old,new}.json`) | raw + probe | `process_gguf_tensors` now applies `keymap.postprocess_tensor` to raw tensors, meaning streamed block shards and every text-encoder GGUF tensor (`base_text_encoder_streamer.py:278-296`). Raw means any type outside `TORCH_COMPATIBLE_QTYPES` = {None, F32, F16, I8, I16, I32}, so BF16 and K-quants. The only non-identity `postprocess_tensor` pair on our artifacts is FLUX `final_layer.adaLN_modulation.1.weight -> norm_out.linear.weight` (a half swap inherited from `FluxKeyMap`). It is resident, not under the streamed prefixes `transformer_blocks.` / `single_transformer_blocks.`, so it is still loaded through the processed branch that applied the swap at both commits. The 100 FLUX, 252 text-encoder and 288 Qwen streamed raw targets are identity. `LlamaKeyMap` and `QwenImage21KeyMap` define no `postprocess_tensor`. The Qwen text encoder is a ConvRot safetensors file, not a GGUF file. Result: no numerical change for our artifacts. | experiment + source inspection |
| 1e | `flux2_editor._verify_flux2_klein_gguf_coverage`; `qwen21_component_mapping.py:330` with `QWEN21_GGUF_KEYMAP` | raw (project) | Both verifiers refuse any key-map class other than the reviewed one before compute. A future upstream registry reorder therefore fails closed, and the pin itself prevents one. | project code inspection |
| 2a | `weellm/io/memory.py` `evict_module`, old vs new | raw | Buffers are no longer moved to meta. Callers are the per-block streamer post-hook, OOM release, text-encoder eviction and transformer eviction before VAE decode. | upstream source inspection |
| 2b | `.tmp/r3wb/buffer_probe.py` (`buffer-probe.json`; classes built from the local configs on the meta device) | raw (probe JSON) | Buffers that now stay resident: `Flux2Transformer2DModel` 0 B; `Qwen3ForCausalLM` 512 B (two rotary `inv_freq`); `QwenImage21Transformer2DModel` 512 B (`time_proj.freqs`); `Qwen3VLForConditionalGeneration` 656 B. None lies inside a streamed block, so the per-block eviction is unchanged. The VRAM and RAM effect is under 1 KiB per model. | experiment (CPU, meta device) |
| 2c | `models/editors/qwen-image-2.1/official/model_index.json`; `text_encoder/config.json`; FLUX `components/text_encoder/config.json`; `weebasepipeline.py:44` (new); `qwen2_5_vl_for_conditional_generation.py` diff | raw | The Qwen-Image-2.1 text encoder is `Qwen3VLForConditionalGeneration` and is streamed by `weellm/models/text_encoders/qwen3_vl_for_conditional_generation.py`, which is unchanged. The FLUX text encoder is `Qwen3ForCausalLM`, also unchanged. The removed `_offload_visual_after_forward()` call is in the Qwen2.5-VL streamer, which neither route loads. The "VRAM risk on 8 GB" noted under decision 158 in `tasks/STATUS.md` does not apply to our routes. | source + artifact inspection |
| 2d | `weebasepipeline.py:1210-1218` (new); `base_transformer_streamer.py:303-329`; `flux2_editor.py:413, 1031`; `qwen21_editor.py:491` | raw | After evicting the transformer, the VAE-decode defrag sets `_resident_loaded = False`. Only `load_resident` / `release_resident` and the `_ensure_resident` pre-hook read the flag. Our compute cores are single-use ("compute core is single-use; start a fresh transient child"), and `_shutdown_streamer` does not read the flag. There is no effect on our lifecycle; a reused pipeline would now reload its resident weights instead of running on meta. | source inspection |
| 2e | `weebasepipeline.py:1065-1070` (new); `runs/r2-final/20261006-122105/flux-http/flux2-http-qualification.json:7` ("NVIDIA GeForce RTX 5070 Laptop GPU"); N040 lines 29-31 (Blackwell sm_120 dev GPU, H200 sm_90) | raw | Compute capability below 8 now calls the process-global `torch.backends.cuda.enable_flash_sdp(False)` instead of xformers. The branch is not taken on the dev GPU (12.x) or on the H200 (9.0), so no attention-backend setting is needed. | existing evidence + source inspection |
| 2f | 2a-2e plus 4d | summary | The expected VRAM change on the 8 GB profile is none. RAM may grow by the `triton` package's import footprint on Windows (see 4d), which is not measured. Remeasure: the FLUX and Qwen-Image-2.1 base, service and HTTP reports and the served Images Edit reports, peak VRAM and RSS. They are regenerated by the R3 GPU requalification anyway. | inference |
| 3 | `weebasepipeline.py:452-466`; `base_transformer_streamer.py:373-385, 525-529`; `lora_streamer.py` (new); `flux2_editor.py:787-791, 830-841`; `qwen21_editor.py:1047-1058`; `editor_process.py:344-346` | raw | `from_pretrained` pops `lora_weights` / `lora_scale`. It calls `hf_hub_download` only when `lora_weights` is given, is not an existing path and contains `/`. A streamer applies LoRA only when `load_lora` set `lora_loader`. Both project loaders pass fixed keyword sets without any `lora_*` key, require `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` and `DIFFUSERS_OFFLINE` = 1, and the managed worker keeps `HF_HOME` and `HF_HUB_CACHE` project-local. Decision: add guard tests that pin the exact `from_pretrained` keyword set of both loaders, so a future `lora_*` keyword fails a test. | source inspection |
| 4a | `pyproject.toml` (new); installed `huggingface-hub` metadata; locally built wheel METADATA | raw | `huggingface_hub>=1.32.0,<2.0.0` is satisfied by the pinned 1.32.0. | metadata |
| 4b | PyPI JSON and PEP 658 METADATA (`.tmp/r3wb/pypi/`): `torch==2.14.0` cp312 `manylinux_2_28_x86_64` (sha256 `fecffb58…4963`) and `win_amd64` (`cad84f41…8978`); `triton`; `triton-windows` | raw (metadata) | torch 2.14.0 requires `triton~=3.8.0; platform_system == "Linux" and python_version < "3.15"`. The installed Windows `torch 2.14.0+cu130` METADATA has no triton requirement. PyPI `triton` latest is 3.8.0 (cp312 manylinux wheel sha256 `e91ffa46…0bc3`). `triton-windows` latest is `3.8.0.post29` (2026-09-28): cp312 `win_amd64` wheel `triton_windows-3.8.0.post29-cp312-cp312-win_amd64.whl`, 52,810,080 bytes, sha256 `937ba2ee53b6e664709898537de3eb9eab427a498c04da58f2bd42e1af93e298`, `Requires-Python >=3.10,<3.15`, `Requires-Dist` only `importlib-metadata; python_version < "3.10"`. Choice: `triton-windows==3.8.0.post29` on win32 and `triton==3.8.0` on linux, the 3.8 series torch 2.14.0 itself requires. The triton-windows project's own torch compatibility table (GitHub README) was not read: the network scope is PyPI metadata, and the PyPI description is empty. | metadata + inference |
| 4c | 4b; `deploy/docker/editor.Dockerfile:73-77` | raw | On Linux, torch brings triton (`~=3.8.0` per PyPI metadata), so `triton==3.8.0` on linux is already satisfied and stays a no-op. The image installs torch from the PyTorch cu130 index, whose metadata was not read (outside the allowed network); the Docker build is `not_run`. | metadata |
| 4d | `git grep triton` at both commits; `.tmp/r3wb/handoff/triton_import_probe.py` (`triton-import-probe.json`); `torch/_native/triton_utils.py`, `common_utils.py`, `ops/bmm_outer_product/triton_impl.py` (installed torch 2.14.0+cu130) | raw | WeeLLM never imports triton; only `pyproject.toml` names it. Importing torch, weellm, diffusers (with `Flux2KleinInpaintPipeline` and `QwenImage21Pipeline`), transformers (`Qwen3ForCausalLM`, `Qwen3VLForConditionalGeneration`) and our two editor modules makes 3 third-party triton attempts:<br>- `torch/_native/common_utils.py:30` (`find_spec` only);<br>- `torch/utils/_triton.py:39` (`find_spec`, through `torch._dynamo` from `diffusers/utils/torch_utils.py:116`);<br>- `torchao/kernel/intmm_triton.py:9`, a real `import triton` through `diffusers/quantizers/torchao/torchao_quantizer.py:55`, because torchao 0.18.0 is installed.<br>All three fail today. After phase 2 on Windows, the torchao import succeeds and loads triton into every process that imports diffusers; kernels are defined but never compiled or launched, because our routes call no torchao int-mm op. Torch's triton op override (`aten.bmm` outer product on CUDA) requires `importlib.metadata.version("triton") >= 3.6`; the Windows distribution is named `triton-windows`, so it should stay unregistered there (reasoned; phase-2 check). On Linux triton already ships with torch, so the explicit pin changes nothing. | experiment + source inspection |
| 4e | `editor_process.py:338-356` | raw (project) | The managed editor worker sets `TRITON_CACHE_DIR`, `TORCHINDUCTOR_CACHE_DIR`, `USERPROFILE`, `APPDATA` and `LOCALAPPDATA` under the project, so any triton cache stays project-local. | project code inspection |
| 4f | `images_edit_served_evidence.py:110-141, 610-669, 864-885` | raw (project) | `SERVED_RUNTIME_DISTRIBUTIONS` lists neither `triton` nor `triton-windows`. `served_runtime_identity()` reads the WeeLLM pin from `requirements-flux-private-eval.txt`, raises when the installed `direct_url.json` differs, and records `git_installs.weellm`. Every served report therefore becomes stale after the bump, SDXL included. Adding triton to the list is outside this task (an evidence-hashed shared module) and is left as a PM residual. | project code inspection |
| 5a | `pyproject.toml` `[build-system]` (new); `.tmp/r3wb/build/` (`git archive` export, `pip wheel --no-deps --no-build-isolation --no-cache-dir --no-index`, pinned setuptools 84.0.0, every pip path under `.tmp/r3wb/build`); `wheel-compare.json` | raw | `requires = ["setuptools>=68", "wheel"]` is unchanged, and MIT license metadata is unchanged. The tree root still has no LICENSE file. The local build produced `weellm-0.1.0-py3-none-any.whl` (242,606 bytes, sha256 `7f15b33fb6d4f104cca2b4366ea0680da75020eaaeb365e89478e48b8b743b0e`). Compared with the installed `de0fa799` payload: 8 added (new key maps), 12 changed, 76 identical, none removed, exactly the upstream diff. This is not a clean-runner build (installed backend, archive export rather than the VCS URL). Wheel bytes depend on file mtimes, so phase 2 records its own hash and never compares it with this one. | experiment |
| 5b | pip 25.0.1 `pip/_internal/cache.py` `_get_cache_path_parts`; `wheel_builder.py` `_should_cache` | raw | The cache key is SHA-224 of `url_without_fragment`, which includes `@<commit>`, plus the interpreter. VCS builds are cached only for immutable commit checkouts. `f9330d1` therefore gets a different key, and phase 2 uses `--no-cache-dir` anyway. | library source inspection |
| 5c | `pyproject.toml` `version = "0.1.0"` at both commits | raw | The version is the same at both commits, so `--force-reinstall` is required, followed by the `direct_url.json` read-back (R2 precedent). | source inspection |
| 5d | `deploy/docker/editor.Dockerfile:38-77` | raw (project) | The image installs `requirements-flux-private-eval.txt` with `--no-deps --no-build-isolation`, then runs `pip check`, and it has no inline package literals by design. The new marker lines in the requirements file cover triton; no instruction changes. | project code inspection |

**Stop-condition verdict.** No upstream change requires stopping. Each change falls into one of three groups:

- **Off our path:** MiniMax, video, LoRA, Qwen2.5-VL and pre-Ampere.
- **Numerically identical on our artifacts:** the key-map refactor and the dequant hook.
- **Bounded and covered by the documented GPU requalification:** buffers under 1 KiB, and the triton import footprint.

### Result

Phase 1 is complete in the worktree; nothing was installed into the shared `.venv`.

- Every WeeLLM pin and label site now names `f9330d1edf9c93424ba156b278245f153abd6cf7`:
  - `config.WEELLM_REVISION`;
  - the FLUX label and its `Literal` (and so the Qwen alias);
  - the FLUX descriptor label;
  - `qwen_prompt_contract.QWEN_PROMPT_RUNTIME_REVISION`;
  - the requirements line;
  - the 12 tracked profile sites: `configs/dev.yaml` 7, `configs/r1-private-flux-evaluation.example.yaml` 2, and one each in `configs/flux2-klein-native-mask.example.yaml`, `configs/qwen-image-2-1.example.yaml` and `configs/r1-c06-three-route-evaluation.example.yaml`. No `de0fa799` remains under `configs/` or `src/` (except the history comment at `config.py:228`).
- `requirements-flux-private-eval.txt` pins `triton-windows==3.8.0.post29; sys_platform == "win32"` and `triton==3.8.0; sys_platform == "linux"`.
- Tests:
  - every gate refuses `de0fa799`;
  - restoring the old pin at any site fails a test (mutants 1-7);
  - non-`weellm:` labels still load;
  - two new guard tests pin the exact WeeLLM `from_pretrained` keyword sets, so no `lora_*` key can reach the new LoRA download path.
- No new user setting is needed. The pre-Ampere branch is not taken on the dev or H200 GPUs (research 2e).
- Two patch scripts made the source, profile and test edits, each with asserted match counts and LF output (`.tmp/r3wb/patch_pin.py`, `.tmp/r3wb/patch_tests.py`, and their `patch-*-report.json`). The other edits used the Edit tool.

Changed tracked files (23):
- **Source:** `src/image_correction/{config,flux2_editor,editor_model_packages,qwen_prompt_contract}.py`.
- **Requirements and deploy:** `requirements-flux-private-eval.txt`, and a comment only in `deploy/docker/editor.Dockerfile`.
- **Profiles:** `configs/dev.yaml` and the four examples above.
- **Tests:** `tests/unit/{test_weellm_runtime_pin,test_flux2_editor,test_config,test_runtime_pins}.py`.
- **Docs:**
  - the N031 header, identities, gates and a new decision-158 addendum;
  - the `docs/note/README.md` N031 row;
  - `docs/dependencies-and-environments.md`;
  - current-state lines in `docs/editors.md` (rows 21 and 23 and two narrative paragraphs), `docs/note/N047-…md:36`, `configs/README.md:305` and `HANDOFF_STATUS.md:37`;
  - this task file.
- **Historical statements are unchanged.** These are measured `de0fa799` figures, `docs/deployment.md:19`, `docs/note/N011…:70` and `N047:7`.
- **Left for the PM:** `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `implementation-notes.md`, as PM records.

Handoff helpers for the PM (copy them before the worktree is removed): `.tmp/r3wb/handoff/`:
- `patch_local_profiles.py` (backup-first, dry-run by default);
- `phase2_header_checks.py`;
- `triton_import_probe.py`.

### Phase-2 commands (PM only)

Run them after phase 1 is integrated on `main` and after every agent that runs tests from the shared `.venv` has stopped. Between the merge and step 3, the provenance gate refuses the installed `de0fa799` build, so FLUX and Qwen services cannot start and `served_runtime_identity` raises. Keep that window short. Run from the project root in Windows PowerShell 5.1:

```powershell
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path .).Path
$py = Join-Path $root '.venv\Scripts\python.exe'
$work = Join-Path $root '.tmp\r3-weellm-phase2'
$wheels = Join-Path $root 'wheelhouse\r3-weellm-f9330d1'
$helpers = Join-Path $root '.tmp\pm-archive\r3-weellm-bump\handoff'   # copy of .tmp/r3wb/handoff/
New-Item -ItemType Directory -Force $work, $wheels, "$work\tmp", "$work\build-tracker" | Out-Null
$env:TEMP = "$work\tmp"; $env:TMP = $env:TEMP; $env:TMPDIR = $env:TEMP
$env:PIP_CACHE_DIR = Join-Path $root '.cache\pip'
$env:PIP_BUILD_TRACKER = "$work\build-tracker"
$env:PIP_NO_INPUT = '1'; $env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PYTHONNOUSERSITE = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
$commit = 'f9330d1edf9c93424ba156b278245f153abd6cf7'
$weellm = "weellm @ git+https://github.com/Jit-Roy/WeeLLM.git@$commit"
# PowerShell 5.1 never stops on a native exit code, so check every native step.
function Assert-Exit([string]$Step) { if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)" } }

# 0. Preflight: project interpreter, pinned setuptools (it builds the Git commit without
#    build isolation; the separate `wheel` distribution is not installed and not needed),
#    the integrated pin, and the state before the change.
& $py -c "import sys, importlib.metadata as m; assert sys.prefix.lower() == r'$root\.venv'.lower(), sys.prefix; assert m.version('setuptools') == '84.0.0'; print(sys.prefix)"; Assert-Exit 'preflight'
if (-not (Select-String -Path requirements-flux-private-eval.txt -SimpleMatch "WeeLLM.git@$commit")) { throw 'main does not pin f9330d1' }
& $py -m pip freeze --all | Out-File -Encoding utf8 "$work\pip-freeze-before.txt"; Assert-Exit 'freeze before'

# 1. triton-windows: hash-verified download into the project wheelhouse, then an install
#    from that wheelhouse only. It is a name requirement, so it records no direct_url.json.
Set-Content -Encoding ascii "$work\triton-windows.hashes.txt" 'triton-windows==3.8.0.post29 --hash=sha256:937ba2ee53b6e664709898537de3eb9eab427a498c04da58f2bd42e1af93e298'
& $py -m pip download --no-deps --only-binary=:all: --require-hashes -r "$work\triton-windows.hashes.txt" -d $wheels; Assert-Exit 'triton-windows download'
$tw = Join-Path $wheels 'triton_windows-3.8.0.post29-cp312-cp312-win_amd64.whl'
if ((Get-FileHash $tw -Algorithm SHA256).Hash.ToLower() -ne '937ba2ee53b6e664709898537de3eb9eab427a498c04da58f2bd42e1af93e298' -or (Get-Item $tw).Length -ne 52810080) { throw 'triton-windows wheel differs' }
& $py -m pip install --no-deps --no-index --find-links $wheels --require-hashes -r "$work\triton-windows.hashes.txt"; Assert-Exit 'triton-windows install'

# 2. Build the WeeLLM wheel from the Git URL without the pip cache (a cached wheel is not
#    evidence that a clean runner can build the commit) and record its SHA-256 and size.
& $py -m pip wheel --no-deps --no-build-isolation --no-cache-dir -w $wheels $weellm; Assert-Exit 'weellm wheel build'
Get-ChildItem $wheels -Filter 'weellm-0.1.0-*.whl' | ForEach-Object { "$($_.Name) $($_.Length) $((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())" } | Out-File -Encoding utf8 "$work\weellm-wheel.txt"
Get-Content "$work\weellm-wheel.txt"

# 3. Install from the Git URL. Same version (0.1.0) as the installed build, so
#    --force-reinstall is required; --no-deps leaves every other pin untouched.
& $py -m pip install --no-deps --no-build-isolation --force-reinstall --no-cache-dir $weellm; Assert-Exit 'weellm install'

# 4. Read the PEP 610 record back, then run the project's own provenance gate.
& $py -c "import json, importlib.metadata as m; d = m.distribution('weellm'); r = json.loads(d.read_text('direct_url.json')); v = r['vcs_info']; print(json.dumps(r)); assert d.version == '0.1.0'; assert r['url'] == 'https://github.com/Jit-Roy/WeeLLM.git' and v['vcs'] == 'git' and v['commit_id'] == '$commit' and v.get('requested_revision') in (None, '$commit'), r" | Out-File -Encoding utf8 "$work\weellm-direct-url-after.json"
Assert-Exit 'direct_url read-back'; Get-Content "$work\weellm-direct-url-after.json"
$env:PYTHONPATH = Join-Path $root 'src'
& $py -c "import importlib.metadata as m; from image_correction.flux2_editor import _verify_weellm_provenance; _verify_weellm_provenance(m.distribution('weellm')); print('provenance gate passed')"; Assert-Exit 'provenance gate'

# 5. pip check, and a freeze diff that must show only the weellm line and the new
#    triton-windows==3.8.0.post29 line.
& $py -m pip check; Assert-Exit 'pip check'
& $py -m pip freeze --all | Out-File -Encoding utf8 "$work\pip-freeze-after.txt"; Assert-Exit 'freeze after'
Compare-Object (Get-Content "$work\pip-freeze-before.txt") (Get-Content "$work\pip-freeze-after.txt")

# 6. Import smoke with CUDA hidden ("-1"; an empty string deletes the variable on Windows):
#    every stage must be ok, and triton must now load through torchao.
$env:CUDA_VISIBLE_DEVICES = '-1'
& $py "$helpers\triton_import_probe.py" (Join-Path $root 'src') "$work\triton-import-after.json" --require-triton; Assert-Exit 'triton import probe'
# 7. Header-only checks against the installed build: provenance, key maps, FLUX cover and
#    verifier, Qwen closure and verifier, triton-windows pin, Torch triton override off.
& $py "$helpers\phase2_header_checks.py" --project-root $root --out "$work\header-checks.json"; Assert-Exit 'header checks'
Remove-Item Env:CUDA_VISIBLE_DEVICES; Remove-Item Env:PYTHONPATH

# 8. Phase-2 tests, from main, without CUDA_VISIBLE_DEVICES (lessons learned), <= 2 workers.
#    The selection adds the files whose model-dependent tests skipped in the worktree.
& $py -m pytest -n 2 --no-cov -p no:cacheprovider "--basetemp=$work\pytest" `
  tests/unit/test_weellm_runtime_pin.py tests/unit/test_flux2_editor.py tests/unit/test_qwen_prompt_preflight.py `
  tests/unit/test_qwen_prompt_mutations.py tests/unit/test_qwen21_editor.py tests/unit/test_wp12_b2d_settings.py `
  "tests/unit/test_qwen21_capacity_one.py::test_cli_selects_a_capacity_one_listener_by_its_local_services_key"
Assert-Exit 'phase-2 tests'
& $py -m pytest -n 0 --no-cov -p no:cacheprovider "--basetemp=$work\pytest-serial" `
  "tests/unit/test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job"
Assert-Exit 'phase-2 serial test'
```

Then:
- Record the wheel SHA-256 and `direct_url.json` in the N031 decision-158 addendum ("Still required").
- Optionally run `patch_local_profiles.py --project-root <root>` as a dry run first. It skips every profile that `runs/` names; create fresh local profiles for the R3 requalification instead.
- Run the GPU requalification listed in the stale-evidence list.

Phase-2 acceptance:
- step 4 prints `commit_id` and `requested_revision` equal to `f9330d1…` and "provenance gate passed";
- `pip check` reports no broken requirements;
- `triton-import-after.json` has every stage `ok` and `triton` in `triton_in_sys_modules`;
- `header-checks.json` has `all_passed: true`;
- the step-8 tests pass, including `test_installed_weellm_distribution_is_the_pinned_git_build` and the processor and tokenizer tests that skip in a worktree.

### Stale-evidence list (read-only dry analysis)

**Method.** `.tmp/r3wb/stale_probe.py` runs the tracked `check_evidence_composition` and `verify_evidence_bindings` functions over the 12 tracked profiles that bind digests. CUDA was hidden, and `runs/` and `models/` were read from the main checkout.
- The baseline uses main's code and profiles (`stale-baseline.json`).
- The after-run uses the worktree code and profiles (`stale-after.json`). It reads the profile bytes itself and then runs the same `RuntimeSettings` validation and `resolve_runtime_settings` call, because `load_runtime_settings` accepts profiles only under `<root>/configs`.
- **Digest results:** every binding is still byte-identical, before and after. The only non-`OK` rows are the two known knowledge-example `OUTSIDE` paths.

| `configs/dev.yaml` binding | Before | After | Cause | Class |
|---|---|---|---|---|
| FLUX base `runs/r2-final/20261003-191432/flux-base/flux2-qualification.json`, service `…/flux-service/flux2-service-concurrency.json`, private HTTP `runs/r2-final/20261006-122105/flux-http/flux2-http-qualification.json` | OK | `FluxRouteError: FLUX qualification evidence is invalid` | the report's `package_identity.runtime_revision` carries the old label `weellm-0.1.0-de0fa799329d-…`, which `editor_package_identity._GGUF_IDENTITIES` (derived from `FLUX2_RUNTIME_REVISION`) refuses: "GGUF package identity differs from the approved bundle" (`.tmp/r3wb/stale_cause_probe.py`, `stale-cause-probe.txt`, FLUX base and Qwen 1536 base); `flux2_editor.py`, `config.py` and `qwen_prompt_contract.py` are in the FLUX smoke, service and HTTP hash scopes | must requalify on GPU |
| Qwen 1536 base `runs/r2-final/20261005-071500/qwen-base-1536x1024/…`, service `…/qwen-service-1536x1024/…`, private HTTP `runs/r2-final/20261006-122105/qwen-http/…` | OK | `Qwen21QualificationError: Qwen report is invalid` | same label and the `qwen21_qualification` scopes (all four changed files) | must requalify on GPU |
| Qwen 2048 capacity-one base `runs/r2-final/20261005-071500/qwen-base-2048/qwen21-qualification.json` | OK | `Qwen21CapacityOneError: Qwen capacity-one base evidence is invalid` | same | must requalify on GPU |
| Served routes `flux2-klein-images-edit`, `qwen-image-images-edit`, `qwen-image-base-images-edit`, `qwen-image-2048-images-edit` (`runs/r2-final/20261006-122105/{flux,qwen,qwen-base,qwen-2048}-images-edit/`) | OK | FLUX: served report stale ("implementation files changed since it ran: config.py, editor_model_packages.py, flux2_editor.py, qwen_prompt_contract.py"); Qwen: "capability evidence is invalid" | route labels `weellm:de0fa799…` and the served hash scope; after phase 2 also `git_installs.weellm = de0fa799…` | must requalify on GPU |
| Served route `sdxl-images-edit` (`runs/r2-final/20261006-122105/sdxl-images-edit/`) | OK | served report stale (same four files) | served hash scope at merge; after phase 2 also `git_installs.weellm` (read from its `images-edit-qualification.json`) | must requalify on GPU |
| SDXL service concurrency `runs/r2-final/20261003-191432/sdxl-service/sdxl-editor-service-concurrency.json` | composition `not_run` (see below) | `not_run` | `editor_concurrency_smoke.SERVICE_IMPLEMENTATION_FILES` includes `qwen_prompt_contract.py`. `.tmp/r3wb/scope_hash_probe.py`: main computes `7eed786a…` (equal to the report), the worktree computes `696ef102…` | must requalify on GPU (reproduced by hash) |
| SDXL base `runs/r2-final/20261003-191432/sdxl-base/sdxl-editor-qualification.json` | composition `not_run` | `not_run` | scope `editor_smoke.py` + `local_editor.py` unchanged, label `diffusers-0.41.0.dev0-e0118ade2f60` unchanged, no WeeLLM identity in the report | stays current (reasoned) |
| B3 SDXL HTTP report `runs/r2-final-b3be/20261006T094054Z/b3/http/images-edit-qualification.json` (no tracked profile binds it) | current at base (review F1, hash search) | stale: binds the base hashes of the four changed files | hash scope | B3 is not qualified on 1 GPU (decision 152); requalify only with the R3 B3 residual work |
| Sealed R2 WP8 records `runs/r2-editor-comparison/wp8-final-{d,e,q}/freeze.json` | current at base (review F1) | stale by hash scope | hash scope | sealed R2 evaluation records; kept as historical R2 evidence, never requalified or relabelled |
| Served reports `runs/r2-final/20261006-031449/{flux,qwen-wp8,sdxl}-images-edit/`, bound only by the ignored `configs/evaluation/wp8q-wp8-*.local.yaml` and `wp8-wp8-final-q-*-plan.local.yaml` profiles | current at base (review F1) | stale: served hash scope and runtime label | hash scope and label | requalify only for a later WP8-style evaluation run (R3 A5 comparison runs bind new reports) |

PM addition at integration (review F1): the dry analysis above covered the 12 tracked profiles only. The reviewer hash-searched all of `runs/` for the base hashes of the changed files and found the three rows above.

- **CPU rebinding:** no item can be rebound on CPU. Each one needs a regenerated report, and `runs/` is never edited.
- **SDXL listener `not_run`:** the SDXL listener check needs a visible CUDA device. With CUDA hidden it fails before and after the change with `EditorLiveSmokeError: configured CUDA device is unavailable` (`.tmp/r3wb/sdxl_cause_probe.py`).
- **Pre-existing failures,** identical before and after the change: the example profiles' FLUX, Qwen and SDXL listeners and the R1 private example's served route.
- **Gemini reference evidence:** the `gemini_reference_smoke` scope also includes all four changed files. No tracked profile binds that evidence (C06 has `null`), and `configs/evaluation/wp8.example.yaml` already records it as stale.
- **R3 GPU batch:** it must cover SDXL service concurrency and the SDXL served route as well as FLUX and Qwen-Image-2.1.

### Checks

All checks ran in the worktree on CPU, with the shared `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, and TEMP/TMP and `--basetemp` under `.tmp/r3wb/`. `CUDA_VISIBLE_DEVICES` was unset for pytest.

| Check | Command (scratch path) | Result |
|---|---|---|
| Delta tests, parallel | `.tmp/r3wb/run_delta.ps1 final-parallel -m "not serial_lifecycle"` with `-n 2`, 40 delta files, `-o pythonpath=<worktree>/src`, `--no-cov -p no:cacheprovider`. Its import-origin plugin (`.tmp/r3wb/plugins/`) asserts `image_correction` comes from the worktree `src`. Two deselects: the capacity-one CLI test and the phase-2 installed-dist test (see not_run). | **1591 passed, 44 skipped, 0 failed** (292 s; `logs/final-parallel.log`) |
| Delta tests, serial lifecycle | `run_delta.ps1 final-serial -m serial_lifecycle -n 0`; deselects the `.venv` launcher test and the phase-2 test | **56 passed, 2 skipped** (Linux procfs; ignored WP12-B2b runs) |
| Lint and types (CI scope, once) | `flake8 src tests`; `ruff check --no-cache src tests scripts`; `ruff format --check --no-cache src tests scripts`; `mypy` (cache under `.tmp/r3wb`) | all exit 0: 445 files formatted; mypy found no issues in 172 source files (`logs/lint.log`) |
| Targeted mutants | `.tmp/r3wb/isolated_mutants.py` on an isolated copy with `-o pythonpath=<copy>/src` and a generated import-origin test | **10/10 killed**; import origin passed in every run; the copy was restored after each mutant; worktree targets unchanged (`isolated-mutants.json`; baseline 177 passed, 15 skipped) |
| Local-profile patch script | `.tmp/r3wb/lp_fixture_test.py` on a synthetic root | Dry run patches nothing. It skips a profile named under `runs/`. It refuses CR/BOM, an unrecognised old-commit form and a junction. `--apply` writes backups; a rerun is idempotent; the junction target is unchanged (`lp-fixture-report.json`) |
| Phase-2 header checks, self-test | `phase2_header_checks.py --expect-commit de0fa799… --skip-triton` against the installed R2 build, `CUDA_VISIBLE_DEVICES=-1` | All 8 checks passed in 27 s (`phase2-header-selftest-de0fa799.json`). This proves only that the script works; the real run is phase 2. |
| Stale-evidence dry analysis | `stale_probe.py`, `scope_hash_probe.py`, `sdxl_cause_probe.py` | See the stale-evidence list |
| Diff hygiene | `git diff --check`; CR-byte scan of every changed file | clean; the BOM in `docs/note/README.md` was already in HEAD |

Mutants (all killed; first failing test shown):

1. Requirements WeeLLM pin restored to `de0fa799`: `test_private_editor_requirements_install_the_pinned_weellm_commit`.
2. `config.WEELLM_REVISION` restored (46 failures): `test_weellm_pin_is_the_decision_158_commit_and_every_label_derives_from_it`.
3. FLUX label and `Literal` restored: same test.
4. FLUX descriptor label restored: same test.
5. `QWEN_PROMPT_RUNTIME_REVISION` restored (33 failures): `test_qwen_image_route_has_no_separate_weellm_revision`.
6. The third `weellm_revision` in `dev.yaml` restored: `test_tracked_profiles_name_only_the_current_runtime_pins`.
7. The R1 private example route label restored: same test.
8. triton-windows moved to `post28`: `test_private_editor_requirements_pin_one_triton_build_per_weellm_platform`.
9. Linux triton marker widened to `!= "win32"`: same test.
10. FLUX loader passes `lora_weights=None`: `test_flux_loader_passes_weellm_only_the_audited_keywords`.

### Configuration audit

No user setting was added, removed or changed. Research 2e shows that no attention-backend setting is needed. `configs/linux-h200.yaml` keeps `weellm_revision: null`.

| Changed value | Configuration path or source | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| WeeLLM commit `f9330d1edf9c93424ba156b278245f153abd6cf7` | `config.WEELLM_REVISION` (`src/image_correction/config.py:229`) | `_verify_weellm_provenance` (PEP 610 `direct_url.json`); the label validator; `served_runtime_identity` | `requirements-flux-private-eval.txt:25` | `test_weellm_pin_is_the_decision_158_commit…`; `test_every_superseded_weellm_commit_is_refused_by_the_provenance_gate[de0fa799…]`; `test_installed_weellm_distribution_is_the_pinned_git_build` (phase 2); mutants 1-2 | artifact-bound |
| Profile `weellm_revision` value | `local_services.*.weellm_revision` (existing schema) | must equal `WEELLM_REVISION` (`test_config.py` `_REFUSED_WEELLM_REVISIONS` now includes the `de0fa799` full SHA and the short `f9330d1edf9c`) | `configs/dev.yaml` (3); one each in the R1 private, native-mask, Qwen-Image-2.1 and C06 examples | `test_tracked_profiles_name_only_the_current_runtime_pins`; mutant 6 | artifact-bound (an existing operator-visible field whose only valid value is the pin) |
| `weellm:` prefix | `config.validate_weellm_runtime_label` (unchanged) | prefix compared case-insensitively; other prefixes are left alone | — | `test_weellm_runtime_label_rule_binds_only_the_weellm_prefix`; `test_images_edit_profile_keeps_other_runtime_prefixes_and_the_pinned_label` | protocol-bound |
| Images Edit route label `weellm:f9330d1…` | `editors.images_edit_routes[].runtime_revision` and `external_project_editor.expected_runtime_revision` (existing schema) | the validator refuses any other `weellm:` commit, including short forms and every former pin | `configs/dev.yaml` (4), `r1-private-flux-evaluation.example.yaml` (1) | `test_images_edit_profile_refuses_a_weellm_label_other_than_the_pin`, `test_unqualified_images_edit_route_also_refuses…`, `test_external_project_editor_expected_weellm_label_is_bound_to_the_pin`, `test_images_edit_route_with_a_superseded_weellm_label_is_refused_by_its_evidence`; mutant 7 | artifact-bound |
| FLUX runtime label `weellm-0.1.0-f9330d1edf9c-diffusers-0.41.0.dev0-e0118ade2f60` and the `Flux2RuntimeRevision` `Literal` alias | `flux2_editor.py:73,75`; `QWEN21_RUNTIME_REVISION` aliases it (`qwen21_editor.py:94`) | the GGUF package-identity validator (`editor_package_identity._GGUF_IDENTITIES`); the FLUX child runtime-identity validator (`flux2_smoke.py:119-125`); the served-label checks | — | `test_weellm_pin_is_the_decision_158_commit…` (also pins the `Literal`); FLUX and Qwen report tests; mutant 3 | artifact-bound |
| Descriptor label | `editor_model_packages.py:615` | descriptor equality | — | same test; mutant 4 | artifact-bound |
| `QWEN_PROMPT_RUNTIME_REVISION = "weellm:f9330d1…"` | `qwen_prompt_contract.py:21` | prompt-contract identity binding | — | `test_qwen_image_route_has_no_separate_weellm_revision`; the prompt preflight tests; mutant 5 | artifact-bound |
| `triton-windows==3.8.0.post29; sys_platform == "win32"` | `requirements-flux-private-eval.txt:23` | pip marker; phase-2 hash file | — | `test_private_editor_requirements_pin_one_triton_build_per_weellm_platform`; mutant 8; phase-2 header check `triton_windows_pinned` | artifact-bound |
| `triton==3.8.0; sys_platform == "linux"` | `requirements-flux-private-eval.txt:24` | pip marker; Dockerfile `pip check` | — | same test; mutant 9 | artifact-bound |
| WeeLLM `from_pretrained` keyword sets (unchanged code, new guard) | `flux2_editor.py` and `qwen21_editor.py` loaders | exact keyword-set equality in tests | — | `test_flux_loader_passes_weellm_only_the_audited_keywords`, `test_qwen_image_loader_passes_weellm_only_the_audited_keywords`; mutant 10 | safety-bound (no `lora_*` key may reach the new HF download path) |
| Test constants (`APPROVED_WEELLM_COMMIT`, `R2_WEELLM_COMMIT`, `SUPERSEDED_WEELLM_COMMITS`, `FORMER_INSTALLED_WEELLM_PINS`, `APPROVED_TRITON_*`, keyword sets) | `tests/unit/test_weellm_runtime_pin.py` | — | — | — | test-only |
| Scratch-script literals (wheel hash and size, `RUN_SCAN_MAX_BYTES`, expected key-map hashes) | `.tmp/r3wb/handoff/*.py` (untracked) | asserted by the scripts | — | `lp-fixture-report.json`; header self-test | artifact-bound (hashes); safety-bound (scan bound) |

No literal is classified `defect`.

### not_run

- **Phase 2 (PM):** the installs; `test_installed_weellm_distribution_is_the_pinned_git_build` (it fails by design until phase 2, and is deselected in every worktree run); the real header-checks and triton import runs.
- **`.venv`-dependent tests:** `test_qwen21_capacity_one.py::test_cli_selects_a_capacity_one_listener_by_its_local_services_key` and `test_flux2_private_http.py::test_windows_venv_launcher_and_real_child_share_the_owned_job`. The worktree has no `.venv`, and both fail identically at baseline. They are in phase-2 step 8.
- **Model-dependent skips (44 in the parallel run):**
  - 4 in `test_qwen21_editor.py` (973, 1009, 1062, 1080);
  - 14 in `test_qwen_prompt_preflight.py`;
  - 7 in `test_qwen_prompt_mutations.py`;
  - `test_flux2_editor.py:1002` (FLUX tokenizer);
  - `test_wp12_b2d_settings.py:157`;
  - 17 in `test_wp12_a2_profiles.py`, for profiles without an editor section (not model-related).

  The model-dependent files are in phase-2 step 8.
- **Composition:** the SDXL listener composition needs CUDA (reasoned verdicts in the stale-evidence list).
- **Platforms and live evidence:**
  - Docker image build;
  - Linux install;
  - a clean-runner WeeLLM build;
  - GPU requalification of every stale route;
  - the triton-windows README torch-compatibility table (outside the allowed network).
- **Not mutated:** the Qwen loader `lora_*` mutant. It is symmetric to mutant 10, and its guard test is in the kept file; skipped for budget.
- **Out of scope:** the full suite (CI is the canonical run); running `patch_local_profiles.py` on real ignored profiles (PM only).

### Residuals and notes for the PM

1. **Merge phase 1 and phase 2 together.** On `main` between the merge and phase-2 step 3, the provenance gate refuses the installed `de0fa799` build:
   - FLUX and Qwen workers cannot start;
   - `served_runtime_identity` raises;
   - the local installed-dist test fails.

   CI is unaffected: no WeeLLM is installed there, so that test skips.
2. **Served-evidence distributions:** add `triton` and `triton-windows` to `images_edit_served_evidence.SERVED_RUNTIME_DISTRIBUTIONS`. It is an evidence-hashed shared module, so this is outside this task. Do it before the R3 GPU batch if served reports should bind the triton build.
3. **R3 GPU batch:** besides FLUX and Qwen-Image-2.1 (base, service, HTTP, served, capacity-one), it must cover SDXL service concurrency and the SDXL served route.
4. **`tasks/STATUS.md` correction:** the decision-158 "Qwen2.5-VL VRAM risk on 8 GB" does not apply. Neither route loads the Qwen2.5-VL streamer (research 2c).
5. **Candidate lesson** for `tasks/LESSONS_LEARNED.md`. On Windows, `os.environ["CUDA_VISIBLE_DEVICES"] = ""` deletes the variable instead of hiding CUDA.
   - In this attempt, one read-only stale-probe process therefore called `torch.cuda.is_available()` with CUDA visible. It created no tensors and loaded no model, and it exited.
   - The probes now set `"-1"` and assert that CUDA is unavailable.
6. **Edit conflicts:** `HANDOFF_STATUS.md:37` and the `docs/note/README.md` N031 row are single-line edits that may conflict with other R3 branches. `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `implementation-notes.md` were not edited (PM records).
7. **Keep the handoff scripts:** copy `.tmp/r3wb/handoff/` to `.tmp/pm-archive/r3-weellm-bump/handoff/` before the worktree is removed. The phase-2 commands use that path.

### Self-review (single-pass checklist on the diff)

- **Correctness:** every pin and label site moved together. The new pin derives each label (the label tests compare them with `WEELLM_REVISION`). `de0fa799` is refused at every gate:
  - provenance;
  - profile revision;
  - route label;
  - external expected label;
  - served evidence;
  - Qwen loader.
- **Edge cases:** short-SHA and case variants of `weellm:` are refused (existing validator plus new params). The dash-form label and other prefixes still load.
- **Security:**
  - no secret paths were touched;
  - the LoRA download path is guarded by the keyword-set tests;
  - the offline env vars were confirmed in research 3.
- **Evidence binding:** no `runs/` edit. Every stale report was identified by the tracked checkers, and none was relabelled.
- **Configuration audit:** complete above; no new setting.
- **Lifecycle:** no service, worker or GPU allocation was started. Every probe process exited, and pytest workers ended with their runs.
- **Tests:** the delta suites pass, and 10/10 mutants were killed.
- **Docs:**
  - N031 header and addendum, the `docs/note/README.md` row, `docs/dependencies-and-environments.md`;
  - current-state lines in `docs/editors.md`, N047, `configs/README.md` and `HANDOFF_STATUS.md`;
  - the Dockerfile comment.

  Historical `de0fa799` measurements are left unchanged, and no document contradicts the code.
- **Platform:** the triton lines use explicit `win32`/`linux` markers. Other platforms get neither, matching upstream WeeLLM, which declares only these two.

### Cleanup

Scratch was deleted after use:
- `.tmp/weellm-src/` (the clone);
- under `.tmp/r3wb/`: `build/`, the key-map trees, the pytest basetemps, the isolated mutant copy, the mypy cache, `inductor/` and `tmp/`;
- the test-created worktree `.tmp/{hypothesis,qwen-image-2048-editor,tests,tmp}`.

`.tmp/r3wb/cleanup.py` scanned every tree first: it refuses links and junctions and found none. It reclaimed 368,662,694 bytes (351.6 MiB). The cited small reports, probe scripts, logs, `pypi/` and `handoff/` are kept under `.tmp/r3wb/`: 49 files, 1.18 MB.

### Four labels

- **Current status:** phase 1 is complete in branch `r3-weellm-bump-20261006` (uncommitted; the PM owns Git). Phase 2 has not run. The shared `.venv` still holds WeeLLM `de0fa799` and no triton. Every FLUX, Qwen-Image-2.1 and served Images Edit report bound by `configs/dev.yaml`, plus SDXL service concurrency, is stale after the merge.
- **What was already done:**
  - research questions 0-5 with raw reads at both commits;
  - pin and label updates at every site, with triton pins;
  - guard and refusal tests;
  - docs and the N031 addendum;
  - the stale-evidence dry analysis;
  - the phase-2 script, the header-check script (self-tested) and the local-profile patch script (fixture-tested);
  - 10/10 mutants killed; lint clean.
- **What the next agent must do:**
  - The PM reviews and integrates phase 1, then immediately runs the phase-2 commands above.
  - Record the wheel SHA-256 and `direct_url.json` in N031.
  - Decide residual 2.
  - Run the R3 GPU requalification for every stale item, and update `tasks/STATUS.md` (residual 4) and the lessons learned (residual 5).
- **What must not be repeated:**
  - A plain reinstall that leaves `direct_url.json` at `de0fa799` (use `--force-reinstall` plus the read-back).
  - Treating a cached or locally archived wheel (research 5a) as proof of a clean-runner build.
  - Reusing any `de0fa799` report as `f9330d1` evidence.
  - Setting `CUDA_VISIBLE_DEVICES=""` on Windows to hide CUDA.

## PM acceptance of phase 1 (2026-10-06)

- **Review.** A fresh Opus 5.5 reviewer (`opus-qa-high`, Claude-only mode) found the candidate e2e93c8 READY WITH FIXES, with no P0-P2.
  - It reran the delta: 511 passed and 5 skipped.
  - All 3 of its own mutants were killed.
  - It spot-checked the research table against raw upstream source at both commits and found every claim holds.
- **PM fixes at integration** (P3, no attempt consumed):
  - **F1:** stale-evidence rows added here and in N031 for the B3 SDXL HTTP report, the sealed WP8 freezes and the WP8-profile-bound served reports.
  - **F2:** `docs/editors.md` and the N031 huggingface_hub row now name `f9330d1`.
  - **F3:** `.tmp/r3wb/handoff/triton_import_probe.py` takes `--require-triton` and exits 1 unless every stage is `ok` and, on win32, triton loaded. The phase-2 block passes the flag.
- **Residuals for the R3 integration (before the GPU batch):**
  - add `triton` and `triton-windows` to `SERVED_RUNTIME_DISTRIBUTIONS` (an evidence-hashed module; a separate small task);
  - check in phase 2 that `%USERPROFILE%\.triton` is not created;
  - record the wheel's per-file `RECORD` hashes beside the wheel SHA-256, because wheel bytes depend on mtimes.
- **Correction to decision 158 notes.** The Qwen2.5-VL visual-offload change does not reach our routes: the Qwen-Image-2.1 model index names `Qwen3VLForConditionalGeneration`. The VRAM risk recorded in STATUS was wrong.
- **State:** accepted for the R3 batch. Phase 2 (the install) runs right after the merge, together with the GPU requalification of every stale item.
