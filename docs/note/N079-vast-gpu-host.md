# N079 Vast.ai Linux GPU host: inventory, dependency profile, run plan

- ID: N079 (task R3-VAST-READY a1, updated by a2, 2026-10-09). The brief suggested the next free number; N076-N078 are taken on other branches. Where a1 text and a2 text differ, a2 wins; the a2 evidence table is in `tasks/archive/closed-20261231/R3_VAST_READY_TASK.md`.
- Question: what must a fresh Linux Vast.ai host download, build and run to execute the R3 dev pipeline in a 6 hour rental (decision 221), and what can fail only on the host?
- Primary host: one NVIDIA L40S (Ada, sm_89, 46068 MiB reported) with a hard 45 GB VRAM cap (user decision 218). Secondary, documented only: RTX 5090 (Blackwell, sm_120, about 32607 MiB).
- Evidence labels: `source` = primary document or code read; `hub` = Hugging Face Hub API metadata (no artifact download); `cpu_test` = tests in `tests/unit/test_vast_host.py` and `test_vast_kit.py`; `host_only` = cannot be checked on the PM machine. Nothing here is GPU, Linux or network-install evidence.

## Result in one paragraph

The following bootstrap inventory describes the earlier full stack. Use [the supervised entry points](#transfer-and-credentials) for the current L40S gate.

`scripts/vast/bootstrap.sh` builds everything from a git bundle: preflight, OS prerequisites, project-root caches, a sha256-pinned `uv` and Python 3.12, `.venv` with torch 2.14.0 cu130, the Qwen3.8-27B VLM pair, a llama.cpp b10883 source build for the host architecture, SAM 3, the embedding model, SDXL inpainting, the FLUX.2 Klein and Qwen-Image-2.1 managed artifacts, and the SGLang and vLLM-Omni runtimes in their own venvs. The downloads and both runtime installs overlap with the llama.cpp build (the `fetch` group). `run_plan.sh` runs the ordered smoke, qualification and serve steps from `configs/vast/<gpu>-host.json` against a rental clock (`--session-start`, `--deadline-minutes`, a cut order); `serve_sglang.sh` and `serve_vllm.sh` serve the external runtimes behind a service key on loopback. Every skip is `not_run` with a reason. The historical serial estimate was 256 minutes of a 360 minute deadline.

## Current fetch scheduling

`run_plan.sh --host-profile "$HOST_PROFILE" --phase bootstrap` dispatches the selected `fetch` group using the required host-profile `fetch_jobs` integer. Both committed profiles use `0` to admit all selected members concurrently. Positive values limit active fetches, and `--list` estimates the same dispatch order and capacity. Direct `bootstrap.sh --fetch-jobs` uses the same capacity convention.

Direct `bootstrap.sh` writes a lone fetch to `.tmp/vast/logs/<step>.log` and prints the last 12 lines to the terminal.

Each member keeps its configured timeout, process, log and outcome. The runner checks files and approvals, reserves the log and resamples the rental deadline before admission. One lock orders blocking failure publication and process creation. Each child has a pre-armed stopper that its waiter can signal on timeout, including while the coordinator is preparing or spawning another member. A blocking failure stops further launches and cancels peers that have no observed result. An optional failure gates only its dependents. A child holds its slot through cleanup, and the runner joins all owned work before returning. The L40S profile estimates 430 minutes inside its 480-minute rental with 20 minutes reserved. The scheduling evidence is offline. Live fetch and rental durations are unmeasured. [Fetch contract tests](../../tests/unit/test_vast_fetch_plan.py)

## Research evidence

| Source and version | Raw or summary | Finding | Class |
| --- | --- | --- | --- |
| NVIDIA CUDA 13.0 release notes, driver table | summary | CUDA 13.0 GA on Linux needs driver 580.65.06 or newer. Profile `driver.min_version` is `"580.65.06"`; preflight refuses older drivers. | source |
| PyTorch wheel index `download.pytorch.org/whl/cu130` | listing | torch 2.14.0 and torchvision 0.29.0 exist only on the cu130 index (cu128 ends at 2.11, cu129 at 2.13). The cu130 build lists sm_89 and sm_120 in its arch list; the bootstrap prints `torch.cuda.get_arch_list()` as evidence. | source, arch list host_only |
| `requirements-embedding-gemma2.txt`, `requirements-sam3-cu130.txt` | file | The same documented command installs `torch==2.14.0` + `torchvision==0.29.0` from cu130. | source |
| `.github/workflows/cpu-ci.yml`, `docs/dependencies-and-environments.md` | file | Validated Ubuntu install order: hash-checked pysqlite3 0.6.1 wheel, `requirements-dev.txt`, editor profile, WeeLLM `--no-deps`. The bootstrap repeats it. | source |
| llama.cpp tag b10883 (revision `91f6a6cf361385700bbe15981f0f39909df77498`), release assets | summary | No Linux CUDA binary asset is published for this tag; `LlamaSourceBuilder` (`llama_build.py`) builds the pinned revision with `-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=<89 or 120> -DBUILD_SHARED_LIBS=OFF`. | source |
| `unsloth/Qwen3.8-27B-GGUF` @ `4ca720788d1e01f1bff70c033e0d0028fd02e502`, `config.json` | hub + file | GGUF architecture `qwen35` (same as the dev Qwen3.5-2B GGUF), Apache-2.0, not gated. Layer geometry: 64 layers, 16 full-attention and 48 linear-attention. b10883 loading this file is inferred from the shared architecture, not tested. | hub, load host_only |
| Hub tree API for the same commit | hub | `Qwen3.8-27B-UD-Q2_K_XL.gguf` 9,828,981,664 B sha256 `fd4730dd...ddb0`; `mmproj-F16.gguf` 927,607,488 B sha256 `cbb841a9...e43e`. Pinned in `model_artifacts.py` (`APPROVED_VLM_GGUF_IDENTITIES`). | hub |
| llama.cpp b10883 server flags and the project launcher (`vlm_runtime.py`, `qwen_service.py`) | code | The launcher passes no draft-model or speculative flags, so the optional MTP draft file is not used (`not_run`). | source |
| SGLang v0.5.21 (`python/pyproject.toml`, GitHub compare v0.5.20..v0.5.21) | summary | The Qwen-Image-2.1 diffusion pipeline landed in commit `f9c2791460b3` (2026-09-20), after v0.5.20; v0.5.21 contains it (ahead_by 549) and has a prebuilt cp312 manylinux wheel. Requires torch 2.13.0. | source |
| vLLM 0.29.0, vLLM-Omni PR 7759 head `d9bb1c9158a6e5769f7c742e305d1796e07b9272` (decision 222), vllm-gguf-plugin 0.0.5, recipe https://recipes.vllm.ai/Qwen/Qwen-Image-2.1 | summary | Released vLLM-Omni 0.30.0rc1 has no Qwen-Image-2.1 pipeline; the unmerged PR adds it and the recipe pairs it with vLLM 0.29.0. Unreleased, dev-only. The venv cannot share the main `.venv` (torch pin). FLUX.2 Klein loads with a GGUF transformer through the plugin; Qwen-Image-2.1 has no GGUF adapter. A newer alternative head, PR 8099 `3dc35694b3d458fc1461a8fe71832ac12e8c8cea`, is recorded but not used. | source |
| SGLang v0.5.21 and `main:f9c2791460b3` Qwen-Image-2.1 pipeline files; project `qwen_*` modules | raw + code | See the SGLang prompt contract section below. | source |
| Hub API metadata for the manifest repositories | hub | Licences and gating: see the inventory table. Only `facebook/sam3` is gated (manual approval). | hub |
| Vast.ai documentation (instance images, SSH) | summary | The image and driver are unknown until rented; preflight therefore checks, never assumes. | source (limited), image host_only |

## Inventory (what the dev profile and R3 GPU runs need)

Sizes are bytes in the pinned manifests; the sha256 values come from those manifests (Hub LFS oids), verified by the project `ArtifactBootstrapper` after each download.

| Service | Repository @ revision | Files | Size | Licence / gating | Linux equivalent |
| --- | --- | --- | --- | --- | --- |
| VLM (planner, verifier) | `unsloth/Qwen3.8-27B-GGUF` @ `4ca72078` | UD-Q2_K_XL GGUF + mmproj-F16 | 10.76 GB | Apache-2.0, open | same files; runtime below |
| llama.cpp runtime | `ggml-org/llama.cpp` tag b10883 (`91f6a6cf`) | source build | build tree ~1 GB | MIT | Windows asset `llama-b10883-windows-x86_64-cuda13.json` is Windows-only; Linux uses the source build (`runtime_distribution: source_build`) |
| SAM 3 | `facebook/sam3` @ `3c879f39` | 10 | 3.45 GB | `other`, gated (manual): token required | same files; step `artifacts-sam3` is `not_run` without `.secrets/huggingface.token` |
| FLUX.2 Klein 4B components | `black-forest-labs/FLUX.2-klein-4B` @ `e7b7dc27` | 14 | 0.18 GB | Apache-2.0, open | same |
| FLUX.2 Klein transformer | `unsloth/FLUX.2-klein-4B-GGUF` @ `0084d1df` | Q4_K_M | 2.60 GB | Apache-2.0, open | same |
| FLUX.2 Klein text encoder | `unsloth/Qwen3-4B-GGUF` @ `22c9fc8a` | Q5_K_M | 2.89 GB | Apache-2.0, open | same |
| Qwen-Image-2.1 transformer, text encoder | `abenzerps/Qwen-Image-2.1-Uncensored-GGUF` @ `9413f0d8` | Q4_K_M, int8 ConvRot | 4.60 + 9.35 GB | `other` (qwen-research), open; third-party conversion | same |
| Qwen-Image-2.1 VAE + metadata | `Qwen/Qwen-Image-2.1` @ `b3179ad3` | VAE F32 + 18 metadata files | 1.35 GB + 16 MB | `other` (qwen-research), open | same |
| Core total | | | **35.2 GB** | | 5.2 min at 112 MB/s (1 Gbit/s line rate), 9.8 min at 60 MB/s |
| SGLang Qwen-Image-2.1 snapshot | `Qwen/Qwen-Image-2.1` @ `b3179ad3` (bf16 Diffusers, new manifest) | 25 | 33.13 GB | `other` (qwen-research), open | serve step only |
| vLLM-Omni FLUX.2 Klein snapshot | `black-forest-labs/FLUX.2-klein-4B` @ `e7b7dc27` (Diffusers, new manifest) | 18 | 15.98 GB | Apache-2.0, open | serve step only |
| External snapshots total | | | **49.1 GB** | | 7.3 to 13.6 min |
| Python environments | `.venv`, `.venv-sglang`, `.venv-vllm` | | about 25 GB (estimate) | | host_only |

A2 additions (decisions 221, 222): the SDXL inpainting snapshot (smoke `plan-sdxl-*`), the Qwen3-Embedding-0.6B snapshot (bf16) and the three-venv set. Not downloaded on purpose: DINO and the FLUX.2 Klein 9B (non-commercial, gated; decision 221 keeps it out). The two Diffusers manifests are `configs/artifacts/external-*.json` (tree and LFS hashes from the Hub API, no download). Disk floor in the host profile: 330 GB free (weights, three environments, build tree, caches and slack; an estimate).

## Linux GPU dependency profile (pins, no lock)

No lock file is written. The server writes `pip freeze`, `pip check`, `nvidia-smi` and the torch arch list to `runs/vast/bootstrap-<timestamp>/` as evidence.

| Layer | Pin | Where | Compatibility basis |
| --- | --- | --- | --- |
| Driver | at least 580.65.06 (checked, never installed) | host profile `driver.min_version` | CUDA 13.0 release notes, driver table |
| CUDA toolkit (nvcc) | whatever the image provides, 13.x expected | preflight requires `nvcc` | needed only to build llama.cpp |
| Python | 3.12 (system `python3.12` or the sha256-verified `uv` 0.12.19 binary into `.cache`) | `bootstrap.sh` | `requirements.txt` markers use 3.12 |
| torch, torchvision | 2.14.0, 0.29.0 from `--index-url .../whl/cu130`, `--only-binary=:all:` | `.venv` | sm_89 and sm_120 in the cu130 arch list (checked on the host) |
| Project runtime | `requirements-dev.txt` (includes `requirements.txt`), hash-checked pysqlite3 0.6.1 wheel (`0665dae7...f29f`) | `.venv` | Ubuntu CI recipe |
| Editor stack | `requirements-editor.txt`, then `requirements-flux-private-eval.txt` with `--no-deps` (WeeLLM `f9330d1`, torchao 0.18.0, av, triton 3.8.0), then `pip install -e .` | `.venv` | N031; Linux wheels are a host-only risk |
| Build tools | cmake 4.4.3 and ninja 1.13.2 wheels only when the host has no cmake | `.venv` | project-local |
| SGLang | `sglang[diffusion]==0.5.21` + torch 2.13.0, torchvision 0.28.0, torchaudio 2.11.0 (cu130 index) | `.venv-sglang` | sglang pins torch 2.13.0; torchvision and torchaudio pairs taken from the vLLM 0.30.0 requirements |
| vLLM | `vllm==0.29.0`, `vllm-gguf-plugin==0.0.5`, vLLM-Omni editable from the PR 7759 head commit (unreleased, dev-only) | `.venv-vllm` | recipe pairing |

Pins are single-sourced in `scripts/vast/common.sh` (main env) and the two serve scripts; `tests/unit/test_vast_kit.py` checks them against `requirements-sam3-cu130.txt`, `requirements.txt` and the docs. RTX 5090: the same wheels apply; driver 580 is required for sm_120 and CUDA 13 anyway.

## VLM choice and VRAM budget (decision 218)

The dev default stays Qwen3.5-2B in `configs/dev.yaml`. The Vast profile `configs/evaluation/vast-l40s.local.yaml` is generated from `dev.yaml` by `python -m image_correction.vast_host profile` (the existing derived-profile mechanism: `configs/evaluation/*.local.yaml`, gitignored) and changes only the VLM identity, the Linux llama.cpp runtime and the sizing keys (`test_derived_profile_changes_only_the_vlm_and_runtime_keys`). The VLM path is llama.cpp's `llama-server` (`runtime: llama_cpp`, managed by the project), not WeeLLM; WeeLLM drives only the managed FLUX.2 and Qwen-Image editors.

Embedding on the host (R3-VAST-EMBED-RENDER; decisions 222, 265, 426). Since decision 426 `dev.yaml` carries only a loopback client of the embedding service (`knowledge.embedding`, `dtype: null`), so the host's bfloat16 (decision 222) lives in a second generated file, `configs/evaluation/vast-<gpu>-embedding.local.yaml`, rendered by the same `profile` command from `configs/services/embedding.example.yaml` (`render_vast_embedding_profile`). It overrides only `engine.dtype`, the GPU index (`gpu_ids` and its budget key), and the documented loopback pairing of an SSH-tunnelled service (`api.bind_host` 127.0.0.1, the host port, `allow_remote_bind: false`, `tls.mode: none`, `inbound_api_key_file` equal to the client's `service_api_key_file`); the tunnel is the encrypted channel and the service key stays required (decision 265). The GPU index and port are required host-profile values (`derived_profile.embedding_gpu_id`, `embedding_port`, in every `configs/vast/*.json`); the port must equal the port of the dev profile's client, or the render is refused. `plan-embedding-verify` and `plan-embedding-smoke` take this file as `--config` (`{embedding_config}`); before this change they were handed the dev-derived file, which has no top-level `embedding:` section, so `embedding-bootstrap` and `embedding-live-smoke` could not read it (code inspection; the commands were not run). Not run: serving the rendered profile on a GPU host (GPU 0 `share: exclusive` with the example's `host_service_set` is schema-valid but unqualified beside the resident VLM; the plan runs the embedding step as a `heavy` step).

