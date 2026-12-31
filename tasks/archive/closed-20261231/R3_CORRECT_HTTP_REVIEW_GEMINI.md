> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Second Review: High-Risk HTTP Routes, Service-Key Auth, Client Adapter & Evidence Binding (R3-CORRECT-HTTP)

**Reviewer Model Family:** Gemini (Independent Second Reviewer)  
**Target Commit:** `c431fe4d` (against base `4965b2a3`)  
**Task Report:** `tasks/R3_CORRECT_HTTP_TASK.md`  
**Review Verdict:** **ACCEPT** (No P0–P2 blocking findings; 2 non-blocking P3 findings/observations noted)

---

## 1. Executive Summary

This review independently examines the high-risk change implementing the generate-then-correct HTTP service path (requirement R-165, supporting R-003, R-175, R-216). The changeset adds:
1. Two new HTTP routes to the generation jobs router on `correction-serve`: `GET /v1/generation/jobs/{id}/deliverable` and `GET /v1/generation/service-info`.
2. Receipt binding fields `request_sha256` and `config_sha256` in `GenerationJobReceipt`.
3. Outbound client adapter `HttpGenerationService` in `src/image_correction/generation_http_client.py` and settings model `GenerationHttpClientSettings`.
4. Driver support for HTTP mode in `scripts/r3_e2e/run_generation_e2e.py` via `--service-client`.
5. Fail-closed guard `correction_requires_http_mode` when a profile configures `correction.mode: after_generation` without `--service-client`.
6. Client and service configuration profiles under `configs/evaluation/`.

The implementation adheres to the project's zero-trust and fail-closed architecture:
- **Authentication & Authorization:** The new routes apply the exact same authorization mechanism (`handled` -> `_authorize`) as existing endpoints. Foreign job access returns 404 (preventing existence oracle leakage), and unauthenticated requests fail with 401. `service-info` leaks neither filesystem paths nor credentials. Keys are validated against RFC 6750 tokens, scrubbed from object representations and error bodies, and enforced to use HTTPS off loopback.
- **Evidence Binding:** Image bytes (both raw candidates and deliverables) are strictly hash-verified against the immutable job record prior to disk persistence. Lying or broken servers (digest mismatches, truncated streams, unexpected media types, swapped assets) are trapped and mapped to `evidence_incomplete` rather than false passes.
- **Fail-Closed Lifecycle:** Silent fallback to in-process execution is prohibited. Timeouts, backoffs, polling intervals, and request deadlines are strictly bounded and configurable. Client sessions are guaranteed closed across all exit paths via `try...finally` and `except BaseException` guards.
- **Configuration Integrity:** Every new setting in `GenerationHttpClientSettings` is strictly validated without hidden material defaults (`require_explicit_profile` rejects missing keys).

---

## 2. Review Coverage Table

