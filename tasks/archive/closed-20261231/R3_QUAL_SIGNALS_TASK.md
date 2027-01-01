> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QUAL-SIGNALS task (evidence binding, high-risk)

Decisions 130, 315, 336, 412, 419; R-254, R-255, R-261. Role: dev-medium implementer. Worktree `.tmp/worktrees/r3-qual-signals`, branch `r3-qual-signals-20261017`, base `405544a0`. Found live in the 8 GB window (`tasks/R3_GPU_ROUND4_TASK.md` Window log, run `runs/r3-gpu4/20261017-w4/`).

## Brief header

- **Goal:** the FLUX HTTP (06) and FLUX/SDXL Images Edit (07) qualifications accept the real served listener, and fail closed on anything else it serves.
- **Done check:** the new tests below pass through `test_slot` and fail on the base code; ruff and mypy once on the changed files.
- **Scope:** `flux2_private_http.py`, `qwen21_qualification.py`, `images_edit_qualification.py`, their unit tests, this file, and the affected docs at acceptance. No `runs/`, no GPU, no model load.
- **Run limit:** focused CPU tests only. Trivial: no.

## Step 0 (decision 336)

### Root causes (confirmed from code and window logs)

| # | Defect | Evidence |
|---|---|---|
| 1 | The served `capacity` is `editor_capacity_wire(config)`, which drops `warm` (`editor_service.py:1260`, served at `:2105`). `_wire_config_digests` hashes the full `asdict(editor_service_config_from_settings(...))`, which still has `warm` (`flux2_private_http.py:847`, `qwen21_qualification.py:2734`). The live check hashes the served block and compares (`flux2_private_http.py:1179`, `:1207`; `qwen21_qualification.py:2167`), so the two digests can never match. | `runs/.../flux-http/http-failure.json`: `FluxHttpError: FLUX HTTP service capacity differs`. The same line in the Qwen HTTP path is the same defect, not yet seen live. `images_edit_served_evidence.py:1204` already compares against `editor_capacity_wire` (the correct form). |
| 2 | The editor `/v1/service-info` now carries a top-level `signals` block (`editor_service.py:2096`, from `SignalFront.info_block`). `project_service_info` refuses any key outside `_INFO_REQUIRED_KEYS \| _INFO_OPTIONAL_KEYS` (`images_edit_qualification.py:2153-2157`, key sets at `:1258-1283`). `signals` is in neither set. | `runs/.../flux-images-edit/images-edit-failure.json`: `editor-serve readiness expired`, `cases: []`. |
| 2b | Masking defect: `ServiceInfoRefusedError` is a `ValueError` (`:1369`), and the readiness loop retries on `(httpx.HTTPError, ValueError)` until the deadline (`:3803-3806`). A permanent protocol refusal is reported as a timeout, so the real cause (`document`) is lost. The log only says `child_output_redacted`. | Same file. |

I did not re-run the live path; (2) follows from the key check at `:2153` plus `editor_service.py:2096` (a front is attached in `editor-serve`). The window log has no direct "refused: document" line because 2b hides it. Confirm in a unit test that the real document is refused on the base code (see tests).

### Bug class and sibling sweep

Bug class: a producer adds a wire field and a consumer's evidence binding is not derived from the producer's wire function. Two forms: (A) **digest of a different shape than the one served**, (B) **closed projection with no entry for a newly served key**, plus (C) **permanent refusal retried as a timeout**.

| Builder or reader | Form | Status |
|---|---|---|
| `flux2_private_http._wire_config_digests` | A | defect 1; fix |
| `qwen21_qualification._wire_config_digests` | A | same defect; fix |
| `images_edit_served_evidence` (`:1204`) | A | already uses `editor_capacity_wire`; no change |
| `images_edit_qualification.project_service_info` | B | defect 2; fix. Serves FLUX Images Edit, SDXL Images Edit, `images_edit_capacity_one_qualification`, `flux2_global_edit_qualification` and `wp8_live_process` (all call it through `fetch_service_info`) |
| `images_edit_qualification` readiness loop (`:3803`) | C | defect 2b; fix. Sibling loops: `flux2_private_http.py:1174` and `qwen21_qualification.py:2164` catch only `httpx.HTTPError`/`ValueError` from a raw fetch that does not project, so they cannot hit a refusal; probe only |
| `flux2_private_http._service_info` / `_require_service_info`, `qwen21_qualification._require_service_info` | B | read: pick named keys, no closed key set; tolerant of `signals`, unchanged |
| `b3_cluster_smoke` (`:689`, `:1794`, `:2401`), `cold_start_harness` (`:396`) | B | read: pick named keys; unchanged |
| `editor_concurrency_smoke:1000`, `flux2_service_concurrency_smoke:670`, `qwen21_qualification:2709` | A | hash the full `asdict` into the configuration digest, compared with the same config recomputed, never with the served block; `warm` belongs there (a warm policy change must move the digest). No change |
| SAM 3, VLM, embedding, DINO, OCR, Gemini qualifiers (`sam3_smoke`, `vlm_evidence`, `embedding_live_smoke`, `dino_smoke`, `gemini_smoke`) | B | grep for `service-info`/`service_info` finds no read in these modules; the clients (`sam3_client`, `dino_identity_client`) treat an unreadable probe as unknown. Servers emit `signals` (`sam3_service:1139`, `vlm_gateway:356`, `embedding_server:450`, `dino_server:297`, `ocr_server:297`). Gemini is hosted and has no service-info. Verified by grep only; the implementer re-reads each hit before the sweep note is closed |

