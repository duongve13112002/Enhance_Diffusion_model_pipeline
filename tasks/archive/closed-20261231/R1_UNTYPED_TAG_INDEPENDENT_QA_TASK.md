> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 untyped-tag recognition and coverage independent QA

## Task brief

- **Task name:** R1-UNTYPED-TAG-INDEPENDENT-QA.
- **Responsible role:** Primary PM acting as independent QA reviewer of the GPT-6 Sol implementation; PM did not edit the tag-gate runtime slice.
- **Task difficulty and assigned model:** Hard edge-case and fail-closed review; PM direct because the available additional agent threads remained `pending_init` and the user requested a prompt full-flow verdict.
- **Reasoning effort and reason:** High because recognizing tags in wire 0.5 changes which prompts may reach a paid editor and must not erase mandatory facts.
- **Objective:** Verify clear untyped-tag auto-detection and format-aware source/semantic coverage close the C06 false negative without weakening prose, typed tags, JSON/XML or ambiguous-input review paths.
- **Current status:** Sprint 5/6 `TESTING`; live C06 slot eleven ended planning review after Gemini's structurally valid five-requirement payload. User approved wire-0.5 clear-tag auto-detection and one further paid planner call only after repair/QA.
- **What was already done:** Read-only replay confirmed old 0.5 classifier labels C06 natural language; suffix cue labels `twilight_lighting` as event; current provider-authored gate rejects retained spans. Implementer owns [the scoped fix](R1_UNTYPED_TAG_COVERAGE_FIX_TASK.md).
- **Scope and affected files:** Read-only code/config/test review of `production_prompt_formats.py`, `prompts.py`, `requirement_ledger.py`, `requirement_planner.py`, relevant tests and developer configuration audit. Use test-owned CPU checks. Do not alter runtime; return P0–P2 findings for owner correction.
- **Expected output:** Evidence-backed pass/fail decision, hard-negative matrix, config-audit assessment and four-part handoff before any paid slot-twelve call.
- **Acceptance criteria:** Exact C06 tag offsets pass; every tag is separately bound; missing/changed/cross-tag/overbroad/double-counted sources fail; typed tags and schema 0.6 remain consistent; natural-language with commas is not silently classified; JSON/XML, Unicode, repeated tags, whitespace/delimiters, negation, count and prompt-injection-like segments fail closed where ambiguous. Old source parser/prompt revisions and approvals cannot be silently reused. Tests/static pass; no mock is presented as live quality.
- **Constraints and security cautions:** No real `.secrets/` access, provider/GPU/model call or real ledger mutation. Use `.venv`/project-local temp; avoid changing C06 source and old immutable evidence.
- **What must not be repeated:** No blanket `coverage_complete` override, generic keyword/tag whitelist, fabricated plan, source-pixel workaround or claim of E2E success.

### Configuration impact

None for read-only QA. Review the developer's protocol/parser-bound grammar and versioning against the prefilled Configuration impact and row-by-row audit; any new user-controlled threshold without schema/profile/override tests is a release blocker.

## Completion report

- **Work completed:** PM independently inspected the scoped parser, format router, ledger and planner paths and adversarial tests after the Sol implementation. Replayed the retained C06 four-token/five-binding shape without provider access. Ran a fresh five-module focused suite and the stable full Windows suite.
- **Result and evidence:** **PASS for scoped offline QA; no P0-P2 finding.** Focused suite: 128 passed. Full Windows suite: 2,582 passed, 17 skipped, one dependency deprecation warning, 85.14% total coverage (85% gate met). Ruff check/format, Flake8, strict mypy (116 source files), and `git diff --check` passed. C06 exact tag spans and five retained kinds pass source/semantic replay; missing/crossing/duplicate/wrong-kind/negation/count and malformed cases fail. No paid call, GPU, model, secret or real ledger mutation occurred in QA.
- **Important changes and reasons:** None to runtime by PM QA. Narrow automatic 0.5 tag recognition is versioned only for tag evidence and does not replace the prose, JSON or XML paths. The completed developer Configuration audit was reviewed with no new deployment/user-controlled setting in this slice.
- **Problems, risks and remaining work:** Code/fixture pass does not establish provider validity, image correctness, semantic completeness in arbitrary language, Linux CI or live multi-GPU behavior. One authorized fresh full Qwen-first C06 job remains; do not reuse the old incomplete job.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Wire-0.5 tag routing and exact-span coverage | Protocol/parser-bound; no user setting | At least two delimited atomic tags, parsed exact spans, one or more locally supported distinct kinds per tag | C06 and Unicode/typed/ambiguous fixtures; N022 documents grammar | 128 focused and full 2,582-pass suite include positive and hard-negative cases | Protocol/safety grammar; no new operational literal |
| Existing model/provider/device/budget settings | Existing validated profiles, unchanged by tag task | Profile and ledger validation retained | `configs/r1-gemini-planner-e2e.example.yaml` inspected separately | Full config/ledger suites included in 2,582-pass run; budget cap-12 audited by separate task | Configurable; no tag-task value |

## Handoff

- **Current status:** Scoped offline QA passed; Sprint 5/6 remain `TESTING`.
- **What was already done:** Clear-tag fix, C06 retained-binding replay, adversarial QA, full Windows coverage and static gates. Real planner ledger was not spent during QA.
- **What the next agent must do:** PM performs read-only source/artifact/ledger/route preflight and at most one fresh user-authorized Qwen-first C06 job; then reports exact stage and teardown.
- **What must not be repeated:** No old-job promotion, extra probe, manual plan, real secret inspection or false E2E claim.
