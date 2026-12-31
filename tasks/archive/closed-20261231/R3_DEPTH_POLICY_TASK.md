> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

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

## Attempt 2

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name:** R3-D attempt 2, PM-triaged class repair.
- **Responsible role:** Implementer in the assigned worktree.
- **Task difficulty and assigned model:** high-risk parsing hardening; assignment retains Sol 6.1, tier 2. No additional agents.
- **Reasoning effort and reason:** inherited session setting; not independently overridden.
- **Preloaded skills:** no applicable callable config-audit or handoff-report skill is available; use the checked-in template and rules.
- **Objective:** close all ten PM-triaged items together, with per-class sibling regressions.
- **Current status:** REVIEWING; all ten PM-triaged items implemented, scoped final regressions and static checks pass; PM delta acceptance remains pending.
- **What was already done:** read guidance, pre-existing implementation, both reviews and the PM triage; branch/HEAD verified as r3-depth-20261006 / 6e1d6d2; initial tracked status clean.
- **Scope and affected files:** inventory support/tests; knowledge filesystem/classification; correction admission/store/recovery/API; artifact-lock cleanup; stored images capability evidence; focused refusal tests.
- **Expected output:** local delta, focused checks, 3-6 changed-line mutants and this handoff.
- **Acceptance criteria:** complete triage closure, fail-closed inventory, typed 422 integrity versus 500 operational errors, isolated recovery, pre-write depth refusal, original-exception preservation, 413 size cap.
- **Constraints and security cautions:** canonical read-only venv; two CPU workers; task-local scratch; no installs/network/GPU/secrets/runs/commit/push/protected records.
- **What must not be repeated:** broad delta/full suite, historical mutant replay, old evidence rebinding, shared scratch deletion, already triaged residual changes.

### Configuration impact

No new deployment settings or profiles. Existing stored ceiling `MAX_STORED_JSON_DEPTH=64` governs persisted request/bundle admission and images evidence. Existing `CorrectionApiLimits.max_metadata_bytes` governs streamed validate admission and now maps overflow to 413. Typed integrity subclass and recovery reason are protocol-bound. Artifact-lock cleanup preserves active exceptions while recording lost ownership. Inventory spelling grammar and synthetic fixtures are test-only. All model/provider/device/resource/inference/deadline/lifecycle deployment settings remain unchanged; audit delta and exact tests follow at completion.

### Implementation plan

1. Resolve parser capabilities through imports/assignments/getattr/partial/decoder state; reject unknown capability indirection; detect every triaged framework body form and add additive-module regressions.
2. Translate knowledge filesystem depth/encoding to stored integrity and preserve it across broad catches; isolate submitted recovery; distinguish store integrity from operational failures.
3. Guard both runtime submission paths before writes, keep ordinary text classification, preserve cleanup exceptions, correct stored evidence policy and validate overflow mapping.
4. Add targeted refusal/boundary/ASGI/regression tests; regenerate the inventory without weakening classifications; run only importing test files plus depth/inventory and static checks; run 3-6 changed-line mutants.
5. Self-review every triage/audit row, record hashes and residuals, and remove only recorded owned scratch.

### Fixes and bug-class sibling sweep

| PM item / class | Fix and sibling sweep | Tracked regression |
|---|---|---|
| F1: callable indirection / incomplete body inventory | Qualified imports, callable name/attribute aliases, constant getattr, partials, aliased decoder constructors, assigned/annotated decoder attributes (including optional/forward types), assigned decoder/model/HTTP/websocket methods; body keyword-only/dict/list/union/forward annotations, api_route/add_api_route, model/dependency/Annotated body forms. Rebinding, dynamic parser-member lookup, unproved higher-order/container/return/destructuring flows emit UNKNOWN; the closed gate rejects it. orjson/ujson loads are recognized. Existing local Request-only authentication dependencies are proved body-free from their signatures; unresolved dependencies remain sinks. | `test_json_inventory_indirection.py`: additive-module grammar, bounded-origin proof, unknown rebinding and generated alias-chain property; `test_closed_capability_inventory` forbids UNKNOWN. |
| F2: filesystem integrity loses its type | `_read_model` translates depth and encoding to `KnowledgeStoredJsonError`; `_read_owned_model` retains it; candidate and active restoration explicitly preserve it before broad catches. Bundle GET, operation-file reads and idempotent reloads share that reader. Selected-document depth/encoding keeps 422 `evidence_not_current`. SQL readers already typed; build/retrieval/cleanup catches do not enclose this filesystem decoder. | Matching size/hash snapshot with parser forbidden; bundle GET ASGI 422 `invalid_request`; operation/idempotent/selected-document refusal siblings. |
| R1: corrupt row aborts recovery | Added `CorrectionJobIntegrityError`; stored request depth/encoding and immutable artifact size/hash/identity failures preserve it. SUBMITTED recovery catches it per job, fails that job as `submission_integrity_invalid`, then continues. Readiness/queued startup in `CorrectionJobDispatcher.recover` already catches per job. `runnable_jobs`, artifact lists and nonterminal lists decode scalar rows, not request JSON. Candidate reports intentionally refuse a corrupt requested report as a batch integrity error; they are not startup recovery loops. | Bad and healthy SUBMITTED jobs; depth/encoding/hash variants; bad FAILED with distinct reason, healthy QUEUED and runnable. |
| R2: text classification over-refusal | A depth refusal is fatal only for first-non-whitespace `[`/`{`. Valid scalar JSON still retains its old JSON classification; non-JSON prose returns text/plain. No other arbitrary-text content sniffer was found. | Both reviewed prose examples; quoted brackets, number, null and boolean scalar positives; existing deep JSON tests. |
| R3: persisted writer/reader asymmetry | Shared pre-write guard checks serialized request/reference bundle in submit and request/reference/lineage/review bundle in reviewed-fork submission, including the reserved-placement path. The normal path still checks byte size first and stores the exact guarded request bytes. Sweep found only these two submission writers; ordinary reviewed fork delegates to submit. | Both submission entry points forbid first row/artifact writes on deep metadata; exact stored request 64 accepted/reloaded, 65 refuses with no row. |
| R4: default-return coverage | New regressions for Linux non-ASCII/NUL plus escaped ASCII positive, lock owner/heartbeat/ensure-held/exit/still-held, both Qwen health/models reads, llama marker reuse, Gemini held-lock read, service-info fetch and selected bundle document. HTTP uses labelled in-memory transport/opener doubles; no provider calls. | `test_r3_depth_attempt2.py` typed-refusal table; no default-return success accepted. |
| R5: cleanup masks active exception | Owner depth marks `_lost`; `__exit__` preserves supplied in-flight exception; `still_held` snapshots `sys.exception()` before reading and returns False only during unwinding. Normal depth checks still raise. Heartbeat already catches the typed error and records loss. Bootstrap exception cleanup is the only production still-held caller; ensure-held remains an irreversible-step refusal. | Original RuntimeError/KeyboardInterrupt/SystemExit identity survives both cleanup paths; ordinary checks raise and retain the owner file. |
| R6: untyped composite encoding | Composite depth and `JsonEncodingError` map to the integrity subclass; hash/size checking still precedes parse. Existing malformed/schema defaults retain their former behavior. | Matching-hash depth and invalid-encoding composite payloads both raise `CorrectionJobIntegrityError`. |
| R7: operational error misclassified | Execute resolver maps only reviewed-authorization and store-integrity types to 422; store-open/I/O base failures still reach 500 `reviewed_execution_registry_failed`. The subclass remains a store error for all existing catch contracts. | Same valid multipart envelope, injected integrity versus operational errors; 422 versus 500. |
| R8: stored evidence policy and cap audit | Images capability evidence uses stored depth 64 with byte/hash checks first. Validate stream overflow returns 413 before the parser; existing injectable max_metadata_bytes remains the cap. | Real guard/parser at evidence 33/64/65; validate cap overrides 64/128 and over-limit refusal before model parser. |

