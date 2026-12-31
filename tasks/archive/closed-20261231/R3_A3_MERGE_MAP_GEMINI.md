> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Merge Analysis Report: Branch `r3-a3` into `r3-integration`

This report provides a conflict and semantic impact analysis for merging branch `r3-a3` (R3-A3 correction auto-retrieval with release gate, `admitted_threads`, `AUTHORITY_LOCK`, `OperationAdmission`, and consumer revocation) into the R3 integration baseline (`r3-integration`, incorporating accepted R3-A1 auto-retrieval, DV2 digest v2, E2, R3-D json-depth bounded parsing, and attempt-2 Windows SQLite/lease handle closures).

---

## 1. Conflict Summary Table

| File | Hunks | Rating | Key Interaction |
|---|:---:|:---:|---|
| [`src/image_correction/correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__correction_jobs.py.markers.py) | 2 | Careful | Bounded JSON depth parsing (`loads_bounded`) vs. file-descriptor lock imports (`_lock_file`); placement transaction reader (`_TransactionPlacementReader`) vs. auto-reference authority gate (`AutoReferenceUse`, `dispatch_auto_reference_use`). Note: un-inventoried `json.loads` in r3-a3 purge marker helper requires bounded depth parsing under R3-D. |
| [`src/image_correction/correction_jobs_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__correction_jobs_api.py.markers.py) | 1 | Trivial | Import union: candidate relation attestation (`RelationCandidateAttestation`) from integration vs. auto-reference retention sweeps (`purge_and_report`, `sweep_auto_reference_retention`) from r3-a3. |
| [`src/image_correction/correction_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__correction_pipeline.py.markers.py) | 1 | Careful | Pydantic model field collision in `CorrectionPipelineInput`: N055 relation envelopes vs. R3-A3 `auto_reference_assignments`. Syntax hazard from conflicting closing parenthesis in markers; both fields must retain `exclude_if=lambda value: not value`. |
| [`src/image_correction/editor_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__editor_client.py.markers.py) | 1 | Careful | Import union: bounded JSON depth parsing (`loads_bounded`, `MAX_STORED_JSON_DEPTH`) in HTTP response parser vs. `explicit_bytes` extractor for reference parts. Critical security gate: automatic reference carriers must never be passed to transport without going through `release_to_transport`. |
| [`src/image_correction/editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__editor_service.py.markers.py) | 1 | Careful | Import union: `MAX_REQUEST_JSON_DEPTH, loads_bounded` for multipart metadata restoration vs. `explicit_bytes` for body size validation. Ensures bounded depth and carrier validation coexist on ingress. |
| [`src/image_correction/editor_worker_protocol.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__editor_worker_protocol.py.markers.py) | 1 | Careful | Import union: `MAX_STORED_JSON_DEPTH, loads_bounded` for framed JSON stream reads vs. `explicit_bytes` for worker request wire serialization. Subprocess boundary must reject unreleased automatic carriers and enforce framed stream depth. |
| [`src/image_correction/flux2_private_http.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__flux2_private_http.py.markers.py) | 1 | Careful | Import union: `MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded` for response parsing and provenance verification vs. `explicit_bytes` for writing test artifacts. Module closure list (`IMPLEMENTATION_FILES`) binds r3-a3 module additions for served qualification evidence. |
| [`src/image_correction/openai_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__openai_embeddings.py.markers.py) | 2 | **Risky** | Hunk 1 is import union (DV2 identity headers & depth vs. `admitted_threads` CPU work). Hunk 2 is **high risk**: integration returns `(await asyncio.shield(response_future), acknowledged)` tuple while r3-a3 returns scalar `await response_future`. Integration MUST win to preserve DV2 identity contract, avoid unpack crashes, and prevent premature cancellation of detached operations. |
| [`src/image_correction/openai_images_correction_route.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__openai_images_correction_route.py.markers.py) | 1 | Careful | Integration propagates candidate `deadline_monotonic` to `binding.work`, while r3-a3 wraps candidate execution with `finalize_auto_reference_result`. Must compose both: execute runner on deadline-updated `work` inside `finalize_auto_reference_result`. |
| [`src/image_correction/requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__requirement_runtime.py.markers.py) | 3 | Careful | Hunks 1 & 2 are import unions. Hunk 3 defines two distinct factories: `semantic_vetoes_from_settings` (integration) and `auto_reference_stage_from_settings` (r3-a3). Signature drift: `placement_limits_from_settings` gained an optional `semantic_guard` parameter; propagating it to auto-reference ADD synthesis preserves veto rules. |
| [`src/image_correction/reviewed_authorizations.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__reviewed_authorizations.py.markers.py) | 2 | Careful | Hunk 1 retains both `ledger`/`audit_plan` (N055 relation gate) and `auto_references` in `result`. Hunk 2 preserves `relation` detection (schema v3 upgrade) and pops ephemeral `auto_references` and `auto_reference_use` from stored authorization payloads. |
| [`src/image_correction/support_assembly.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__support_assembly.py.markers.py) | 2 | Careful | Hunk 1 combines `MAX_STORED_JSON_DEPTH, validate_json_bounded` and `InstanceOf`. Hunk 2 combines `RELATION_ENVELOPE_FRACTION_CEILING` and auto-reference evidence classes. In `_pipeline_input`, both `relation_envelopes` and `auto_reference_assignments`/`_auto_reference_use` are bound. |

