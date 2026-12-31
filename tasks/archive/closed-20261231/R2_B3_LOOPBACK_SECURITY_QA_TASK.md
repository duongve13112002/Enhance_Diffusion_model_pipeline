> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# P3 independent QA: loopback-test credential boundary

## Task brief

- **Task name:** Independent security review of the frozen B3 credential-context patch.
- **Responsible role:** Security QA; PM owns acceptance and integration.
- **Task difficulty and assigned model:** Hard and high-risk (security). Under AGENTS.md section 13 (decision 101), work written by Sol is reviewed by two fresh reviewers in parallel:
  - Codex GPT-6.1 Sol (`gpt-6.1-sol`, same family). It owns the completion section of this brief and `.tmp/review/QA_REPORT.md`.
  - Claude Opus 5.5 (`claude-opus-5-5`, agent `opus-qa-high`, cross-family, replacing Sonnet because the work is high-risk). It writes only `.tmp/review/OPUS_QA_REPORT.md`.
  - The PM accepts only when both reviews are READY, or when every finding is resolved.
- **Frozen candidate (2026-10-01):** 30 files, manifest `.tmp/review/candidate-manifest.json`, which is a copy of `.tmp/pm-continuation/b3-p3-candidate.json` in the canonical checkout. All 30 SHA-256 values match the author worktree, base `c552c5a`.
- **Reasoning effort and reason:** High; this changes credential resolution and must preserve normal deployment while rejecting cross-root/cross-mode authority mistakes.
- **Preloaded skills:** Read `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md` completely before review, plus AGENTS.md, required onboarding and lessons.
- **Objective:** Independently demonstrate that the explicit test mode never silently loads real keys, leaves loopback, relaxes TLS or confuses its evidence with normal mode.
- **Current status:** Prepared, not assigned. QA checkout `codex/b3-loopback-security-qa`, `.tmp/worktrees/b3-loopback-security-qa-20260928`, base `c552c5a`; no author candidate has been applied. PM supplies frozen file hashes and inputs before starting.
- **What was already done:** User approved explicit standalone loopback test mode with security QA and clarified opaque real-key runtime use is allowed normally. Implementation scope/design/amendments are in `R2_B3_LOOPBACK_SECURITY_TASK.md`; N048 records the source rationale. Qwen is an independently reviewed branch, not part of this candidate.
- **Scope and affected files:** All frozen config/credential resolution/service-client/evidence changes and callers, exact import closures, explicit example profile, tests and audit. Candidate runtime/config/tests are read-only. QA-owned probes/report belong under this checkout's `.tmp/review/`; append completion to this brief.
- **Expected output:** READY or NOT READY with reproducible findings, exact file:line evidence, tested candidate hashes, actual commands/results, configuration audit, risks/unrun gates and four-part handoff. No fixes to author source.
- **Acceptance criteria:** Matrix below; no missing audit row or reproducible release blocker. READY means CPU/source acceptance only, never model-backed B3 or production authentication certification.
- **Constraints and security cautions:** Shared canonical `.venv` read-only; explicit own source/TMP/cache and application/mutant origin assertions. No installs, internet, real `.secrets`, provider/GPU/model calls, weights, held-out data, historical report rewrite, commits/merge/push or subagents. Bounded test-only loopback TLS servers and generated dummy keys are permitted and must be cleaned up. Never inspect canonical secret contents to prove an absence of access.
- **What must not be repeated:** No implicit mode, `.tmp` allowance in ordinary loading, production-key copying/fallback, unverified SSL, remote redirects/proxies, test-evidence promotion or fabricated external-live result.

### Configuration impact

Reviewer changes none. Independently audit each implementation row: explicit mode/disabled default, direct temporary credential project root, listener eligibility, outbound destination/TLS/key rules, provider/acquisition exclusion, nullable HF token and token-use flag refusal, context propagation/isolation, selective hash/report context and existing credential/TLS/lifecycle limits. Use the schema/profile/override or failure evidence in the author's table; unresolved or unclassified values are defects, not assumptions.

## Independent probes