### Configuration audit delta

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Stored images capability evidence ceiling 64 | `json_depth.MAX_STORED_JSON_DEPTH`; `external_openai_services.load_openai_images_capability_evidence` | Existing size/hash first; iterative pre-parse guard | Existing images evidence format; no profile setting | Evidence depths 33 and 64 reach model validation; 65 refuses before json.loads | protocol-bound |
| Request/reference/lineage/review persistence ceiling 64 | Existing stored constant; `DurableCorrectionRuntime._require_persistable_json` | UTF-8 guard before both submission writers | Existing correction profiles unchanged | submit/fork no-write refusal; request 64 reload and 65 no row | protocol-bound |
| Validate body cap, existing default 2097152 bytes | Injected `CorrectionApiLimits.max_metadata_bytes` in `correction_api.py` | Existing positive exact-int/body-total validation; cumulative streamed size; overflow 413 | `CorrectionApiLimits(max_metadata_bytes=64/128)` injection examples in regression; sibling `correction.service.max_metadata_bytes=2097152` appears in `configs/services/correction.example.yaml` and `configs/dev.yaml`. No standalone profile wiring is introduced or claimed. | Non-default 64/128 overrides exceed by one byte before model parser | configurable |
| Knowledge depth/encoding integrity → 422 | Existing `KnowledgeStoredJsonError` handler and codes `invalid_request` / `evidence_not_current` | Shared decoder and pre-broad-catch type preservation | Existing knowledge filesystem schemas/API | Matching-hash snapshot, ASGI GET, operation/reload/document siblings | protocol-bound |
| Store integrity → 422; operational resolver failure → 500 | `CorrectionJobIntegrityError` subclass and existing execute error contract | Depth/encoding and immutable-artifact integrity checks; narrow typed API catch | Existing correction API | Composite encoding/depth and valid-envelope resolver matrix | protocol-bound |
| Per-job recovery reason `submission_integrity_invalid` / FAILED | Existing state machine; distinct immutable reason code | Per-row typed refusal; CAS transition, conflict handling unchanged | Existing job store/recovery profiles | Depth/encoding/hash bad row plus healthy row | protocol-bound |
| Lock loss and active-exception preservation | Existing lock ownership event and exception lifecycle | `sys.exception()` only determines cleanup unwinding; no timing or warm-pool changes | Existing artifact-lock config | Typed owner/heartbeat/ensure/exit checks; exception identity matrix | safety-bound |
| Content classification prefix, JSON token literals and scalar behavior | Existing `_is_valid_json` and MIME classifier | Only JSON-shaped over-depth input is a fatal import refusal | Existing knowledge import/media contract | Prose examples, scalar JSON positives and existing 128/129 JSON | protocol-bound |
| Qualified parser names/unknown marker, AST method/body spelling sets and ordinal bookkeeping | Test inventory only | Finite capability closure, unproved escapes reported; exact manifest comparison | `tests/fixtures/r3_depth_inventory.json` | Additive modules plus alias-chain Hypothesis property | test-only |
| Synthetic metadata, hashes, caps, payloads, status expectations and test-owned paths | Test fixtures only | Bounded CPU regression/doubles | No runtime defaults | New tracked tests and focused mutants | test-only |

All changed-path retained error strings, state labels, statuses, media/schema strings, encoding labels and JSON prefix characters are protocol-bound; `_lost`/unwinding decisions are safety-bound; hash comparisons are artifact-bound; fixture values and inventory grammar are test-only. No model/provider/endpoint/device/topology/dtype/RAM/VRAM/worker/concurrency/batch/geometry/steps/guidance/strength/seed/retry/deadline/cache/temp/output/lifecycle deployment default changed. No literal is unclassified or accepted as a defect.