### Fail-closed invariants

1. **Digest:** the capacity digest is computed by `_json_sha256(editor_capacity_wire(config))`, the function the listener serves, so a served field and its digest cannot diverge. Evidence for what `warm` is bound to stays in the lifecycle residency block and the configuration digest.
2. **Projection:** `signals` is projected by a closed schema (`_project_signals`): exact key set `protocol, replicable, local_stores, capacity, cold_start` plus optional `demand_waiting`; `protocol` equals `SERVICE_SIGNALS_PROTOCOL`; `capacity` is `None` or validates as `CapacitySnapshot` (`service_signals.py:60`, strict types, consistency checks) and the editor's extra keys are enumerated exactly; `cold_start` has exactly the 7 `ColdStartReading.wire` keys with typed values (`basis == COLD_START_BASIS`, `load_scope` matches `_SCOPE`); `demand_waiting` maps only `DEMAND_SERVICES` names to non-negative ints; `local_stores` is a bounded list of identifier strings. Any other key, kind or shape is refused with the fixed field name. Nothing is passed through unprojected. `signals` stays optional (a listener without a front omits it), but when present it is typed. Whether the projected `signals` is persisted or only validated is question 1.
3. **Readiness:** a `ServiceInfoRefusedError` is not retried; it fails the run at once with its field name. Transport errors keep the bounded retry.

### Evidence scopes and goldens that move

- `implementation_sha256` of the FLUX HTTP report (`IMPLEMENTATION_FILES`, `flux2_private_http.py:766`) and `HTTP_IMPLEMENTATION_FILES` (`qwen21_qualification.py:272`) change with the source. Any stored HTTP evidence of those modules goes stale. No passing FLUX HTTP report exists (06 failed), so the loss is the earlier Qwen HTTP report, if one is stored; the implementer lists the stored reports under `runs/` read-only and names which need a re-run (the PM re-runs live).
- `service_capacity_sha256` values change for both routes (stored in the reports at `flux2_private_http.py:1339` and `qwen21_qualification.py:2303`); unit tests use `"c" * 64` doubles, so no golden hash is pinned.
- `images_edit_qualification` implementation digests (`MICRO_BATCH_IMPLEMENTATION_FILES` and the Images Edit served-evidence scope) move; the report schema `images_edit_served_qualification_v7` is unchanged unless question 1 is answered "persist".
- Docs: `docs/note/` index entry for the signals/evidence note and the deployment doc line that names the projection (`docs/deployment.md`), at acceptance only.

### Test plan

Each test fails on the base code and passes with the fix; the first two use the real objects, not hand-written dicts.

1. `test_capacity_digest_equals_the_served_wire`: for a FLUX and a Qwen route, with and without a warm pool, assert `_wire_config_digests(...)[0] == _json_sha256(editor_capacity_wire(config))`. Fails on base when `warm` is set (for `warm=None`, `asdict` still has the key `warm: None`, so it fails there too).
2. Per-route live-shape test: build the real `create_editor_app` service-info body with a real `SignalFront` (the S6 payload, `signals` included), feed it to `project_service_info`, and to the HTTP capacity comparison; both accept. Fails on base with `ServiceInfoRefusedError: document`.
3. Closed-schema refusal table for `_project_signals`: unknown top-level key, unknown key in `capacity`, `cold_start`, `demand_waiting`; wrong protocol; non-int count; negative count; non-finite float; bad `load_scope`; oversized `local_stores`; a credential string in a field; each refused with the field name and nothing echoed.
4. Hypothesis property test (decision 130): for any served key outside the closed schema, injected at any depth of `signals`, `project_service_info` refuses; for any value outside the typed set at a known key, it refuses. `ci` profile derandomized; I also run `--hypothesis-profile=explore` once.
5. Readiness test: a fake `fetch` that raises `ServiceInfoRefusedError` ends the loop at once with the field name, not after the deadline; a transport `httpx.ConnectError` still retries until the deadline.
6. The existing `test_typed_shapes_equal_the_services_own_dataclasses_and_snapshots` (`tests/unit/test_b3_response_boundary.py:861`) extends to `signals`: its key sets equal `SignalFront.info_block()` keys, `ColdStartReading.wire()` keys and `CapacitySnapshot` fields, so the next wire change fails a test instead of a live window.
7. Targeted mutants (about 3-6, scratch copy only): drop `editor_capacity_wire` back to `asdict`; delete `signals` from the optional keys; make the projection pass unknown `cold_start` keys through; make the readiness loop retry refusals; weaken `protocol` equality. Each runs only its focused test.

