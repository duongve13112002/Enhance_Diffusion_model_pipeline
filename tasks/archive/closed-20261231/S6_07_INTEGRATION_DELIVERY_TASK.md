> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# S6-07 Integration and Delivery Task

## Task brief

- **Task name:** Compose the configured curator service and close Sprint 6 integration evidence.
- **Responsible role:** Primary PM / integration developer.
- **Objective:** Expose the implemented immutable store and `knowledge-v1` curator API through a runnable, project-local service without advertising unavailable index, retrieval, bundle, region, or conflict capabilities.
- **Current status:** `TESTING`; runtime composition and bounded local verification pass, while corpus, retrieval-quality and live embedding gates remain open.
- **What was already done:** Knowledge schemas, secure import, SQLite WAL store, hybrid index/retrieval components, managed/external embedding boundaries, API adapter, schema 0.6 pipeline binding, and curator SPA exist.
- **Scope and affected files:** `src/image_correction/config.py`, `src/image_correction/knowledge_runtime.py`, a new service-composition module, `src/image_correction/cli.py`, profiles, unit tests, frontend runtime example, status/test reports, and delivery documentation.
- **Expected output:** A `knowledge-serve` command that validates the project environment and profile, constructs the store/API, serves the same-origin public runtime config, and uses only configured API limits. Unsupported capabilities remain disabled and fail closed.
- **Acceptance criteria:** Non-default public/API values reach the app and server runner; unsafe public/API combinations fail validation; no secret is read for the store-only curator service; a real port is not opened by unit tests; API and CLI tests pass; all release gates report truthfully.
- **Constraints and security cautions:** Keep every mutable artifact inside the project root. Do not read `.secrets`. Do not fabricate a production retrieval adapter, active corpus, embedding benchmark, or successful C06 review. The service must bind remotely only when explicitly allowed and still assumes an authenticated internal gateway where configured.
- **What must not be repeated:** Component implementation and focused QA already completed; do not rewrite store, retrieval, bundle, or frontend modules.

### Configuration impact

- Add explicit public SPA/API projection settings under `knowledge.api`: `record_scan_limit`, `public_max_payload_bytes`, `public_request_timeout_ms`, `public_page_size`, `public_retrieval_default_limit`, `public_retrieval_max_limit`, and capability flags for asset regions, conflicts, index, retrieval, bundles, and audit history.
- Existing `knowledge.api.bind_host`, `port`, `allow_remote_bind`, origins, gateway, request/response size, concurrency, request timeout, and cleanup timeout remain the server source of truth.
- `configs/dev.yaml`, `configs/linux-h200.yaml`, and `configs/external-knowledge.example.yaml` must declare every setting explicitly.
- Store database/blob paths and transaction/read limits continue to come from `knowledge.store`; no CLI override or source-level operational default is added.
- Independent-review safety corrections add no operational setting: complete mandatory-ledger coverage, unknown-on-missing applicability facets, referential closure for every typed knowledge link and draft-only public import are protocol/safety invariants. Each requires a regression that fails before the correction and passes afterward.
- Frozen bundles add explicit `knowledge.bundle.max_age_seconds`; it bounds rights-decision staleness and is combined with any earlier policy expiry. The bundle freezes rights policy/version/evaluation evidence plus separate local/cloud editor and verifier projections. Non-default TTL propagation and expiry/cloud-rights failure paths are required tests.
- Request admission remains configured by the existing `knowledge.api.max_concurrent_requests`, `request_timeout_seconds`, and `cleanup_timeout_seconds`; timeout cleanup must retain capacity until non-cancellable thread work really finishes. Capability flags must govern the matching API route, not only its UI advertisement.
- Reviewer P1 adds no fields but closes two ignored-config paths: managed `embedding.worker_count` must equal the selected `device_ids` count so every selected device is used, and `import_limits.max_records` must not exceed `store.max_records_per_transaction` while imports remain one atomic commit. Both relationships require schema/runtime failure tests plus non-default success evidence; profiles must be aligned rather than relying on source defaults.
- Final-review lifecycle correction adds no new deadline: `embedding.request_timeout_seconds` is absolute from admission across queue, startup and inference, with an independent admission timer for prompt caller failure. It cannot terminate Transformers work already running in a Python thread. Expired queue placeholders remain owned until drained, and the worker retains the device/backend through started load, inference and release operations; close deadlines bound callers but cannot justify releasing or reusing the device early. A hard physical inference deadline requires a later killable process boundary.

## Completion report

### Work completed

- Added the configured `knowledge-serve` composition and CLI path. It resolves the project-local SQLite/blob roots, constructs the bounded store-backed `knowledge-v1` API, serves same-origin public runtime configuration and opens no embedding/editor model.
- Added loopback-only development authorization and required injected authorization for trusted-gateway mode.
- Kept index, retrieval, bundles, asset regions and conflict mutation disabled in checked-in profiles because no durable production service is injected for those operations.
- Integrated the immutable store/import, managed/external embedding boundaries, retrieval/index, frozen bundle and schema 0.6 pipeline contracts.
- Repaired independent-review findings for ledger completeness, missing applicability evidence, bundle rights/TTL projections, public lifecycle escalation, nested-version changes, typed graph closure, hostile media parsing, device-worker parity, atomic import limits and timeout capacity ownership.
- Verified the Python and frontend surfaces with the evidence in `tests/SPRINT6_TEST_REPORT.md`.

### Result

The implemented component and service surface passes local CPU/static/browser verification. Sprint 6 remains `TESTING`, not `DONE`: the later user-approved curator-reviewed 400-record multi-domain pilot, labelled retrieval benchmark, real managed/external embedding evidence and real cross-stack browser/API test remain open. Sprint 5 also remains `TESTING` because neither C06 raw candidate passed every deterministic and human criterion.

### Decision reasons and risks

- Store/review/audit is exposed because it has a durable local implementation. Unavailable production operations are disabled instead of represented by a success-shaped adapter.
- A test-only route mock proves the SPA client workflow but is not treated as a deployed end-to-end service.
- No source record was fabricated or promoted to active to satisfy a quantity target. Human provenance, currentness and rights review remains required.
- No paid call, model download, model load or GPU allocation was made during Sprint 6 verification.

### Configuration audit

The complete row-by-row audit is maintained in `tasks/SPRINT6_CONFIGURATION_AUDIT.md`. It inventories every changed operational value, validated source-of-truth path, profile/example, override or failure test and retained-literal classification. The integrated gate passed for the implemented surface; its `Open evidence` section remains release-blocking for corpus/quality/live claims.

## Handoff

- **Current status:** Runtime composition and bounded verification pass; Sprint 6 remains `TESTING` on explicit corpus, benchmark and live-service evidence.
- **What was already done:** `assemble_knowledge_runtime_settings`, `knowledge-serve`, bounded API/server behavior, fail-closed feature advertisement, frontend validation and the integrated configuration audit are complete.
- **What the next agent must do:** Complete Git delivery/CI observation now; later produce curator-reviewed corpus, retrieval benchmark and managed/external live evidence before changing the sprint state.
- **What must not be repeated:** Do not rerun paid Gemini calls or model downloads; their bounded Sprint 5 evidence is already recorded locally.