---

## 2. Per-File Resolutions and Exact Code

### File 1: [`src/image_correction/correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__correction_jobs.py.markers.py)

#### Hunk 1 (Lines 40–49 in markers): Careful
- **What each side changed & why:**
  - `ours` (`integration`): imported `MAX_STORED_JSON_DEPTH, JsonDepthError, JsonEncodingError, loads_bounded` from [`image_correction.json_depth`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/json_depth.py) to enforce bounded JSON parsing on stored request payloads in `_submitted_inputs_complete`.
  - `theirs` (`r3-a3`): imported `_lock_file, _unlock_file` from [`image_correction.gpu_lease`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/gpu_lease.py) for the file-descriptor lock in `_auto_reference_lease`.
- **Resolution:** Keep both import sets:
```python
from image_correction.gpu_lease import _lock_file, _unlock_file
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    JsonEncodingError,
    loads_bounded,
)
```

#### Hunk 2 (Lines 3425–3569 in markers): Careful
- **What each side changed & why:**
  - `ours`: added `_TransactionPlacementReader` to provide a read-only view of the store bound to an open write transaction for placement evidence validation without nested transactions.
  - `theirs`: added `AutoReferenceUse`, `validate_auto_reference_subject`, and `dispatch_auto_reference_use` as the core registry-minted authority gate for automatic reference dispatch and revocation.
- **Resolution:** Retain both implementations sequentially before `_job_from_row`:
```python
class _TransactionPlacementReader:
    """Read-only view of the store bound to one open write transaction (R3 I3).

    It offers exactly the read methods the placement evidence validators use, answered
    through the transaction's own connection, so a terminal transition re-resolves its
    proof against the same snapshot it is about to commit, without a nested
    transaction. It has no write method.
    """

    __slots__ = ("_connection", "_store")

    def __init__(self, store: CorrectionJobStore, connection: sqlite3.Connection) -> None:
        self._store = store
        self._connection = connection

    def get_job(self, job_id: str) -> DurableCorrectionJob | None:
        _validate_identifier(job_id, "job_id")
        row = self._connection.execute(
            "SELECT 1 FROM correction_jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        return None if row is None else self._store._load_job(self._connection, job_id)

    def artifacts_for_job(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]:
        _validate_identifier(job_id, "job_id")
        return self._store._artifacts_for_job(self._connection, job_id)

    def read_artifact(self, artifact_id: str) -> bytes:
        _validate_identifier(artifact_id, "artifact_id")
        return self._store._read_artifact(self._connection, artifact_id)

    def placement_decision(self, proposal_id: str) -> PlacementDecisionRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        return self._store._load_placement_decision(self._connection, proposal_id)

    def get_placement_publication(self, proposal_id: str) -> PlacementPublicationRecord | None:
        _validate_identifier(proposal_id, "proposal_id")
        return self._store._load_placement_publication(self._connection, proposal_id)


class AutoReferenceUse:
    """Registry-minted authority to hand one job's automatic reference bytes to consumers.

    It binds one job, its exact stored bundle digest and the bundle expiry. It is never
    serialized: only ``ReviewedExecutionRegistry`` mints it, and a pipeline input rebuilt
    from public fields has none. Every consumer of automatic reference bytes (editor,
    compiler, preflight, reference cap, sent-edit planning, technical and visual
    verification, the composite final check and the identity judgement) runs through
    ``dispatch``, which checks authority, holds the job's use lease for the whole call
    and rechecks afterwards. Between dispatches no lease is held, so a purge can complete
    there and the next dispatch is refused. One accessor admits one call at a time; a
    call from inside another is refused, so exclusive leases never nest.
    """

    __slots__ = ("__weakref__", "_issuer")

    def __init__(
        self,
        issuer: ReviewedExecutionRegistry,
        *,
        _key: object,
    ) -> None:
        if _key is not _AUTO_REFERENCE_MINT or type(self) is not AutoReferenceUse:
            raise AutoReferenceRevokedError("automatic reference use is not registry minted")
        self._issuer = ref(issuer)

    def _registry(self) -> ReviewedExecutionRegistry:
        from image_correction.reviewed_authorizations import ReviewedExecutionRegistry

        # Never invoke an override supplied by an unregistered subclass.
        if type(self) is not AutoReferenceUse:
            raise AutoReferenceRevokedError("automatic reference use type is invalid")
        issuer_ref = getattr(self, "_issuer", None)
        issuer = issuer_ref() if type(issuer_ref) is ref else None
        if type(issuer) is not ReviewedExecutionRegistry:
            raise AutoReferenceRevokedError("automatic reference issuer is no longer live")
        issuer._auto_reference_grant(self)
        return issuer

    def __reduce_ex__(self, protocol: SupportsIndex, /) -> NoReturn:
        raise TypeError("automatic reference use cannot be serialized or copied")

    @property
    def job_id(self) -> str:
        return self._registry()._auto_reference_grant(self).authorization.job_id

    def require_current(self) -> None:
        """Fail fast between split subcalls of one dispatched consumer (no lease)."""

        self._registry()._check_auto_reference_grant(self)

    def dispatch[**P, T](self, consumer: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> T:
        """Run ``consumer`` under the use lease; its return stands only if still current."""

        issuer = AutoReferenceUse._registry(self)
        grant = issuer._auto_reference_grant(self)
        if not grant.active.acquire(blocking=False):
            raise AutoReferenceUseNestedError("automatic reference use cannot nest")
        owner = object()
        context_token = _AUTO_REFERENCE_DISPATCH.set(owner)
        grant.dispatch_owner.append(owner)
        try:
            with issuer._dispatch_auto_reference_grant(self, consumer):
                return consumer(*args, **kwargs)
        finally:
            grant.dispatch_owner.clear()
            _AUTO_REFERENCE_DISPATCH.reset(context_token)
            grant.active.release()


def validate_auto_reference_subject(
    use: AutoReferenceUse | None, job_id: str, store: CorrectionJobStore | None
) -> None:
    """Compare the carrying input's subject independently of the supplied authority."""
    if type(use) is not AutoReferenceUse:
        raise AutoReferenceRevokedError("automatic reference use authority is missing or invalid")
    issuer = AutoReferenceUse._registry(use)
    grant = issuer._auto_reference_grant(use)
    if grant.authorization.job_id != job_id or issuer.store is not store:
        raise AutoReferenceRevokedError("automatic reference use subject differs")
    AutoReferenceUse.require_current(use)


def dispatch_auto_reference_use[**P, T](
    use: AutoReferenceUse | None,
    carries_automatic_references: bool,
    consumer: Callable[P, T],
    /,
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """The single accessor through which automatic reference bytes reach any consumer.

    Without automatic references and without authority the consumer runs unchanged, so
    references-off requests, prompts and results stay byte-identical. Automatic
    references without registry-minted authority are refused before any call.
    """

    if use is None:
        if carries_automatic_references:
            raise AutoReferenceRevokedError("automatic reference use authority is missing")
        return consumer(*args, **kwargs)
    if type(use) is not AutoReferenceUse:
        raise AutoReferenceRevokedError("automatic reference use authority is invalid")
    return AutoReferenceUse.dispatch(use, consumer, *args, **kwargs)
```