| Area / Focus | Scope / Files | Verification Approach | Status |
|---|---|---|---|
| **Route Authentication & Authorization** | `src/image_correction/generation_jobs_api.py`, `src/image_correction/service_boundary.py` | Code inspection of `handled`, `_authorize`, `deliverable`, `service_info`, and store lookup in `generation_pipeline.py:get` | **PASS** |
| **Identity & Secret Leakage** | `src/image_correction/generation_entry.py:67`, `src/image_correction/generation_http_client.py:451` | Verification of `_identity` schema, `__repr__` redactions, error mapping, and exception sanitization | **PASS** |
| **Transport Security (Decision 265)** | `src/image_correction/generation_http_client.py:160,186` | Validation logic for `base_url`, `allow_remote_endpoint`, `api_key_file`, and loopback IP classification | **PASS** |
| **Candidate & Deliverable Hash Binding** | `scripts/r3_e2e/run_generation_e2e.py:570,623`, `src/image_correction/generation_pipeline.py:1551` | Analysis of double-verification (server-side store read check + client-side byte hash verification against record) | **PASS** |
| **Tamper & Anomaly Resistance** | `scripts/r3_e2e/run_generation_e2e.py:741`, `tests/unit/test_r3_e2e_generation_http.py:5648` | Analysis of response truncation, media-type mismatch, hash mismatch, candidate/deliverable swapping | **PASS** |
| **Receipt Hashes Calculation** | `src/image_correction/generation_pipeline.py:1381,1404`, `generation_jobs_api.py:81` | Verification of canonical `request_sha256` and `config_sha256` binding to job entities and receipts | **PASS** |
| **Fail-Closed Mode Enforcements** | `scripts/r3_e2e/run_generation_e2e.py:1219,2731` | Inspection of `correction_requires_http_mode`, server profile mismatch, and omission of in-process fallback | **PASS** |
| **Bounded Deadlines & Retries** | `src/image_correction/generation_http_client.py:606`, `scripts/r3_e2e/run_generation_e2e.py:441` | Verification of finite timeout validations, monotonic deadline bounds, and backoff clamps | **PASS** |
| **Resource & Session Lifecycle** | `src/image_correction/generation_http_client.py:466,498`, `scripts/r3_e2e/run_generation_e2e.py:2777,2824` | Inspection of `httpx.AsyncClient` lifecycle, `aclose()` idempotence, and exception unwinding | **PASS** |
| **Configuration Audit** | `configs/evaluation/*`, `generation_http_client.py:123`, `tasks/R3_CORRECT_HTTP_TASK.md:3981` | Line-by-line audit of fields, schema constraints, explicit validators, examples, and literal classification | **PASS** |
| **Existing Route Regressions** | `src/image_correction/generation_jobs_api.py`, `tests/unit/test_generation_jobs_api.py` | Impact analysis on existing POST, GET, cancel, select, and candidate endpoints | **PASS** |

---

## 3. Detailed Verification Analysis

### 3.1 Auth on the New Routes

1. **Uniform Enforcement of Principal, Scope, and Job Ownership:**
   - Both new endpoints (`GET /v1/generation/service-info` at line 252 and `GET /v1/generation/jobs/{job_id}/deliverable` at line 343 of `generation_jobs_api.py`) invoke the central wrapper `handled(request, action, success=...)`.
   - `handled` calls `actor_id = _authorize(authorize_request, request)` before invoking `action`.
   - In `service.deliverable_bytes(actor_id, _checked_job_id(job_id))` (`generation_pipeline.py:1551`), the pipeline calls `job = await self.get(actor_id, job_id)`.
   - `self.get(actor_id, job_id)` performs:
     ```python
     job = await asyncio.to_thread(self._store.get_job, job_id)
     if job is None or job.actor_id != actor_id:
         raise GenerationPipelineError("generation_job_not_found", 404)
     ```
   - Ownership is strictly validated against the calling actor. A request with another principal's `job_id` raises 404 `generation_job_not_found`, preventing data leakage and eliminating existence oracles.
   - Missing or invalid credentials raise `CorrectionAuthenticationError(401, "generation_authentication_required")`, returning HTTP 401 without dispatching any workload.

2. **Information Exposure via `/v1/generation/service-info`:**
   - The payload exposed by `_identity(context)` (`generation_entry.py:67`) consists solely of:
     - `contract`: `"generation-jobs/1"`
     - `service_id`: `listener.service.service_id` (e.g., `"correction"`)
     - `config_sha256`: `context.config_sha256` (64-char hex digest)
     - `correction_mode`: e.g., `"after_generation"` or `"off"`
     - `correction_provider_profile_id`: e.g., `"flux2-klein-images-edit"`
   - No filesystem roots, hostnames, ports, internal network paths, or secrets are present in the response dictionary.

3. **Key Protection and Transport Security (Decision 265):**
   - In `HttpGenerationService` (`generation_http_client.py:451`), `__repr__` returns `"HttpGenerationService(base_url=<configured>, authorization=<redacted>)"`, preventing credential leakage in tracebacks and logs.
   - In `_error_code` (`generation_http_client.py:686`), response bodies from failed requests are sanitized: only strings conforming to regex `^[a-z][a-z0-9_]{0,63}$` are retained, otherwise falling back to `generation_http_{status}`.
   - In `GenerationHttpClientSettings.validate_client` (`generation_http_client.py:160`):
     - `validate_knowledge_client_url` enforces HTTPS when `allow_remote_endpoint` is True.
     - When `api_key_file` is `None`, `loopback_endpoint(self.base_url)` asserts that the IP host is an IP literal loopback (`127.0.0.1` or `[::1]`). Hostnames such as `localhost` or remote IPs fail validation.
     - Off loopback, `api_key_file` is required and must reside directly under `.secrets/` (`_require_direct_secret_child`).
     - `bearer_authorization` validates that the token string matches RFC 6750 b64token syntax (`^[A-Za-z0-9\-._~+/]+=*$`).

