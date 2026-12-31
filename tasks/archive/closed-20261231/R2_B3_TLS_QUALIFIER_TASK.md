> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 B3 follow-up: TLS- and key-aware Images Edit qualifier for loopback test mode

## Task brief

- **Task name:** R2-B3 TLS-aware qualifier.
- **Responsible role:** Developer (security-sensitive evidence code).
- **Task difficulty and assigned model:** hard, high risk (evidence binding and authorization). The policy starts hard work at tier 3, but the PM starts at tier 2 with Codex GPT-6.1 Sol (`gpt-6.1-sol`) because the design input is narrow and already reviewed (N049). Escalate to Opus 5.5 after two Sol attempts or a recorded blocker. This choice is a PM proposal, recorded here.
- **Reasoning effort and reason:** high. A wrong identity rule could accept evidence produced under another run's credentials.
- **Preloaded skills:** `config-audit`, `handoff-report` (read `.claude/skills/*/SKILL.md` yourself).
- **Objective:** let the Images Edit qualifier produce and validate served evidence for loopback test mode (`loopback_test_security`). Today the anonymous qualifier refuses test mode at plan selection and runner entry (`images_edit_qualification.py`), so P6 (B3 live smoke) cannot produce evidence. N049 (finding F5) explains why. `loopback_test_security_identity` records the absolute `service_credential_root`, and `validate_served_report` compares it with the consumer's own context. An editor-side report therefore never matches a correction-side consumer that uses another run ID or host.
- **Current status:** B3 is integrated in main (`b677008`). The normal-mode qualifier and evidence are unchanged.
- **What was already done:** B3 test mode, its composition and mutation suites, and the F5 design input. Read the B3 task brief and QA reports for context only.
- **Scope and affected files:**
  - Code: `images_edit_qualification.py`, `images_edit_served_evidence.py`, the `loopback_test_security_identity` area in `config.py`, `editor_client.py` / `openai_images_editor.py` if the client must present TLS and a key.
  - Also tests, `docs/deployment.md` section 10, N049, `docs/editors.md`, and implementation notes.
  - Design to deliver:
    - A versioned TLS/key-aware served report with separate **producer** (editor run) and **consumer** identity fields.
    - Comparison rules that do not depend on absolute machine paths. For example, bind the CA certificate fingerprint and the service-key fingerprint, never the key itself.
    - The qualifier connects over HTTPS with the dummy CA and dummy key from the test run.
    - Normal-mode reports and their hashes stay valid and unchanged.
- **Expected output:** the qualifier path, report schema version, validation rules, CPU loopback tests with generated dummy TLS material and keys, docs, and an explicit list of evidence that the change makes stale.
- **Acceptance criteria:**
  - CPU loopback tests cover six cases:
    - a matching producer/consumer pair across two different run IDs is accepted;
    - a different CA, a different key fingerprint, a plaintext or remote hop, and a tampered report are each refused;
    - a test-mode report is never accepted in normal mode, nor the reverse;
    - historical normal reports still validate byte for byte.
  - Mutation checks show that dropping each identity comparison is caught.
  - Ruff, mypy and focused suites pass here. PM's canonical full suite after integration
    remains the acceptance gate; Attempt 2 must not run or repair the worktree full suite.
- **Constraints and security cautions:**
  - Dummy credentials only, generated under the worktree `.tmp`.
  - Never open, list, search or hash anything under a real `.secrets`.
  - Never log or persist key material; fingerprints only.
  - No GPU, model, provider or internet calls.
  - Do not commit, push, stash or merge.
- **Follow-up decision:** P3-A2-3 was approved in user decision 107 item 1 and is implemented in [R2_P3A23_CA_BLOCK_TASK.md](R2_P3A23_CA_BLOCK_TASK.md). The historical Attempt reports below record that earlier attempts left it unchanged.
- **What must not be repeated:** do not rewrite or rebind historical reports; do not weaken the B3 refusals in normal mode.

### Configuration impact

- New report schema version and any qualifier options, such as the expected CA bundle and the service-key file for the consumer side. They must be validated in `config.py` or as qualifier arguments, appear in the B3 loopback example profiles (`configs/services/*.example.yaml`), and have override and failure tests.
- No model, device or concurrency setting changes.

### Attempt 1 configuration impact and implementation plan

The task brief uses `AGENT_TASK_TEMPLATE.md`; its required fields and audit table are retained.
Existing `LoopbackTestSecuritySettings` selects the scoped credential context. Existing
`OpenAIImagesEditorSettings.base_url`, `service_api_key_file`, `tls_ca_bundle_file` and
`allow_remote_endpoint` configure the qualifier's consumer. Existing `LocalEditorSettings.service`
(`ManagedServiceApiSettings` / `ServiceTlsSettings`) configures the producer's key, TLS and bind address.
No new operator argument, profile field, timeout, model, device, budget or lifecycle policy is needed.
The service example profiles will document explicit B3 overrides without activating them by default.
Only the test-mode served report receives a new wire schema; normal-mode schema and hash formulas stay unchanged.

1. Add path-independent, versioned producer/consumer identities in the served-evidence module.
   Fingerprint the canonical DER CA certificate set and opaque service token, never the TLS private key.
   Require exact endpoint/service identity, HTTPS, literal loopback IP, verified TLS and explicit key.
   Keep the config identity helper unchanged because other evidence uses it.
2. Admit B3 at qualifier selection, load its scoped dummy key/CA, pass verified TLS and Bearer
   authentication to SDK edits and service-info reads, recheck the plan's security identity at runner
   entry and publication, and redact the probe's key representation. Version both listener modes.
3. Compare both test-report identities against the consumer; ignore only security filenames in
   test-mode settings comparisons. Keep all other settings, file/runtime and report-hash checks.
   Preserve historical bytes and normal-mode behavior. Reject cross-mode reports.
4. Add CPU TLS/key loopback, cross-run, negative, integrity and copied-source mutation tests;
   run affected suites, import-closure tests, Ruff, mypy and one full CPU suite.
5. Update deployment/editor/N049 guidance, note index, implementation notes and project state;
   fill completion/audit/handoff and freeze all candidate files against `87b5ee5`.

Risks: source changes stale implementation-bound reports; never rebind them. CPU backend doubles
do not qualify GPU editing. P3-A2-3 remains unchanged. PM owns independent reviews/integration.
No delegation, Git mutation or live model run in this assignment.

## Attempt 2 assignment (AGENT_TASK_TEMPLATE)

- **Task name:** R2-B3 TLS qualifier, tier 2 Attempt 2.
- **Responsible role:** Codex implementer under Claude PM; high-effort security remediation.
- **Objective:** close both independent NOT READY reviews without rebinding evidence.
- **Current status:** IMPLEMENTING; Attempt 1 is preserved in the review inputs.
- **What was already done:** the frozen 18-file Attempt 1 and two independent reviews.
- **Scope and affected files:** shared qualifier/served validator, external Images Edit
  composition, tracked B3 tests, deployment/editor guidance, N049 and task records.
- **Expected output:** tested fixes, row-by-row audit, probe/mutant results and refreeze.
- **Acceptance criteria:** focused review suites, Ruff, win32 mypy, disclosure and real
  correction composition regressions, M6/M8/M10 kills and honest probe results.
- **Constraints and security cautions:** worktree only, generated dummy credentials,
  loopback owned servers, no real secrets, network/install/GPU/provider/full suite or Git writes.
- **What must not be repeated:** environment repairs, old-evidence rebinding or treating
  direct editor-profile validation as correction composition evidence.
- **PM decision (agent-reviewed, conservative choice):** P1-1 uses option (a): wire the
  B3 correction consumer to the TLS served report; retain the documentation claims.

### Configuration impact (Attempt 2, before runtime edits)

Existing `LoopbackTestSecuritySettings`, `OpenAIImagesEditorSettings` endpoint/key/CA
and capability-evidence path/hash, and the producer's `LocalEditorSettings.service`
(`ManagedServiceApiSettings`, `ServiceTlsSettings`) remain the sources of truth.
B3 external correction bindings must load their hash-bound sibling report and validate
its recorded listener with their own outbound key/CA. Service identity comes from that
validated, hash-bound listener, while route and URL come from the consumer profile.
B3 correction composition preflights all declared Images Edit routes, including
capacity-one diagnostic routes that the existing candidate policy cannot order.
Examples: `configs/services/correction.example.yaml` and `editor-sdxl.example.yaml`.
Configured listener bind host now drives preflight and teardown probes, including `::1`.
No new model/provider selection, path field, device/topology, resource, concurrency,
inference, timeout, retry or lifecycle default is introduced. Error-code allowlisting,
CA-count consistency and B3 failure schema are protocol/security invariants, not options.
Normal v6/v3 formulas and P3-A2-3 remain untouched. PM's canonical full suite after
integration is the acceptance gate; it is not run or repaired here.

## Completion report (Attempt 2)

**Current status:** REVIEWING. Attempt 2 author gates pass; fresh independent Sol/Opus
review and PM's canonical full suite after integration remain acceptance gates.

**Changes by finding:**

- **Sol P1:** `_call_edit` allowlists qualification refusal codes; every other endpoint
  code becomes `unrecognized_error_code`. Single/concurrent runner tests verify that a
  reflected dummy token is absent from rendered exceptions, DEBUG log records and every
  failure artifact. Endpoint messages are not retained. B3 failures use the TLS schema.
- **Opus P1-1:** PM decision (agent-reviewed, conservative choice): wire B3 consumer
  validation, retaining the documentation claims. Actual `serve_correction_jobs` /
  `correction_production_from_settings` composition preflights every declared Images Edit
  route. External bindings require their hash-bound sibling v7/v4 report and compare mode,
  service ID, URL, CA set and token fingerprint in both roles. Missing/normal reports fail.
  The strictly decoded, hash-bound producer listener supplies authorized service identity;
  the consumer supplies route, endpoint, key and CA. Producer private files are not loaded.
  Capacity-one diagnostic preflight does not make that route eligible for ordered candidates.
- **Opus P2-1 / P3-6:** SDK untrusted-CA, altered plan transport and plaintext service-info
  regressions kill M6, M8 and M10. PEM rewrapping also kills M2b.
- **Opus P3:** bundles whose PEM certificate count differs from OpenSSL's loaded CA count
  are refused, including self-signed CA:FALSE additions. Both role CA fields are honestly
  documented as the qualifier binding's selected trust, checked against the served chain
  by live verified TLS. The copied key grammar is protocol-bound. Port preflight/teardown
  uses configured bind_host, with actual ::1 socket and runner-wiring tests. The superseded
  intermediate TESTING paragraph is removed. Unsalted key digests remain B3 dummy-only;
  reuse outside B3 needs separate domain-labeled HMAC review. P3-A2-3 is unchanged.
- **Sol P2:** both reviewers' sampled failures reproduced environmental prerequisites
  (missing worktree .venv / approved Qwen processor). No environment repair or full suite
  was attempted. The PM's canonical post-integration full suite is the acceptance gate.

**Changed files:** four runtime modules (`images_edit_qualification.py`,
`images_edit_served_evidence.py`, `external_openai_services.py`, `correction_production.py`),
tracked B3 qualifier tests and existing qualifier helper signatures, deployment/editor
guidance, service examples, N049/index and task/continuity records. The refrozen manifest
lists all 20 candidate files relative to base, including inherited Attempt 1 changes.

**Commands and results:** every Python invocation used `. .tmp/a2-env.ps1` (the supplied
canonical interpreter, explicit worktree source, no user site/bytecode, project-local
TMP/TEMP/TMPDIR and mypy cache, offline flags). Worktree application and canonical venv/pip
origins were asserted. Copied-source children independently assert source origins.

| Command / check | Actual result | Evidence |
|---|---|---|
| Focused pytest command below, nine Opus suites | 616 passed, 1 skipped; 696.85 s | `.tmp/a2-focused-final.log`; unit/mock_contract with actual CPU TLS/SDK transport |
| `& $py -m ruff check src tests --output-format concise` | passed | `.tmp/a2-ruff-check.log` |
| `& $py -m ruff format --check src tests` | passed; 360 files formatted | `.tmp/a2-ruff-format.log` |
| `& $py -m mypy --platform win32 src` | passed; 150 source files | `.tmp/a2-mypy.log` |
| `& $py .tmp/review/opus/formula_compare.py` | all 25 definitions IDENTICAL to base | `.tmp/a2-formulas.log` |
| `& $py .tmp/a2_mutants.py` | 16 reviewer mutations killed; every control passed | `.tmp/review/a2-mutants/results.json` |
| `& $py .tmp/a2_extra_mutants.py` | 3 remediation mutations killed; every control passed | `.tmp/review/a2-extra-mutants/results.json` |
| Scoped `git diff --check` / AGENTS-CLAUDE byte equality | passed / equal | explicit 20 candidate paths only; rules unchanged |

The one skip is the existing Windows directory-symlink privilege case. CPU/backend/process/GPU
doubles are not live model/GPU, visual or performance acceptance. Earlier fixture-development
failures are retained in `.tmp/a2-new-tests-1.log` and `.tmp/a2-corrective-*.log`; they were
corrected without weakening runtime/configuration gates (see lessons). The final focused run
read frozen runtime/test bytes, which remained unchanged throughout the final mutation runs.

### Mutant and probe table

Reviewers' exact mutation replacements were rerun in fresh copies against targeted tracked
tests, each with a passing unmodified copied-source control. This is not a claim that each
mutation reran all 349/587 tests. Their original scripts and review evidence remain unchanged.

| Mutation / probe | Actual outcome / regression |
|---|---|
| Opus M1, omitted CA field | killed; identity-field tampering |
| Opus M2a, hash whole PEM text | killed; PEM order |
| Opus M2b, hash stripped PEM blocks | killed; PEM rewrapping |
| Opus M3, accept TLS report in normal mode | killed; cross-mode refusal |
| Opus M4a / M4b, omit client/server service-info key check | both killed; real TLS/auth probe |
| Opus M5, accept normal report in B3 | killed; cross-mode refusal |
| Opus M6, SDK verify=False | killed; SDK untrusted CA |
| Opus M7, producer uses outbound key | killed; changed producer credential |
| Opus M8, plan checks no-op | killed; all four altered transport fields |
| Opus M9, skip provenance | killed; both provenance fields |
| Opus M10, remove service-info HTTPS guard | killed; refusal before transport |
| Sol's four reviewer mutants (producer service ID, PEM hashing, cross-mode, server key) | all killed; passing controls |
| New disclosure / external-report bypass / diagnostic-preflight bypass | all three killed; passing controls |
| Author's five identity-comparison mutants | all killed in focused suite; both role failures asserted per field |
| Unchanged Sol security probes | 10 passed, 2 failed as expected: obsolete assertions require token disclosure; token is absent |
| Unchanged Opus probes | 5 passed, 1 failed as expected: obsolete CA:FALSE acceptance is now refused |

**Survivors: 0** across 19 rerun/additional mutations plus five tracked comparison mutations.
The Opus managed-listener probe still passes because correction owns no managed listener;
its inference that validation is skipped is superseded by the tracked serve-composition tests.
The producer-CA probe still passes and now matches the documented trust-field provenance.

### Configuration audit (Attempt 2, complete candidate)

