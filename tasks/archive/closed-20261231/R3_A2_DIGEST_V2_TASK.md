> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A2-DV2 attempt 1: threshold digest v2

## Task brief

- **Task name / responsible role:** R3-A2-DV2 attempt 1 implementer, Developer; user decision 162c.
- **Assigned model:** GPT-6.1 Sol, tier 2, high-risk evidence binding. Actual session model and effort are not exposed; no unverified claim is made.
- **Skills:** `.claude/skills/config-audit/SKILL.md` and `handoff-report/SKILL.md` read and applied at reporting. They were discovered after implementation began, not preloaded.
- **Objective:** preserve accepted A2 and under-review E2 at the merge, then bind all ten schema-0.2 identity fields into explicit threshold digest v2.
- **Current status:** REVIEWING CPU/source candidate; Git delivery BLOCKED.
- **What was already done:** A2 HEAD `6c22e846e063360f00d5cf7ae0244686c50853ff`; E2 MERGE_HEAD `339e4a759352445c25b95ed024beca1ed57c2345`. Three complementary conflicts observed, including config and note index beyond the brief's production file.
- **Scope:** conflict union in `config.py`, `knowledge_production.py`, note index; absent disabled A2 block added to Gemma profile; DV2 in `embedding_families.py`, `embedding_server.py`, `knowledge_auto_bundles.py`, `knowledge_index.py`, `knowledge_production.py`, `openai_embeddings.py`; two adapted fixtures, new `test_knowledge_digest_v2.py`, task records and small reports.
- **Expected output / acceptance:** complete strict v2 without identity defaults/aliases; full index and batch run binding; legacy rejection; properties; 3-10 targeted mutants; affected tests/static checks; configuration audit and durable handoff.
- **Constraints:** canonical venv read-only; disabled user site/bytecode; forward-slash worktree source paths; import-origin assertions; <=2 pytest workers; owned project-local temp; no secrets, download, install, model load, GPU, paid calls, push or unrelated edits.
- **What must not be repeated:** full suite, E2 model qualification, old mutants, historical evidence rebinding, Git sandbox workarounds or unrelated cleanup.

### Research required before code

Pre-edit questions: which conflicts are complementary; what A2 hashes and how it persists/revalidates bundles; which ten fields E2 service-info 0.2 serves and who owns prompts; how canonical serialization, index provenance and external HTTP lifecycle work; which installed Hypothesis/SDK/HTTP seams support the change. Project sources and N060 were reused.

The task was copied from AGENT_TASK_TEMPLATE.md before runtime edits, with impact/invariant/plan appended; this final document replaces its placeholder rows. The pre-mortem was read before code. Its final tracked-test mapping was completed during implementation, so the requirement for a completed pre-code mapping was missed. This process deviation is explicit, not retrospectively claimed passed.

### Configuration impact

DV2 adds no deployment default. All ten identity values become required evidence fields, from managed Qwen settings or authenticated external service-info 0.2, never optional external-profile defaults. Owners: `KnowledgeEmbeddingSettings`, `ManagedEmbeddingSettings`, `OpenAIEmbeddingConfig`, `KnowledgeAutoBundleSettings`, `HybridRetrievalSettings`. Existing managed/external embedding and knowledge profiles remain authoritative. The new Gemma profile gains A2's existing explicit disabled auto-bundle section to satisfy the merged schema.

Existing endpoint, TLS/opaque credential, max_response_bytes, max_concurrent_requests, request_timeout_seconds, public_request_timeout_ms, build_timeout_seconds and close deadlines are consumed. Service-info reuses the embedding HTTP client/TLS/credential, disables redirect/ambient proxy/retry, streams under the response cap and rejects duplicate JSON fields. Devices, memory, workers, batching, geometry, inference, seeds, cache/output paths and model lifecycle are unchanged; no new backend/model load.

Only DV2 requests opt into the named protocol header. Legacy embedding requests retain their body and header set. External DV2 requires server-owned prompts under `input_kind_header_v1`; client-owned third-party formatting remains supported for ordinary retrieval but cannot attest a DV2 run.

### Fail-closed invariant (allowlist)

Accept only `auto-threshold-set-v2` in `auto_reference_bundle_v2`, with required `embedding_identity` containing exactly ten fields and no defaults: approved exact family/model/revision/template coupling; exact dtype literals; strict positive bounded integers; exact ordered modality sequences `(text,)` or `(text,image)`; mandatory lowercase prompt SHA-256 values and family-specific role invariants. No normalization, aliases, sets, null identity or unknown family/model/revision/template. Tiny 3-dimensional fixtures are CPU doubles, never physical model qualification.

Revalidate before hashing, including model_copy/constructed objects. Capture full identity before indexing, require its digest on each document batch, check service-info around batches, and persist it in the hash-checked snapshot manifest. Auto freeze compares full indexed identity before scoring, requires the per-batch response digest and rechecks service-info afterwards. Legacy absent index identity refuses DV2; it never defaults to Qwen. Missing/malformed evidence => sanitized 502; valid differing identity => 409; no bundle/operation writes or lexical fallback. Authenticated remote identity remains an endpoint assertion, not independent proof of honest weights.

### Implementation plan and failure handling

1. Union all conflict hunks, retain clean merges, repair the missing Gemma profile section; run both sides' affected tests; preserve a merge-only patch and finish its commit first if Git permits.
2. Strict EmbeddingRunIdentity; threshold and bundle v2; exact query/document prefix hashes replace v1's raw-instruction-only hash. Redundant model/revision/dimensions must agree with nested identity.
3. Managed identity comes from the service's actual settings; external identity only from service-info. Opt-in batch headers close a change-and-change-back race without changing legacy wire responses.
4. Persist document identity in the existing manifest, whose size/hash is bound in candidate/active pointers. Ordinary curator retrieval retains legacy index support; DV2 requires a bound rebuild.
5. Regression/property/mutation/static checks, literal/configuration audit, self-review, small reports, scratch cleanup, final commit. Git metadata permissions prevent staging/commits in this sandbox.