Files: `tests/unit/test_flux2_private_http.py`, `tests/unit/test_qwen21_qualification.py`, `tests/unit/test_b3_response_boundary.py`, and a new `tests/unit/test_images_edit_signals_projection.py` (the real-payload, refusal-table and property tests).

### Configuration impact

None for new settings: no new operational value is introduced. The retained literals in the changed path are `protocol-bound` (the `signals` key set, `SERVICE_SIGNALS_PROTOCOL`, `COLD_START_BASIS`, imported from the producer modules rather than copied) and `safety-bound` (the bounded list length for `local_stores`, reusing the existing `_MAX_INFO_ITEMS`). The Configuration audit at handoff will list these rows with the refusal tests above; there is no user value, so no override test applies.

### Questions (ranked, with proposed answers)

1. Should the projected `signals` block be persisted in the qualification report (a typed `signals` field, schema bump to `..._v8`), or only validated and dropped as `server_pid`-style fields are? Proposed: validate and drop. The reports bind capacity through `capacity`, `lifecycle` and `recent_batches`; persisting adds a schema and goldens for no consumer.
2. Should a mismatch between `signals.capacity` and the top-level `capacity` (the two blocks overlap on worker/request limits) be checked? Proposed: no; the two come from different sources (front versus config), and a cross-check would be a new assertion that the window did not ask for. Record as a follow-up.
3. For sibling loops (`flux2_private_http.py:1174`, `qwen21_qualification.py:2164`), is no change right? Proposed: yes, they never project, so they cannot see a refusal.
4. Re-run scope after the fix: the PM re-runs steps 06 and 07 live (and Qwen HTTP if its report is stale); the implementer runs nothing live. Proposed: yes.
5. Is it acceptable to import the producer constants (`SERVICE_SIGNALS_PROTOCOL`, `COLD_START_BASIS`, `DEMAND_SERVICES`) into the qualifier, which couples it to the producer modules? Proposed: yes; deriving them follows the existing `_INFO_GENERATION_MODES` precedent and a rename then fails an import instead of drifting.

### Plan

1. Fix 1: add the shared helper (one function in `editor_service.py` or reuse `editor_capacity_wire` directly) and call it in both `_wire_config_digests`.
2. Fix 2: add `signals` to `_INFO_OPTIONAL_KEYS`, add `_project_signals` and call it in `project_service_info`.
3. Fix 2b: stop retrying `ServiceInfoRefusedError` in the readiness loop.
4. Tests 1-6, then the mutants (7), ruff and mypy once, focused pytest through `test_slot`.
5. Docs once at acceptance. Clean `.tmp/r3-qual-signals/` scratch before handoff.

Finish line: tests 1-6 pass, each fails on base (shown by the mutants), ruff format/check and mypy clean on the changed files, and the sweep table has no unread row.

## PM answers (approved)

Q1 validate-and-drop; Q2 no cross-check (follow-up: `signals.capacity` versus top-level `capacity` overlap is unchecked); Q3 sibling loops unchanged; Q4 no live run here, the PM re-runs 06 and 07 in the window, the Qwen HTTP report stays stale (decision 280); Q5 import producer constants. Separate pre-mortem skipped by the PM (small defect fix); the catalogue below replaces it.

## Attack-class catalogue (decision 130) and invariant

Fail-closed allowlist invariant: a `signals` block is accepted only if every key at every level is in the closed set derived from the producers (`SignalFront.info_block`, `CapacitySnapshot`, `ColdStartReading.wire`, `DEMAND_SERVICES`, `StoreInterface`) and every value has its strict type and range; anything else raises `ServiceInfoShapeError` naming only the field. `signals` is never persisted.

