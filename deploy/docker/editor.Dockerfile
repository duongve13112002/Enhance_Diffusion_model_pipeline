# syntax=docker/dockerfile:1
#
# R2 WP12-C: standalone local-editor service image (`editor-serve`).
# One image serves any one of SDXL inpainting, FLUX.2 Klein or Qwen-Image-2.1;
# the mounted profile and `--service-id` select the backend at container start
# (WP12-C brief). Build context is the project root (see deploy/README.md).
#
# The base digest is artifact-bound (CLAUDE.md section 5): the exact tested
# CUDA 13.0 runtime identity for this service's dependency profile
# (torch==2.14.0+cu130, docs/dependencies-and-environments.md R2 WP1 section),
# not a user-configurable value. Resolved by a read-only Docker Hub registry
# query; see docs/note/N040-wp12c-docker-base-image-digests.md. CUDA 13.0
# covers Hopper (H200, sm_90) and Blackwell (sm_120) per user decision 38.
FROM nvidia/cuda:13.0.3-runtime-ubuntu24.04@sha256:1d66a0c2041af1dfff8a13072a2e8f0543bbdf7a44224c2c96fd9d6445fb7c9a

# Safety-bound: one shared non-root UID/GID across every project service image.
ARG SERVICE_UID=10001
ARG SERVICE_GID=10001

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       python3 python3-venv python3-pip ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid "${SERVICE_GID}" imgcorrection \
    && useradd --uid "${SERVICE_UID}" --gid "${SERVICE_GID}" --create-home \
       --shell /usr/sbin/nologin imgcorrection

WORKDIR /app

RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

# Install order follows docs/dependencies-and-environments.md exactly: the
# platform Torch profile, then the editor profile with --no-build-isolation
# (the pinned Diffusers Git commit needs the pinned setuptools, not a floating
# build backend), then the private FLUX/WeeLLM addition with --no-deps
# --no-build-isolation (WeeLLM's unpinned "diffusers @ git+..." dependency
# cannot be reconciled with the exact pinned commit by the resolver).
#
# QA fix round (WP12-C): no inline package or version literal anywhere in this
# file (not the WeeLLM commit, not av/torchao, not torch/torchvision). Every
# install reads only from a COPYed tracked requirements file, so this
# Dockerfile can never go stale against the WeeLLM pin the way the earlier
# inline ``@df785ea5...`` did (the tracked pin moved to ``de0fa799...`` while
# that literal sat here unchanged). requirements-flux-private-eval.txt already
# starts with ``-r requirements-editor.txt`` (docs/dependencies-and-environments.md),
# so installing it a second time with --no-deps --no-build-isolation only
# reinstalls its already-satisfied editor pins as no-ops and adds av/torchao/
# WeeLLM without WeeLLM's own (unpinned) transitive dependency resolution. Its
# Linux triton pin matches the triton~=3.8.0 that the PyPI torch==2.14.0 wheel
# requires; `pip check` below fails the build if the installed Torch build
# requires another triton release (R3 decision 158, N031 addendum).
#
# WeeLLM license: R2 user decision 2 (2026-09-24) accepts WeeLLM as MIT (its
# pyproject.toml declares MIT; the repository has no LICENSE text file). The
# file name requirements-flux-private-eval.txt is historical. The editor
# loaders refuse an installed WeeLLM whose package metadata does not declare
# MIT (see that file's header and N031).
#
# requirements-build.txt (not requirements-dev.txt) supplies the build backend
# here (PM follow-up, WP12-C): a runtime image must never install
# requirements-dev.txt (test/lint tooling). This install genuinely needs the
# build bootstrap early, because requirements-editor.txt and
# requirements-flux-private-eval.txt are each installed with
# --no-build-isolation (real source builds of the pinned Diffusers Git commit
# and of WeeLLM), not just the final local-package build below.
COPY requirements.txt requirements-build.txt requirements-sam3-cu130.txt requirements-editor.txt requirements-flux-private-eval.txt ./
RUN pip install --no-cache-dir -r requirements-build.txt \
    && pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cu130 \
       -r requirements-sam3-cu130.txt \
    && pip install --no-cache-dir --no-build-isolation -r requirements-editor.txt \
    && pip install --no-cache-dir --no-deps --no-build-isolation -r requirements-flux-private-eval.txt \
    && pip check

COPY pyproject.toml ./
COPY src ./src
# The build backend is already installed above (requirements-build.txt), so
# this final local-package build does not need to install it again.
RUN pip install --no-cache-dir --no-build-isolation .

# Protocol-bound: fixed container-internal mount points; no model, cache,
# secret or config content is copied into the image.
RUN mkdir -p /app/models /app/.cache /app/.tmp /app/runs /app/.secrets /app/data /app/configs /app/wheelhouse /app/build \
    && chown -R imgcorrection:imgcorrection /app /opt/venv

USER imgcorrection

ENTRYPOINT ["image-correction"]
# The default CMD serves the SDXL example route; compose overrides --config
# and --service-id per deployed backend (SDXL, FLUX.2 Klein or Qwen-Image-2.1).
CMD ["editor-serve", "--project-root", "/app", "--config", "/app/configs/services/editor-sdxl.example.yaml", "--service-id", "sdxl-editor"]
