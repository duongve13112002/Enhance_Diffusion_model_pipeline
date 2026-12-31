> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-PROVIDER fix round 1: delta re-review (Claude Opus 5.5)

- **Reviewer:** Claude Opus 5.5, high effort, agent review under user delegation (not human review). Decision 112 step 5 re-review; runtime probes are this reviewer's job, a Gemini reviewer covers the same delta statically.
- **Delta:** `git diff 4d509d3 5e26efa` (35 files). Brief: `.tmp/codex-prompts/r3-claude-provider-fix1-sol.md`. No source or test edits, no commit, no live, network or GPU calls. Nothing under `.secrets/` was opened, listed or searched. `ANTHROPIC_*` names were removed from test processes by name; no value was read.
- **Verdict: PASS.** Every listed finding is FIXED and its class is closed. No new P0-P2 finding in the changed lines. One residual in unchanged attempt-1 code (R1, a stale tracked test that fails) needs a PM action before CI; it is not a fix-round regression.

## Per-finding status

| ID | Status | Evidence |
|---|---|---|
| C-F1 + G-F01 (P1) | FIXED | Original F1 probe rerun: `configured_vision` and `openai_compatible` now refuse (`ValidationError`, "not allowlisted") under every scope; canonical `qwen-requirement-planner` vs `qwen`, same model, gives `same_model`, independent False, trusted only under `trust_all`. Invariant probe over every allowlisted planner ID x {qwen, claude-api} x 3 scopes x same/different model: 0 violations of relation = lineage comparison, trust = decision-196 rule, independent = trust and relation != same_model. Spoofed `relation` and an invalid scope still refuse. Claude-on-Claude under `provider`: independent False, trusted False (G-F01). Request-level probe: `VisualVerificationRequest` refuses unknown planner IDs before any transport call. |
| C-F2 (P1) | FIXED | Gates at four layers, all before reservation or upload: Images Edit `_revalidate` (before SAM and editor), `visual_pipeline_verifier_from_settings` (before client construction), `VisualVerifier.verify_live` (before image preparation), and `ClaudeVisualVerifierTransport.__call__` / `complete_inline` (bound job grant). The grant is the reviewed `support_request.policy.allow_cloud`, which `_revalidate` already requires to equal the durable request policy. `allow_cloud` is `StrictBool`; probe: `1` and `"true"` refuse. |
| C-F3 (P2) | FIXED | `RuntimeSettings` refuses `claude.roles.audit.enabled`; `ClaudeStageClient.complete(role="audit")` raises `ClaudeSetupError` before `prepare` (probe: 0 factory calls, 0 ledger rows); public `ClaudeAuditService.audit` refuses after the cloud and EXIF checks with `claude-audit-unsupported`. README, N070 and configs/README no longer claim a working audit role. |
| C-F4 (P2) | FIXED | Original F4 probe rerun (0.3 s held reserve): single cancel and five repeated cancels both end with `cancelled=1, consumed_or_held=0, in_flight=0`, also after reopening the ledger; 0 HTTP calls; client closed. Reserve failing after cancellation: no `InvalidStateError`, nothing held. Sibling: cancel during `dispatch` settles `ambiguous` (charged once, not in flight), which is the documented conservative N7 behaviour. |
| G-F02 (P3) | FIXED | Identical bytes are idempotent; different bytes refuse with `claude-audit-artifact-collision` and are not overwritten (tracked test passed). Note: `_persist` is only reachable from the now-unreachable `_audit`. |
| G-F03 (P3) | FIXED | Example declares `paths`, `model_setup`, `loopback_test_security`; `test_claude_example_loads` passes. |
| C-notes (P3) | FIXED | `test_claude_ledger_separation_is_required` and `test_dispatch_environment_change_after_prepare_with_injected_factory` cover the two surviving first-review mutant classes and pass. N1 (typed planner setup/ledger/credential refusal) and N2 (typed timeout via `httpx2.ReadTimeout`; SDK maps `httpx2.TimeoutException` to `APITimeoutError` at `anthropic/_base_client.py:2053-2055`) are fixed; N4 wording fixed. |

## Sibling sweeps

- **Planner identity producers:** preview (`correction_review_operator.py:256`), relation proposal (`:680`), operator approval (`:1056`), placement publication (`reviewed_placement.py:826`) and WP8 route facts (`wp8_live_process.py:761`) use `QWEN_PLANNER_PROVIDER_ID`. Consumers (fork check `:1316`, placement validation `reviewed_placement.py:580`, WP8 fork expectation) compare the same constant. `reviewed_ledger.py:321` already maps `configured_vision`. Lineage-sourced IDs pass through and are checked by the allowlist at request and provenance construction.
- **Cloud client constructors:** `claude_stage_client_from_settings` callers are the planner composition (job gate `invocation.allow_cloud`, unchanged), the verifier composition (gated) and the smoke script (operator tool, profile policy plus explicit role). `visual_pipeline_verifier_from_settings` callers are the Images Edit and Gemini routes (forward the job grant) and `scripts/wp10_vlm_live_requalification.py` (no grant, so a Claude verifier refuses there; Qwen unaffected).
- **Awaits between reservation commit and settlement:** reserve (adopted), dispatch (settled ambiguous), HTTP call (ambiguous or succeeded by `http_200_received`), settle, evidence write and close (owned cleanup task).

## Regression check of the changed lines