1. Normal absent/null mode still resolves only canonical direct `.secrets` children with unchanged bounds/ACL/redaction. Active mode maps logical names only into its explicit `.tmp/<run-id>/.secrets`; missing dummy files/root never consult canonical real credentials. Use test-owned spy loaders, not actual secret access.
2. Exercise each inbound and outbound path for VLM, SAM, SDXL Images Edit, embedding, knowledge and correction through real configuration/composition functions. Directly constructed, nested/mutated or duck-typed objects must not activate the exception without full validation. Two simultaneous profiles using equal logical filenames and different dummy keys remain isolated with no global state.
3. Attempt traversal, absolute/foreign-drive/UNC/device paths, aliases, symlink/junction escapes, case/separator differences, missing files, wrong permissions and over-limit/key-format material. Public CA files must not resolve into either canonical or temporary private credential directories. Report host-limited link tests as skipped, not proven.
4. Reject wildcard/remote/hostname listener binds, proxy/plaintext service transport, remote/DNS/plaintext external destinations, provider credentials and acquisition before loading or connecting. Preserve the existing external-deployment flag semantics and narrowly allowed owned managed llama.cpp loopback HTTP path. Check redirects and ambient proxy handling separately from initial URL validation.
5. Test actual dummy TLS handshake/key success, wrong-key 401, wrong/expired CA or certificate, hostname mismatch, plaintext refusal and bounded shutdown. Confirm no key appears in errors/repr/logging or outputs. Label these CPU loopback tests, not inference.
6. Exercise nullable HF token resolution and explicit token-use flags on every changed bootstrap caller; the missing token refuses before read/acquisition. Also inspect CLI acquisition/network overrides without an HF token: enabling test mode must not become ineffective merely because a command-line flag bypasses the profile setting. Existing normal configured/default token behavior remains unchanged.
7. Mode/root differences must affect relevant selective service/HTTP hashes and served-report validation. Tampered, missing or cross-mode identity fails closed. The old anonymous Images Edit qualifier refuses this test mode; it must not claim `credential_loaded: false` for a credential-backed run. Old reports remain immutable. Whole-profile null-field hash drift must be inventoried rather than hidden.
8. Use independently chosen copied-source mutations for mode/loopback/root validation and propagation/evidence checks. Assert the mutated import path and distinguish failures from redundant guards versus accidental test setup. Run relevant regression/static/type/closure checks. PM owns final combined Qwen+B3 full suite and GPU evidence refresh.

## Completion report

**Verdict: NOT READY.** Independent reviewer model: `gpt-6-sol` (PM substitution for unavailable `gpt-6.1-sol`). Full reproduction, eight-probe matrix, commands, results, configuration audit and handoff are in [QA_REPORT.md](../.tmp/review/QA_REPORT.md). This reviewer did not author the frozen candidate or read the parallel Opus report.

**Work completed:** Verified all 30 candidate SHA-256 values against `.tmp/review/candidate-manifest.json` before reviewing and again after testing. Wrote only `.tmp/review/assert_origin.py`, `.tmp/review/test_independent_security_qa.py`, `.tmp/review/probe_whole_profile_hashes.py`, `.tmp/review/QA_REPORT.md` and this completion section. No source/config/candidate-test edit, commit, push, stash or merge.

**P1 finding:** A temporary private certificate at `.tmp/<run-id>/.secrets/tls.crt` is accepted as a public outbound CA. `config.py:4373-4381` requires only CA presence; `outbound_tls.py:49-63,66-90` excludes the canonical `.secrets` but not the B3 temporary private tree. The independent dummy-certificate test fails because `resolve_ca_bundle` does not raise. Fix with context-aware resolved-path exclusion, including link targets, at all outbound CA consumers; put public CA material under a separate project-local `tls/` path and add negative/positive regressions. No actual `.secrets` file was read. No other candidate P0-P3 finding was established.

**Result and evidence:** With the mandated canonical `.venv`, worktree `PYTHONPATH`, project-local `TMP/TEMP/TMPDIR`, disabled user bytecode/site and offline flags, every test run first passed `python .tmp/review/assert_origin.py`. The final independent probe file gave **1 failed (P1), 26 passed**; excluding the known P1 test gave **26 passed, 1 deselected**. The four-file candidate B3/service/TLS selection gave **114 passed, 1 skipped** (Windows symlink privilege). A broader 13-file regression selection gave **671 passed, 6 skipped, 1 deselected, 1 failed**; the failure is `test_cli.py:19` because this QA worktree has no `.venv` while the brief requires the canonical environment. Four redirect/transport tests gave **7 passed**. Ruff passed all 17 changed source files and three QA-owned probes; mypy found no issue in 17; exact import-closure tests passed within the broad selection; `git diff --check` passed. Two independently chosen copied-source context/identity mutations were killed with asserted import origins; four author mutations passed when independently rerun. Seven normal profiles showed whole-profile hash drift from the added null field. These are CPU unit, contract and dummy-loopback TLS results, not inference or production authentication evidence. Exact command lines and skip reasons are in the full QA report.