Cap rule: `effective_cap = min(budget_bytes, (physical_MiB - headroom_MiB) * 1 MiB)`. The 45 GB budget is decimal bytes (45,000,000,000), which is below the L40S physical minus 1024 MiB headroom (about 47.2 GB), so the cap is 45e9. On an RTX 5090 the cap becomes 33,117,175,808 B.

VLM estimate at context 28672 (raised from 16384 so the per-slot context holds the 8192-token output limit, R3-TOKEN-CONFIG), 2 slots, 99 GPU layers, f16 KV, f32 recurrent state (`estimate_vlm_vram`, geometry from the pinned `config.json`):

| Component | Bytes |
| --- | --- |
| Weights (UD-Q2_K_XL) | 9,828,981,664 |
| Projector (F16) | 927,607,488 |
| KV cache: 28672 x 16 full-attention layers x 2 x 4 heads x 256 x 2 B | 1,879,048,192 |
| Recurrent state: 2 slots x 48 linear layers x ((4-1) x 10240 + 48 x 128 x 128) x 4 B | 313,786,368 |
| Compute buffers (profile allowance, 2048 MiB) | 2,147,483,648 |
| CUDA context (profile allowance, 600 MiB) | 629,145,600 |
| Total (estimate, to be compared with the measured peak) | 15,726,052,960 |

