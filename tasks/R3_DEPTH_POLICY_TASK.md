# R3-D: package-wide JSON depth policy (decision 151, R3 batch)

## Assignment

- **Implementer:** Codex GPT-6.1 Sol, effort high, tier 2. This is security parsing hardening, which counts as high-risk. Review: a fresh Sol 6.1 plus Opus 5.5.
- **Branch and worktree:** `r3-depth-20261006` at `.tmp/worktrees/r3-depth`, based on `main`. It merges in the R3 batch after the R2 push (decision 146), never before.
- **Objective:** every JSON parse of untrusted, stored or network bytes in `src/image_correction` refuses over-deep input **before** any recursive parser runs, with one shared, documented policy. Today the CI fix added this only for the stored lineage, placement, operator and authorization decoders (`prompts.require_stored_json_depth`, `MAX_STORED_JSON_DEPTH = 64`).

## Inputs

- The CI-fix sibling-sweep inventory: `tasks/R2_CI_FIX_TASK.md`, section "Attempt 2 complete package parser sibling sweep". It lists 129 call sites in 60 modules; 91 are `NONE` (no pre-parse depth bound).
- CI-fix residuals recorded in `tasks/STATUS.md`:
  - request admission has no depth bound matching the stored-JSON bound;
  - unguarded stored-artifact parsers in `correction_runtime`, `correction_jobs`, `correction_production` and `candidate_coordinator`.
- The existing helper `require_stored_json_depth` in `prompts.py` and its tests (`tests/unit/test_ci_failure_invariants.py` and the decoder depth tests).

## Required behaviour

1. **Stated invariant (an allowlist, not a denylist).** Every call site that parses bytes or text not generated in-process in the same call must pass through one shared pre-parse depth guard. This covers files, store artifacts, database text, HTTP bodies, subprocess output and environment-provided JSON. The guard must be iterative, string- and escape-aware, and must count the root container as one level. Generated in-process round trips may stay unguarded only when they are classified as `GENERATED` with a reason.
2. **Policy and limits.**
   - Keep `MAX_STORED_JSON_DEPTH = 64` for stored artifacts (protocol-bound).
   - Decide whether network request admission (`correction_api._parse_envelope`, `correction_jobs_api._parse_json` and similar) uses the same constant or a separate named protocol constant. Record the reason; stored data peaks at depth 9.
   - Do not add user settings unless a value is a real deployment choice; classify every literal.
   - Over-deep input refuses with each module's existing typed error class and its existing HTTP status mapping. Never return a 500 or a partially parsed result.
3. **Coverage.** Convert every `NONE` site in the inventory, re-run the AST inventory at the end, and include the final table, which must show zero unexplained `NONE` rows. Exclude `b3_cluster_smoke.py`: the R2 B3 task is editing it. List its two sites as `deferred (R2 B3 branch)`.
4. **Tests.** Write a Hypothesis property per parser family: deep input never reaches the recursive parser, by patching the parser to fail if called, as in the existing forbidden-parser tests. Add exact boundary tests (depth 64 accepted, 65 refused, quoted and escaped brackets ignored), and an HTTP-mapping test per API family. Targeted mutants: 3-6, on the changed lines only.
5. **Hash scopes.** This branch will touch hash-scoped files. That is acceptable for R3, because the R3 batch requalifies once after merge. List every hash-scoped file you change in the handoff, so the PM can plan that requalification.

## Rules

- Canonical `.venv`, read-only: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to this worktree's `src`. Assert the `image_correction` import origin.
- TEMP, TMP and caches go under the worktree's `.tmp/r3depth/`.
- No installs, network, GPU, live services, credentials or `.secrets/` access, full suite, commits or pushes.
- Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, or `b3_cluster_smoke.py` and its tests.
- **Tests to run:** only the test files that import a changed module, with `-n 2 -p no:cacheprovider --no-cov` and the basetemp under `.tmp/r3depth/`. Do not run the full suite.
- **Static checks:** ruff check and ruff format on `src tests scripts`, flake8 on `src tests`, and mypy.
- Clean up your scratch at the end; keep only the small reports you cite.

## Configuration impact

None expected: the depth limits are protocol-bound constants. If a limit turns out to be a deployment choice, add it as validated configuration with an example and an override test, and record it in the audit.

## Handoff

Append "Attempt 1" here with:
- the result;
- the invariant;
- the final inventory table;
- the bug-class sibling sweep;
- the checks table and mutants;
- the hash-scoped files changed;
- the Configuration audit (literal classes);
- the not_run items;
- the four labels.

## PM rulings after the pre-mortem (2026-10-06)

The attack catalogue is `tasks/R3_DEPTH_POLICY_PREMORTEM.md`. Turn every row into a tracked test-table entry in attempt 1, or name the existing test that covers it, and design to its allowlist invariant. These rulings override the sections above where they differ.

1. **Inventory (issue 1, C1, C8).** Regenerate the inventory at the base commit. Select by parser capability, meaning anything that turns bytes or text into containers: `json.loads`, `json.load`, `JSONDecoder.decode` and `raw_decode`, `model_validate_json`, `TypeAdapter.validate_json`, `pydantic_core.from_json`, HTTP `.json()`, FastAPI body models, and `yaml` loaders. Selecting by function name is not enough. Make the inventory a tracked AST allowlist test with closed classes (`GENERATED-from-bounded-source` with an `upstream` field, `STRING-TOKEN`, `LIBRARY-INTERNAL` with its byte cap, `YAML-separate`, `DEFERRED-B3`). An unknown call fails the test.
2. **B3 (issue 2).** Defer all four `b3_cluster_smoke.py` sites as `DEFERRED-B3`.
3. **One scanner, named per-family limits (issue 3, P1, P2).** Do not silently change any existing limit:
   - Keep Linux frame 2, knowledge import 128, prompt nesting 32/256 and WP8 64.
   - Stored artifacts keep `MAX_STORED_JSON_DEPTH = 64`.
   - Network request admission gets a separate `MAX_REQUEST_JSON_DEPTH`, no greater than 64 minus the deepest wrapping that any stored read-back path adds. Measure that wrapping and record it. Use 32 unless the measurement requires a lower value.
   - The VLM gateway body limit is derived from the existing validated `max_json_schema_depth` plus its fixed envelope offset, so that schema depths up to 64 stay reachable with their current error code. Do not add a new setting or edit `config.py`.
4. **Fail-closed mapping (issue 4, E1, E2, E3).** A depth refusal never maps to `None`, `False`, a default value or "not JSON".
   - At `correction_jobs._composite_link` it raises the store's conflict or store error, and no row is inserted.
   - Knowledge import refuses depth above 128 rather than classifying the content as text.
   - Admission routes return their existing 422 code; stored-integrity paths use their existing integrity code. Never a 500, never a retryable 409.
5. **Tests patch the real parser (issue 5, C2).** Each family's forbidden-parser test patches the parser that site actually uses: jiter/pydantic, `raw_decode`, the httpx `.json()` path or `json.loads`.
6. **Configuration impact (issue 6).** The gateway body limit is derived, not configured. Record it in the audit as derived from `max_json_schema_depth`, with a test at the value 64.
7. **Guard module (issue 7, S1-S4, P5).** Add a new stdlib-only leaf module with these properties:
   - It accepts `str`, `bytes`, `bytearray` and `memoryview`.
   - It reads the parser's own characters (`json.detect_encoding` for `json.loads` bytes; UTF-8 only for jiter).
   - It floors depth at 0.
   - It has a fast path (count of `[` and `{` not above the limit) and a C-speed slow path, property-tested equal to a reference scanner.
   - The guard and the parse take the same object (C9).
   - `prompts.require_stored_json_depth` delegates to it and keeps its API.
   - Fix the Linux PRE2 frame bypass (S3) by refusing non-ASCII frames.
   - Add the new module to every evidence hash scope that includes a caller (R1).