Test names below are in `tests/unit/test_b3_tls_qualifier.py` unless another file is named.
No new material deployment default or operator field is introduced. Model/provider selection,
device/GPU topology, dtype, RAM/VRAM, concurrency/batching, inference geometry/steps/seed,
retries/deadlines and residency are unchanged and retain existing validated profiles.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Explicit B3 mode | `LoopbackTestSecuritySettings` | typed scoped context; no cross-mode acceptance | both service examples | `test_test_and_normal_reports_never_cross_modes` | configurable |
| v7/v4 report and failure schemas | named TLS report constants / selected mode | exact schema-kind mapping | deployment section 10 | `test_separate_run_ids_and_security_filenames_match`; `test_reflected_token_never_enters_failure_exception_logs_or_artifact` | protocol-bound |
| Security envelope/role field sets | `images_edit_loopback_security_v1` | exact keys, both roles | N049 | `test_every_identity_comparison_refuses_rehashed_tampering` | protocol-bound |
| Mode comparison | consumer B3 mode | both roles equal current mode | both examples | composition `mode` cases; role-tamper cases | safety-bound |
| Producer service ID | evidence-bound `listener.service.service_id` | strict listener decode; both roles/report agree | editor example | composition `service_id` / `invalid_listener` cases | configurable |
| Route/endpoint/port | `OpenAIImagesEditorSettings.base_url`; service `port` | consumer route/URL match; no report-selected endpoint | both examples | composition `base_url` cases; overridden free-port plan/runner | configurable |
| HTTPS/loopback/remote/proxy flags | existing binding/service transport fields | explicit keyed literal-loopback TLS only | both examples | `test_plaintext_or_remote_test_hop_is_refused`; existing invalid-security tests | safety-bound |
| Configured bind host | `ManagedServiceApiSettings.bind_host` | runtime passes host to both probes; helper legacy defaults do not select deployment host | editor example / section 10 | `test_ipv6_port_probes_use_configured_loopback_host`; `test_ipv6_runner_probes_configured_host_on_preflight_and_teardown` | configurable |
| Consumer CA path | binding `tls_ca_bundle_file` / `resolve_ca_bundle` | contained public trust; scoped private-root exclusions unchanged | both examples | `test_different_consumer_ca_or_key_is_refused[ca]`; composition `ca` cases | configurable |
| CA DER set/count | same configured bundle; PEM delimiters | all PEM certificates accounted for; sorted DER hashes | section 10 / N049 | `test_ca_identity_rejects_non_ca_certificate`; order/rewrapping tests | safety-bound |
| Producer CA provenance | qualifier binding CA field | selected outbound trust, not chain-derived identity; live handshake | section 10 / N049 | TLS untrusted-CA regression; unchanged documented producer-CA probe | configurable |
| Consumer token | binding `service_api_key_file` | opaque scoped load; fingerprint only | correction example | composition `key` cases; changed/missing-key tests | configurable |
| Producer inbound token | service `inbound_api_key_file` | independently loaded; equal consumer token fingerprint | editor example | `test_qualifier_plan_loads_overrides_and_rejects_changed_credentials` | configurable |
| Producer certificate/private key | `ServiceTlsSettings.certificate_file/private_key_file` | inbound preflight at producer; never loaded by external consumer | editor example | keyed TLS test; existing invalid-security/TLS-material suites | configurable |
| Token grammar | RFC 6750 regex | copied grammar enforced and classified | existing profiles | `test_p3_bad_key_material_is_refused` in loopback composition suite | protocol-bound |
| Existing token minimum | `MIN_INBOUND_KEY_CHARACTERS` | existing minimum enforced; no new deployment default | existing profiles | `test_p3_bad_key_material_is_refused` in loopback composition suite | safety-bound |
| Raw/Bearer auth and verified SDK TLS | selected outbound token/CA | exact receiving scheme; redirects/proxies disabled | section 10 | `test_tls_probe_uses_verified_ca_and_bearer_for_sdk_and_service_info` | protocol-bound |
| Service-info HTTPS guard | existing CA selection and endpoint | fail before client construction | section 10 | `test_service_info_refuses_plaintext_before_transport` | safety-bound |
| Plan transport freshness | selected probe key/CA/URLs | all four actual transport fields rechecked | both examples | `test_plan_refuses_tampered_transport_before_execution` | safety-bound |
| External B3 evidence path/hash | binding capability evidence path/SHA | digest-bound report; strict listener; normal/missing reports refused | correction example | `test_correction_serve_composition_enforces_b3_report` (v7 and v4) | configurable |
| Sibling report name | unchanged `REPORT_NAME` | exact project-contained sibling, never report-selected | correction example / section 10 | composition missing-report cases | protocol-bound |
| All declared B3 route preflight | existing `editor.services` / correction composition | includes diagnostic routes; retains capacity-one ordering refusal | correction example / editors guide | positive v4 diagnostic composition; bypass mutant | safety-bound |
| Source/runtime/listener budgets/served configuration | existing report hash scopes, `LocalEditorSettings`, evidence budget | existing checks retained; report listener strictly decoded | existing profiles | served-evidence, external-service and hash-scope suites | safety-bound |
| Path exclusion and credential/cloud provenance | existing B3 context / envelope | only security filenames omitted; no private-root identity; true/false flags exact | both examples | separate-run test; false-provenance tests | safety-bound |
| Error-code allowlist and unknown sentinel | named `_QUALIFICATION_ERROR_CODES` / sentinel | endpoint text never retained | section 10 | single/concurrent reflected-token tests; disclosure mutant | protocol-bound |
| Failure persistence and teardown | existing selected schema, bind host, teardown budgets | no reflected text; process/tree/endpoint/resource return asserted | section 10 | reflected-token tests; IPv6 runner test | safety-bound |
| Historical v6/v3 formulas / SHA-256 / DER | unchanged normal definitions | byte-identical definitions and unchanged encoded normal report | existing normal profiles | normal report regression; 25-definition comparison | protocol-bound |

Literal classifications are exhaustive for changed runtime paths: wire/schema names, field
keys, PEM delimiters, auth/key grammar, fixed error sentinel and SHA-256/DER representation
are protocol-bound; TLS/provenance/containment/no-downgrade/count/refusal rules are safety-bound;
paths/host/identity/settings remain configurable. Fixture geometry, tokens, ports and TLS
material are test-only. No new artifact-bound identity or unclassified/defect literal remains.
The legacy helper default 127.0.0.1 preserves direct-call compatibility; the owned runner
always supplies configured bind_host, so it is not a hidden deployment choice.

### Exact validation commands

```powershell
. .tmp/a2-env.ps1
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/a2-focused-final tests/unit/test_b3_tls_qualifier.py tests/unit/test_loopback_test_security.py tests/unit/test_loopback_composition_security.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_images_edit_capacity_one_qualification.py tests/unit/test_images_edit_qualification.py tests/unit/test_external_openai_services.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_loopback_security_mutations.py -q --tb=short
& $py -m ruff check src tests --output-format concise
& $py -m ruff format --check src tests
& $py -m mypy --platform win32 src
& $py .tmp/review/opus/formula_compare.py
& $py .tmp/a2_mutants.py
& $py .tmp/a2_extra_mutants.py
& $py -m pytest -p no:cacheprovider -o 'pythonpath=src tests/unit' --basetemp=.tmp/review/a2-sol-probes .tmp/review/test_sol61_security_probes.py -q --tb=short
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/review/a2-opus-probes .tmp/review/opus/test_opus_probes.py -q --tb=short
```

Probe logs: `.tmp/a2-sol-probes.log` (52.35 s) and `.tmp/a2-opus-probes.log` (19.60 s).
All owned test servers join/stop; copied-source child processes returned and were reaped.
No server/worker was intentionally retained. No install, internet, GPU/model/provider call,
canonical secret inspection, commit/push/stash/merge or environment workaround occurred.

**not_run:** full suite and baseline/environment re-sampling; fresh independent Attempt 2
reviews; PM integration/Git delivery; Linux CI; GPU/model/provider/cloud/live P6; cross-host,
image-quality and performance acceptance; P3-A2-3. Existing implementation-bound served,
FLUX HTTP, Qwen HTTP and dependent registry authorizations remain stale. No report or
authorization was rebound. The changed external/production modules are already in the
unchanged hash scopes; requalify after accepted integrated source freeze.

### Final implementer message (also delivered to the PM)

**Current status:** REVIEWING. Attempt 2 author gates pass; fresh independent reviews and
the PM's canonical full suite after integration remain acceptance gates.

Changes by finding:

- **Sol P1:** endpoint error codes are allowlisted; unknown values become
  `unrecognized_error_code`. Tracked single/concurrent tests prove reflected dummy tokens
  are absent from exceptions, DEBUG logs and actual failure artifacts.
- **Opus P1-1:** applied the PM's agent-reviewed conservative decision to wire B3 consumer
  validation. Real correction-serve composition requires external bindings' v7/v4 TLS
  reports and checks both identities. Missing/normal reports fail. Diagnostic capacity-one
  routes are preflighted; their candidate-policy restriction remains.
- **Opus P2-1/P3:** added SDK wrong-CA, plan-transport and service-info HTTPS guards' tests;
  refused omitted CA certificates; documented producer trust provenance; classified key
  grammar; fixed B3 failure labels and configured IPv6 port probes; removed stale context.
- **Sol P2:** retained the PM canonical full-suite acceptance gate without environment repair.
  v6/v3 formulas remain identical; no evidence was rebound. P3-A2-3 remains out of scope.

Commands ran through `. .tmp/a2-env.ps1`; exact pytest selections and logs are in the
[completion report](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/b3-tls-qualifier-20261001/tasks/R2_B3_TLS_QUALIFIER_TASK.md).

| Command/check | Result |
|---|---|
| `pytest -p no:cacheprovider --basetemp=.tmp/a2-focused-final` over the nine Opus suites | **616 passed, 1 skipped**; 696.85 s |
| `ruff check src tests --output-format concise` | passed |
| `ruff format --check src tests` | passed; 360 files |
| `mypy --platform win32 src` | passed; 150 source files |
| `formula_compare.py` against base | all 25 definitions identical |
| `a2_mutants.py` / `a2_extra_mutants.py` | 16 / 3 killed; controls passed |
| Scoped diff check / rule synchronization | passed / identical |

Mutant and probe outcomes:

| Set | Outcome |
|---|---|
| Opus M1, M2a, M2b, M3, M4a/b, M5–M10 | **12 killed**, including M6/M8/M10; zero survivors |
| Sol's four reviewer mutations | **4 killed** |
| Disclosure and two composition-bypass mutations | **3 killed** |
| Five tracked identity-comparison mutations | **5 killed**, both roles checked |
| Unchanged Sol probes | 10 passed; two obsolete disclosure assertions failed because tokens are absent |
| Unchanged Opus probes | 5 passed; obsolete CA:FALSE acceptance assertion failed because the bundle is refused |

The Opus managed-listener probe remains structurally true; the new external validation
path and serve-composition regressions supersede its skipped-validation inference.
Mutation reruns used targeted tracked tests with copied-source controls, not a separate
full focused suite per mutant.

**Configuration audit:** all **27 rows**, including schema, identities, CA/key paths,
configured bind host, external report binding, transport, provenance, error redaction and
lifecycle, have validation/profile/test evidence in the completion report. No new operator
field or material default; no unclassified literal. Operational settings remain configurable;
wire/schema/grammar/error constants are protocol-bound; verification/refusal rules are safety-bound.

The [20-file manifest](D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/b3-tls-qualifier-20261001/.tmp/review/candidate-manifest.json)
is refrozen and SHA-256 verified. Attempt 1 manifest bytes are preserved separately.
All owned test servers/processes stopped. Results are CPU unit/mock_contract evidence,
with actual TLS/SDK transport and backend/process/GPU doubles.

**not_run:** full suite/environment re-sampling, fresh independent reviews, integration/Git
delivery, Linux CI, GPU/model/provider/cloud/P6, cross-host, visual/performance acceptance
and P3-A2-3. The skip is the existing Windows symlink-privilege case.

**What was already done:** requested remediation, focused/static gates, probe/mutation
reruns, documentation, complete audit and manifest freeze.

**What the next agent must do:** verify the manifest, obtain fresh Sol/Opus review,
integrate accepted work, run the canonical full suite, then regenerate stale evidence.

**What must not be repeated:** worktree environment repairs/full-suite retries, real-secret
inspection, evidence rebinding, capacity-one policy widening or treating CPU doubles as
GPU/quality acceptance.

Branch `codex/b3-tls-qualifier-20261001`; HEAD remains
`87b5ee5ebfdc54bed26a7b12e2672f8e8b5f52cb`. No commit, push, stash or merge.

## Handoff (Attempt 2)

- **Current status:** REVIEWING; author validation complete, awaiting fresh independent
  reviews and PM canonical post-integration full-suite acceptance.
- **What was already done:** all requested findings addressed; 616 focused passes and one
  existing skip; Ruff/format/mypy; 25 unchanged normal definitions; 19 rerun/additional
  mutations and five tracked comparison mutations killed, with zero survivors; probes
  truthfully reported; complete configuration audit; 20-file SHA-256 manifest refrozen.
- **What the next agent must do:** verify the refrozen manifest; dispatch fresh Sol/Opus
  security reviews; integrate only accepted work; run the canonical full suite, then
  regenerate stale qualification and registry evidence under separately authorized scope.
- **What must not be repeated:** no worktree environment repair/full-suite retry, real
  credential inspection, evidence rebinding, capacity-one policy widening, Git delivery
  by this implementer, or treating old defect probes/direct editor validation as proof
  of current correction composition. Do not count CPU doubles as GPU/quality acceptance.

Branch: `codex/b3-tls-qualifier-20261001`; unchanged HEAD/base
`87b5ee5ebfdc54bed26a7b12e2672f8e8b5f52cb`. No commit or push, as instructed.
The original Attempt 1 manifest is preserved at `.tmp/review/candidate-manifest.attempt1.json`;
current `.tmp/review/candidate-manifest.json` contains SHA-256 for every candidate path.
Lessons are recorded in `tasks/LESSONS_LEARNED.md`.

## Attempt 3 assignment (AGENT_TASK_TEMPLATE)