**Eight probes:** (1) normal/scoped key isolation passed; (2) six inbound profiles, outbound factories, concurrent contexts and constructed/duck-typed refusal passed; (3) path grammar/size checks passed but the public CA boundary failed (P1), Windows link test skipped; (4) listener/destination/provider/acquisition and redirects/proxies passed in exercised CPU paths; (5) dummy TLS key, CA, hostname, expiry, plaintext and teardown checks passed; (6) nullable HF token and eight CLI override combinations refused acquisition/read; (7) selective hash/report identity checks passed while normal full-profile null-field drift was inventoried; (8) two independent and four candidate mutations, regressions, Ruff, mypy and exact closure checks passed subject to the P1 finding.

### Configuration audit

Reviewer changes no runtime setting. Each row audits the frozen implementation and maps to the detailed evidence in `QA_REPORT.md`.

| Value or behavior | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Explicit mode/disabled default | `RuntimeSettings.loopback_test_security` | Literal v1, standalone, no extras | Six service examples `null` | Unknown/extra/normal-null probes | safety-bound |
| Temporary root | `credential_project_root` | Direct canonical `.tmp/<run-id>`, existing directory | B3 overlay | Two roots, nine invalid path forms, missing root | configurable |
| Root grammar and length | Same | Canonical spelling, 128-character cap, no link | B3 overlay | Invalid-form and missing-root failures; Windows link skip | safety-bound |
| Logical credential leaves | Existing service key file fields | Unchanged direct-child `SecretLoader` | Six service examples | Six-path isolation, missing/oversize/invalid leaf | configurable |
| Context selection/no fallback | Derived `service_credential_root` | Revalidate and match on lazy read | B3 overlay | Independent normal/scoped, cross-root mutant | safety-bound |
| Inbound bind/TLS/key values | Existing listener fields | Existing validators and TLS preflight | Six examples | Six compositions, two live dummy listeners | configurable |
| Inbound test restriction | Same plus mode | Loopback literal, service TLS/key, no proxy/remote | B3 overlay | Wildcard/proxy/plaintext/missing-key failures | safety-bound |
| Inbound key grammar | `inbound_api_key_file` | Bearer token and minimum length | Existing examples | Service-boundary regressions | protocol-bound |
| Outbound URL/CA/key values | `base_url`, `tls_ca_bundle_file`, `service_api_key_file`, `allow_remote_endpoint` | Existing URL/TLS/client validators | Correction/knowledge examples | Client factories, outbound TLS tests | configurable |
| Outbound test restriction | Same plus mode | Loopback HTTPS, CA and key; managed child exception | B3 overlay | Remote/DNS/plaintext/missing-value and child positive | safety-bound |
| **Public CA private-root exclusion** | `tls_ca_bundle_file` plus active root | **Missing temporary `.secrets` exclusion** | B3 public `tls/` guidance | Independent dummy-certificate failure | **defect** |
| Provider/acquisition values | `policy`, Gemini, `model_setup`, knowledge embedding | Existing validators | Six examples | Cloud/download/HF/CLI refusal tests | configurable |
| Test provider/acquisition exclusion | Same plus mode | Cloud/Gemini/download/token refused | B3 overlay | Invalid-profile and eight CLI cases | safety-bound |
| Nullable HF path/token use | `model_setup.hf_token_file` | Explicit null; token request requires path | Four model-owning examples | Candidate nullable and independent four-caller probes | configurable |
| Evidence mode/root | Derived validated identity | Selective hashes, served-report comparison | B3 overlay | Two-root, tampered/missing identity, identity mutant | safety-bound |
| Anonymous qualifier refusal | `select_served_binding` plus mode | Refuse before runner | B3 guidance | Candidate refusal test | safety-bound |
| Existing limits/lifecycle | `SecretLoader`, TLS/CA, server teardown | Size, ACL, peer/hostname, bounded shutdown | Existing examples | Focused service/TLS/secrets tests | safety-bound |

Retained `temporary_credentials_v1` and evidence keys are protocol-bound; root grammar/cap, loopback literal set, TLS/key requirements and disabled default are safety-bound; generated test keys/certificates/ports are test-only. No GPU, resource, image, retry, cache, output or lifecycle default changed. The public CA omission remains a release-blocking defect.