Which service may stay resident beside the VLM (weights from manifests plus an activation allowance; estimates, `plan_residency`):

| Service | Alone fits (L40S / 5090) | With VLM fits (L40S / 5090) |
| --- | --- | --- |
| SAM 3 | yes / yes | yes / yes |
| FLUX.2 Klein managed (WeeLLM) | yes / yes | yes / yes |
| Qwen-Image-2.1 managed (WeeLLM) | yes / yes | yes / **no** |
| SGLang Qwen-Image-2.1 bf16 snapshot | yes / **no** | **no** / no |
| vLLM-Omni FLUX.2 Klein 4B bf16 | yes / yes | yes / **no** |

The pipeline still holds one heavy model at a time through the host GPU lease; the plan only says which pairs could overlap. The runtime scripts and the plan never rely on co-residency: `run_plan` waits for release after every heavy step.

Enforcement (`vram` block of the host profile; budget, headroom, idle limit, watch interval and release wait are configuration):

- llama.cpp: context, slots and GPU layers are sized in the profile so the estimate fits; the VLM weights are fixed by the registry.
- vLLM: `--gpu-memory-utilization` = cap fraction rounded down (0.93 on the L40S, 0.96 on the 5090).
- SGLang Diffusion: no documented memory-fraction flag; the cap is enforced by the watcher.
- Every GPU step and every served runtime runs under `VramWatcher`, which samples `nvidia-smi` and terminates the process group on overrun. Preflight verifies physical VRAM and the cap; `bootstrap verify` and `gpu-free` verify idleness; every serve run checks release after stop.
- Mixed GPU lease (`host_lease`) values in the generated profile come from `dev.yaml` unchanged.

