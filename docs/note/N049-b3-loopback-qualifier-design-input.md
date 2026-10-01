# N049: B3 loopback credential qualifier design input

## Question and use

How should a later TLS/key-aware Images Edit qualifier bind test-only credentials and evidence when the editor and correction consumer run with separate temporary credential roots? This note is an input to that design, not an approved implementation.

## Inspected evidence

- Source inspection in the B3 author and independent QA worktrees on 2026-10-01: `loopback_test_security_identity` records the absolute `service_credential_root` (`src/image_correction/config.py`); `validate_served_report` compares that identity with the consumer's resolved context (`src/image_correction/images_edit_served_evidence.py`).
- The B3 deployment guidance gives each standalone profile its own run ID (`docs/deployment.md`, section 10). The current anonymous Images Edit qualifier refuses test mode at plan selection and runner entry (`src/image_correction/images_edit_qualification.py`).
- Opus independent CPU/source review reported the cross-root conflict as F5 in `.tmp/review/OPUS_QA_REPORT_A1.md` in its QA worktree. No GPU or keyed qualifier run supports a resolution yet.

## Finding and design input

An editor-side served report containing its own absolute temporary root cannot equal a correction-side consumer identity when the services use different run IDs or hosts. The absolute path also binds evidence to one machine layout. The later qualifier must define separate producer and consumer identity fields, their trust and comparison rules, and a versioned TLS/key-aware report before test-mode evidence can be accepted. Preserve the current fail-closed refusal until that design is reviewed and implemented. Do not rewrite historical reports or rebind their hashes to make them match.

## Status and validation needed

Design input from source inspection and independent QA only. A separately reviewed qualifier, CPU contract tests, live endpoint qualification and fresh evidence are `not_run`.