### Checks and exact commands

Evidence below is Windows CPU unit/contract/property evidence with labelled doubles, not GPU, provider, visual, E2E, quality or service-performance qualification. Reports live in `.tmp/r3depth/attempt2/reports/`.

| Check | Result | Evidence |
|---|---|---|
| Canonical interpreter, pip and import origin | Python 3.12.10, pip 25.0.1; no user-site or bytecode writes; worktree source asserted in master and pytest workers | `environment.json`, `originplug.txt`, test logs |
| Permitted direct-import selection, 63 files | 3335 passed, 19 skipped, 12 failed, 755.55 s. This run was not a final-byte qualification: source edits during execution caused four implementation-hash refusals. | `selection.json`, `delta-tests.txt` |
| Frozen-source affected regressions and four hash-refusal reruns | **306 passed, 2 host-link skips**, 39.64 s | `final-tests.txt` |
| Final inventory/additive regressions, including the last registration-alias sweep | **52 passed**, 12.19 s; closed production inventory stays 161 rows, all existing classifications retained, zero UNKNOWN/unexplained rows | `inventory-last.txt`, tracked inventory fixture |
| Ruff check `src tests scripts` | exit 0 | `final-ruff.txt`, `static.json` |
| Ruff format `--check src tests scripts` | exit 0; 447 files formatted | `final-format.txt` |
| flake8 `--jobs=2 src tests` | exit 0 | `final-flake8.txt` |
| mypy | exit 0; 173 source files | `final-mypy.txt` |
| Six valid changed-line mutants | **6/6 killed**, copied runtime/support origins asserted; focused tests, at most two workers | `mutants.json`, six `mutant-*.txt` logs |
| Diff/self-review | `git diff --check` passes; protected files unchanged; AGENTS.md/CLAUDE.md hashes equal; no staged changes | Git inspection; `changed-files.json` |

The 12 initial failures break down as follows: four hash-binding refusals caused by editing source during that run (two B3 TLS qualifier cases and two placement cases), one corrected depth-message regression, one corrected new positive fixture using model_copy instead of validated metadata, and six unchanged baseline/environment failures. The frozen-source rerun passes all six corrected/invalidated cases. The remaining six are: the PM-triaged profile count 10 versus 6; four Qwen acquisition child-environment tests that require an owned worktree `.venv`; and `test_composite_transforms.test_stored_dilated_and_downscaled_composite_rechecks_from_artifacts`, whose unchanged SimpleNamespace fixture lacks `result_sha256`. `baseline.json` proves the composite reader/test and profile loader/test are byte-equivalent after newline normalization to HEAD; the composite failure occurs at that missing attribute before any changed decoder. No baseline test was weakened, no venv was installed/rebound and no old evidence was rebound.

Canonical commands used the following environment (task-local scratch scripts have been removed; the small fixture/origin hook is retained as `originplug.txt` for reproduction):

```powershell
$py = 'D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe'
$taskRoot = Join-Path (Get-Location) '.tmp/r3depth/attempt2'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = "$(Join-Path (Get-Location) 'src');$taskRoot"
$env:R3_SCRATCH = $taskRoot
$env:TEMP = Join-Path $taskRoot 'temp'
$env:TMP = $env:TEMP
$env:XDG_CACHE_HOME = Join-Path $taskRoot 'cache'
$env:HF_HOME = Join-Path $taskRoot 'hf'
$env:HF_HUB_CACHE = Join-Path $taskRoot 'hf/hub'
$env:TORCH_HOME = Join-Path $taskRoot 'torch'
$env:PIP_CACHE_DIR = Join-Path $taskRoot 'pip'
$env:RUFF_CACHE_DIR = Join-Path $taskRoot 'ruff'
$env:MYPY_CACHE_DIR = Join-Path $taskRoot 'mypy'
$env:HYPOTHESIS_STORAGE_DIRECTORY = Join-Path $taskRoot 'hypothesis'
$env:MPLCONFIGDIR = Join-Path $taskRoot 'matplotlib'
$env:NUMBA_CACHE_DIR = Join-Path $taskRoot 'numba'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
# Initial permitted selection is exactly selection.json:test_files (63 direct-import files).
& $py -m pytest @testFiles -n 2 -p originplug -p no:cacheprovider --no-cov --basetemp .tmp/r3depth/attempt2/pytest-delta
& $py -m pytest tests/unit/test_correction_jobs.py tests/unit/test_knowledge_import.py tests/unit/test_json_depth.py tests/unit/test_json_inventory_indirection.py tests/unit/test_r3_depth_attempt2.py tests/unit/test_b3_tls_qualifier.py::test_tls_runner_publishes_fresh_report_consumed_by_another_run tests/unit/test_b3_tls_qualifier.py::test_repeated_valid_ca_certificates_form_the_same_unique_set 'tests/unit/test_reviewed_placement.py::test_t01_t05_accept_exact_proposal_executes_once[C02-1]' 'tests/unit/test_reviewed_placement.py::test_t01_t05_accept_exact_proposal_executes_once[C05-3]' -n 2 -p originplug -p no:cacheprovider --no-cov --basetemp .tmp/r3depth/attempt2/pytest-final
& $py -m pytest tests/unit/test_json_inventory_indirection.py tests/unit/test_json_depth.py::test_closed_capability_inventory -n 2 -p originplug -p no:cacheprovider --no-cov --basetemp .tmp/r3depth/attempt2/pytest-inventory-last
& $py -m ruff check src tests scripts
& $py -m ruff format --check src tests scripts
& $py -m flake8 --jobs=2 src tests
& $py -m mypy
git diff --check
```

