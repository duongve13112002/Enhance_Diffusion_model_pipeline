> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 FLUX Attempt 3 independent QA

## Task brief

- **Task name:** Fresh independent QA of Sol Attempt 3.
- **Responsible role:** Independent QA; PM integrates only accepted bytes.
- **Task difficulty and assigned model:** Hard, Codex GPT-6 Sol (`gpt-6-sol`).
- **Reasoning effort and reason:** High; reviewed associations, authorization timing and configured bounds must agree on every FLUX projection.
- **Preloaded skills:** No applicable project skill package is exposed in Codex. Follow AGENTS.md, LESSONS_LEARNED.md and this task's explicit configuration/handoff gates.
- **Objective:** Verify both QA2 repairs and earlier Attempt 2 guards; return READY/NOT READY with runnable evidence and limitations.
- **Current status:** PM dispatch will identify the final candidate manifest. Implementation is in a different checkout. Review source read-only; do not repair findings yourself.
- **What was already done:** QA2 reproduced reference edit/requirement association loss and a configured character cap enforced too late. The user then approved sharing the canonical project `.venv` read-only, removing the missing-wheel test obstacle without granting network access. The author must provide tests, copied-source mutation evidence and a row-by-row audit.
- **Scope and affected files:** Three repaired runtime paths (`flux_reference_prompt.py`, `correction_production.py`, `openai_images_correction_route.py`), their callers/configuration, affected tests and supporting audit. The wider inherited Attempt 2 remains within regression scope; do not re-audit unrelated project history or protected held-out fixtures. Write only test-owned probes/results under the assigned checkout's `.tmp/`.
- **Expected output:** `.tmp/review/flux-budget-qa3.md`: severity/file:line/reproduction for each finding, exact tested candidate identity, tests/not_run, audit assessment, source/evidence invalidation and four-part handoff.
- **Acceptance criteria:** Requirement association swaps change final reference text; A/B reference projection parity holds for native-mask/no-mask and ordered references; all interacting character/token bounds are enforced before review/selected registration/import/predispatch without registry/network side effects on refusal. Exact character equality passes; one-character overflow fails. Mixed-route review cannot authorize an unfit selected FLUX route. Missing/tokenizer-mismatched identities and previous marker/guidance/coverage failures remain fail-closed. Tests and mutation proofs must exercise actual candidate code, not copied fake guards.
- **Constraints and security cautions:** Shared canonical `.venv` is dependency-only and read-only by explicit user choice. Working directory, source `PYTHONPATH`, cache/temp/output belong to the assigned QA checkout. Assert import origin for `image_correction`, production modules and mutation copies; disable user site packages and bytecode writes into shared dependencies. No package install, network, cloud, GPU, model acquisition, secret access, main or implementation-checkout writes, commit, push, authorization replay, held-out inspection or evidence rebinding.
- **What must not be repeated:** Do not call fake token counts real-tokenizer evidence, source tracing executed registration, protocol success visual success, or old source-bound reports current qualification. Do not count the author's tests as independent execution.

### Configuration impact

None introduced by this read-only task. Review the Attempt 3 audit rows for existing `max_prompt_characters`, exact `flux_prompt_contract.max_tokens`/tokenizer identity, `prompt_projection`, ordered reference/preservation semantics and compiler safety/protocol constants. Require explicit source/profile mapping, exact-boundary/non-default/failure tests and one literal classification per row. A missing row or ignored field blocks acceptance.

## Completion report

**READY for PM integration**, from fresh GPT-6 Sol/high independent QA. Report: `.tmp/worktrees/flux-budget-qa2-20260928/.tmp/review/flux-budget-qa3.md`; exact candidate manifest: `.tmp/pm-continuation/qa3-candidate.json`. All six source/test and six documentation hashes matched; the row-by-row configuration audit was accepted. No P1/P2/P3 source finding remained.

Independent results: 35 focused tests, five closure/adapter tests and four no-mask A/B parity probes passed. Removing the per-edit association killed its regression (1/1); removing the early character comparison killed compact and reference regressions (2/2), with exact mutation import origins asserted. Scoped Ruff/format, Flake8 and mypy passed. Canonical full suite, GPU/served/cloud/visual and Linux gates were not run by QA3.

PM subsequently integrated exact accepted source/test bytes and added durable no-mask parity as a test-only parametrization. QA3 reviewed that diff read-only and found no weakening; canonical test SHA-256 is `aa207edf9251e05804b5113cdd33d1fa633149f02fe6ed57443648fc8d540065`. Runtime source hashes remain unchanged. PM's 29-test budget-file pass and full-repository static gates are attributed to PM, not QA. The full canonical suite is still a separate integration gate.

### Configuration audit

The report reviews the character ceiling, token ceiling, project-local tokenizer path, artifact/template identity, projection/association, early/selected-route/predispatch guards, fixed preservation guidance and parser bound. Each maps to the implementation audit, explicit profile and non-default/failure evidence; no new or hidden operational default was found. No runtime setting was changed by QA.

## Handoff

- **Current status:** Independent QA3 complete, READY for source integration; PM full suite is running after integration.
- **What was already done:** Exact candidate hashes, audit and focused source/tests/mutations reviewed; the PM test-only no-mask addition reviewed separately.
- **What the next agent must do:** Complete canonical integration tests, record Git delivery, then implement the approved Qwen preflight before any combined GPU qualification.
- **What must not be repeated:** No self-approval, source mixing, unauthorized network/model work or false test/quality claims.