- **Task name:** R2-B3 TLS qualifier, tier 2 Attempt 3 (Claude side of the tier-2 pair).
- **Responsible role:** Developer (security-sensitive evidence code).
- **Host, model, agent definition:** Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`),
  `.claude/agents/sonnet-implementer-high.md`. Difficulty hard, high risk (evidence binding,
  authorization). Effort high: a leaked credential or a cross-mode evidence acceptance is
  a security defect. Preloaded skills: `config-audit`, `handoff-report` (read from
  `.claude/skills/*/SKILL.md`; they were loaded late in this session, before any edit).
- **Objective:** close the PM-adjudicated Attempt 2 re-review findings: Sol P1 logging
  disclosure, Sol P1 cross-mode evidence acceptance, Sol P2 valid CA bundle refused, and Opus
  P3-1/P3-2/P3-3.
- **Current status:** IMPLEMENTING; Attempt 2 candidate frozen as 20 files (manifest hashes
  verified before editing).
- **What was already done:** Attempt 2 and its two independent re-reviews (Sol 6.1: NOT READY
  with P1 x2 and P2; Opus 5.5: P3 only).
- **Scope and affected files:** the shared qualifier and served-evidence validator, the capability
  evidence schema (one optional field), the external Images Edit composition, tracked B3 tests,
  docs and task records. Excluded: P3-A2-3, evidence rebinding, hash formulas.
- **Acceptance criteria:** the eleven focused suites, Ruff, win32 mypy, reviewer probes and
  mutants rerun once, and new mutants for every fix with passing copied-source controls.
- **Constraints and security cautions:** worktree only, generated dummy credentials, loopback
  owned HTTPS servers stopped before handoff, no real secret access, no install, internet, GPU,
  model or provider call, no full suite, no Git writes.
- **What must not be repeated:** rebinding evidence, environment repair, treating direct validator
  fixtures as correction composition, or weakening the v6/v3 formulas.

### Configuration impact (Attempt 3, before runtime edits)

No operator-controlled model, provider, device, resource, concurrency, timeout or path value
changes. Sources of truth stay `LoopbackTestSecuritySettings`, the binding's endpoint, key and
CA fields, and the evidence path and digest. Added items are protocol or safety invariants:

- the log-redaction placeholder, the SDK and transport logger roots, the redaction layers and
  the service-info batch `outcome` allowlist (protocol-bound and safety-bound);
- one optional evidence field, `loopback_test_security_schema`, that names the test mode
  (`images_edit_loopback_security_v1`); normal evidence omits it so historical bytes are valid;
- the unique-DER-set CA rule, replacing the PEM certificate count;
- tests only: reflecting endpoints, the `::1` probe assertion and listener-tamper cases.

Example profiles need no new field; their comments already describe B3 mode and are unchanged.

## Completion report (Attempt 3)

> **Superseded by Attempt 4 for logging and service-info handling.** Sol 6.1 rejected the
> record-factory, logger-level, response-hook and service-info redaction design below. Those
> items no longer exist; do not rely on the Attempt 3 logging audit rows or the claim that every
> record is protected. The evidence-mode, CA-set, outcome-allowlist, `::1` and rehashed-tamper
> parts of this report remain accepted.

**Current status:** REVIEWING. Attempt 3 author gates pass; fresh independent review and the
PM's canonical full suite after integration remain acceptance gates.

**Changes by finding:**

- **Sol P1, logging disclosure.** A verified loopback response could reflect the token into
  `x-request-id`, which the pinned `openai` 3.13.0 client logs at DEBUG (`request_id`) and
  `httpcore2` traces. Four independent layers now keep it out of every record at any level:
  (1) an SDK response hook replaces a reflected value in response headers before the SDK reads
  them; (2) a reference-counted record-factory redaction replaces the verbatim token in the
  rendered message, exception text and stack text of any record created while a request runs;
  (3) the SDK and transport loggers (`openai`, `httpx`, `httpx2`, `httpcore`, `httpcore2`) are
  held at WARNING for the same extent, which also covers an encoded copy that substring redaction
  cannot recognize; (4) parsed service-info is redacted recursively (keys, values, nested lists).
  Install and restore are shared by concurrent requests, nest correctly, restore on exceptions
  and re-install when another party removes the factory. Tests use a reflecting TLS endpoint at
  DEBUG for one request and for concurrent requests, and disable each layer in turn.
- **Sol P1, cross-mode evidence acceptance.** The B3 qualifier now writes
  `loopback_test_security_schema` into the evidence it publishes (normal evidence omits the
  key, so its bytes are unchanged). `require_evidence_security_mode` makes the evidence consumer
  refuse the other mode in both directions: a normal external correction profile refuses B3
  evidence (the reviewed defect) and a B3 profile refuses unmarked evidence, through the real
  `serve_correction_jobs` composition for FLUX and through `openai_images_config_from_settings`
  for the capacity-one route. The served-report validator applies the same rule.
- **Sol P2, valid CA bundle.** Identity compares the unique DER set the PEM spells out with the
  unique trust anchors OpenSSL loaded. A repeated valid CA is accepted; an omitted anchor, an
  added certificate, a CA:FALSE entry and malformed or unbalanced PEM blocks are refused.
- **Opus P3-1.** Service-info `recent_batches[].outcome` passes a fixed allowlist; any other
  value becomes `unrecognized_batch_outcome`. A reflecting service-info test covers it.
- **Opus P3-2.** The `::1` probe test asserts `_probe_port(port, 5, host="::1") == "accepted"`
  while the listener is open, which kills the hard-coded `127.0.0.1` mutant on Windows.
- **Opus P3-3.** Rehashed-tamper composition tests cover the listener-budget check (a tampered
  recorded listener budget; the recorded listener is self-referential) and the `managed_local`
  check (a strictly valid external recorded listener), for both routes. The `managed_local`
  mutant first survived the budget-only test and is now killed by its own message-level test; it
  remains a defense-in-depth layer because an external listener would also fail later checks.

**Changed files (Attempt 3 delta over the frozen 20):** `images_edit_qualification.py`,
`images_edit_served_evidence.py`, `external_openai_services.py`, `openai_images_editor.py`
(one optional evidence field), `tests/unit/test_b3_tls_qualifier.py`,
`tests/unit/test_images_edit_qualification.py`, the new
`tests/unit/test_b3_credential_log_redaction.py`, docs and task records.

**Commands and results:** every Python invocation used `. .tmp/a3-env.ps1` (canonical
interpreter, explicit worktree source, no user site or bytecode, project-local TMP/TEMP/TMPDIR
and mypy cache, offline flags).

| Command / check | Actual result | Evidence |
|---|---|---|
| Eleven focused suites (command below) after the last source edit | 698 passed, 1 skipped; 538.83 s (eleven Opus-listed suites plus the new log-redaction suite) | `.tmp/a3-focused-final.log` |
| `ruff check src tests`, `ruff format --check src tests` | passed; 361 files formatted | run after the last edit |
| `mypy --platform win32 src` | passed; 150 source files | `.tmp/a3-mypy.log` |
| `.tmp/review/opus/formula_compare.py` | all 25 definitions IDENTICAL to base | `.tmp/a3-formulas.log` |
| `.tmp/a3_mutants.py` (16 new mutants) | 16 killed with passing controls; the `managed_local` mutant first survived the budget-only test and was killed by the rerun after the external-listener test was added | `.tmp/a3-mutants-out/results.json`, `.tmp/a3-mutants-out-N3_no_listener_budget_check-N4_no_managed_local_check/results.json` |
| `.tmp/a3_old_mutants.py` (copy of `a2_mutants.py`, 4 refreshed patterns) | 16 killed (Opus M1-M10 including M2a/M2b/M4a/M4b/M6, Sol's four); every control passed | `.tmp/a3-old-mutants.log` |
| `.tmp/a3_old_extra.py` (copy of `a2_extra_mutants.py`) | 3 killed; controls passed | `.tmp/a3-old-extra.log` |
| `.tmp/a3-opus-a2/run_mutants.py` (copy of the Opus A2 runner, 4 refreshed patterns) | control 398 passed, 1 skipped; 23 of 25 mutants killed; survivors N5 and N7 are the two equivalent mutants the Opus review documented | `.tmp/a3-opus-a2-mutants.log`, `.tmp/a3-opus-a2/mutants.json` |
| Sol and Opus probe files, unchanged | Sol A2 new probes 4 failed (each asserts a defect now fixed); Sol A1 probes 10 passed, 2 failed (obsolete disclosure assertions); Opus A2 probes 17 passed, 3 failed (obsolete defect assertions); Opus A1 probes 5 passed, 1 failed (obsolete CA:FALSE acceptance) | `.tmp/a3-sol-probes.log`, `.tmp/a3-opus-probes.log` |

The one skip is the existing Windows directory-symlink privilege case. CPU TLS and
backend/process/GPU doubles are not live model, GPU, visual or performance acceptance. The
reviewers' scripts were copied, not edited: only the replaced text of four mutations
(`M2a`, `M2b`, `M4a`, `M6`) was refreshed because Attempt 3 moved that source text; each
keeps its original semantics. The first full run of the new mutant script reported the
`managed_local` mutant as surviving (as then expected); a strictly valid external listener test
was added and that mutant, with the budget mutant, was rerun and killed.

### Mutant and probe table (Attempt 3)

| Mutation / probe | Outcome / killing regression |
|---|---|
| L1 remove record factory | killed; `redaction_only` layer tests, scope nesting, exception/stack scrub |
| L2 remove logger-level suppression | killed; `suppression_only` layer tests, scope nesting |
| L3 `_call_edit` without credential scope | killed; one-request and concurrent reflecting-endpoint tests |
| L4 remove SDK response hook | killed; SDK hook test |
| L5 remove service-info sanitization | killed; service-info tests (all layer variants) |
| L6 remove outcome allowlist | killed; allowlist and runner reflected-outcome tests |
| L7 guard not re-installed after foreign factory removal | killed; foreign-wrapper test |
| M1 remove mode check in config consumer | killed; normal-refuses-B3 and B3-refuses-unmarked tests |
| M2 remove mode check in served-report validator | killed; direct validator test |
| M3 runner does not mark B3 evidence | killed; runner publication test |
| M4 runner marks normal evidence | killed; existing live-runner evidence test |
| C1 CA count instead of unique set | killed; repeated-CA test |
| C2 remove CA set check | killed; CA:FALSE, omitted-anchor and malformed-PEM tests |
| N3 remove listener budget check | killed; rehashed budget tamper (both routes) |
| N4 remove `managed_local` check | killed; valid external listener (both routes); survived the earlier budget-only test |
| P1 hard-coded IPv4 port probe | killed; `::1` accepted assertion |
| Opus M1-M10, Sol's four, three Attempt 2 remediation mutants | all killed with passing controls (reruns above) |
| Unchanged Sol and Opus probes | Every failing probe asserts the defect this attempt fixed: reflected token in the DEBUG log, duplicate CA refused, normal profile accepting B3 evidence (Sol A2 x4; Opus A2 also records a verbatim reflected batch outcome, now the sentinel). The Opus managed-listener probe and the other 17+ pass. Probe files are unchanged |

### Configuration audit (Attempt 3, new and changed rows)

> Rows for the placeholder, logger roots, record-factory layer, logger-level suppression,
> reference counting, SDK response hook and service-info redaction are superseded and removed
> by Attempt 4 (see its audit). The remaining rows stay valid.

The 27 rows of the Attempt 2 audit remain valid except where noted below. No operator field,
profile field or material default is added. Test names are in
`tests/unit/test_b3_credential_log_redaction.py` (log) or `tests/unit/test_b3_tls_qualifier.py`
(B3) unless stated.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Credential redaction placeholder `<redacted-credential>` | `_CREDENTIAL_PLACEHOLDER` in the qualifier | fixed text, never derived from the token | deployment section 10 | every reflecting-endpoint test; `test_without_credential_replaces_keys_values_and_nested_strings` | protocol-bound |
| SDK and transport logger roots | `_TRANSPORT_LOGGER_ROOTS` | roots of the pinned `openai`, `httpx`, `httpx2`, `httpcore`, `httpcore2` | section 10 | `suppression_only` variants; `test_scopes_nest_redact_every_active_credential_and_restore_the_process` | protocol-bound |
| Record-factory redaction layer | `_CredentialLogGuard`, `_scrub_record` | verbatim token in message, exception and stack text; an unrenderable record is blanked | section 10 | `redaction_only` variants; `test_exception_and_stack_text_and_unrenderable_records_are_scrubbed` | safety-bound |
| Logger-level suppression layer | `_CredentialLogGuard._install` | transport loggers held at WARNING during a request; levels restored | section 10 | `suppression_only` variants (encoded copy); restore and explicit-leaf tests | safety-bound |
| Reference counting, nesting, concurrency, factory re-install | guard lock and counters | shared install/restore; exception-safe; foreign wrapper stays inert | section 10 | concurrent-request tests; `test_a_scope_restores_the_process_when_its_body_raises`; foreign-wrapper test | safety-bound |
| SDK response-header sanitization | `_credential_response_hook` in `_openai_client` | keyed B3 probe only; keyless loopback has no hook | section 10 | `test_sdk_response_hook_redacts_reflected_request_id_at_the_source`; keyless test | safety-bound |
| Service-info result redaction | `fetch_service_info` / `_without_credential` | keys, values, nested lists and dicts | section 10 | `test_reflected_service_info_never_reaches_a_log_record_or_the_result` | safety-bound |
| Batch `outcome` allowlist and sentinel `unrecognized_batch_outcome` | `_SERVICE_BATCH_OUTCOMES`, `_service_batch_outcome` | `completed`, `failed`, `cleanup_failed` and the codes of `LocalEditorError` that the editor service reports; anything else is the sentinel | section 10 | `test_service_batch_outcome_keeps_only_fixed_protocol_values`; `test_reflected_outcome_never_enters_exercise_cases_or_rounds` | protocol-bound |
| Evidence mode field `loopback_test_security_schema` | `OpenAIImagesEditCapabilityEvidence` (optional, `None` for normal evidence) | literal `images_edit_loopback_security_v1` or absent; normal bytes unchanged | section 10, N049 | `test_evidence_security_mode_covers_every_combination`; runner publication tests | protocol-bound |
| Evidence mode isolation | `require_evidence_security_mode` in the config consumer and the served-report validator | B3 refuses unmarked, normal refuses marked, unknown schema refused | section 10, editors guide | `test_normal_external_consumer_refuses_unchanged_b3_evidence`; `test_normal_external_serve_composition_refuses_b3_evidence`; `test_b3_consumer_refuses_unmarked_normal_evidence_through_composition`; positive controls | safety-bound |
| Runner marks B3 evidence only | publication step of the owned runner | key written only when a security report exists | section 10 | `test_tls_runner_publishes_fresh_report_consumed_by_another_run`; `test_live_runner_publishes_a_report_and_evidence_through_an_in_process_endpoint` | protocol-bound |
| CA identity rule (unique DER set; replaces count) | `_pem_certificates_der`, `loopback_served_security_identity` | unique PEM DER set equals the loaded trust anchors; balanced base64 blocks | section 10, N049 | `test_repeated_valid_ca_certificates_form_the_same_unique_set`; `test_a_repeated_ca_does_not_hide_an_added_certificate`; `test_a_repeated_ca_does_not_hide_an_omitted_trust_anchor`; `test_malformed_certificate_blocks_are_refused`; `test_ca_identity_rejects_non_ca_certificate` | safety-bound |
| PEM block delimiters and base64 decoding | `_PEM_CERTIFICATE_BLOCK` | RFC 7468 certificate label, strict base64 | section 10 | malformed-block cases | protocol-bound |
| Listener budget check (external B3 consumer) | `validate_loopback_external_served_report` | recorded listener budget equals the evidence budget | section 10 | `test_rehashed_listener_tampering_is_refused_through_composition[listener_budget]` (both routes) | safety-bound |
| `managed_local` producer check | same function | recorded listener must be managed | section 10 | `...[external_listener]` and `...[external_flag_only]` | safety-bound |
| Loopback host used by port probes | `ManagedServiceApiSettings.bind_host` | probe connects to the configured host | editor example | `test_ipv6_port_probes_use_configured_loopback_host` (now asserts `accepted`) | configurable |

Literal classification is exhaustive for the changed runtime paths: the placeholder, logger
roots, wire schema names, batch outcome values and PEM syntax are protocol-bound; the redaction
layers, mode isolation, CA set rule and listener checks are safety-bound; host, endpoint, key and
CA paths stay configurable. Test tokens, ports and TLS material are test-only. No new
artifact-bound identity and no unclassified or defect literal remains.

### Exact validation commands (Attempt 3)

```powershell
. .tmp/a3-env.ps1
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/bt-a3-focused tests/unit/test_b3_tls_qualifier.py tests/unit/test_b3_credential_log_redaction.py tests/unit/test_loopback_test_security.py tests/unit/test_loopback_composition_security.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_images_edit_capacity_one_qualification.py tests/unit/test_images_edit_qualification.py tests/unit/test_external_openai_services.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_loopback_security_mutations.py tests/unit/test_correction_production.py tests/unit/test_openai_images_production_and_geometry.py -q
& $py -m ruff check src tests
& $py -m ruff format --check src tests
& $py -m mypy --platform win32 src
& $py .tmp/review/opus/formula_compare.py
& $py .tmp/a3_mutants.py
& $py .tmp/a3_old_mutants.py
& $py .tmp/a3_old_extra.py
& $py .tmp/a3-opus-a2/run_mutants.py
```

All owned test servers joined and stopped; copied-source children returned. No server or
worker was intentionally retained, and no install, internet, GPU, model or provider call, real
credential access, commit, push, stash or merge occurred.

**not_run:** full suite and baseline or environment re-sampling; fresh independent Attempt 3
reviews; PM integration and Git delivery; Linux CI; GPU, model, provider, cloud and live P6;
cross-host, image-quality and performance acceptance; P3-A2-3. Existing implementation-bound
served, FLUX HTTP, Qwen HTTP and dependent registry authorizations remain stale: the changed
qualifier, validator, external-services and evidence modules are already in the unchanged hash
scopes. No report or authorization was rebound.

## Handoff (Attempt 3)

- **Current status:** REVIEWING; author validation complete, awaiting fresh independent review
  and the PM's canonical post-integration full suite.
- **What was already done:** all six adjudicated findings fixed with tracked tests; focused
  suites, Ruff, mypy, 25 unchanged normal definitions, 16 new mutants and the reviewers' mutant
  suites rerun with zero survivors beyond the two Opus-documented equivalent mutants (N5, N7);
  probes reported truthfully; audit and docs updated; the manifest is refrozen as 22 files
  (the frozen 20, `openai_images_editor.py` and the new log-redaction test file). The Attempt 1
  and Attempt 2 manifests are preserved as `candidate-manifest.attempt1.json` and
  `candidate-manifest.attempt2.json`.
- **What the next agent must do:** verify the manifest, obtain fresh Sol and Opus review of the
  delta, integrate only accepted work, run the canonical full suite, then regenerate stale
  qualification and registry evidence under separately authorized scope.
- **What must not be repeated:** environment repairs, full-suite retries in this worktree, real
  credential inspection, evidence rebinding, capacity-one policy widening, or counting CPU
  doubles as GPU or quality acceptance.

## Attempt 4 assignment (AGENT_TASK_TEMPLATE)

- **Task name:** R2-B3 TLS qualifier, tier 2 Attempt 4 (final tier-2 attempt; second as Sonnet 5.5).
- **Responsible role:** Developer (security-sensitive evidence code).
- **Host, model, agent definition:** Claude Code, Sonnet 5.5 (`claude-sonnet-5-5`),
  `.claude/agents/sonnet-implementer-high.md`. Difficulty hard, high risk (evidence binding,
  credential disclosure). Effort high: the Attempt 3 review found that process-global logging
  control cannot be made sound, so the design changes at the data boundary. Preloaded skills:
  `config-audit`, `handoff-report`.
- **Objective:** close the GPT-6.1 Sol NOT READY review of Attempt 3 (two P1, one P2):
  service-info reflections escaping through exceptions and encoded report fields (P1-1), the
  bypassable logging guard (P1-2) and the process-wide WARNING hold (P2).
- **Current status:** IMPLEMENTING; Attempt 3 candidate frozen as 22 files (manifest preserved as
  `.tmp/review/candidate-manifest-a3.json`).
- **What was already done:** Attempts 1 to 3 and their reviews. Sol accepts as fixed: cross-mode
  evidence, duplicate-CA identity, the outcome allowlist, the `::1` probe, the rehashed-tamper
  tests and every Attempt 1 finding.
- **Scope and affected files:** `images_edit_qualification.py` (transport boundary and typed
  projection), tracked B3 tests, docs and task records. Excluded: evidence rebinding, hash
  formulas, other modules.
- **Acceptance criteria:** every Sol A3 probe shows its defect absent (or fails because the removed
  internal no longer exists, reported truthfully); new tracked regressions for the 302 reflection,
  the percent-encoded body through the real runner, and the removed process-global logging state;
  the focused suites, Ruff, win32 mypy, 25 identical formulas, rerun mutants plus new mutants for
  the transport sanitizer and the projection.
- **Constraints and security cautions:** worktree only, generated dummy credentials, loopback owned
  HTTPS servers stopped before handoff, no real secret access, no install, internet, GPU, model or
  provider call, no full suite, no Git writes, no process-global logging mutation.
- **What must not be repeated:** policing library logging through the record factory, logger
  levels or per-record redaction; substring-only redaction of untrusted text; persisting raw
  service snapshots.

### Configuration impact (Attempt 4, before runtime edits)

No operator-controlled model, provider, device, resource, concurrency, timeout or path value
changes. Sources of truth stay `LoopbackTestSecuritySettings`, the binding's endpoint, key and CA
fields, and the evidence path and digest. The qualifier's own HTTP clients are rebuilt over a
boundary transport that keeps the verifying TLS context (`client_verify`) on the inner transport.

Removed (Attempt 3 values that were hidden process state): the transport logger roots, the
redaction placeholder, the record-factory guard, the response hook and the service-info
substring redaction. Added items are protocol or safety invariants, not user choices:

- the response-header allowlist (`content-type`, `content-length`, `content-encoding`) and the
  `x-request-id` grammar with its fixed placeholder (protocol-bound, safety-bound);
- the bounded error-body read and the fixed refusal bodies and messages (parser-bound,
  protocol-bound);
- the typed service-info projection: exact key sets and value kinds of the service's own
  `service-info` document (protocol-bound), plus the credential-form rejection list (safety-bound);
- fixed refusal codes such as `service-info capacity is invalid` (protocol-bound);
- tests only: reflecting endpoints (redirect, error body, encoded fields), the factory, logger
  and thread probes that show the removed state.

Example profiles need no new field; their comments already describe B3 mode and are unchanged.

## Completion report (Attempt 4)

**Current status:** REVIEWING. Attempt 4 author gates pass; fresh independent review and the PM's
canonical full suite after integration remain acceptance gates.

**Design change.** Attempt 3 tried to police third-party logging with process-global state. Sol
6.1 bypassed that guard and showed it also damaged unrelated logging, so Attempt 4 removes every
piece of it (record factory, logger levels, SDK response hook, placeholder, substring
redaction of service-info) and sanitises the listener's untrusted answer at the data boundary:

- **Boundary transport** (`_boundary_transport`) under both HTTP clients (SDK client over
  `httpx2`, service-info client over `httpx`). It forwards only `content-type`,
  `content-length` and `content-encoding` (strict grammar), keeps `x-request-id` only as a plain
  identifier (`[A-Za-z0-9._-]{1,128}`) that carries no spelling of the key (else
  `unrecognized-request-id`), drops the reason phrase, refuses a 3xx and a malformed response
  head with fixed `TransportError` messages raised outside any `except` block (no cause or
  context), turns an SDK error status into a fixed JSON body with an allowlisted code (anything
  else `unrecognized_error_code`) and makes a non-2xx service-info a fixed refusal. The
  verifying TLS context lives on the inner transport, because a client built over an explicit
  transport ignores its own `verify`.
- **Typed projection** (`project_service_info`, `served_report_views`): exact top-level and
  nested key sets and value kinds that mirror the service's own dataclasses and snapshots (a test
  compares them to the real objects), `capabilities` re-validated through `EditorCapabilities`,
  `images_edit` rebuilt from `ImagesEditEndpointConfig.advertisement` and required equal, free-text
  fields (`ownership`, `exit_reason`, `resource_envelope`) typed then dropped, the batch outcome
  allowlist kept, and any document that carries the key as a literal, reversed, percent, hex or
  base64 copy refused with a fixed message that names only the field. The report fields
  `served`, `scheduler_after` and `lifecycle_after` are re-typed from the projections, and the
  report and the failure record are scanned for every key spelling before they are written.
- **No logging mutation.** The qualifier only reads logging state (an AST test proves the module
  calls none of `setLogRecordFactory`, `setLevel`, `addFilter`, `addHandler`, `disable`). One
  addition beyond the PM direction, reversible: `httpcore`/`httpcore2` log the raw response head at
  DEBUG below any transport wrapper (confirmed experimentally), and the project cannot control
  that logger, so a keyed run refuses to send and the runner refuses to start while one of those
  loggers would emit DEBUG (a root logger at DEBUG also trips it).

**Changes by finding:**

- **P1-1 service-info reflections.** A 302 `Location`, an error status and a malformed head are
  fixed refusals without a credential-bearing cause or context. A percent-encoded (or any
  encoded) copy in a body field is refused by the projection or dropped by it; raw lifecycle and
  snapshots are no longer persisted. Regressions: real HTTPS 302 reflection
  (`test_service_info_redirect_is_a_fixed_refusal_without_cause_or_context`, SDK redirect test),
  the real runner with a percent-encoded lifecycle echo
  (`test_the_real_runner_refuses_a_percent_encoded_echo_on_the_wire`), a widened fetch and a
  report or failure record carrying the key in another spelling.
- **P1-2 bypassable guard.** Nothing remains to bypass: no factory, level or scope exists, and the
  loggers above the transport only receive sanitised data. Regressions: active-scope factory
  replacement (`test_a_record_factory_replaced_during_a_request_cannot_expose_the_head`), a
  late child DEBUG logger and structured `extra` fields
  (`test_loggers_above_the_boundary_see_only_the_sanitised_head`, which also holds a positive
  control showing the sanitised `request_id` is what the SDK logs).
- **P2 process-wide hold.** Unrelated threads' INFO records and a concurrent operator level
  change are untouched while requests run
  (`test_the_qualifier_changes_no_process_wide_logging_state_while_requests_run`).

**Behaviour changes to know:** a non-2xx service-info now raises `httpx.TransportError` with a
fixed message (it was `httpx.HTTPStatusError`; the readiness loop still retries, since both are
`httpx.HTTPError`); reports no longer carry `lifecycle.ownership`, `resource_envelope`,
`exit_reason` or worker `ownership` text; `scheduler_after` and `lifecycle_after` are typed
views; a root logger at DEBUG now makes a keyed run refuse. Hash formulas and the v6/v3 and
v7/v4 schemas are untouched (25 definitions identical); no evidence was rebound.

**Changed files (Attempt 4 delta over the Attempt 3 candidate):**
`src/image_correction/images_edit_qualification.py` (boundary transport, projection, removed
logging guard), the new `tests/unit/test_b3_response_boundary.py` (replaces the deleted
`tests/unit/test_b3_credential_log_redaction.py`), `tests/unit/test_b3_tls_qualifier.py` (401
assertion; DEBUG on the SDK loggers instead of the root), docs and task records.

**Commands and results:** every Python invocation used `. .tmp/a3-env.ps1` (canonical
interpreter, explicit worktree source, no user site or bytecode, project-local TMP/TEMP/TMPDIR
and mypy cache, offline flags). Test levels are unit and mock_contract with real loopback TLS
test-owned servers and backend doubles only.

| Command / check | Actual result | Evidence |
|---|---|---|
| Twelve focused suites (command below) after the last edit | 836 passed, 1 skipped; 624.68 s | `.tmp/a4-focused-2.log` |
| `ruff check src tests`, `ruff format --check src tests` | passed; 361 files formatted | run after the last source edit |
| `mypy --platform win32 src` | passed; 150 source files | `.tmp/a4-mypy.log` |
| `.tmp/review/opus/formula_compare.py` | all 25 definitions IDENTICAL to base | `.tmp/a4-formulas.log` |
| `.tmp/a4_mutants.py` (31 mutants) | 31 killed, every control passed | `.tmp/a4-evidence/a4-mutants-main-results.json`, `.tmp/a4-evidence/a4-mutants-rerun-results.json` (the five mutants rerun after the selection and helper fixes) |
| `.tmp/a4_old_mutants.py` (copy of the Attempt 3 reviewer runner, 2 refreshed patterns) | 16 killed (Opus M1-M10 including M2a/M2b/M4a/M4b/M6, Sol's four); every control passed | `.tmp/a4-old-mutants.log`, `.tmp/a4-evidence/a4-old-mutants-results.json` |
| `.tmp/a4_old_extra.py` | 3 killed; every control passed | `.tmp/a4-old-extra.log`, `.tmp/a4-evidence/a4-old-extra-results.json` |
| `.tmp/a4-opus-a2/run_mutants.py --broad` (copy of the Opus A2 runner, 2 refreshed patterns) | control 623 passed, 1 skipped; 22 of 23 replayed mutants killed; the survivor N5 is the equivalent mutant the Opus review documented; N6 and N7 `not_run` (the PM stopped the replay to free the CPU; N7 is the other documented equivalent mutant and N6 targets code Attempt 4 did not change) | `.tmp/a4-opus-a2-mutants.log` |
| Reviewer probe files, unchanged | see the probe table | `.tmp/a4-sol-probes-final.log` |

The one skip is the existing Windows directory-symlink privilege case. During the run the first
mutant pass reported three survivors (J2, J3, J9) and one failing control (B8); all four were
author errors, not source gaps: the `-k` expression named a test by a parameter name instead of
its id, and a cached helper called `asyncio.run` inside a server event loop. The selection and
helper were fixed and those five mutants (with J4) were rerun and killed. The first focused run
also showed two failures in `test_b3_tls_qualifier.py` (DEBUG on the root logger now trips the
tracing refusal); the test now raises the `openai`, `httpx` and `httpx2` loggers individually.

### Mutant and probe table (Attempt 4)

| Mutation / probe | Outcome / killing regression |
|---|---|
| B1 remove 3xx refusal | killed; SDK and service-info redirect tests |
| B2 pass an error status through | killed; reflected-error, status and runner tests |
| B3 forward all response headers | killed; head-allowlist and hostile-header tests |
| B4 keep the raw `x-request-id` | killed; request-id tests |
| B5 no credential check on the request id | killed; request-id credential-form kinds |
| B6 no `ProtocolError` conversion | killed; malformed-response test |
| B7 no tracing check | killed; tracing refusal tests |
| B8 content-type grammar dropped | killed; malformed and reflected content-type tests |
| B9 error code not allowlisted | killed; allowlisted-code and reflected-error tests |
| B10a/b inner TLS verification dropped (SDK, service-info) | killed; wrong-CA TLS probe test |
| B11/B12 client bypasses the boundary (SDK, service-info) | killed; reflected-error, redirect and hostile-header tests |
| J1 no credential scan in the projection | killed; reflected-credential matrix (13 fields x 8 spellings) |
| J2/J3/J4 unknown top-level, lifecycle or nested keys accepted | killed; matrix, kinds-and-bounds, typed-shape and report-view tests |
| J5 no re-typed views in `verify_served_exercise` | killed; widened-fetch real-runner test |
| J6 report written without the credential scan | killed; real-runner report test |
| J7 no outcome allowlist in the projection | killed; outcome tests |
| J8 failure record written without the scan | killed; real-runner failure-record test (added) |
| J9 `images_edit` not compared to the rebuilt advertisement | killed; matrix `images_edit_*` entries |
| M1-M4, C1, C2, N3, N4, P1 (Attempt 3 mutants, retargeted) | killed; same regressions as Attempt 3 |
| Sol A3 probes (11 failed) | Eight fail with `AttributeError` because they call the removed `credential_log_scope`, `_CREDENTIAL_LOG_GUARD` or `_without_credential`; three run through and show the defect absent (real 302 reflection raises no key-bearing exception; reflected service-info is refused instead of returned; the real runner fails closed on the percent-encoded lifecycle). Tracked regressions replace each |
| Sol A2 new probes (3 failed, 1 passed) | The three failures assert defects fixed in Attempt 3 or 4. The one that passes swaps the SDK client's transport after construction with a mock, removing the boundary itself, and asserts the SDK logs the reflected id: it passes because the probe deletes the boundary, not because the production path leaks |
| Sol A1 probes (10 passed, 2 failed), Opus A1 probes (5 passed, 1 failed) | Unchanged from Attempt 3: the failures assert fixed defects (reflected key in an exception or failure record; non-CA trust anchor) |
| Opus A2 probes (16 passed, 4 failed) | Three unchanged fixed-defect assertions; the new fourth (`test_ipv6_verified_tls_service_info_and_sdk_edit`) expects `httpx.HTTPStatusError` for a wrong key and now receives the fixed `httpx.TransportError` (documented behaviour change; the tracked tests assert the new type) |

### Configuration audit (Attempt 4, new and changed rows)

No operator field, profile field or material default is added or changed. The Attempt 3 rows for
the placeholder, logger roots, record-factory layer, logger-level suppression, reference counting,
SDK response hook and service-info redaction are removed (their code no longer exists). Test
names are in `tests/unit/test_b3_response_boundary.py` unless stated.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Response-header allowlist (`content-type`, `content-length`, `content-encoding`) | `_FORWARDED_RESPONSE_HEADERS` | each value by a strict grammar; malformed or credential-bearing is a fixed refusal | deployment 10 | `test_success_response_head_is_reduced_to_the_allowlist`; `test_malformed_forwarded_headers_are_a_fixed_transport_refusal` | protocol-bound |
| Request-id grammar `[A-Za-z0-9._-]{1,128}` and placeholder `unrecognized-request-id` | `_REQUEST_ID_PATTERN`, `_UNRECOGNIZED_REQUEST_ID` | full match and no credential form, else placeholder | deployment 10 | success-head test (12 request-id kinds); `test_loggers_above_the_boundary_see_only_the_sanitised_head` | protocol-bound, safety-bound |
| Fixed refusal messages (`_REDIRECT_REFUSED`, `_MALFORMED_RESPONSE`, `the endpoint answered HTTP {status}`, `_TRACING_REFUSED`, `service-info <field> is invalid`) | module constants | text never derived from endpoint data | deployment 10 | redirect, malformed, error-status and refusal tests (assert no cause or context) | protocol-bound |
| Error-body bound `_MAX_ERROR_BODY_BYTES` (64 KiB) and fixed SDK error body | `_read_bounded`, `_refused_error_body` | bounded read; only an allowlisted code is carried | deployment 10 | `test_unparseable_and_oversized_error_bodies_become_the_sentinel` | parser-bound (protocol-bound) |
| Error-code allowlist and `unrecognized_error_code` | `_QUALIFICATION_ERROR_CODES` (unchanged) | membership else sentinel | existing | `test_allowlisted_error_code_passes_the_boundary`; reflected-error test | protocol-bound |
| Redirects refused; 3xx never followed | boundary transport and `follow_redirects=False` | any 3xx is a fixed refusal | deployment 10 | SDK and service-info redirect tests (real HTTPS 302) | safety-bound |
| Inner transport carries `client_verify(...)` | `_openai_client`, `fetch_service_info` | verifying TLS context on the inner transport | deployment 10 | `test_tls_probe_uses_verified_ca_and_bearer_for_sdk_and_service_info` (wrong CA) | safety-bound |
| Service-info projection specs (`_INFO_*`) and key sets | `project_service_info`, `_project_*` | exact keys and kinds; equality with the service's own dataclasses and snapshots; `images_edit` rebuilt and compared; `capabilities` re-validated | deployment 10, N049 | `test_typed_shapes_equal_the_services_own_dataclasses_and_snapshots`; `test_service_info_kinds_and_bounds_are_enforced`; reflected-credential matrix | protocol-bound |
| Free-text service fields typed then dropped | `_INFO_WORKER_SPEC`, lifecycle projection | present and typed, never persisted | deployment 10 | `test_free_text_fields_are_typed_then_dropped_never_persisted` | safety-bound |
| Parser limits (`_MAX_INFO_ITEMS`, request-id counts, integer and number bounds) | module constants | bounded lists, ints and numbers | none | kinds-and-bounds test | parser-bound (protocol-bound) |
| Credential spellings (literal, reversed, percent, hex, base64 at three alignments, `Bearer`) | `_credential_forms`, `_carries_credential` | matched case-insensitively, also against the percent-decoded text | deployment 10 | `test_credential_forms_cover_the_spellings_and_embedded_base64_alignments`; matrix | safety-bound |
| Report views re-typed from projections | `served_report_views`, `verify_served_exercise` | `served`, `scheduler_after`, `lifecycle_after` rebuilt with exact keys | deployment 10 | report-views and widened-fetch tests | safety-bound |
| Report and failure record scanned before writing | `_checked_json` | any credential spelling refuses the write | deployment 10 | report and failure-record real-runner tests; `_checked_json` direct test | safety-bound |
| Pool-library DEBUG tracing refusal (keyed runs only) | `_transport_tracing_enabled`, `_TRACING_LOGGER_ROOTS` | read-only `isEnabledFor(DEBUG)` over `httpcore`, `httpcore2` and existing children; runner refuses to start | deployment 10 | tracing refusal tests (parametrized loggers, read-only, runner start); keyless probe unaffected | safety-bound |
| Removed Attempt 3 process state | none | no `setLogRecordFactory`, `setLevel`, `addFilter`, `addHandler`, `disable` in the module | deployment 10 | AST test; no-process-wide-logging-state test; foreign-factory test | safety-bound |
| Batch `outcome` allowlist and sentinel | `_SERVICE_BATCH_OUTCOMES` (unchanged) | fixed values else `unrecognized_batch_outcome` | existing | outcome tests | protocol-bound |
| Fetch behaviour on non-2xx service-info | `fetch_service_info` | `httpx.TransportError`, fixed message | none | `test_service_info_error_status_is_a_fixed_refusal`; `test_b3_tls_qualifier.py` 401 assertion | protocol-bound |

Literal classification is exhaustive for the changed runtime paths: the header names, grammars,
fixed messages, codes, key sets and bounds are protocol-bound or parser-bound; the redirect
refusal, credential spellings, re-typing, record scanning, tracing refusal and removed logging
state are safety-bound; endpoint, key and CA paths stay configurable through the existing
settings. Test keys, ports, TLS material and reflecting handlers are test-only. No new
artifact-bound identity and no unclassified or defect literal remains.

### Exact validation commands (Attempt 4)

```powershell
. .tmp/a3-env.ps1
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/bt-a4-focused2 tests/unit/test_b3_tls_qualifier.py tests/unit/test_b3_response_boundary.py tests/unit/test_loopback_test_security.py tests/unit/test_loopback_composition_security.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_images_edit_capacity_one_qualification.py tests/unit/test_images_edit_qualification.py tests/unit/test_external_openai_services.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_loopback_security_mutations.py tests/unit/test_correction_production.py tests/unit/test_openai_images_production_and_geometry.py -q
& $py -m ruff check src tests
& $py -m ruff format --check src tests
& $py -m mypy --platform win32 src
& $py .tmp/review/opus/formula_compare.py
& $py .tmp/a4_mutants.py
& $py .tmp/a4_old_mutants.py
& $py .tmp/a4_old_extra.py
& $py .tmp/a4-opus-a2/run_mutants.py --broad
& $py -m pytest -p no:cacheprovider -o "pythonpath=src tests tests/unit" .tmp/review/test_a3_sol61_probes.py   # and the other probe files
```

All owned test servers joined and stopped; copied-source children returned. The Opus A2 replay
processes were stopped at the PM's request. No server or worker was intentionally retained, and
no install, internet, GPU, model or provider call, real credential access, commit, push, stash or
merge occurred.

**Disk cleanup (user decision 109):** after the runs, every temporary tree this task created under
the worktree `.tmp` was deleted (about 3.4 GB): the mutant copies of all three runners
(`a3-mutants-out*`, `a4-mutants-out*`, `a3-opus-a2/mut`, `a4-opus-a2/mut`,
`review/a3-a2*` and `review/a4-a2*` copies), every `bt-*` and `a3-bt-1` basetemp, `a3-tmp`,
`mypy-a3` and the `.tmp/tests` scratch tree (2.3 GB). Kept: scripts, small logs, the four
result JSON files under `.tmp/a4-evidence/` and the reviewers' own files. Older `a2-*`, other mypy
caches and reviewer-owned `review/*` trees were not created here and were left alone.

**not_run:** the Opus A2 runner's mutants N6 and N7 (replay stopped at the PM's request);
full suite and baseline or environment re-sampling; fresh independent Attempt 4
reviews; PM integration and Git delivery; Linux CI; GPU, model, provider, cloud and live P6;
cross-host, image-quality and performance acceptance; P3-A2-3. The tracing refusal is a read-only
check that was exercised with loggers set to DEBUG in tests, not against a live operator
configuration. Existing implementation-bound served, FLUX HTTP, Qwen HTTP and dependent registry
authorizations remain stale: the changed qualifier is in an unchanged hash scope. No report or
authorization was rebound.

## Handoff (Attempt 4)

- **Current status:** REVIEWING; author validation complete, awaiting fresh independent review
  and the PM's canonical post-integration full suite.
- **What was already done:** both Sol P1 findings and the P2 closed by removing the logging guard
  and sanitising at the transport and projection; tracked regressions for every probe; focused
  suites, Ruff, mypy, 25 identical formulas, 31 new mutants and the reviewers' mutant runners
  rerun; docs, N049, audit and lessons updated; the manifest is refrozen (the Attempt 3
  manifest is preserved as `.tmp/review/candidate-manifest-a3.json`).
- **What the next agent must do:** verify the manifest, obtain fresh Sol and Opus review of the
  delta (tier 2's four attempts are spent; a failure here escalates to tier 3 Opus), decide
  whether the keyed-run DEBUG-tracing refusal stays, integrate only accepted work, run the
  canonical full suite, then regenerate stale qualification and registry evidence under
  separately authorized scope.
- **What must not be repeated:** policing library logging through the record factory, logger
  levels, filters or per-record redaction; substring-only redaction of untrusted text; persisting
  raw service snapshots; environment repairs, full-suite retries in this worktree, real
  credential inspection, evidence rebinding, capacity-one policy widening, or counting CPU
  doubles as GPU or quality acceptance.

## Attempt 5 assignment (AGENT_TASK_TEMPLATE)

- **Task name:** R2-B3 TLS qualifier, tier 3 Attempt 5 (Attempt 1 of 3 at tier 3; tier 2 spent
  Attempts 1-4: Sol 6.1 A1-A2, Sonnet 5.5 A3-A4).
- **Responsible role:** Developer (security-sensitive evidence code).
- **Host, model, agent definition:** Claude Code, Opus 5.5 (`claude-opus-5-5`),
  `.claude/agents/opus-implementer-high.md`. Difficulty hard, high risk (credential disclosure).
  Effort high: two P1 confidentiality findings in a transport boundary that already took four
  attempts. Preloaded skills: `config-audit`, `handoff-report`.
- **Objective:** close the GPT-6.1 Sol NOT READY review of Attempt 4: (P1-1) a malformed chunked
  HTTPS body exposes the reflected key through exception chains; (P1-2) DEBUG logging enabled
  after the preflight check still records raw response heads; plus investigate the intermittent
  `test_tls_runner_publishes_fresh_report_consumed_by_another_run` failure.
- **Current status at start:** IMPLEMENTING; Attempt 4 candidate frozen as 22 files (now preserved
  as `.tmp/review/candidate-manifest-a4.json`).
- **Scope and affected files:** `images_edit_qualification.py` (body boundary, owned keyed
  transport), tracked B3 tests (new `tests/unit/test_b3_wire_ownership.py`), `requirements.txt`
  (direct `h11` pin), docs, N049, notes and task records. Excluded: hash formulas, evidence
  rebinding, capacity-one policy, `secrets.py`, AGENTS.md and CLAUDE.md.
- **Constraints:** worktree only; generated dummy credentials; test-owned loopback TLS listeners
  stopped before handoff; no real secret access, install, internet, GPU, model or provider call;
  no full suite; no Git writes; no process-wide logging mutation; at most two pytest processes
  (heat limit; one was used throughout).
- **Mid-task PM updates:** user decision 110 (targeted mutation testing: mutants only for the
  changed lines, no A4 author-mutant replay unless this attempt changes their target) and user
  decision 111 (no reruns of old reviewer probe suites once tracked; the focused suites once at
  the end). Both arrived after part of the work had run; what ran before them is reported below
  and nothing was rerun after them.

### Configuration impact (Attempt 5, before runtime edits)

No operator-controlled model, provider, device, resource, concurrency, timeout or path value is
added or changed. Sources of truth stay `LoopbackTestSecuritySettings` and the binding's
endpoint, key file, CA bundle file, `request_timeout_seconds` and `max_response_bytes`. Changed
behaviour uses existing configured values or protocol and safety invariants:

- the SDK success-body bound is the binding's existing `max_response_bytes` (configurable); the
  service-info body bound is the existing `MAX_SERVICE_INFO_BYTES` (protocol-bound);
- the owned keyed transport's connect, write and read timeouts come from the request's timeout
  extension, which the clients already build from `request_timeout_seconds` (configurable);
- its trust is the existing `client_verify(tls_ca_bundle)` context (configurable CA file); it
  refuses any context that is not `CERT_REQUIRED` with hostname checking (safety-bound);
- `Accept-Encoding: identity` and the `identity`-only content-encoding allowlist, strict UTF-8
  without NUL, the 64 KiB receive chunk and the default HTTPS port 443 (protocol-bound);
- the success-body credential scan and the fixed refusal texts (safety-bound and protocol-bound);
- `h11==0.16.0` becomes a direct pin, equal to the version already locked and installed through
  `httpcore` (artifact-bound dependency pin; no install).

Example profiles need no new field.

## Completion report (Attempt 5)

**Current status:** REVIEWING. Attempt 5 author gates pass; fresh independent review and the PM's
canonical full suite after integration remain acceptance gates.

**Design (why ownership of the wire and the body).** Attempt 4 sanitised the response head
inside the boundary but let the body stream and the pool library below it run outside: the body
was parsed after `handle_request` returned, and `httpcore`/`httpcore2` decide to trace when each
operation starts. Attempt 5 makes the boundary own both:

- **P1-1, whole body inside the boundary.** `_boundary_transport` now reads every body inside
  `handle_request` through `_drain`, which never raises: a body, decoding, close or timeout
  failure is reduced by `_transport_refusal` to a fixed category (`ConnectTimeout`,
  `ReadTimeout`, `ConnectError`, `TransportError`) with module text only, raised after the
  handler has finished, so it has no `__cause__` or `__context__` and its `args` and `repr` are
  fixed. Head-stage errors of any type are reduced the same way. Error bodies keep the 64 KiB
  bound; a success body must fit its bound, be strict UTF-8 without NUL (so `json.loads` cannot
  decode UTF-16/32 that the scan did not see) and carry no spelling of the key, and is handed on
  as a `ByteStream` with its own `content-length`. Both clients send
  `Accept-Encoding: identity` and the head allowlist accepts only `identity`, so no decoder runs
  above the boundary. Chunked, truncated, oversized, stalled and invalid-encoding bodies are
  covered on both clients and both status classes.
- **P1-2, owned keyed transport.** A read-only check before a request cannot stop a library that
  checks its own logger later (Sol's race). Keyed requests (B3 mode, a CA bundle and a key) now
  run over `_owned_https_transport`: HTTP/1.1 over `socket` and `ssl` with the pure `h11`
  0.16.0 parser (no `logging` import in the installed package), one verified connection per
  request, no proxy or pool, every socket, TLS and parser failure reduced to a fixed exception
  outside its handler (`SSLCertVerificationError` keeps a fixed `CERTIFICATE_VERIFY_FAILED`
  text). No pool library sees a keyed request, so no logging configuration at any moment of the
  run can record a keyed head or body. Keyless normal-mode clients keep `httpx`/`httpx2`.
- **Rejected alternatives.** A check at every request boundary has the same race. Logger levels,
  filters or record factories are the rejected Attempt 3 process-wide state. A child process per
  keyed operation adds process lifecycle and IPC for no stronger guarantee than a non-logging
  wire. The `httpcore` `trace` extension adds a callback and cannot suppress the DEBUG trace.
- **DEBUG refusal kept** (PM provisional decision, pending user review): the start-of-run and
  per-request refusal stays as conservative operator policy; its message now says so, and
  confidentiality no longer depends on it.

**Intermittent focused failure (investigation 3).** The Sol A4 full focused run reported
`test_tls_runner_publishes_fresh_report_consumed_by_another_run` failing with "test
qualification service key or TLS material is unavailable", which is the consumer's
`SecretLoadError`. In that consumer path the only nondeterministic step is the Windows ACL helper
(`SecretLoader._read_windows_security`), which starts PowerShell with a 5 s timeout and fails
closed. Measured on a test-owned dummy file while a mutant pytest ran: 6 samples, min 0.40 s,
median 0.41 s, max 0.42 s (`.tmp/a5-acl-latency-under-mutant-load.log`). The test passed in the
Attempt 5 focused run in file order with the other suites (889 passed). The failure was not
reproduced, and no order-dependent shared state was found (each test uses its own `tmp_path`,
generated credentials and free port). Conclusion: most likely a CPU-starved PowerShell launch
exceeding the 5 s timeout during Sol's concurrent probe and mutant load, not an order dependency.
No test change was made. `secrets.py` is outside this task; the PM may consider a configurable
helper timeout or one bounded retry there.

**Behaviour changes to know:** keyed wrong-CA, connect, send and receive failures now carry fixed
texts; the SDK client asks for identity bodies; a compressed, non-UTF-8, NUL-bearing,
key-reflecting or oversized success body is refused; keyed requests open one TLS connection each
(no pooling). Hash formulas and the v6/v3 and v7/v4 schemas are untouched (25 definitions
identical); no evidence was rebound.

**Changed files (Attempt 5 delta over the Attempt 4 candidate):**
`src/image_correction/images_edit_qualification.py`, new `tests/unit/test_b3_wire_ownership.py`
(48 tests), `tests/unit/test_b3_response_boundary.py` (test seam for the owned transport,
reflected service-info case, gzip and deflate heads), `tests/unit/test_b3_tls_qualifier.py`
(fixed wrong-CA texts), `requirements.txt` (`h11==0.16.0`), `docs/deployment.md` section 10,
`docs/editors.md`, N049, the note index, `implementation-notes.md`, `tasks/LESSONS_LEARNED.md` and
this file.

**Commands and results:** every Python invocation used `. .tmp/a5-env.ps1` (canonical
interpreter, explicit worktree source with the import origin asserted, no user site or bytecode,
project-local TMP/TEMP/TMPDIR, mypy and Ruff caches, offline flags). Test levels are unit and
mock_contract with real test-owned loopback TLS listeners and backend doubles only.

| Command / check | Actual result | Evidence |
|---|---|---|
| Twelve focused suites plus `test_b3_wire_ownership.py` and `test_requirement_pins.py`, once after the last edit | 889 passed, 1 skipped; 733.51 s | `.tmp/a5-focused.log` |
| `ruff check src tests`; `ruff format --check src tests` | passed; 362 files formatted | `.tmp/a5-ruff-check.log`, `.tmp/a5-ruff-format.log`, rerun at the end |
| `mypy --platform win32 src` | passed; 150 source files | `.tmp/a5-mypy.log` |
| `.tmp/review/opus/formula_compare.py` and the raw comparator | 25/25 definitions IDENTICAL (both) | `.tmp/a5-formulas.log`, `.tmp/a5-raw-formulas.log` |
| `.tmp/a5_mutants.py` (13 targeted copied-source mutants) | 13 killed; every control passed | `.tmp/a5-mutants.log`, `.tmp/a5-evidence/a5-mutants-results.json` |
| `.tmp/a5_a4_replay.py` (A4 author mutants, run before decision 110) | 22 replayed, 22 killed, every control passed; stopped at decision 110, 9 `not_run` | `.tmp/a5-a4-replay.log`, `.tmp/a5-evidence/a5-a4-replay-mutants-results.json` |
| `.tmp/review/test_a4_sol61_probes.py` (run before decision 111) | 6 defect probes fail with "expected observed ... defect" (defects absent), 2 controls pass | `.tmp/a5-sol-a4-probes.log` |
| ACL helper latency on a dummy file | 6 samples, 0.40-0.42 s | `.tmp/a5-acl-latency-under-mutant-load.log` |

The skip is the existing Windows directory-symlink privilege case. During development only the
files that cover the change were run. Two development failures were author errors, both fixed:
`httpx.Response(content=...)` pre-reads its body and broke `iter_raw` (the boundary now returns a
`ByteStream`), and two existing tests targeted the replaced transport seam or expected a reflected
service-info document to reach the projection (it is now refused at the boundary). A helper
script that loaded `.tmp/a4_mutants.py` to check patterns started that runner on import; it was
stopped at once, its output tree was deleted, and the replay was rewritten to parse the list with
`ast` instead.

### Mutant and probe table (Attempt 5)

| Mutation / probe | Outcome / killing regression (`test_b3_wire_ownership.py` unless stated) |
|---|---|
| W1 body error re-raised instead of reduced | killed; `test_a_key_quoting_body_error_never_reaches_the_runner_failure_chain` |
| W2 owned parser error keeps the parser's text | killed; `test_the_owned_transport_reduces_head_and_body_errors_itself` |
| W3 owned stream raises inside its handler | killed; same owned-transport test (no cause or context) |
| W4 success body not checked | killed (10 tests); hostile reflected, UTF-16, NUL and invalid UTF-8 bodies; oversized test |
| W5 success-body credential scan dropped | killed; hostile `reflected_json` cases |
| W6 gzip and deflate accepted in the head | killed; `test_malformed_forwarded_headers_are_a_fixed_transport_refusal` (`test_b3_response_boundary.py`) |
| W7 SDK does not ask for identity | killed; raw listener requires `accept-encoding: identity` on the SDK route |
| W8 error-status body failure ignored | killed; illegal and truncated chunk on 503 |
| L1 keyed SDK over the pool library | killed; preflight race (SDK) and whole-operation DEBUG tests |
| L2 keyed service-info over the pool library | killed; preflight race (service-info) and whole-operation DEBUG tests |
| L3 owned transport does not verify | killed; `test_tls_probe_uses_verified_ca_and_bearer_for_sdk_and_service_info` (`test_b3_tls_qualifier.py`) |
| L4 runner start refusal dropped | killed; runner start refusal test (`test_b3_response_boundary.py`) |
| L5 verifying-context invariant dropped | killed; `test_the_owned_transport_refuses_plaintext_and_an_unverifying_context` |
| A4 author mutants B1-B12 (B6, B10a, B10b refreshed for the new head handler and transports) and J1-J9 | 22 replayed, 22 killed (run before decision 110) |
| A4 author mutants M1-M4, C1, C2, N3, N4, P1 | `not_run` (decision 110: Attempt 5 does not change their target code) |
| Sol A4 `test_real_tls_malformed_chunk_exposes_reflected_key` [200/503 x service-info/sdk] | 4 fail with "expected observed deferred-stream confidentiality defect": defect absent. Tracked: `test_a_hostile_body_never_puts_the_key_into_an_exception` (9 hostile answers x 2 routes x 2 statuses) |
| Sol A4 `test_operator_enables_debug_after_preflight_exposes_raw_head` [sdk-httpcore2, service-info-httpcore] | 2 fail with "expected observed tracing time-of-check defect": defect absent. Tracked: `test_debug_enabled_after_the_preflight_check_records_nothing_of_a_keyed_request` and `test_pool_debug_for_the_whole_keyed_operation_records_nothing` (with a positive control that the sink captures a pool library's raw head) |
| Sol A4 controls (2) | pass |
| Older reviewer probe suites (Sol A1-A3, Opus A1-A2) | `not_run` (decision 111: superseded by tracked tests) |

### Configuration audit (Attempt 5, new and changed rows)

No operator field, profile field or material default is added or changed. Test names are in
`tests/unit/test_b3_wire_ownership.py` unless stated. Attempt 4 rows not listed stay valid; the
`_read_bounded` helper of the Attempt 4 error-body row is replaced by `_drain` with the same bound.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| SDK success-body bound | binding `max_response_bytes` (existing) | `_drain` reads at most bound + 1; larger is a fixed refusal | existing profiles | `test_an_oversized_success_body_is_a_fixed_refusal` (bound overridden to 256) | configurable |
| Service-info body bound | `MAX_SERVICE_INFO_BYTES` (existing 4 MiB) | same | none | same test (constant overridden to 256) | protocol-bound |
| Error-body bound 64 KiB | `_MAX_ERROR_BODY_BYTES` (unchanged) | `_drain` | deployment 10 | error-status hostile cases; existing oversized error-body test | protocol-bound (parser limit) |
| `Accept-Encoding: identity` on both clients; `identity`-only content-encoding | `_ACCEPT_ENCODING`, `_CONTENT_ENCODINGS` | head grammar; anything else is a fixed refusal | deployment 10 | hostile `gzip` answer; gzip and deflate head cases (`test_b3_response_boundary.py`) | protocol-bound |
| Strict UTF-8 without NUL success body | `_success_body_problem` | decode strict; NUL refused | deployment 10 | hostile `invalid_utf8`, `utf16`, `nul` answers | protocol-bound |
| Success-body credential scan | `_success_body_problem` with `_credential_forms` | any key spelling refuses | deployment 10 | hostile `reflected_json`; reflected service-info case (`test_b3_response_boundary.py`) | safety-bound |
| Fixed refusal texts (`_OVERSIZED_RESPONSE`, `_REFLECTED_RESPONSE`, `_RESPONSE_TIMEOUT`, `_RECEIVE_FAILED`, `_CONNECT_TIMEOUT`, `_CONNECT_FAILED`, `_TLS_VERIFICATION_FAILED`, `_SEND_FAILED`, `_PLAINTEXT_REFUSED`, reworded `_TRACING_REFUSED`) | module constants | never derived from endpoint data; raised outside handlers | deployment 10 | hostile-body, stalled, owned-transport and wrong-CA tests assert exact text and no cause or context | protocol-bound |
| Fixed-text pass-through set | `_FIXED_TRANSPORT_MESSAGES` | only these texts survive `_transport_refusal` | none | owned-transport reduction test; W2/W3 mutants | safety-bound |
| Owned transport for keyed requests only | `fetch_service_info`, `_openai_client` | keyed (CA bundle and key) selects the owned transport; keyless keeps the pool | deployment 10 | race and whole-operation tests; L1/L2 mutants | safety-bound |
| Owned transport timeouts | request timeout extension from `request_timeout_seconds` (existing) | connect, write and read timeouts reduced to fixed timeouts | existing profiles | `test_a_stalled_body_is_a_fixed_timeout` (`request_timeout_seconds=1.0`) | configurable |
| Owned transport CA trust | `client_verify(tls_ca_bundle_file)` (existing) | `CERT_REQUIRED` and hostname check required, else refusal | existing profiles | wrong-CA test (`test_b3_tls_qualifier.py`); L3 and L5 mutants | configurable (CA file); safety-bound (invariant) |
| Plaintext keyed request refused | `_PLAINTEXT_REFUSED` | scheme must be `https` | deployment 10 | `test_the_owned_transport_refuses_plaintext_and_an_unverifying_context` | safety-bound |
| Default HTTPS port 443 when the URL has none | owned transport | URL port else 443 | none | not separately tested (every test URL carries its port) | protocol-bound |
| Receive chunk 64 KiB | `_RECEIVE_CHUNK_BYTES` | bounded `recv` | none | exercised by every owned-transport test | protocol-bound |
| `h11` parser head limit | `h11` default (`max_incomplete_event_size`) | parser refuses oversized heads; reduced to a fixed refusal | none | not separately tested; parser errors take the same reduction path as the `malformed_head` hostile answer | protocol-bound (parser limit) |
| DEBUG tracing refusal kept | `_transport_tracing_enabled`, runner start | read-only check; operator policy | deployment 10 | existing tracing refusal tests; L4 mutant | safety-bound (policy, pending user review) |
| `h11==0.16.0` direct pin | `requirements.txt` | equal to `requirements.lock` (inspected); duplicate pins agree | none | `test_requirement_pins.py` | artifact-bound |

Literal classification is exhaustive for the changed runtime paths: encodings, messages, bounds,
chunk size, port and parser limit are protocol-bound; the credential scan, fixed-text set,
keyed-only selection, verifying-context invariant, plaintext refusal and DEBUG policy are
safety-bound; the body bound for the SDK, timeouts and CA trust stay configurable through the
existing settings; the `h11` pin is artifact-bound. Test keys, ports, TLS material, raw listener
answers and the overridden bounds are test-only. No unclassified or defect literal remains.

### Exact validation commands (Attempt 5)

```powershell
. .tmp/a5-env.ps1
& $py -m pytest -p no:cacheprovider --basetemp=.tmp/a5-bt-focused tests/unit/test_b3_tls_qualifier.py tests/unit/test_b3_response_boundary.py tests/unit/test_b3_wire_ownership.py tests/unit/test_requirement_pins.py tests/unit/test_loopback_test_security.py tests/unit/test_loopback_composition_security.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_images_edit_capacity_one_qualification.py tests/unit/test_images_edit_qualification.py tests/unit/test_external_openai_services.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_loopback_security_mutations.py tests/unit/test_correction_production.py tests/unit/test_openai_images_production_and_geometry.py -q -rfE --durations=5
& $py -m ruff check src tests
& $py -m ruff format --check src tests
& $py -m mypy --platform win32 src
& $py .tmp/review/opus/formula_compare.py
& $py .tmp/a5_mutants.py
& $py .tmp/a5_a4_replay.py            # stopped at decision 110 after 22 mutants
& $py -m pytest -p no:cacheprovider -o "pythonpath=src tests tests/unit" .tmp/review/test_a4_sol61_probes.py
```

All test-owned TLS listeners were joined and stopped; copied-source children returned; no Python
process of this task remained. No install, internet, GPU, model or provider call, real
credential access, commit, push, stash or merge occurred.

**not_run:** A4 author mutants M1-M4, C1, C2, N3, N4, P1 (decision 110: target code unchanged);
older reviewer probe suites Sol A1-A3 and Opus A1-A2 (decision 111: superseded by tracked tests);
full suite; fresh independent Attempt 5 reviews; PM integration and Git delivery; Linux CI (the
owned transport uses only `socket`, `ssl` and `h11`, but no Linux run happened here); GPU, model,
provider, cloud and live P6; cross-host, image-quality and performance acceptance. The default
port 443 path and the `h11` head-size limit have no dedicated test (every loopback test URL
carries an explicit port; oversized heads share the tested parser-error reduction).
Implementation-bound served, FLUX HTTP, Qwen HTTP and dependent registry authorizations remain
stale; nothing was rebound.

## Handoff (Attempt 5)

- **Current status:** REVIEWING; author validation complete, awaiting fresh independent review
  (Sol 6.1 cross-family plus a fresh Opus 5.5 for this high-risk change) and the PM's canonical
  post-integration full suite.
- **What was already done:** both Sol A4 P1 findings closed by reading the whole body inside the
  boundary and running keyed requests over an owned non-logging `h11` transport; tracked
  regressions for every Sol A4 probe; 13 targeted mutants killed; focused suites, Ruff, mypy and
  25 identical formulas; intermittent-test investigation recorded; docs, N049, notes, lessons and
  audit updated; manifest refrozen (Attempt 4 manifest kept as
  `.tmp/review/candidate-manifest-a4.json`).
- **What the next agent must do:** verify the manifest; review the owned transport (h11 framing,
  TLS context, timeouts, close) and the body boundary; confirm the user's decision on keeping
  the DEBUG refusal; integrate only accepted work; run the canonical full suite and Linux CI;
  regenerate stale qualification and registry evidence under separately authorized scope.
- **What must not be repeated:** policing library logging through record factories, levels or
  filters; read-only logging checks presented as a confidentiality guarantee; passing a response
  stream through the boundary unread; replaying unchanged-target author mutants or old probe
  suites; full-suite retries in this worktree; real credential inspection; evidence rebinding;
  capacity-one policy widening; counting CPU doubles as GPU or quality acceptance.

## Attempt 6 assignment (AGENT_TASK_TEMPLATE)

- **Task name:** R2-B3 TLS qualifier, tier 3 Attempt 6 (Attempt 2 of 4 at tier 3).
- **Responsible role:** Developer (security-sensitive transport and socket lifecycle).
- **Host, model, agent definition:** Claude Code, Opus 5.5 (`claude-opus-5-5`),
  `.claude/agents/opus-implementer-high.md`, effort high. Difficulty hard, high risk (credential
  reflection and socket lifecycle). Preloaded skills: `config-audit`, `gpu-live-run` (not used:
  no live run), `handoff-report`.
- **Objective:** fix the PM-triaged list from the two Attempt 5 reviews
  (`.tmp/review/B3_TLS_A5_REVIEW_SOL61.md`, `.tmp/review/B3_TLS_A5_REVIEW_OPUS.md`) in one
  attempt: F1 (P1) JSON-escaped reflection, F2 (P2) no total deadline and unbounded 1xx, F3 (P2)
  cancellation leaves the owned socket open, O1 (P3) 2xx charset, O2 (P3) no close assertion,
  O3 (P3) audit rows; apply Opus notes 1, 2 and 7 (real JSON decode, no `Connection: close`, an
  IPv6 keyed regression).
- **Current status at start:** IMPLEMENTING; Attempt 5 frozen in
  `.tmp/review/candidate-manifest.json`.
- **Scope:** `src/image_correction/images_edit_qualification.py` (body boundary, owned keyed
  transport, `_call_edit` decode errors), tracked B3 tests, this task file. Repository docs only
  if this attempt is likely the accepted one.
- **Constraints:** worktree only; generated dummy credentials; test-owned loopback listeners
  stopped before handoff; no real secret access, install, network, GPU, model or provider call;
  no full suite; at most two pytest processes; targeted mutants only (decision 110); no replay of
  old probe suites or mutant runners (decision 111); docs once at acceptance (decision 113).

### Configuration impact (Attempt 6, before runtime edits)

No operator field, profile field or material source default is added or changed. Every changed
behaviour derives from existing validated configuration or is a protocol or safety invariant:

- **Total deadline of one keyed exchange (F2), per route.** `_owned_https_transport` takes an
  explicit `total_timeout_seconds` (required keyword, finite and positive, else a refusal). The
  monotonic deadline starts when the transport receives the request and bounds connect (every
  resolved address), the TLS handshake, every write, the head reads, every interim response and
  every body read; each blocking call uses the lesser of the remaining deadline and its phase
  timeout from the request's timeout extension.
  - Keyed SDK route (`_openai_client`): the binding's `request_timeout_seconds`
    (`OpenAIImagesEditorSettings`, validated finite in (0, 3600]); the same value is already
    the client's per-phase timeout and the per-call `timeout` of `_call_edit`.
  - Keyed service-info route (`fetch_service_info`): its `timeout_seconds` argument, which the
    runner passes as `plan.teardown_timeout_seconds` (derived from the listener's
    `service.graceful_shutdown_seconds + worker_shutdown_seconds + worker_kill_seconds`), the
    same value already used as that read's per-phase timeout.
  - Profiles: existing values in `configs/dev.yaml`, `configs/linux-h200.yaml` and the service
    examples; no new field.
- **Interim (1xx) responses before the final head:** at most `_MAX_INFORMATIONAL_RESPONSES`
  (8), protocol/safety-bound; more is a fixed malformed-response refusal.
- **2xx `Content-Type` charset (O1):** none or `utf-8` only (protocol-bound grammar); any other
  charset is a fixed malformed-response refusal, so no client decodes text other than the
  UTF-8 text the boundary scanned.
- **Keyed success body (F1):** must be one JSON document; every decoded object key and string
  value is scanned for every credential spelling (safety-bound). A body that is not JSON is a
  fixed malformed-response refusal. Keyless bodies keep the Attempt 5 checks.
- **Lifecycle (F3):** one verified connection per request, never pooled, closed with its response
  stream, and closed on every exit including `BaseException` (safety-bound invariant).
- **Downstream decode failures (F1):** `_call_edit` raises its fixed errors outside the handler
  (no cause, no context).

## Completion report (Attempt 6)

**Current status:** REVIEWING. Attempt 6 author gates pass; a delta-only re-review of the fix
list (Sol 6.1 cross-family plus a fresh Opus 5.5 for this high-risk change) and the PM's
canonical full suite after integration remain acceptance gates.

**What changed and why (all in `src/image_correction/images_edit_qualification.py`).**

- **F1 (P1), JSON-escaped reflection.** `_success_body_problem` now parses a keyed success body
  with the same stdlib `json` decoder the clients use (`object_pairs_hook=list`, so every key,
  duplicates included, is visited) and scans every decoded object key and string value with
  `_carries_credential` (`_json_strings`, an iterative walk). `\uXXXX`, `\/`, escaped object
  keys, escaped base64 forms and shadowed duplicates are refused with `_REFLECTED_RESPONSE`;
  a keyed body that is not one JSON document (including a BOM or nesting deep enough to raise
  `RecursionError`) is `_MALFORMED_RESPONSE`. Keyless bodies keep the Attempt 5 checks.
  `_call_edit` now raises its fixed "not base64" and "not an image" errors after the handler
  has finished, so neither carries a cause or context (`raise ... from None` would still keep
  `__context__`).
- **O1 (P3), charset.** The forwarded `Content-Type` grammar accepts no charset or
  `charset=utf-8` (case-insensitive) only; `utf-7`, `unicode_escape`, `utf-16`, `latin-1`,
  `utf8` and a quoted value are fixed malformed-response refusals.
- **F2 (P2), total deadline.** `_owned_https_transport` takes a required
  `total_timeout_seconds` (finite and positive, else a refusal). One monotonic deadline starts
  when the request reaches the transport and bounds every resolved connect attempt
  (`_open_connection` replaces `socket.create_connection`, which gives each address the full
  timeout), the TLS handshake, every write (`send` owns the partial-write loop because
  `SSLSocket.sendall` restarts the timeout per write), the head, every interim response and
  every body read, including events h11 already holds in its buffer. Each blocking call waits
  `min(remaining, phase timeout)`. Per route: the keyed SDK uses the binding's
  `request_timeout_seconds`, the keyed service-info read uses its `timeout_seconds` argument
  (the runner's `teardown_timeout_seconds`). At most `_MAX_INFORMATIONAL_RESPONSES = 8`
  interim responses are accepted. Name resolution is not bounded (an IP literal needs none).
- **F3 (P2) and O2 (P3), lifecycle.** The owned transport closes its socket in `finally` until
  the response stream owns it; the stream closes it in `finally` (end of body, error,
  abandoned iteration, cancellation); `_drain` closes any stream in `finally`; the boundary
  closes the inner stream if the head reduction is interrupted. Cancellation still propagates.
- **Opus notes.** Note 1 applied (a real JSON decode, keys included). Note 2 respected: no
  `Connection: close` was added. Note 7: a tracked keyed request over a real `[::1]` TLS
  listener with an IPv6 SAN, plus a `127.0.0.1`-only leaf control. The optional fail-fast on
  permanent readiness refusals was not done (each fetch is now bounded by its deadline, so the
  readiness loop overshoots by at most one teardown budget).
- **Also fixed:** an Attempt 4/5 line in `_transport_refusal` was 103 characters, which fails
  CI `flake8` (`E501`); it is split.

**Tests.** New `tests/unit/test_b3_wire_lifecycle.py` (80 tests) converts the reviewer defect
probes into tracked regressions: escaped reflection on both routes and six spellings, escaped
solidus, keyed-body JSON requirement, `_call_edit` decode errors without cause or context,
charset grammar and a real UTF-7 wire case, slow body and interim drips on both routes with
controls, a silent TLS handshake, per-address connect budget, deadline validation, a slow
upload reader, a late buffered response, the interim bound, Host/SNI/default port 443 and
phase timeouts, header injection, cancellation at handshake/send/head/body, `_drain` and
boundary cancellation, an abandoned body iteration, real-TLS close on success, oversize, head
error, body error, truncation and timeout for both routes, and IPv6. Existing tests were only
adapted to the new required keyword (`test_b3_wire_ownership.py`,
`test_b3_response_boundary.py`).

**Changed files (Attempt 6 delta over the Attempt 5 candidate):**
`src/image_correction/images_edit_qualification.py`; new `tests/unit/test_b3_wire_lifecycle.py`;
`tests/unit/test_b3_wire_ownership.py` and `tests/unit/test_b3_response_boundary.py` (new required
keyword; a keyed non-JSON service-info body now expects the boundary's fixed
`_MALFORMED_RESPONSE` instead of the projection's refusal); `docs/deployment.md` section 10 (one
paragraph on the four new rules); this task file. N049, the note index, `implementation-notes.md`,
`tasks/LESSONS_LEARNED.md`, STATUS and PROJECT_CONTEXT are left for the PM at acceptance
(decision 113).

### Commands and results (Attempt 6)

Every command used `. .tmp/a6/env.ps1` (canonical interpreter read-only, `PYTHONPATH` = worktree
`src` with the import origin asserted, no user site or bytecode, TMP/TEMP/TMPDIR and tool caches
under `.tmp/a6/`, offline flags). Test levels: unit and mock_contract, with real test-owned
loopback TLS listeners and socket doubles only.

| Command / check | Actual result | Evidence |
|---|---|---|
| `pytest tests/unit/test_b3_wire_lifecycle.py test_b3_wire_ownership.py test_b3_response_boundary.py test_b3_tls_qualifier.py` (once, after the last runtime edit) | 371 passed, 1 failed in 563 s; the failure was an expected behaviour change (keyed non-JSON service-info now refused at the boundary), test updated | `.tmp/a6/a6-focused.log` |
| `pytest tests/unit/test_b3_response_boundary.py -k not_json_or_too_large` (the updated test only) | 2 passed | console |
| `.tmp/a6/a6_mutants.py` (10 targeted copied-source mutants, one pytest process at a time) | 10 killed; every control passed | `.tmp/a6/a6-mutants.log`, `.tmp/a6/evidence/a6-mutants-results.json` |
| `ruff check src tests scripts`; `ruff format --check src tests scripts` | passed; 368 files formatted | `.tmp/a6/a6-ruff-check.log`, `.tmp/a6/a6-ruff-format.log` |
| `flake8 src tests` | passed (exit 0) | `.tmp/a6/a6-flake8.log` |
| `mypy --platform win32 src` | no issues in 150 source files | `.tmp/a6/a6-mypy.log` |

### Mutant and probe table (Attempt 6)

| Mutation / probe | Outcome / killing regression (`test_b3_wire_lifecycle.py`) |
|---|---|
| F1a decoded keys and strings not scanned | killed (13); escaped reflection x 2 routes, escaped solidus |
| F1b `_call_edit` raises inside its handler | killed (2); decode errors carry no cause or context |
| O1 any charset accepted | killed (5); charset grammar cases (the wire UTF-7 case is also caught by the F1 JSON rule) |
| F2a buffered event not checked against the deadline | killed; late buffered response |
| F2b read waits its phase only | killed; late buffered response (read wait above the remaining deadline) |
| F2c interim responses unbounded | killed (2); 9 and 64 interim responses |
| F2d connect and handshake wait their phase only | killed; silent TLS handshake |
| F3a connection not closed before the stream owns it | killed (6); cancellation, real-TLS head-error close, header injection |
| F3b stream closes only on its own paths | killed; abandoned body iteration |
| F3c `_drain` close not in `finally` | killed; `_drain` cancellation |
| Sol A5 probes (`.tmp/review/test_a5_sol61_probes.py`) | `not_run` (superseded): F1, F2, F3, Host/SNI/port and header-injection probes are tracked tests above; trailing-response, large-head and scan-control probes are review observations, not defects |
| Opus A5 probes (`.tmp/review/test_a5_opus_probes.py`, `test_a5_opus_nagle_probe.py`) | `not_run` (superseded): charset and IPv6 are tracked; early-401 parity and Nagle are observations |
| A4/A5 author mutant runners, older probe suites | `not_run` (decisions 110 and 111) |

### Configuration audit (Attempt 6, new and changed rows)

No operator field, profile field or material source default is added or changed. Tests are in
`tests/unit/test_b3_wire_lifecycle.py` unless stated. This table corrects the Attempt 5 row
"Owned transport timeouts" (O3) and adds the lifecycle row; Attempt 5 rows not listed stay valid.

| Operational value or behavior | Configuration path / source | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Keyed SDK total deadline | binding `request_timeout_seconds` (`OpenAIImagesEditorSettings`, existing) passed as `total_timeout_seconds` by `_openai_client`; also the client's per-phase timeout and `_call_edit`'s per-call timeout | finite in (0, 3600] (settings); transport re-checks finite and positive | `configs/dev.yaml`, service examples (existing values) | `test_a_slow_drip_cannot_outlive_the_total_deadline[sdk-*]` (0.8 s), `test_progress_inside_the_total_deadline_is_accepted[sdk-*]` (10 s) | configurable |
| Keyed service-info total deadline | `fetch_service_info(timeout_seconds)`; the runner passes `plan.teardown_timeout_seconds` = listener `service.graceful_shutdown_seconds + worker_shutdown_seconds + worker_kill_seconds` (existing); also that read's per-phase timeout | as above; listener fields validated by `LocalEditorSettings` | same | `test_a_slow_drip_cannot_outlive_the_total_deadline[service-info-*]` (0.8 s) and its control (10 s) | configurable (derived) |
| Per-phase waits under the deadline | request `timeout` extension (connect, write, read) from the same fields | each blocking call waits `min(remaining, phase)` | none | `test_host_sni_default_port_and_phase_timeouts_on_the_wire` (0.3/0.4/0.5 with 60 s deadline), `test_a_slow_reader_cannot_stretch_the_upload_past_the_deadline`, `test_the_deadline_also_bounds_an_event_already_buffered`, `test_a_silent_tls_handshake_ends_at_the_total_deadline`, `test_every_connect_attempt_takes_the_remaining_budget` | configurable |
| Deadline value validation | `_owned_https_transport(total_timeout_seconds=...)` | bool, non-number, NaN, infinity, zero and negative refused | none | `test_the_total_deadline_must_be_finite_and_positive` (7 values) | safety-bound |
| Interim (1xx) response bound | `_MAX_INFORMATIONAL_RESPONSES = 8` | more is `_MALFORMED_RESPONSE` | none | `test_interim_responses_are_bounded` (8 accepted; 9, 64 refused) | safety-bound (protocol limit) |
| 2xx `Content-Type` charset | `_CONTENT_TYPE_PATTERN` | none or `utf-8` only | none | `test_a_success_content_type_may_name_only_utf8` (9 values), `test_a_utf7_success_body_cannot_rebuild_the_key_above_the_boundary` | protocol-bound |
| Keyed success body is one JSON document; decoded keys and strings scanned | `_success_body_problem`, `_json_strings` | not JSON is `_MALFORMED_RESPONSE`; any spelling in a decoded string is `_REFLECTED_RESPONSE` | none | `test_a_json_escaped_reflection_is_refused_before_any_client_parses_it` (6 spellings x 2 routes), `test_the_decoded_scan_catches_an_escaped_solidus_the_raw_scan_cannot`, `test_a_keyed_success_body_must_be_one_json_document` | safety-bound |
| Fixed `_call_edit` decode errors | module texts | raised outside the handler: no cause, no context | none | `test_call_edit_decode_errors_carry_no_cause_or_context` (3 inputs) | protocol-bound |
| Lifecycle: one verified connection per request, never pooled, closed with its stream and on every exit including cancellation | owned transport, `OwnedResponseStream`, `_drain`, boundary | `finally` ownership hand-off | none | `test_every_owned_tls_connection_is_closed` (5 cases x 2 routes), `test_a_timed_out_owned_tls_connection_is_closed`, `test_cancellation_closes_the_owned_connection_and_still_propagates` (4 stages), `test_drain_closes_any_stream_on_cancellation`, `test_the_boundary_closes_the_inner_stream_when_the_head_reduction_is_cancelled`, `test_an_abandoned_body_iteration_closes_the_owned_connection` | safety-bound |
| Default HTTPS port 443 | owned transport | URL port, else 443 | none | `test_host_sni_default_port_and_phase_timeouts_on_the_wire` (IPv4, `[::1]`, name) | protocol-bound |
| IPv6 keyed request | binding URL host | `[::1]` URL, `::1` connect and SNI, `Host: [::1]:port` | none | `test_a_keyed_request_runs_over_ipv6_loopback` (`::1` SAN accepted, `127.0.0.1`-only SAN refused) | configurable (existing URL) |

Retained literals in the changed runtime path: `_MAX_INFORMATIONAL_RESPONSES` (safety-bound),
the charset grammar `utf-8` (protocol-bound), port 443 (protocol-bound, unchanged), the internal
`TimeoutError`/`ConnectionError` texts of `_open_connection` (never surfaced: reduced to the
fixed module texts), the deadline validation message (protocol-bound). Test-only: dummy keys,
listener answers, deadlines 0.3-10 s, drip counts and intervals, generated TLS material. No
unclassified or defect literal remains.

**not_run:** the full suite and the other focused suites (`test_images_edit_qualification.py`,
`test_images_edit_capacity_one_qualification.py` and the loopback-security suites; the keyless
paths there share the changed charset rule, `_drain` and `_call_edit` code, so the PM's
canonical integration suite must cover them); a second focused rerun after the one test update
(only that test was rerun); old probe suites and A4/A5 mutant runners (decisions 110 and 111);
Linux execution and CI (the owned transport uses only `socket`, `ssl` and `h11`); GPU, model,
provider and cloud calls; cross-host, quality and performance acceptance. The optional
fail-fast for permanent readiness refusals was not implemented. DNS resolution inside a keyed
connect is not bounded by the deadline (documented in `_open_connection`). Served, FLUX HTTP,
Qwen HTTP and dependent registry evidence remain stale; nothing was rebound.

## Handoff (Attempt 6)

- **Current status:** REVIEWING; author validation complete; delta-only re-review pending.
- **What was already done:** every PM-triaged item fixed in one attempt (F1, F2, F3, O1, O2,
  O3; Opus notes 1, 2, 7); 80 tracked regressions in `tests/unit/test_b3_wire_lifecycle.py`
  replace the A5 reviewer defect probes; 10 targeted mutants killed; focused files, Ruff,
  flake8 and mypy run once; one CI `flake8` E501 in the A4/A5 code fixed; deployment doc
  paragraph added; manifest frozen as `.tmp/review/candidate-manifest-a6.json`.
- **What the next agent must do:** verify the manifest; re-review only the delta (each listed
  finding fixed, no regression in the changed lines); at acceptance update N049, the note
  index, `implementation-notes.md`, LESSONS_LEARNED, STATUS and PROJECT_CONTEXT; run the
  canonical full suite (keyless qualifier suites included) and Linux CI after integration.
- **What must not be repeated:** rerunning the Sol/Opus A5 probe files (superseded), the A4/A5
  mutant runners or the whole focused set; adding `Connection: close`; `raise ... from None`
  inside a handler as a context fix; per-phase socket timeouts presented as a total bound;
  real credential inspection; evidence rebinding.

## Completion report (Attempt 1 historical)

- **Work completed:** runtime changes are confined to `images_edit_qualification.py` and
  `images_edit_served_evidence.py`. The configuration identity helper and production clients are
  unchanged. Added `tests/unit/test_b3_tls_qualifier.py`; extended the existing qualifier CPU
  fixture to model actual keyed TLS, configured capacity and host-local lease metadata; revised
  old B3 assertions that required blanket qualifier refusal or absolute-root served identities.
  Deployment section 10, editor guidance, N049/index, two service examples, implementation notes,
  plan/status/context and lessons record the change and its boundaries.
- **Design and reasons:** test-only served schemas are
  `images_edit_served_qualification_v7_loopback_tls_v1` and
  `images_edit_capacity_one_qualification_v4_loopback_tls_v1`. Their security envelope is
  `images_edit_loopback_security_v1`. Each independent producer/consumer record has exactly
  `mode`, `service_id`, `base_url`, `ca_certificates_sha256`, `service_key_sha256`.
  The producer loads its inbound token and validates its TLS files; the qualifier consumer loads
  its configured outbound token/CA. The eventual consumer checks both records against its own
  outbound token/trust and the selected editor target. The consumer record describes that target
  trust/key context, not the correction service's unrelated inbound credential or run ID.
  DER CA fingerprints form a sorted unique set; PEM formatting/order is irrelevant, while any
  added/removed trust anchor changes identity. The loaded token is SHA-256 fingerprinted only.
  No credential root or TLS private-key fingerprint enters the identity. All role fields, schema,
  credential provenance, endpoint and other settings are fail-closed. Only security filenames are
  omitted from B3 settings equality. The raw service-info and Bearer Images Edit schemes match
  the existing real app; redirects/environment proxies remain disabled. No new qualifier argument
  or material default was necessary. Plan security is rechecked before execution/publication.
- **Historical normal compatibility:** v6/v3 schemas, hash formulas/scopes and ordinary anonymous
  behavior stay intact. The byte-preservation regression validates an unchanged normal report
  with current recorded source/runtime/settings and verifies its original byte digest. A historical
  report with obsolete implementation bytes remains correctly stale; accepting it under changed
  source would weaken the pre-existing source binding. No report was rewritten or rebound.
- **Result and evidence:** final commands/counts are recorded below. Author state is **BLOCKED**
  on the required full-suite gate, not READY or release-qualified.
  CPU unit/mock_contract tests use generated dummy credentials under worktree `.tmp`; the actual
  HTTPS app, authentication, SDK transport and report publication are exercised with recording
  backend, process and GPU-probe doubles. They are not live model/GPU evidence. Five copied-source
  mutants remove each identity-field comparison; unchanged controls pass and both role probes fail
  for each mutant (ten role failures). Child import origins are asserted and requirement pins are
  copied with source. One full CPU suite is required before freeze.
- **Problems resolved:** the early anonymous fixture omitted actual keyed authentication and
  profile-complete capacity/lease metadata; corrections were made in tests, preserving runtime
  gates. The broad focused run first had 9 failures, 543 passes and 1 skip: five new fixture/import
  issues and four superseded B3 expectations. The exact nine corrective tests passed. See lessons.
- **Remaining work / not_run:** independent same-family and stronger cross-family security QA,
  PM integration/Git delivery, canonical combined verification, Linux CI, GPU/model/provider/cloud
  live qualification, P6 B3 live smoke, cross-host deployment, image-quality and performance
  acceptance. P3-A2-3 is unchanged/out of scope. No install, internet, OS/security setting change,
  real credential access, commit/push/stash/merge occurred. No server/worker was left running by
  completed tests; the threaded TLS servers and owned-job doubles stop and join through teardown.

### Full-suite prerequisite blocker (Attempt 1)

The selected canonical interpreter and worktree source work for the qualifier tests.
Existing worker-launch tests additionally require `<worktree>/.venv`; that directory is absent.
The unchanged `editor_process.project_editor_python` at line 155 and `sam3_process.project_python`
at line 176 resolve an existing `.venv` inside the selected project root. `paths.py` enforces
resolved-root containment, so an external-environment junction is not an admissible workaround.
Creating another environment contradicts the shared read-only environment instruction; changing
these launcher/security contracts is outside this TLS qualifier brief.

Independent reproduction (user environment prefix, bounded CPU fixture only):
`& $py -m pytest -p no:cacheprovider --basetemp=.tmp/venv-prerequisite-probe tests/unit/test_editor_process.py::test_transient_process_reaps_each_generation_and_recovers -q`
returned **1 failed** in **0.73 s**, with `ProjectPathError: Required project path does not exist`
at `resolve_project_path(root, ".venv", require_exists=True)`. See `.tmp/venv-prerequisite.log`.
These worker modules, path resolver and editor-process test have no diff against `87b5ee5`.
No environment, junction, skip/deselection or runtime fallback was created to hide the failure.
The full run is intact: 5,276 passed, 64 failed, 14 setup errors, 45 skipped, three warnings.
All failure IDs and traces are retained in `.tmp/full-suite.log`. The other confirmed missing
prerequisite is `models/editors/qwen-image-2.1/official/processor` (`Test-Path` is false).
Its unchanged Qwen counter fixture fails with `QwenPromptError: the approved Qwen processor
is unavailable or changed`; existing Qwen mutation controls depend on that fixture.

| Full-suite failure/error group | Failed | Setup errors |
|---|---:|---:|
| `test_cli.py` (doctor) and `test_correction_review_operator.py` (CLI registration) | 2 | 0 |
| `test_editor_process.py` | 13 | 0 |
| `test_flux2_private_http.py` (Windows launcher) | 1 | 0 |
| `test_qwen21_acquisition.py` | 4 | 0 |
| `test_qwen21_capacity_one.py` (CLI selection) | 1 | 0 |
| `test_qwen_prompt_mutations.py` (existing Qwen controls/mutants) | 7 | 0 |
| `test_qwen_prompt_preflight.py` | 0 | 14 |
| `test_sam3_process.py` | 20 | 0 |
| `test_sam3_worker.py` | 10 | 0 |
| `test_windows_atomic_job_launch.py` | 6 | 0 |

The CLI environment guard (`cli.py:502`) and SAM worker (`sam3_worker.py:63`) likewise
require the root `.venv`. The process, CLI, Qwen processor and SAM worker modules identified
in the diagnostic have no diff against the base. No base-commit full suite was separately
run; this report does not claim baseline-wide equivalence or silently dismiss every failure.
No failure/error is in a changed test file; the TLS qualifier focused gate remains 267 passed.
The assignment cannot claim its mandatory full-suite gate passed. PM must resolve this
prerequisite/scope conflict before acceptance; the implementer does not expand scope silently.

### Stale-evidence inventory

| Existing evidence scope | Why stale | Required next action |
|---|---|---|
| Served Images Edit micro-batch report/capability evidence (`MICRO_BATCH_IMPLEMENTATION_FILES`) | Both changed modules are hash-bound | Re-run the selected keyed or anonymous qualifier after integrated source freeze |
| Served capacity-one report/capability evidence (`CAPACITY_ONE_IMPLEMENTATION_FILES`) | Includes the same shared runner/validator | Re-run its own capacity-one qualifier; never infer from micro-batch |
| FLUX private HTTP report (`flux2_private_http.py` implementation inventory) | Includes `images_edit_served_evidence.py` | Fresh exact route/runtime/reference qualification |
| Qwen HTTP report (`qwen21_qualification.py` HTTP implementation inventory) | Includes `images_edit_served_evidence.py` | Fresh runtime-specific Qwen HTTP qualification |
| Bindings, composed routes and reviewed execution authorizations dependent on those report/evidence digests | Their bound implementation/evidence chain is stale | Inventory and regenerate through the existing reviewed registry; never rebind old approval |
| The two example-profile file digests | Documentation comments changed bytes; parsed normal settings are unchanged | Treat file-digest references as changed provenance; do not alter historical records |

Other historical scopes are not blanket-invalidated without their own hash inventory. No live
artifact enumeration or real credential read was needed to establish the scopes above.

### Validation commands and actual results

All Python commands ran from the assigned worktree after the user's environment prefix:

```powershell
$wt=(Resolve-Path .).Path
$env:PYTHONPATH="$wt\src"
$env:PYTHONNOUSERSITE="1"
$env:PYTHONDONTWRITEBYTECODE="1"
New-Item -ItemType Directory -Force "$wt\.tmp\codex-tmp" | Out-Null
$env:TMP="$wt\.tmp\codex-tmp"
$env:TEMP=$env:TMP
$env:TMPDIR=$env:TMP
$env:HF_HUB_OFFLINE="1"
$env:TRANSFORMERS_OFFLINE="1"
$env:DIFFUSERS_OFFLINE="1"
$env:MYPY_CACHE_DIR="$wt\.tmp\mypy-cache"
$py="D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe"
```

The `image_correction.__file__` containment assertion was run before testing and again
before the full suite; it imports from this worktree's `src`, not canonical main.

| Command (after prefix) | Evidence class | Actual result / log |
|---|---|---|
| `& $py -m pytest -p no:cacheprovider tests/unit/test_b3_tls_qualifier.py tests/unit/test_images_edit_qualification.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_images_edit_capacity_one_qualification.py tests/unit/test_evidence_hash_scopes.py -q` | unit / mock_contract | **267 passed**, 378.45 s; `.tmp/focused-verified.log` |
| `& $py -m pytest -p no:cacheprovider tests/unit/test_b3_tls_qualifier.py tests/unit/test_loopback_test_security.py tests/unit/test_loopback_composition_security.py -k "normal_schema_and_report or refuses_invalid_security or still_requires_an_images_edit_route or refuses_missing_test_identity or legacy_served_identity or requires_a_validated_plan" -q` | unit / mock_contract | **9 passed**, 280 deselected, 5.34 s; `.tmp/focused-corrections.log` |
| Earlier broad focused selection: the final focused command plus `test_loopback_test_security.py`, `test_loopback_composition_security.py`, `test_loopback_security_mutations.py`, `test_wp12_outbound_tls.py` | unit / mock_contract | **9 failed, 543 passed, 1 skipped**, 481.48 s; all nine failures corrected and rerun above. Windows symlink privilege skip. `.tmp/focused-final.log` is retained |
| `& $py -m ruff check src tests` | static | **passed**; `.tmp/ruff-source-check-final.log` |
| `& $py -m ruff format --check src tests` | static | **passed**, 360 files already formatted; `.tmp/ruff-source-format-final.log` |
| `& $py -m mypy` | static | **passed**, 150 source files; `.tmp/mypy-verified.log` |
| `& $py -m pytest -p no:cacheprovider -q` | full CPU unit / mock_contract / replay | **5,276 passed, 64 failed, 14 errors, 45 skipped, 3 warnings**, 817.69 s; exactly one full run, `.tmp/full-suite.log` |
| `git diff --check`; SHA-256 equality check of `AGENTS.md` / `CLAUDE.md` | static / documentation | **passed**; both rule files unchanged and byte-identical |

Additional exploratory `ruff check .` passed. `ruff format --check .` found pre-existing
code-sample formatting in unchanged research notes N025 and N038 (both have no diff
against `87b5ee5`). Those quoted/research files were preserved; the required source/test
format check passes. Earlier fixture failures and intermediate lint runs are retained
in distinct `.tmp` logs; they are not reported as passing final evidence.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Explicit test mode / normal anonymous default | `RuntimeSettings.loopback_test_security`, `LoopbackTestSecuritySettings` in `config.py` | Existing strict opt-in, unique project-local run root and cross-field B3 policy; absent mode loads no test key | `configs/services/editor-sdxl.example.yaml`, `correction.example.yaml` and deployment section 10 | `test_test_and_normal_reports_never_cross_modes`, `test_normal_schema_and_report_bytes_remain_unchanged` | configurable |
| Test-only report versions for micro-batch/capacity-one | Served report `schema_version`; named TLS schema constants in `images_edit_served_evidence.py` | Exact kind/schema/test/listener mode; no upgrade/rebind of normal v6/v3 | Same profiles; deployment section 10 | `test_separate_run_ids_and_security_filenames_match` (both kinds), `test_test_and_normal_reports_never_cross_modes` | protocol-bound |
| Strict identity envelope and separate roles | `loopback_test_security.schema_version`, `.producer`, `.consumer` | Exact envelope and role field sets; every recorded field equals the consumer's independently loaded expectation | Same profiles; N049 | `test_report_bytes_and_security_schema_fail_closed`, `test_every_identity_comparison_refuses_rehashed_tampering` (both roles, all five fields) | protocol-bound |
| Target endpoint / service ID | Existing binding `base_url`, listener `base_url` and `service.service_id/port` | Exact normalized URL, matching port and service, self-hosted binding | Same profiles; existing route/listener fields | `test_plaintext_or_remote_test_hop_is_refused`, `test_every_identity_comparison_refuses_rehashed_tampering` (`base_url`, `service_id`) | configurable |
| Transport / bind restrictions | Existing `allow_remote_endpoint`, `data_boundary`, listener `service.bind_host/allow_remote_bind/proxy_headers_enabled/tls.mode` | Literal loopback HTTPS only; explicit CA/key, service TLS and no remote/proxy bind | Same profiles and section 10 overrides | `test_plaintext_or_remote_test_hop_is_refused`, `test_test_plan_refuses_invalid_security_before_starting_a_process`; existing B3 policy tests | safety-bound |
| Consumer CA path / trust identity | Existing binding `tls_ca_bundle_file`; `resolve_ca_bundle` / `client_verify` | Existing containment/private-root exclusion and size bound; verified peer/hostname; nonempty sorted unique DER SHA-256 trust set | Same profiles with distinct generated public CA paths | `test_different_consumer_ca_or_key_is_refused` (`ca`), `test_ca_certificate_set_identity_ignores_pem_order`, `test_tls_probe_uses_verified_ca_and_bearer_for_sdk_and_service_info`, invalid CA plan test | configurable |
| Consumer service key path / identity | Existing binding `service_api_key_file`; scoped `project_service_secret_loader` | No canonical fallback; existing bounds/permissions, minimum token length and grammar; SHA-256 of loaded token only | Same profiles with distinct dummy key filenames | `test_different_consumer_ca_or_key_is_refused` (`key`), invalid/absent key plan tests, `test_separate_run_ids_and_security_filenames_match` | configurable |
| Producer inbound key and TLS files | Existing `service.inbound_api_key_file`, `service.tls.certificate_file/private_key_file`; `load_inbound_security` | Scoped key/TLS preflight; independently loaded producer key must equal qualifier key identity; no private-key fingerprint | Editor example and section 10 | `test_qualifier_plan_loads_overrides_and_rejects_changed_credentials`, `test_tls_runner_publishes_fresh_report_consumed_by_another_run`; existing expired-leaf B3 test | configurable |
| Endpoint authentication convention | Existing selected consumer key | Raw Authorization for project-editor service-info; Bearer for OpenAI Images Edit; redirects, environment proxies and SDK retries remain disabled | Same profiles and section 10 | `test_tls_probe_uses_verified_ca_and_bearer_for_sdk_and_service_info`, `test_tls_runner_publishes_fresh_report_consumed_by_another_run` | protocol-bound |
| Path-independent comparison / credential provenance | Security fingerprints replace only key/CA/cert/private-key filenames in test-mode settings comparison; `credential_loaded: true`, `cloud_called: false` | Different run roots/filenames may match; all other settings plus source/runtime/report hashes retain exact checks; credential context must belong to the consumer's project | Same profiles; N049 | `test_separate_run_ids_and_security_filenames_match`, `test_false_credential_provenance_is_refused`, normal served-evidence regression suite | safety-bound |
| Plan identity freshness / redaction | Existing plan's configured key/CA/endpoint and fingerprint-only `security_report`; `EndpointProbe.api_key` repr excluded | Recheck at runner entry and before publishing; reject changed configured credentials; never serialize token or private key into report | Same profiles | `test_qualifier_plan_loads_overrides_and_rejects_changed_credentials`, TLS probe repr check and TLS runner report byte check | safety-bound |
| Schema/hash compatibility and lifecycle | Existing normal kind constants, `implementation_files_sha256`, `implementation_sha256`, report SHA-256; existing teardown settings | Formulas/scopes unchanged; obsolete source digests still fail; normal bytes never rewritten; owned teardown unchanged | Existing normal/B3 profiles | `test_normal_schema_and_report_bytes_remain_unchanged`, served evidence and hash-scope suites, TLS runner teardown | protocol-bound |

Literal inventory: named new schema strings, role/field names, UTF-8 token encoding and
DER/SHA-256 identity representation are protocol-bound. HTTPS/literal-loopback checks,
required key/CA, null opt-out, verification/redaction/provenance and comparison exclusions
are safety-bound. Operator endpoints, paths, listener settings and keys remain configurable.
No artifact-bound constant, hidden material operational default or unclassified runtime literal
was introduced. Generated credential values, CPU test limits and fixture-only operational
overrides are test-only. Existing model/device/concurrency/deadline/lifecycle choices are unchanged.

### Freeze boundary

`.tmp/review/candidate-manifest.json` lists all 18 tracked changes/non-ignored candidate additions
against `87b5ee5` with relative paths and SHA-256 of actual working-tree bytes. It excludes itself,
ignored test logs/copies/caches and generated dummy credential material. No credential path is
hashed by the manifest writer. The manifest is created only after the final documentation edits,
then every listed hash is rechecked. No candidate file changes after that freeze.

## Handoff (Attempt 1 historical)

- **Current status:** **BLOCKED** at the mandatory full-suite acceptance gate. The isolated
  TLS qualifier candidate is frozen for review at base `87b5ee5` on
  `codex/b3-tls-qualifier-20261001`. No commit, push, stash or merge; PM owns delivery.
- **What was already done:** implemented path-independent producer/consumer served identity,
  keyed verified HTTPS using the existing raw/Bearer endpoint conventions, versioned test-only
  reports for both listener modes, strict comparison/provenance and plan freshness. Final focused
  run: 267 passed; nine corrected legacy/fixture tests passed; five comparison mutants killed
  across both roles. Source/test Ruff and format checks and 150-file mypy passed. Configuration
  audit, stale inventory, docs and notes are complete. One full CPU suite finished with the
  failed/error counts above. Frozen file paths/hashes are in `.tmp/review/candidate-manifest.json`.
- **What the next agent must do:** verify the frozen hashes, investigate/resolve the existing
  root-venv launcher contract versus shared-canonical-environment policy and missing approved
  Qwen processor fixture material through a PM-owned task/environment decision. Obtain a passing
  full suite in an authorized environment before acceptance. Dispatch fresh Sol 6.1 and stronger
  cross-family Opus 5.5 security review, then integrate only after all gates; requalify stale
  served/FLUX/Qwen HTTP evidence and dependent reviewed authorizations without rebinding old bytes.
- **What must not be repeated:** do not claim this failed full suite passed or weaken/deselect
  its failures; do not rerun unchanged missing-prerequisite worker tests here. Do not create another
  environment, bypass project-root checks, install packages, access real credentials, alter OS
  settings, spend GPU/provider calls, expand P3-A2-3, rewrite historical evidence or mutate Git.
  Do not treat CPU TLS/backend/process-double reports as model or visual acceptance. Preserve the
  original v6/v3 normal contracts and existing root-bound identities in unrelated evidence scopes.