---

### 3.2 Evidence Binding

1. **Pre-Write Digest Verification:**
   - In `scripts/r3_e2e/run_generation_e2e.py`:
     - Candidates (`_write_candidates`, line 598): Raw bytes from `service.candidate_bytes(...)` are hashed via `hashlib.sha256(data).hexdigest()`. If `http and stated.get(index) != digest`, the loop sets `error_code = "candidate_digest_mismatch"` and breaks *before* `_write_new` is invoked.
     - Deliverable (`_write_deliverable`, line 664): Deliverable bytes downloaded via `service.deliverable_bytes(...)` are hashed. If `actual != digest`, `document["deliverable_error"] = "deliverable_digest_mismatch"` is assigned and the file is *not* written.
     - In `_run_case` (line 741), any candidate or deliverable error forces `status = "evidence_incomplete"`.

2. **Server-Side Verification & Anomaly Handling:**
   - Server-side deliverable check (`generation_pipeline.py:1582`):
     ```python
     if hashlib.sha256(data).hexdigest() != digest:
         raise GenerationPipelineError("deliverable_digest_mismatch", 500)
     ```
     The server verifies artifact bytes retrieved from the correction store against the recorded digest before serving them.
   - Stream truncation & bounds: `_read_bounded` streams the response up to `limit` while enforcing deadline expiry. A prematurely closed connection or invalid content-length raises transport exceptions or length validation errors. Even if unflagged at the transport layer, hash comparison `actual != digest` guarantees rejection.
   - Media type validation: The server validates `media_type in _IMAGE_MEDIA_TYPES`. The client in `_accept` asserts `media in media_types` and rejects any `Content-Encoding` other than `identity`. The driver verifies `_MEDIA_EXTENSIONS.get(media_type)` before saving.
   - Candidate / Deliverable Swap: In the event of swapped candidate and deliverable bytes, the candidate digest comparison (`stated.get(index) != digest`) and the deliverable digest comparison (`actual != digest`) will both fail. Both files are rejected, and the case terminates as `evidence_incomplete`.

3. **Receipt Hashes Provenance:**
   - `request_sha256` is derived from `resolved.sha256()` at job submission.
   - `config_sha256` is derived from `reviewed_authorizations.runtime_config_sha256(resolved)` upon pipeline construction.
   - Both are persisted directly into the job table and echoed verbatim in `GenerationJobReceipt`.

---

### 3.3 Fail-Closed Behaviour

1. **No Silent Degradation or Fallback:**
   - In `scripts/r3_e2e/run_generation_e2e.py:1219`:
     ```python
     if service_client is None and getattr(correction, "mode", None) == "after_generation":
         raise E2EError("correction_requires_http_mode")
     ```
     Correction-on runs are refused immediately if `--service-client` is missing.
   - `_start_http_service` will raise `E2EError` on any setup, TLS, connection, or identity error. There is no fallback branch to in-process execution.
   - In `_start_http_service:2762`, if `identity["config_sha256"] != runtime_sha256`, `E2EError("server_profile_mismatch")` is raised. If `identity["correction_mode"]` or `identity["correction_provider_profile_id"]` differs from the profile, `E2EError("server_correction_mismatch")` is raised.