## Completion report

**Work completed:** all three conflict unions and Gemma profile omission fixed; required ten-field v2 plus full index/per-batch binding; 99 new tracked DV2 cases. V2 removes `query_instruction_sha256` from the threshold schema: exact executed query/document-prefix hashes supersede it and support Gemma's server-owned prompts. External snapshot `embedding_revision` remains the runtime/backend revision; threshold nested `revision` is the approved model revision, with no reinterpretation between them.

**Result:** CPU unit/mock_contract candidate. Initial merge checks: 356 passed, 4 skipped, 75 Gemma-profile failures; profile fixed and all 94 Gemma config tests then passed (337 other passes/4 skips reused). Initial DV2 delta: 633 passed, 3 skipped, 19 failures caused by this attempt's wrong `_field` arity; corrected affected callers: 190 passed; three added lifecycle/failure/sidecar tests passed. Three Hypothesis explore properties passed; eight mutants killed. Ruff/flake8 pass all changed Python files. Mypy passes seven runtime files plus new tests; two existing fixture files retain 28 diagnostics, all verified outside changed hunks. No claim of all-files mypy success.

**Blockers/risks:** git add cannot create canonical `.git/worktrees/r3-a2-digest-v2/index.lock` (Permission denied). No merge/task commit or staging of resolved conflicts succeeded. Incoming E2 staging remains; three conflict entries remain UU despite resolved file content. Separate merge/implementation patches preserve reviewable boundaries. E2 is still under review. Endpoints without schema 0.2 and the per-batch header fail closed. Provisional thresholds are not newly calibrated. Independent review, fixture typing debt and Git delivery remain open.

### Research evidence

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Merge/digest | A2 6c22e846, conflict stages, knowledge_auto_bundles.py | raw | Complementary additions; v1 lacks run settings | source-verified |
| Family/pins/prompts | E2 339e4a75 embedding_families.py, embedding_server.py; N060 sections 7-8/12 | raw source; existing note reused | Ten fields, exact prefixes, approved pins/family limits | source-verified; documented evidence reused |
| Canonical digest | knowledge_contracts.canonical_json_bytes; Python 3.12.10 hashlib/json | raw | Project serializer: UTF-8, sorted keys, no whitespace/NaN; not claimed RFC 8785 | source-verified |
| Properties | installed Hypothesis 6.168.3/signatures; tests/conftest.py; https://hypothesis.readthedocs.io/en/latest/settings.html | raw source/docs | given/strategies; ci derandomized/no DB; explore 2000 examples | source-verified; documented |
| SDK raw response | installed OpenAI 3.13.0 _legacy_response.py and async transport | raw | with_raw_response.create exposes headers; legacy parse is synchronous, verified with mocked real SDK | source-verified; experiment |
| HTTP | installed SDK httpx2 2.12.0 stream/aiter_bytes signatures/source | raw | Async response context closes, bounded chunks and configured timeout; shared TLS/credential client | source-verified; experiment |
| Strict schema | Pydantic 2.13.5 / project validators/codecs | raw/tests | required fields, extra forbid, strict integers, literals, hash revalidation | source-verified; experiment |
| Index/lifecycle | production manifest/pointers, dispatch and close paths | raw/tests | Manifest hash binds new identity; batches and queries bind capture; cancellation drains before writes | source-verified; experiment |

### Pre-mortem tracked test table

Source: R3_A2_DIGEST_V2_PREMORTEM.md. New functions are in test_knowledge_digest_v2.py; A2/E2 functions remain in their original tracked files. All rows distinguish implemented outcomes from catalogue proposals.

