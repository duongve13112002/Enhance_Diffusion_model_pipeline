> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Sprint 6 Independent QA Fixes and Configuration Audit

## Task brief

- **Task name:** S6-QA-01 Independent scheduler, bundle-integrity and cloud-policy fixes
- **Responsible role:** Independent QA / implementation reviewer
- **Objective:** Close three evidenced Sprint 6 correctness gaps without widening the service or deployment scope.
- **Assignment-time status:** Sprint 6 was `IMPLEMENTING`; embedding, retrieval and reference-bundle modules were under active integration.
- **What was already done:** Managed embeddings have bounded admission and idle cleanup. Frozen bundles have least-privilege projections. Schema 0.6 binds frozen bundles into correction requests.
- **Scope and affected files:** `src/image_correction/managed_embeddings.py`, `src/image_correction/reference_bundles.py`, `src/image_correction/reference_pipeline.py`, and their focused unit tests only.
- **Expected output:** Every compatible configured device is made available for overlapping independent embedding work; bundle deserialization detects forged identity/digest/projections; cloud projection cannot be bound when the correction policy disallows cloud use.
- **Acceptance criteria:** CPU-only deterministic tests demonstrate two-device overlap and cleanup; tampered bundle fields are rejected at model/bind boundary; `allow_cloud=false` rejects cloud binding; focused pytest, Ruff and strict mypy pass.
- **Constraints and security cautions:** Do not access secrets, models, network, GPU, or external services. Preserve project-local artifact rules. Do not change store/index/external-runtime scope or operational profiles.
- **What must not be repeated:** Do not implement store-to-index materialization, external embedding execution, a new service API, or any fallback behavior.

### Configuration impact

None. This task corrects use of already validated `knowledge.embedding.device_ids`, `worker_count`, `max_concurrent_requests`, batch, timeout and lifecycle settings; it introduces no setting or operational default. Any retained numeric/string literal must be documented as protocol-, safety-, or test-bound in the completion audit.

## Completion report

- **Work completed:** Corrected managed-worker scheduling, frozen-bundle integrity validation, and schema-0.6 cloud-policy enforcement; added deterministic CPU contract tests.
- **Result and evidence:** Two independent one-input requests start on `cpu:0` and `cpu:1` before either is released, then both backends close after idle. Tampered bundle identity and projections fail both deserialization and binding. `allow_cloud=false` rejects cloud binding. Focused pytest: 28 passed; Ruff format/check and strict mypy passed.
- **Important changes and reasons:** Worker demand now uses admitted in-flight requests rather than transient queue depth, so a worker already encoding cannot hide another eligible device. Bundle identity is recomputed from a canonical payload and every projection is checked for unique least-privilege containment. Binding calls the integrity check explicitly because Pydantic `model_copy` bypasses validation.
- **Problems, risks and remaining work:** These are CPU fake-backend proofs, not physical multi-GPU certification. The repository still needs integration review with the knowledge API/store and Sprint 7 hardware certification.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Existing device scheduling, concurrency, batching, timeouts and unload lifecycle | `knowledge.embedding.*` | Existing Pydantic validation; this task adds scheduling correctness only | `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/external-knowledge.example.yaml` | Two-device CPU fake backend overlap and idle-close test | Configurable |
| Bundle canonical serialization, `reference_bundle_v1`, `bundle-` identity prefix, SHA-256 and projection containment | Reference-bundle protocol contract | Model/bind validation rejects inconsistent digest, identity or projections | N/A | Tamper/deserialization and `model_copy` bind-boundary tests | Protocol-bound / safety-bound |
| Cloud correction-policy boundary | `CorrectionRequest.policy.allow_cloud` | Bind rejects disallowed cloud projection | Request wire schema 0.6 | `allow_cloud=false` failure test | Protocol-bound / safety-bound |

## Handoff

- **Current status:** QA fixes complete and ready for integration review.
- **What was already done:** See completion report and focused CPU evidence above.
- **What the next agent must do:** Integrate against the knowledge API/store, run broader suite and preserve integrity checks at every untrusted transport/bind boundary.
- **What must not be repeated:** Do not reimplement managed/external embedding configuration or knowledge indexing; do not weaken projection or correction-policy gates to make a request pass.