| Class | Probe | Test |
|---|---|---|
| Unknown keys at every depth | extra key in `signals`, `capacity`, `cold_start`, `demand_waiting`; top-level `signals_v2` | `key-unknown`, `capacity-key-unknown`, `cold-start-key-unknown`, property `any_served_key_outside_the_closed_schema_is_refused` (random text and JSON values at all four levels) |
| Missing keys | pop `protocol`, `queue_free`, `load_scope` | `protocol-missing`, `capacity-key-missing`, `cold-start-key-missing` |
| Wrong type, bool-as-int, float-as-int | `True`/`1.0` for ints, `1` for `replicable`, string seconds | `capacity-bool-as-int`, `capacity-float-as-int`, `replicable-int`, `cold-start-total-bool`, `cold-start-seconds-string`, `demand-bool`, `demand-string` |
| NaN, inf, negative, huge numbers | `nan`, `inf`, `-1`, `1e300`, `1 << 70` in capacity, cold start, demand | `capacity-nan`, `capacity-huge-int`, `cold-start-*-inf/negative/huge/total-huge`, `demand-negative/huge`; property `a_replaced_value_is_accepted_or_refused_by_the_typed_error_only` (any JSON value at any path: only the typed error escapes) |
| Duplicate keys | two `signals` objects in one document | `a_duplicate_key_is_decided_by_the_surviving_value` (`json.loads` keeps the last; that value is validated both ways) |
| Non-ASCII and unusual keys | `kapazität` key | `key-nonascii`; the property draws arbitrary Unicode keys |
| `signals` absent, null or not an object | missing, `None`, list, string, int, bool | `..._real_served_signals_payload_is_accepted...` (absent accepted), `a_signals_block_that_is_not_an_object_is_refused` |
| Service labels outside `DEMAND_SERVICES` | `{"sam2": 0}`, non-mapping | `demand-label-unknown`, `demand-not-mapping`; `closed_schema_equals_what_the_producers_serve` pins the key sets to a real front with a demand gauge |
| Replication contradictions | `replicable` with stores, unknown/duplicate/nested store names | `replicable-with-stores`, `stores-unknown/duplicate/not-list/nested` |
| Identity fields | wrong protocol, basis, digest case, replica/scope grammar | `protocol-other`, `cold-start-basis/digest/replica/scope`, `capacity-replica-id`, `capacity-state-unknown`, `capacity-inconsistent` |
| Credential reflection | the service key echoed in `replica_id` of either block | `a_credential_reflected_inside_signals_refuses_the_whole_document` (the dropped block is still scanned) |
| Refusal text | the message must not echo served values | every refusal test asserts the `service-info signals... is invalid` form |
| Retry/lifecycle | permanent shape error retried until timeout; transient non-200 no longer retried | runner tests `names_a_permanent_projection_refusal_instead_of_timing_out`, `still_waits_through_a_transient_service_info_refusal`; class test `a_shape_refusal_is_a_service_info_refusal_but_not_the_reverse` |
| Digest/served mismatch | `warm` set or unset | flux and qwen `..._capacity_digest_is_of_the_served_capacity_wire`; the Qwen runner test double now serves `editor_capacity_wire` (it served the full config, which hid defect 1) |

## Steps

1. Fix 1: `_wire_config_digests` in `flux2_private_http.py` and `qwen21_qualification.py` hash `editor_capacity_wire(...)`; the Qwen runner double in `tests/unit/test_qwen21_qualification.py` serves the same block. 2 files, 1 test double.
2. Fix 2: `images_edit_qualification.py` adds `signals` to the optional keys, `_project_signals` (+ capacity and cold-start helpers) with a closed schema derived from the producers, and scans the dropped block for the credential. Imports `_SCOPE`, `_SHA256`, `_REPLICA_ID` (private names; the file already imports other private helpers) instead of copying the grammars.
3. Fix 2b: `ServiceInfoShapeError(ServiceInfoRefusedError)` is raised by `_refuse` only; the readiness loop re-raises it. A non-200 or truncated read stays a plain `ServiceInfoRefusedError` and is still retried (a starting listener may answer that way; I did not make all refusals final for that reason).
4. Tests: new `tests/unit/test_images_edit_signals_projection.py` (53+ cases incl. 2 Hypothesis properties); helper parameter `signals` in `_served_app`; 3 runner/digest tests added to `test_b3_response_boundary.py`, `test_flux2_private_http.py`, `test_qwen21_qualification.py`.
5. Checks and mutants: see Completion report.

## Review follow-up (Sonnet READY, P3 items 1-4; test-only, no src change)