2. **Bounded Polling, Timeouts, and Retries:**
   - Polling cadence and job limits derive strictly from `plan.poll_interval_seconds` and `limit_seconds`.
   - `GenerationHttpClientSettings` enforces finite constraints on `connect_timeout_seconds` (le 120s), `read_timeout_seconds` (le 600s), `request_deadline_seconds` (le 3600s), and `max_attempts` (1 to 5).
   - Validation requires `request_deadline_seconds > retry_backoff_seconds * (max_attempts - 1)`.
   - Retries in `_exchange` are strictly limited to `_RETRYABLE_STATUSES` (429, 502, 503, 504) and transport errors; 4xx and non-retryable 5xx fail on the first attempt.
   - Overall call duration is capped by `deadline = self._monotonic() + settings.request_deadline_seconds`.

3. **Session Closure and Cleanup:**
   - `HttpGenerationService.start()` executes `await self.aclose()` in an `except BaseException` block if the identity handshake fails.
   - `_start_http_service` similarly executes `await service.aclose()` on any subsequent initialization error.
   - `_run_http` executes `await service.aclose()` in a `finally` block enclosing the entire run plan execution.
   - `aclose()` is idempotent and safely resets internal references.

---

### 3.4 Configuration Audit

All configuration items introduced or modified by this change were audited:

| Operational Value / Setting | Config Path | Validation Rule | Example File | Override / Refusal Test | Literal Classification |
|---|---|---|---|---|---|
| Contract Version | `contract` | Exact match `"generation-jobs/1"` | `...-correction-client.example.yaml` | `test_an_unsafe_or_incomplete_client_configuration_is_refused` | `configurable` (schema literal is `protocol-bound`) |
| Expected Service ID | `expected_service_id` | `min_length=1, max_length=128` | `...-correction-client.example.yaml` | `test_start_refuses_an_endpoint_that_is_not_the_configured_service` | `configurable` |
| Service Endpoint | `base_url` | Canonical URL validation; HTTPS off loopback | `...-correction-client.example.yaml` | `test_an_unsafe_or_incomplete_client_configuration_is_refused` | `configurable` |
| Remote Approval | `allow_remote_endpoint` | StrictBool | `...-correction-client.example.yaml` | `test_non_default_values_are_accepted_for_a_remote_https_endpoint` | `configurable` |
| API Key Path | `api_key_file` | Direct child of `.secrets/`, RFC 6750 token | `...-correction-client.example.yaml` (null on dev loopback) | `test_from_resolved_reports_a_missing_key_as_a_fixed_setup_code` | `configurable` |
| TLS CA Bundle | `tls_ca_bundle_file` | Project-relative path; forbidden inside secret root | `...-correction-client.example.yaml` (null) | `test_an_unsafe_or_incomplete_client_configuration_is_refused` | `configurable` |
| Connect Timeout | `connect_timeout_seconds` | `StrictFloat(gt=0.0, le=120.0)` | `...-correction-client.example.yaml` | `test_non_default_values_are_accepted_for_a_remote_https_endpoint` | `configurable` |
| Read Timeout | `read_timeout_seconds` | `StrictFloat(gt=0.0, le=600.0)` | `...-correction-client.example.yaml` | `test_non_default_values_are_accepted_for_a_remote_https_endpoint` | `configurable` |
| Request Deadline | `request_deadline_seconds` | `StrictFloat(gt=0.0, le=3600.0)`, covers backoffs | `...-correction-client.example.yaml` | `test_the_request_deadline_bounds_a_call_including_its_retries` | `configurable` |
| Maximum Retries | `max_attempts` | `StrictInt(ge=1, le=5)` | `...-correction-client.example.yaml` | `test_a_persistent_server_error_fails_after_the_configured_attempts` | `configurable` |
| Retry Backoff | `retry_backoff_seconds` | `StrictFloat(ge=0.0, le=60.0)` | `...-correction-client.example.yaml` | `test_non_default_values_are_accepted_for_a_remote_https_endpoint` | `configurable` |
| Max Receipt Size | `max_receipt_bytes` | `StrictInt(ge=4096, le=268435456)` | `...-correction-client.example.yaml` | `test_a_reply_that_is_not_the_documented_receipt_is_never_a_job` | `configurable` |
| Max Image Size | `max_image_bytes` | `StrictInt(ge=1024, le=268435456)` | `...-correction-client.example.yaml` | `test_an_image_reply_must_be_an_image_within_the_byte_bound` | `configurable` |
| Driver Client Flag | `--service-client` | CLI path under `configs/` | README / Runbook | `test_the_cli_flag_reaches_run_live` | `configurable` |
| Service Info Body Limit | `_MAX_SMALL_BODY_BYTES` (65 536 B) | Stream boundary in client and router | Hard limit | `test_a_reply_that_is_not_the_documented_receipt_is_never_a_job` | `protocol-bound` |
| Retryable Status Codes | `{429, 502, 503, 504}` | Fixed status code set | Hard limit | `test_a_transient_status_is_retried_within_the_bound_then_succeeds` | `protocol-bound` |