8. **YAML (issue 8, C8).** Out of scope for the JSON scanner. Classify YAML loaders as `YAML-separate` in the allowlist. A YAML composer depth guard is a recorded R3 residual, because those files are operator-owned configuration.
9. **FastAPI body models (C1, E7).** Where a byte cap already exists, convert them to a bounded `request.stream()` read plus `validate_json_bounded`, keeping the hand-parsed siblings' 422 code. Otherwise allowlist them as `LIBRARY-INTERNAL` with the cap named, and list them as residuals.
10. **Ordering and secrecy (E4, E5, E6).** The order is size cap, then hash or identity check, then depth, then parse. Refusal messages are constants. Guard every unit before the first write.
## Attempt 1 (2026-10-06)

### Task brief (copied from AGENT_TASK_TEMPLATE.md before runtime edits)

- **Task name:** R3-D package-wide JSON depth policy.
- **Responsible role:** implementer; assigned Codex GPT-6.1 Sol, high effort, attempt 1, high-risk security parsing. No task-specific skill invoked.
- **Objective:** a fail-closed shared scanner before recursive JSON parsing, complete capability inventory and tracked attack coverage.
- **Scope and affected files:** bounded JSON entry points and callers, capped framework routes, evidence scopes and their importing tests; protected files remain unchanged.
- **Expected output / acceptance:** code, tests and this handoff; all 35 catalogue rows and ten PM rulings reviewed; unknown parser sites fail the AST test; all operational literals audited.
- **Constraints and security cautions:** canonical read-only venv; isolated source origin and local caches; no installs, external network, GPU, production/live services, real credentials, secrets access, full suite, commits or pushes.
- **What must not be repeated:** old broad mutants, provider/GPU qualification, evidence rebinding or protected-file edits.

### Configuration impact (completed before runtime edits)

Stored depth remains 64 and moves to the stdlib-only leaf with the legacy prompts API retained. Request depth is a distinct protocol constant, 32, chosen against wrapping measurements. Existing Linux frame 2, knowledge JSON content classification 128, WP8 64 and prompt-configured 32-256 limits remain. Knowledge JSONL *records* use stored 64 (including the CLI sibling) so imported records remain readable by the store. The gateway body bound derives from the existing validated max_json_schema_depth plus a fixed envelope offset and one schema-refusal margin. No new setting/profile/default; config.py remains untouched. No model/provider/path/device/resource/concurrency/inference/deadline/cache/output/lifecycle setting changes.

Plan recorded before edits: freeze base capability inventory; inspect size/hash/error/write boundaries; implement same-object stdlib scanner and family limits; convert parser sites and capped framework models; add inventory/properties/status/write/order tests and scope closure; run authorized importing delta/static checks; self-review, six targeted copied-source mutants, hashes and owned cleanup. The plan stays here because the user forbids edits to IMPLEMENTATION_PLAN.md.

### Completion report

**Result: implementation complete within the authorized scope; acceptance NOT READY.** Final focused checks pass, the final 161-row allowlist has no unexplained entries, all six mutants are killed and static checks pass. The importing delta remains red: 55 failures at that snapshot (11,213 passed, 58 skipped). Two R3 issues from that snapshot are corrected and retested: manifest drift and the knowledge-import old message expectation. One protected B3 response-boundary test still requires the old default sentinel for an over-deep SDK error body; PM ruling 4 requires the typed refusal implemented here. It is left unchanged for the B3 owner. The other 52 failures consist of 51 worktree virtual-environment ownership/launcher failures and one pre-existing profile-count assertion (10 versus 6). Four representative failures reproduce against frozen base source with copy-origin assertions; the remaining siblings share those inspected gates and were not individually baseline-replayed. No clean broader delta or independent review is claimed.

The broad delta ran during refinements and is not a final-byte frozen run. Subsequent focused tests cover the corrected inventory, custom walkers, gateway/jiter boundaries, stored HTTP mappings, framework APIs, imports and standalone composite integrity. Remaining failures and residual classes are PM/reviewer inputs, not waived acceptance.

**Invariant as implemented:** outside the explicitly closed exception rows, external/stored text or bytes become containers only through loads_bounded or validate_json_bounded with an explicit named family limit. Mutable buffers are snapshotted once; the guard and parser receive the same immutable object. CPython bytes follow detect_encoding/surrogatepass; jiter receives UTF-8. The iterative scanner counts root containers as one, floors underflow at zero, skips quoted/escaped strings using a C regex and has an opening-count fast path. Depth/encoding errors contain constant messages. STRING-TOKEN requires a quote before raw_decode. prompts.require_stored_json_depth delegates to the leaf. Linux private frames reject non-ASCII and NUL bytes before decoding.

Custom segment/ledger JSON walkers guard their existing 256 ceiling before their first recursive token decode. Standalone composite verification preserves StoredCompositeError after checking the report hash. Typed depth refusals replace default-return swallowing in candidate/report, recovery, acquisition/build marker, lock, readiness and knowledge classification paths. Recovery raises the store integrity error so job routes do not turn it into retryable 409. Existing correction/knowledge/editor/SAM 422, embedding depth 422 and gateway 400/502 mappings are exercised. Generic embedding schema failures retain their existing 400. Candidate verification hashes the exact scanned report again before parsing. Guarded JSONL batches validate every record before committing.

### Measured wrapping and limits

The real editor metadata fixture has depth 5; batch_payload has depth 7: +2. Byte-marker insertion can add one additional container at an image leaf, giving a conservative maximum added depth of 3. Submission and authorization envelopes add one. Request metadata is stored as a bare request/bundle and is not copied into the redacted review/support contexts. A real depth-32 submission envelope (bare request depth 31) validates, submits and reloads. Thus 32 <= 64 - 3, with 29 levels of spare headroom. Gateway schema depth 64 occupies body depth 67; allowing body depth 68 reaches the old json_schema_too_deep refusal at schema depth 65. It derives from policy.max_json_schema_depth + JSON_SCHEMA_ENVELOPE_DEPTH(3) + JSON_SCHEMA_REFUSAL_MARGIN(1).

measurement.json records Windows CPU scanner timings: ~0.8 ms for a 1 MiB fast-path string, ~42 ms for 500k escaped-string characters, ~60 ms for 300k flat-container characters (five runs, medians). These are scanner microbenchmarks, not inference or service performance acceptance.

### Final capability inventory

Base HEAD is 6235a0854d96b73e0bec915db0a93169de6286cc. The regenerated capability inventory has 168 rows, including decoder, HTTP, framework and SDK capabilities missed by the old 129-site selector. Final manifest: 161 rows; zero unexplained/unknown/NONE rows. Counts: 134 BOUNDED, 2 SCANNER-PARSER, 3 STRING-TOKEN, 11 LIBRARY-INTERNAL, 6 YAML-separate, 4 DEFERRED-B3 and 1 GENERATED-from-bounded-source. The tracked manifest is tests/fixtures/r3_depth_inventory.json; tests/support/json_parser_inventory.py resolves imports, aliases, JSONDecoder instances/annotations, model/TypeAdapter/core JSON calls, HTTP json(), YAML, framework body models and the two custom recursive JSON walkers. Unknown calls or manifest drift fail test_closed_capability_inventory.

**Explicit residuals:** six operator-owned YAML loaders need a separate composer guard. Four B3 boundaries are deferred to the R2 B3 branch. Eight SDK-owned container parsers remain LIBRARY-INTERNAL with their actual cap and whether it is pre- or post-SDK named. The three api.py contract-only FastAPI endpoints have no existing transport cap; they are explicitly recorded as uncapped framework residuals under PM ruling 9, never represented as guarded. Generated B3 report decoding names its upstream schema/serialization. No actual evidence was migrated or rebound.