- `is_independent_from_planner = relation != same_model and verification_trust(...)`: matches decision 196 and the N070 wording; result gate and `candidate_coordinator.py:1105` consume the same property.
- Timeout path: a body-read timeout after a non-200 status is now `ambiguous` (spend-charged) instead of `api_error`; conservative, not a defect.
- Reserve task creation moved before `try`; its argument `_canonical(kwargs)` already succeeded at line 646, so no new unclosed-client path.
- Persisted records with `configured_vision`, `openai_compatible` or other unlisted IDs now refuse to load; disclosed in the handoff stale-evidence list (fail-closed, as decision 196 requires).

## Residuals and non-blocking notes

- **R1 (residual, unchanged attempt-1 code; PM action before CI):** `tests/unit/test_candidate_coordinator.py::test_automatic_composite_missing_or_mismatched_evidence_pauses[visual_not_independent]` fails: the job ends `COMPLETED`, the test expects `AWAITING_CANDIDATE_REVIEW`. Reproduced on 5e26efa and on 4d509d3 (attempt 1); passes on eee5738 (pre-attempt). Neither file is in the fix delta. Cause: the test makes the verifier equal the planner, but under the committed `trust_all` decision 196 now trusts same-model evidence, so completion is the intended product behaviour; the test expectation predates decision 196 (it also uses `model_copy`, which leaves `relation` stale). Fix: expect the pause only under `model`/`provider` scope and add a `trust_all` row that expects completion with `independent_visual_evidence=false`. This is a test defect, not a wrong product result; it was missed by both first reviews and will turn CI red.
- **N-a (test gap, P3):** reviewer mutant m1 (remove the `VisualVerificationRequest.planner_provider_id` allowlist validator) survived the focused tests. Without that validator an unknown planner ID would reach a paid Claude call and refuse only at provenance construction. The code is correct (probe above); add a tracked test that an unknown planner ID refuses before the transport is called.
- **N-b (P3):** `qwen-local` and `qwen-primary` in `_PROVIDER_LINEAGES` are produced only by test fixtures; protocol allowlist entries should name real producers.
- **N-c (P3):** reviewed-fork lineage `planner_provider_id` is free-form at fork admission and is checked against the allowlist only at verification, after the editor ran. Fail-closed, but wasteful; validate at fork admission.
- **N-d:** `ClaudeAuditService._audit`/`_execute`/`_persist` are now unreachable from the public API (kept as internal contracts per the handoff). `scripts/claude_vlm_smoke.py --role` still lists `audit`; live use refuses through configuration.

## Tests, probes and mutants run

Canonical `.venv` Python through `test_slot.py`, `-n 2` at most, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, import origin asserted, worktree-local TEMP/TMP and basetemp.

| Run | Class | Result |
|---|---|---|
| 16 delta files (`test_claude_fix_round`, `_roles`, `_client`, `_config`, `result_gate`, `verification_contracts`, `visual_verifier`, `visual_composition`, `openai_images_correction_route`, `correction_review_operator`, `reviewed_fork`, `reviewed_placement`, `wp8_live_process`, `gemini_correction_route`, `evaluation_replay`, `r1_cli_manifests`) | unit / mock_contract | 554 passed |
| 12 adjacent files (composite/correction pipeline, support assembly, reviewed ledger x2, relation envelope, observation audit, wp8 evaluation, evidence hash scopes, auto-reference a9, candidate coordinator, missing-object placement) | unit | 4383 passed, 17 failed. 16 `test_auto_reference_a9` failures were this reviewer's environment (two-entry PYTHONPATH; the peer asserts a single entry); rerun with a single entry: passed. 1 is R1 |
| Attribution of R1 on exported 4d509d3 and eee5738 trees | unit | fails on 4d509d3; 59 passed on eee5738 |
| Probe: F1 original identities, allowlist invariant, spoof/scope refusal | unit probe | FIXED, 0 violations |
| Probe: F4 single, repeated, failing-reserve cancellation; dispatch sibling | mock_contract probe | FIXED |
| Probe: F3 stage-client audit refusal | mock_contract probe | refused, 0 spend |
| Probe: request planner allowlist and strict `allow_cloud` | contract probe | refuses unknown IDs, `1` and `"true"` |
| Mutants on copied `src` (focused 6 files): m1 drop request planner validator; m2 drop `verify_live` cloud gate; m3 independence ignores same-model guard | mutation | m1 survived (N-a); m2 killed (transport gate still refuses, 0 spend); m3 killed (7 failures) |

**not_run:** full suite (forbidden); ruff, format and mypy (no concrete suspicion; author reported clean); the author's ten mutants (not replayed; sampled by the three above); live Claude, Models API, smoke, GPU, Linux and CI; end-to-end route run (route gate covered by the tracked test and source trace).

## Handoff

- **Current status:** REVIEWING; fix round 1 delta re-review PASS (Claude). Gemini static re-review pending in parallel.
- **What was already done:** every merged finding verified FIXED with probes; class sweeps for identity producers, cloud constructors and reservation awaits; 4,937 delta and adjacent tests run; three mutants; R1 attributed to attempt 1.
- **What the next agent must do:** the PM merges this with the Gemini re-review; schedules the R1 test update (or records it) before the R3 batch CI; optionally closes N-a to N-c as a P3 follow-up; updates ignored `configs/evaluation/*.local.yaml` with `verification.independence_scope` (user-owned).
- **What must not be repeated:** do not rerun the 4,937 tests or the probes on unchanged bytes; do not run tests with a two-entry PYTHONPATH (breaks the a8/a9 peer assertion); no live calls.
- **Cleanup:** reviewer scratch `.tmp/review-claude-fix1` (3,245 files, about 61 MB: mutant copies, exported base trees, basetemps, probes) deleted; no process left running. This file is the only artifact.
