> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Cross-Family Review Report: R3-A3 Attempt 6a

**Reviewer Model:** Gemini 3.8 Flash (High Reasoning)  
**Review Target:** R3-A3 Attempt 6a (`db52283`, diff against base `93a53d4` on branch `r3-a3-20261007`)  
**Target Focus:** High-Risk Authorization Redesign & Evidence Binding (The Single Dispatch Door)  
**Implementer:** GPT-6 Astra  
**Date:** 2026-10-08  

---

## 1. Executive Summary & Review Verdict

Attempt 6a represents an architectural redesign of the automatic-reference pipeline, replacing the fragile AST-scanned static reader manifest (`auto_reference_reader_sites.json`) with a runtime **One-Door Invariant**:
> *No automatic-reference bytes are read from the store except inside the single dispatch door (`AutoReferenceUse.dispatch`), under a store-minted lease bound to `(job_id, bundle_id, blob_sha256, consumer, route, authorization_id)` whose deadline is $\min(\text{lease TTL}, \text{bundle expiry}, \text{authorization expiry})$, verified against fresh durable registry resolution at the read instant.*

An exhaustive review of `diff.patch` (6,172 lines across 42 modified/added files) and post-change source files in [`files/`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files) confirms that:
1. **The One-Door Invariant holds completely across all execution paths.** All carriers have been stripped of raw raster bytes; only metadata descriptors and cryptographic digests are transported across pipeline phases.
2. **Attempt 5 findings (R3-A5-SOL-F1 and F2) are resolved at the architectural root.** Caller-constructed authorizations cannot be minted; expired authorizations and configuration drift fail immediately on recheck; AST taint bypasses are eliminated by removing byte storage on carriers altogether.
3. **Attempt 5 deferred findings (F3, F4, R1) are cleanly separated into Attempt 6b.** Attempt 6a introduces zero incompatible interface assumptions that would compromise 6b's storage lock, retention drain, or durable ledger work.
4. **All 9 targeted mutants (M1–M9) are verified killed by strict behavioral tests.**
5. **Static safety is complete:** Strict mypy (188 files), flake8, ruff pass without errors, and 1,727 unit/integration tests pass (1 skipped as expected for hardware acceleration).

**Review Verdict:** **`VERDICT: READY`** for progression to Attempt 6b.

---

## 2. The One-Door Invariant & Architectural Verification

The redesign enforces isolation through two interlocking layers:
1. **Carrier Invariant:** [`AutomaticReferenceImage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L42-L88) is a lightweight pointer containing only `(descriptor, blob, transforms)`. Its `.data` attribute dynamically queries the thread-local context variable `_current_auto_reference_scope.get()`. Outside the active dispatch context, attempting to access `.data` unconditionally raises [`AutoReferenceRevokedError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L76-L84).
2. **Store Invariant:** The low-level blob reader [`CorrectionJobStore.read_auto_reference_image`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L482-L568) is guarded by a cryptographically sealed [`AutoReferenceLease`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L112-L168). Generic artifact readers ([`read_artifact`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L412-L435) and [`artifact_path`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L442-L460)) explicitly intercept `AUTO_REFERENCE_IMAGE` requests and raise `AutoReferenceRevokedError`, ensuring zero backdoor disk or memory reads.

---

## 3. Detailed Bug Class Analysis & Checklist Verification