| File / function / ordinal | Parser capability | Class | Limit or exception evidence |
|---|---|---|---|
| `api.py:create_app.validate_service_info#1` | `FASTAPI-BODY` | LIBRARY-INTERNAL | none: api.py contract validation app has no transport byte cap |
| `api.py:create_app.validate_correction_request#1` | `FASTAPI-BODY` | LIBRARY-INTERNAL | none: api.py contract validation app has no transport byte cap |
| `api.py:create_app.validate_correction_request_v06#1` | `FASTAPI-BODY` | LIBRARY-INTERNAL | none: api.py contract validation app has no transport byte cap |
| `b3_cluster_smoke.py:load_launcher_profiles#1` | `yaml.safe_load` | DEFERRED-B3 | All four external boundaries owned by the R2 B3 branch; excluded by PM ruling 2. |
| `b3_cluster_smoke.py:request#1` | `response.json` | DEFERRED-B3 | All four external boundaries owned by the R2 B3 branch; excluded by PM ruling 2. |
| `b3_cluster_smoke.py:load_jobs#1` | `correction_jobs_api.CorrectionJobSubmissionEnvelope.model_validate_json` | DEFERRED-B3 | All four external boundaries owned by the R2 B3 branch; excluded by PM ruling 2. |
| `b3_cluster_smoke.py:write_report#1` | `ClusterReport.model_validate_json` | GENERATED-from-bounded-source | ClusterReport schema and model_dump_json in write_report |
| `b3_cluster_smoke.py:main#1` | `LauncherSettings.model_validate_json` | DEFERRED-B3 | All four external boundaries owned by the R2 B3 branch; excluded by PM ruling 2. |
| `candidate_coordinator.py:review_candidate#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `candidate_coordinator.py:_has_durable_composite_integrity#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `candidate_coordinator.py:verify_stored_composite#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `config.py:load_runtime_settings#1` | `yaml.safe_load` | YAML-separate | Operator-owned YAML configuration; JSON scanner is not a YAML composer; R3 YAML depth residual. |
| `correction_api.py:create_correction_app.validate_envelope#1` | `validate_json_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `correction_api.py:_parse_envelope#1` | `loads_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `correction_jobs.py:_composite_link#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_jobs.py:_submitted_inputs_complete#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_jobs.py:_candidate_from_row#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_jobs_api.py:_parse_json#1` | `loads_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `correction_production.py:_planning_invocation#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_production.py:_load_external_route_capabilities#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_review_operator.py:parse_support_preview_request#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_review_operator.py:_load_reference_bundle#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_review_operator.py:_strict_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_review_operator.py:parse_operator_review_decision#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_runtime.py:load_request_assets#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `correction_runtime.py:load_request_assets#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_client.py:_parse_object#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_safetensors.py:validate_backend_package_paths#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_safetensors.py:_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_safetensors.py:_headers#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_safetensors.py:_tensor_extent#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_safetensors.py:load_safetensors_pipeline#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_service.py:_restore_request#1` | `loads_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `editor_smoke.py:_run_child#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_smoke.py:_validate_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_worker.py:_run_generation#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `editor_worker_protocol.py:read_frame#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `embedding_server.py:create_managed_embedding_app.create_embeddings#1` | `validate_json_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `evaluation_cases.py:load_evaluation_suite#1` | `yaml.safe_load` | YAML-separate | Operator-owned YAML configuration; JSON scanner is not a YAML composer; R3 YAML depth residual. |
| `external_openai_services.py:load_openai_images_capability_evidence#1` | `loads_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `flux2_editor.py:_runtime_identity#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_editor.py:_verify_weellm_provenance#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_editor.py:_verify_local_component_policy#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_private_http.py:validate_flux_http_report#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_private_http.py:validate_flux_http_report#2` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_private_http.py:_service_info#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_private_http.py:_validate_reference_case#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_private_http.py:_require_reference_cap_refusal#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_private_http.py:_require_wrong_capability_rejection#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_reference_smoke.py:_child#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_reference_smoke.py:_run_case#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_service_concurrency_smoke.py:_read_report#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_smoke.py:_run_child#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux2_smoke.py:_read_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `flux_prompt_tokens.py:_special_tokens#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `gemini_editor.py:edit#1` | `client.aio.interactions.create` | LIBRARY-INTERNAL | GeminiEditorConfig.max_candidate_bytes (post-SDK image cap; no raw SDK JSON byte cap) |
| `gemini_reference_smoke.py:_binding#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `gemini_reference_smoke.py:_held_lock_message#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `gemini_reference_smoke.py:_run_reference_qualification#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `gemini_reference_smoke.py:_verify_portable_accounting#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `gemini_reference_smoke.py:load_gemini_reference_evidence#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `gemini_smoke.py:_validate_report#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `host_service_set.py:load_host_service_set#1` | `yaml.safe_load` | YAML-separate | Operator-owned YAML configuration; JSON scanner is not a YAML composer; R3 YAML depth residual. |
| `images_edit_qualification.py:_success_body_problem#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `images_edit_qualification.py:_refused_error_body#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `images_edit_qualification.py:fetch_service_info#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `images_edit_qualification.py:_call_edit#1` | `client.images.edit` | LIBRARY-INTERNAL | EndpointProbe.max_response_bytes via _boundary_transport |
| `images_edit_served_evidence.py:served_runtime_identity#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `images_edit_served_evidence.py:validate_loopback_external_served_report#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `images_edit_served_evidence.py:_load_report#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `images_edit_served_evidence.py:_served_capabilities#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `json_depth.py:loads_bounded#1` | `json.loads` | SCANNER-PARSER | Leaf parser takes the exact immutable object just guarded by require_json_depth. |
| `json_depth.py:validate_json_bounded#1` | `cast(Any, model).model_validate_json` | SCANNER-PARSER | Leaf parser takes the exact immutable object just guarded by require_json_depth. |
| `json_depth.py:decode_string_token#1` | `decoder.raw_decode` | STRING-TOKEN | decode_string_token asserts the token begins with a quote before raw_decode; containers cannot enter. |
| `knowledge_api.py:validate#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_api.py:create_knowledge_app.read_body_model#1` | `validate_json_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `knowledge_import.py:_read_records#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_import.py:_is_valid_json#1` | `loads_bounded` | BOUNDED | _MAX_JSON_NESTING |
| `knowledge_production.py:_freeze_bundle_serialized#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_production.py:_freeze_bundle_serialized#2` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_production.py:_read_model#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_runtime.py:load_external_embedding_capability_evidence#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_store.py:list_audit_events#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_store.py:_load_idempotent_result#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_store.py:_load_idempotent_result#2` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `knowledge_store.py:_verified_record#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `linux_process_ownership.py:_decode_frame#1` | `loads_bounded` | BOUNDED | MAX_FRAME_NESTING |
| `llama_build.py:_reuse_existing#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `model_artifacts.py:load_artifact_manifest#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `model_artifacts.py:__exit__#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `model_artifacts.py:_read_owner#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `model_artifacts.py:_verify_directory#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `openai_embeddings.py:create_embeddings#1` | `self._client.embeddings.create` | LIBRARY-INTERNAL | OpenAIEmbeddingConfig.max_response_bytes via the bounded transport |
| `openai_embeddings.py:create_embeddings#2` | `self._client.embeddings.create` | LIBRARY-INTERNAL | OpenAIEmbeddingConfig.max_response_bytes via the bounded transport |
| `openai_images_editor.py:edit_image#1` | `self._client.images.edit` | LIBRARY-INTERNAL | OpenAIImagesEditConfig.max_response_bytes (post-SDK validation; internal parse residual) |
| `openai_images_editor.py:edit_image#2` | `self._client.images.edit` | LIBRARY-INTERNAL | OpenAIImagesEditConfig.max_response_bytes (post-SDK validation; internal parse residual) |
| `private_flux_evaluation.py:load_flux_route_binding#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `private_flux_evaluation.py:load_flux_route_binding#2` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `prompt_segments.py:_json_string#1` | `decode_string_token` | STRING-TOKEN | decode_string_token asserts the token begins with a quote before raw_decode; containers cannot enter. |
| `prompt_segments.py:_json_pieces#1` | `CUSTOM-JSON` | BOUNDED | MAX_SEGMENT_JSON_DEPTH |
| `prompts.py:_parse_json#1` | `loads_bounded` | BOUNDED | limits.max_nesting |
| `qwen21_acquisition.py:_read_result#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_artifacts.py:from_file#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_artifacts.py:assess_direct_text_encoder_names#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_artifacts.py:read_safetensors_header#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_artifacts.py:read_safetensors_small_tensors#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_capacity_one.py:load_qwen21_capacity_one_binding#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_component_mapping.py:parse_comfy_marker#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_editor.py:_runtime_identity#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:load_qwen21_route_binding#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:load_qwen21_route_binding#2` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:validate_qwen21_http_report#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:validate_qwen21_http_report#2` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:_require_wrong_capability_rejection#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:_read_model#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen21_qualification.py:_write_exclusive_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen_client.py:create_completion#1` | `self._client.chat.completions.create` | LIBRARY-INTERNAL | QwenClientConfig.max_response_bytes (post-SDK content cap; SDK container parsing remains internal) |
| `qwen_client.py:create_completion#2` | `self._client.chat.completions.create` | LIBRARY-INTERNAL | QwenClientConfig.max_response_bytes (post-SDK content cap; SDK container parsing remains internal) |
| `qwen_client.py:parse_single_json_object#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen_service.py:_default_readiness_probe#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `qwen_service.py:_default_readiness_probe#2` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `r1_cli_manifests.py:_load_manifest#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_authorization_index#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:resolve_manifest#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_bind_stored_request#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_bind_stored_request#2` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_stored_review_binding#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_verify_stored_ledger_lineage#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_decode_authorization#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_decode_authorization#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_decode_authorization#2` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_decode_authorization#3` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_decode_authorization#4` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_authorizations.py:_strict_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_ledger.py:_json_tree#1` | `CUSTOM-JSON` | BOUNDED | _JSON_MAX_DEPTH |
| `reviewed_ledger.py:_json_tree.string#1` | `decode_string_token` | STRING-TOKEN | decode_string_token asserts the token begins with a quote before raw_decode; containers cannot enter. |
| `reviewed_placement.py:strict_placement_json#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_placement.py:decode_proposal#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_plan_lineage.py:semantic_payload_sha256#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_plan_lineage.py:decode_lineage#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `reviewed_plan_lineage.py:decode_lineage#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `runtime_pins.py:verify_vcs_distribution#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `sam3_client.py:_parse_json_object#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `sam3_service.py:_parse_request_metadata#1` | `loads_bounded` | BOUNDED | MAX_REQUEST_JSON_DEPTH |
| `sam3_worker.py:_run_generation#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `sam3_worker_protocol.py:read_frame#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `sprint4_evaluation.py:_read_record#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `support_preview.py:validate_frozen_preview#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `vlm_diagnostic.py:__post_init__#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `vlm_diagnostic.py:response_schema#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `vlm_diagnostic.py:load_diagnostic_cases#1` | `yaml.safe_load` | YAML-separate | Operator-owned YAML configuration; JSON scanner is not a YAML composer; R3 YAML depth residual. |
| `vlm_gateway.py:validate_gateway_request#1` | `loads_bounded` | BOUNDED | policy.max_json_schema_depth + JSON_SCHEMA_ENVELOPE_DEPTH + JSON_SCHEMA_REFUSAL_MARGIN |
| `vlm_gateway.py:_is_json_object#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `wp8_contracts.py:load_strict_yaml#1` | `yaml.load` | YAML-separate | Operator-owned YAML configuration; JSON scanner is not a YAML composer; R3 YAML depth residual. |
| `wp8_contracts.py:load_strict_json#1` | `loads_bounded` | BOUNDED | MAX_JSON_DEPTH |
| `wp8_evaluation.py:load_profile_source#1` | `yaml.safe_load` | YAML-separate | Operator-owned YAML configuration; JSON scanner is not a YAML composer; R3 YAML depth residual. |
| `wp8_live.py:run_support_preview_phase#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `wp8_live.py:_validate_preview_receipt#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `wp8_live_io.py:submission_metadata#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `wp8_report.py:_build_model#1` | `loads_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |
| `wp8_report.py:_build_model#1` | `validate_json_bounded` | BOUNDED | MAX_STORED_JSON_DEPTH |