RTX 5090 differences: cap 33.1 GB; vLLM fraction 0.96; `cuda_architecture` 120; SGLang bf16 Qwen snapshot does not fit alone, so `serve-sglang` would be killed by the watcher or fail to load (leave it out: run the other serve steps with `run_plan.sh --only <id>`); Qwen managed and vLLM FLUX cannot sit beside the VLM. `configs/vast/rtx5090-host.json` differs from the L40S file only in `host_id`, name fragment, compute capability, architecture and physical VRAM (tested).

MTP draft model (`MTP/mtp-Qwen3.8-27B-Q4_0.gguf`): `not_run`. The pinned launcher has no speculative-decoding flags and nothing here documents b10883 support for this model, so no draft file is downloaded or passed.

## SGLang and vLLM support matrix

| Runtime | Qwen-Image-2.1 generate | Qwen-Image-2.1 edit (project route) | FLUX.2 Klein 4B | GGUF |
| --- | --- | --- | --- | --- |
| SGLang 0.5.21 Diffusion | served and probed (`serve_sglang.sh run --probe`) | contract derived from source (below); live qualification `not_run` | not served | transformer GGUF via `--component-weights-paths.transformer`; documented for native-name Q4_0 exports only, so the dev Q4_K_M export is `unverified`; fallback `--weights-format bf16` |
| vLLM 0.29.0 + vLLM-Omni PR 7759 head | served and probed (bf16, text-encoder FP8, VAE tiling); unreleased, dev-only | not qualified | served and probed with a GGUF transformer (plugin adapter) | Qwen-Image-2.1 `unsupported` (no adapter); FLUX.2 Klein supported |

