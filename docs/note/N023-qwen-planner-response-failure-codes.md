# N023: Fixed Qwen planner response failure evidence

Status: implementation, independent PM QA, full Windows/static gates and one bounded Qwen-only live diagnosis passed; Linux CI and editing quality pending. Owner: AI Engineer. Updated: 2026-09-24.

## Question and purpose

The final authorized C06 job recorded two Qwen planner `response_failure` outcomes without a safe subreason. This note records a bounded diagnostic vocabulary that can distinguish the next Qwen-only failure without retaining a private response or changing planner admission.

## Sources and evidence

- Source inspection on 2026-09-24: `qwen_client.py` emits fixed `QwenClientError.code` values; `qwen_requirement_provider.py` maps six of them to planner `response_failure`, deadline to `deadline_exceeded`, and other codes to `provider_failure`. `requirement_planner.py` previously persisted only the broad outcome and optional response digest.
- The slot-twelve C06 task records broad Qwen failures with response digests. Those digests do not identify a cause. No model, GPU, provider or actual ledger was used in this implementation.
- Focused tests use synthetic Qwen errors, historical ledger-shaped data and concurrent request doubles. They establish contract behavior only.

## Findings and decision

`PlannerAttemptEvidence.qwen_failure_code` is optional for old ledgers and accepts only seven fixed values: `invalid_completion`, `truncated_response`, `unsupported_finish_state`, `response_too_large`, `model_mismatch`, `service_unavailable`, and `other_qwen_failure`. The first six are valid only with `response_failure`; `other_qwen_failure` may accompany `provider_failure` or a locally generated unknown `response_failure`. Unknown Qwen codes collapse to that fixed value. Deadline, schema and domain outcomes do not receive a Qwen failure code. The existing Qwen outcome mapping, retries, fallback triggers, model, response budget, timeout and configured profiles are unchanged.

Only the Qwen provider's fixed code crosses into durable planner evidence. A Qwen client exception may carry a raw response in memory for its owning call, but neither the code bridge nor ledger persists that text or an exception message. The existing optional SHA-256 digest remains a digest, including when no raw response exists. The added attempt field is excluded from `RequirementLedger.sha256` because all planner attempts already are, so a diagnostic does not change a canonical requirement identity.

An unknown code cannot be stored verbatim. Persisted unknown or outcome-incompatible values fail Pydantic validation; already stored attempts without this field still parse with `None`. A provider or local parser error with no response keeps `response_sha256=None`.

## Decision impact and tradeoffs

The changed modules are `requirement_ledger.py`, `requirement_planner.py`, and `qwen_requirement_provider.py`; tests cover the provider bridge, ledger serialization and parallel isolation. The alternative of preserving exception messages or raw Qwen responses was rejected for privacy. The alternative of changing Qwen output-token or retry limits has no causal evidence from the current C06 hashes. The user-controlled configuration impact is none; this fixed vocabulary is a safety/protocol diagnostic, not an operational choice. See the [task handoff](../../tasks/archive/closed-20261231/R1_QWEN_RESPONSE_FAILURE_TAXONOMY_TASK.md) and [implementation notes](../../implementation-notes.md).

## Validation still required

Independent PM privacy/compatibility review found no scoped P0-P2; the real historical C06 planning evidence still parses with an unchanged canonical ledger digest and all new codes null. The stable Windows suite passed 2,594 tests/17 skips at 85.14% coverage, plus Ruff/format/Flake8/strict mypy and diff checks. A fresh bounded cloud-denied C06 correction job then recorded `truncated_response` for Qwen normal and reevaluation, stopping before audit/editor; real Gemini accounting was unchanged and owned processes/GPU stopped. This validates live taxonomy for this case, not a fix for truncation or model visual quality. Ubuntu CI and editing-quality E2E remain pending.
