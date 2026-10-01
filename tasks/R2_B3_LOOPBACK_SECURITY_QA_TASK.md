# P3 independent QA: loopback-test credential boundary

## Task brief

- **Task name:** Independent security review of the frozen B3 credential-context patch.
- **Responsible role:** Security QA; PM owns acceptance and integration.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol (`gpt-6-sol`).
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

## Completion and handoff

Pending frozen-candidate assignment. Provide work completed; real results and commands; important findings/reasons; risks/not_run/remaining work; row-by-row Configuration audit; lessons; and the exact labels **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**. A missing gate prevents READY.
