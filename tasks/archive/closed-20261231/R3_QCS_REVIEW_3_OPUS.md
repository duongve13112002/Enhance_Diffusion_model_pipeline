> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QCS phase 2: final Opus review 3

Reviewed 2026-10-08. Branch `r3-qwen-condition-size-20261007`, HEAD `8ee25ae`, code delta `80eca7b..2bb12ba`. Reviewer: Opus 5.5 (`claude-opus-5-5`), the single final review under decision 168. This is an agent review under user delegation. The reviewer did not write the code, and no tracked file was edited apart from this report. The evidence is Windows CPU source review plus labelled-double probes. No live inference ran.

**Result:** there are two blocking findings. F1 (P1) means the approved `match_output` policy cannot return a result through any production managed route. F2 (P2) means the candidate turns 10 tracked tests in unchanged files red. There is also one non-blocking P3 test-adequacy finding.

Reviews 1 and 2 already proved some things. This review reused that evidence and did not repeat it: the base/HEAD default-byte differential, the 28 attack rows, the Hypothesis `explore` properties, F1/F2 of review 1 and the attempt-2 replays.

## Findings

### F1 (P1): strict sizing models reject their own JSON wire form, so every production `match_output` result is refused after inference

- **Location:** `src/image_correction/qwen_condition_size.py:58,149,174` (`ConfigDict(strict=True)` on `QwenSizingPlan`, `QwenGeometryObservation`, `QwenGeometryTransport`). It is consumed at `editor_worker_protocol.py:227` (`EditorResult.model_validate` after a JSON frame), `editor_client.py:412` and `qwen21_qualification.py:3186` (`_read_model`: `json.loads` followed by python-mode `model_validate`).
- **Bug class and root cause:** a strict model crosses a JSON boundary but is revalidated in python mode. The child serializes with `model_dump(mode="python")` and the frame is `json.dumps`, so tuples become lists. Strict python-mode validation then rejects a list for `tuple[StrictInt, StrictInt]`. The tracked test `test_parent_worker_parser_binds_observations_to_exact_request` passes `result_payload(...)` straight to the parser without framing it, so the tuples survive and the defect is hidden.
- **Reproduction (reproduced; labelled doubles; scratch since deleted):**
  1. Run the canonical `.venv` Python with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH` / `-o pythonpath=<worktree>/src`. The import origin was asserted.
  2. Wire probe: `configured_backend(tmp, "match_output")` and `request("match_output")` (1536x1024) from the tracked QCS helpers. Then `core.edit_batch(...)` → `parse_results(result_payload(...))`. The unframed form passes. The real form, `read_frame(BytesIO(encode_frame(result_payload((result,),1), 40e6)))` → `parse_results(...)`, raises `EditorWorkerProtocolError("editor worker result is invalid")`. Its cause is 7× `tuple_type` on `provenance.qwen_geometry.*`.
  3. End-to-end probe: the real `EditorProcessAdapter._command`, the real `editor_worker._run_generation` body and `adapter._decode_generation_result`. Doubles: fake venv and `__file__`, `FakeTokenizer`, `ObservingPipeline`, fake torch. The worker exits 0 after the ready and result frames. The parent decode then raises the same protocol error.
  4. Siblings: `EditorResult.model_validate(json.loads(<wire result>))` (the editor_client path) raises a `ValidationError`. `qualification._read_model(<A provenance json>, RawCandidateProvenance)` raises `Qwen21QualificationError("Qwen report is invalid")`, caused by `tuple_type`. `model_validate_json` of the same bytes succeeds.
- **Observed:** a valid A request runs full inference in the child. The parent then discards the candidate, returns `runtime_failed` and stops the child. `editor_service.py:1203` always registers `EditorProcessAdapter`, so the managed service, the Images Edit listener (`images_edit_response` is never reached), base qualification (`qwen21_qualification.py:1162`) and A report read-back all fail. The diagnostic operator and the HTTP client extension use `model_validate_json` and pass, so the planned GPU A/B run would succeed while production A stays broken.
- **Expected:** an A result crosses the worker frame and every JSON reader with its plan and observations intact, and binding refusals happen only on real mismatches.
- **Why it matters:** policy A is the purpose of this phase. As it stands, A cannot be qualified on any production route, each failure wastes a full GPU inference, and the tracked tests report it as covered. Default policy is unaffected: the same probe round-trips a default result.
- **Minimal fix:** keep field-level strictness (`StrictInt`, `Literal`, and `StrictBool` for `diagnostic_only`) but allow JSON arrays for the tuple containers. One way is to drop model-level `strict=True` on the three models and on `QwenDiagnosticResult`; another is `Field(strict=False)` on the tuple fields. Add tracked regressions for each:
  - a framed `encode_frame`/`read_frame` → `_decode_generation_result` round trip for A;
  - an editor_client JSON body;
  - `_read_model` of an A base report and an A service report.
- **Sibling sweep:** every `model_validate(` and `model_validate_json(` consumer of these models in `src/` was checked.
  - Affected: worker IPC, editor_client and `_read_model`.
  - Unaffected (JSON mode): the HTTP client `QwenGeometryTransport.model_validate_json`, `QwenDiagnosticResult.model_validate_json`, `_require_geometry_observation`, and `RawCandidateProvenance.model_validate_json` in the report validators.
  - In-process only: `Qwen21HttpReport.model_validate(payload)` at `qwen21_qualification.py:2132`.

### F2 (P2): the candidate turns 10 tracked tests in unchanged files red (the canonical CI suite fails)

- **Bug class and root cause:** a shared contract changed without a sweep of its unchanged test consumers. The author's affected selection omitted these files.
- **Instance a:** `editor_worker.py:187-188` added an import-origin assertion. `tests/unit/test_sprint4_failure_contracts.py::test_worker_generation_success_and_oom_are_framed_and_cleanup_bound` drives `_run_generation` with a fake project root, so it now exits 1 with `editor worker import origin differs from its project source`.
- **Instance b:** `configs/qwen-image-2-1.example.yaml` now declares `condition_size_policy`. `tests/unit/test_editor_safetensors.py:416-418` nulls every `qwen_image` key outside a three-name allowlist, so `LocalEditorSettings` rejects `None`. Nine Qwen nodes fail:
  - `test_local_configuration_nondefault_selection` ×2
  - `test_service_worker_wire_and_backend_loader` ×2
  - `test_route_factories_admit_a_layout_only_through_its_route_evidence` ×4
  - `test_qwen_community_convention_is_not_advertised`
- **Reproduction (reproduced):** canonical Python, `-o pythonpath=<worktree>/src`, `-n 0` or `-n 2`.
  - HEAD: sprint4 node **1 failed**; `test_editor_safetensors.py -k "qwen_image_2_1 or community"` **9 failed, 28 passed**.
  - Base: the same nodes against a `git archive 80eca7b src tests configs` tree with the import origin at the base `src`: sprint4 **1 passed**; safetensors selection **37 passed**.
- **Expected:** the canonical suite stays green and keeps its worker success/OOM framing and safetensors Qwen coverage.
- **Why it matters:** the R3 batch push would fail Ubuntu and Windows CI, and policy is to fix or revert on main before any other push. Two existing guards (worker framing and safetensors route admission) would also lose their coverage.
- **Minimal fix (test-side; keep both production changes):**
  - In the sprint4 test, monkeypatch `worker_module.__file__` to `<project_tmp>/src/image_correction/editor_worker.py`, as this review's probe did.
  - Add `condition_size_policy` to the `_local_settings` allowlist.
- **Sibling sweep:**
  - `test_editor_worker.py`: both of its `_run_generation` nodes fail before the origin check, so they are unaffected.
  - No other tracked test nulls or iterates `qwen_image` keys (grep).
  - These ran with no regression: `test_openai_images_production_and_geometry`, `test_images_edit_mock_contracts`, `test_images_edit_qualification`, `test_qwen_prompt_mutations`, `test_qwen21_capacity_one`, `test_openai_images_data_boundary`, `test_editor_step_telemetry`, `test_editor_concurrency_smoke`, `test_flux2_service_concurrency_smoke`, `test_images_edit_capacity_one_qualification`, `test_b3_tls_qualifier`, `test_b3_acl`, `test_gemini_correction_route`, `test_flux2_private_http`, `test_editor_smoke_validation`, `test_wp12_b2d_settings`, `test_correction_pipeline`.
  - Failures caused only by the missing worktree `.venv` (unchanged `resolve_project_path(root, ".venv", require_exists=True)`) are environment-only: 15 in `test_editor_process.py`, 1 in `test_qwen21_capacity_one.py` and 1 in `test_flux2_private_http.py`.

### F3 (P3, non-blocking): evidence-binding comparisons have no discriminating tests

All three reviewer mutants survived their focused files:

| Mutant | Edit | Focused files | Result |
|---|---|---|---|
| M1 | Drop the `source_sha256` pop in `RawCandidateProvenance.compatibility_dump`, so default provenance gains `"source_sha256": null` | `test_qwen_condition_size.py`, `test_editor_contracts.py`, `test_qwen21_editor.py` | survived (164 passed, 4 skipped) |
| M2 | Remove the client checks for extension source, reference and raw-candidate hash (`openai_images_editor.py`, response binding) | `test_qwen_condition_size.py`, `test_openai_images_editor.py` | survived (151 passed) |
| M3 | Weaken `_require_geometry_observation` from full plan equality to policy-only (`qwen21_qualification.py`) | `test_qwen_condition_size.py`, `test_qwen21_qualification.py` | survived (143 passed) |

The code is currently correct; the guards simply lack regressions. ATK-PROTO-02 tampers only the digest, which the model validator catches before the explicit comparisons run. Suggested fix: add one tampered-field case for each comparison, plus a default provenance-bytes assertion.

## Non-blocking notes

- Pydantic converts a `QwenSizingError` raised inside a model validator into a `ValidationError`, which loses `.code`. Probe: `build_sizing_plan("runtime_default", 1024, [(8192, 1)], ...)` raises `ValidationError` (`sizing_plan_mismatch`). `qwen21_editor._sizing_plan`, `_local_sizing_plan` and the adapter's `_prepare_request` catch only `QwenSizingError`. This is reachable only for extreme aspect ratios, and it fails closed but unstructured.
- `openai_images_correction_route.py:489` and `openai_images_editor.py:1138` pass `max_input_pixels` as `max_side`, which gives a permissive side bound. The listener enforces the real side bound. Classify or comment this literal choice.
- `editor_service._service_failure` maps the server-side `observed_condition_mismatch` and `missing_geometry_observations` to 422 (client error).
- Default child behaviour changes without any change to request or prompt bytes:
  - The production worker now runs `position_budget` before `load()`, so the tokenizer load moves into the startup budget.
  - `_validate_request` now also refuses a capability contract whose resolution or token limit differs (fail-closed).

  Note both for requalification.
- A production `LocalEditorSettings` accepts `match_condition`; the service starts and then refuses every request. This is fail-closed. Startup refusal outside the operator projection would be clearer.
- The operator validates `interval` against the deadline only after creating the output directory and writing `profile-A.json`. A package-metadata failure after `mkdir` leaves a directory without `comparison.json`. Both are fail-closed.

## Coverage

| Dimension | Method and result |
|---|---|
| Default byte parity, every Qwen route | Reused Sol R1's differential (worker, prompt, pixels, pipeline arguments, PNG, three HTTP contract copies). Read every default branch in the backend, worker, process, endpoint, client, executor, pre-review and qualification. A probe JSON-framed a default result through the worker with no change. M1 found a test gap (F3). No default request/prompt byte regression found. |
| Production refusal of B, every path | Checked config, backend admission/compatibility/inference, the production worker launch (probe: `condition_output_size_mismatch` error frame before load, no ready frame), the endpoint, the client, the executor, pre-review and qualification. The diagnostic flag exists only in `QwenDiagnosticProcess._command`. All refuse; note on config acceptance. |
| Plan binding across process and HTTP | Probes: the real diagnostic A/B worker round trip binds the plan (A 1536x1024 at 1248; B 1248x832). Production A across the JSON frame fails: **F1**. Read the HTTP server, client and SDK paths; M2 found a test gap. |
| Diagnostic operator storage and teardown | Read the script fully. Containment, exclusive writes, retention before cleanup, the per-stage finalizer guard, the A-before-B stop and double close are correct. The real `EditorProcessAdapter` attributes the script uses exist. Notes only. |
| Correctness and edge paths | Read the sizing module fully, error-type probe; F1 and a note. |
| Security and secrets | No `.secrets` access, no network, provider, GPU or model calls; no secret material in operator outputs (profile dump contains paths only). |
| Evidence binding and hash scopes | Manifests and digests as in Sol R1 (ten scopes); F1 blocks A report read-back; M3 test gap. |
| Configuration audit and literals | The phase 2 ten rows and attempt-2 rows are consistent. No hidden material default. Literal note on `max_side`. The F1 fix adds no setting. |
| Lifecycle and cleanup | Observer restore, child stop in `finally`, sampler join bound. Real child lifecycle was not runnable here (worktree `.venv` absent). |
| Tests | Ran 20+ unchanged consumer files; **F2**; three reviewer mutants (F3). |
| Docs and handoff | Research tables and handoffs exist. Product docs remain acceptance work. |

## Commands (canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`, read-only)

All runs used `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath=<worktree>/src` (the import origin was printed and asserted), `TEMP`/`TMP` and basetemp under `.tmp/review-opus/`, `-p no:cacheprovider` and at most `-n 2`.

- `pytest tests/unit/test_sprint4_failure_contracts.py tests/unit/test_editor_process.py -n 2`: 16 failed, 107 passed. Of the failures, 15 are `.venv` environment failures and 1 is F2a.
- `pytest` on 11 consumer files `-k "not loopback" -n 2`: 10 failed, 434 passed, 7 skipped. Of the failures, 9 are F2b and 1 is `.venv`.
- `pytest` on 7 consumer files `-k "not loopback and not listener and not socket and not handshake" -n 2`: 1 failed (`.venv`), 207 passed, 3 skipped.
- Base comparisons with base `src`, `tests` and `configs` from `git archive 80eca7b`: sprint4 node 1 passed; safetensors Qwen selection 37 passed. At HEAD the same selection gave 9 failed, 28 passed.
- Reviewer probes (scratch pytest files):
  - The diagnostic A/B real-worker round trip passed.
  - The production-B worker refusal passed.
  - The production-A real-worker parent decode failed with F1.
  - The wire/editor_client/`_read_model` probe proved all three F1 siblings and default parity.
- Mutants: `run_mutants.py` copied `src`, applied one edit, asserted the copied-source origin in a child, then ran only the focused files with `-n 2 -x`. M1, M2 and M3 all survived.

**not_run:** full suite; lint, format and mypy (no concrete suspicion); loopback, socket and SDK listener tests; real child lifecycle (worktree `.venv` absent); GPU, model, provider and network calls; diagnostic A/B GPU run; Linux and multi-GPU; Hypothesis `explore` reruns (Sol R1 ran them); author or reviewer mutant replays; docs edits; commit and push.

**Cleanup:**
- Removed 119,424,208 bytes, 8,345 files and 4,785 directories, with 0 links (checked before deletion). These were `.tmp/review-opus` (probes, base archives, three mutant trees, basetemps) plus test-created roots from this session: `.tmp/{tests,editor,qwen-image-editor,qwen-image-2048-editor,r1-editor-process}` and `.cache/{editor,qwen-image-editor,qwen-image-2048-editor,r1-editor-process}`.
- Left in place under the no-delete rule for `runs/`: two zero-byte test worker logs created in this session, `runs/editor-worker-logs/worker-4ab7870d028642baa28a6050016e5401.log` and `worker-ed24a75a97614503bb8bb67129248d15.log`.
- No server or child process started by this review is still running. `git status` was clean before this report was added.

## Handoff

- **Current status:** REVIEWING, FAIL. F1 (P1) and F2 (P2) block. F3 and the notes do not block.
- **What was already done:** a single-pass review of the full phase 2 delta against the four earlier reviews. F1 and its three siblings were reproduced with real worker and frame code and labelled doubles. F2 was reproduced at HEAD and passes at base. Three mutants were run. Diagnostic A/B IPC binding and production B refusal were confirmed by probe.
- **What the next agent must do:**
  - The PM triages, then gives one attempt that fixes the F1 class. That attempt keeps field strictness, allows JSON arrays for the tuples, and adds framed IPC, editor_client and `_read_model` A regressions plus the F2 test updates. The F3 cases are optional in the same attempt.
  - Run only `test_qwen_condition_size.py`, `test_editor_worker.py`, `test_sprint4_failure_contracts.py`, `test_editor_safetensors.py`, `test_qwen21_qualification.py` and `test_openai_images_editor.py`.
  - A fresh reviewer then reviews only the delta.
- **What must not be repeated:** do not rerun the base/HEAD differential, the 28 attack rows, the `explore` properties or review 1–2 replays. Do not treat the diagnostic operator's success, or the unframed `result_payload` test, as evidence that production A works. Do not work around the missing worktree `.venv`, run the full suite in the worktree, change defaults, enable B in production, rebind evidence, inspect secrets, or make network, GPU or provider calls.
- **Lesson (for `tasks/LESSONS_LEARNED.md`):**
  - Symptom: in-process wire tests passed while the real JSON frame rejected strict nested models.
  - Root cause: a strict pydantic model is revalidated in python mode after `json.loads`.
  - Prevention: every new wire or report model gets a test that goes through the real `encode_frame`/`read_frame` or file-read path. The affected selection must also include unchanged test consumers of every changed profile and worker invariant.

VERDICT: FAIL