The full runtime x model x format x fit table is in `tasks/archive/closed-20261231/R3_VAST_READY_TASK.md` (a2). The probe is a smoke (one 1024x1024 Images Generations request and one multipart Images Edit request, decodable image recorded with sha256). It is not a capability qualification; the endpoint is not advertised by any profile.

### SGLang Qwen-Image-2.1 prompt contract (derived from source)

`configs/external-sglang-qwen-image-2-1.example.yaml` now loads. Derivation (SGLang v0.5.21 and `main:f9c2791460b3` agree on the template, the sizing and the position accounting): each condition image is resized so its side is `max(32, round(sqrt(area * w / h) / 32) * 32)` with `area` the requested output height times width (not a fixed scalar as in the WeeLLM contract), and every image adds `max(h/16, w/16)` positions. This is the new project algorithm `qwen21-raw-template-rope-sglang-v1` (runtime label `sglang:0.5.21`, runtime id `sglang-diffusion`, `condition_resolution` null, size policy `runtime_default`). `require_supported_qwen_prompt_mapping` accepts exactly two triples, the verified WeeLLM one and this one. The tokenizer path is the `processor/` folder of the bf16 Diffusers snapshot (its files equal `QWEN_PROCESSOR_FILES`). `max_reference_images` stays 0 until SGLang's reference cap is confirmed from source, and the evidence digest is still the all-zero placeholder: nothing here qualifies the endpoint (`not_run`). The a1 reconciliation note stands: the example's old label `main:f9c2791460b3` was replaced by the tagged `sglang:0.5.21` the host serves.