- **Semantic Interactions to Flag:**
  1. *Unbounded JSON Parse in Stored Artifact Reader:* In `_auto_reference_purge_reasons` (lines 1758–1760), `r3-a3` introduces `payload = json.loads(self.read_artifact(record.artifact_id))`. Under R3-D depth policy (`test_json_depth.py::test_closed_capability_inventory`), parsing stored artifacts must go through `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)`. Leaving `json.loads` unchecked creates a new un-inventoried parser site.
  2. *Lock Invariants:* Ensure `bound_auto_reference_lease` maintains `with AUTHORITY_LOCK:` around `self._auto_reference_leases.add(lease)` and `self._auto_reference_leases.discard(lease)`.
- **Focused Tests:**
  `tests/unit/test_correction_jobs.py`, `tests/unit/test_auto_reference_artifacts.py`, `tests/unit/test_json_depth.py`, `tests/unit/test_missing_object_placement.py`.

---

### File 2: [`src/image_correction/correction_jobs_api.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__correction_jobs_api.py.markers.py)

#### Hunk 1 (Lines 21–32 in markers): Trivial
- **What each side changed & why:**
  - `ours`: imported `CandidateReviewDecision, RelationCandidateAttestation` for relation placement attestation endpoints.
  - `theirs`: imported `purge_and_report, sweep_auto_reference_retention` from [`image_correction.auto_reference_artifacts`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/auto_reference_artifacts.py) and `CandidateReviewDecision`.
- **Resolution:**
```python
from image_correction.auto_reference_artifacts import (
    purge_and_report,
    sweep_auto_reference_retention,
)
from image_correction.candidate_coordinator import (
    CandidateReviewDecision,
    RelationCandidateAttestation,
)
```
- **Focused Tests:**
  `tests/unit/test_correction_jobs_api.py`, `tests/unit/test_auto_reference_artifacts.py`.

---

### File 3: [`src/image_correction/correction_pipeline.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__correction_pipeline.py.markers.py)

#### Hunk 1 (Lines 176–186 in markers): Careful
- **What each side changed & why:**
  - `ours`: added `relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = Field(...)` to `CorrectionPipelineInput` for N055 relation envelope support evidence.
  - `theirs`: added `auto_reference_assignments: tuple[AutoEditAssignment, ...] = Field(...)` to `CorrectionPipelineInput` for R3-A3 auto-reference assignments.