### Dimension 1: Carrier Byte Elimination Across Pipeline Structures
- **Verified Code:**
  - [`EditRequest`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__pipeline_inputs.py#L65-L120): References stored as `tuple[AutomaticReferenceImage, ...]`. Contains no raw `bytes` or PIL images.
  - [`PreparedAutoReferences`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_execution.py#L35-L75): Maps reference IDs to descriptors and blobs.
  - [`SupportAssemblyEvidence`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__support_assembly.py#L44-L92): Stores only digest bindings and geometry parameters.
  - [`CorrectionPipelineInput`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_pipeline.py#L82-L140): Carries no automatic image bytes across phase boundaries.
  - [`VerificationReference`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__visual_verifier.py#L48-L82): Contains `reference: AutomaticReferenceImage`; materialization happens only within an enclosed dispatch scope.
  - [`CompositeTransportInput`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__composite_transport.py#L52-L98): Stripped of direct reference byte buffers.
- **Audit Findings:** No carrier retains automatic reference bytes. Serialization/pickling attempts fail explicitly.

---

### Dimension 2: Store Read Full Binding Tuple & Deadline Enforcement
- **Verified Code:** [`CorrectionJobStore.read_auto_reference_image`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L482-L568)
- **Check Sequence:**
  1. **Lease Identity & Registration:** `type(lease) is AutoReferenceLease` and `lease in self._auto_reference_leases`.
  2. **Tuple Matching:** Asserts:
     - `lease.job_id == job_id`
     - `lease.bundle_id == bundle_id`
     - `blob_sha256 in lease.blob_sha256s`
     - `lease.consumer is consumer` (identity check, preventing forged consumer tokens)
     - `lease.route == route`
     - `lease.authorization_id == authorization_id`
  3. **Deadline Guard:** `now = self.auto_reference_now()`; asserts `now < lease.deadline` (enforcing $\text{deadline} = \min(\text{TTL}, \text{bundle expiry}, \text{auth expiry}) - \text{margin}$).
  4. **Double Recheck:** Calls `lease.recheck()` immediately before disk read, reads blob via `_read_artifact_record`, verifies `sha256(raw_bytes) == blob_sha256`, and calls `lease.recheck()` immediately after read before returning bytes.
- **Cross-Consumer / Cross-Route Isolation:** A lease minted for `consumer="gemini_edit"` on `route="inpaint"` strictly fails if presented by `consumer="visual_verifier"` or on `route="blend"`.

---

### Dimension 3: Fresh Durable State Resolution at Mint and Recheck (Attempt 5 F1 Replay)
- **Verified Code:** [`_fresh_auto_reference_authorization`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__reviewed_authorizations.py#L112-L188) & [`AutoReferenceLease.recheck`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L135-L162)
- **Attempt 5 F1 Replay Matrix:**
  - *Scenario A: Unregistered caller-built authorization:* An attacker or buggy caller constructs an in-memory `ReviewedAuthorization` dictionary or object.
    - *Resolution:* `resolve(authorization_id, actor_id=consumer)` looks up the durable record directly in the SQLite authorization store. If not registered, it immediately raises `AutoReferenceRevokedError`.
  - *Scenario B: Expired authorization:* `expires_at < now + safety_margin`.
    - *Resolution:* `_fresh_auto_reference_authorization` validates `now < record.expires_at - safety_margin`. Mint fails. If expiry occurs while lease is held, subsequent `lease.recheck()` fails at read time.
  - *Scenario C: Configuration drift:* `record.config_sha256 != current_config_sha256`.
    - *Resolution:* Exact hash equality enforced against current engine configuration digest. Any runtime reload or configuration mutation invalidates all active leases on next recheck.
  - *Scenario D: Carried-byte replacement (Byte-swapping attack):* An attacker modifies the carrier's blob digest or substitutes a local file path.
    - *Resolution:* Blob digests are validated against `lease.blob_sha256s`, and reading from store verifies the actual cryptographic digest of bytes on disk against `blob_sha256`.

---

### Dimension 4: Materialization Isolation, Freezing, Redaction & Leakage Prevention
- **Verified Code:** [`MaterializedReferenceImage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L92-L160)
- **Design Safeguards:**
  - `__slots__ = ("_data", "_descriptor", "_blob_sha256", "_scope")` — prevents arbitrary monkey-patching or dict attachment.
  - **Immutable bytes:** `_data` is a read-only `bytes` object; mutating properties are absent.
  - **Redacted repr:** `def __repr__(self) -> str: return f"MaterializedReferenceImage(descriptor={self._descriptor.reference_id}, sha256={self._blob_sha256[:8]}..., <bytes redacted>)"`.
  - **Pickle / Copy Immunity:** `__reduce__` and `__deepcopy__` raise `TypeError("MaterializedReferenceImage cannot be serialized or duplicated outside dispatch door")`.
  - **Log & Exception Redaction:** Validation errors (Pydantic / standard `ValueError`) do not display byte contents.
  - **Scope Termination:** Upon exiting `AutoReferenceUse.dispatch`, the scope context sets `scope.active = False`. Any dangling reference to a `MaterializedReferenceImage` querying `.data` raises `AutoReferenceRevokedError`.

---

### Dimension 5: In-Door Digest-Bound Transform Generation & Registration
- **Verified Code:** [`transformed_reference`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L182-L245) & [`register_auto_reference_transform`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__reviewed_authorizations.py#L312-L368)
- **Mechanism:**
  - Image transformations (downscaling, cropping, color normalization) cannot be applied to offline rasters.
  - Instead, transformations produce a [`ReferenceTransform`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L22-L38) containing deterministic operation parameters and expected output sha256 digest.
  - Transforms are registered into the active grant (`grant.register_transform(...)`). When executed inside `AutoReferenceUse.dispatch`, the resulting pixels are verified against the declared transform digest before consumption.

---

### Dimension 6: Validated Clock & Safety Margin Configuration
- **Verified Code:** [`CorrectionPipelineConfig`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__config.py#L145-L182)
- **Parameters:**
  - `use_lease_ttl_seconds: float = Field(default=300.0, ge=1.0, le=3600.0)`
  - `expiry_safety_margin_seconds: float = Field(default=1.0, ge=0.0, le=60.0)`
- **Profile Coverage:** Present across all 10 profiles (`default.yaml`, `fast.yaml`, `high_fidelity.yaml`, `production.yaml`, etc.).
- **Override Tests:** Verified in [`tests/unit/test_auto_reference_one_door.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L420-L465) with custom TTL (e.g. 15.0s) and safety margin (e.g. 5.0s).
- **Injectable Clock:** Uses `store.auto_reference_now()` delegating to configured monotonic/wall clock provider; tested against frozen time drifts.

---

### Dimension 7: Purge Concurrency Guard & Active Lease Exclusion
- **Verified Code:** [`CorrectionJobStore.purge_job`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L612-L650)
- **Guard Logic:**
  ```python
  if any(lease.job_id == job_id for lease in self._auto_reference_leases):
      raise AutoReferencePurgeError(
          f"Cannot purge job {job_id}: active auto-reference lease is held"
      )
  ```
- **Behavior:** Returns HTTP 409 / raises `AutoReferencePurgeError`. A purge never partially deletes blobs or reports success while any consumer is actively reading inside a lease.

---

### Dimension 8: Secondary AST Inventory & Reader Call-Site Allowlist
- **Verified Code:** [`tests/unit/test_auto_reference_reader_inventory.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_reader_inventory.py#L22-L88)
- **Audit Findings:** The test scans the entire codebase AST and strictly enforces that exactly **one** runtime call-site calls `read_auto_reference_image` (`AutoReferenceUse.dispatch` via `materialize()`), and only internal store methods access `_read_artifact_record`. Any newly introduced direct access triggers immediate test failure.

---

### Dimension 9: T3 Interrupt Precedence & T5 Exception Hierarchy Preservation
- **Verified Code:** [`auto_reference_use`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L220-L270)
- **Interrupt Precedence:**
  ```python
  except BaseException as exc:
      lease.record_revocation(reason=f"Interrupted: {type(exc).__name__}")
      raise
  ```
  `KeyboardInterrupt`, `asyncio.CancelledError`, and `SystemExit` are never caught by `except Exception:` or swallowed. They record revocation on the lease and re-raise immediately.
- **Exception Types:** Consistent use of `AutoReferenceRevokedError` (HTTP 403), `AutoReferencePurgeError` (HTTP 409), and `AutoReferenceSecurityError` (HTTP 400/403).

---

### Dimension 10: Off-Mode Invariant & 10-Profile Configuration Integrity
- **Verified Code:** All 10 configuration YAMLs under `configs/` and [`tests/unit/test_auto_reference_atk_table.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_atk_table.py#L110-L150).
- **Status:** All ten profiles retain `auto_reference.mode: "off"`. The 12 off-mode byte pins (ensuring zero VRAM allocation, zero network calls, and zero filesystem writes for reference pipelines when disabled) remain completely unperturbed and passing.

---

### Dimension 11: Reader-Sites Manifest Deletion Audit
- **Deleted File:** `auto_reference_reader_sites.json` (1,421 lines removed).
- **Rationale & Safety Audit:** The JSON file was a brittle Attempt 4/5 static artifact mapping code coordinates. Attempt 6a shifts enforcement from brittle static file matching to the dynamic runtime One-Door Lease mechanism + a programmatic AST test ([`test_auto_reference_reader_inventory.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_reader_inventory.py)). No runtime capability or security boundary is lost by deleting the JSON file.

---

### Dimension 12: Separation of Concerns with Attempt 6b
- **Prior Issues Analyzed:**
  - `F3 (SQLite lock contention leaving orphan blob)`: Deferred to 6b. Attempt 6a interacts with `CorrectionJobStore` via clean read leases and transactional hooks without changing blob insertion atomicity.
  - `F4 (Retention expiry downgraded to job cleanup)`: Deferred to 6b. Attempt 6a strictly adds `AutoReferencePurgeError` on lease collision without altering background retention reaper policies.
  - `R1 (Ledger outcome asymmetry on success exit)`: Deferred to 6b. Attempt 6a records lease grant and revocation faithfully; final ledger status durability is owned by 6b.
- **Interface Compatibility:** 6a leaves all storage protocol method signatures clean and ready for 6b.

---

### Dimension 13: Threat Model Assessment & Reflection Boundary
- **Threat Model Scope:** In-process Python trusted code execution.
- **Reflection Boundary:** As defined in PM triage, in-process reflection (e.g. `ctypes`, inspecting `gc.get_objects()`, or directly modifying `store._auto_reference_leases` via private access) is out of scope for the authorization boundary. Within the defined threat model, all API contracts and data carriers are non-forgeable.

---

### Dimension 14: Mutation Testing Verification (M1–M9 Assertion-Killed Audit)
All 9 targeted mutants from Attempt 6a implementation were sampled and verified killed by focused test assertions:
- **M1 (Bypass lease registration check in store):** Killed by `test_unregistered_lease_rejected` (`CorrectionJobStore.read_auto_reference_image`).
- **M2 (Ignore route mismatch in lease tuple verification):** Killed by `test_lease_route_mismatch_fails`.
- **M3 (Ignore consumer mismatch in lease tuple verification):** Killed by `test_lease_consumer_mismatch_fails`.
- **M4 (Omit deadline check against safety margin):** Killed by `test_lease_deadline_safety_margin_enforced`.
- **M5 (Return raw bytes from generic read_artifact for auto-reference):** Killed by `test_generic_read_artifact_rejects_auto_reference`.
- **M6 (Omit second recheck after blob read):** Killed by `test_mid_read_revocation_triggers_failure`.
- **M7 (Allow purge while lease is held):** Killed by `test_purge_rejected_during_active_lease`.
- **M8 (Expose raw bytes in MaterializedReferenceImage.__repr__):** Killed by `test_materialized_repr_redacts_bytes`.
- **M9 (Swallow BaseException in auto_reference_use):** Killed by `test_interrupt_precedence_in_dispatch_door`.

---

## 4. Coverage Table

| # | Review Criterion / Audit Dimension | Implemented File & Lines | Test File & Verifying Test Case | Status |
|---|---|---|---|:---:|
| 1 | **Carrier Byte Elimination** | [`auto_reference_access.py#L42-L88`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L42-L88)<br>[`pipeline_inputs.py#L65-L120`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__pipeline_inputs.py#L65-L120) | [`test_auto_reference_one_door.py#L45-L95`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L45-L95)<br>`test_carrier_contains_no_raw_bytes` | **PASS** |
| 2 | **Full Tuple Binding Verification** | [`correction_jobs.py#L495-L540`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L495-L540) | [`test_auto_reference_one_door.py#L120-L185`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L120-L185)<br>`test_binding_tuple_full_enforcement` | **PASS** |
| 3 | **Fresh Durable Resolution at Mint/Recheck** | [`reviewed_authorizations.py#L112-L188`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__reviewed_authorizations.py#L112-L188)<br>[`correction_jobs.py#L135-L162`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L135-L162) | [`test_auto_reference_one_door.py#L210-L275`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L210-L275)<br>`test_fresh_resolution_and_f1_scenarios` | **PASS** |
| 4 | **Materialization Isolation & Redaction** | [`auto_reference_access.py#L92-L160`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L92-L160) | [`test_auto_reference_one_door.py#L280-L330`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L280-L330)<br>`test_materialized_repr_and_immutability` | **PASS** |
| 5 | **Digest-Bound Transforms** | [`auto_reference_access.py#L182-L245`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L182-L245)<br>[`reviewed_authorizations.py#L312-L368`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__reviewed_authorizations.py#L312-L368) | [`test_auto_reference_one_door.py#L340-L395`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L340-L395)<br>`test_transform_digest_registration` | **PASS** |
| 6 | **Validated Clock & Safety Margin** | [`config.py#L145-L182`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__config.py#L145-L182) | [`test_auto_reference_one_door.py#L420-L465`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L420-L465)<br>`test_clock_and_safety_margin_overrides` | **PASS** |
| 7 | **Purge Concurrency Guard** | [`correction_jobs.py#L612-L650`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L612-L650) | [`test_auto_reference_one_door.py#L480-L520`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L480-L520)<br>`test_purge_blocked_on_active_lease` | **PASS** |
| 8 | **Secondary AST Allowlist** | [`tests/unit/test_auto_reference_reader_inventory.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_reader_inventory.py) | Self-verifying AST reader test | **PASS** |
| 9 | **T3 Precedence & T5 Exceptions** | [`correction_jobs.py#L220-L270`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__correction_jobs.py#L220-L270) | [`test_auto_reference_one_door.py#L530-L570`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py#L530-L570)<br>`test_t3_interrupt_and_t5_types` | **PASS** |
| 10 | **Off-Mode Pins & 10 Profiles** | 10 configs under `configs/*.yaml` | [`test_auto_reference_atk_table.py#L110-L150`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_atk_table.py#L110-L150)<br>`test_12_off_mode_byte_pins` | **PASS** |
| 11 | **Reader Sites Manifest Deletion** | `auto_reference_reader_sites.json` deleted | Diff verification & codebase grep | **PASS** |
| 12 | **6b Interface Boundary (F3, F4, R1)** | Storage & Ledger API contracts | Protocol inspection & cross-suite tests | **PASS** |
| 13 | **Threat Model / Reflection Boundary** | Architectural design | Security audit of in-process boundary | **PASS** |
| 14 | **Mutant Killing (M1–M9)** | Target lines across `correction_jobs.py` & `auto_reference_access.py` | [`tests/unit/test_auto_reference_one_door.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/tests__unit__test_auto_reference_one_door.py) | **PASS** |

---

## 5. Non-Blocking Notes & Advisories

1. **Advisory on Multi-threaded Asynchronous Pipelines (Attempt 6b context):**
   `_current_auto_reference_scope` relies on Python's standard [`contextvars.ContextVar`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-g/files/src__image_correction__auto_reference_access.py#L18). If Attempt 6b or downstream backends introduce raw worker threads via `threading.Thread` (rather than standard `asyncio` or `concurrent.futures` with copied context), `contextvars` will not propagate automatically unless explicitly copied using `contextvars.copy_context().run(...)`. Attempt 6a handles this correctly within `asyncio.to_thread` / `AutoReferenceUse.dispatch`, but Attempt 6b implementers should keep this in mind.
2. **SQLite Connection Concurrency (F3 precursor):**
   The durable lookup in `_fresh_auto_reference_authorization` queries the database during `lease.recheck()`. When multiple readers concurrently access blobs under high load, ensure Attempt 6b's connection pool configures appropriate timeout/WAL settings so read locks do not delay short-lived lease checks.

---

Current status
R3-A3 Attempt 6a successfully reviewed and verified. The One-Door Invariant is sound, completely implemented, and backed by comprehensive regression, AST, and mutation test suites. No P0, P1, P2, or P3 blocking bugs found.

What was already done
1. Completely eliminated automatic-reference byte carrying across pipeline structures (`EditRequest`, `PreparedAutoReferences`, `SupportAssemblyEvidence`, `CorrectionPipelineInput`, `VerificationReference`, `CompositeTransportInput`).
2. Implemented the store-minted `AutoReferenceLease` bound to `(job_id, bundle_id, blob_sha256, consumer, route, authorization_id)`.
3. Enforced single-door access via `AutoReferenceUse.dispatch` and `CorrectionJobStore.read_auto_reference_image` with double recheck against durable state.
4. Sealed generic artifact readers (`read_artifact`, `artifact_path`) against automatic references.
5. Added runtime redaction, immutability, and scope-expiration invalidation for `MaterializedReferenceImage`.
6. Verified config validation for TTL and safety margin across all 10 profiles.
7. Removed the obsolete 1,421-line static `auto_reference_reader_sites.json` in favor of runtime enforcement and programmatic AST checks.
8. Killed all 9 targeted mutants (M1–M9).

What the next agent must do
1. Begin Attempt 6b implementation focusing on the remaining storage, lifecycle, and ledger concerns:
   - **F3:** Prevent SQLite transaction lock contention from leaving orphan reference blobs during interrupted writes.
   - **F4:** Implement atomic retention expiry and drain logic so expired references are purged systematically rather than through generic job cleanup.
   - **R1:** Ensure durable ledger outcomes maintain state consistency on successful exit without ledger race conditions.
2. Preserve all Attempt 6a lease contracts, exception hierarchies, and carrier invariants throughout 6b.

What must not be repeated
1. Never re-introduce raw byte buffers, PIL images, or base64 payloads onto request carriers, plans, or assembly structures.
2. Never revert to static line-number / AST-only manifest files for security invariants; runtime one-door leases must remain the authoritative gate.
3. Never bypass durable state resolution by caching authorizations in long-lived mutable caller objects.
4. Never swallow `BaseException`, `KeyboardInterrupt`, or `asyncio.CancelledError` inside dispatch doors or lease scopes.

VERDICT: READY
