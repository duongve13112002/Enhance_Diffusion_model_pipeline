> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# P3 Qwen early preflight: independent QA

## Task brief

- **Task name:** Independent review of the frozen Qwen early-preflight candidate.
- **Responsible role:** Independent QA; PM owns acceptance and source integration.
- **Task difficulty and assigned model:** Hard, GPT-6 Sol (`gpt-6-sol`).
- **Reasoning effort and reason:** High; exact prompt/geometry parity, evidence identity and single-use authorization cross several trust boundaries.
- **Preloaded skills:** Before review, read `.claude/skills/config-audit/SKILL.md` and `.claude/skills/handoff-report/SKILL.md` completely, plus repository rules, lessons and this template.
- **Objective:** Find reproducible defects before the combined GPU qualification, without treating author tests or matching JSON as behavioral proof.
- **Current status:** Assigned to fresh independent GPT-6 Sol/high in `.tmp/worktrees/qwen21-preflight-qa-20260928`, branch `codex/qwen21-preflight-qa`, base `490978c170a146ec1d374744c8fa7145a095c3b6`. PM verified all 40 candidate file hashes match author and QA copies; canonical manifest is `.tmp/pm-continuation/qwen-p3-candidate.json`, copied into QA's `.tmp/review/candidate-manifest.json`. Approved processor/tokenizer metadata and shared interpreter source/TMP checks are ready. Separate B3 changes are not part of this candidate.
- **What was already done:** FLUX accepted at `ec1e31c` with independent QA and canonical Windows checks. PM supplied Qwen design and seven-row Configuration impact in `R2_QWEN21_PREFLIGHT_TASK.md`; N047 records the existing pinned algorithm. No live Qwen qualification accompanies this candidate.
- **Scope and affected files:** Review every candidate source/config/profile/test/doc change plus relevant callers. Focus on the shared CPU counter/descriptor, review creation, selected-route registration and import, predispatch, listener admission, evidence validation, real sent-image geometry and exact import closures. Read installed pinned source only as needed to compare the factored existing algorithm. Do not edit candidate runtime/config/tests.
- **Expected output:** READY or NOT READY with severity-ranked actionable findings, exact file:line and independently runnable reproductions, actual test commands/results, candidate hashes, Configuration audit and four-part handoff. Write QA-owned report/probes only under the assigned checkout's `.tmp/review/`, and the completion section of this task brief.
- **Acceptance criteria:** The test matrix below, no remaining reproducible release blocker and complete configuration audit. READY is only CPU/source acceptance; GPU, remote runtime and visual acceptance remain separate gates.
- **Constraints and security cautions:** Shared canonical `.venv` read-only; own source/temp/cache and explicit import origins. No installs, external network, secrets, weights, GPU/cloud, model/service launches, held-out planner content, historical evidence mutation, authorization reuse, commits, merges, pushes or subagents. Never modify author source to make a probe pass; mutations use separately copied source with asserted origins.
- **What must not be repeated:** No FLUX 512 limit applied to Qwen, guessed template, text-only condition estimate, hidden default, stale evidence acceptance, managed-to-external inference or claim that preflight fit proves a useful edit.

### Configuration impact

No reviewer configuration change is authorized. Audit the author's seven affected behaviors: managed/descriptor `max_prompt_tokens`; `condition_resolution` and pinned position properties; Qwen-aware `prompt_tokenizer_path` and exact processor manifest; existing `edit_instruction_v06`/`max_prompt_characters`; preservation `max_resolution`/size multiple and ordered-reference geometry; v6 provider/runtime/model/evidence identity; concurrency-safe CPU counter initialization with unchanged service limits/lifecycle. The source of truth, affected profiles and required override/failure evidence are the tables in the implementation brief. Missing rows, material defaults, ignored values or unsupported external mapping block acceptance.

## Independent test matrix

1. Compare final V06 instruction and source-first ordered conditions at review, selected registration/import, predispatch and listener. Exercise native/no-mask/composite route variants actually supported, real source/reference dimensions and non-default downscale. Refuse unsupported variants explicitly; do not manufacture SAM output to count.
2. Use the approved real tokenizer for Unicode and literal tags/JSON/XML text, reserved controls and instruction-cap equality/overflow. Verify system-prefix drop and full position accounting against the existing pinned implementation; target-frame boundary 8191/8192 and changed condition resolution must be independently covered. Clearly label fake-counter control-flow tests.
3. Exercise actual registration and durable import, asserting no authorization side effect on a selected unfit Qwen route even if a different route fits. Exercise predispatch and assert no provider call. Preserve old stale-review/rights/registry refusal behavior.
4. Test every new descriptor field omission/mismatch, changed/missing tokenizer bytes, unsafe paths, wrong family/runtime/algorithm, old Qwen evidence and route/listener configuration disagreement. Validate FLUX v5 and non-Qwen v4 still follow their original rules. External runtime identity is not inferred from a name.
   The SGLang Qwen example is explicitly an unqualified, noncomposable setup template until its algorithm is verified. Check that its precise refusal is tested and documented, rather than weakening validation or inventing a managed descriptor to keep an example green.
5. Prove concurrent first-use counting is safe and deterministic with bounded failure handling; no correction import of GPU frameworks and no retained worker/service. Verify source-based import-closure manifests include new transitive dependencies exactly.
6. Kill copied-source mutants for early review, selected registration/import, predispatch, identity binding and geometry/position accounting. Assert the exact mutated module path before each probe and state when redundant guards change the expected failure rather than claiming a stronger result.
7. Inspect row-by-row Configuration audit and non-default/failure tests, explicit example profiles, backward-compatibility decisions and stale-evidence inventory. Run focused regression tests and scoped static checks; PM later runs canonical full suite/coverage. Do not call unchanged/unrun checks passed.

## Completion report and Configuration audit

Pending exact-candidate assignment. Report work, results, important findings/reasons, risks and remaining gates. Include the implementation brief's operational rows with validator/profile/actual override or failure evidence and exactly one permitted retained-literal classification; record unresolved rows as defects.

## Handoff

- **Current status:** QA brief prepared; candidate not frozen or reviewed yet.
- **What was already done:** PM designed the task and supplied the relevant configuration/algorithm evidence.
- **What the next agent must do:** Review the exact PM-frozen bytes and run independent adversarial CPU evidence in a separate checkout.
- **What must not be repeated:** Do not modify the candidate, create approvals, rebind historical runs or start GPU qualification.