| Attack | Tracked test/evidence | Result or scope |
|---|---|---|
| UNI-01 dtype aliases | test_unknown_identity_domains_fail_closed | passed exact literals |
| UNI-02 NFC/NFD prefix | test_qwen_prompt_roles_and_exact_unicode_bytes | passed raw-byte distinction; blanket NFC artifact refusal not_run, outside decision 162c/E2 semantics |
| UNI-03 template homoglyph | test_unknown_identity_domains_fail_closed | passed closed template literals |
| UNI-04 modality casing/padding | test_unknown_identity_domains_fail_closed | passed no normalization |
| UNI-05 family spelling | test_unknown_identity_domains_fail_closed | passed exact family |
| ID-01 cross family | test_valid_gemma_binding_roundtrip_property; test_gemma_auto_bundle_binds_observed_identity_and_persisted_index; test_unknown_identity_domains_fail_closed | passed family/model/revision coupling and full run binding |
| ID-02 empty/null document hash | test_every_identity_field_is_required; test_gemma_family_limits_fail_closed; test_unknown_identity_domains_fail_closed | passed Qwen empty-prefix hash, Gemma nonempty |
| ID-03 role inversion | test_qwen_prompt_roles_and_exact_unicode_bytes; test_each_variable_embedding_field_changes_digest | passed Qwen role invariant and separate Gemma hashes; E2 owns verified Gemma role derivation |
| ID-04 ordering/set | test_unknown_identity_domains_fail_closed | passed exact text,image sequence; catalogue's lexical-sort proposal contradicts its stated sequence |
| ID-05 dimensions | test_gemma_family_limits_fail_closed; test_each_variable_embedding_field_changes_digest; A2 test_auto_freeze_refuses_another_embedding_identity_id_02 | passed domain/digest/vector/index equality |
| ID-06 token limit | test_gemma_family_limits_fail_closed; test_snapshot_identity_drift_refused_before_scoring | passed bounds and drift refusal |
| MIG-01 v1 stored bundle | test_stored_v1_bundle_is_refused_on_read_and_idempotent_replay | passed 500 auto_bundle_invalid, never served; proposed 410/409 status not introduced |
| MIG-02 missing defaults | test_every_identity_field_is_required; test_missing_identity_property | passed all ten fields required, not seven |
| MIG-03 service-info 0.1 | test_service_info_schema_and_echoes_fail_closed; test_service_info_client_closes_and_sanitizes_failures | passed sanitized refusal |
| MIG-04 mixed envelope | test_bundle_version_and_stale_identity_digest_are_rejected | passed v2-only envelope/threshold |
| MIG-05 legacy idempotency | test_stored_v1_bundle_is_refused_on_read_and_idempotent_replay | passed loader validates before return, no upgrade |
| CON-01 hot swap | test_per_batch_identity_is_required_even_when_service_info_is_stable; test_identity_drift_during_query_fails_before_freeze; test_wrong_document_batch_identity_cannot_publish_an_index | passed batch header and pre/post checks |
| CON-02 concurrent config reload | A2 test_concurrent_identical_freezes_share_one_bundle_and_jobs_overlap; test_auto_freeze_keeps_the_snapshot_captured_at_admission_con_01 | passed existing overlap/snapshot; hot-reload experiment not_run (frozen settings, no reload interface) |
| CON-03 missing/mismatched sidecar | test_missing_sidecar_never_serves_a_bundle_or_refreezes_its_operation; A2 test_stored_bundle_tampering_and_lost_bundle_fail_closed | passed missing record returns absent bundle, replay refuses; no unbound reads |
| CON-04 stale rights | A2 test_current_rights_and_transfer_heads_gate_every_surface_t1; test_auto_freeze_refuses_evidence_that_is_no_longer_current_id_06 | passed currentness gate retained |
| CON-05 close during await | test_close_drains_inflight_bound_freeze_without_artifacts; test_service_info_timeout_cancellation_and_capacity_release | passed admitted cancellation, new-call refusal, no artifacts |
| PRO-01 platform serialization | test_valid_gemma_binding_roundtrip_property | passed canonical JSON assertion on Windows; Linux runtime comparison not_run; no RFC 8785 claim |
| PRO-02 nonfinite thresholds | test_nonfinite_thresholds_fail_closed | passed NaN/+Inf/-Inf on all threshold floats |
| PRO-03 CRLF template | test_unknown_identity_domains_fail_closed | passed exact template allowlist |
| PRO-04 base64 endian | E2 test_base64_embedding_is_little_endian_float32; test_base64_encoding_round_trips_the_float_vectors | passed E2 server tests; knowledge client uses float-only; decoder changes not_run/out of scope |
| PRO-05 model traversal | test_unknown_identity_domains_fail_closed | passed pinned model |
| FAIL-01 inference failure | test_embedding_error_never_falls_back_to_lexical_freeze | passed 503/no files |
| FAIL-02 zero norm | A2 test_raw_cosine_fails_closed_on_undefined_input_t5 | passed existing scoring gate |
| FAIL-03 malformed info | test_service_info_http_rejects_duplicates_malformed_and_oversize; test_service_info_client_closes_and_sanitizes_failures | passed bounded/sanitized failure |
| FAIL-04 lost candidate | A2 test_bundle_refuses_incomplete_outcomes_and_foreign_rights_records | passed existing accounting gate |
| FAIL-05 nonfinite candidate | A2 test_raw_cosine_fails_closed_on_undefined_input_t5; test_raw_cosine_is_bounded_symmetric_and_scale_free_property | passed undefined-cosine refusal; proposed recorded-drop semantics not introduced |

### Configuration audit