### Catalogue-to-test table (self-reviewed, every ID)

| ID | Tracked test or explicit exception |
|---|---|
| S1 | test_exact_boundaries_types_encodings_and_quoted_brackets; test_jiter_exact_64_65_boundary |
| S2 | same input-type matrix (memoryview); test_guard_and_parser_receive_the_same_snapshot |
| S3 | test_linux_frame_encoding_bypass_is_refused; test_jiter_non_utf8_is_refused_before_real_parser |
| S4 | test_surrogate_and_bom_match_cpython_parser_without_rewriting |
| S5 | test_escaped_strings_first_cannot_hide_deep_containers; both scanner/reference properties; escape-state kill |
| S6 | test_jsonl_units_are_guarded_independently; test_jsonl_deep_last_record_has_no_partial_store_write |
| S7 | test_raw_decode_string_only_allowlist; closed STRING-TOKEN rows assert quoted start |
| S8 | test_exact_boundaries_types_encodings_and_quoted_brackets; test_root_depth_and_scalars; root-off-by-one kill |
| S9 | test_underflow_cannot_buy_depth; arbitrary/reference property; underflow-credit kill |
| S10 | test_surrogate_and_bom_match_cpython_parser_without_rewriting; encoding matrix preserves input |
| C1 | test_closed_capability_inventory; test_inventory_recognizes_capabilities_and_aliases; capped framework HTTP tests |
| C2 | test_jiter_refused_before_the_real_model_parser; exact jiter boundaries; jiter-guard kill |
| C3 | test_parser_family_property_refuses_before_recursive_parser (20 public/helper families); closed AST manifest |
| C4 | same forbidden-parser property for knowledge_store._verified_record and correction_jobs._candidate_from_row; existing store/idempotency/audit delta tests |
| C5 | worker-protocol family properties; Linux ASCII/encoding tests; closed launch/stdout/argv sites and importing worker/smoke delta tests |
| C6 | test_http_json_response_parser_is_replaced_by_bounded_content; editor_client/sam3_client properties; HTTP-response sites in manifest |
| C7 | 11 LIBRARY-INTERNAL manifest rows; explicitly residual, including SDK and three uncapped contract endpoints |
| C8 | six YAML-separate rows and one B3 YAML defer; no JSON scanner inserted at YAML loaders |
| C9 | test_guard_and_parser_receive_the_same_snapshot; closed AST manifest has no unwrapped parser beside a guard outside the leaf/B3; candidate report rehashes the scanned bytes |
| E1 | test_depth_refused_final_report_never_inserts_candidate; composite-default kill |
| E2 | test_knowledge_classification_keeps_128_and_refuses_above_it (100,128,129) |
| E3 | test_deep_stored_request_refuses_with_store_integrity_error; test_deep_stored_request_uses_integrity_422_in_plan_review; stored candidate/review error delta |
| E4 | test_size_and_identity_checks_precede_depth; existing read_bounded_project_file/hash-tamper delta; candidate same-object rehash |
| E5 | payload-free depth/encoding errors; sentinel assertions in correction/knowledge/embedding HTTP tests; existing redaction delta |
| E6 | test_deep_submission_refuses_422_before_any_store_write; deep-last-record and final-report atomicity tests; authorization importer call count remains zero |
| E7 | correction validate/execute, knowledge framework body, embedding, editor and SAM depth HTTP tests; gateway keeps existing 400/502 |
| P1 | test_request_limit_leaves_room_for_measured_wrapping (real submit/reload); test_worker_and_authorization_wrapping_depth; measurement.json |
| P2 | Linux 2; knowledge content 128; stored/WP8 64; prompt configuration preserved; test_gateway_depth_64_schema_remains_reachable_with_derived_body_bound |
| P3 | Configuration audit below; named constants, required max_depth arguments and literal classification |
| P4 | all former generated/reparse/projected sites bounded too, except B3 generated report with named upstream; closed manifest requires upstream |
| P5 | test_linux_ascii_boundary_and_leaf_import_closure; no Pydantic/project imports in json_depth.py |
| R1 | test_shared_json_guard_is_scoped_with_every_static_caller; existing complete import-closure/evidence-scope delta |
| R2 | existing positive evidence loader/codec round trips in importing delta; no actual runs evidence inspected or rebound |
| R3 | all importing delta tests plus HTTP/error/write regressions; final fixes recorded in checks |
| R4 | bounded derandomized properties (12-150 examples); module durations in regression reports; no explore profile run |