- **Resolution:** Keep both fields. Ensure proper indentation and avoid the orphaned closing parenthesis from conflict markers:
```python
    # N055: versioned reviewed relation envelopes; omitted from dumps when empty.
    relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = Field(
        default=(), max_length=1, exclude_if=lambda value: not value
    )
    # R3-A3: this route attempt's automatic references per reviewed edit, appended
    # after the edit's reviewed reference ids. Empty (and omitted) when off.
    auto_reference_assignments: tuple[AutoEditAssignment, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
```
- **Semantic Interactions to Flag:**
  Both fields use `exclude_if=lambda value: not value`, ensuring empty tuples do not alter legacy JSON dumps or hashes. `_auto_reference_use` is attached as a private attribute on `CorrectionPipelineInput` by support assembly.
- **Focused Tests:**
  `tests/unit/test_correction_pipeline.py`, `tests/unit/test_auto_reference_execution.py`, `tests/unit/test_support_preview.py`.

---

### File 4: [`src/image_correction/editor_client.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__editor_client.py.markers.py)

#### Hunk 1 (Lines 17–22 in markers): Careful
- **What each side changed & why:**
  - `ours`: imported `MAX_STORED_JSON_DEPTH, loads_bounded` from [`image_correction.json_depth`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/json_depth.py) for bounded parsing of editor response JSON in `_parse_object`.
  - `theirs`: imported `explicit_bytes` from `.auto_reference_access` to safely unwrap reference images in multipart requests (`_transport.post`).
- **Resolution:**
```python
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .auto_reference_access import explicit_bytes
```
- **Semantic Interactions to Flag:**
  `explicit_bytes(reference.image)` is the core gate preventing automatic reference carriers from leaking directly across external network boundaries. Automatic references must be explicitly resolved and released through `release_to_transport`.
- **Focused Tests:**
  `tests/unit/test_editor_client.py`, `tests/unit/test_auto_reference_access.py`, `tests/unit/test_json_depth.py`.

---

### File 5: [`src/image_correction/editor_service.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__editor_service.py.markers.py)

#### Hunk 1 (Lines 23–28 in markers): Careful
- **What each side changed & why:**
  - `ours`: imported `MAX_REQUEST_JSON_DEPTH, loads_bounded` for bounded parsing of incoming multipart metadata in `_restore_request`.
  - `theirs`: imported `explicit_bytes` from `.auto_reference_access` for `_validate_request` reference byte summation.
- **Resolution:**
```python
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded

from .auto_reference_access import explicit_bytes
```
- **Semantic Interactions to Flag:**
  `loads_bounded` strictly enforces `MAX_REQUEST_JSON_DEPTH` (32) on incoming request metadata. In `_validate_request`, calculating request body size requires `explicit_bytes(ref.image)`, failing fast if an unreleased automatic carrier is presented.
- **Focused Tests:**
  `tests/unit/test_editor_service.py`, `tests/unit/test_auto_reference_access.py`, `tests/unit/test_json_depth.py`.

---

### File 6: [`src/image_correction/editor_worker_protocol.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__editor_worker_protocol.py.markers.py)

#### Hunk 1 (Lines 13–18 in markers): Careful
- **What each side changed & why:**
  - `ours`: imported `MAX_STORED_JSON_DEPTH, loads_bounded` for bounded parsing of framed JSON stream messages in `read_frame`.
  - `theirs`: imported `explicit_bytes` from `.auto_reference_access` in `_request_to_wire` for encoding references to the worker subprocess.
- **Resolution:**
```python
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded

from .auto_reference_access import explicit_bytes
```
- **Semantic Interactions to Flag:**
  `read_frame` must enforce `MAX_STORED_JSON_DEPTH` (64) on framed protocol JSON from worker stdout. `_request_to_wire` enforces that worker IPC carries only explicit bytes.
- **Focused Tests:**
  `tests/unit/test_editor_worker_protocol.py`, `tests/unit/test_auto_reference_access.py`, `tests/unit/test_json_depth.py`.

---

### File 7: [`src/image_correction/flux2_private_http.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__flux2_private_http.py.markers.py)

#### Hunk 1 (Lines 48–53 in markers): Careful
- **What each side changed & why:**
  - `ours`: imported `MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded` from [`image_correction.json_depth`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/json_depth.py) for bounded parsing of reference cap responses, capability mismatch responses, and stored provenance records.
  - `theirs`: imported `explicit_bytes` from `.auto_reference_access` to serialize reference images in `_exercise_reference_request`.
- **Resolution:**
```python
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    loads_bounded,
    validate_json_bounded,
)

from .auto_reference_access import explicit_bytes
```
- **Semantic Interactions to Flag:**
  `IMPLEMENTATION_FILES` in this file computes the static code closure hash for served HTTP qualifications. Both the depth-policy modules and the r3-a3 auto-reference modules (`admitted_threads.py`, `auto_reference_access.py`, etc.) must remain enumerated in `IMPLEMENTATION_FILES` so qualification hashes match.
- **Focused Tests:**
  `tests/unit/test_flux2_private_http.py`, `tests/unit/test_evidence_hash_scopes.py`, `tests/unit/test_json_depth.py`.

---

### File 8: [`src/image_correction/openai_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__openai_embeddings.py.markers.py)