| Value/behavior | Validated configuration path | Validation | Example/profile | Override/failure test | Literal class |
|---|---|---|---|---|---|
| family | knowledge.embedding.family / identity.family | exact approved family | Qwen/Gemma examples | unknown_identity_domains; Gemma freeze | configurable |
| model | knowledge.embedding.model / identity.model | pinned family/model | existing examples | unknown_identity_domains model/path cases | configurable |
| revision | managed knowledge.embedding.revision; external identity.revision | approved model pin; distinct backend_revision | artifact profiles/schema 0.2 | unknown_identity_domains revision; Gemma freeze | artifact-bound |
| dtype | managed embedding.dtype; external identity.dtype | exact literals; Gemma refuses float16; managed full settings equality | Qwen/Gemma examples | family_limits; variable_field_changes; drift | configurable |
| max_length_tokens | embedding.max_length_tokens / identity | strict positive integer; Qwen cap 32768, Gemma 8192 | existing examples | family_limits; variable_field_changes; drift | configurable |
| dimensions | embedding.dimensions / identity | strict positive width/native cap; Gemma closed MRL set; vector/index/full identity equality | existing examples | family_limits; variable_field_changes; A2 identity mismatch | configurable |
| modalities | embedding.modalities / identity | exact ordered allowlist; reject sets/aliases | Qwen text/Gemma text+image | unknown_identity_domains; variable_field_changes | configurable |
| prompt_template_id | identity.prompt_template_id | exact family/template coupling | code-owned E2 derivation | unknown_identity_domains; family_limits | protocol-bound |
| query_prompt_sha256 | managed instruction/E2 verified prefix / identity | required lowercase SHA; raw bytes/role separation | instruction/prompt-name profiles | required_fields; Unicode; variable_field_changes | artifact-bound |
| document_prompt_sha256 | E2 document prefix / identity | required lowercase SHA; Qwen empty/Gemma nonempty | document prompt profile | required_fields; family_limits; variable_field_changes | artifact-bound |
| threshold version | AutoThresholdSet.version | v2 only; hash revalidation | code-owned schema | v1_and_constructed; stored_v1 | protocol-bound |
| bundle envelope | AutoReferenceBundleBody.contract_version | v2 only | code-owned schema | bundle_version; stored_v1 | protocol-bound |
| raw instruction hash removal | v2 threshold schema | prefix hashes replace v1; old field forbidden | E2 identity | stored_v1; valid_gemma_roundtrip | protocol-bound |
| redundant model/revision/dimensions | threshold embedding fields | equality with nested identity | runtime-built threshold | constructed_invalid; Gemma freeze | safety-bound |
| service-info schema/path/echoes | configured base_url + /service-info | schema 0.2; consistent echoes; duplicate JSON refusal | external endpoint | schema_and_echoes; HTTP malformed/duplicates | protocol-bound |
| batch request/response headers | named EMBEDDING_IDENTITY_* constants | opt-in 0.2; exact captured SHA; missing/mismatch refusal | server-owned input_kind_header_v1 | server_binds; official_sdk; per_batch; wrong_document | protocol-bound |
| full index binding | persisted snapshot.embedding_identity | manifest hash/size; full equality; per-chunk checks | existing local index | Gemma persistence; unbound_snapshot; wrong_document | safety-bound |
| legacy None markers | ActivatedKnowledgeIndex/_PersistedSnapshot; optional result header | absence accepted only outside DV2; never inferred identity | disabled profiles | unbound_snapshot; per_batch missing header | safety-bound |
| provider/prompt owner | external prompt_owner/backend_extension_policy | server-owned for DV2; ordinary legacy paths preserved | existing external example | external_identity_requires_server_owned_prompts; role_header | configurable |
| endpoint/TLS/credential | OpenAIEmbeddingConfig.base_url/tls_ca_bundle/opaque credential | same client; no redirect/ambient proxy/retry/persistence | external example | HTTP redirect; SDK; external qualification | configurable |
| response byte cap | OpenAIEmbeddingConfig.max_response_bytes | incremental cap, malformed/duplicates refuse | existing profile | HTTP oversize with non-default 4096 cap | configurable |
| streaming granule 65536 / parser bounds | documented bounded codec/native limits | chunk never accumulates beyond cap; positive structural integer domains | protocol implementation | HTTP oversize; integer/domain cases | protocol-bound |
| concurrency/queue/batch | existing max_concurrent_requests and queue/batch settings | existing guards; info shares client active count | existing profiles | timeout_cancellation_and_capacity_release; A2 overlap | configurable |
| request/build/close budgets | request_timeout_seconds/public_request_timeout_ms/build_timeout_seconds/close limits | configured budgets enclose info/query/index; cancellation drains | existing profiles | timeout_cancellation; A2 deadlines; close_drains | configurable |
| temp/cache/output paths | existing project-local validated paths | no new runtime path; source-origin assertions | existing profiles/task scratch | index/server path tests; origin; mutant plugin | configurable |
| lifecycle | existing service/HTTP owner | same client; HTTP context; drain on cancel | existing profiles | close_drains; client close; SDK is_closed | configurable |
| Gemma merge auto_bundle block | KnowledgeAutoBundleSettings | explicit disabled block matches accepted profiles/schema | embedding-gemma2.example.yaml | all 94 gemma2_config tests | configurable |
| device/topology/RAM/VRAM/geometry/seed | unchanged settings | no new compute/load path or setting | existing profiles unchanged | unit gates reused; live resource tests not_run | configurable (unchanged) |
| wire names/status/message/order/empty-prefix | schema fields and fixed safe failures | closed literals, sanitized errors, full equality | code-owned protocol | Unicode/version/batch/failure tests | protocol-bound |
| fixture strings/vectors/keys/guards/mutants | labelled tests only | no production fixture fallback; 30 s guards test-only | tests only | 99 DV2 cases; 8 mutants | test-only |

All new/changed retained literals are covered above. Existing A2 threshold/media/fusion/normalization/rights/blob settings and their literals are unchanged; their accepted audit/tests remain authoritative. Approved pins, Gemma MRL/dtype/token domains and Qwen native upper bound are artifact-bound; empty-prefix semantics/digest hex are protocol-bound. Structural positive lower bounds are parser/protocol limits. No defect-class runtime literal is retained.

### Checks and actual commands