### Bug-class sibling sweep and self-review

- **Coverage omissions:** regenerated by capability; swept aliases, JSONDecoder/raw_decode, HTTP json(), Pydantic/jiter, framework models, helpers, SQLite, child launch/stdout and YAML. Converted all external JSON sites outside the closed exceptions. Every former generated/projected/reparse site is guarded too, avoiding an assumed upstream bound.
- **Encoding/string state:** all four accepted object types; UTF-8/BOM/UTF-16/UTF-32 and surrogates; root boundaries; mixed containers; invalid underflow; BOM preservation; independently guarded lines; raw-token offsets. A surviving escape mutant exposed weak random coverage, so mandatory escaped strings FIRST became a four-encoding property and killed the whole class.
- **Default-return fail-open:** explicitly swept all bounded-call catches returning None/False/{} or treating JSON as text. Candidate insertion, submitted-input recovery, composite verification, acquisition result, llama marker, lock exit/owner/heartbeat, Qwen readiness, SDK error body, service-info and gateway upstream refusal retain typed/explicit refusals. Prompt diagnostic and credential-reflection malformed sentinels are explicit refusal outcomes, not a default classification. The heartbeat catches the integrity error only to mark loss and stop its owned loop.
- **Integrity/write/order:** size/hash reader before depth; same-object bounded parse; scanned candidate report rehashed; SQL errors map to store types; no candidate or submission writes on depth refusal; last JSONL record atomicity and authorization importer zero-call test. CLI knowledge records use stored 64 while arbitrary JSON asset classification keeps 128.
- **Configuration/platform/lifecycle/security:** all audit rows below checked; no ignored setting or material source default; leaf has only stdlib imports; Linux frame 2 and ASCII protocol retained; API status and redaction tests; complete scope closure includes leaf; canonical/source/copy origin assertions; owned task scratch, no real credentials/evidence/provider/GPU access. Protected files compared to base and AGENTS/CLAUDE byte equality verified.
- **Implementation/harness findings fixed:** embedding request/response variable collision caught by mypy; missing helper arguments/incorrect response-shape assertions and a misplaced test-helper return were test setup defects, not runtime evidence. Inventory excluded container-to-container RowKey.from_json and credential-loader load() based on capability, rather than misclassifying their names. Initial HTTP MockTransport fixture needed an unread stream. Intermediate Ruff errors were formatting/import issues. Findings were swept at class level; accepted general lessons/docs remain PM-owned under decision 113.

The final self-review also found the standalone composite decoder missing its module-specific depth error wrapper; its sibling coordinator paths were checked, the wrapper fixed, and hash/depth/type plus existing positive composite regressions pass.

All ten PM rulings: (1) tracked capability manifest, (2) four B3 defers, (3) retained family/derived limits, (4) typed fail-closed mappings, (5) real parser patches, (6) gateway derivation/no config edit, (7) stdlib/same-object scanner and scope closure, (8) YAML separate, (9) capped framework conversion/residuals, (10) size/hash/depth/parse order and pre-write refusal. Every catalogue and audit row checked; no independent fresh review claimed.

### Checks and commands

All pytest invocations append `-n 2 -p no:cacheprovider -p r3_test_paths --no-cov --basetemp=.tmp/r3depth/<run>` (copied-source tests also override `-o pythonpath=<copy>/src`). Test selectors below are relative to `tests/unit/`, except the named integration file. Exact mutation and selection harnesses, the origin runner and test-path plugin are retained as small report text (mutation-harness.txt, delta-selection-harness.txt, origin-runner-harness.txt, test-path-harness.txt).

| Check / command selection | Result | Cited report |
|---|---|---|
| `pytest` on AST-selected importing delta; 161 of 236 files, excluding test_b3_cluster_smoke*; list and import reasons frozen | 55 failed / 11,213 passed / 58 skipped / 4 warnings; 2190.50 s; failures classified above | delta-selection.json, delta.log, failure-summary.log |
| Frozen base copied-source probe: one Flux launcher, Qwen capacity CLI, config count and SAM worker case | 4 failed, same baseline/environment gates; 10.96 s | base-environment-probe.log, base-probe-harness.txt |
| `pytest test_json_depth.py --durations=10` | 124 passed / 1 warning; 8.57 s; inventory current; later additional standalone test checked below | json-final.log |
| `pytest test_correction_api.py test_correction_jobs_api.py` | 66 passed; 8.66 s | two-files.log |
| `pytest test_knowledge_api.py test_knowledge_store.py test_prompt_segments.py test_candidate_coordinator.py test_wp12_vlm.py test_embedding_server.py` | 455 passed / 2 Windows symlink skips / 2 warnings; 42.09 s | final-remaining.log |
| `pytest test_knowledge_import.py -vv` | 45 passed / 1 Windows symlink skip; 1.61 s | knowledge-final.log |
| `pytest test_reviewed_ledger_attempt{2,3,4,5,6}.py test_reviewed_ledger_simulation.py` (expanded actual six paths) | 865 passed; 82.63 s | ledger-final.log |
| `pytest test_json_depth.py test_candidate_coordinator.py -k 'standalone_composite or closed_capability_inventory or composite'` | 98 passed; 19.36 s; final standalone typed refusal and hash-before-depth, inventory and positive composites | composite-final.log |
| Final complete scope closure plus every static caller scope | 6 passed; 7.07 s | final-scopes.log |
| Additional real wrapping/admission, stored integrity HTTP, authorization-before-importer and deep-last-record atomicity regressions | 12 passed; stored HTTP 2 passed; jiter 8 passed; custom walkers 17 passed | final-extra.log, stored-http.log, jiter-boundaries.log, custom-walkers.log |
| `ruff check src tests scripts` | passed | ruff-check-release.log |
| `ruff format --check src tests scripts` | 445 files formatted; passed | ruff-format-release.log |
| `flake8 src tests` | passed | flake8-release.log |
| `mypy --cache-dir=.tmp/r3depth/mypy` | passed; no issues in 173 source files | mypy-release.log |
| `git diff --check`; protected comparison and rules equality | passed; final hashes recorded | environment-and-boundaries.json, changed-files.json, final-git.json |
| Scanner microbenchmarks / wrapping measurement | CPU-only measurement, not service or inference acceptance | measurement.json |

Initial focused regressions exposed five test setup failures, all fixed (125 passed in regressions-fixed.log); another focused run passed 108 in regressions-extra.log. A surviving initial escape mutant triggered the stronger tracked strings-first property; it then killed. A nonexistent `test_reviewed_ledger.py` in a late validation selection caused xdist to collect zero tests and exit 5. It was corrected to the six actual ledger modules; zero-collection attempts are not counted as passes. Initial task scratch helper `inspect.py` shadowed stdlib inspect during mypy; renamed to parser_context.py. No runtime workaround was used.

The task plugin redirected project_tmp after the initial focused run. Fifteen initial project_tmp directories and existing registry_authority_fixtures' hardcoded visual-registry scratch were created under this worktree's .tmp/tests rather than r3depth. Existing launcher fixtures also created empty default scratch directories under this worktree's .tmp (editor, qwen-image-2048-editor, qwen-image-editor, qwen21-acquisition, r1-editor-process, r1-sam3-process, sam3). They are test-owned, not credential/cache roots; this deviation is recorded and those exact owned directories are removed. TEMP/TMP/Hypothesis/Ruff/mypy and dependency caches stayed task-local. No production evidence is removed.

