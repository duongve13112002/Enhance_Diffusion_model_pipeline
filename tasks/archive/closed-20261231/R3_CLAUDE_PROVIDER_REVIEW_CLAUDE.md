> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CLAUDE-PROVIDER attempt 1: independent review (Claude Opus 5.5)

- **Reviewer:** Claude Opus 5.5, high effort, agent review under user delegation (not human review). First single-pass review. Runtime probes and tests are this reviewer's job; a Gemini reviewer covers the same delta statically.
- **Delta:** `git diff eee5738 d8839ac` (101 files), worktree `.tmp/worktrees/r3-claude-provider`. No source or test edits, no commit, no live or network calls, no GPU. Nothing under `.secrets/` was opened, listed, searched or hashed.
- **Verdict: FAIL.** Two P1 and two P2 findings, each with a named wrong outcome. Everything else checked is clean or non-blocking (coverage table below).

## Findings

### F1 (P1, reproduced): real planner identities are recorded as `different_provider`, so a same-model Qwen self-check is labelled independent and trusted under `model` and `provider`

- **Where:** `src/image_correction/verification_contracts.py:231-264`. `_PROVIDER_LINEAGES` and `provider_lineage_identity` pass any unknown ID through as its own lineage. The IDs that production actually records are not in the table:
  - `correction_review_operator.py:1055-1056`: the operator approval path, with no lineage, sets `planner_provider_id = settings.requirement_planner.qwen_provider`. That field is `Literal["configured_vision"]` (`config.py:3440`), and `planner_model_id = vision.model_alias`.
  - `reviewed_placement.py:821`: the same `configured_vision` value.
  - `correction_review_operator.py:255`: the preview path uses `vision.provider`, which is `openai_compatible`.
  - The verifier is `VisualVerifierSettings.verifier_provider_id="qwen"` with `vision.model_alias` (`visual_composition.py:680-683`). The planner identity reaches `VerificationProvenance` unchanged through `ReviewedPlanProvenance`, `ReviewedVisualContext` (`visual_composition.py:117,189`) and `build_visual_verification_request` (`:605-606`).
- **Steps:** run the probe below with the canonical Python and `PYTHONPATH=<wt>/src`. It builds `VerificationProvenance(independence_scope=S, planner_provider_id=P, planner_model_id="qwen3.5-2b", verifier_provider_id="qwen", verifier_model_id="qwen3.5-2b", evidence_source="live_service", prompt_revision="V06", digests)` for each scope S and each planner provider P.
- **Observed:**

  | Planner provider | Scope | Relation | Independent | Trusted |
  |---|---|---|---|---|
  | `configured_vision` or `openai_compatible` | `trust_all` | `different_provider` | True | True |
  | `configured_vision` or `openai_compatible` | `model` | `different_provider` | True | True |
  | `configured_vision` or `openai_compatible` | `provider` | `different_provider` | True | True |
  | `qwen-requirement-planner` (control) | `model` or `provider` | `same_model` | False | False |

- **Expected:** relation `same_model` and independence False for the same Qwen model. That model must be untrusted under `model` and `provider` (decision 196). Under `trust_all` it may pass, but the evidence must record `same_model`.
- **Wrong outcome:**
  - With the committed `trust_all`, every Qwen-audited and Qwen-verified job on the operator path writes the new `relation` evidence field as `different_provider` and `independent_visual_evidence=true`. That is false evidence about a self-check, and decision 196 says evidence always records the relation.
  - With `independence_scope: model` or `provider`, the result gate reports `PASSED_AUTOMATED_CHECKS` for a same-model self-verification, which is exactly what those scopes exist to refuse. That is a false pass, which is wrong authorization.
  - The pre-delta tuple comparison had the same independence mislabel. The delta added the alias table and the trust scopes to fix this class, but missed the actual production identities. The tests (`test_configured_independence_table`, `test_explicit_role_aliases_share_lineage`) use only canonical IDs (`qwen`, `gemini`, `claude-api`), so the defect is not caught.
- **Bug class:** identity binding with a fail-open default. Unknown provider IDs are treated as distinct providers, which is denylist behaviour, not an allowlist.
- **Sibling sweep:**
  - Mapped: `qwen-requirement-planner`, `gemini-flash-lite-planner`, `gemini`, `gemini_developer_api`, `claude-api`.
  - Unmapped and live: `configured_vision` (two producers), `openai_compatible` (preview).
  - `codex` (Luna) is always untrusted, so it is harmless.