- Item 4 (recorded): `warm` is bound only through `configuration_sha256` (it hashes `local.edit_evidence_projection()`, which includes `warm_pool`, `resource_residency`, `idle_grace_seconds`). Neither HTTP runner reads the served `lifecycle.residency` mode, so the live check of the served residency against the config stays a follow-up (not done here).
- Item 1: producer-built warmed `signals` block (real `SignalFront` + `ColdStartRecorder` close, real sha256, float seconds, scope string, `serving`/`closed`/`failed`) accepted; one-field mutations refused. Item 2: `capacity-huge-float` (total 1, seconds 1e300). Item 3: served `capacity` of the real app equals the digest in FLUX and Qwen.
- Done (test-only; no src change): `test_images_edit_signals_projection.py` gains `_warmed_block` (real `SignalFront` + `ColdStartRecorder`, sha256 digest, float seconds, scope `worker_spawn_to_ready_slowest`), `test_a_producer_built_warmed_block_is_accepted[serving|closed|failed]`, 13 one-field refusals (`test_one_changed_field_of_a_warmed_block_is_refused`), and `..._huge_float_is_refused_by_the_bound` (pins the `signals.capacity.cold_start_seconds_last` message, which pydantic alone cannot produce). Shared helper `served_capacity_and_config` reads the real `create_editor_app` document; `test_flux2_private_http.py` and `test_qwen21_qualification.py` assert `_wire_config_digests(...)[0] == _json_sha256(served capacity)` with and without a warm policy.
- Observation: pydantic `StrictFloat` accepts an int (`cold_start_seconds_last=4`), so that is not a refusal case; harmless (finite number), not tested as a refusal.
- Checks: ruff format/check clean on the 3 files; one `test_slot` run of the 3 files (174 passed, 3 skipped for platform or checkout reasons, 1 failure = the int case above, removed); unmutated scratch baseline 72 passed (new file + the 2 digest tests). Mutants on a scratch copy, all killed: R1 reviewer's "digest and scope must be None" (3 failures), R2 reviewer's "float bound deleted" (2 failures), R3 flux digest back to `asdict`, R4 qwen the same. Scratch deleted.

## Completion report

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What the listener serves as `capacity` and `signals` | `editor_service.py:1260,2095-2105`, `service_signal_front.py:378-393`, `service_signals.py:60-95`, `service_cold_start.py:41-47,135-144`, `service_demand.py:26-29` | raw code | exact key sets and types used by the closed schema | source-verified |
| Why the live runs failed | `runs/r3-gpu4/20261017-w4/flux-http/http-failure.json`, `flux-images-edit/images-edit-failure.json`, code lines above | raw | defect 1: `FluxHttpError: FLUX HTTP service capacity differs`; defect 2: `readiness expired`, whose cause (projection refusal of `signals`) is inferred from the code and now reproduced by `test_the_real_served_signals_payload_is_accepted_and_not_persisted` failing without fix 2 (mutant M3) | source-verified / experiment (mutant) |
| Does pydantic `StrictInt` refuse bool | the `CapacitySnapshot` refusal cases `capacity-bool-as-int` | test run | refused | experiment |

### Configuration audit

No operational value is introduced or changed; no user value, so no override test applies. Retained literals in the changed path:

| Literal | Class | Reason |
|---|---|---|
| `signals` key set, `COLD_START_BASIS`, `SERVICE_SIGNALS_PROTOCOL`, store names, `DEMAND_SERVICES` | protocol-bound | imported or derived from the producer modules; a rename fails an import or `closed_schema_equals_what_the_producers_serve` |
| `_INFO_COLD_START_KEYS` (7 names) | protocol-bound | typed copy of `ColdStartReading.wire`; pinned by the producer-equality test |
| `_MAX_INFO_INTEGER`, `_MAX_INFO_NUMBER` (existing) | safety-bound | integer and number bounds of the projection, reused |
| test config values in `served_service_configs` | test-only | tiny synthetic config |

Refusal tests: the table above (every key, type, range and credential case). Missing-field refusal: `protocol-missing`, `capacity-key-missing`, `cold-start-key-missing`.

### Mutants (scratch copy, focused tests, `test_slot`)

M1 flux digest back to `asdict`; M2 qwen the same; M3 `signals` removed from the allowed keys; M4 cold-start accepts extra keys; M5 protocol not compared; M6 demand labels unchecked; M7 readiness retries shape errors; M8 capacity block not validated; M9 dropped block not credential-scanned; M10 `ServiceInfoShapeError` detached from `ServiceInfoRefusedError`. Results: all 10 killed. M7 and M10 first errored in the scratch copy (missing root `requirements*.txt`, not a kill), then were re-run and killed; M10 first survived and led to the class test. Scratch deleted at handoff.
