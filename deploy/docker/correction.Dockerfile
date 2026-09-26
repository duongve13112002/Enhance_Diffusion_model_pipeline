# syntax=docker/dockerfile:1
#
# R2 WP12-C: standalone correction jobs service image (`correction-serve`).
# No GPU: the correction service dispatches to editor/SAM/VLM over HTTP and
# never loads a local model (docs/note/N036-wp12-service-independence-audit.md).
# Build context is the project root (see deploy/README.md).
#
# The base digest is artifact-bound (CLAUDE.md section 5): the exact tested
# CPU Python identity, not a user-configurable value. Resolved by a read-only
# Docker Hub registry query; see
# docs/note/N040-wp12c-docker-base-image-digests.md.
FROM python:3.12-slim@sha256:44ff437bba879d4941b710a369a8f19266aea34b29002807f0c487fabc9eec9b

# Safety-bound: one shared non-root UID/GID across every project service image.
ARG SERVICE_UID=10001
ARG SERVICE_GID=10001

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid "${SERVICE_GID}" imgcorrection \
    && useradd --uid "${SERVICE_UID}" --gid "${SERVICE_GID}" --create-home \
       --shell /usr/sbin/nologin imgcorrection

WORKDIR /app

RUN python -m venv /opt/venv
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

# Protocol-bound mount points; no model, cache, secret or config content is
# copied into the image.
RUN mkdir -p /app/.cache /app/.tmp /app/runs /app/.secrets /app/data /app/configs \
    && chown -R imgcorrection:imgcorrection /app /opt/venv

USER imgcorrection

ENTRYPOINT ["image-correction"]
CMD ["correction-serve", "--project-root", "/app", "--config", "/app/configs/services/correction.example.yaml"]