- **Minimal fix:**
  1. Record the canonical planner identity at the producers, for example `QWEN_PLANNER_PROVIDER_ID` instead of the `configured_vision` config literal, or add explicit aliases for `configured_vision` and `openai_compatible`.
  2. Make `verification_relation` refuse provider IDs outside an explicit allowlist, so it fails closed instead of passing them through.
  3. Add table rows that use the real producer identities.

### F2 (P1, reasoned plus contract probe): Claude verification ignores the per-request `policy.allow_cloud`, so private images go to the cloud for jobs that forbid it

- **Where:**
  - `openai_images_correction_route.py:359-367` refuses a request without cloud permission only when `self._cloud_editor` is set.
  - `:422-427` then composes `visual_pipeline_verifier_from_settings`, which in `visual_composition.py:622-657` selects `ClaudeVisualVerifierTransport` whenever `claude.roles.verification.enabled`.
  - The transport (`claude_visual_transport.py:35-92`) and `VisualVerifier.verify_live` never see a request policy.
  - In contrast, the planner checks `invocation.allow_cloud` (`claude_requirement_provider.py:53`) and the audit checks `request.policy.allow_cloud` (`claude_audit.py:75`).
- **Full path:** a job on a local Images Edit route (the default Qwen-first dev routes) runs `execute` → `_revalidate` (no cloud check for a local editor) → `visual_pipeline_verifier_from_settings` (Claude branch) → the `CorrectionPipeline` VISUAL_VERIFY stage → `PipelineVisualVerifier.__call__` → `verify_live` → `ClaudeVisualVerifierTransport.__call__` → `ClaudeStageClient.complete`. That last call uploads the source, candidate and reference bytes to the Claude API. The only cloud gate on this path is the profile-level `policy.allow_cloud` (`config.py` `validate_claude_boundary`, `claude_runtime.py:23`).
- **Probe (reproduced):**
  - `VisualVerificationRequest.model_fields` and `EditRequest.model_fields` contain no policy or cloud field.
  - `CorrectionPolicy.allow_cloud` defaults to `False`, so an ordinary request forbids cloud by default.
  - The existing `test_claude_verifier_uses_existing_strict_full_payload_validator` dispatches with no policy input at all.
- **Expected:** refuse before any reservation or upload when the job's request policy does not allow cloud. The result should be a precise review or unsupported outcome, matching the planner, audit and Gemini-editor gates (`gemini_correction_route.py:241`).
- **Wrong outcome:** any job whose request keeps the default `allow_cloud=false` has its private images sent to Anthropic during verification. This breaks the per-request policy and the "never fall back to the cloud" boundary in CLAUDE.md section 10.
- **Bug class:** authorization gate missing on one sibling route.
- **Sibling sweep:**
  - Planner: gated.
  - Audit: gated.
  - Verification `__call__`: not gated.
  - `complete_inline` (A3 identity judge): not gated, but it already refuses guarded automatic-reference images.
  - `gemini_correction_route`: cloud editor, gated.
- **Minimal fix:**
  1. Pass the request policy, or an explicit `allow_cloud` bit, into the visual verifier composition. Refuse Claude verification before `prepare` and reservation when it is false.
  2. Add a test where a request with `allow_cloud=False` on a local route with Claude verification makes zero factory calls and leaves zero ledger rows.

### F3 (P2, reasoned): a Claude-audited EDIT bundle can never be approved; the advertised audit role spends paid calls on plans that cannot execute

- **Where:**
  - `requirement_runtime.py:334-344` composes `ClaudeAuditService` when `roles.audit.enabled`.
  - `correction_gate.py:509-511` (unchanged) stores `qwen_live_receipt=None` for any non-Qwen auditor.
  - The operator approval path (`correction_review_operator.py:1052-1053`, no lineage record) unconditionally calls `_verify_qwen_live_receipt`. That function (`:1974-1982`) raises `OperatorReviewError("a validated live Qwen audit receipt is unavailable")` when the receipt is `None`.
  - The second consumer (`:1718`) behaves the same way.
- **Steps (code path):** `ClaudeAuditService.audit` returns `AuditExecution` without a Qwen receipt (this is asserted by `test_claude_observation_audit_uses_real_validator_and_no_qwen_receipt`). The gate then builds a `CorrectionReviewBundle` with `qwen_live_receipt=None`, status `AWAITING_REVIEW`. Operator approval then reaches `_verify_qwen_live_receipt`, which raises. No other approval path exists for a parent job: lineage records exist only for reviewed forks, and `correction_runtime.py:503,749` require that a fork bundle has no receipt.
- **Expected:** one of two things.
  - A provider-neutral audit receipt (Claude call evidence path, response SHA, model and runtime revision) that approval verifies, with `ReviewedPlanProvenance` naming `claude-api` and the configured model as the plan author.
  - Or a precise configuration-time `unsupported` refusal for `claude.roles.audit.enabled` until such a receipt exists.
