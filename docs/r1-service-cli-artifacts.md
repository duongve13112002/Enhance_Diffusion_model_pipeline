# R1 Service and CLI Artifacts

`sam3-serve` and `editor-serve` are bounded single-process ASGI commands. They consume only a managed-local profile's `segmentation.service` or `editor.local.service` settings. The configured URL authority must equal the configured ASGI bind address and port. Remote binds require explicit profile approval, ASGI workers are fixed at one because each service owns a stateful scheduler, and Uvicorn's graceful shutdown bound must cover compute-worker teardown. External service profiles are client-only and reject either command.

Uvicorn rejects a request when its connection or task count is already equal to `limit_concurrency`. The runner therefore gives Uvicorn one protocol-bookkeeping slot beyond the configured application request capacity; the application scheduler remains the authoritative bounded admission layer. This permits the configured two-request minimum to execute concurrently instead of rejecting the second connection at the server boundary.

During service lifetime, the runners direct Hugging Face, Torch, CUDA and Python cache variables plus temporary-file variables to per-service children of the resolved project-local `paths.cache_root` and `paths.temp_root`. The process environment is restored after normal return or startup/runtime failure. `editor-live-smoke` uses the same scoped environment, and every R1 manifest or generated smoke output must remain below the resolved `paths.output_root`.

SAM and editor endpoint admission begins before multipart streaming. The configured request deadline covers upload, validation and model execution, and the endpoint capacity lease is released on malformed input, overload, timeout, cancellation and normal completion. Editor compute receives only the remaining endpoint budget and is not abandoned in a background thread when the HTTP task times out.

`editor-serve --service-id <id>` selects the one configured local editor service. It verifies the configured capability and concurrency evidence paths and SHA-256 values before loading the evidence. The initial SDXL path uses both reports to derive the service capability; a backend without production service-concurrency evidence fails instead of receiving a made-up capability.

## `r1-editor-live-smoke-v1`

The artifact is a UTF-8 JSON object below 4 MiB under `runs/`, with no duplicate keys or undocumented fields:

```json
{
  "schema_version": "r1-editor-live-smoke-v1",
  "service_id": "sdxl-editor",
  "backend": "sdxl_inpainting",
  "config_sha256": "<full resolved settings SHA-256>",
  "source": {
    "path": "runs/example/source.png",
    "descriptor": { "image_id": "source-1", "role": "source", "sha256": "<sha256>", "media_type": "image/png", "size": { "width": 512, "height": 512 }, "byte_count": 1234 }
  }
}
```

All paths use forward-slash, project-relative `runs/` paths. The command rejects traversal, symlinks, non-regular files, byte-count/hash mismatch, stale configuration, unconfigured service IDs and unsupported backends before model work. `--confirm-live` remains mandatory.

## `r1-verify-replay-v1`

This UTF-8 JSON artifact also remains below 4 MiB under `runs/`. It contains a full context-bound planner replay (`context`, `expectations`, and frozen `artifact`) plus a visual replay. The visual section has the frozen verification request fields, project-local SOURCE/CANDIDATE and optional REFERENCE descriptors/paths, and a reviewed `luna_agent_simulation` result. The command validates all of the following before returning success:

- the full resolved-settings SHA-256 and planner expected configuration identity;
- the reviewed, frozen AuditPlan, prompt hash, source hash and planner identity;
- every image file's project containment, decodable media header, oriented dimensions, role, byte count and SHA-256;
- the edit request ID derived from the reviewed plan hash, exact requirement text/applicability, deterministic preservation identities, region scope, applied knowledge and reference assignments;
- every reference ID against its separately reviewed content SHA-256; and
- the reviewed Luna payload's rendered V06 prompt hash, image-manifest hash, candidate hash and complete verification coverage.

It imports evidence only. A replay never becomes a Luna endpoint, never invokes the Qwen transport, and never claims live inference.
The current AuditPlan has no reviewed reference-to-preservation authority edge. Therefore neither live visual composition nor replay infers such an assignment merely because a reference and preservation item occur in the same edit; those reference preservation assignments remain empty until a versioned contract represents the relation explicitly.