**Problems, risks and remaining work:** Fix P1 and re-freeze/review. The combined Qwen+B3 full CPU suite, canonical-worktree `doctor` and Windows launcher, Linux CI, junction behavior, GPU/model/cloud/provider calls, B3 launcher, keyed Images Edit qualifier, visual/quality/performance, public deployment and Git delivery are **not_run**. Existing reports were not edited or rebound. No recurring mistake arose in this review requiring a `LESSONS_LEARNED.md` edit.

## Handoff

- **Current status:** `REVIEWING`, **NOT READY** pending P1 fix and independent re-review.
- **What was already done:** All 30 frozen hashes verified twice; eight probes, CPU dummy TLS, copied-source mutations, regressions, static/type/closure checks and full-profile hash-drift inventory completed. The detailed report and test probes are under `.tmp/review/`.
- **What the next agent must do:** Repair temporary-private-root CA exclusion for all outbound consumers, add direct/link positive and negative regressions, freeze new hashes and request fresh independent QA. PM then runs combined Qwen+B3/canonical environment gates and separately designs keyed Images Edit qualification before GPU.
- **What must not be repeated:** Never read real `.secrets`, copy real keys, widen normal `SecretLoader`, treat dummy TLS as production or GPU evidence, classify the isolated-worktree `.venv` failure as candidate code failure, or rebind old reports.

## Re-review of Attempt 2

**Verdict: NOT READY.** This section supersedes the Attempt 1 verdict for the 39-file A2 candidate. Independent reviewer: Codex `gpt-6-sol`. The complete reproduction, evidence and handoff are in [QA_REPORT_A2.md](../.tmp/review/QA_REPORT_A2.md). I edited no candidate runtime, config, documentation or test file; the only writes were my QA probe/report under `.tmp/review/` and this completion.

**Work completed and result:** All 39 A2 SHA-256 entries matched before and after review. The A1/A2 manifests differ on 18 paths, including ten runtime modules. The three B3 files passed **195 tests with one Windows symlink-privilege skip** within the first combined run. The adapted A1 independent file passed 27 tests; after adding the new adversarial test it produced **1 failed, 27 passed**. Ruff check and format passed on the ten changed runtime modules, three B3 tests and QA probe; mypy passed 148 source files; `git diff --check` passed. Seven normal profiles retain the full-profile null-field hash drift. These are CPU unit/mock-contract and dummy loopback TLS results, not inference or production authentication evidence.

**P2 finding:** `sam3_client.py:313-351` accepts `resolved: object` and line 349 uses an optional `service_credential_root` lookup. With a duck-typed object claiming test mode but omitting that root, it passes `None` into `resolve_ca_bundle` and accepts a dummy CA PEM in the temporary private `.secrets` tree. The independent probe at `.tmp/review/test_independent_security_qa.py:59-106` proves that the same settings with a typed context raise `OutboundTlsError`, while the duck context returns a config; its assertion fails `DID NOT RAISE`. `editor_client.py:498` has the same optional-root pattern by inspection. Fix both public factories by requiring and revalidating `ResolvedRuntimeSettings` when mode is active, then pass the validated root. Add tests and copied-source propagation mutants. No real `.secrets`, network or provider was touched.

**A1 findings closure:** F1 now refuses direct and junction CA paths for validated runtime contexts at config validation (`config.py:4385-4409`), resolution (`config.py:5041-5057`) and CA preflight (`outbound_tls.py:75-115`); the adapted A1 P1 test and tracked outbound-binding tests pass. F2's six composition and tracked copied-source mutation cases now pass; I did not independently rerun the author's separate 12-mutant batch. F3's inbound duck-typed context is refused by `managed_service_server.py:139-151` and `correction_production.py:478-489`. F4's runner refuses test mode at `images_edit_qualification.py:2302-2305` before plan/process use. The new P2 leaves the broader duck-typed outbound boundary open. No P0 or separate P1 was established. F5 remains a P3 fail-closed design input: absolute-root evidence identity (`config.py:5003`) cannot match across separately rooted editor/correction hosts; the anonymous qualifier still refuses test mode and a versioned keyed qualifier is required later.

**Important reason and limitation:** `resolve_ca_bundle(forbidden_secret_root=None)` remains valid for normal mode. The unchanged A1 direct-helper call without a root failed its expected-refusal assertion on the first run; passing the active root made it pass. That helper call by itself is not the new finding. The P2 reproduces a caller that claims active test mode and loses the root. Actual tracked compositions use typed contexts, so their passes do not exercise this public factory entry.