- **Wrong outcome:** with the audit role enabled, every EDIT job spends one or two Claude calls (budget and money), then dead-ends at approval with an error that names Qwen. Only NO_OP outcomes can complete. The handoff, README and N070 present the audit role as working and list only the observation-reference and automatic-reference refusals as residuals. If someone later fixed this by bypassing the receipt check, the provenance would also mislabel the plan author as `configured_vision` (see F1).
- **Bug class:** provider-specific authority seam left Qwen-only.
- **Sibling sweep:**
  - Placement proposals (`correction_gate.py:354-363`): blocked precisely, which is fine.
  - Reviewed fork lineage: does not apply.
  - Verification provenance: still Qwen-labelled.
- **Minimal fix:** take option (b) in this attempt: refuse the audit role, or mark it unsupported, before any spend, and document it. Option (a) is a separate task.

### F4 (P2, reproduced): cancellation during the reservation thread permanently leaks a held spend slot and error slot, with zero HTTP calls

- **Where:**
  - In `claude_client.py:648-655`, `reservation = await self._ledger.areserve(...)` runs through `run_non_abandonable_thread`.
  - That helper (`resources.py:16-45`) waits for the thread to commit, then re-raises the caller's `CancelledError` and discards the returned reservation.
  - `reservation` therefore stays `None`, and `finally` skips `asettle`. The row stays `reserved`, which is counted in both `_SPEND_STATES` and `_ERROR_HELD_STATES` (`claude_call_ledger.py:24-25`). Nothing ever reclaims it.
- **Steps:** use the fixture client (`tests/unit/claude_fixtures.client`) with the `ANTHROPIC_*` names removed from the environment. Wrap `ClaudeCallLedger.reserve` so it sleeps 0.3 s before calling the original; this widens the existing window to stand in for SQLite busy-timeout contention. Start `transport.complete(request(call_id="cancel-probe"), dict)`, cancel it once the reserve thread has entered, then read `ledger.counts()` and reopen the ledger.
- **Observed:** the caller gets `CancelledError`; HTTP calls: 0. Counts after cancellation and again after reopen: `in_flight=1, consumed_or_held=1`. The row stays `reserved` permanently.
- **Expected:** a reservation committed before cancellation is settled `cancelled`, which is allowed from `reserved` and frees both ceilings. Its call ID also stays unusable, as now.
- **Wrong outcome:**
  - Planner `wait_for` deadlines, job cancellation and `ClaudeAuditService.close` or `ClaudeVisualVerifierTransport.close` all cancel in-flight calls. Each one that lands in this window permanently uses 1 of 60 spend slots and 1 of 20 error slots, with no dispatch.
  - After 20 such leaks the provider refuses every call until an operator changes the ledger path.
  - This contradicts the code comment and the handoff claim that "repeated cancellation cannot abandon" settlement.
- **Bug class:** owned-operation result lost on cancellation.
- **Sibling sweep:**
  - `adispatch`: settles `ambiguous`, which is conservative and fine.
  - `asettle` inside the cleanup task: owned, fine.
  - Secret load and prepare: before the reservation, fine.
  - Factory construction: before the reservation, fine.
- **Minimal fix:** hold the reserve as an owned task, for example `reserve_task = asyncio.create_task(asyncio.to_thread(...))`. In `finally`, if `reservation is None` and the task finished with a result, adopt it and settle `cancelled`. Add a regression test that cancels during reserve.

## Coverage table