No retained literals are classified as `defect`.

---

### 3.5 Regressions on Existing Routes and In-Process Paths

- In `generation_jobs_api.py`, adding `identity` to `create_generation_jobs_router` and `mount_generation_routes` does not perturb existing routes (`submit`, `status`, `cancel`, `select`, `candidate`). Existing route handlers retain their contracts and error codes.
- `GenerationJobReceipt` adds `request_sha256` and `config_sha256`. These fields are strictly validated hex digests that extend receipt transparency without breaking schema contracts.
- In-process generation execution without `--service-client` remains fully functional for correction-off profiles (`generation_pipeline.correction.mode: off`), maintaining 100% backward compatibility for existing evaluation arms.

---

## 4. Findings and Observations

### Finding F-01 (Severity: P3 — Non-blocking)
- **File & Line:** `tests/unit/test_generation_correction_stage.py:44`
- **Concrete Input:** Running `mypy tests/unit/test_generation_correction_stage.py` against test suite fakes.
- **Observed vs Expected:** `StubCorrector` lacks `result_bytes`, causing `mypy` to flag `StubCorrector` as failing to satisfy `GenerationCorrector` Protocol. Expected all test doubles implementing `GenerationCorrector` to declare complete protocol member signatures.
- **Impact:** Test double typing discrepancy only. Does not impact runtime execution (duck-typing succeeds) or CI (which checks `src/image_correction`).
- **Minimal Fix:** Add a dummy implementation to `StubCorrector`:
  ```python
  async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
      raise NotImplementedError("StubCorrector does not serve image artifacts")
  ```
- **Bug Class & Siblings Checked:** Protocol double incompleteness. Checked `CorrectedStub` in `test_generation_http_client.py` and `InProcessGenerationCorrector` in `generation_correction.py`; both implement `result_bytes` correctly.

### Finding F-02 (Severity: P3 — Non-blocking)
- **File & Line:** `src/image_correction/generation_http_client.py:670`
- **Concrete Input:** A hypothetical malformed upstream HTTP response with a negative `Content-Length` header (e.g. `Content-Length: -1`).
- **Observed vs Expected:** `int("-1") > limit` evaluates to False, bypassing length check preflight. Expected negative lengths to be rejected as `generation_reply_length_invalid`.
- **Impact:** Negligible. Downstream `_read_bounded` continues to enforce chunk length bounds against `limit`, and hash verification catches any truncated payload.
- **Minimal Fix:** Update `_read_bounded` check:
  ```python
  declared_len = int(declared)
  if declared_len < 0:
      raise GenerationPipelineError("generation_reply_length_invalid", 502)
  if declared_len > limit:
      raise GenerationPipelineError("generation_reply_too_large", 502)
  ```
- **Bug Class & Siblings Checked:** Unbounded negative integer parsing in wire protocol headers. Checked `max_receipt_bytes` and `candidate_index` parser guards; all validate non-negativity.

---

## 5. Review Recommendation

**Verdict: ACCEPT**

The changeset demonstrates exceptional engineering rigor:
1. Authorization and tenant isolation on the new HTTP endpoints are robust and leak-free.
2. Evidence binding guarantees that unverified or tampered bytes can never produce a passing result.
3. Fail-closed error handling and lifecycle management are thorough across all failure modes.
4. Configuration and test coverage (including mutation tests and property-based Hypothesis suites) meet the highest project standards.

The PR is approved for merge into the batch branch. Findings F-01 and F-02 are non-blocking maintenance items that may be addressed in subsequent test maintenance cycles.
