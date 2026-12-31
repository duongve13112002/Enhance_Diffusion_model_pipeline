# N040: WP12-C Docker base image digest resolution

Status: active. Author/owner: sonnet-implementer-medium (delegated by the PM). Created: 2026-09-26. Not superseded.

## Question and purpose

WP12-C (`tasks/archive/closed-20261231/R2_WP12_INDEPENDENT_SERVICES_TASK.md`, WP12-C brief) requires
every project-service Dockerfile to use a digest-pinned base image: a
`nvidia/cuda` runtime image from the same CUDA line as that service's tested
dependency profile for GPU services, or a digest-pinned Python base for
CPU-only services (user decision 38, `tasks/STATUS.md`). This note records the
exact read-only registry queries used to resolve those digests, so the pin is
reproducible and never invented. CLAUDE.md section 5 classifies a base-image
digest as artifact-bound: an immutable identity, not a user setting.

## Sources and evidence

Evidence type: live read-only Docker Hub Registry HTTP API query (documentation
tier: official registry API, not a claim about image contents beyond what the
API reports). Accessed 2026-09-26 from this session via PowerShell
`Invoke-RestMethod`. No image was pulled, built or run; no Docker daemon was
used. Both queries are unauthenticated `GET` requests against
`https://registry.hub.docker.com/v2/repositories/<namespace>/<repo>/tags/`.

### CUDA runtime base

The project's tested GPU dependency profile pins `torch==2.14.0+cu130` /
`torchvision==0.29.0+cu130` (`requirements-sam3-cu130.txt`,
`docs/dependencies-and-environments.md`), i.e. CUDA 13.0. User decision 38
requires the runtime image to cover Blackwell (sm_120, the user's 8 GB
development GPU per `tasks/STATUS.md` item 32) and the H200 (Hopper, sm_90).
CUDA 13.0 supports both compute capabilities per NVIDIA's published CUDA 13.0
release notes (compatibility table; not independently re-verified in this
pass beyond the user's own statement of the requirement).

Query:

```
GET https://registry.hub.docker.com/v2/repositories/nvidia/cuda/tags/?name=13.0&page_size=100
```

Result (filtered to `*-runtime-ubuntu24.04` tags, newest `13.0.x` line):

| Tag | Manifest-list digest | `linux/amd64` digest | `last_updated` |
|---|---|---|---|
| `13.0.3-runtime-ubuntu24.04` | `sha256:76f46f3e649824ebd3685d3d86c42b0ea62af04f59242f419f56cd5804a72efb` | `sha256:1d66a0c2041af1dfff8a13072a2e8f0543bbdf7a44224c2c96fd9d6445fb7c9a` | 2026-04-14 |
| `13.0.2-runtime-ubuntu24.04` | (superseded) | (superseded) | 2025-11-05 |

Selected: `13.0.3-runtime-ubuntu24.04`, pinned in every GPU Dockerfile as
`FROM nvidia/cuda:13.0.3-runtime-ubuntu24.04@sha256:1d66a0c2041af1dfff8a13072a2e8f0543bbdf7a44224c2c96fd9d6445fb7c9a`
(the `linux/amd64`-specific digest, matching the project's `linux/amd64`
H200 and Windows/RTX-5070-Laptop-via-WSL2 targets; every project host is
`linux/amd64`, so pinning the platform-specific digest rather than the
manifest-list digest is deliberate and slightly stricter).

`ubuntu24.04` matches the CI Ubuntu pin in
`docs/note/N013-github-actions-ubuntu-runner-pin.md`. The `runtime` variant
(not `base` or `devel`) was chosen because it ships the CUDA runtime shared
libraries (`libcudart`, `libcublas`, `libcudnn` is not required — no cuDNN
variant was selected because none of SAM 3/editor/embedding's installed-source
inspection notes record a hard cuDNN dependency) that a prebuilt PyTorch cu130
wheel or the VLM's mounted `llama-server` binary needs to load, without the
much larger `devel` toolchain that is never used at runtime (nothing in this
project compiles CUDA code inside the container).

### CPU-only Python base

The CPU-only services (correction, knowledge) have no GPU field in their
settings classes (confirmed in `docs/note/N036-wp12-service-independence-audit.md`)
and the project's Python version constraint is `>=3.12,<3.13`
(`pyproject.toml`).

Query:

```
GET https://registry.hub.docker.com/v2/repositories/library/python/tags/?name=3.12-slim&page_size=100
```

Result (tag `3.12-slim`):

| Manifest-list digest | `linux/amd64` digest | `last_updated` |
|---|---|---|
| `sha256:f77ac9e44ae96ef2c90b8053ea08c31f8be030f824196b0ae4db6d462c84e51f` | `sha256:44ff437bba879d4941b710a369a8f19266aea34b29002807f0c487fabc9eec9b` | 2026-09-25 |

Selected: pinned in both CPU Dockerfiles as
`FROM python:3.12-slim@sha256:44ff437bba879d4941b710a369a8f19266aea34b29002807f0c487fabc9eec9b`
(the `linux/amd64`-specific digest, for the same reason as above).

### GPU wheel index (not a digest; recorded for completeness)

The Dockerfiles install `torch==2.14.0+cu130`/`torchvision==0.29.0+cu130` from
`https://download.pytorch.org/whl/cu130`, following the same naming
convention `docs/note/N007-sprint3-sam3-transformers-planning.md` already
verified for the CPU index
(`https://download.pytorch.org/whl/cpu/torch/`). The `cu130` index itself was
**not** re-queried in this pass (no `pip install` or wheel-index HTTP request
was made; the image build stays `not_run`). This is recorded as an open item
below, not a verified fact.

## Findings

- Both base images are pinned by a `linux/amd64`-specific manifest digest,
  resolved from the live registry on 2026-09-26, and recorded here with the
  exact query and both the manifest-list and platform-specific digests.
- No digest was invented, guessed, or copied from training data; each was
  read directly from the registry response in this session.
- The CUDA image choice (`runtime`, not `base`/`devel`) is a documented
  engineering choice, not an artifact-bound fact from the registry query
  itself — recorded as such.

## Decision impact and tradeoffs

- `deploy/docker/sam3.Dockerfile`, `deploy/docker/editor.Dockerfile`,
  `deploy/docker/embedding.Dockerfile`, `deploy/docker/vlm.Dockerfile` pin the
  CUDA digest above.
- `deploy/docker/correction.Dockerfile`, `deploy/docker/knowledge.Dockerfile`
  pin the Python digest above.
- `tests/unit/test_wp12c_docker_compose.py` asserts every `FROM` line in
  `deploy/docker/*.Dockerfile` carries an `@sha256:` digest (not merely a
  tag), so a future edit that drops the pin fails the CPU suite.
- Alternative considered and rejected: pinning only the manifest-list digest.
  Rejected because every current and planned project host is `linux/amd64`,
  and the platform-specific digest is a strictly narrower (safer) pin for
  that single-architecture fleet.

## Validation still required

- The `cu130` PyTorch wheel index has not been queried or resolved against a
  real `pip install` in this pass; WP12-B or a future live phase should
  record the actual resolved wheel filenames/hashes the first time this image
  is really built.
- The image build itself (`docker build`) and the container start are
  `not_run`; this note only establishes the base-layer identity.
- Re-run this query before any future rebuild if the pinned tag's registry
  entry becomes unavailable (image retention/removal), and update this note
  and every Dockerfile together.

## Index update

Added as row N040 in `docs/note/README.md` with purpose, usage
(`deploy/docker/*.Dockerfile`) and evidence status (live read-only registry
query, no image pull/build/run).
