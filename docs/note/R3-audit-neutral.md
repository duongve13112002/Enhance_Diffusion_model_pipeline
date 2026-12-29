# Provider-neutral audit stage (decision 555)

Task: [R3_AUDIT_NEUTRAL_TASK.md](../../tasks/R3_AUDIT_NEUTRAL_TASK.md); pre-mortem: [R3_AUDIT_NEUTRAL_PREMORTEM.md](../../tasks/R3_AUDIT_NEUTRAL_PREMORTEM.md). Requirements R-261, R-236, R-262; decisions 502, 537, 551, 555. Code: `audit_service.py` (`QwenAuditService`, the one service for every provider), `audit_provider_clients.py` (Claude and Gemini adapters), `audit_receipt.py` (the neutral receipt and its one verifier), `audit_reply_failure.py` (classifier and capture). Verification: CPU tests with labelled doubles; no live call, no key read, no GPU.

## What changed

| Question | Answer |
|---|---|
| Who runs the audit | `requirement_planner.audit_provider_id`: `local` (any OpenAI-compatible deployment), `claude`, `gemini` or `openai` ([its limits](OAIPLAN-1227.md)). Exactly that provider's service is built; a failure ends in `audit_error:<code>` and never falls back to another provider. |
| Receipt | `local` keeps `qwen-audit-execution-v1` byte for byte (no migration, old receipts stay valid). `claude`, `gemini` and `openai` write `audit-execution-v2`: provider, evidence source, protocol, and per call the stage, prompt revision, call id digest, request digest, response digest, the artifact path and the model that answered. One verifier (`verify_audit_receipt`) serves the review bundle, operator review, reviewed authorizations, correction gate, region re-plan and auto references. |
| What the verifier proves | The receipt names the verifying profile's own audit provider and the exact configured model (compared as written, never normalized); every call was answered by that model and its identity was verified; the stage sequence is one the protocol produces (`observation_first_v1`: observations, then edit proposals, then placement; `replan-NN`: placement; `replan-region-NN`: edit proposals; `full_audit_plan_v06`: the full audit); each artifact lies in this job's `vlm/` directory under the name derived from stage, position and hash, is not a link, and has the recorded size and hash. A v2 receipt cannot name `local`; the provider and evidence source pair exactly. The replay of an added object, with or without a named anchor, refuses a receipt that belongs to another plan or does not show exactly the user references the job compares. |
| Stored keys | A binding key for the v2 receipt is written only when set, so every stored Qwen bundle and authorization keeps its digest. |
| Spend | A full plan uses one logical call. Observation-first uses two and can need a third for guarded box placement unless the editor handles placement. An ordinary Claude audit reserves `1 + claude.sdk_max_retries` attempts per logical call. Named edits fund the slots in their pinned manifest. Gemini charges one unit per audit call. The stage and window must cover the audit, and the job must also cover the planner and verifier. Rewrite projections include the shared demand in the day, key, window and manifest checks. Runtime caps still apply. |
| Capture | `requirement_planner.audit_failure_capture` (`enabled`, `directory` under `runs/`, `max_bytes`): a reply the contract refused is saved as `<provider>-<sha256>.json` with the closed `category:code` and a closed location vocabulary, never a value from the reply and never a credential. A write error is a label and never changes the audit outcome. `response_validation_failed` keeps its code and gains the specific diagnosis in a separate field. |
| Features | Editor-placed ADD, automatic count removal, placement planning, region re-plan and auto-reference placement receipts run on `local`, `claude` and `gemini` (tests: `test_cloud_audit_features.py`, both doubles). `openai` runs editor-placed ADD and placement planning (tests: `test_free_region_votes.py`, all four providers). |

## Reported gaps (not among the five features)

- The auto-reference inline and negation judges stay on the local VLM; Count verification and enhancement via Gemini remain list-only.
- A reviewed fork of a plan audited by Claude or Gemini is refused with the fixed reason `fork_parent_audit_provider_unsupported`.
- The verifier cannot cross-check that an edit-proposals call exists for a plan that violates a requirement (a trailing-call drop is itself a valid sequence); the plan digest and the gate bind the rest. Residual.
- No check of the audit capture directory against `claude.evidence_directory` or a job `vlm/` directory; the capture directory may not equal or nest the planner's capture directory.

## Two shared-provider fixes found by the feature tests

- `gemini_flash_lite_planner._project_provider_json_schema` now keeps `prefixItems` and turns an integer `const` into `minimum == maximum`; other non-string constants are still refused.
- `gemini_vlm_provider._reply_text` treats a reply text that cannot be UTF-8 encoded (a lone surrogate) as a bad text instead of raising `UnicodeEncodeError`.
