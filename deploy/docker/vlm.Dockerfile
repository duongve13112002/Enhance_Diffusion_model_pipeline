# syntax=docker/dockerfile:1
#
# R2 WP12-C: standalone VLM gateway image (`vlm-serve`).
#
# CAPABILITY LIMIT (documented, not invented): this image installs only the
# project's authenticated Python gateway (vlm_gateway.py: httpx/fastapi/uvicorn,
# no torch dependency). It does NOT bundle a llama-server binary. The only
# pinned llama.cpp artifact manifest in this repository is
# configs/artifacts/llama-b10883-windows-x86_64-cuda13.json (Windows release
# archive; see docs/note/N036, N037 finding 6, N038). No Linux llama.cpp b10883
# CUDA release archive is pinned by hash anywhere in this project, so this
# Dockerfile cannot reproducibly acquire one; inventing a download URL here
# would violate CLAUDE.md section 6. An operator who has separately verified
# and pinned a Linux llama-server build (a configs/artifacts manifest plus a
# vision.runtime_os: linux profile) must mount that binary at the path named
# by vision.runtime_executable_path and the gateway's managed_local mode will
# launch it; until then this image can serve only in `external` vision mode.
#
# The base is still the pinned CUDA runtime image (not a CPU base), because a
# correctly mounted llama-server binary needs the CUDA runtime libraries
# (libcudart, libcublas, ...) present in the container to load for GPU
# offload. Build context is the project root (see deploy/README.md).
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
       python3 python3-venv python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid "${SERVICE_GID}" imgcorrection \
    && useradd --uid "${SERVICE_UID}" --gid "${SERVICE_GID}" --create-home \
       --shell /usr/sbin/nologin imgcorrection

WORKDIR /app

RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

# No inline package or version literal (QA fix round, WP12-C): both the build
# backend and the runtime deps come from tracked requirement files.
# requirements.txt installs only prebuilt wheels, so no build backend is
# needed for it; requirements-build.txt is copied only for the final
# local-package build below (PM follow-up, WP12-C): a runtime image must
# never install requirements-dev.txt (test/lint tooling).
COPY requirements.txt requirements-build.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml ./
COPY src ./src
# --no-build-isolation builds the local package with the tracked setuptools
# pin above instead of pip's own isolated build environment.
RUN pip install --no-cache-dir -r requirements-build.txt \
    && pip install --no-cache-dir --no-build-isolation .

# Protocol-bound mount points, including the project-local models/llama.cpp
# directory an operator would populate with their own pinned Linux binary.
RUN mkdir -p /app/models /app/.cache /app/.tmp /app/runs /app/.secrets /app/data /app/configs \
    && chown -R imgcorrection:imgcorrection /app /opt/venv

USER imgcorrection

ENTRYPOINT ["image-correction"]
CMD ["vlm-serve", "--project-root", "/app", "--config", "/app/configs/services/vlm.example.yaml"]
