# syntax=docker/dockerfile:1
#
# R2 WP12-C: standalone managed Qwen3 embedding service image (`embedding-serve`).
# Build context is the project root (see deploy/README.md).
#
# The base digest is artifact-bound (CLAUDE.md section 5): the exact tested
# CUDA 13.0 runtime identity for this service's dependency profile
# (torch==2.14.0+cu130, requirements-knowledge-embedding.txt), not a
# user-configurable value. Resolved by a read-only Docker Hub registry query;
# see docs/note/N040-wp12c-docker-base-image-digests.md. CUDA 13.0 covers
# Hopper (H200, sm_90) and Blackwell (sm_120) per user decision 38.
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

# Same pinned torch/torchvision identity as SAM 3 (requirements-sam3-cu130.txt
# holds the exact platform pins reused here; the file only pins torch itself,
# so reusing it does not add an unrelated SAM 3 dependency). No inline package
# or version literal (QA fix round, WP12-C).
#
# Neither requirements-sam3-cu130.txt nor requirements-knowledge-embedding.txt
# needs a source build (both install prebuilt wheels), so requirements-build.txt
# is copied only for the final local-package build below, not installed
# alongside these two (PM follow-up, WP12-C): a runtime image must never
# install requirements-dev.txt (test/lint tooling).
COPY requirements.txt requirements-build.txt requirements-sam3-cu130.txt requirements-knowledge-embedding.txt ./
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cu130 \
       -r requirements-sam3-cu130.txt \
    && pip install --no-cache-dir -r requirements-knowledge-embedding.txt

COPY pyproject.toml ./
COPY src ./src
# --no-build-isolation builds the local package with the tracked setuptools
# pin above instead of pip's own isolated build environment.
RUN pip install --no-cache-dir -r requirements-build.txt \
    && pip install --no-cache-dir --no-build-isolation .

RUN mkdir -p /app/models /app/.cache /app/.tmp /app/runs /app/.secrets /app/data /app/configs \
    && chown -R imgcorrection:imgcorrection /app /opt/venv

USER imgcorrection

ENTRYPOINT ["image-correction"]
CMD ["embedding-serve", "--project-root", "/app", "--config", "/app/configs/services/embedding.example.yaml"]
