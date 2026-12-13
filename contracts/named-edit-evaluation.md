# Named edit evaluation

Decisions 798 and 799. R-267, R-261. All files are UTF-8 JSON objects. Readers refuse unknown fields, duplicate keys and content outside their parser bounds. SHA-256 pins identify the bytes of the complete file. Paths use project-relative forward slashes.

| Schema | Fields |
|---|---|
| `claude-named-edit-manifest-v1` | `schema`, `authorizing_decision`, `window` (reader window, ledger path, budget digest), `slots` (arm, verification, planner, audit, readers), `jobs` (mode, arm, case ID, source digest, original-prompt digest, approval-document digest). |
| `named-edit-frozen-plan-v1` | `schema`, `case_id`, `source_sha256`, `prompt_sha256`, `manifest_sha256`, `plan_sha256`, planner provider and model IDs, `requirements`, `mandatory_ids`, `preservation_goals`, `count_source_references`. The FLUX verifier exports the inputs from its reviewed visual request. |
| `codex-edit-receipt-v1` | `schema`, `case_id`, `arm: codex`, `mode: edit`, `status: ok`, `source_sha256`, `original_prompt`, `candidate_sha256`, `width`, `height`. The PM approves the successful renderer receipt and PNG before registration. |
| `codex-edit-intake-v1` | `schema`, `manifest_sha256`, `rows`. Rows bind `case_id`, `source_sha256`, `prompt_sha256` and three `{path, sha256}` pins named `candidate`, `receipt`, and `plan`. |
| `codex-edit-diagnostic-v1` | Case and artifact digests, timing, judge provenance when available, and a diagnostic status. `attests` is always false. The record has no correction acceptance or technical preservation verdict. |

Each job binds the same case in exactly one of the pinned source approvals. The original prompt digest uses verbatim UTF-8. The named reader accepts the decision-794 offset timestamp and `codex-image-tool` origin. The decision-546 approval uses the UTC form. An edit row grants only its explicit arm. The wire accepts only source and candidate attachments for verification, and only the registered source attachment for audit (`audit` defaults to `0` when omitted for local audits, must be `0` on `codex`, and must be positive when `requirement_planner.audit_provider_id` is `claude`). A diagnostic with missing or incompatible frozen inputs defers.

The observation-first audit carries trusted requirement IDs, typed change kinds and dependency IDs. The edit proposal uses a single `action` enum that decodes into one scope and operation. A uniquely typed target must echo the bound `target_requirement_id`. The parser refuses contradictions without interpreting natural-language content.

The owned correction job details endpoint accepts `?version=2` and adds a `planning` object with status, job-ledger attribution and redacted audit reason codes. Omitted version returns the v1 document. Edit terminal and run rows copy the projected attribution and audit reasons alongside the terminal reason.