### Attempt 2 Configuration audit

Reviewer changed no runtime value. I checked the author's 21-row base audit and seven A2 updates. The three `defect` cells below describe the same root-propagation finding. All unchanged base rows retain their existing profile/test/classification evidence; no new GPU, model, resource, inference, retry or lifecycle default was found.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Public CA location | `tls_ca_bundle_file`, active `loopback_test_security`, `resolve_ca_bundle` root | Direct/junction private paths refused in typed contexts; untyped SAM bypass | Correction/knowledge `tls/internal-ca.pem`, B3 overlay | `test_public_ca_location_is_checked_for_each_outbound_binding`; independent failing duck SAM probe | defect |
| Root and junction identity | `credential_project_root`, derived `service_credential_root` | Direct `.tmp/<run-id>` child, resolved identity, lazy recheck | `.tmp/b3-example-run` | `test_p3_run_root_junction_alias_is_refused`, m5 | safety-bound |
| Context and no fallback | Derived `service_credential_root`, `project_service_secret_loader` | Typed revalidation/inbound duck refusal; untyped SAM gap | Six service examples and B3 overlay | `test_p2_replaced_settings_after_resolution_are_revalidated`, `test_p2_duck_typed_test_mode_context_is_refused`, failing SAM probe | defect |
| Inbound TLS/key composition | Listener bind, proxy, TLS and inbound key fields | Six scoped compositions and weaker-listener refusal | Six service examples | `test_p2_real_inbound_compositions_use_scoped_material`, inbound-guard test | configurable |
| Outbound key/CA/endpoint composition | Existing Qwen/SAM/editor/Images Edit/embedding/knowledge fields | Typed HTTPS/key/CA checks; untyped SAM/editor optional root | Correction/knowledge examples | Qwen TLS and knowledge composition tests; failing SAM probe | defect |
| Evidence identity and cross-mode refusal | Derived `loopback_test_security` report identity | Wrong root/mode and normal-mode identity refused | B3 overlay/report schema | `test_p7_served_report_tampered_and_cross_mode_identity`, m6 | safety-bound |
| Anonymous qualifier refusal | `RuntimeSettings.loopback_test_security` | Plan and runner refuse before process use | B3 deployment guidance | `test_anonymous_images_edit_qualifier_refuses_test_mode`, `test_images_edit_runner_refuses_test_mode_before_plan_or_process` | safety-bound |

Retained mode/field names are protocol-bound; `.secrets`, root grammar, loopback restrictions and redacted errors are safety-bound; generated dummy certificates, keys and ports are test-only. The P2 root omission is a release-blocking defect, not a configurable setting.

**Commands and evidence:** After the specified PowerShell environment and `python .tmp/review/assert_origin.py`, I ran the combined four-file pytest selection with `--basetemp=.tmp/codex-tmp/pytest-a2-sol`; the independent file again with `pytest-a2-sol-independent` and `pytest-a2-sol-independent-final`; the focused failing P2 node twice; `python -m ruff check` and `python -m ruff format --check` on 14 files; `python -m mypy src` with project-local `MYPY_CACHE_DIR`; and `python .tmp/review/probe_whole_profile_hashes.py`. Exact command lines, counts and failure text are in the A2 report. The combined Qwen+B3 full suite, Linux CPU, canonical Windows launcher, privileged symlink variants, GPU/model/provider/cloud/live B3, visual/quality/performance and real-credential behavior are `not_run`. No install, internet, commit, push, stash or merge occurred.

**Current status:** `REVIEWING`, **NOT READY** pending the P2 untyped outbound CA fix and fresh review.

**What was already done:** Frozen hashes checked twice; A1 F1/F2/F3/F4 tested closed for typed runtime compositions; three B3 files passed 195 with one skip; independent P2 reproduction, normal-mode hash-drift probe, Ruff and mypy completed.

**What the next agent must do:** Fix SAM and editor active-mode factory context validation, add negative tests and copied-source mutants, refreeze and request independent QA. PM must integrate Qwen, run the canonical/Linux gates, inventory stale evidence and design the keyed qualifier before live B3.

**What must not be repeated:** Do not treat a contextless normal-mode helper call as test-mode proof, infer untyped factory safety from typed composition tests, read real secrets, call dummy TLS live B3, or rebind historical reports.

**Lessons learned for PM:** Optional root parameters in security helpers need public-factory tests with untyped contexts. A successful typed composition can conceal a separate caller that drops the root.

