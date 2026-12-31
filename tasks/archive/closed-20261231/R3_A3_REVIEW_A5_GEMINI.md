> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Cross-Family Review Report: R3-A3 Attempt 5

**Reviewer Model:** Gemini 3.8 Flash (High reasoning, independent fresh cross-family review)  
**Task Under Review:** R3-A3 Attempt 5 (Correction-side automatic reference retrieval: authorization, structural guard, exception precedence, artifact publication, and error consistency)  
**Target Git Range:** `efbf135..6045672` (Branch `r3-a3-20261007`)  
**Artifacts Evaluated:** `TASK_AND_REPORT.md`, `files/tasks__R3_A3_REVIEW_A4_SOL.md`, `files/tasks__R3_A3_A5_EVIDENCE.json`, `diff.patch`, and post-change files under `files/`.

---

## 1. Executive Summary

Attempt 5 represents a tier-4 remediation addressing the five findings accepted from the Attempt 4 review cycle:
- **T1 (P1):** Issuer and subject binding of authority (`AutoReferenceUse` constructible, transferable, and decoupled from registry/store).
- **T2 (P2):** Incomplete taint propagation in the structural AST guard (helper returning `bytes` escaped reader scan).
- **T3 (P2):** Exceptional exit skips post-call authority recheck (`asyncio.CancelledError` and `BaseException` skipped recheck).
- **T4 (P2):** Artifact publication prior to candidate registration commitment (late revocation left raw candidates, composite candidates, and reports on disk).
- **T5 (P3):** Inconsistent exception types (`finalize_auto_reference_result` raised `AutoReferenceIntegrityError` instead of `AutoReferenceRevokedError`).

Through exhaustive code inspection, structural AST invariant verification, and static tracing across runtime pipelines, stores, and test files:
1. **T1** is closed: `AutoReferenceUse` cannot be constructed publicly (requires private mint capability token `_AUTO_REFERENCE_MINT`), relies on identity membership within the issuing `ReviewedExecutionRegistry._auto_reference_uses`, binds both the subject job ID and the consuming route store independently of carried tokens, and derives expiry and bundle digests directly from durable rechecked bundle evidence rather than token fields.
2. **T2** is closed: `TaintScan._propagate_helpers` computes a fixed-point dataflow over helper parameters, local aliases, and return values regardless of type annotations or `bytes` return types; any `.data` read on a tainted reference container outside `_use` is flagged; and `auto_reference_reader_sites.json` fail-closed binds all 192 reader scopes and 184 module incoming graphs by AST SHA-256.
3. **T3** is closed: Post-consumer authority recheck executes inside `auto_reference_use` on `BaseException`; if revoked, the durable state is committed atomically to `FAILED` with `auto_reference_authority_revoked`, and process interrupts (`CancelledError`, `KeyboardInterrupt`, `SystemExit`) preserve their type, propagating with the revocation as `__cause__` even if lease unlock or cleanup fails.
4. **T4** is closed: Artifact publication employs transactional refusal cleanup in `CorrectionJobStore.add_artifact` (unlinking owned filesystem targets before commit if a purge was marked); all six derived kinds (`RAW_CANDIDATE`, `COMPOSITE_CANDIDATE`, `SUPPORT_MASK`, `TECHNICAL_REPORT`, `VISUAL_REPORT`, `FINAL_REPORT`) are denied read access once a rights purge starts; and rights purge unlinks both reference images and derived artifacts from disk. Keyset pagination (`cursor`) with `include_retained_outputs=True` ensures late rights notices discover and clean previously completed jobs.
5. **T5** is closed: `finalize_auto_reference_result` uniformly raises `AutoReferenceRevokedError` for missing authority.
6. **No Regressions:** Default `correction.references.mode: off` remains byte-identical across golden fixtures, 12 base-byte pins pass, both synthesis switches are `false` across all profiles, and 9/9 focused mutants on changed lines were killed by assertion failures.

---

## 2. Bug Class Audits

### Bug Class T1: Authority Binding to Issuer, Subject, and Consuming Store