### Optional Qwen-Image-2.1 Turbo GGUF (decision 223)

Observed on 2026-10-09, unpinned: repository `DogukanUrker/Qwen-Image-2.1-Turbo-GGUF` at `3d7159866601d29fb3596b1e233cafdd71c9e55e`, `qwen-image-2.1-turbo-Q4_K.gguf`, 4,050,916,384 B, sha256 `f8d5611b495848b632f8ae14dc7da6525fe2796eb80998f8dee5e04d0a2f69eb`, 8 steps, cfg 1.0. Recorded in the host profiles as `optional_variants.qwen_image_turbo`, disabled, with null manifest, revision and hash until the PM pins them. Runtime verdicts: WeeLLM `unverified`, SGLang `unsupported`, vLLM-Omni `unsupported`; Q4_K_M stays the dev artifact.

## Ordered run plan (L40S, serial estimate; times are estimates, not measurements)

Decision 505 supersedes the serial table below. The current L40S plan omits the serve phase and reserves 20 minutes of its 480-minute limit for evidence transfer and teardown. See [current estimates and dependencies](../../tasks/R3_L40S_READINESS.md#schedule-sensitivity). The earlier table covers optional SGLang and vLLM-Omni scripts.

Source of truth: `configs/vast/l40s-host.json`; print it with `bash scripts/vast/run_plan.sh --list`. `--list --phase <p>` and `--only <id>` narrow the listing. `run_plan.sh --only <id>` reruns exactly that step in any phase: its `depends_on` entries outside the named steps are not checked (they ran earlier), and the run says so (`NOTE` lines, `ignored_dependencies` in `plan-report.json`); a named dependency that fails still blocks its dependent. Teardown: a step's process group gets SIGTERM, then SIGKILL for every member still alive after the grace period (a leader that exits early does not end the wait); the runner waits `2 x terminate_grace_seconds + watch_interval_seconds + 10 s` so that it never kills a serve script in the middle of its own cleanup.

| Window (min) | Steps | What | If it fails or an input is missing |
| --- | --- | --- | --- |
| 0-32 | preflight, prereqs, layout, python, venv, torch, deps, profile, editor-deps | host checks, apt prerequisites, pinned uv and Python 3.12, `.venv`, cu130 torch, project, derived profile, WeeLLM stack | blocking steps stop; `editor-deps` soft |
| 32-58 | fetch group, verify | VLM pair and llama.cpp build overlap with the SAM 3, embedding, SDXL, FLUX.2, Qwen-Image-2.1, SGLang and vLLM downloads and both runtime installs; evidence and CUDA matmul | no VLM: stop; soft steps `not_run` |
| 58-102 | plan-doctor, plan-qwen-verify, plan-vlm-*, plan-sam3-*, plan-embedding-* | 27B planner schema and concurrency, SAM 3, embedding | record failure, continue |
| 102-190 | plan-flux-*, plan-qwen-*, plan-sdxl-* | FLUX.2 Klein, Qwen-Image-2.1 with two references, SDXL inpainting: base qualification then coalescing | service step `not_run` if live failed |
| 190-354 | requal-{flux,qwen,qwen-2048,sdxl}-images-edit, flow-generation, flow-edit, flow-generate-edit | Batch C (decisions 459-461, 483): the images-edit qualifier per route (`scripts/vast/with_source_digest.sh` appends the SHA-256 of the staged source) and the three 30-job flow runs through `scripts/r3_e2e/run_generation_e2e.py` | `not_run: missing_input` until the operator supplies the registered plans, the flow profiles (`vast-flow-*.local.yaml`, preflight, client) and the source image; the flow steps start no listener ([round plan](R3-vast-round-plan.md) G12) |
| 354-420 | serve-sglang, serve-vllm-flux, serve-vllm-qwen | probe generation and edit, stop, verify VRAM release | `not_run`, keep the log; the 360 min `session.deadline_minutes` falls inside this window, so the guard cuts the serve steps (PM decision pending user review) |

Steps that need input files (`runs/vast-inputs/...`) are `not_run` with `missing_input:` until the files are copied. A failed blocking step, an expired deadline, or a heavy runtime that does not free VRAM (idle limit 600 MiB, wait 90 s) makes later steps `not_run` instead of continuing on a dirty GPU. Results on a 45 GB L40S are not 8 GB evidence and must be labelled so in the run report. The Images Edit qualifier now has a Linux owner path (`LinuxOwnedProcess`, tested with doubles); the live Linux qualification is `not_run`.

### Windows-specific items

- `llama-b10883-windows-x86_64-cuda13.json` and `*-windows-cu130.lock`: not used on Linux.
- `dev.yaml` points at Windows executables; the generated profile replaces them with the Linux source build paths.
- The keyed Images Edit live qualifier gained a Linux process owner in a2 (same logic, platform adapter); its live run on Linux is `not_run`.

## Transfer and credentials

1. After the user authorizes the rental, record its original UTC Unix start in seconds at provisioning. Keep the provider destruction deadline visible. Use `bash scripts/vast/make_bundle.sh <branch>` from a clean approved checkout. Run its printed `vast_remote_session stage` command with project Python, the expected branch and commit, pinned connection, selected `--remote-profile` and original `--rental-start-epoch`. The configured host profile, authenticated session and checkout are verified during staging. Only project Python handles the token. Smoke inputs are separate from the approved [data transfer](../../tasks/R3_L40S_READINESS.md#remaining-offline-dependencies).

   For a registered transfer, first review the entire allowed input tree. The packer includes registered subtrees. In a clean checkout use project Python with `-m image_correction.vast_flow_profile --project-root . transfer-list --output-dir runs/<new-pair-directory>`. Inspect the complete member list and obtain approval for the SHA-256 of the exact `MANIFEST.json` bytes. Add both `--transfer-dir runs/<new-pair-directory>` and `--transfer-manifest-sha256 <approved-digest>` to the stage command. Omit both to skip the registered transfer. The directory must contain only `MANIFEST.json` and `transfer.tar`. A digest computed from an unreviewed directory does not establish permission.

   Allow disk space for a private snapshot and the host copy. Validation, pre-venv rental proof and streaming share the original time limits. The receiver checks the selected host profile and placement command, manifest, archive and members before publishing under the effective `transfer_dir` (`runs/vast-transfer` here). An existing destination is a conflict. Preserve any uncertain receipt and pending data for review after a lost response. Never restage blindly. The later `place-transfer` step uses this pair. Source-edit approvals are separate.

2. Use the same explicit host profile for the supervised gate. On the host set `HOST_PROFILE` to the matching project-relative path, e.g. `configs/vast/l40s-host.json`. Run `bash scripts/vast/run_plan.sh --host-profile "$HOST_PROFILE" --phase bootstrap` and then `bash scripts/vast/run_plan.sh --host-profile "$HOST_PROFILE" --phase plan`. Preview each with `--dry-run`. The standalone bootstrap script only guards admission. The supervised paths use the original boot-bound `.cache/vast/rental-origin` receipt. Do not reset after staging, scrub or reconnect. An absent, expired or mismatched receipt stops live work.
3. After the supervised host plan stops, follow [evidence return](#returning-supervised-host-evidence). Keep the original provider destruction deadline even if the return is incomplete.
4. For the separate remote controller, keep the original epoch on `run`. The finish reserve must cover two configured stop waits and one SSH command timeout. A failed stop or uncertain release preserves remote runtime evidence. Collect approved artifacts only after verified shutdown. The operator must destroy the instance by the original UTC cutoff even if transfer is incomplete. A client timeout cannot confirm provider destruction. Only a matching local approval and host receipt allow the two registered input files to be omitted from the evidence pull. All other files still count. Check the [evidence volume](../../tasks/R3_L40S_READINESS.md#evidence-volume) before choosing this controller for a full run.

### Returning supervised host evidence

Use the operator’s project interpreter and the same pinned SSH connection as staging. Confirm the foreground host plan and all owned writers have exited. The GPU must be released. Select the original rental start, authorized deadline, exact checkout and remote profile. Supply explicit positive whole-inventory limits consistent with approved scope, available local disk and the remaining transfer window. No authorization is implicit in the example.

```text
python -m image_correction.vast_remote_session collect-evidence --project-root . --remote-profile configs/vast/l40s-remote.json <original-connection-arguments> --host-key-fingerprint <original-fingerprint> --rental-start-epoch <utc-seconds> --deadline-minutes <original-limit> --expect-commit <staged-sha> --run-id <fresh-collection-id> --max-total-files <approved-count> --max-total-bytes <approved-bytes> --confirm-host-stopped --confirm-live
```

The fixed scope is ordinary files under the host’s `runs/` tree. No arbitrary remote paths, profiles, credentials or scratch directories. A present registered input pair requires both local and host receipts. Only that exact pair may be left out. The command refuses unsafe entries and individual files over the profile limit. It never restarts the plan or deletes remote data. Use a fresh approved checkout and keep local input, configuration and method records for later digest comparisons.

For the L40S profile each batch is bounded by 200 files and 256 MiB in total, with a 120-second command timeout. At minute 460 there are at most 16 minutes for the complete inventory, transfers, final inventory and verification, then two minutes for child cleanup and two for destruction. An earlier cutoff wins. Link capacity and the actual volume are unmeasured. The receipt `collection-complete.json` under the configured local evidence directory and collection ID proves that the verified inventory returned. Missing receipt means incomplete. Neither result establishes benchmark quality or provider destruction.

### Host credentials

| Credential file on the host | Needed by | Without it |
| --- | --- | --- |
| `.secrets/huggingface.token` | `artifacts-sam3`, `plan-sam3-*` | `not_run` |
| generated `.secrets/sglang-diffusion-images.api-key`, `.secrets/vllm-omni-images.api-key` | serve scripts and probe | created fresh (0600) per run, deleted after the run, redacted from logs |
| Gemini or Anthropic keys | none of the planned steps | cloud steps are not part of this plan |

## Named host-only risks and fallbacks

| Risk | Fallback |
| --- | --- |
| `nvcc` or the CUDA toolkit missing | preflight fails before any download; pick an image with a CUDA devel toolchain |
| llama.cpp b10883 cannot load the `qwen35` 27B GGUF or its projector | `plan-qwen-verify`/`plan-vlm-*` fail or `not_run`; no substitution; report the server log |
| CUDA libraries unresolved for `llama-server` (RUNPATH) | `bootstrap verify` runs `ldd` and stops |
| torch 2.14 cu130 on sm_89/sm_120 | `verify` runs a matmul and prints the arch list; no other index is substituted |
| WeeLLM, torchao, av or triton Linux wheel missing | `editor-deps` soft-fails; managed FLUX/Qwen steps `not_run` |
| the pinned `uv` binary cannot be fetched or fails its sha256 | the `python` step stops (the binary comes from the HTTPS release asset and never needs pip); a venv-capable system `python3.12` is used when present, but the SGLang and vLLM venvs still need `uv` |
| SGLang or vLLM flags (`--host`, `/health`) differ | the scripts read the full `--help` and refuse to start when a flag the command uses is not listed (`help_requires`; dynamic `--component-weights-paths.*` exempt); there is no fallback health check; SGLang has no key option, so the loopback proxy enforces the key, and vLLM reads it from `VLLM_API_KEY`, so it is not on a command line; runtime logs are redacted afterwards |
| vLLM-Omni PR 7759 head does not launch Qwen-Image-2.1 | `serve-vllm-qwen` records the log; a finding about the unreleased revision, not a kit defect; alternative head PR 8099 recorded |
| SGLang cannot load the third-party Q4_K_M transformer GGUF | rerun `serve_sglang.sh run --probe --weights-format bf16` (fits by SGLang's documented peak) |
| torch 2.13 resolution inside `.venv-sglang`/`.venv-vllm` | those serve steps `not_run` |
| VRAM estimate versus measured | the watcher peak is recorded; overrun kills the group and fails the step |
| 27B request latency above the 300 s timeout | step fails with a timeout; timeouts are profile values |
| Qwen route reference count (two references) | reported by the live step |
| Gated SAM 3 approval for the token's account | `not_run` |

## Status

Written 2026-10-09 (a1) and updated (a2) with CPU tests, `bash -n` and dry runs only. Nothing was installed, downloaded or run on a GPU or on Linux. Open items are in `tasks/archive/closed-20261231/R3_VAST_READY_TASK.md`.