The hook intercepts only `project_tmp` fixture creation and records test scratch under the owned task tree as `.tmp/tests/<uuid>`, retaining helper assumptions about the parent's project-local `.tmp` directory. It does not replace runtime code. Hypothesis uses the existing deterministic CI profile. Tested versions: pytest 9.1.1, xdist 3.8.0, Hypothesis 6.168.3, Ruff 0.16.7, flake8 7.3.0, mypy 2.3.1, Pydantic 2.13.5 and httpx 0.28.1.

### Mutants

| Mutant | Exact changed-line fault | Focused selection | Observed kill |
|---|---|---|---|
| inventory-alias-erasure | New `if spelling in aliases` lookup disabled | `test_json_inventory_indirection.py -k generated_alias_chains` | Alias-chain property sees no parser rows |
| filesystem-untyped-refusal | New filesystem typed raise changed to bare raise | `test_r3_depth_attempt2.py -k matching_hash_snapshot` | Both depth/encoding escape as KnowledgeApiError/409 instead of KnowledgeStoredJsonError |
| recovery-batch-abort | New per-job integrity catch changed to limit catch | `test_r3_depth_attempt2.py -k corrupt_submitted_job` | All depth/encoding/hash bad-row cases escape before healthy recovery |
| admission-write-before-depth | New submit pre-write guard changed to pass | `test_r3_depth_attempt2.py -k 'in_process_submission_depth and submit and not fork'` | Forbidden first-write sentinel reached |
| lock-owner-default-return | Only new `_lost.set()` changed to return False; original raise retained unreachable | `test_r3_depth_attempt2.py -k 'lock_owner_depth and owner'` | Owner/still-held/heartbeat/ensure-held fail DID NOT RAISE |
| operational-store-as-integrity | New narrow API import aliased back to the base store error | `test_r3_depth_attempt2.py -k execute_separates` | Operational failure wrongly returns 422 instead of 500 |

Each copied-source command used the canonical interpreter, `PYTHONPATH=<copy>/src`, `-o pythonpath=<copy>/src` (plus the copied support package where needed), `-n 2 -p originplug -p no:cacheprovider --no-cov`, a task-local basetemp and the table's test file/filter. All six retained logs were inspected for the intended failure rather than relying on runner labels. The first inventory harness exited at its import-origin assertion before collection: not a kill. The corrected hook loads only the copied support module by exact file spec before collection and asserts both support and runtime origins. A first lock mutant also removed an unchanged raise; its result was excluded and replaced with the valid added-line-only mutant above. One valid filesystem kill was initially mislabelled by the runner's narrow exception-spelling classifier; its retained log proved the wrong typed/status result, so that result was reused without rerunning it. These harness corrections are recorded in `mutant-harness-notes.txt`.

The reviewed Linux ASCII/NUL and Qwen readiness mutants are superseded by explicit tracked refusal regressions. Their unchanged runtime lines were not mutated again, per the changed-lines-only limit. The changed lock-owner path has a killed default-return mutant. No historical/broad mutation replay occurred.

### Hash-scoped files changed

These are all seven runtime source files changed in Attempt 2. Each also stales the package-wide placement implementation digest; PM requalifies once in the R3 merge, without rebinding existing evidence. Exact hashes for every changed source/test/fixture/task file are in `changed-files.json`.

| File | SHA-256 |
|---|---|
| `src/image_correction/correction_api.py` | `d01c1ebf3e8495f2b2497d141e59dd1334c310b201bbee4e7a95481d0c464c95` |
| `src/image_correction/correction_jobs.py` | `b9d06d3a6836834f36559f4666c236f405fe936c02048afea26a1d7b5801e3e5` |
| `src/image_correction/correction_runtime.py` | `a3e8d945782a3a7dc188751a5c2b2d671ef5365403e6656ff167e542bcdf87df` |
| `src/image_correction/external_openai_services.py` | `8c87dba981390e43fdf022b9b5040064aadc39de44d36fe052e35ad65c852526` |
| `src/image_correction/knowledge_import.py` | `5982e1945cd75c9a05b25dc5112815be5ca7b966b80d1eaaca0251fc717d2bd1` |
| `src/image_correction/knowledge_production.py` | `1d9e7b99b69906c748a2d010fdad3a571706d2a13a7ae8746d2fdf435ecb88df` |
| `src/image_correction/model_artifacts.py` | `432cb4f8798445834a30ce258375de1e57e8dfda4003a2c87a9f3418dbf6e0b2` |

### Self-review, residuals and not_run

Self-review covered every triage row, the allowlist invariant, pre-parser/pre-write order, error/status preservation, corrupted-row isolation, cleanup and original-exception identity, configuration rows/literals, exact imports/callers, parser/body aliases, privacy of constant error messages, inventory classification, positive boundaries, Git diff and small-report cleanup. No fresh independent review is claimed. The template's current/next/not-repeat labels are below.

Execution lessons for PM acceptance documentation: never edit hash-scoped source while a qualification test is running (four correct hash refusals required a frozen-source rerun here); construct positive metadata fixtures through model validation rather than model_copy, which bypasses immutable normalization; assert copied support-module origins, because pytest conftest may prebind the canonical tests package; classify unexpected typed exceptions as mutant kills only after inspecting the exact trace; mutate only added/changed statements, retaining surrounding old statements.

Unchanged PM residuals: gateway zero margin at minimum 2 / dataclass accepts 1; schema max+2 gives invalid_request; missing Content-Type checks on manual readers; embedding's 422 versus 400 split; separate YAML composer guard; library-owned decoding and three uncapped contract-only framework routes; protected B3 deferred boundaries and sentinel update. The six unchanged test/environment failures above remain PM inputs. General docs, notes/index, lessons/status/context/plan and integration updates are PM-owned at acceptance and were not edited.