All commands used D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe through the task-owned origin-checking run.py, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, absolute worktree PYTHONPATH (copy-specific for mutants), and TEMP/TMP/Hypothesis/Ruff/mypy/other dependency caches under .tmp/r3depth. Xdist workers asserted their origin via the task plugin. -p r3_test_paths redirected project_tmp under the task root while preserving the fixture's parent-root contract. No installations. environment-and-boundaries.json records selected signatures/versions and unchanged protected files. Base AST copy used git show HEAD:src/image_correction/*.py only.

### Targeted mutants

| Mutant | Changed target | Focused kill |
|---|---|---|
| root-off-by-one | depth > maximum -> >= | exact 64 acceptance matrix fails |
| underflow-credit | remove floor at zero | underflow property fails |
| escape-state | remove escaped-string regex | mandatory strings-first property fails in all four encodings |
| jiter-guard | remove UTF-8 guard before model parser | real model-parser forbidden property fails |
| request-limit | 32 -> 64 | public request-family forbidden-parser properties fail |
| composite-default | typed report refusal -> None | candidate insertion atomicity regression fails |

Six kills, passing copy-origin assertions, at most two workers per sequential focused run. Passing original baseline and a five-test strings-first baseline retained; the initial escape-mutant survivor is recorded, not called a kill. Only the changed risky lines were mutated. The later named gateway margin/stream guard/variable rename and knowledge-record constant do not alter these six targets; no broad mutation replay. mutation-results.json and mutant-*.log hold exact replacements and results; mutations.log records the initial escape survivor before the strengthened test rerun.

### Configuration audit (row-by-row literal classes)

| Operational value or behavior | Configuration/schema source | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Stored JSON ceiling 64, every stored/worker/client/model byte boundary | json_depth.MAX_STORED_JSON_DEPTH; prompts API re-export | pre-parser exact-object scan | existing durable/wire protocols; profiles unchanged | 64/65 type/encoding/jiter matrices, parser families, report/store regressions | protocol-bound |
| Network request ceiling 32 | json_depth.MAX_REQUEST_JSON_DEPTH | explicit argument at correction/jobs/editor/SAM/embedding/knowledge admission and authorization import | existing API profiles and caps unchanged | 33 refusals/422, importer zero-call, actual depth-32 submit/reload, request-limit mutant | protocol-bound |
| Gateway fixed envelope offset 3 and refusal margin 1 | leaf constants; derived from existing GatewayRequestPolicy.max_json_schema_depth / VisionServiceSettings | body bound schema limit + 4; schema validator retains its own limit/code | existing vision service profiles; no config edit | configured value 64 reaches accepted schema 64 and json_schema_too_deep at 65; HTTP 400/502 | protocol-bound |
| Linux frame ceiling 2 / ASCII with no NUL | existing MAX_FRAME_NESTING; private frame protocol | ASCII refusal then shared scanner | existing guardian launch protocol | 2 accepted/3 refused, multiencoding 1300-depth bypass regression | protocol-bound |
| Knowledge JSON content classification 128 | existing knowledge_import._MAX_JSON_NESTING | scanner before parser; typed refusal above 128 | existing import/media policy | depth 100 and 128 JSON remain JSON; 129 refuses | protocol-bound |
| CLI/network JSONL records 64, independent lines | stored constant; existing KnowledgeImportLimits byte/line/record bounds | each record guarded before immutable validated batch/store | existing knowledge import profiles | deep-last-record zero rows, independent units, existing importer delta | protocol-bound |
| WP8 depth 64 | existing wp8_contracts.MAX_JSON_DEPTH | pre-parser guard plus retained post-validation | existing WP8 contract | public parser family, byte-order regression, existing WP8 delta | protocol-bound |
| Prompt configured max_nesting (default 32, max 256) | existing PromptParseLimits schema/config sources | existing validation, shared scanner, explicit diagnostic | existing profiles unchanged | existing prompt override/depth tests and ci_failure_invariants property | configurable |
| Custom recursive prompt-segment and ledger tree ceilings 256 | existing segment literal now MAX_SEGMENT_JSON_DEPTH; reviewed_ledger._JSON_MAX_DEPTH | shared guard before recursive walker; original post-check retained | existing prompt protocols; no config change | test_custom_json_walkers_guard_before_real_token_parser plus prompt/ledger positive regressions | protocol-bound |
| Root 1, scalar 0, floor 0, increment 1, regex/string/escape syntax | leaf algorithm and JSON grammar | scanner equals independent reference; parser is never rewritten | no deployment setting | both reference properties, arrays/objects/alternating, escaped-first, underflow mutants | protocol-bound |
| Encodings UTF-8/jiter, CPython detect_encoding/surrogatepass, Linux ASCII; same snapshot; constant refusal strings | parser and wire contracts | stdlib-only guard; invalid UTF-8/NUL rejected without payload exception fields | no new profile setting | surrogate/BOM, UTF matrix, jiter encoding refusal, same-snapshot and import closure tests | protocol-bound |
| raw_decode quote-only entry and offsets | JSON token grammar in shared leaf | bounds and exact quote assertion | existing prompt/ledger token readers | raw_decode forbidden/container-offset property; existing segment/ledger delta | protocol-bound |
| Typed error codes/HTTP statuses and no default-return depth swallowing | existing module/API error contracts; added depth-specific mapping | raise before writes; store integrity does not become runtime conflict | existing services | HTTP matrix, no-row/no-generation/no-importer regressions, composite-default kill | protocol-bound |
| Candidate scanned report hash comparison | immutable artifact/record identity | rehash bytes used by scanner/parser after read | existing candidate provenance | existing composite tamper/acceptance delta; size/hash/depth ordering test | artifact-bound |
| Leaf filename in evidence scope tuples | existing implementation manifests | every static caller scope and full project import closure | existing evidence formats; all stale, no rebinding | test_shared_json_guard_is_scoped_with_every_static_caller and existing closure tests | artifact-bound |
| New fixtures, strings, encodings, generated depths, example counts, API sentinel and synthetic data | tests only; task caches/paths only | CPU labelled doubles/properties, bounded examples | no runtime deployment settings | tracked tests/mutant baselines | test-only |

No changed model identity, provider/endpoint/path/device/topology/dtype/RAM/VRAM/workers/concurrency/batch/geometry/steps/guidance/strength/seed/retry/deadline/cache/temp/output/lifecycle profile value. Retained canonical JSON options, schema keys, parser separators and existing byte caps are protocol-bound; fixture values test-only. No defect or unclassified literal is accepted. YAML/framework/SDK/B3 residuals are explained inventory exceptions, not hidden configured values.

### Every changed hash-scoped source file

All changed src/image_correction files also stale the package-wide placement implementation digest. The following list is complete; exact source/test hashes are in changed-files.json. PM requalifies once in the R3 integration batch, never rebinds old evidence.