#### Hunk 1 (Lines 20–30 in markers): Careful
- **What each side changed & why:**
  - `ours`: imported `EMBEDDING_IDENTITY_*` constants and `EmbeddingRunIdentity` from [`image_correction.embedding_families`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/embedding_families.py), plus `MAX_REQUEST_JSON_DEPTH, loads_bounded` for DV2 identity negotiation and depth limits.
  - `theirs`: imported `OwnedOperation, submit_ephemeral_cpu_work` from [`image_correction.admitted_threads`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/admitted_threads.py).
- **Resolution:**
```python
from image_correction.admitted_threads import OwnedOperation, submit_ephemeral_cpu_work
from image_correction.embedding_families import (
    EMBEDDING_IDENTITY_REQUEST_HEADER,
    EMBEDDING_IDENTITY_RESPONSE_HEADER,
    EMBEDDING_IDENTITY_SCHEMA,
    EmbeddingRunIdentity,
)
from image_correction.json_depth import MAX_REQUEST_JSON_DEPTH, loads_bounded
```

#### Hunk 2 (Lines 718–722 in markers): **Risky**
- **What each side changed & why:**
  - `ours`: returned `await asyncio.shield(response_future), acknowledged`. `_embed` in the integration branch returns a 2-tuple `(EmbeddingBatchResult, str | None)`, where `acknowledged` is the DV2 identity acknowledgement header. `asyncio.shield` ensures that task cancellation does not cancel `response_future` before it can be registered with `_detach_operation(response_future, cancel=False)`.
  - `theirs`: returned `await response_future` (scalar return from pre-DV2).
- **Resolution:** `ours` MUST WIN:
```python
            try:
                return await asyncio.shield(response_future), acknowledged
            except asyncio.CancelledError:
                release_here = False
                self._detach_operation(response_future, cancel=False)
                raise
```
- **Semantic Interactions to Flag:**
  If `theirs` (`return await response_future`) was taken:
  1. Callers of `_embed` (`embed` at line 626: `result, _acknowledged = await self._embed(...)` and `probe_roles` at line 768: `observations = [(kind, *await self._embed(texts, input_kind=kind)) ...]`) would raise `ValueError: not enough values to unpack (expected 2, got 1)`.
  2. Awaiting unshielded `response_future` would cancel the future upon outer cancellation, interfering with `_detach_operation(response_future, cancel=False)` which drains detached operations during shutdown.
- **Focused Tests:**
  `tests/unit/test_openai_embeddings.py`, `tests/unit/test_knowledge_digest_v2.py`, `tests/unit/test_embedding_service.py`.

---

### File 9: [`src/image_correction/openai_images_correction_route.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__openai_images_correction_route.py.markers.py)

#### Hunk 1 (Lines 585–603 in markers): Careful
- **What each side changed & why:**
  - `ours`: updated `binding.work` with `deadline_monotonic=context.deadline_monotonic` so candidate generation uses the full candidate deadline budget rather than support assembly's sub-budget.
  - `theirs`: wrapped execution in `finalize_auto_reference_result` to perform post-candidate visual verification, inline judge execution, and identity binding.
- **Resolution:** Apply the candidate deadline update to `binding.work`, execute `binding.runner(work)`, and pass the result to `finalize_auto_reference_result`:
```python
            # Assembly owns the support budget; subsequent stages own the candidate budget.
            work = binding.work.model_copy(
                update={"deadline_monotonic": context.deadline_monotonic}
            )
            return finalize_auto_reference_result(
                binding.runner(work),
                auto_references,
                registry=self._registry,
                authorization=authorization,
                resolved=self._resolved,
                support=support,
                judge=None if auto_references is None else visual.complete_inline,
                owner_run_id=f"{context.job_id}.auto-reference-identity",
                deadline_monotonic=context.deadline_monotonic,
            )
```
- **Semantic Interactions to Flag:**
  Ensures candidate generation is evaluated under the candidate deadline, and the visual verification inline judge checks the candidate against automatic reference criteria before final job completion.
- **Focused Tests:**
  `tests/unit/test_openai_images_correction_route.py`, `tests/unit/test_auto_reference_execution.py`, `tests/unit/test_auto_reference_audit.py`.

---

### File 10: [`src/image_correction/requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__requirement_runtime.py.markers.py)

#### Hunk 1 (Lines 9–27 in conflict diff): Trivial
- **Resolution:**
```python
from image_correction.auto_reference_audit import qwen_inline_judge
from image_correction.auto_reference_client import (
    AutoReferenceKnowledgeClient,
    knowledge_bearer_authorization,
)
from image_correction.auto_reference_stage import AutoReferenceStage
from image_correction.auto_reference_synthesis import qwen_placement_transport
from image_correction.config import (
    PlacementPlanningSettings,
    PlacementSemanticGuardSettings,
    RequirementPlannerSettings,
    ResolvedRuntimeSettings,
    project_service_secret_loader,
)
```

#### Hunk 2 (Lines 35–44 in conflict diff): Trivial
- **Resolution:**
```python
from image_correction.observation_audit import (
    EMPTY_SEMANTIC_VETOES,
    PlacementLimits,
    SemanticVetoTable,
)
from image_correction.outbound_tls import resolve_ca_bundle
```