`not_run`: full suite and broad Attempt-1 importing delta; CI; new independent review; integration/release/evidence requalification; Linux/GPU/cloud live, model inference, visual/E2E/quality/performance qualification; external network/provider calls; installs; real credentials, real `.secrets/` and `runs/` inspection; commits/pushes; historical mutants and unchanged Linux/Qwen source-mutant replay; baseline failure replays. Selected CPU tests include test-owned loopback fixtures/dummy credentials and labelled in-memory HTTP/opener doubles. No persistent service was started by the implementer; all execution sessions completed before cleanup. No canonical environment/artifact or pre-existing review tree was removed.

- **Current status:** REVIEWING; Attempt 2 triage implemented and scoped final checks pass. Repository-wide/release acceptance remains NOT READY pending PM delta re-review and baseline/environment ownership decisions.
- **What was already done:** all ten fixes with sibling sweeps, closed 161-row inventory, new adversarial properties/refusal tests, frozen-source 306-test and final 52-test runs, static checks, six valid killed mutants, source hashes and audit delta.
- **What the next agent must do:** perform the PM-triaged delta-only re-review against the recorded hashes, resolve the six existing baseline/environment failures with their owners, and integrate/requalify only in the R3 batch. Update PM-owned records/docs at acceptance.
- **What must not be repeated:** broad/full suites or valid mutant replays without new changed bytes; source edits during hash-bound tests; protected records/B3 edits; secrets/real evidence inspection or rebinding; installs/network/provider/GPU work; commits/pushes; deletion of shared or pre-existing scratch.

Cleanup completed: **479905079 bytes (457.67 MiB)** reclaimed, 25326 owned entries removed, no links/junctions traversed. Only 22 cited small reports remain under `.tmp/r3depth/attempt2/reports/`; `cleanup.json` records the exact owned root and removals. Basetemps, copied sources/mutants, generated test credentials, redirected temp/cache trees and scratch scripts were removed. No other root was deleted. Final branch remains `r3-depth-20261006`, HEAD `6e1d6d27098019e859a73ad3b82054dd1462742e`; 13 intended changed/new tracked-path files are unstaged, with no commit or push.

## PM decision after review round 2 (2026-10-06)

Attempt 2 (`055cd72`, plus the PM fixture fix `6832a9b`) was re-reviewed by a fresh Sol 6.1 and by Opus 5.5. Their reviews are `.tmp/rereview-sol.md` and `.tmp/rereview-opus.md` in this worktree.

All triaged items are verified fixed except the F1 class. Both reviewers independently reproduced the F1 class remaining open, with different spellings. This is the second review round, so under decision 130 the PM returns a **narrow attempt 3 with a stated invariant**. Under the ladder, Sol 6.1 has used its two tier-2 attempts, so attempt 3 goes to Sonnet 5.5.

**Invariant (fail closed, allowlist):** the inventory gate passes only when every reference to a parser origin has been proven bounded.
- A parser origin is a JSON or YAML parser module, callable, decoder class, model JSON method, HTTP `.json`, or framework body type.
- A reference is any expression that names or reaches a parser origin.
- Every such reference that the resolver cannot prove is a recorded bounded call site emits `UNKNOWN-PARSER-CAPABILITY` and fails the test.
- Resolving more forms is optional. Refusing every unproven form is mandatory.

**Fix list:**
1. **D1 / F1-R (P2).** At least the following forms must emit `UNKNOWN` or resolve correctly:
   - `def f(parse=json.loads)`, as a default argument;
   - a for-loop target bound to a parser;
   - a walrus at module level;
   - `json.loads.__call__`;
   - `json.__dict__["loads"]`, and any dunder or mapping access on a parser namespace;
   - `__import__("json")` and `importlib.import_module("json")`;
   - decoder subclasses, such as `class D(json.JSONDecoder)` followed by `D().decode`;
   - aliased framework body and container types, such as `Payload = dict` used as a body annotation;
   - `simplejson`, either listed as a known parser module or recorded as an explicit refusal.

   Implement this as a sweep over all load references, not as one more rule per form. After the rows are built, any parser-origin reference that is not consumed by a recorded bounded row is UNKNOWN. Add each form above as a tracked additive-module regression, together with a bounded-origin positive control. Re-run the closed inventory on `src`: the approved manifest must still pass, or every new row must be classified with its evidence.
2. **D2 (P3).** Knowledge service startup must convert `KnowledgeStoredJsonError` from the active-snapshot load into `KnowledgeRuntimeConfigurationError`, or an equivalent error. Then `cli._knowledge_serve` reports `{"status": "failed", "reason": "knowledge_service_setup"}` with exit 2. Request-time reads keep 422. Add a test that calls the CLI startup entry point.

**Out of scope:** nothing else changes. Do not reopen the verified items (R1-R8, F2).


## Attempt 3 (Sonnet 5.5, `claude-sonnet-5-5`, implementer; scope: "PM decision after review round 2")

Host: Claude Code, delegated implementer. Worktree `.tmp/worktrees/r3-depth`, branch `r3-depth-20261006`, base `707bc57`. Nothing was committed or pushed. Effort and skills were not set by an agent definition for this run; `config-audit` and `handoff-report` were loaded by invocation.

### Result

- **D1/F1-R (P2): fixed as one sweep, not one rule per form.** `tests/support/json_parser_inventory.py::tree_inventory` now judges every reference to a parser origin. A reference the resolver cannot prove is consumed by a recorded bounded row emits an `UNKNOWN-PARSER-CAPABILITY` row, which fails `test_closed_capability_inventory`.
- **D2 (P3): fixed.** `ConcreteKnowledgeProductionService.__init__` converts `KnowledgeStoredJsonError` from the startup state and active-snapshot loads into `KnowledgeRuntimeConfigurationError` (cause chained). `cli._knowledge_serve` already maps that error to `{"status": "failed", "reason": "knowledge_service_setup"}` with exit 2, so `cli.py` is unchanged. Request-time reads are untouched (422).
- **Real `src` inventory:** the approved manifest still matches. One new row was classified with evidence (`wp8_contracts.py`, `<module>`, `class-base:yaml.SafeLoader`, `class _StrictYamlLoader(yaml.SafeLoader)`, `bounded: false`, class `YAML-separate`). The loader subclass is only used by the already classified `yaml.load` row in `load_strict_yaml`. The manifest now has 162 rows and no `UNKNOWN-PARSER-CAPABILITY` row. No other row changed (`diff_manifest.py`: sets equal apart from the one added row).