## Re-review of Attempt 3 completion (Codex GPT-6 Sol)

**Verdict: READY for scoped CPU/source security QA.** This is an independent review of the Claude Sonnet 5.5 A3 delta, not integrated, GPU/live, production-authentication, or human acceptance. Full evidence and exact commands are in [QA_REPORT_A3.md](../.tmp/review/QA_REPORT_A3.md). All 39 A3 manifest SHA-256 values matched before and after review; no candidate file was edited.

**Work completed:** Re-ran and adapted the QA-owned A2 independent probe for A3's earlier fail-closed context revalidation. Added `.tmp/review/test_a3_consumer_context.py` with omitted, null, correct-looking and typed-but-nulled root cases for all six outbound CA consumers, plus normal-mode controls. Reviewed the A3 helper/callers, tracked tests, audit rows, and A2 findings. Wrote only the two QA-owned probes, `.tmp/review/QA_REPORT_A3.md`, and this completion.

**Result and evidence:** Initial A2 independent probe: 1 failed, 27 passed because its constructed typed context now raises `ConfigurationError` before `OutboundTlsError`; after the QA assertion update, the two independent probe files passed **58/58**. The three B3 files passed **255**, skipped **1** (Windows directory symlink privilege). Ruff check passed; Ruff format checked **360** files; mypy found no issues in **148** source files; `git diff --check` passed. All are CPU unit/mock-contract or generated dummy loopback TLS evidence. No new P0-P3 finding was established. Sol A2 P2 and Opus P3-A2-1/-2/-4 are closed in this scope. At this review, P3-A2-3 was an optional PM scope decision; user decision 107 item 1 later approved it, and implementation is tracked in [R2_P3A23_CA_BLOCK_TASK.md](R2_P3A23_CA_BLOCK_TASK.md).

### Attempt 3 Configuration audit

Reviewer changed no runtime value. These rows verify the four A3 changed behaviors against the author audit; unchanged A1/A2 inventory rows retain their earlier evidence.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| CA location in test mode | Existing outbound `tls_ca_bundle_file`, active mode, `resolve_ca_bundle` root | Canonical and active private roots excluded at validation, resolution and consumer use | Correction/knowledge public `tls/internal-ca.pem`, B3 overlay | Tracked eight-kind direct/junction tests and six post-resolution swaps | safety-bound |
| Typed CA-root derivation | `outbound_ca_forbidden_secret_root`, derived `service_credential_root` | Active mode requires typed resolved settings and loader revalidation | Six standalone examples and B3 overlay | Independent 24 invalid-context cases across six consumers; tracked replaced-settings and normal controls | safety-bound |
| Credential context/no fallback | Derived root and `project_service_secret_loader` | Existing root match and lazy-read recheck | Six examples and B3 overlay | Independent scoped-key and typed-null-root tests | safety-bound |
| Outbound CA/key/endpoint composition | Existing Qwen/SAM/editor/Images Edit/knowledge endpoint, key and CA fields | Existing key/endpoint rules plus CA root recheck | Correction/knowledge examples and B3 overlay | Three B3 files: 255 passed, 1 skipped; six typed/public CA controls | configurable |

No new unclassified operational literal, setting, material default, or ignored field was found in A3. New redacted error text is safety-bound; new fixture identifiers and dummy CA bytes are test-only.

**Problems, risks and remaining work:** The anonymous Images Edit qualifier still refuses test mode. Whole-profile null-field hash drift, exact import-closure staleness, Qwen integration, keyed TLS qualifier design, canonical full suite, Linux CPU CI, Windows launcher in the canonical checkout, GPU/live/provider/quality/performance, and real-secret behavior remain `not_run` here. No install, internet, GPU, provider call, commit, push, stash or merge occurred.

**Current status:** `REVIEWING`; scoped Attempt 3 security QA **READY**, PM integration pending.

**What was already done:** 39/39 A3 hashes verified twice, A2 P2 closed at every outbound CA consumer, Opus A2 P3-A2-1/-2/-4 closed, independent and tracked gates passed subject to one host skip.

**What the next agent must do:** PM decides whether to forbid CA files under every generated run's private directory, integrates B3 with Qwen, inventories stale hashes/import closures, runs canonical/Linux gates, and reviews a keyed Images Edit qualifier before GPU B3.

**What must not be repeated:** Do not infer consumer checks from config-only tests, treat dummy TLS as model-backed qualification, access real `.secrets`, rebind old evidence, or reuse the old independent probe's single-exception expectation.
