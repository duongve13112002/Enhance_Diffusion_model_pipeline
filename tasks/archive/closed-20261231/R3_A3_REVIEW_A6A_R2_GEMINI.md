> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 Attempt 6a Fix Independent Review (Round 2)

Reviewed delta `f098781..017bb24` on branch `r3-a3-20261007` as the assigned Gemini 3.8 Flash high delta reviewer for round 2 (final review round of the attempt-6a chain). This review independently inspects the fix implemented by GPT-6 Astra against the PM triage, the Attempt 6a fix brief, and the three blocking P1 findings plus non-blocking observations reproduced by the Sol reviewer in round 1 ([`tasks/R3_A3_REVIEW_A6A_SOL.md`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tasks__R3_A3_REVIEW_A6A_SOL.md)).

Only files inside the workspace were inspected (`TASK_AND_REPORT.md`, `diff.patch`, `files/tasks__R3_A3_REVIEW_A6A_SOL.md`, `files/tasks__R3_A3_A6A_EVIDENCE.json`, and the post-change files under `files/`); no external paths were read, and zero shell commands were executed.

---

## 1. Status of Prior Findings (F1, F2, F3, N1, N2)

### F1: Execution-Context Propagation Across the CPU Worker Seam
- **Status:** **FIXED**
- **Exact Code Lines:**
  - [`src/image_correction/openai_transport_safety.py:10`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_transport_safety.py#L10): `from contextvars import copy_context`
  - [`src/image_correction/openai_transport_safety.py:53`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_transport_safety.py#L53): `concurrent = executor.submit(copy_context().run, function, *args, **kwargs)`
  - [`src/image_correction/auto_reference_access.py:91-95`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L91-L95): `materialization_scope` exit sets `scope.active = False` under `with scope.lock:` and clears `value._data = b""`
  - [`src/image_correction/auto_reference_access.py:58-70`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L58-L70): `_check_scope(scope)` verifies `not scope.active` and raises [`AutoReferenceRevokedError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L59)
- **Full Code Path:**
  1. Production route dispatch enters [`PreparedAutoReferences.use.dispatch(consumer)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_references.py#L330-L341), establishing active ContextVar `_SCOPE`.
  2. The consumer calls [`AsyncOpenAIImagesEditorAdapter.edit(...)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L945-L950), which schedules request preparation via [`submit_ephemeral_cpu_work(self._prepare_request, request, instruction)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L965-L969).
  3. `submit_ephemeral_cpu_work` invokes `executor.submit(copy_context().run, function, *args, **kwargs)`, propagating the admitted `_SCOPE` ContextVar into the worker thread.
  4. In the worker, [`self._prepare_request`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1210-L1240) evaluates [`_multipart_file`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1787-L1805) and [`materialize(image)`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L265-L294). `_scope()` successfully resolves the live dispatch scope.
  5. If the future is cancelled, or when dispatch exits, `materialization_scope` marks `scope.active = False`. Any late call to `.data` inside the worker executes `_check_scope`, detects `not scope.active`, and raises `AutoReferenceRevokedError`.
- **Sibling Sweep:**
  - Evaluated `ThreadPoolExecutor` and async task boundaries:
    - Async Images Edit response parsing ([`openai_images_editor.py:1026-1031`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1026-L1031)) shares `submit_ephemeral_cpu_work` and inherits the copied context.
    - Sync Images Edit runs inline on the admitting caller thread.
    - Route `asyncio.create_task` and `asyncio.to_thread` natively inherit ContextVar context in Python 3.12.
    - Route-level and service-scheduler threads do not receive unadmitted automatic locators.
  - Regression verified by [`test_real_images_adapter_transports_automatic_input`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L85-L133) and [`test_worker_context_and_late_read_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L135-L177) across both `ephemeral` and `to_thread` seams, with and without cancellation.

---

### F2: Materialized Carrier Lifetime, Transitive Redaction, and Transport-Only Byte Scoping
- **Status:** **FIXED**
- **Exact Code Lines:**
  - [`src/image_correction/auto_reference_access.py:98-135`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L98-L135): Definition of [`ReferenceWireValue`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L98) with redacted `__repr__`, serialisation refusal, and scoped `_resolve()`
  - [`src/image_correction/auto_reference_access.py:137-182`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L137-L182): Definition of [`transport_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L137) context manager unwrapping wire values and clearing all owned containers in `finally:`
  - [`src/image_correction/openai_images_editor.py:161-171`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L161-L171): [`_PreparedEdit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L161) carries `ReferenceWireValue`, redacts `__repr__`
  - [`src/image_correction/openai_images_editor.py:1068-1076`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1068-L1076) & [`:1474-1492`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1474-L1492): `_invoke_transport` and sync `edit` unwrap via `transport_payload`
  - [`src/image_correction/openai_images_editor.py:1787-1805`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1787-L1805): `_multipart_file` stores `ReferenceWireValue(materialize(image), "bytes")`
  - [`src/image_correction/visual_verifier.py:233-293`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__visual_verifier.py#L233-L293) & [`:717-726`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__visual_verifier.py#L717-L726): [`VisualImageAttachment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__visual_verifier.py#L233) has `init=False`, `content: bytes | MaterializedReferenceImage`, redacted `__repr__`, and `_attachment` passes `materialize(image)`
  - [`src/image_correction/visual_composition.py:304`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__visual_composition.py#L304): `QwenVisualVerifierTransport` passes `data=image.content` without unwrapping
  - [`src/image_correction/qwen_client.py:344-408`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L344-L408), [`:569-577`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L569-L577), [`:591-599`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L591-L599), [`:995-1021`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L995-L1021): [`InlineImageAttachment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L344) carries `content: bytes | MaterializedReferenceImage`, `_build_inline_messages` produces `ReferenceWireValue(..., "url")`, and `create_completion` unwraps under `transport_payload`
  - [`src/image_correction/auto_references.py:209-223`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_references.py#L209-L223) & [`:351-359`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_references.py#L351-L359): [`DeferredIdentityItem.materialize()`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_references.py#L351) passes `materialize(self.image)` to `inline_reference`
  - [`src/image_correction/gemini_editor.py:203-204`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__gemini_editor.py#L203-L204), [`:343-345`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__gemini_editor.py#L343-L345), [`:356-372`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__gemini_editor.py#L356-L372), [`:511-517`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__gemini_editor.py#L511-L517), [`:540-556`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__gemini_editor.py#L540-L556): `_image_block` builds `ReferenceWireValue(..., "base64")`, edit unwraps via `transport_payload`, and `_unsafe_reference_logging` refuses automatic references under `GOOGLE_GENAI_DEBUG`
- **Full Code Path:**
  1. Preparation structures ([`_PreparedEdit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L161), [`VisualImageAttachment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__visual_verifier.py#L233), [`InlineImageAttachment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L344), and Gemini input blocks) store either [`MaterializedReferenceImage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L79) or [`ReferenceWireValue`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L98).
  2. None of these intermediate carriers expose raw bytes or base64 strings in `repr`, DEBUG logs, or Pydantic `ValidationError.errors()` / `.json()`.
  3. Raw wire representations (`bytes`, base64 string, or data-URL) are generated dynamically only within `with transport_payload(plan) as wire:`.
  4. Upon exit from `transport_payload` (whether on success, transport exception, or cancellation), all newly minted owned containers holding raw values are cleared via `container.clear()`.
  5. When dispatch exits, [`materialization_scope`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L161-L175) iterates through all recorded `scope.inputs` and overwrites `_data` with `b""`.
- **Sibling Sweep:**
  - Swept all five downstream consumers:
    1. Async and sync OpenAI Images Edit adapters (`images`).
    2. Visual verifier attachment and transport (`visual`).
    3. Identity judgement item and attachment (`identity`).
    4. Async and sync Qwen VLM completions (`qwen`).
    5. Gemini interactions create call (`gemini`).
  - Transitive redaction verified by [`test_preparation_and_validation_inputs_do_not_retain_plain_bytes`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L179-L235) across all five consumers; wire clearing verified by [`test_qwen_transport_is_the_only_plain_encoding_lifetime`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L328-L410) and [`test_gemini_encoding_exists_only_during_real_invocation`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L412-L454); cache clearing on scope exit verified by [`test_scope_exit_discards_cached_materializations`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L456-L462).

---

### F3: Scope, Lease, and Deadline Recheck Immediately Preceding Byte Return
- **Status:** **FIXED**
- **Exact Code Lines:**
  - [`src/image_correction/auto_reference_access.py:48-56`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L48-L56):
    ```python
    @property
    def data(self) -> bytes:
        scope = _scope()
        self._check_scope(scope)
        scope.use.require_current()
        # Durable resolution can cross the shorter lease deadline or scope exit.
        # Nothing that can block belongs between this check and the byte return.
        with self._owner.lock:
            self._check_scope(_scope())
            result: bytes = self._data
            return result
    ```
  - [`src/image_correction/auto_reference_access.py:58-70`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L58-L70): `_check_scope` verifies `scope is self._owner`, `scope.active`, `scope.lease in store._auto_reference_leases`, and `now < scope.lease.deadline`.
- **Full Code Path:**
  1. Caller accesses `.data` on [`MaterializedReferenceImage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L79) (or on [`AutomaticReferenceImage`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L61) which delegates to `materialize(self).data`).
  2. Initial pre-check verifies live scope and current lease deadline.
  3. `scope.use.require_current()` executes fresh durable resolution against the registry and store.
  4. Time or state can advance during resolution (e.g. crossing lease deadline, lease revoked from store, or scope exited).
  5. Under `with self._owner.lock:`, `self._check_scope(_scope())` executes immediately before reading `_data`.
  6. If deadline expired (`now >= scope.lease.deadline`) or lease/scope was revoked, `_check_scope` raises `AutoReferenceRevokedError`.
  7. Nothing blocking intervenes between the recheck and `return result`.
- **Sibling Sweep:**
  - Swept both initial read (`AutomaticReferenceImage.data` -> `materialize(image).data`) and cached read (`MaterializedReferenceImage.data`).
  - Swept wire resolution (`ReferenceWireValue._resolve()`), which funnels through `self._image.data`.
  - Regression verified by [`test_fresh_resolution_cannot_return_bytes_after_admission_ends`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L237-L284) across 6 combinations (`first in [False, True]` and `change in ["deadline", "scope", "lease"]`), recording observations to an external list outside dispatch to ensure exit refusal does not mask a late return. Assertion-killed mutant M4.

---

### N1: Maintenance Integrity Reads Inventory Classification
- **Status:** **FIXED**
- **Exact Code Lines:**
  - [`tests/unit/test_auto_reference_reader_inventory.py:18-21`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_reader_inventory.py#L18-L21):
    ```python
    ("correction_jobs.py", "_read_artifact_record", "_read_stable_artifact"): 1,
    # Integrity reads compare content/digest and export metadata/counts only.
    ("correction_jobs.py", "add_artifact", "_read_stable_artifact"): 2,
    ("correction_jobs.py", "_purge_auto_reference_images_locked", "_read_stable_artifact"): 1,
    ```
  - [`tests/unit/test_auto_reference_consumer_lifetime.py:286-310`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L286-L310): [`test_maintenance_reads_are_classified_and_export_metadata_only`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L286)
- **Full Code Path:**
  - `add_artifact` and `_purge_auto_reference_images_locked` use `_read_stable_artifact` solely for deduplication and payload validation.
  - Returns from these maintenance routines export boolean flags, creation tuples, or purge counts (`removed >= 2`), never raw image payloads.
  - The AST inventory explicitly classifies these sites as a non-exporting maintenance exception, preserving all integrity checks.
- **Sibling Sweep:** Verified across duplicate artifact additions, newly published artifacts, and locked rights purge.

---

### N2: Property Observability and Diagnostic Context
- **Status:** **FIXED**
- **Exact Code Lines:**
  - [`tests/unit/test_auto_reference_use_guard.py:267-271`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_use_guard.py#L267-L271):
    ```python
    assert recorder.revoked, (
        f"pipeline={result.status.value}/{result.terminal_stage.value} "
        f"reasons={result.reason_codes}; entered={recorder.entered}; "
        f"during={recorder.during}; after={recorder.after}; final={type(final).__name__}"
    )
    ```
  - [`tests/unit/test_auto_reference_consumer_lifetime.py:312-326`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L312-L326): [`test_interleaving_diagnostic_names_early_result`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L312)
- **Full Code Path:**
  - If a state interleaving terminates before reaching the intended revoke boundary (e.g. early preflight or plan failure), the assertion failure now details `pipeline status/stage`, `reason_codes`, `entered stages`, and `recorder state`.
  - The Sol review's unreproduced exploratory `FlakyFailure` remains preserved as historical evidence without false attribution.

---

## 2. Regression Check Across Changed Lines

| Area | Invariant / Contract | Review Verification | Status |
|---|---|---|---|
| **T3 Precedence** | `BaseException`, cancellation, `KeyboardInterrupt`, `SystemExit` preserve type and precedence | Inspected [`openai_transport_safety.py:54-56`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_transport_safety.py#L54-L56), [`openai_images_editor.py:972-975`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L972-L975), [`:1021-1022`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1021-L1022), [`:1034-1037`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1034-L1037), [`qwen_client.py:599-600`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__qwen_client.py#L599-L600), and [`auto_reference_access.py:86-97`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L86-L97). `BaseException` triggers cleanup and re-raises without swallowing. | **PASS (No regression)** |
| **T5 Types** | Consistent exception types for authority / admission errors | `_check_scope` raises exact [`AutoReferenceRevokedError`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L59); `ReferenceWireValue` raises `AttributeError`, `TypeError`, and `ValueError` per Python protocols. | **PASS (No regression)** |
| **Off-mode Pins** | 12 byte pins across 11 test modules remain byte-for-byte identical | Verified that all modifications in `_multipart_file`, `_image_block`, `_build_inline_messages`, and `_attachment` guard automatic logic behind `isinstance(image, AutomaticReferenceImage)`. Explicit `ImagePayload` inputs follow their unchanged code paths. | **PASS (No regression)** |
| **Off Profiles** | Ten profiles retain `correction.references.mode: "off"` | No configuration files (`configs/*.yaml`) were modified in delta `f098781..017bb24`. Hashes match evidence ledger. | **PASS (No regression)** |
| **6b Frozen Interfaces** | Rights outcomes, pending obligations, publication sequence, reconciliation | Delta strictly touches access, transport, and consumer wrapping. Zero changes to `reviewed_authorizations.py`, database schema, or publication sequences. | **PASS (No regression)** |

---

## 3. Findings and Observations

No P0 or P1 findings exist in the changed or reachable unchanged code. Two non-blocking P3 observations are noted below:

### R3-A6A-GEMINI-N1 — P3 — Defensive List Conversion in `_invoke_transport`
- **Locations:** [`src/image_correction/openai_images_editor.py:1071`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L1071)
- **Class:** container mutability / defensive consistency.
- **Steps:** In `_invoke_transport`, `kwargs["images"]` is converted to a mutable `list` if any element contains a `ReferenceWireValue`. In `transport_payload`, `owned` records newly instantiated dictionaries and lists.
- **Observed vs Expected:** If a caller passed a tuple directly without converting to `list`, `transport_payload.resolve` would return a tuple, which cannot be cleared in-place via `.clear()`. The explicit `list(kwargs["images"])` conversion prevents this and ensures `owned` list clearing empties the collection.
- **Why it matters:** The clear-on-exit contract relies on container mutability. The existing implementation is correct, but the design requirement should be documented as an invariant on SDK caller kwargs.
- **Minimal Fix:** Non-blocking note; existing conversion is functioning as designed.
- **Evaluation:** Reasoned.

### R3-A6A-GEMINI-N2 — P3 — Reconciling Legacy Visual Registry Scratch Roots
- **Locations:** `.tmp/tests/visual-registry-*` (253 unjournaled directories under worktree)
- **Class:** test scratch reconciliation / cleanup ownership.
- **Steps:** The initial focused test run used an uninstrumented legacy registry helper that generated directories outside the pytest basetemp without an ownership journal.
- **Observed vs Expected:** The implementer correctly left these unjournaled directories untouched under AGENTS.md rule 6 (avoid deleting unverified trees).
- **Why it matters:** These directories consume disk space and must be cleaned up by the PM after branch merge.
- **Minimal Fix:** PM cleans these directories during integration and removes the legacy helper in a future refactor.
- **Evaluation:** Reasoned from evidence records.

---

## 4. Coverage Table

| Target / Boundary | Implementation & Test Evidence | Review Assessment |
|---|---|---|
| **CPU Worker Seam Context** | [`openai_transport_safety.py:53`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_transport_safety.py#L53) uses `copy_context().run`; [`test_worker_context_and_late_read_refusal`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L135-L177) kills mutant M1 | **VERIFIED** |
| **Images Edit Adapter** | [`_PreparedEdit`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__openai_images_editor.py#L161) carries `ReferenceWireValue`; [`test_real_images_adapter_transports_automatic_input`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L85-L133) kills mutant M2 | **VERIFIED** |
| **Visual Verifier Carrier** | [`VisualImageAttachment`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__visual_verifier.py#L233) carries `content: MaterializedReferenceImage`; [`test_preparation_and_validation_inputs_do_not_retain_plain_bytes[visual]`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L180) kills mutant M3 | **VERIFIED** |
| **Deadline Recheck Preceding Return** | [`MaterializedReferenceImage.data`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L48-L56) re-checks `_check_scope` under `lock`; [`test_fresh_resolution_cannot_return_bytes_after_admission_ends`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L237-L284) kills mutant M4 | **VERIFIED** |
| **Wire Container Clear-on-Exit** | [`transport_payload`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_reference_access.py#L137) clears `owned` in `finally:`; [`test_qwen_transport_is_the_only_plain_encoding_lifetime`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L328-L410) kills mutant M5 | **VERIFIED** |
| **Identity Judge Carrier** | [`DeferredIdentityItem.materialize`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/src__image_correction__auto_references.py#L351) passes `materialize(image)`; [`test_preparation_and_validation_inputs_do_not_retain_plain_bytes[identity]`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L180) kills mutant M6 | **VERIFIED** |
| **Materialized Cache Overwrite** | `materialization_scope` overwrites `value._data = b""`; [`test_scope_exit_discards_cached_materializations`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L456-L462) kills mutant M7 | **VERIFIED** |
| **Gemini Ambient Logging Refusal** | `_unsafe_reference_logging` refuses `GOOGLE_GENAI_DEBUG`; [`test_gemini_sdk_body_debug_refuses_automatic_references`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L464-L497) kills mutant M8 | **VERIFIED** |
| **Maintenance Inventory Allowlist** | `add_artifact` & `_purge` classified in [`test_auto_reference_reader_inventory.py:18-21`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_reader_inventory.py#L18-L21); verified by [`test_maintenance_reads_are_classified_and_export_metadata_only`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L286-L310) | **VERIFIED** |
| **Interleaving Assertion Diagnostic** | Enriched failure diagnostic in [`test_auto_reference_use_guard.py:267-271`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_use_guard.py#L267-L271); verified by [`test_interleaving_diagnostic_names_early_result`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-a3-a6a-r2-g/files/tests__unit__test_auto_reference_consumer_lifetime.py#L312-L326) | **VERIFIED** |

---

## Current status
REVIEW COMPLETE / READY FOR ATTEMPT 6b. The attempt 6a fix (delta `f098781..017bb24`) successfully closes F1, F2, F3, N1, and N2 as complete classes without regressions in T3 precedence, T5 types, off-mode byte fidelity, or frozen 6b interfaces.

## What was already done
1. Round 1 Sol findings F1–F3 and notes N1–N2 were systematically reviewed against the code, tests, and delta patch.
2. Context propagation via `copy_context().run` was verified across the CPU worker seam, with cancellation and scope-exit refusal confirmed.
3. Carrier lifetimes across all five consumers (Images Edit, visual verifier, identity, Gemini, Qwen) were verified to remain strictly reference-bound or opaque recipes, unwrapping only inside `transport_payload` and clearing immediately on invocation exit.
4. Final byte return ordering in `MaterializedReferenceImage.data` was confirmed to execute a locked recheck of active lease and deadline immediately preceding byte return.
5. Invariant regressions, off-mode pins, off profiles, and frozen 6b interfaces were audited and confirmed clean.

## What the next agent must do
1. PM deduplicates and finalizes the round-2 review record.
2. Proceed to attempt 6b to implement the frozen durable rights-outcome lifecycle and publication-obligation sequences.
3. Reconcile the unjournaled legacy visual registry scratch directories during PM integration cleanup.

## What must not be repeated
1. Do not resurrect broad AST taint analysis as a primary security gate.
2. Do not re-run full test suites or author mutants without target changes.
3. Do not inspect or display secrets from `.secrets/`.
4. Do not delete unjournaled directories based solely on name prefix without ownership confirmation.
5. Do not treat scoped CPU double validation as live server qualification.

VERDICT: READY