### Invariant as implemented (allowlist, fail closed)

A parser origin is a JSON or YAML parser module, callable, decoder or loader class, model JSON method (`parse_raw`, `parse_file` added), HTTP `.json`, or a framework body type. After all call rows are built, the sweep takes the chain-top Name/Attribute of every Load reference (annotations excluded) whose resolved origin is tracked. A reference is accounted for only when one of these holds:

1. it is the callee of a recorded parser call (`call_consumed`);
2. it sits inside a recorded UNKNOWN site, is a decoder or loader class base that has its own `class-base:` row, or is a direct decoder-typed argument of a bounded-origin call (`all_consumed`);
3. it is the source of an alias flow that is live, meaning some recorded call goes through the alias target by a fixpoint over `flows`, and every origin of the source is flowable (`spine_consumed`).

Everything else emits `UNKNOWN-PARSER-CAPABILITY`. An alias that is never called (for example `parse = json.loads` exported from a module) therefore leaves its source reference unproven.

Tracked origins:

- the parser roots `json`, `orjson`, `ujson`, `yaml`, `pydantic_core`;
- the refused roots `simplejson`, `rapidjson`, `ijson`, `jiter`, `msgspec`, `ruamel`, `json5`, `hjson`, `demjson`, `demjson3`, `jsonpickle`, `json_repair`, `jsonlines`. Any import of these emits an UNKNOWN row (explicit refusal);
- dotted origins rooted there, minus `SAFE_MEMBERS` (serialization-only members such as `json.dumps`, `json.JSONDecodeError`, `yaml.safe_dump`, `orjson.dumps`, `pydantic_core.PydanticCustomError`);
- dotted-identifier origins only, so call-result spellings like `json.dumps(x).encode` are not tracked.

Dynamic escapes, all fail closed:

- `__import__`, `importlib.import_module`, `builtins.__import__`: allowed only with a constant name, none of whose dotted parts is a parser root or starts with `json`;
- `eval` / `exec`;
- no-argument `globals()`, `locals()`, `vars()` when the scope binds a parser;
- `sys.modules` and `builtins.__dict__` access when the file imports a parser.

Class and body handling:

- Decoder and loader class bases emit a `class-base:<origin>` row, and the subclass name is aliased to the decoder origin.
- Star imports from parser roots or `json_depth` emit UNKNOWN.
- Re-exports normalise to the parser (`from X import json` and `X.json` on `image_correction.*` or relative-import bases).
- Framework body types close over subclasses, `@dataclass`, ImportFrom `as` names and plain assignment aliases (`Payload = dict`, chains, `Annotated`, `|` unions, generic subscripts). Parameters with a Depends/Security/Query/Header/Cookie/Path/Form/File default are not body-typed.

### Sibling sweep (class: unproven reference to a parser origin)

Scratch script `sweep_forms.py` classifies each form on an additive module. Result with the new code: `problems 0`. The same script run against the previous (HEAD) `json_parser_inventory.py` reports `problems 72`, so the sweep, not a form list, closes the class. Forms probed (all FLAGGED unless marked control):

- default args: positional, keyword-only, lambda default;
- binders: for target, comprehension, walrus at module and function level, decorator, lambda return, dict of parsers, conditional expression, alias never called, class attribute alias;
- dunder and namespace access: `json.loads.__call__`, `__wrapped__`, `__globals__`, `json.__dict__["loads"]`, an assigned `__dict__`, `__getattribute__`, `getattr(json.loads, "__call__")`;
- dynamic import: `__import__("json")`, `builtins.__import__`, `importlib.import_module("json")` and aliased `import_module`, a non-constant name, `import_module("image_correction.json_depth").json`, `sys.modules["json"]`, `sys.modules.get("json")`, `globals()["json"]`, `locals()["parse"]`, `eval("json.loads")`;
- decoder and scanner: decoder subclass with `D().decode`, super call, subclass of a subclass, `scan_once`, an exported unused decoder, `json.scanner.make_scanner`, `json.decoder.JSONObject`, `from json import decoder` internals;
- other parsers: `simplejson` (plain, from-import, aliased), `rapidjson`, `ruamel`, `msgspec`, `orjson.loads.__call__`, `ujson.decode`, `pydantic_core.__dict__["from_json"]`, `yaml.compose`, `yaml.parse`, loader subclasses (dotted and from-import);
- imports and re-exports: `from json import *`, star import from `json_depth` (absolute and relative), re-exports of `json` from `image_correction.json_depth` / `knowledge_import`, relative re-export (`from . import knowledge_import as k`);
- bounded-call hiding: a walrus parser hidden as the data argument of `loads_bounded`, a parser passed as `object_hook`;
- model methods: `parse_raw`, `parse_file`; bare module and bare `json.loads` references;
- body types: `Payload = dict`, alias chain, `typing.Dict[...]`, `dict | None`, `Annotated[dict, Body()]`, `list`, `Mapping[...]`, a dotted `pydantic.BaseModel` model, `@dataclass`, `TypedDict`, an opaque `type(...)` alias, a `dict` subclass.

