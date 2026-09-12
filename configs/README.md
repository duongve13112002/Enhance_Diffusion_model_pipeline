# Configuration Specification

Configuration is validated as immutable schema 0.5 data. Unknown fields, type coercion, paths outside the repository and contradictory deployment permissions fail closed. Files contain only credential paths, never credential values.

## Implemented profiles

- [dev.yaml](dev.yaml) is the Windows 11 / RTX 5070 8 GB managed profile. It selects the immutable Qwen pair/runtime with two parallel slots and the exact SAM 3 Transformers snapshot with batch size two, one transient GPU compute worker and immediate stop/reap after each drained batch.
- [linux-h200.yaml](linux-h200.yaml) is the Linux / single-H200 managed-Qwen profile. It uses the same application contract and artifact pins, but builds llama.cpp from the pinned source tag entirely below the project root. It is configuration/source-build support, not live H200 evidence.
- [external-qwen.example.yaml](external-qwen.example.yaml) shows how the orchestrator calls an OpenAI-compatible Qwen microservice on another backend. It requires explicit HTTPS, remote-endpoint authorization and `.secrets/qwen-service.api-key`. It makes no claim about artifacts or runtime topology owned by the remote service.
- [external-sam3.example.yaml](external-sam3.example.yaml) shows the same provider-neutral rule for any compatible SAM endpoint. It uses the versioned multipart/JSON contract, explicit HTTPS and an opaque project-local service credential while making no local artifact or process claim.
- [artifacts/](artifacts/) contains trusted native release manifests. Each identifies OS, architecture and accelerator and is rejected on a mismatched target.

## Precedence and authority

The current loader applies model defaults, then the selected YAML file. No environment-variable or ad-hoc CLI override changes model identity, policy or provider. Bootstrap CLI flags grant a one-command acquisition/build permission but cannot replace the configured immutable revisions or hashes.

The application owns providers, endpoints, credential paths, runtime artifacts, device selection, worker counts, timeouts, token/image budgets and edit policy. VLM output cannot change any of them.

## Paths and secrets

Every environment, model, cache, temporary, wheel, build, source-build, secret and output path must resolve inside the project root after normalization and link checks. Portable configuration paths use forward slashes. Windows drive-qualified paths are rejected on Linux; native executable suffixes and platform manifests must match the selected OS.

The secret directory and individual credential files are ignored. Python loads only the credential required by the selected operation. A public Hugging Face download remains anonymous even when a token file exists. External Qwen credentials are loaded lazily for direct SDK handoff. See [the opaque secret policy](../.secrets/README.md).

## Artifact and network gates

`model_setup.allow_network` and `model_setup.download_missing` record that a profile permits an explicit bootstrap. Nothing downloads during import, `doctor`, ordinary tests or inference. The operator must also pass `qwen-bootstrap --download`; `--use-hf-token` is separate and should be omitted for public artifacts.

Windows uses a verified official release archive. Linux CUDA uses the source builder because b10883 has no equivalent official Linux CUDA release archive. The builder fetches only the pinned release tag, verifies the resolved commit, disables external CMake fetch paths used by this build, keeps source/build/logs under the project and promotes a hashed executable with provenance.

## Resource and policy invariants

`resource_residency: unload_when_idle`, `idle_grace_seconds: 0` and `allow_warm_pool: false` are mandatory. Qwen uses shared in-flight leases and stops after the final lease. SAM uses a bounded transient child generation per compatible micro-batch and verifies exit/reaping. Cleanup runs after success, failure, timeout and cancellation.

For managed SAM, `worker_max_response_bytes` is a separate aggregate mask/candidate-output budget and must not exceed `worker_max_frame_bytes`. The worker reserves a compact `resource_limited` outcome for every query, restores only complete candidate sets that fit, and never sends a candidate prefix. Lowering the frame budget therefore requires lowering the response budget too; increasing a frame alone is not a valid way to admit an unbounded result.

`max_image_pixels` bounds declared and container source dimensions before inference. Managed profiles and the external-client example use 16,777,216 pixels. The API parent, direct managed-service admission, external client and live smoke all enforce the same cap. Wire-facing validation reads lazy format/size headers and at most 256 KiB of already-parsed EXIF bytes to apply orientation; it must not load, copy or transpose untrusted image pixels. Full decode belongs to the bounded transient worker or the explicitly configured external service.

`pixel_exact` and `semantic` are user-selectable preservation policies. `pixel_exact` requires later editor-specific evidence and returns unsupported/review when unavailable; it never permits hidden source-pixel reinsertion. Reference asset paste and generated-region reinsertion remain exactly false.

Configuration schema changes require regression tests and updates to this file, [model storage](../docs/model-storage.md), [dependencies](../docs/dependencies-and-environments.md) and the active test report.