| Dimension | What was checked and how | Result |
|---|---|---|
| Research evidence table | Read the task file. SDK claims were spot-checked in `.venv/Lib/site-packages/anthropic` (read only): `AsyncMessages.create` has `inference_geo` and `output_config`; the thinking params have `display` and `budget_tokens`; cache TTL is `5m` or `1h`; `_DefaultAsyncHttpxClient` defaults `follow_redirects` to True and explicit False overrides it; the timeout auto-calculation is skipped for an explicit timeout. | Clean |
| Correctness: client, schema, response | Read `claude_client.py`, `claude_schema.py`, `claude_capabilities.py` and `claude_settings.py`. Exact model check, single text block, stop reasons, HTTP 200 accounting, projection closed-object refusal. | Clean, except notes N2 and N7 |
| Trust and independence (decisions 196, 195) | Read the diffs of `verification_contracts`, `result_gate`, `candidate_coordinator` and `visual_verifier`, and traced the producers of the planner identity. | **F1** |
| Old records gaining trust | Probe: pre-delta `VerificationProvenance` without a scope is refused; a spoofed `relation` is refused; an old `FinalResultDecision` without `trusted_visual_evidence` is refused. | Clean |
| EXIF (decision 194d) | Read `_normalise_image`, `refuse_noncanonical_spatial_exif`, the audit and verifier paths. The planner records orientation, original and declared geometry and the transfer hash in Claude evidence. Audit and verification refuse orientations 2-8 (tracked tests passed). | Clean, note N8 |
| Authorization and cloud policy | Followed `allow_cloud` gates per role and route. | **F2** |
| Role composition end to end | Traced the gate, bundle and operator approval for the audit role. | **F3** |
| Budget, ledger, concurrency, cancellation | Read the ledger. Ran the ledger tests (11 passed, including a child-process crash). Ran a cancellation probe. | **F4** |
| Secrets | Credential flow is loader → factory → SDK only. Request and response reflection guards hold. SafeTransport sanitizes bodies and headers before the SDK logs them. Errors are re-raised `from None`. No credential is persisted in the ledger or evidence (allowed-key set). Probes used dummy keys. The host has `ANTHROPIC_BASE_URL` set (name only, value not read); the production refusal triggers on it as designed. | Clean, note N6 |
| Proxy, redirect, retries | `trust_env=False` on both the client and the transport. Redirect `Location` is dropped by the sanitized response. `max_retries=0` is enforced by the factory. | Clean |
| Configuration audit (config-audit skill) | Every Claude leaf is present in dev, H200 and the example. `verification.independence_scope: trust_all` is in all 36 runtime profiles; the 4 tracked YAMLs without it are not runtime profiles. Literals are classified. Three mutants were run. | Clean, except P3 test gap N3 |
| Evidence binding and hash scopes | Ran `test_evidence_hash_scopes`. Manifest constants only add the nine Claude modules. Golden pins changed intentionally. Ran the two baseline nodes the handoff called transient on final bytes: 26 passed. | Clean |
| Dependency pin | `requirements-editor.txt` has `anthropic==1.12.1`, and `refuse_sdk_environment` checks the installed version. | Clean |
| Lifecycle and cleanup | Each call closes its SDK client in an owned task. Close and cancel exist for audit and visual transport. | Clean, except F4 |
| Tests versus pre-mortem | Every catalogue row has a tracked test (task table). Three reviewer mutants: mut-3 (provider scope) killed; mut-1 (dispatch env recheck) survived but is near-equivalent because the official factory rechecks; mut-2 (Claude/Gemini ledger collision validator) survived. | Note N3 |
| Docs | README, `configs/README`, N070, `implementation-notes.md` and dependencies doc were read. They claim the audit role works and that `provider` "requires different explicit provider identities"; both are contradicted by F3 and F1. | Wording, fixed with F1 and F3 |
| Gemini seams unchanged | No `gemini_*` runtime change other than the manifest list. | Clean |

## Baseline failures (the ten "unchanged-source" items)

They are inherited from earlier commits; this delta did not cause them. Evidence:

- None of the failing test files changed in the delta. `git diff --stat eee5738 d8839ac` is empty for `test_correction_runtime`, `test_flux2_private_http`, `test_b3_response_boundary`, `test_private_flux_evaluation`, `test_qwen21_capacity_one`, `test_qwen_prompt_preflight`, `test_reviewed_authorization_bindings` and `test_weellm_runtime_pin`.
- None of the implicated sources changed either: `editor_process`, `images_edit_qualification`, `cli`, `correction_production`, `support_assembly`, `correction_runtime`.
- The `dev.yaml` delta only adds the `verification` and `claude` blocks; the route order is untouched.
- Each failing condition was introduced by an earlier commit:
  - `auto_reference_use`: R3-A3 a7ce78e and 9c4a19b.
  - The JSON-depth refusal: R3-D fc39fad.
  - The candidate-stage deadline validator: 1b214b1.
  - The two launcher failures: this worktree has no `.venv` (environmental).
- The two transient nodes (`test_b3_tls_qualifier` composition, `test_r3_semantic_attestation` final count) pass on the final bytes: 26 passed.

## Tests and probes run