#### Hunk 3 (Lines 335–406 in markers): Careful
- **What each side changed & why:**
  - `ours`: added `semantic_vetoes_from_settings(guard: PlacementSemanticGuardSettings | None) -> SemanticVetoTable`.
  - `theirs`: added `auto_reference_stage_from_settings(...) -> AutoReferenceStage | None`.
- **Resolution:** Include both function declarations:
```python
def semantic_vetoes_from_settings(
    guard: PlacementSemanticGuardSettings | None,
) -> SemanticVetoTable:
    """Map the validated veto table; an absent guard adds no veto (it can only add)."""

    if guard is None:
        return EMPTY_SEMANTIC_VETOES
    return SemanticVetoTable(
        hypernyms=tuple((item.term, item.covers) for item in guard.veto_hypernyms),
        synonyms=guard.veto_synonyms,
    )


def auto_reference_stage_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    planner_settings: RequirementPlannerSettings,
    client_context: ClientContextFactory,
    client_factory: Callable[[], AutoReferenceKnowledgeClient] | None = None,
) -> AutoReferenceStage | None:
    """Compose the R3-A3 stage when ``correction.references.mode`` is ``auto``.

    Construction is inert: the knowledge key and CA bundle are read only inside
    one retrieval, and the audit judge leases the same Qwen client factory as the
    auditor (Qwen first; there is no other judge). Absent-object ADD synthesis
    (decision 162b) reuses the configured placement planning limits, prompt
    renderer and Qwen client; with it off, no placement path is composed.
    """

    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    if references is None or references.mode != "auto":
        return None
    knowledge = references.knowledge
    if knowledge is None:
        raise ValueError("references mode auto requires the knowledge client block")
    placement_limits = (
        placement_limits_from_settings(
            resolved.settings.placement_planning,
            resolved.settings.placement_semantic_guard,
        )
        if references.synthesize_absent_add
        else None
    )
    if references.synthesize_absent_add and placement_limits is None:
        raise ValueError("absent-object ADD synthesis requires enabled placement planning")

    def configured_client() -> AutoReferenceKnowledgeClient:
        secret = project_service_secret_loader(resolved).load(knowledge.api_key_file)
        return AutoReferenceKnowledgeClient(
            knowledge,
            authorization=knowledge_bearer_authorization(secret),
            ca_bundle=resolve_ca_bundle(
                resolved.project_paths,
                knowledge.tls_ca_bundle_file,
                forbidden_secret_root=resolved.service_credential_root,
            ),
        )

    return AutoReferenceStage(
        settings=references,
        planner_settings=planner_settings,
        client_factory=client_factory or configured_client,
        judge=qwen_inline_judge(client_context, stage="audit"),
        project_root=resolved.project_paths.root,
        max_source_bytes=resolved.settings.require_vision().max_image_bytes,
        placement_limits=placement_limits,
        placement_transport=(
            None
            if placement_limits is None
            else qwen_placement_transport(
                client_context, VlmPromptRenderer(resolved.project_paths.root)
            )
        ),
    )
```
- **Semantic Interactions to Flag:**
  *Signature Drift & Semantic Guard Propagation:* `placement_limits_from_settings` accepts an optional second argument `semantic_guard: PlacementSemanticGuardSettings | None = None`. In `auto_reference_stage_from_settings`, passing `resolved.settings.placement_semantic_guard` ensures absent-object ADD synthesis respects the configured semantic veto table (hypernyms and synonyms).
- **Focused Tests:**
  `tests/unit/test_requirement_runtime.py`, `tests/unit/test_auto_reference_stage.py`, `tests/unit/test_observation_audit.py`.

---

### File 11: [`src/image_correction/reviewed_authorizations.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__reviewed_authorizations.py.markers.py)

#### Hunk 1 (Lines 1581–1590 in markers): Careful
- **What each side changed & why:**
  - `ours`: populated `result["ledger"] = bundle.ledger` and `result["audit_plan"] = plan` for N055 relation negative-scope gate.
  - `theirs`: populated `result["auto_references"] = bundle.auto_references` for R3-A3 auto-reference validation.
- **Resolution:**
```python
            result["qwen_live_receipt"] = bundle.qwen_live_receipt
            # The admitted ledger, for the relation negative-scope gate (N055 gate 2).
            result["ledger"] = bundle.ledger
            result["audit_plan"] = plan
            # R3-A3: durable bytes are untrusted. The bundle model validator above
            # already rebound any automatic evidence to this ledger's ENTITY ids and
            # the reviewed edits (correction_gate._validate_auto_reference_binding).
            result["auto_references"] = bundle.auto_references
            return result
```

#### Hunk 2 (Lines 1910–1921 in markers): Careful
- **What each side changed & why:**
  - `ours`: inspected `relation = _has_relation_envelopes(authorization)`, popped `relation_envelopes` if absent, and set `schema_version` to `"reviewed-execution-authorization-v3"` if `relation` else `"reviewed-execution-authorization-v2"`.
  - `theirs`: popped `auto_references` and `auto_reference_use` from `support` so transient route overlay data is never stored in durable authorization bytes.