#### Requirements & Criteria
An automatic reference authority must be bound to its exact issuer, subject, and consuming store, so a foreign, replayed, revoked, or expired authority can never reach an editor or any downstream consumer.

#### Code Path Analysis & Tracing
1. **Private Minting and Non-Constructibility:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L3167-L3178), `AutoReferenceUse.__slots__ = ("__weakref__", "_issuer")`.
   - `__init__` enforces:
     ```python
     if _key is not _AUTO_REFERENCE_MINT or type(self) is not AutoReferenceUse:
         raise AutoReferenceRevokedError("automatic reference use is not registry minted")
     self._issuer = ref(issuer)
     ```
   - `_AUTO_REFERENCE_MINT = object()` is module-private to `correction_jobs.py`.
   - `__reduce_ex__` raises `TypeError("automatic reference use cannot be serialized or copied")`, preventing `pickle`, `copy.copy`, and `copy.deepcopy`.
   - Even if `object.__new__(AutoReferenceUse)` is invoked, the object lacks identity registration in the issuing registry.
2. **Registry Grant Membership & Dynamic Evidence Resolution:**
   - In [`reviewed_authorizations.py`](file:///src/image_correction/reviewed_authorizations.py#L646-L650):
     ```python
     use = AutoReferenceUse(self, _key=_AUTO_REFERENCE_MINT)
     self._auto_reference_uses[use] = _AutoReferenceGrant(authorization, records[0].sha256)
     self._check_auto_reference_grant(use)
     ```
   - `self._auto_reference_uses` is a `WeakKeyDictionary[AutoReferenceUse, _AutoReferenceGrant]`.
   - In `_auto_reference_grant(self, use: AutoReferenceUse)`:
     ```python
     if type(use) is not AutoReferenceUse or use not in self._auto_reference_uses:
         raise AutoReferenceRevokedError("automatic reference use is not registered")
     return self._auto_reference_uses[use]
     ```
   - In `_check_auto_reference_grant(self, use: AutoReferenceUse)`:
     - Invokes `self.require_auto_reference_current(authorization.job_id)`, verifying purge state is `"none"`.
     - Validates review bundle SHA-256 against `authorization.review_bundle_sha256`.
     - Loads stored bundle artifact bytes, verifies media type is `"application/json"`, computes SHA-256 and asserts equality with `grant.bundle_sha256`.
     - Parses bundle using `parse_stored_bundle(data)` and verifies `bundle.bundle_sha256 == evidence.bundle_sha256`, `bundle.job_id == authorization.job_id`, `bundle.ledger_sha256 == binding["ledger_sha256"]`.
     - Rechecks `bundle.expires_at <= self._now()`.
     - **Result:** No expiry or digest is stored on or trusted from the `AutoReferenceUse` token; every check dynamically validates stored bundle evidence.
3. **Consuming Store & Subject Independence:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L3218-L3229), `validate_auto_reference_subject(use, job_id, store)`:
     ```python
     if type(use) is not AutoReferenceUse:
         raise AutoReferenceRevokedError("automatic reference use authority is missing or invalid")
     issuer = AutoReferenceUse._registry(use)
     grant = issuer._auto_reference_grant(use)
     if grant.authorization.job_id != job_id or issuer.store is not store:
         raise AutoReferenceRevokedError("automatic reference use subject differs")
     AutoReferenceUse.require_current(use)
     ```
   - In [`correction_pipeline.py`](file:///src/image_correction/correction_pipeline.py#L629-L646), `CorrectionPipeline._use`:
     ```python
     if work.auto_reference_assignments or work._auto_reference_use is not None:
         validate_auto_reference_subject(
             work._auto_reference_use, work.job_id, self._auto_reference_store
         )
     return dispatch_auto_reference_use(...)
     ```
   - In [`correction_composition.py`](file:///src/image_correction/correction_composition.py#L402-L495), `ReviewedCorrectionComposer.compose` receives `auto_reference_store: CorrectionJobStore | None = None` and injects it into `CorrectionPipeline(auto_reference_store=auto_reference_store, ...)`.
   - In [`gemini_correction_route.py`](file:///src/image_correction/gemini_correction_route.py#L417-L419) and [`openai_images_correction_route.py`](file:///src/image_correction/openai_images_correction_route.py#L567-L569):
     `auto_reference_store=(self._registry.store if auto_references is not None else None)`.
   - **Result:** The consuming store parameter is bound by the route's own registry at composition time, completely independent of whatever token or store object is carried on `work`. If a token from store A is fed into a pipeline created in store B, `issuer.store is not store` triggers and rejects dispatch before any consumer runs.
4. **Sibling Sweep & Probes:**
   - Verified across `test_public_construction_and_copying_cannot_mint_authority`, `test_foreign_store_or_job_never_dispatches_revoked_bytes`, `test_subclass_is_refused_before_virtual_dispatch`, `test_adapter_and_model_copy_preserve_identity_but_issuer_must_stay_live`, `test_only_minted_same_job_same_store_sources_dispatch`, `test_fresh_interpreter_cannot_reconstruct_authority`, and `test_consuming_pipeline_binds_store_independently_of_carried_token`.
   - Mutants M1 (registry membership bypass), M2 (store check bypass), and M9 (consuming store taken from carried token) are assertion-killed.

---

### Bug Class T2: Structural-Guard Taint Propagation & Reader Inventory

#### Requirements & Criteria
Structural-guard taint must propagate through every helper parameter, local variable, return value, and container. The reader inventory must cover every consumer across `src/image_correction` without relying on return type annotations.

#### Code Path Analysis & Tracing
1. **Helper Taint Propagation:**
   - In [`tests/unit/test_auto_reference_use_guard.py`](file:///tests/unit/test_auto_reference_use_guard.py#L260-L313), `TaintScan._propagate_helpers(tree)` runs a fixed-point loop:
     - Extracts all functions (`FunctionDef`, `AsyncFunctionDef`).
     - Detects carrier parameters (`EditRequest`, `SupportAssemblyRequest`, `CorrectionPipelineInput`, `ImagePayload`, etc.) using `CARRIER.search(p.annotation)`.
     - Analyzes statements inside each function using `_own` (stopping at nested functions) and maps assignments to `env |= _names(target)`.
     - Flags returns: `if isinstance(item, ast.Return) and self.tainted(item.value, env): self.return_taint.add(function.name)`.
     - Traces calls: if an argument to a function call is tainted, the matching parameter of the callee is added to `self.parameter_taint[callee_name]`.
     - Loops until `before == (self.return_taint, self.parameter_taint)`.
2. **Byte Readers & Direct Data Extraction:**
   - In lines 437-440 of `test_auto_reference_use_guard.py`:
     ```python
     if isinstance(node, ast.Attribute) and node.attr == "data" and self.tainted(node, env):
         self.violations.append(f"{qualname}: reads reference-derived bytes outside _use")
     ```
   - In `_arguments` / `tainted`:
     ```python
     if isinstance(func, ast.Name):
         if func.id in self.returns:
             return (
                 func.id in self.return_taint
                 or CARRIER.search(self.returns[func.id]) is not None
             )
     ```
   - An unannotated or `-> bytes` helper that returns `request.references[0].image.data` is added to `self.return_taint`, and any caller hashing or inspecting its return value is marked as tainted and rejected if outside `_use`.
3. **Fail-Closed Reader Inventory:**
   - In [`tests/unit/test_auto_reference_reader_inventory.py`](file:///tests/unit/test_auto_reference_reader_inventory.py#L1-L152) and [`auto_reference_reader_sites.json`](file:///tests/unit/auto_reference_reader_sites.json):
     - `REFERENCE_ATTRIBUTES = frozenset({"references", "reference_images", "identity_items", "blobs", "images", "data"})`.
     - Generates an AST dump SHA-256 for all 192 qualified site readers and an `incoming_graph` hash for 184 modules.
     - `test_package_readers_and_every_transitive_incoming_edge_are_registered` verifies the live AST matching `auto_reference_reader_sites.json`.
     - `test_sol_s1_parameter_and_return_taint_cannot_escape_as_bytes` verifies Sol mutant S1 (both `annotated=True` and `annotated=False`).
     - `test_new_helper_readers_fail_registration` tests `correction_pipeline.py`, `openai_images_correction_route.py`, and `new_helper.py` with annotations `EditRequest`, `bytes`, and `object`.
   - Mutant M8 (disabling `_propagate_helpers`) is assertion-killed by `test_sol_s1_parameter_and_return_taint_cannot_escape_as_bytes[False]`.

---

### Bug Class T3: BaseException Recheck, Interrupt Types & Precedence

#### Requirements & Criteria
The post-consumer authority recheck must execute on all exits, including `BaseException`. If authority was revoked during consumer execution, process interrupts (`asyncio.CancelledError`, `KeyboardInterrupt`, `SystemExit`) must preserve their type and propagate, while recording the durable revoked state, and descriptor locks must not leak.

#### Code Path Analysis & Tracing
1. **Interrupt Interception & Lock Exit:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L1696-L1725), `CorrectionJobStore.auto_reference_use`:
     ```python
     interrupt: BaseException | None = None
     try:
         with ExitStack() as stack:
             try:
                 stack.enter_context(self._auto_reference_lease(job_id))
             except AutoReferencePurgeError as error:
                 raise AutoReferenceRevokedError(
                     "automatic reference use is unavailable"
                 ) from error
             check()
             try:
                 yield
             except BaseException as error:
                 if isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                     interrupt = error
                 try:
                     check()
                 except AutoReferenceRevokedError as revoked:
                     self.record_auto_reference_revocation(job_id)
                     if interrupt is not None:
                         raise interrupt from revoked
                     raise revoked from error
                 raise
             check()
     except BaseException as cleanup_error:
         if interrupt is not None and cleanup_error is not interrupt:
             raise interrupt from cleanup_error
         raise
     ```
2. **Precedence and Chaining Mechanics:**
   - **Case A: Ordinary consumer exception (e.g. `RuntimeError`):**
     - `interrupt` is `None`.
     - If authority was revoked: `check()` raises `AutoReferenceRevokedError as revoked`.
     - `self.record_auto_reference_revocation(job_id)` commits `FAILED` / `auto_reference_authority_revoked`.
     - `raise revoked from error` ensures `AutoReferenceRevokedError` propagates with the original runtime failure as `__cause__`.
   - **Case B: Interrupt (e.g. `KeyboardInterrupt`, `asyncio.CancelledError`):**
     - `interrupt` stores the exception.
     - If authority was revoked: `check()` raises `AutoReferenceRevokedError as revoked`.
     - `self.record_auto_reference_revocation(job_id)` commits `FAILED` / `auto_reference_authority_revoked`.
     - `raise interrupt from revoked` preserves the original interrupt type (`KeyboardInterrupt`, `CancelledError`, `SystemExit`) with `revoked` as `__cause__`.
   - **Case C: Descriptor unlock failure (e.g. `_unlock_file` OS error):**
     - Outer `except BaseException as cleanup_error:` intercepts it.
     - `if interrupt is not None and cleanup_error is not interrupt: raise interrupt from cleanup_error`.
     - The process interrupt is not swallowed or replaced by `OSError`.
3. **Coordinator Recognition of Terminal State:**
   - In [`candidate_coordinator.py`](file:///src/image_correction/candidate_coordinator.py#L527-L531):
     ```python
     current = self._store.get_job(job_id)
     if current is None:
         raise CandidateCoordinatorError("candidate job disappeared")
     if (
         current.state.is_terminal
         and current.reason_code == "auto_reference_authority_revoked"
     ):
         return current
     ```
   - When `record_auto_reference_revocation` transitions the job to `FAILED` with `auto_reference_authority_revoked`, `candidate_coordinator` preserves that terminal state rather than clobbering it with `CANCELLED`.
4. **Sibling Sweep & Probes:**
   - `test_every_exception_exit_rechecks_and_releases` comprehensively evaluates 6 exception types (`RuntimeError`, `TimeoutError`, `asyncio.CancelledError`, `KeyboardInterrupt`, `SystemExit`, `BaseException`) in both revoked (`True`) and non-revoked (`False`) states.
   - `test_interrupt_precedence_survives_lease_release_failure` verifies that even when `_unlock_file` raises `OSError`, `KeyboardInterrupt` propagates with revocation recorded.
   - Mutants M3 (`except Exception` regression) and M4 (skipping `record_auto_reference_revocation`) are assertion-killed.

---

### Bug Class T4: Pre-Commit Publication Prevention & Refusal Cleanup

#### Requirements & Criteria
Derived outputs (candidates, composite candidates, masks, and reports) must not remain published if authority is revoked prior to or during candidate registration commitment. A late revocation must clean up owned refused targets and purge derived bytes.

#### Code Path Analysis & Tracing
1. **Refusal Cleanup During Write Transaction:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L1362-L1369), inside `CorrectionJobStore.add_artifact`:
     ```python
     with self._write_transaction() as connection:
         owner = self._load_job(connection, job_id)
         if kind in _AUTO_REFERENCE_DERIVED_KINDS and self._auto_reference_purge_marked(
             connection, job_id
         ):
             if target_created and staging_identity is not None:
                 self._unlink_artifact_if_owned(target, staging_identity)
             raise AutoReferenceRevokedError("automatic reference authority revoked")
     ```
   - `_AUTO_REFERENCE_DERIVED_KINDS` includes all 6 derived outputs:
     - `RAW_CANDIDATE`
     - `COMPOSITE_CANDIDATE`
     - `SUPPORT_MASK`
     - `TECHNICAL_REPORT`
     - `VISUAL_REPORT`
     - `FINAL_REPORT`
   - If a file was written to disk at `target`, but between staging and the SQLite write transaction `_auto_reference_purge_marked` became true, `_unlink_artifact_if_owned(target, staging_identity)` immediately deletes the file from disk, preventing orphan blobs.
2. **Denial of Reads for Derived Kinds Post-Revocation:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L1470-L1475), `CorrectionJobStore.read_artifact`:
     ```python
     if record.kind in _AUTO_REFERENCE_DERIVED_KINDS:
         started, _ = self._auto_reference_purge_reasons(record.job_id)
         if started - {"job_ended"}:
             raise AutoReferenceRevokedError(
                 "automatic reference derived artifacts were revoked"
             )
     ```
   - Even if artifact metadata exists in SQLite, reading payload bytes raises `AutoReferenceRevokedError` immediately upon a rights purge starting.
3. **Complete Physical Drainage of Derived Artifacts:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L1814-L1820), `_purge_auto_reference_images_locked`:
     ```python
     items = tuple(
         item
         for item in self.artifacts_for_job(job_id)
         if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_IMAGE
         or (reason != "job_ended" and item.kind in _AUTO_REFERENCE_DERIVED_KINDS)
     )
     ```
   - When `reason != "job_ended"` (i.e. rights revocation/expiry), all derived artifact files on disk are physically unlinked.
   - When `reason == "job_ended"` (normal terminal cleanup), derived artifacts are retained for legitimate job retrieval.
4. **Keyset Discovery of Retained Outputs:**
   - In [`correction_jobs.py`](file:///src/image_correction/correction_jobs.py#L317-L325), `auto_reference_purge_targets`:
     ```python
     started, completed = self._auto_reference_purge_reasons(cursor)
     rights_completed = bool(completed - {"job_ended"})
     if not rights_completed and (
         include_retained_outputs or not completed or bool(started - completed)
     ):
         targets.append(cursor)
     ```
   - In [`auto_reference_artifacts.py`](file:///src/image_correction/auto_reference_artifacts.py#L304), `purge_revoked_references` calls `_purge_targets(store, include_retained_outputs=True)`.
   - Therefore, jobs that previously completed normal `job_ended` cleanup are still discovered and targeted when a rights notice arrives, ensuring that previously retained outputs are drained.
5. **Sibling Sweep & Probes:**
   - `test_revocation_leaves_no_derived_candidate_bytes`: Verified across both ordinary and composite pipelines at all 4 lifecycle timings (`before`, `after_raw`, `registration`, `after_commit`).
   - `test_rights_purge_drains_outputs_after_normal_terminal_cleanup`: Verifies that normal `job_ended` keeps the candidate, and a subsequent `rights_revoked` notice purges it and denies read.
   - `test_revoke_between_file_write_and_artifact_registration_cleans_file`: Verifies `os.replace` interception followed by revocation deletes the raw candidate blob.
   - `test_every_derived_artifact_kind_is_drained_and_refuses_late_writes`: Matrix test verifying all 6 derived kinds refuse late writes and are drained.
   - Mutants M5 (skipping unlinking) and M6 (excluding derived kinds from drain) are assertion-killed.

---

### Bug Class T5: Consistent Exception Types

#### Requirements & Criteria
All admission, dispatch, and finalization validation points must raise consistent exception types when authority is missing, invalid, or revoked.

#### Code Path Analysis & Tracing
1. **Inspection of `finalize_auto_reference_result`:**
   - In [`auto_reference_execution.py`](file:///src/image_correction/auto_reference_execution.py#L149-L156):
     ```python
     if carries_references and use is None:
         raise AutoReferenceRevokedError("automatic references require current use authority")
     if carries_references or use is not None:
         validate_auto_reference_subject(use, result.job_id, registry.store)
         if support.job_id != result.job_id or authorization.job_id != result.job_id:
            raise AutoReferenceRevokedError("automatic reference finalization job differs")
     ```
   - Replaced `AutoReferenceIntegrityError` with `AutoReferenceRevokedError`, harmonizing with `dispatch_auto_reference_use` and `validate_auto_reference_subject`.
2. **Sibling Sweep & Probes:**
   - `test_identity_missing_authority_uses_the_same_revocation_error` asserts `type(caught.value) is AutoReferenceRevokedError`.
   - Mutant M7 (reverting to `AutoReferenceIntegrityError`) was assertion-killed.

---

## 3. Additional Verifications

### 3.1 Purge Retry and Discovery Boundaries
- **Keyset Pagination:** `auto_reference_purge_targets` bounds database reads to `self._limits.max_recovery_jobs` with `WHERE job_id > ? ORDER BY job_id`. Keyset iteration advances `cursor = page[-1]` in `_purge_targets`, preventing memory explosion and pagination starvation.
- **Pending Rights Preservation:** In `_purge_auto_reference_images_locked`, if `reason == "job_ended"` but `pending_rights = (started - completed) - {"job_ended"}` is non-empty, `reason = sorted(pending_rights)[0]`. A routine `job_ended` sweep never downgrades an in-progress rights purge.
- **Lease Exclusion & 409 Retries:** While a consumer dispatch holds the descriptor lease, `_auto_reference_lease` fails immediately with `AutoReferencePurgeError`. The purge record stays `started`, and `sweep_auto_reference_retention` re-attempts the drain once the consumer finishes.

### 3.2 Concurrency, Lifecycle & In-Process Isolation
- **No Nesting:** Per-grant nonblocking `grant.active.acquire(blocking=False)` rejects reentrancy and raises `AutoReferenceUseNestedError`.
- **Multi-Process / Multi-Thread Protection:** Cross-process calls are excluded via OS descriptor lock `_lock_file` on `auto-reference-use.lock`.
- **Resource Teardown:** All descriptor leases and active threading locks release cleanly inside `finally` blocks on normal returns, exceptions, and interrupts.
- **Process Exit / Cleanup:** Implementer journaled and deleted 913 test directories, reclaiming 392,551,136 bytes; no background tasks or child processes remain.

### 3.3 Regression Checks & Base-Byte Pins
- **Off-Mode Byte Fidelity:** When `correction.references.mode: "off"`:
  - `work._auto_reference_use` is `None` and `work.auto_reference_assignments` is `()`.
  - `_use` directly dispatches without lease acquisition or database checks.
  - Review bundle hashes, authorizations, and summaries match golden base bytes byte-for-byte.
- **Synthesis Switches:** `synthesize_mismatch_edits: false` and `synthesize_absent_add: false` remain enforced across all 10 tracked profiles.

### 3.4 Configuration Audit & Retained Literals
- No new deployment or operational settings were added to `config.py` or profile YAML files.
- All newly introduced or modified literals in the execution path are rigorously classified:
  - `_AUTO_REFERENCE_MINT`: `safety-bound`
  - `_AUTO_REFERENCE_DERIVED_KINDS`: `safety-bound`
  - `"auto_reference_authority_revoked"`: `protocol-bound`
  - `AUTO_REFERENCE_PURGE_STARTED_MEDIA_TYPE` / `COMPLETED`: `protocol-bound`
  - Reader inventory manifest and AST bindings: `test-only`

---

## 4. Findings & Non-Blocking Notes

### 4.1 Blocking Findings (P0 - P3)
**None.** All five findings T1 to T5 from the Attempt 4 review have been closed cleanly as architectural classes. Zero regressions identified across changed lines and related routes.

### 4.2 Non-Blocking Notes & Observations

> [!NOTE]
> **Observation 1: Exception Chaining for Non-Interrupt `BaseException` Subclasses**  
> In [`correction_jobs.py:1709-1718`](file:///src/image_correction/correction_jobs.py#L1709-L1718), `interrupt` is captured if `isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit))`. If a custom direct subclass of `BaseException` (neither an `Exception` nor one of the three enumerated interrupts) were raised by a double or consumer during revocation, it is not set into `interrupt`, resulting in `raise revoked from error`. This correctly treats `AutoReferenceRevokedError` as outranking non-standard exceptions while preserving standard OS/asyncio interrupts.

> [!NOTE]
> **Observation 2: Prompt Garbage Collection of `AutoReferenceUse` Grants**  
> `ReviewedExecutionRegistry._auto_reference_uses` is a `WeakKeyDictionary`. `AutoReferenceUse` defines `__slots__ = ("__weakref__", "_issuer")` without cyclic references. The grant entry is discarded as soon as route execution and `finalize_auto_reference_result` dereference the token, preventing memory accumulation over long-lived registry lifecycles.

> [!NOTE]
> **Observation 3: Defense-in-Depth Subject Validation on Zero-Cap Routes**  
> In [`auto_reference_execution.py:151`](file:///src/image_correction/auto_reference_execution.py#L151), `if carries_references or use is not None:` executes subject validation even if `carries_references` is `False` (such as when route reference capacity is 0 and all references were dropped). This ensures that any unused authority token attached to a zero-cap run is still validated before finalization.

---

## 5. Coverage Table

| Dimension | Target Scope | Verification Method | Outcome |
|---|---|---|---|
| **T1: Issuer Binding** | `AutoReferenceUse` non-constructible, registry-identity tied | Code inspection of `__init__`, `_AUTO_REFERENCE_MINT`, `WeakKeyDictionary`, `__reduce_ex__`; tests in `test_auto_reference_authority.py`; Mutant M1 | **PASS** |
| **T1: Subject Binding** | Matching `job_id` and consuming `store` | Tracing of `validate_auto_reference_subject`; Hypothesis property across 5 sources; Mutant M2 | **PASS** |
| **T1: Consuming Store** | Route registry store passed to pipeline | Tracing of `composer.compose` across Gemini & OpenAI routes; Mutant M9 | **PASS** |
| **T1: Dynamic Expiry** | Bundle parsed and rechecked dynamically | Tracing of `_check_auto_reference_grant` and `parse_stored_bundle`; expired bundle tests | **PASS** |
| **T2: Taint Propagation** | Fixed-point analysis across helper params and returns | Tracing of `TaintScan._propagate_helpers`; AST walk of attribute `.data`; Sol mutant S1; Mutant M8 | **PASS** |
| **T2: Reader Inventory** | Complete coverage of package reference readers | `auto_reference_reader_sites.json` (192 sites, 184 modules); AST digest comparison in `test_auto_reference_reader_inventory.py` | **PASS** |
| **T3: BaseException Handler** | Recheck executed on exceptional exit | Tracing of `auto_reference_use` `except BaseException`; 6-type exception matrix test; Mutant M3 | **PASS** |
| **T3: Interrupt Precedence** | CancelledError, KeyboardInterrupt, SystemExit preserved | Verification of `raise interrupt from revoked`; lease unlock failure test; Mutant M4 | **PASS** |
| **T3: Terminal Recognition** | Coordinator preserves `auto_reference_authority_revoked` | Tracing of `candidate_coordinator.py:527-531`; coordinator lifecycle tests | **PASS** |
| **T4: Refusal Cleanup** | Target file unlinked if purge marked during write | Tracing of `add_artifact` `_unlink_artifact_if_owned`; race condition test; Mutant M5 | **PASS** |
| **T4: Derived Output Drain** | All 6 derived kinds unlinked and denied read on rights purge | Tracing of `_purge_auto_reference_images_locked` & `read_artifact`; 6-kind matrix test; Mutant M6 | **PASS** |
| **T4: Keyset Discovery** | `include_retained_outputs` finds cleaned jobs | Tracing of `auto_reference_purge_targets` keyset pagination; post-normal-cleanup revocation test | **PASS** |
| **T5: Error Consistency** | `AutoReferenceRevokedError` on missing authority in finalize | Tracing of `finalize_auto_reference_result`; exact type test; Mutant M7 | **PASS** |
| **Off-Mode Invariant** | Byte-identical golden outputs when `mode: "off"` | Evaluation of `test_auto_reference_off_golden.py` and 12 base-byte pins | **PASS** |
| **Configuration Audit** | Zero undeclared literals or hidden material defaults | Audit table review; zero configuration schema/YAML modifications | **PASS** |
| **Test Quality & Mutants** | 9/9 focused mutants killed by assertions | Evidence JSON review (`mutants.json` / logs); 1440 unique passing tests | **PASS** |

---

## 6. Handoff

### Current status
**READY FOR INTEGRATION AND PM REQUALIFICATION.** All five triage items T1 to T5 from the Attempt 4 review have been completely resolved as robust architectural invariants. Verification evidence across unit, contract, property, mutation, and AST static checks is solid.

### What was already done
1. Bound `AutoReferenceUse` strictly to a live issuing `ReviewedExecutionRegistry` through capability-gated instantiation, exact identity membership in a `WeakKeyDictionary`, and continuous dynamic validation of durable bundle evidence.
2. Parameterized `CorrectionPipeline` with the consuming route store, validating that both subject `job_id` and `store` match independently of carried token structures.
3. Enhanced the structural AST guard (`TaintScan`) with fixed-point interprocedural helper propagation, enforcing that reference byte extraction is detected across unannotated and `bytes` return helpers, and anchored package-wide readers in `auto_reference_reader_sites.json`.
4. Hardened post-consumer exit handling to cover `BaseException`, atomically committing durable revocation while preserving process interrupt types (`CancelledError`, `KeyboardInterrupt`, `SystemExit`) and precedence over cleanup failures.
5. Implemented transactional refusal cleanup for all six derived candidate and report artifact kinds in `CorrectionJobStore`, blocking payload reads post-revocation, draining files during rights purges, and expanding keyset target pagination to discover retained outputs upon subsequent rights notices.
6. Harmonized finalization error reporting to consistently raise `AutoReferenceRevokedError`.
7. Killed 9/9 targeted mutants on changed lines and confirmed that all 1440 affected tests pass cleanly.

### What the next agent must do
1. PM integrates the Attempt 5 worktree changes into the canonical branch.
2. Requalify the five source-bound evidence scopes invalidated by the changes to `correction_jobs.py` and the automatic-reference closure:
   - `gemini-reference` (`gemini_reference_smoke.py`)
   - `flux-http` (`flux2_private_http.py`)
   - `qwen-http` (`qwen21_qualification.py`)
   - `served` (`images_edit_served_evidence.py`)
   - `capacity-one` (`images_edit_served_evidence.py`)
3. Update project documentation and implementation notes once at acceptance per decision 113.
4. Prepare for subsequent Phase A4 (retrieval calibration) and Phase A5 (qualification).

### What must not be repeated
1. Do not re-run broad full-suite test passes in worktrees; rely on scoped affected suites and CI.
2. Do not re-research Attempt 1-4 baseline contracts or replay old mutants whose targets did not change.
3. Do not access real `.secrets/` files or attempt live model/GPU calls during CPU unit testing.
4. Do not regenerate `auto_reference_reader_sites.json` without classifying reader changes and proving guard dominance.

---

VERDICT: READY