Canonical `.venv` Python through `test_slot.py`, at most `-n 2`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<wt>/src` (import origin asserted) and the `ANTHROPIC_*` names removed from the child environment.

| Run | Class | Result |
|---|---|---|
| `test_claude_{config,client,call_ledger,schema,roles}.py`, `-n 2` | unit / mock_contract | 299 passed. One child-process test needs `PYTHONPATH`; rerun of the ledger file: 11 passed |
| `test_result_gate`, `test_visual_verifier`, `test_visual_composition`, `test_observation_verify`, `test_auto_reference_off_golden`, `test_auto_reference_a9`, `test_gemini_call_ledger`, `test_config`, `test_evidence_hash_scopes`, `test_verification_contracts`, `-n 2` | unit | 406 passed, 1 skipped (directory symlinks) |
| Two transient baseline nodes | unit | 26 passed |
| `test_claude_schema.py --hypothesis-profile=explore` | property | 13 passed |
| Probe: relation and trust for producer identities | unit probe | Reproduced F1 |
| Probe: cancellation during reserve | mock_contract probe | Reproduced F4 |
| Probe: verification contracts have no cloud policy field | contract probe | Supports F2 |
| Probe: old records refused | contract probe | Clean |
| Mutants mut-1, mut-2, mut-3 (copied `src`, focused tests, `-x`) | mutation | 1 killed, 2 survived (see N3) |

**not_run:**
- Live Claude, Models API or smoke (forbidden).
- GPU work.
- Full suite, ruff and mypy: no concrete suspicion.
- The author's mutants: not replayed; the targets did not change.
- Linux.
- An end-to-end operator-approval run for F3: reasoned instead, because the path is direct.
- An end-to-end route run for F2: reasoned plus the contract probe.

## Non-blocking notes

- **N1 (P3):** Claude ledger and setup refusals escape `provider.complete` untyped. Gemini instead maps them to `PlannerProviderError(PROVIDER_FAILURE)` (`gemini_requirement_provider.py:106-109`). With Claude as fallback, a refusal aborts planning (`planner_execution_failed`) and discards the Qwen attempt evidence. Rerunning a deterministic request ID such as `sprint4-<case>` reuses the durable call ID and is permanently refused. That is the same once-only design as Gemini, but untyped.
- **N2 (P3):** an httpx-level timeout inside `SafeTransport` becomes `RequestError`, then `APIConnectionError`, then `PROVIDER_FAILURE` instead of `DEADLINE_EXCEEDED`.
- **N3 (P3, test gap):** the `validate_claude_boundary` ledger-collision refusal (`config.py`, "Claude requires its own durable call ledger") has no test; mut-2 survived. Separately, mut-1 survived: no test covers the dispatch-time environment recheck when a client factory is injected.
- **N4 (wording):** the docs cite "decision 194a", while the PM brief lists 196 and 194d. The smoke docstring says "at most three calls" but the code allows four.
- **N5 (PM action):** ignored local runtime profiles (`configs/evaluation/*.local.yaml`) must add `verification.independence_scope`, or they fail to load.
- **N6 (suspicion):** if an operator enables `anthropic` logger DEBUG, the SDK logs request options including base64 images and prompts (not credentials). Only the `httpcore2` loggers are refused.
- **N7 (P3):** a deadline that runs out after `adispatch` but before any HTTP call is settled `ambiguous` and charged. This is conservative.
- **N8:** the planner EXIF normalization is recorded in Claude call evidence and the ledger receipt, not in `PlannerAttemptEvidence`. It can be linked through the call-ID hash.

## Handoff

- **Current status:** REVIEWING; first review FAIL (F1 P1, F2 P1, F3 P2, F4 P2).
- **What was already done:**
  - Full-dimension review of the delta.
  - The delta-covering tests listed above pass.
  - F1 and F4 reproduced by probes; F2 supported by a contract probe; F3 reasoned through the full path.
  - Baseline failures confirmed as inherited.
- **What the next agent must do:**
  - The PM merges this review with the Gemini review.
  - The implementer fixes F1-F4 as classes:
    - F1: allowlisted lineage plus the real producer identities.
    - F2: a per-request cloud gate before reservation.
    - F3: refuse or mark the audit role unsupported before spend, or add a provider-neutral receipt.
    - F4: adopt a reservation that was committed before cancellation and settle it `cancelled`.
  - Add a regression test for each.
  - Optionally close N1-N3.
- **What must not be repeated:**
  - Do not rerun the 705 delta tests or the baseline analysis unless the bytes change.
  - Do not make live calls.
  - Do not run tests with inherited `ANTHROPIC_*` names: the Claude Code host sets `ANTHROPIC_BASE_URL`, and 127 tests fail for that reason alone.
- **Cleanup:** the reviewer scratch `.tmp/review-claude` was deleted after this report (about 50 MB, 2,819 files). The only file this review left is this one.