- **Resolution:** Keep both logic blocks:
```python
    relation = _has_relation_envelopes(authorization)
    evidence = support.get("evidence")
    if isinstance(evidence, dict) and not relation:
        # Without relation approvals the payload stays byte-identical to v2.
        evidence.pop("relation_envelopes", None)
    # R3-A3: the route-attempt field is never stored, so authorization bytes are
    # unchanged by it.
    support.pop("auto_references", None)
    support.pop("auto_reference_use", None)
    payload = {
        "schema_version": (
            "reviewed-execution-authorization-v3"
            if relation
            else "reviewed-execution-authorization-v2"
        ),
        "upgraded_from_version": authorization.upgraded_from_version,
        "authorization_id": authorization.authorization_id,
        "actor_id": authorization.actor_id,
```
- **Semantic Interactions to Flag:**
  If `relation = _has_relation_envelopes(authorization)` was dropped, the schema version expression on line 1925 raises `NameError`. If the `support.pop` calls for auto-references were dropped, route overlay state would leak into persistent authorization storage.
- **Focused Tests:**
  `tests/unit/test_reviewed_authorizations.py`, `tests/unit/test_auto_reference_evidence.py`, `tests/unit/test_support_preview.py`.

---

### File 12: [`src/image_correction/support_assembly.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/files/src__image_correction__support_assembly.py.markers.py)

#### Hunk 1 (Lines 17–21 in markers): Trivial / Careful
- **Resolution:**
```python
from pydantic import InstanceOf

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded
```

#### Hunk 2 (Lines 33–39 in markers): Trivial / Careful
- **Resolution:**
```python
from .auto_reference_access import AutomaticReferenceEvidence
from .auto_reference_evidence import AutoReferenceOverlay
from .config import RELATION_ENVELOPE_FRACTION_CEILING, SupportPreviewSettings
```

#### Hunk 3 (Lines 1820–1856 in markers): Careful
- **What each side changed & why:**
  - `ours`: added `relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = ()` to `_pipeline_input`.
  - `theirs`: stored `work = CorrectionPipelineInput(...)`, populated `auto_reference_assignments`, and set `work._auto_reference_use = request.auto_reference_use`.
- **Resolution:** Both behaviours are already unified in `markers.py` (lines 1820–1856):
```python
def _pipeline_input(
    request: SupportAssemblyRequest,
    strategy: PreservationStrategy,
    requirements: tuple[FrozenRequirement, ...],
    preservation: tuple[FrozenPreservationGoal, ...],
    status: SupportStatus,
    reason: str | None,
    edit_request: EditRequest | None,
    *,
    diagnostic_support_mask_png: bytes | None = None,
    support_envelopes: tuple[EnvelopeSupportEvidence, ...] = (),
    relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = (),
) -> CorrectionPipelineInput:
    work = CorrectionPipelineInput(
        job_id=request.job_id,
        reviewed_plan=request.reviewed_plan,
        config_sha256=request.reviewed_plan.provenance.config_sha256,
        support_status=status,
        support_reason_code=reason,
        edit_request=edit_request,
        diagnostic_support_mask_png=diagnostic_support_mask_png,
        support_envelopes=support_envelopes,
        relation_envelopes=relation_envelopes,
        support_preview_sha256=(
            request.evidence.preview_sha256 if request.evidence is not None else None
        ),
        requirements=requirements,
        preservation_goals=preservation,
        requested_preservation_mode=request.policy.preservation_mode,
        preservation_strategy=strategy.name,
        deadline_monotonic=request.deadline_monotonic,
        auto_reference_assignments=(
            () if request.auto_references is None else request.auto_references.assignments
        ),
    )
    work._auto_reference_use = request.auto_reference_use
    return work
```
- **Semantic Interactions to Flag:**
  `SupportAssemblyEvidence.reference_images` uses `InstanceOf[AutomaticReferenceEvidence]` to allow type checking of transparent carriers. `validate_json_bounded` enforces depth bounds in `_owned_approval`.
- **Focused Tests:**
  `tests/unit/test_support_assembly.py`, `tests/unit/test_auto_reference_access.py`, `tests/unit/test_support_preview.py`, `tests/unit/test_json_depth.py`.

---

## 3. Post-Merge Checks and Verification Matrix

Following the merge, the following checks and test suites must be executed:

1. **Static Analysis & Formatting:**
   - `ruff check src tests scripts` (must pass with 0 errors)
   - `ruff format --check src tests scripts` (clean tree format)
   - `flake8 src tests` (clean lint)
   - `mypy --platform win32` and `mypy --platform linux` across all configured source targets.

