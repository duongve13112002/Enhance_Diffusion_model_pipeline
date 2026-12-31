> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Independent merge review 1 - Sol

Date: 2026-10-08. Assignment: fresh independent GPT-6.1 Sol reviewer, high effort. No implementation authorship or delegated review. Scope: accepted R3-E2 attempt 2 merged into accepted digest v2; Windows CPU/source acceptance only.

## Current status

READY with one non-blocking P3 reporting finding; operational scratch cleanup is policy-blocked. No P0, P1 or P2 merge-code finding. Both contracts survive the conflict resolution and interacting auto-merges; neither header/evidence domain supplies the other.

Reviewed merge `04cc57b94fa5dfbd2bf7d58bb9fa5b941ce83723`, parents `42a67d13f4e306f68e677d29d737acb512061c82` and `0334b7f1aed5fc4df63331e39acbc07071cab458`, branch `r3-a2-digest-v2-20261007`. Observed HEAD `0978ddc01f1a6fe56cdf66dd0feea43ae51b4a0c`: only the later Gemini review and merge cleanup report differ from the target. Runtime, configuration and tests equal the requested merge. Initial tracked worktree was clean.

Read the requested merge brief/invariant/report and E2 attempt-2 role contract before testing. Inspected both parent diffs, combined diff and per-file blob provenance. The substantive composed runtime files are `openai_embeddings.py`, `embedding_server.py`, `knowledge_production.py` and `knowledge_runtime.py`; the Gemma profile composes its E2 comment and existing explicit disabled A2 section. Incoming role/server tests equal the accepted E2 parent; auto-bundle tests equal the accepted DV2 parent. The only changed existing DV2 test adds the independently scripted role response header and retains its assertions.

## Findings

### F1 - P3: merge report misclassifies real loopback tests as not run