Common environment: canonical `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=<this worktree>/src with forward slashes; TMP/TEMP=<worktree>/.tmp/dv2-attempt1; CUDA_VISIBLE_DEVICES=-1. Hypothesis storage and every basetemp/cache are under owned scratch. Final mypy also uses MYPYPATH=<worktree>/src. Interpreter/pip origins verified. Versions: Python 3.12.10, Hypothesis 6.168.3, Pydantic 2.13.5, OpenAI 3.13.0, SDK httpx2 2.12.0.

| Check | Actual command/selection | Result/class |
|---|---|---|
| Origin | python -c import/assert worktree image_correction path; test_b3_best_effort.py::test_source_origin | passed source/CPU |
| Merge | pytest -o pythonpath=<src> -n 2 --basetemp=.tmp/dv2-attempt1/merge-pytest: source_origin, knowledge_auto_bundles, auto_bundle_service, index, server, external_qualification, gpu_lease, embedding_role_header, gemma2_config, gemma2_runtime | 356 passed / 4 skipped / 75 profile failures, repaired |
| Merge profile repair | same options, merge-profile-pytest, tests/unit/test_embedding_gemma2_config.py | 94 passed; 337 other passes and 4 skips reused |
| Affected DV2 | same options, final-pytest: source_origin, knowledge_digest_v2, auto_bundles, auto_bundle_service, index, server, external_qualification, knowledge_runtime, embedding_role_header, embedding_families, embedding_server_gemma2, legacy_wire, openai_embeddings, evidence_hash_scopes | initial 633 passed / 3 skipped / 19 arity failures, repaired |
| Corrected callers | pytest -o pythonpath=<src> -n 2 --basetemp=.tmp/dv2-attempt1/fix-pytest tests/unit/test_knowledge_digest_v2.py tests/unit/test_openai_embeddings.py tests/unit/test_embedding_role_header.py tests/unit/test_knowledge_external_qualification.py | 190 passed; all observed failures corrected |
| Added lifecycle/failure/sidecar | pytest -o pythonpath=<src> -n 0 --basetemp=.tmp/dv2-attempt1/lifecycle-pytest tests/unit/test_knowledge_digest_v2.py -k 'close_drains or embedding_error or missing_sidecar' | 3 passed; mock_contract |
| Explore properties | pytest -o pythonpath=<src> -n 0 --basetemp=.tmp/dv2-attempt1/explore-pytest --hypothesis-profile=explore tests/unit/test_knowledge_digest_v2.py -k property | 3 passed; 2000 examples configured/function |
| Mutants | canonical python .tmp/dv2-attempt1/run_mutants.py; copied src, -o pythonpath=<copy>/src, -p dv2_origin, -n 0 -x, only listed nodes; origins asserted before and inside pytest | 8/8 killed |
| Ruff | python -m ruff check <all 10 changed Python files> --cache-dir .tmp/dv2-attempt1/ruff; new-test delta after adding 3 tests | passed |
| Flake8 | python -m flake8 <all 10 changed Python files>; new-test delta after adding 3 tests | passed |
| Mypy runtime/new | python -m mypy --follow-imports=silent --cache-dir .tmp/dv2-attempt1/mypy-final <config, embedding_families, embedding_server, knowledge_auto_bundles, knowledge_production, knowledge_index, openai_embeddings, test_knowledge_digest_v2>; MYPYPATH=<src> | clean, 8 source files |
| Mypy old fixtures | same mypy, owned mypy-fixtures cache, test_knowledge_auto_bundles.py and test_knowledge_auto_bundle_service.py; MYPYPATH=<src> | 28 inherited diagnostics, verified outside changed hunks; open debt |
| Rules/diff | AGENTS.md bytes == CLAUDE.md; git diff --check | passed |
| Git | git add conflict paths | blocked canonical index.lock; no commit/push |

Reports: `reports/R3_A2_DIGEST_V2_CHECKS.txt`, `..._MUTANTS.json`, `..._MYPY_FIXTURES.txt`, `..._SOURCE_HASHES.json`. Full enormous failed-run logs were replaced by small summaries; no private payload retained.

### Targeted mutants

| ID | Changed-path mutation | Focused tracked regression | Result |
|---|---|---|---|
| M1 | threshold hash omits embedding_identity | test_each_variable_embedding_field_changes_digest | killed |
| M2 | required query hash defaulted | test_every_identity_field_is_required | killed |
| M3 | approved model/revision check bypassed | test_unknown_identity_domains_fail_closed | killed |
| M4 | threshold admits v1 | test_v1_and_constructed_invalid_thresholds_are_rejected | killed |
| M5 | per-batch hash comparison bypassed | test_per_batch_identity_is_required_even_when_service_info_is_stable | killed |
| M6 | snapshot identity comparison bypassed | test_unbound_snapshot_and_unavailable_identity_fail_closed | killed |
| M7 | post-query identity check bypassed | test_identity_drift_during_query_fails_before_freeze | killed |
| M8 | server echoes another identity | test_server_binds_opted_in_batches_without_changing_legacy_wire | killed |

### Evidence hash scope changes

DV2 changes no IMPLEMENTATION_FILES membership list. Changed bytes affect applicable Gemini reference-smoke, FLUX2 private HTTP, Qwen21 HTTP qualification, served Images Edit micro-batch/capacity-one, embedding live-smoke and managed-embedding implementation closures. Merge config bytes also affect configuration-dependent VLM/other transitive scopes. Incoming E2 scope additions stay intact. test_evidence_hash_scopes passed in the affected delta. No frozen evidence/report/nonce/ledger binding was regenerated.

Data scopes change: threshold canonical JSON gains v2 and the ten-field identity, replacing the instruction-only field; bundle-body digest gains the v2 envelope/threshold digest; new production manifests include explicit embedding_identity and therefore change manifest size/hash. Per-batch identity SHA covers only the ten-field canonical identity. Existing retrieval record/database digests, operation-key semantics and blob/rights hashes are unchanged. Qualification is required after integration; historical evidence retains its original meaning.

### not_run

Full suite/hosted CI (worktree restriction); Linux runtime comparison/live (Windows host); GPU/model load/download/install/cloud, quality/performance/calibration/E2 real-model requalification (not authorized); independent review (PM-owned); old mutants (unchanged targets); hot reload (unsupported frozen settings); base64 knowledge decoder or blanket NFC artifact changes (outside scope); merge/task commits (sandbox block), push (not authorized). No coverage percentage claimed.

### Self-review and lessons

Reviewed ten-field validation, Unicode/domain siblings, family/artifact/template coupling, versions and model-copy revalidation, index/query/batch races, durable manifest pointers, no fallback, current rights gates, concurrency, cancellation/HTTP lifecycle, TLS/credential ownership, source origins, configuration/literals, scopes, tests/mutants, docs and Git state. Selected changes contain no secrets/model artifacts. The final attack mapping is complete, but its pre-code timing gate was missed; reviewers must not treat it as pre-code evidence.

Lessons for PM: fixture helpers must not be called as plain functions; MYPYPATH is required for test-only mypy runs; verify helper signatures immediately (_field takes two args; wrong arity caused 19 regressions); mocked SDK guards need 30 seconds for lazy imports. Corrected affected tests were rerun. Late skill discovery and late test mapping are explicit process deviations. Windows PowerShell logs require UTF-16 decoding; keep tool command text below Windows command-line limits.

## Handoff

- **Current status:** REVIEWING CPU/source candidate; NOT READY for release. Merge/task commits BLOCKED by Git metadata permissions; independent reviews and inherited fixture typing debt remain open.
- **What was already done:** complementary conflicts resolved, both behaviors retained; missing profile block fixed; strict v2 with full index and per-batch identity implemented; 190 corrected affected tests + 3 lifecycle cases; 3 explore properties; 8 killed mutants; runtime/new-test mypy and all changed-file ruff/flake8 clean; small reports and separate merge/implementation patches saved. Cleanup appended below.
- **What the next agent must do:** check research table/process deviations; review only the delta/new probes; inspect incoming staging and final working tree; finish the merge first outside this Git sandbox, then stage/commit DV2. Use English messages without attribution trailers and the configured user identity. Triage 28 inherited fixture errors; complete DV2/E2 independent reviews; requalify affected evidence at PM integration. No push from this lane.
- **What must not be repeated:** full suite, model/GPU/cloud work, passing checks for identical bytes, old mutations, historical evidence rebinding, implicit v1 upgrades, unrelated cleanup, sandbox escapes or secret inspection.

### Git continuation

See `reports/R3_A2_DIGEST_V2_GIT_RESUME.md` for the exact merge-first then DV2 sequence. Both recovery patches apply cleanly in an isolated owned tree. They restore only tracked source/fixture deltas; current task files and the new test remain available for the second commit. No index relocation or sandbox escape was attempted. Configured identity observed: duongve13112002 / 71595470+duongve13112002@users.noreply.github.com. Real commit IDs remain not_run.

Additional literal/scope notes: `bind_identity=False` is the protocol opt-in default that preserves legacy calls; DV2 always requests True and then requires the batch header. It is protocol-bound, not a deployment setting or an identity fallback. For opted-in external requests, EmbeddingBatchResult.response_sha256 covers the validated response mapping plus the captured `_identity_sha256` header metadata; legacy response hashes keep their prior input. Per-batch identity SHA independently covers exactly the ten identity fields. No existing external evidence was rebound.

### Cleanup outcome

Removed owned scratch roots: .tmp/dv2-attempt1, .tmp/tests, .tmp/hypothesis, .pytest_cache. Removed 3700 files; reclaimed 257357495 logical bytes (245.44 MiB). Removed 0 links without traversal. No owned scratch remains; retained only the small task reports/patches. No model, venv, real secrets, runs evidence, ledger or unrelated task tree was removed. All test/mutation subprocess calls were awaited; no server was started outside tests. Broad OS process metadata enumeration was denied, so no unsupported global process-cleanliness claim or unrelated process termination is made.

## Merge of accepted R3-E2 attempt 2 into this branch (brief, 2026-10-07)

- **Context:** this branch (DV2, accepted at `597bec4`) merged R3-E2 attempt 1 (`95d2961`) and then added digest v2 identity binding: `EMBEDDING_IDENTITY_REQUEST_HEADER` on the extension headers, a raw-response path that stores `EMBEDDING_IDENTITY_RESPONSE_HEADER` as `_identity_sha256`, and `EmbeddingBatchResult.identity_sha256`. R3-E2 attempt 2 and its review fixes (`98edf97`, `2e79424`, `e8c5672`; accepted, Opus READY plus Sol READY) changed both official transports to return `EmbeddingRoleReply(response, acknowledged_input_kind)` whenever `extra_headers` is present, changed `_embed` and the role-probe paths (one input snapshot for both roles), and refuse an unacknowledged role (`_acknowledged_response`). `git merge r3-embedding-gemma2-20261007` conflicts in `src/image_correction/openai_embeddings.py` (async transport `create_embeddings`); the auto-merged rest is also inconsistent (async `_embed` uses `bind_identity` that the merged signature no longer declares; the sync transport lost the identity path).
- **Objective:** a merge result that keeps both accepted contracts exactly: (1) the E2 role contract (role header echo checked, one input snapshot per probe, `EmbeddingRoleReply` from both transports, injected transports without the seam fail closed); (2) the DV2 identity contract (identity requested only with server-owned prompts, identity read from the response header of the same raw response, never from the request, bound into `EmbeddingBatchResult.identity_sha256` on both sync and async paths, absent or malformed identity refused where DV2 refused it).
- **Invariant:** one raw response per request carries both echoes; each echo is read only from that response's headers; no path parses a body without the headers it needs, and a reply type that cannot carry a required echo is refused.
- **Research required before code:** none new; reuse the openai 3.13.0 `with_raw_response` rows in this file and in `R3_E2_EMBEDDINGGEMMA2_TASK.md`. Read both sides' diffs: `git diff 95d2961 597bec4` and `git diff 339e4a7 0334b7f`.
- **Configuration impact:** none expected (no setting changes on either side's contract). Confirm in the audit.
- **Tests:** the union of `tests/unit/test_knowledge_digest_v2.py`, `test_knowledge_auto_bundle*.py`, `test_embedding_role_header.py`, `test_embedding_server_gemma2.py` and the openai embedding client tests must pass unchanged; add regressions for the combined case (role plus identity headers on one request, sync and async; identity echo copied from the request is refused; role echo missing with identity present is refused). 3-5 targeted mutants on the resolved lines.
- **Handoff:** append "Merge resolution" here (resolution summary, Research evidence (reused rows), Configuration audit, checks, mutants, not_run, the four labels). The PM performs all Git operations.

### Merge resolution

#### Task brief (AGENT_TASK_TEMPLATE.md, completed before runtime edits)

- **Task name / responsible role:** accepted E2 attempt-2 / DV2 merge, implementer.
- **Task difficulty and assigned model / effort:** tier 2, high-risk evidence binding; user assigned GPT-6.1 Sol, high effort.
- **Preloaded skills:** repository config-audit and handoff-report.
- **Objective / expected output:** preserve both accepted contracts on sync and async paths; one raw response supplies both echoes, never request-derived acknowledgements.
- **Current status at pre-edit gate:** IMPLEMENTING.
- **What was already done:** PM started the merge; accepted diffs, callers, fixtures and raw-response evidence inspected.
- **Scope and affected files:** openai_embeddings.py, combined regressions and compatible legacy fixtures; this task and short plan/state links.
- **Acceptance criteria:** brief test union plus importers, static checks, 3-5 changed-line mutants, self-review and scratch cleanup.
- **Constraints and security cautions / What must not be repeated:** canonical venv read-only, worktree import origin and scratch; <=2 workers; no Git mutations, full suite, secrets, install, model/GPU/provider/network calls or old qualification replay.

#### Research required before code / Research evidence

No new external API: reuse the accepted installed-SDK research below. Questions answered: how to parse one raw response and retain both headers; where both accepted contracts meet; which auto-merges lost their binding seam.

| Question | Source/version | Raw or summary | Finding | Evidence class |
|---|---|---|---|---|
| Raw response and parsing | This task Research evidence; R3_E2_EMBEDDINGGEMMA2_TASK.md Attempt 2 Research evidence, OpenAI 3.13.0 | Reused summary | Sync and async with_raw_response.create expose response headers; both use synchronous parse with the SDK post-parser. No second request needed. | source-verified evidence reused |
| Accepted contracts | 95d2961..597bec4 and 339e4a7..0334b7f; current openai_embeddings.py, knowledge_production.py, embedding_server.py | Raw | DV2 carries the response identity in _identity_sha256; E2 requires EmbeddingRoleReply and exact role echo; probe snapshots remain immutable. | source-verified |

#### Configuration impact

None added or changed: restore accepted protocol composition, not deployment choices. Existing OpenAIEmbeddingConfig model/endpoint/TLS, dimensions, batch/character/response limits, concurrency and deadlines remain validated and consumed; backend_extension_policy still selects the role seam. KnowledgeEmbeddingSettings.prompt_owner and existing external profiles remain authoritative; identity requests require the server-owned role path. No device/dtype/memory/worker/image/inference/cache/output/lifecycle/profile default changes. bind_identity is the existing per-call protocol opt-in, now forwarded consistently in both clients.

#### Implementation plan / failure handling

1. Restore bind_identity forwarding and private signatures on both clients; keep role probes unbound and their single input snapshot.
2. Combine official raw-response decoding: parse once, overwrite identity evidence from the response header only when requested, wrap the same body and role echo.
3. Refuse missing role/reply seam and missing/malformed requested identity; retain exact digest comparison in the DV2 runtime and release capacity on failure.
4. Add real-SDK MockTransport combined cases; adapt only fixtures missing accepted E2 echoes/evidence, preserving assertions. Run scoped union, lint/types and 3-5 focused copied-source mutants with pytest origin assertions.
5. Self-review, finish audit/results and labels here, delete owned scratch, leave staging/merge completion to PM.

#### Completion report / resolution summary

- Restored async public/private bind_identity forwarding; added the matching sync opt-in. Both official transports now parse one raw response through _raw_embedding_role_reply and return EmbeddingRoleReply. The identity field is overwritten from that response's header, never its body or request; the role echo comes from the same response.
- Both clients require the role reply seam and exact role echo, then require a lowercase SHA-256 identity when requested. Valid differing identities still reach the existing DV2 exact-match refusal. No second HTTP call, prompt reformatting, identity default or fallback.
- Preserved E2's single immutable probe input snapshot and all auto-merged service identity derivation, policy/evidence verification and production bind_identity forwarding.
- Added 36 sync/async, query/document combined cases in test_embedding_combined_binding.py. The existing DV2 real-SDK fixture lacked E2's role echo: added the explicit response-side query-v1 header; every original assertion remains. The initial union's only failure was that fixture (1141 passed, 6 skipped); its focused rerun passed, then the final union passed.
- Self-review checked both transports/private signatures, raw-header provenance, body-forged identity rejection, missing/malformed echoes, role evidence/probe snapshots, unchanged plain wire shape, overload/deadline/cleanup ownership, configuration/literals, secrets and docs. No unresolved merge-code defect found. Accepted E2 residuals (including R-E2-1) remain unchanged and PM-owned.

#### Configuration audit

No setting, schema or profile value changed by this resolution. Accepted DV2 and E2 audits above/in the E2 task continue to cover inherited values; the merge-specific rows are:

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Identity opt-in on sync and async | Existing per-call bind_identity; OpenAIEmbeddingConfig.backend_extension_policy; KnowledgeEmbeddingSettings.prompt_owner | Requires the server-owned role path; False preserves legacy calls | configs/external-knowledge.example.yaml client/forbid; configs/services/embedding-gemma2.example.yaml server-role guidance | test_identity_opt_in_refuses_client_owned_prompts; test_combined_echoes_use_one_raw_response (True override, both clients/roles) | protocol-bound opt-in; configurable existing policy/owner |
| Response identity provenance | Existing identity request/response constants; internal _identity_sha256 | One raw parse; response header overwrites any body field | Existing DV2 0.2 wire, no profile choice | test_combined_echoes_use_one_raw_response: valid, missing, request_identity, uppercase and padded identity | protocol-bound |
| Reply/role evidence | Existing role header; backend_extension_policy and capability_evidence_path/_sha256 | EmbeddingRoleReply and exact role echo; policy-bound evidence still verified by runtime | Existing external-knowledge profile and Gemma guidance | test_injected_combined_reply_must_carry_both_echoes; test_combined_echoes_use_one_raw_response: missing_role/wrong_role; existing role-header evidence tests | protocol-bound echoes; configurable existing policy/evidence |
| Capacity and cleanup on failure | OpenAIEmbeddingConfig.max_concurrent_requests, request_timeout_seconds | Existing slot release/close path unchanged; failure cases verify zero active requests and HTTP close | Existing external-knowledge profile | Combined response/injected tests; existing OpenAI overload, timeout and close tests | configurable (unchanged) |
| Bounds/model/wire/body | OpenAIEmbeddingConfig model, endpoint/TLS, dimensions, batch/character/response bounds, encoding and retries | Existing validation unchanged; both headers sent on one existing bounded request | Existing external-knowledge profile | test_configuration_is_explicit_strict_and_rejects_unsafe_policy; test_input_type_batch_and_character_bounds_fail_before_transport; test_model_object_count_and_response_size_mismatches_fail; combined exact-body assertions | configurable (unchanged); protocol-bound wire |

Merge-only retained literals: False/True identity opt-in and None absence sentinel, SDK model_dump mode "python", _identity_sha256 and named headers/schema, error codes/messages and [0-9a-f]{64} are protocol-bound. New synthetic values, URLs, vectors, fault names, fixture role and test deadline are test-only. No artifact-bound, safety-bound or defect literal introduced; no hidden deployment/resource/platform default.

#### Checks

All pytest commands used the canonical interpreter, PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, forward-slash PYTHONPATH and -o pythonpath=<src under test>. The temporary plugin asserted package and openai_embeddings import origin in each worker/mutant, and redirected project_tmp to pytest basetemp. All temp/cache locations were owned .tmp/merge-check paths. Exact commands, selection and runner/plugin source are retained in reports/R3_A2_E2_MERGE_CHECKS.txt.

| Check | Result |
|---|---|
| Final brief union plus rg -l openai_embeddings tests (17 modules), -n 2 | 1142 passed, 6 skipped, 2 Starlette deprecation warnings; 167.73 seconds; Windows CPU unit/mock_contract |
| New combined regressions, initial focused run | 36 passed |
| Existing corrected SDK fixture, focused run | 1 passed |
| Ruff check, ruff format --check, flake8 on 8 changed/auto-merged Python files | Clean; one SIM117 test-only nesting fixed before final run |
| Configured mypy scope, project-local cache | Success: no issues in 179 source files |
| Merge-owned/runtime diff whitespace and AGENTS/CLAUDE equality | Passed; rule files untouched |
| Whole incoming diff whitespace (diagnostic only) | Existing accepted review markdown has trailing spaces/EOF blank lines in R3_E2_REVIEW_1_GEMINI.md and R3_E2_REVIEW_2_SOL.md; preserved verbatim |

#### Mutants

Five changed-line mutants in copied src trees; focused combined tests only, no xdist, -x; match count exactly one and import origin asserted. Full selections/commands/results: reports/R3_A2_E2_MERGE_MUTANTS.json.

| ID | Mutation | Result |
|---|---|---|
| M1 | Async public embed drops bind_identity | killed |
| M2 | Sync public embed drops bind_identity | killed |
| M3 | Raw helper copies identity from request | killed |
| M4 | Raw helper copies role from request | killed |
| M5 | Requested identity validation skipped | killed |

#### not_run / limits

Full suite, old mutants, fresh external research, remote serving, provider/network/model/GPU/Linux/H200, quality/performance/calibration and source-evidence requalification: not_run, outside this merge brief. Canonical venv unchanged/read-only; no dependency installation or real credential access. All Git mutations, staging, commit, push and merge completion: not_run, PM-owned. The recorded 17-module selection includes test-owned CPU loopback integration tests (one B3 loopback test, one external process-boundary test, four WP12 transport/TLS tests) that start and stop local listeners and processes; these ran and passed (corrected by the PM from merge review F1). No persistent service or worker started; pytest/mutant subprocesses completed.

#### Handoff

- **Current status:** REVIEWING; implementation and scoped checks complete, awaiting PM review/staging/merge completion; scratch cleanup blocked by automatic approval review.
- **What was already done:** both accepted contracts composed on sync/async paths; 36 new regressions, corrected compatible response fixture, final 1142-pass union, required static checks and five killed mutants. Incoming auto-merged changes retained.
- **What the next agent must do:** review this merge delta and audit; remove only inventoried .tmp/merge-check scratch without following its two directory links, from a permitted environment; PM stages the resolved file/new regressions/task records and completes the existing merge on r3-a2-digest-v2-20261007. Requalify affected source evidence in the R3 integration; retain accepted E2 residuals.
- **What must not be repeated:** Git operations by implementers, old research/model qualification/mutants, full suite in this worktree, passing checks on unchanged bytes, historical evidence rebinding, secret inspection or unrelated scratch cleanup.

#### Cleanup outcome

Automatic approval review rejected the validated, worktree-contained cleanup command before execution with "blocked by policy". It included nonrecursive removal of the two test-created directory links, a second no-follow inventory, and deletion of the owned scratch root. No alternate deletion mechanism or sandbox bypass attempted. **0 bytes reclaimed; 316,339,171 bytes in 10,812 ordinary files remain** under .tmp/merge-check, plus two untraversed directory links. Exact inventory: reports/R3_A2_E2_MERGE_CLEANUP.json. The command never executed, so both links remain. All three checks/mutant sessions exited; no agent-started persistent server/worker remains. This is an operational cleanup blocker, not a code finding. PM must remove the inventoried root in a permitted environment, preserving only the three small cited reports already under tasks/reports/.

## Merge review and PM acceptance (2026-10-08)

- Gemini READY ([R3_A2_E2_MERGE_REVIEW_1_GEMINI.md](R3_A2_E2_MERGE_REVIEW_1_GEMINI.md)) and Sol READY ([R3_A2_E2_MERGE_REVIEW_1_SOL.md](R3_A2_E2_MERGE_REVIEW_1_SOL.md)): no P0-P2; both contracts hold on sync and async paths. Sol F1 P3 (loopback tests mislabelled not_run) corrected by the PM in the not_run paragraph above.
- **Accepted** in CPU/source scope; merges with the R3 batch. Residuals: Gemini R-E2-1 P3 (direct `create_managed_embedding_app(prompts=...)` helper accepts a metadata dictionary standalone; production composition binds it) and the accepted E2 residuals. Source requalification and live gates run after the R3 batch merge.