2. **Depth Policy Inventory Audit:**
   - `pytest tests/unit/test_json_depth.py::test_closed_capability_inventory`
   - `pytest tests/unit/test_json_inventory_indirection.py`
   - *Audit Check:* Ensure `_auto_reference_purge_reasons` in [`src/image_correction/correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/correction_jobs.py) uses `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)` so no unbounded `json.loads` row is newly reported.

3. **Focused Test Modules:**
   - Auto-reference authority & access:
     - `tests/unit/test_auto_reference_access.py`
     - `tests/unit/test_auto_reference_artifacts.py`
     - `tests/unit/test_auto_reference_audit.py`
     - `tests/unit/test_auto_reference_client.py`
     - `tests/unit/test_auto_reference_evidence.py`
     - `tests/unit/test_auto_reference_execution.py`
     - `tests/unit/test_auto_reference_keywords.py`
     - `tests/unit/test_auto_reference_negation.py`
     - `tests/unit/test_auto_reference_safety.py`
     - `tests/unit/test_auto_reference_stage.py`
     - `tests/unit/test_auto_reference_synthesis.py`
   - Knowledge & DV2 digest integration:
     - `tests/unit/test_knowledge_auto_bundles.py`
     - `tests/unit/test_knowledge_auto_bundle_service.py`
     - `tests/unit/test_knowledge_digest_v2.py`
     - `tests/unit/test_openai_embeddings.py`
     - `tests/unit/test_embedding_server.py`
     - `tests/unit/test_r3_integration_union.py`
   - Placement & relation envelopes:
     - `tests/unit/test_missing_object_placement.py`
     - `tests/unit/test_support_preview.py`
     - `tests/unit/test_support_assembly.py`
   - Correction jobs & routes:
     - `tests/unit/test_correction_jobs.py`
     - `tests/unit/test_correction_jobs_api.py`
     - `tests/unit/test_correction_pipeline.py`
     - `tests/unit/test_openai_images_correction_route.py`
     - `tests/unit/test_flux2_private_http.py`
     - `tests/unit/test_editor_client.py`
     - `tests/unit/test_editor_service.py`
     - `tests/unit/test_editor_worker_protocol.py`

4. **Targeted Mutation Testing (3–5 mutants):**
   - Mutant 1: Remove `await asyncio.shield` in `openai_embeddings.py::_embed` -> verify cancellation test fails.
   - Mutant 2: Replace `loads_bounded` in `_submitted_inputs_complete` or `read_frame` with unbounded `json.loads` -> verify depth inventory test fails.
   - Mutant 3: Remove `finalize_auto_reference_result` wrapper in `openai_images_correction_route.py` -> verify auto-reference visual verification test fails.
   - Mutant 4: Remove `relation` check in `reviewed_authorizations.py::_encode_authorization` -> verify schema version v3 test fails.

---

## Current status
**REVIEWING / ANALYSIS COMPLETE**. The trial merge conflict analysis across all 12 source files has been fully mapped, rated, and verified against the R3 integration baseline and the R3-A3 security/authority specifications. All textual and semantic interactions—including the critical return tuple discrepancy in `openai_embeddings.py`, the un-inventoried JSON parse site in `correction_jobs.py`, and the model copy deadline propagation in `openai_images_correction_route.py`—have precise resolutions documented.

## What was already done
- Analyzed conflict diffs and conflict markers for all 12 files: `correction_jobs.py`, `correction_jobs_api.py`, `correction_pipeline.py`, `editor_client.py`, `editor_service.py`, `editor_worker_protocol.py`, `flux2_private_http.py`, `openai_embeddings.py`, `openai_images_correction_route.py`, `requirement_runtime.py`, `reviewed_authorizations.py`, and `support_assembly.py`.
- Verified change provenance against `a3-log.txt`, `integration-log.txt`, and [`R3_INTEGRATION_TASK.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/R3_INTEGRATION_TASK.md).
- Formulated exact resolutions and rated every hunk as trivial, careful, or risky.
- Flagged hidden semantic interactions: DV2 return tuple mismatch, depth policy inventory compliance for stored artifacts, `AUTHORITY_LOCK` invariants, `release_to_transport` carrier gates, and candidate deadline propagation.
- Compiled the focused post-merge test suite and mutation verification targets.

## What the next agent must do
1. Apply the exact code resolutions documented in Section 2 to the 12 source files.
2. In [`src/image_correction/correction_jobs.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/correction_jobs.py), update `_auto_reference_purge_reasons` to use `loads_bounded` with `MAX_STORED_JSON_DEPTH` to ensure compliance with the R3-D depth policy.
3. Verify that `IMPLEMENTATION_FILES` in [`src/image_correction/flux2_private_http.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/a3-merge-map-g/src/image_correction/flux2_private_http.py) correctly includes all new R3-A3 modules.
4. Run static validation: `ruff check`, `ruff format --check`, `flake8`, and `mypy` (win32 and linux).
5. Run the depth inventory tests (`test_json_depth.py` and `test_json_inventory_indirection.py`) to confirm zero new unbounded rows.
6. Execute the focused test selection and run targeted copied-source mutants.
7. Stage the resolved files and coordinate the merge commit with the PM.

## What must not be repeated
- Do not blindly accept textual conflict resolutions that choose `theirs` on `openai_embeddings.py`, as that will drop the DV2 `acknowledged` header return and crash callers.
- Do not leave raw `json.loads` calls in stored-artifact reading paths (such as `_auto_reference_purge_reasons`), which violates R3-D depth policy.
- Do not omit the `relation = _has_relation_envelopes(authorization)` binding in `reviewed_authorizations.py`, which would cause a runtime `NameError`.
- Do not run a broad, unfocused full-suite test run or modify canonical `.venv` dependencies.
- Do not perform live network, model, or provider calls during unit verification.
