# Deployment artifacts (R2 WP12-C)

Static Dockerfiles and an example compose file for building and wiring every
project service as its own container. The image build and container start
are `not_run` in this phase; see `docs/deployment-containers.md` for the
facts a build-and-run pass needs, and `tests/unit/test_wp12c_docker_compose.py`
for the static rules this directory must satisfy.

## Layout

- `docker/correction.Dockerfile`, `docker/knowledge.Dockerfile` — CPU-only
  services, digest-pinned `python:3.12-slim`.
- `docker/sam3.Dockerfile`, `docker/editor.Dockerfile`,
  `docker/embedding.Dockerfile`, `docker/vlm.Dockerfile` — GPU services,
  digest-pinned `nvidia/cuda:13.0.3-runtime-ubuntu24.04` (covers Hopper/H200
  and Blackwell sm_120, user decision 38).
- `compose.example.yaml` — one container per service, each started from its
  standalone example profile in `configs/services/`.

Build every image with the project root as context, for example:

```
docker compose -f deploy/compose.example.yaml build
```

(`not_run` in this phase; no Docker daemon was used to write these files.)

See `docs/note/N040-wp12c-docker-base-image-digests.md` for how the base
image digests were resolved, and `docs/deployment-containers.md` for the
build/run facts and known gaps (the VLM llama.cpp Linux pin, and the compose
network-identity gap).
