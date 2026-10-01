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
  - Ruff, mypy, focused suites and one full suite pass.
- **Constraints and security cautions:**
  - Dummy credentials only, generated under the worktree `.tmp`.
  - Never open, list, search or hash anything under a real `.secrets`.
  - Never log or persist key material; fingerprints only.
  - No GPU, model, provider or internet calls.
  - Do not commit, push, stash or merge.
- **Open user decision (not in scope):** P3-A2-3. A public CA inside another run's `.tmp/*/.secrets` is still admitted. Do not change that behavior unless the PM records a user decision.
- **What must not be repeated:** do not rewrite or rebind historical reports; do not weaken the B3 refusals in normal mode.

### Configuration impact

- New report schema version and any qualifier options, such as the expected CA bundle and the service-key file for the consumer side. They must be validated in `config.py` or as qualifier arguments, appear in the B3 loopback example profiles (`configs/services/*.example.yaml`), and have override and failure tests.
- No model, device or concurrency setting changes.

## Completion report

(Filled by the implementer.)

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