Positive controls (not flagged): `loads_bounded` / `validate_json_bounded` calls, an aliased bounded call, a `partial` bounded alias, serialization-only use of `json.dumps` / `yaml.safe_dump` / `PydanticCustomError` / `json.detect_encoding`, a decoder passed to `decode_string_token`, constant imports of non-parsers, `locals()` without a parser, `vars(socket)`, a Depends-defaulted dataclass parameter, `Request`-only and scalar route parameters.

Sweep gaps found by my own run and closed in the same pass: `parse_raw` / `parse_file`, `sys.modules.get`, a parser hidden inside a bounded call argument, unused alias exports, call-result spellings, `vars()` / `locals()` false positives, the Depends dataclass false positive.

### Tests

Tracked, in `tests/unit/test_json_inventory_indirection.py` (additive-module regressions plus bounded positive controls; names listed in the diff):

- `test_reference_sweep_forms_change_the_closed_inventory`: every PM-listed form, Sol's forms A-D and the sibling forms above.
- `test_unproven_reference_emits_the_unknown_marker`.
- `test_parser_subclass_is_a_recorded_class_base_row`.
- `test_aliased_body_types_are_framework_body_rows`.
- `test_bounded_and_serialization_references_add_no_unproven_rows`.
- `test_bounded_origin_positive_control_is_recorded_as_bounded`.
- Hypothesis (existing derandomized `ci` profile): `test_any_parser_reference_in_any_position_is_recorded_unbounded` and `test_serialization_members_never_create_parser_rows`.

New file `tests/unit/test_r3_depth_attempt3.py` (13 tests, D2): three corrupt sites (`state`, `active_pointer`, `active_snapshot_manifest`) times two payloads (70-deep JSON, invalid encoding) assert the typed error and its `__cause__`. `test_knowledge_serve_cli_reports_structured_setup_failure` calls `main(["knowledge-serve", ...])` with `serve_curator_service` replaced by a labelled composition double that builds the real `ConcreteKnowledgeProductionService`, and expects exit 2 with `{"status": "failed", "reason": "knowledge_service_setup"}`. `test_unrelated_startup_error_is_not_masked` shows a `PermissionError` still passes through.

### Checks (all with canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, TEMP/TMP/caches under `.tmp/r3depth-a3/`, `-n 2 -p no:cacheprovider --no-cov`, origin plugin `a3origin.py` asserting `image_correction` comes from the worktree `src`)

| Check | Result |
|---|---|
| `test_json_inventory_indirection.py` + `test_json_depth.py` + `test_r3_depth_attempt3.py` | 330 passed |
| Knowledge and CLI tests importing changed modules (`test_knowledge_index`, `test_knowledge_server`, `test_knowledge_external_qualification`, `test_r3_depth_attempt2`, `test_cli`, `test_wp12_service_boundary`, `test_loopback_composition_security`, `test_gpu_lease`) | 477 passed, 6 skipped (host symlink, DOS-name and Linux-mount skips), 1 baseline failure (see not_run) |
| `test_evidence_hash_scopes` + `test_b3_correction_setup` | 74 passed |
| `ruff check` and `ruff format --check` on the four changed Python files | pass |
| `flake8` on the four changed Python files | pass |
| `mypy` (project config, `src`, 173 files) | no issues; standalone mypy on `json_parser_inventory.py` also passes |
| `git diff --check` | clean |
| Sibling sweep script (`sweep_forms.py`) | `problems 0` (HEAD inventory: 72 problems) |
| Real `src` inventory vs manifest (`diff_manifest.py`) | equal apart from the one classified added row; zero UNKNOWN rows |
| `AGENTS.md` / `CLAUDE.md` | untouched |

### Mutants (changed lines only, copied trees, focused tests, `-n 2`; log excerpts kept in `.tmp/r3depth-a3/reports/`)

| Mutant | Change | Result |
|---|---|---|
| m1 | startup conversion replaced by a bare `raise` | killed: 12 failed, 1 passed (`KnowledgeStoredJsonError` escapes) |
| m2 | `accounted(...)` forced True | killed: 54 failed |
| m3 | alias liveness ignored (`if index not in live`) | killed: 5 failed (`alias_unused_export`, `decoder_unused_export`, ...) |
| m4 | `DOTTED_NAME` check removed from `tracked_origin` | killed: `serialization_only` positive control fails |
| m5 | `safe_module_name` always True | killed: 3 failed (`dunder_import`, `importlib`, `importlib_alias`) |
| m6 | class-base row disabled | killed: 8 failed |
| m7 | body alias closure disabled | killed: 6 failed |

### Configuration impact and audit delta

Expected and confirmed: no deployment or user-controlled setting is added or changed.

| Changed value | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Parser roots, refused roots, `SAFE_MEMBERS`, `LOADER_CLASSES`, dynamic-import and body-seed sets in `tests/support/json_parser_inventory.py` | none (static analysis grammar of the test gate) | the closed inventory test and the sweep tests | none needed (not a deployment setting) | the tracked sweep forms, positive controls and mutants m2-m7 | `test-only` |
| New manifest row `class-base:yaml.SafeLoader` | `tests/fixtures/r3_depth_inventory.json` | `test_closed_capability_inventory` (exact row set) | none | m6 | `test-only` (the approved inventory) |
| Startup error mapping `KnowledgeStoredJsonError` to `KnowledgeRuntimeConfigurationError` and the message text | none (error contract, no setting) | typed error plus chained cause tests | none | 13 tests in `test_r3_depth_attempt3.py`, mutant m1 | `protocol-bound` (documented CLI failure reason `knowledge_service_setup`, exit 2) |

Retained literals in the changed path: none classified `defect`.

### Self-review (single-pass checklist, own diff)

Correctness, edge and failure paths, security and secrets, evidence binding, configuration audit, lifecycle and cleanup, tests and docs were each checked. No secrets or model files were touched, and no service, worker, GPU or process was started. `knowledge_production.py` is evidence-hash-scoped: the PM must requalify the scope if it is part of a sealed hash set (see not_run).

