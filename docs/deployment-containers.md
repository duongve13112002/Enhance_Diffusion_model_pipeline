# Deployment containers (R2 WP12-C)

Build and run facts for the per-service Dockerfiles and example compose file
added in WP12-C. This is a build/run reference only; the full deployment
guide (topology, TLS material generation, cluster runbook) is WP12-D. The
image build and container start are `not_run` in this phase; see
`docs/note/N040-wp12c-docker-base-image-digests.md` for how the base image
digests were resolved and `tests/unit/test_wp12c_docker_compose.py` for the
static rules enforced on every push.

## Layout

- `deploy/docker/<service>.Dockerfile` — one Dockerfile per service:
  `correction`, `vlm`, `sam3`, `editor`, `knowledge`, `embedding`.
- `deploy/compose.example.yaml` — one container per service, each started
  from its standalone example profile in `configs/services/`.
- `deploy/README.md` — build command reference.

## Base images

| Service | Base | Reason |
|---|---|---|
| `correction`, `knowledge` | `python:3.12-slim@sha256:44ff437b...` | No GPU field on either service's settings class (`docs/note/N036-wp12-service-independence-audit.md`); correction and knowledge dispatch to GPU services over HTTP. |
| `sam3`, `editor`, `embedding`, `vlm` | `nvidia/cuda:13.0.3-runtime-ubuntu24.04@sha256:1d66a0c2...` | Matches the tested `torch==2.14.0+cu130` dependency profile (`docs/dependencies-and-environments.md`); covers Hopper (H200, sm_90) and Blackwell (sm_120) per user decision 38. |

Both digests were resolved with a read-only Docker Hub Registry API query;
see N040 for the exact query, date and both the manifest-list and
`linux/amd64`-specific digest. Every `FROM` line pins the `linux/amd64`
digest, since every current and planned host is `linux/amd64`.

## Dependency installs

Every image installs only from the project's pinned requirement files
(`docs/dependencies-and-environments.md`), in the documented order: the
platform Torch profile first (from
`https://download.pytorch.org/whl/cu130` for GPU services), then the
service's requirement file(s). The `editor` image additionally installs
`requirements-flux-private-eval.txt` with `--no-deps --no-build-isolation`
(the documented WeeLLM/Diffusers recipe), because one editor image must serve
SDXL, FLUX.2 Klein or Qwen-Image-2.1 depending on the mounted profile and
`--service-id`.

No image installs `requirements-dev.txt` (the test/lint tooling profile); a
runtime image must never ship that profile (PM follow-up, WP12-C).
`requirements-build.txt` holds only the pinned build-backend bootstrap
(`setuptools==84.0.0`, the single source of truth also included by
`requirements-dev.txt`) and is copied/installed only where a Dockerfile
genuinely runs a `--no-build-isolation` install. `sam3`, `embedding`, `vlm`,
`correction` and `knowledge` need it only for their final
`pip install --no-build-isolation .` step, because their own service-specific
requirement files install prebuilt wheels only. `editor` needs it earlier,
before `requirements-editor.txt` and `requirements-flux-private-eval.txt`
(both real source builds of Git-pinned packages), in addition to the final
local-package build. `tests/unit/test_wp12c_docker_compose.py` enforces both
that no Dockerfile references `requirements-dev.txt` and that every
`pip install -r <file>` names a file actually COPYed into that image.

## Known capability limit: VLM / llama.cpp on Linux

The only pinned llama.cpp artifact manifest in this repository is
`configs/artifacts/llama-b10883-windows-x86_64-cuda13.json` — a Windows
release archive. No Linux llama.cpp b10883 CUDA build is pinned by hash
anywhere in the project (`vision.runtime_os: linux` exists as a schema
option in `config.py`, but no `configs/artifacts/*linux*` manifest backs it).

Per CLAUDE.md section 6, a Dockerfile must never invent a download URL for an
unpinned artifact. `deploy/docker/vlm.Dockerfile` therefore builds and ships
only the project's own Python gateway (`vlm_gateway.py`, pure `httpx`/
`fastapi`/`uvicorn`, no Torch dependency) on the pinned CUDA runtime base (so
a correctly mounted `llama-server` binary can still resolve CUDA runtime
libraries). It does not bundle a `llama-server` executable. Until an operator
separately verifies and pins a Linux llama.cpp release (a new
`configs/artifacts/*.json` manifest plus a `linux` runtime profile), this
image can only run the VLM gateway in `external` vision mode, pointing at a
VLM served from elsewhere. This is a documented capability limit, not a
placeholder implementation.

## Compose network-identity gap

The mounted example profiles under `configs/services/` use placeholder
internal hostnames (for example `https://editor.internal.example:8443/v1`)
for inter-service `base_url` fields, matching the WP12-A1/A2 examples as
committed. `deploy/compose.example.yaml` does not rewrite these to Docker
Compose service DNS names (`https://editor-sdxl:8100/v1`), and does not
generate matching TLS certificate SANs. Wiring a real inter-container
network identity (hostnames, SANs, DNS) is deployment-guide (WP12-D) and
live-cluster (WP12-B step 8) work; this phase only proves that each
container starts from its own standalone profile with the mounts, key files
and GPU reservation its profile requires.

## Adding another editor backend to compose

`deploy/docker/editor.Dockerfile` builds one image that serves whichever
backend the mounted profile and `--service-id` select. `editor-sdxl` is the
only instance in the example compose file because
`configs/services/editor-sdxl.example.yaml` is the only tracked standalone
editor profile at the time of writing. Adding a FLUX.2 Klein or
Qwen-Image-2.1 instance is: add a new
`configs/services/editor-<backend>.example.yaml` profile, then add another
compose service block that reuses `deploy/docker/editor.Dockerfile` with that
profile's path and `--service-id`; no Dockerfile change is needed.

## Related documents

- [dependencies-and-environments.md](dependencies-and-environments.md) — the
  requirement files each Dockerfile installs from.
- [gpu-execution.md](gpu-execution.md) — GPU sharing modes
  (`dedicated`/`host_lease`) that `gpu_sharing.lease_directory` in every
  profile, and the shared `.tmp/gpu-leases` compose volume, support.
- [model-storage.md](model-storage.md) — why `models/` is mounted read-only
  and never copied into an image.
- [note/N040-wp12c-docker-base-image-digests.md](note/N040-wp12c-docker-base-image-digests.md) — base image digest resolution.
- [note/N036-wp12-service-independence-audit.md](note/N036-wp12-service-independence-audit.md) — per-service GPU/auth/TLS facts this phase builds on.