- **File:line:** `tasks/R3_A2_DIGEST_V2_TASK.md:304` (also the same paragraph's claim that no service started).
- **Bug class / root cause:** evidence-class and execution-boundary accounting; an importer-based selection includes real serving tests while the handoff labels live serving sockets and network work `not_run`.
- **Steps:** inspect `tasks/reports/R3_A2_E2_MERGE_CHECKS.txt:8` and its final 17-module selection/pass record. Follow `test_knowledge_external_qualification.py:145` to `process.start()` at line 153 and HTTP readiness at line 159; follow `test_wp12_outbound_tls.py:155` and the other three transport tests to `world.server()`; follow `test_b3_cluster_smoke.py:1166` to its real owned loopback test. The author's recorded command has no exclusion of these cases.
- **Observed versus expected:** the recorded successful selection exercises test-owned loopback HTTP/TLS listeners, processes and transport connections. The report says live serving sockets and network work were not run and no service started. Expected: distinguish these CPU loopback integration tests from in-memory contract doubles, remote/provider work, and persistent services.
- **Why it matters:** the handoff gives an incorrect execution boundary and evidence class. It does not invalidate the merge's header checks or establish any provider/model qualification.
- **Minimal fix:** correct that paragraph and checks classification to record test-owned CPU loopback integration, while retaining remote/provider/model/GPU/quality work as `not_run`; distinguish stopped test listeners from persistent services. No code or test change required.
- **Proof:** reasoned from the exact recorded selection and complete listener/request paths. In this review the network guard independently blocked the HTTP readiness call in the process-boundary test; it was not allowed to qualify a transport. No author live test was replayed successfully.
- **Sibling sweep:** one B3 loopback test, one external process-boundary test and four WP12 transport/TLS tests share this class. This review excludes their network execution. No real credential or provider exposure is inferred.

## Coverage table

| Dimension / bug class | Coverage and observed result |
|---|---|
| Conflict and all interacting auto-merges | Both parent diffs and combined diff; sync/async forwarding, raw transports, evidence loader/adapter, server derivation, profile and fixture union inspected. No lost seam/signature found. |
| Disjoint inherited changes | Parent blob checks identify unchanged accepted A2 configuration, API, import/store, unicode/generator, retrieval, hash scopes and task/report additions; their caller effects were swept. No unrelated merge rewrite. |
| Ten-field DV2 binding | `EmbeddingRunIdentity`, `AutoThresholdSet`, canonical revalidation; persisted hash-bound index identity, document batches, query batches and pre/post identity comparisons. Missing/v1/drifting identity refuses; no lexical fallback or write on failure. |
| Role capability evidence | Policy selects the exact evidence schema; verifier binds protocol/revision/route/URL/model/backend revision/dimensions/encoding; production adapter requires role evidence for server ownership. Plain/absent/foreign evidence refuses. |
| One raw response / header provenance | Both official transports use `_raw_embedding_role_reply`; one request/body parse, independently read response headers, body identity overwritten. Combined sync/async query/document regression matrix passes. |
| Cross-contract masking | Missing/wrong role with valid identity refuses; missing/malformed identity with valid role refuses. Additional swapped-domain, duplicate-header, body-role spoof and prior-response leakage probes pass. |
| Legacy transport and identity | Plain requests retain bare response and no extension headers; role-only requests retain acknowledgement; legacy indexes remain curator-only. Accepted regression tests retained. |
| Probe input consistency | Both probes use one immutable bounded snapshot before query/document requests; text-changing caller and same-vector tests refuse false role qualification. |
| Server identity | Metadata derives from settings and verified named prompts; composed worker receives the same prompt record; full served model/revision/settings agreement retained. |
| Bounds / failures / lifecycle | Model/vector/input/response bounds, overload/deadline/cancellation, request capacity release and owned close covered by importer suite and both-header failure probes. No persistent review worker remains. |
| Secrets / network / environment | Canonical venv read-only; no install/model/GPU/provider calls or real `.secrets/` inspection. Generated test-owned credentials only. Connections guarded, with only Windows stdlib asyncio socketpair exempted. See harness accounting below. |
| Configuration / literals | Row-by-row audit below; no changed deployment default, ignored setting or unclassified merge literal found. |
| Research / docs / evidence | Installed SDK source verified against reused research rows; F1 is the only reporting defect. No inference from HTTP admission to quality/live acceptance. |

## Research evidence

| Source / version | Read | Finding | Evidence class |
|---|---|---|---|
| Both requested task files at `04cc57b` | raw; existing research reused | Required independent DV2 and role contracts, settings/audits and accepted residual boundaries | source-verified |
| Installed OpenAI 3.13.0 `resources/embeddings.py`, `_legacy_response.py` | raw | Both raw wrappers call the existing create route; synchronous `parse()` and response `headers` apply to both clients; parse preserves the SDK post-parser | source-verified |
| Installed environment | metadata; import assertions | Python 3.12.10, pip 25.0.1, OpenAI 3.13.0, pytest 9.1.1, Hypothesis 6.168.3, Pydantic 2.13.5; package/client origin from selected worktree or mutant tree | experiment |
| Independent HTTP MockTransport probes | real SDK, labelled in-memory HTTP doubles | Duplicate/crossed/missing echoes and body spoofing cannot reuse a prior request's headers | experiment / mock_contract |

## Configuration impact and audit

Review-only: no runtime, schema or profile edits. Audit of the composed operational values (other inherited rows remain in the accepted task audits):

| Value / configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|
| Per-call `bind_identity` | Role/server-owned path required; forwarded through both clients | External knowledge / Gemma server-role guidance | Combined tests with True, client-owned refusal | protocol-bound |
| `backend_extension_policy`, `prompt_owner` | Policy/schema allowlist and role-qualified adapter | External knowledge / Gemma profile | Plain/absent/foreign evidence, production composition, probe-policy tests | configurable |
| `capability_evidence_path`, `_sha256` | Bounded project-local file, content hash, exact selected schema/service | External knowledge profile | Evidence mismatch, malformed/hash/path and identity property tests | configurable |
| Role header, values and reply seam | Exact query-v1/document-v1 response echo; typed reply required | Existing role wire | Sync/async combined failures, swapped/duplicate/body-role probes | protocol-bound |
| Identity request/response header, schema 0.2, `_identity_sha256` | Response-only overwrite, lowercase 64-hex; runtime exact equality | Existing DV2 wire | Missing/request-derived/recased/padded/body-forged/different identities | protocol-bound |
| `identity.family` | Exact approved family and family coupling | Qwen/Gemma profiles | Unknown domains; valid Gemma binding | configurable |
| `identity.model` | Approved family/model coupling | Qwen/Gemma profiles | Unknown model/path and mismatch cases | configurable |
| `identity.revision` | Exact approved immutable model revision | Artifact profiles / service-info | Unknown/drifting revision refusal | artifact-bound |
| `identity.dtype` | Exact family-compatible literal | Qwen/Gemma profiles | Family limits and variable-field digest tests | configurable |
| `identity.max_length_tokens` | Strict bounded integer / family cap | Qwen/Gemma profiles | Token limit override and drift tests | configurable |
| `identity.dimensions` | Strict width / family limits / vector and index equality | Qwen/Gemma profiles | Variable width and mismatched-vector/index tests | configurable |
| `identity.modalities` | Exact ordered allowed sequence | Qwen/Gemma profiles | Unknown/set/recased/order cases; variable digest | configurable |
| `identity.prompt_template_id` | Exact family/template coupling | Existing E2 derivation | Unknown template/family tests | protocol-bound |
| `identity.query_prompt_sha256` | Required lowercase hash of exact prefix bytes | Managed instruction / verified Gemma prompt | Required fields, Unicode, variable digest and drift | artifact-bound |
| `identity.document_prompt_sha256` | Required lowercase hash and family-specific role invariant | Verified Gemma document prompt; Qwen empty prefix | Required fields, family limits and drift | artifact-bound |
| Persisted identity and digest comparison | Canonical revalidation and full run/index/batch equality; no legacy defaults | Existing snapshot manifest | v1/index/missing/per-batch/drift refusal tests | safety-bound |
| Model/endpoint/TLS/input/batch/response limits | Existing strict config and both transport paths retained | External knowledge example | OpenAI configuration, input/vector/response failures and exact request assertions | configurable |
| Concurrency and deadlines | Existing config, slot accounting and bounded ownership retained | Existing service profiles | OpenAI overlap/overload/cancel/close/deadline tests; combined failures release capacity | configurable |
| Prompt names/records and served identity | Settings match selected verified prompt names; composition pins worker record | Gemma example | Server identity derivation, changed fields/names and composition tests | configurable names; artifact-bound prompt bytes |
| Internal mode, sentinels, codes and regex | `model_dump` python mode; explicit None/False opt-in; named safe failures; exact SHA syntax | No deployment profile choice | Combined positive/negative tests | protocol-bound |
| Synthetic vectors, URLs, credentials and probe guards | Labelled test data only | Test fixtures | Focused mock/contract tests | test-only |

Device/dtype/memory/workers/geometry/inference/cache/output choices and lifecycle defaults have no merge-resolution change. No source-embedded deployment/platform default introduced.

## Checks and commands

Let `W` be this worktree, `S=W/src`, `T=W/.tmp/review-merge-sol`, and `P=D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`. Forward slashes were used in pytest pythonpath values. Every command set `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=S`, `REVIEW_EXPECTED_SRC=S`, `TEMP=TMP=T`, `HYPOTHESIS_STORAGE_DIRECTORY=T/hypothesis`. The runner and each pytest worker asserted both `image_correction` and `openai_embeddings` import origins. `project_tmp` was redirected to each test's basetemp.

- **Selection:** `rg -l openai_embeddings tests --glob '*.py'`, deduplicated with `test_knowledge_auto_bundle_inputs.py`, `test_knowledge_auto_bundles.py`, `test_embedding_server_gemma2.py`: 17 modules, including all brief tests and combined binding tests.
- **Union command:** `P T/run_review.py <selection> -o pythonpath=S -o cache_dir=T/pytest-cache-fixed --basetemp=T/pytest-union-fixed -n 2 -q`.
- **Additional probes / explore:** `P T/run_review.py T/test_review_probes.py tests/unit/test_knowledge_digest_v2.py tests/unit/test_embedding_role_header.py -k 'property or test_role_evidence_naming_any_other or test_role_evidence_schema_admits or header_domains' --hypothesis-profile=explore -o pythonpath=S -o cache_dir=T/probe-cache --basetemp=T/pytest-probes -n 2 -q`.
- **Mutants:** `P T/run_mutants.py`; each copied `src` had no links, explicit copied-source PYTHONPATH/pythonpath, pre-pytest/worker import assertions, separate basetemp, `-n 0 -x`, only the selected combined regression.

| Check | Result |
|---|---|
| Union after correcting reviewer guard | 1136 passed, 11 skipped, 1 guard-blocked live-loopback case, 2 Starlette deprecation warnings; 146.24 s. All executable in-scope tests passed. |
| Additional headers/request-isolation probes | 10 passed: five faults x both clients; independently scripted response sequence; exactly two requests and closed HTTP owners |
| Expanded properties | 5 passed under explore (2000-example profile): 3 DV2 properties and 2 role-evidence properties |
| Final exclusion check | Process-boundary test marked skipped before setup, 1 skipped; no successful network qualification. Combined accounting: 1136 in-scope passes, 6 platform skips, 6 network cases excluded/blocked. |
| Reviewer M1 | Missing identity response header falls back to forged body identity: killed by missing_identity combined test (DID NOT RAISE), sync query; 1 failed, -x |
| Reviewer M2 | A combined identity opt-in exempts the reply from the role check: killed by missing_role combined test (DID NOT RAISE), sync query; 1 failed, -x |
| Git/source boundary | Merge parents/branch confirmed; runtime and tests equal target; no tracked implementation/config/test changes |

**Reviewer harness accounting:** first broad socket guard also blocked Windows `_fallback_socketpair` during asyncio setup: 833 passed, 83 failed, 228 setup errors, 4 skips. This was a reviewer error, not implementation evidence; the rerun has a concrete cause. The corrected guard allows only that exact standard-library internal path and still blocks transport connections. One live process-boundary test had not been excluded initially: its listener started, the attempted readiness connection was blocked, and its `finally` stopped/joined the child. It is recorded as blocked/out of scope, not a passing test. No provider/model request completed. No additional suite replay was needed; the passing corrected results were reused.

## not_run

- Lint, formatting, mypy, author's mutants, full suite: no concrete suspicion warranting replay; worktree/reviewer scope.
- GPU/model/provider/remote network calls, downloads/install, quality/performance/calibration, source-evidence requalification: outside authorization.
- Successful actual loopback integration: excluded B3 `test_real_owned_loopback_tls_keys_plaintext_and_port_release`; external qualification `test_external_production_runtime_crosses_a_real_process_boundary` blocked then excluded; four WP12 TLS transport tests excluded. No claim these six passed here.
- Six symlink/POSIX/Linux cases: unavailable on this Windows host. Linux/H200 execution: unavailable/not authorized.
- Commit, push and other Git mutations: explicitly prohibited. No accepted residual or frozen evidence rebound; no other agent's scratch removed.

## What was already done

Independent conflict/auto-merge contract review, focused regression union, 10 extra sibling probes, 5 explore properties and 2 distinct reviewer mutants. Runtime fixes are not needed for this verdict. The requested review document is the only new durable file.

## What the next agent must do

PM triages F1, corrects the execution/evidence wording, and removes the inventoried scratch from a permitted environment. Keep this READY verdict scoped to the CPU/source merge; preserve accepted E2 residuals and perform separately authorized integration/source requalification/live/quality gates. No new implementation attempt is required for the P3 report correction.

## What must not be repeated

Do not rerun passing unchanged-byte tests or old mutants; do not reinterpret a blocked/excluded socket test as a pass; do not inspect real secrets or expand live/provider/GPU scope; do not commit/push this review on the reviewer's behalf without the applicable PM instruction.

## Cleanup

Automatic approval review rejected the validated worktree-contained no-follow cleanup command before execution with `blocked by policy`. No deletion ran; **0 bytes reclaimed**. Remaining: `.tmp/review-merge-sol/` contains **105130448 logical bytes**, 9461 ordinary files (including the inventory), 6071 directories and 2 untraversed test-created directory links. Inventory: `.tmp/review-merge-sol/cleanup-inventory.json`. The links are the two `pytest-union*/popen-gw0/test_resolution_refuses_bundle0/owned-root/tls-link` entries. PM must remove only this owned root from a permitted environment, unlinking those entries without traversal; no alternative deletion or permission bypass was attempted. All review test/mutant sessions completed, and the stopped process-boundary listener's child was joined by its test teardown. Other scratch/evidence remains untouched.

VERDICT: READY