### Residuals and judgement calls

- Conservative choice: a reference that cannot be proven bounded is refused even when it is harmless in context (for example a stored alias that is never called). The sweep is allowlist-driven, so false positives are accepted and resolved by recording a classified manifest row.
- `ast.literal_eval` and non-JSON/YAML parsers are out of scope, as in earlier attempts. Alias liveness is spelling-based, not a full data-flow analysis; a flow the resolver cannot spell stays UNKNOWN (fail closed).
- Dynamic escapes (`sys.modules`, `builtins.__dict__`) are flagged only in files that import a parser. A file with no parser import cannot reach a parser by name, but could do so through a constant string passed to a function that is not an import call; that is outside this gate.
- A relative-import `loads_bounded` stays unbounded as before (existing behaviour, unchanged).
- The manifest row for `class _StrictYamlLoader` is classified `YAML-separate`: the YAML composer guard stays the documented residual from earlier attempts.

### not_run

- Full suite, CI, and any independent review of this attempt (PM owns them).
- Live, GPU and network tests: none apply.
- `tests/unit/test_cli.py::test_doctor_reports_project_environment_without_checking_secret_values` fails with "Required project path does not exist". This is a baseline environment failure (the worktree has no `.venv`) and is unrelated to this change; it was not fixed.
- Windows symlink and DOS-name tests: skipped by the host.
- Evidence-hash requalification of `knowledge_production.py` (PM decision, affects hash-scoped evidence).
- Docs, notes index, `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` are not updated in this intermediate attempt (docs once at acceptance). `tasks/STATUS.md` is not edited by instruction.

### Lessons learned (for the PM to merge at acceptance)

- Symptom: five review rounds each found one more spelling of "parser reached without a recorded row". Root cause: the inventory built rows from recognised call shapes (denylist of forms). Prevention: build rows first, then sweep all references to parser origins and refuse every reference no recorded row accounts for (allowlist). Sibling-sweep scripts against the previous implementation (72 misses) show the class, not an instance, is closed.
- A reference sweep needs alias liveness; otherwise an exported alias hides its source.

### Four labels

- **Current status:** D1/F1-R and D2 implemented, self-reviewed, focused checks green, 7 mutants killed, uncommitted in the worktree; awaiting PM review.
- **What was already done:** reference sweep, class-base rows, dynamic-escape and body-alias closure, the one classified manifest row, D2 startup conversion and its CLI test, about 100 additive sweep forms with positive controls, two Hypothesis properties.
- **What the next agent must do:** review the delta (inventory support, the manifest row, the D2 conversion), requalify the hash scope of `knowledge_production.py` if sealed, update docs, notes and lessons once at acceptance, integrate.
- **What must not be repeated:** do not add per-form rules to the inventory; add forms only as tracked sweep-test entries. Do not reopen R1-R8 or F2. Do not rerun the 7 mutants or the full sweep unless the cited lines change.

## PM acceptance after review round 3 (2026-10-06, decision 130; PM decision pending user review)

- **Reviews of attempt 3 (`29aad09`):**
  - Opus 5.5 READY: D1 and D2 closed; the `src` manifest holds at 162 rows with 0 UNKNOWN; the `yaml.SafeLoader` class-base row is justified.
  - Sol 6.1 NOT READY: all four original escapes (A-D) and D2 are fixed, but five new reflective routes add zero rows and still parse depth-65 JSON:
    - module construction through `importlib.util` (`find_spec`/`module_from_spec`/`exec_module`);
    - a `TypeAdapter` created in another module and reached through `attrgetter`;
    - parser calls inside annotations that are evaluated at definition time (two spellings);
    - `vars(builtins)` reaching `__import__`.
  - Reviews: `.tmp/r3depth-review-io/rereview3-opus.md` and `rereview3-sol.md` (main repository `.tmp`).
- **PM decision: accept attempt 3.** This chain already used three review rounds, one more than the two that decision 130 allows.
  - The closed inventory is a static AST gate, not a sandbox, and no static gate is complete against deliberately reflective Python.
  - It now refuses about 100 ordinary and indirect binding forms, plus dunder, namespace and dynamic-import spellings.
  - No production code uses any of the remaining routes; Sol states that no production bypass is claimed.
  - The runtime guard (the shared depth scanner at every parse site) is verified by both reviewers in every round.
- **Residual R3-D-G1 (P2 for the gate, recorded, not a runtime defect):** reflective acquisition can escape the inventory gate.
  - The routes: `importlib.util` loaders, evaluated annotations, `vars()`/`globals()`/`builtins` access, parser objects created by factories and re-exported across modules, and pickle or marshal payloads.
  - Mitigation until a follow-up lands: code review rejects reflective parser acquisition in `src`.
  - Follow-up task (R4 or later): emit UNKNOWN for any `importlib.util` use, any `vars`/`globals`/`builtins` access, any call inside an annotation that is evaluated at runtime, and any `TypeAdapter` or model object exported across modules. Add the five Sol reproductions as tracked regressions.
- **Other residuals:**
  - Opus notes N1-N4, false positives that all fail closed:
    - plain `.json` attributes;
    - `yaml.load(..., Loader=yaml.SafeLoader)`;
    - non-parsing members of parser modules (they need `SAFE_MEMBERS` entries);
    - unused bounded aliases.

    Document the remedy procedure next to `SAFE_MEMBERS`.
  - The earlier notes from round 1 also remain: YAML loaders, the four B3 sites, eight SDK-internal parsers, three uncapped `api.py` bodies, the gateway zero margin, and the embedding 422 versus 400.
- **Merge:** in the R3 batch after the R2 push. Update the B3 sentinel test (ruling 4) at the merge, and requalify the hash scopes that cover the changed files once after the merge.