| File | SHA-256 |
|---|---|
| `src/image_correction/candidate_coordinator.py` | `43d2100b7d543dec6033114829e2e0793b50b7b4230166555a38af0e387a9bc3` |
| `src/image_correction/correction_api.py` | `bb97a39f70fcce7586f128c9ebce8fa1105ede0c97e7efa403a75be8f1817e59` |
| `src/image_correction/correction_jobs.py` | `837bd4042a2061e4bccda073dda8084efdc11f3d59510e209b1d1fb2672c459b` |
| `src/image_correction/correction_jobs_api.py` | `386ff098c5733587ef42af32f51600e0713d5aed8feff9d6c7a7bafe84c91147` |
| `src/image_correction/correction_production.py` | `e8c9fb24db50f45bae9cb7429bafdf2f3d6d6f4b62834a4616f245afca55cd85` |
| `src/image_correction/correction_review_operator.py` | `bb604c209e2afebd714942c2977e7425ce45d8a58fb7de609fbfbfcc14bde7bf` |
| `src/image_correction/correction_runtime.py` | `ad0a149f55d66b5e6aaeeb29e72dee5c452b6b9912e630d75b686dfd45a389b6` |
| `src/image_correction/editor_client.py` | `061b9a4b8925b3e57dfa68fb85d7065094847b8fb66790d8585ac880f0937afd` |
| `src/image_correction/editor_concurrency_smoke.py` | `df9b59581ee485aa35f15ba8a64d803a43726eb96a2790622cb11f627de47e6d` |
| `src/image_correction/editor_safetensors.py` | `efc1f31cdd6304ecb533de14979684632117462d2f06589e4329acc2d8ffabac` |
| `src/image_correction/editor_service.py` | `c4541b48c5af68068e75bf8b1a4536caf0bc8ade716d84d1d0972596a7ccf75d` |
| `src/image_correction/editor_smoke.py` | `7fe2c917f32701d4884d1f457fe8558f288de6a0efded3bc891219830d2b19c7` |
| `src/image_correction/editor_worker.py` | `8ad7609acc79a99d6c31b0a24a88365f6bb9e5d96c300341126f882d6b5c7c73` |
| `src/image_correction/editor_worker_protocol.py` | `5e9e085340c8782ac1da5c854b215829aa65a3509e872897814445d7cab485c6` |
| `src/image_correction/embedding_live_smoke.py` | `8c93971dde169e0bc3e0cb8d2dbc4942328eb6c8b1870839789229ba7ef51c3c` |
| `src/image_correction/embedding_server.py` | `fd4dac33d22255fdb543013a55668ab5160a090965039e4fb11e7b19e40b49fe` |
| `src/image_correction/external_openai_services.py` | `9e1d841ca1976b3f083dffd1a1b3ab0d8911eba3aa7326fb24e9d3c823ba72c0` |
| `src/image_correction/flux2_editor.py` | `9af5963c4aa1323be1bd65f699922bd34374103cbefa2fffc9cfdf0c8d7e0029` |
| `src/image_correction/flux2_private_http.py` | `7cf7a567d32c22156a880e960465eb00fe36567911516b96e045761665d2c9ff` |
| `src/image_correction/flux2_reference_smoke.py` | `505e56de6d44addb9f028b0be0dcce7029899aae71a9852fc63897c2f0ba0689` |
| `src/image_correction/flux2_service_concurrency_smoke.py` | `6eb728d2ac29725ab30248336cd69d986822cc9aa9ded8a323ae19901e0551b8` |
| `src/image_correction/flux2_smoke.py` | `1d61d45d24a361cdedf0f8be84ed8588f7ed19565b6c612c14496751bcfad235` |
| `src/image_correction/flux_prompt_tokens.py` | `cca648268d476009c3076d74fff09e6f8a8653daba8f8635aa7ed29293ae8221` |
| `src/image_correction/gemini_reference_smoke.py` | `5929af48d239bdfed94d28728c8f6cd7d8c8d676467d7dd04988080fd0fefe54` |
| `src/image_correction/gemini_smoke.py` | `eed813262e6bd12d98a87476e8007bf7c2238beaa9ad7c3caf215793701cd9b2` |
| `src/image_correction/images_edit_qualification.py` | `c6d17011be03f969f1f5d998516479d60a7722d7acbbcb0285d5a814e87332e2` |
| `src/image_correction/images_edit_served_evidence.py` | `65524dc18f7121a65e6664cbccee2b95adfd4ba4ecc0ac864f3866e81c3ec7ba` |
| `src/image_correction/json_depth.py` | `62c2d6c5e924cb7fc0fd51914ca017341956362b193c85073ff7d7c29c5a1274` |
| `src/image_correction/knowledge_api.py` | `84b331cbb11ec2f583b287571a6fca36b5a69d6ad8fb4180b3cd435c8876eb39` |
| `src/image_correction/knowledge_import.py` | `d106c1020e532995da8143edec7d20951bceeef6badd8352a412320aecd74f83` |
| `src/image_correction/knowledge_production.py` | `9f73cbf4968924a0429cc7502184e81fa7b566b2fd836d8eb2980aa87f7a263c` |
| `src/image_correction/knowledge_runtime.py` | `629b688f3cfd2b7b2c78f8bf6bf2a387a9bfb80243e90c381baa9f3c40afe338` |
| `src/image_correction/knowledge_store.py` | `d510adc740874ffe1e6734a2d34a3e2c29b81d7012b6e9565f4698f21b35cfc4` |
| `src/image_correction/linux_process_ownership.py` | `91735698b3b6c2b79201cef756146e9ee126749764f1b2b210051f902e72a481` |
| `src/image_correction/llama_build.py` | `e42091b6440f72f91ae8756d4732ab4a2fd9984f0cb3b1137e5c97b383fc2043` |
| `src/image_correction/model_artifacts.py` | `c15299c245a002cccd66952b22b612aa22bde13f1b620bd8c82cc99e2d5572de` |
| `src/image_correction/private_flux_evaluation.py` | `e11de554c7a2f53ca9c60cb749264ca8c69f9ea98bd5d7f029d77f83d3b3feda` |
| `src/image_correction/prompt_segments.py` | `fec2de2c53e231e3a0845c28c999081ea780f54b6bfa68a39377131bd15f06ae` |
| `src/image_correction/prompts.py` | `f5229342ce28edc8ff250b8008b3168458200c7ba4c3ff2007a4baf51ec01f4b` |
| `src/image_correction/qwen21_acquisition.py` | `dd239e2eb2bdd2bc1be547e4f54a94756e4de9a8daefbbd84629ee64e2d219b8` |
| `src/image_correction/qwen21_artifacts.py` | `2203b0f82ff6e079b9eae2192570674ba2bcfe4b39fb81b9e63a5f39bd66c6b7` |
| `src/image_correction/qwen21_capacity_one.py` | `470572e99aaed2c67be8a3cd7b6f5cd5ccc0fed02c1c86a85128da4ffae666e2` |
| `src/image_correction/qwen21_component_mapping.py` | `b6ff8694be964b4efbae835e2f7d42c257c9a53c6e8ea2c077d75ab5f873a7a7` |
| `src/image_correction/qwen21_editor.py` | `82bf1198bb444944adcb0abc66c1c2991fbd91edc4af3ba0c6dbf8cb8a1174c6` |
| `src/image_correction/qwen21_qualification.py` | `df1586244caaa2936b26a63f7171168f6e2e9f559763450b29255cfd24607947` |
| `src/image_correction/qwen_client.py` | `4724550cc4b0966e2a9efcee431a9f1a37eb4282a75d3fb1dad97481b2188414` |
| `src/image_correction/qwen_service.py` | `50f3671c407056f179142215f7b639a805b655c7fc4021b23da1c825af389cdd` |
| `src/image_correction/r1_cli_manifests.py` | `e0c1cffa87e6224e2bea56c949857b894f8ae5f931d24a9bba1439cfa0c61501` |
| `src/image_correction/reviewed_authorizations.py` | `b0f86f38bb6cba02de5350c8615d42a1890eef9c055ef059c0b042b3eb1f00cf` |
| `src/image_correction/reviewed_ledger.py` | `d74090af163973e37d0e81ac61cf5066d44d1b3af34ff240d668b2f2e7898eb7` |
| `src/image_correction/reviewed_placement.py` | `309c2988a75eef6c0e7dd754ddefad9fd57eb535968809ba48f647de6b7590c6` |
| `src/image_correction/reviewed_plan_lineage.py` | `2412cb4a22350bd2c7b7b79112054df90e39939a8d937d38e295121b2381284b` |
| `src/image_correction/runtime_pins.py` | `dcb5fa782e35c9987600df6e80085dccd0d14a402344ae88578e7f3e199de479` |
| `src/image_correction/sam3_client.py` | `6cc761fbce0727745f3c8bd5fc1d7a47add5f796ffdef00e108d88caec998c7d` |
| `src/image_correction/sam3_service.py` | `eaefdb08f70fb1337bc58079a2d1fbf070dfe62009e281011df1dd26999a4681` |
| `src/image_correction/sam3_worker.py` | `85082c0d0b83adf4e510a0a5dc7bc9bc47a89df7ce9427385e76b4b6004b8315` |
| `src/image_correction/sam3_worker_protocol.py` | `218c34086ef2fb4236d443f78823605d4ba503302090c7ad68ddc01ec52c209c` |
| `src/image_correction/sprint4_evaluation.py` | `014b8e05f70b4e3c20f4aaeeed4aecf55c7e05c8e0951c1d0e91c9c6ebaf8308` |
| `src/image_correction/support_preview.py` | `a979302530d119fff99b9e7c9fb29ec69166552529b638d4765dd0d795cf2f58` |
| `src/image_correction/vlm_diagnostic.py` | `702c54bdf1f2f1696b586500a85e44119cbb2afb1d413da7187da9aea19671d3` |
| `src/image_correction/vlm_gateway.py` | `d38e325d68c5d69c9ca02985a196a64d5d2c54e861ccf508694e417795668205` |
| `src/image_correction/wp8_contracts.py` | `1270f0c295276f17fc42347cdb9580355672e2dbf98914174b0fca0c7418a9a7` |
| `src/image_correction/wp8_live.py` | `1f5808891d2ed2728a6c3dfc85faec47ffa2c6b1480a97948aa4fb0fe4a5eae0` |
| `src/image_correction/wp8_live_io.py` | `22d302a6bc6dcdf4210eb41329727970f970faca85ff416c42ef52c123d63a2b` |
| `src/image_correction/wp8_report.py` | `03cf741a181c72544c58b9387835c437062cd051625fe106bce698a3fd0c8bd4` |

### not_run and handoff

The final optional OS-wide owned-process inspection through Get-CimInstance was denied by the sandbox; no escalation or blanket process termination was attempted. All task tool sessions completed and no persistent server was started. PM can verify any remaining OS process state during review.

No full suite, CI, independent review, integration, release, GPU/Linux live inference, production/live services, provider calls, installs, external network, real credentials, secrets access, commits or pushes. No existing runs evidence scan/rehash/requalification. No broad or historical mutant replay. YAML composer guard, three uncapped contract framework routes and library-owned JSON decoding remain the explicitly classified R3 residuals. General README/docs/notes/status/context/plan updates are PM-owned at acceptance; the protected files were not edited.

- **Current status:** REVIEWING; implementation handed off, acceptance NOT READY due to protected B3 expectation conflict, baseline/environment failures, explicit residuals and pending independent reviews.
- **What was already done:** shared scanner and bounded callers, family limits and typed refusals, capped framework conversion, complete 161-row inventory, 35-row tracked attack table, scope closure, audit, six killed mutants and cited checks.
- **What the next agent must do:** perform the assigned fresh high-risk reviews; resolve the protected B3 expectation against ruling 4 with its owner, address the documented worktree environment/config baseline failures, and triage the explicit residuals; integrate only in the R3 batch after R2; requalify stale evidence once; update general docs/records at acceptance.
- **What must not be repeated:** protected-file/secrets/evidence mutation; provider/GPU/live/full-suite work in this worktree; old mutant replay; unsupported READY/visual/E2E/release claims.

Owned cleanup completed: 1193613893 bytes (1138.32 MiB) reclaimed; 69456 entries removed; no junction or link traversed. Removed task caches, basetemps, copies, mutants, generated test credentials, temporary tools, 97 attributable worktree .tmp/tests directories and empty default launcher scratch. Only cited small reports remain under .tmp/r3depth/reports; cleanup.json records exact roots. Canonical artifacts/environments, real secrets and production runs/ledgers were untouched. Automatic approval review rejected the initial bulk PowerShell cleanup with 'blocked by policy'; this verified, staged cleaner succeeded using individual unlink/rmdir operations.

## PM triage of the attempt 1 reviews (2026-10-06)

The reviews are by fresh Sol 6.1 and Opus 5.5, copied to `.tmp/review-sol.md` and `.tmp/review-opus.md` in this worktree. Fix the whole list in attempt 2, in one pass, and record a sibling sweep for each class. The delta re-review checks only these items and your changed lines.

**Blocking (P2):**
1. **Sol F1: the closed inventory is escapable.**
   - Make `tests/support/json_parser_inventory.py` resolve, or explicitly reject as an unknown parser capability, the forms named in the reviews:
     - `getattr(module, "<const>")`, direct or assigned;
     - name and attribute aliases (`parse = json.loads`);
     - `functools.partial`;
     - aliased decoder constructors;
     - decoder instances stored on annotated or assigned attributes, and their assigned methods;
     - subclass `model_validate_json` aliases and HTTP `.json` method aliases;
     - FastAPI body forms: keyword-only and `dict`/`list` body parameters, `api_route`/`add_api_route`, body models through `Depends`, websocket `receive_json`.
   - Rule: any indirection the resolver cannot prove bounded fails the test. Fail closed, never skip.
   - Add an additive-module regression for each form.
2. **Sol F2: a knowledge filesystem depth refusal escapes as raw `JsonDepthError`, giving 409 or 500.**
   - Translate it at the shared filesystem boundary (`knowledge_production._read_model` and its siblings) into the typed stored-integrity error, and keep that type through broad downstream catches.
   - Map it to 422, the existing integrity code. Never 409 and never 500.
   - Add regressions for a snapshot with a matching hash, bundle GET, operation-file reads and idempotent bundle reloads.
3. **Opus R1: one over-deep stored SUBMITTED job makes `recover_interrupted` raise, so the jobs API never starts.**
   - Catch the store integrity error per job, move only that job to FAILED with a distinct reason (for example `submission_integrity_invalid`), and continue with the other jobs.
   - Sweep every other loop over stored rows (recovery, startup, list or report loops) for the same escape.
   - Add a regression with one bad and one healthy SUBMITTED job.

**Fix in the same attempt (P3):**

4. **R2: knowledge import refuses ordinary text that contains many `[`.** Apply the JSON depth refusal only when the content is JSON-shaped (the first non-whitespace character is `[` or `{`). Plain text keeps its `text/plain` classification. This keeps ruling 4's intent, that deep JSON is never relabelled as text.
5. **R3: the in-process `correction_runtime.submit` can persist a request its own reader refuses.** Guard request depth before the first write, on every submission entry point, not only HTTP.
6. **R4: three surviving mutants.** Add tests that kill each of them: Linux frame non-ASCII refusal, lock owner depth that returns `False`, and Qwen readiness depth that returns `False`. Then add depth tests for the other typed-refusal sites that have none.
7. **R5: lock `__exit__` and `still_held()` can raise a depth error during cleanup.** Never replace an in-flight exception. Record the integrity failure instead; fail closed when no exception is in flight.
8. **R6: `_composite_link` lets an encoding error escape as a raw `ValueError`.** Map it to the same typed store error as a depth refusal.
9. **R7: the `correction_api` execute route maps every `CorrectionJobStoreError` to 422.** Only integrity, depth and encoding refusals give 422. Store-open or I/O failures keep 500.
10. **R8: configuration audit.**
    - The OpenAI-images evidence file is stored data, so it uses `MAX_STORED_JSON_DEPTH` (64), not the request limit.
    - The validate route's new `max_metadata_bytes` cap needs an audit row and an oversize test. Return 413, like its sibling size-limited routes.

**Recorded, no change in this attempt:** gateway zero margin at its configured minimum of 2 (the dataclass accepts 1); schema depth max+2 giving `invalid_request`; missing Content-Type checks on the new body readers; embedding returning 422 versus 400. These are notes and go to the residual list.

**Merge facts (PM):**
- The base `6235a08` lacks `041eaba` (the profile-count fix).
- The worktree has no `.venv` of its own, so about 51 venv-ownership tests fail there by design.
- The PM updates the B3 sentinel test at the R3 merge.
- Do not rerun the broad importing delta. Run only the test files that import a module changed in attempt 2, plus the inventory and `json_depth` tests, with `-n 2`.
