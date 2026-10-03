# R2 planner binding live fix (WP10 phase B blocker)

## Assignment

- **Host, model, effort:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high; tier 2, attempt 1 (with Codex, decision 135).
- **Difficulty:** medium-hard. The change is in the planner contract and the structured-output path, and it is not high-risk under AGENTS.md section 13.
- **Review:** Gemini 3.8 Flash high (ordinary work under decision 135), reporting all findings in a single pass (decisions 112, 130 and 138).
- **Worktree:** `.tmp/worktrees/pbfix-20261004`, branch `pbfix-20261004`, base `main` at the time of creation.

## Problem (evidence from phase B, 2026-10-04)

- WP10 created three fresh jobs on the tags-mug prompt with the current `configs/dev.yaml`. All three ended `needs_review` / `planner_incomplete`.
- Qwen3.5-2B (llama.cpp, `thinking: false`, 211 completion tokens, `finish_reason: stop`) returned the same 581-byte response on both the normal and the repair attempt (SHA-256 `0fd844de…`).
- That response failed `payload_validation` with code `planner_binding_kind` (`src/image_correction/requirement_ledger.py`, `RequirementPlannerPayload.validate_bindings`): an item whose kind is not in `_DEPENDENT_KINDS` carries `depends_on`.
- **Source:** the per-call evidence is `runs/wp10-final/vlm-evidence/*/requirement_*.json`. The planning evidence is the `planning_evidence-*.blob` files under `runs/wp10-final/store/corrections/r2-wp10-final-20261004-a/`. The response text was not persisted; only its hash was.
- **History:** the same prompt produced a four-row plan on 2026-09-28, before the decision 106.3 binding change (`3510eb4`, "Add explicit planner attribute-to-entity bindings"). That change's own record says that real tokenizer, grammar and live-model checks were `not_run`.

## Objective

Make the real planner path able to produce a valid payload under the binding contract, without weakening the contract.

## Required behaviour

1. **Root cause first.** Inspect the exact JSON schema or grammar that the planner request sends to the llama.cpp OpenAI-compatible endpoint (`response_format` or the equivalent), the planner prompt (V11) and the repair prompt. Record:
   - whether the structured-output schema lets `depends_on` appear on every kind;
   - why the repair attempt reproduced identical bytes, for example because the repair input does not carry the specific error, or because of deterministic decoding with an identical effective prompt.
2. **Fail-closed invariant:** a payload that binds from a non-dependent kind stays invalid. Never silently drop, rewrite or reinterpret model-provided bindings.
   - Fix this at the source:
     - make the structured-output schema kind-discriminated, so that `depends_on` is only admissible on dependent kinds (verify that the llama.cpp JSON-schema-to-grammar conversion in the pinned runtime supports the construct you use; record the evidence and version, or choose a supported construct);
     - make the prompt state the rule clearly;
     - make the repair attempt carry the precise, fixed-label validation code, so it is not a byte-identical retry.
   - Keep the Gemini planner projection consistent with the change.
3. **Siblings (decision 130):** sweep every binding validator code (`planner_binding_version`, `_duplicate`, `_self`, `_range`, `_cycle`, `_kind`, `_target_kind`, `_segment`). For each one, state whether the structured-output schema can prevent it. Where it cannot, state whether the repair message names it.
   - Add a tracked test table.
   - Add a Hypothesis property test: for every payload accepted by the generated schema shape, the binding validator never raises `planner_binding_kind`. Also cover any other code that the schema now prevents.
4. **Compatibility:**
   - Payload v2 and v3 behaviour, the wire version, WP13 producer and scorer support, and frozen gold stay correct.
   - If a contract or wire version must change, explain why and update `contracts/` and its README.
5. **Hash-scope impact:** list which bound evidence scopes in `configs/dev.yaml` and in the WP10 or WP13 manifests include the files you change. Prefer a change that stays outside the editor report scopes that phase A just requalified. If a phase A editor scope is touched, say so explicitly.

## Constraints

- Use the canonical project `.venv` interpreter read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert that `image_correction` is imported from the worktree.
- Keep scratch under the worktree `.tmp/`; delete it before handoff except for the cited reports.
- No GPU, no model load, no network and no provider call. The PM runs the live check afterwards.
- No installs. No commit, push or broad `git status` in the main checkout. Never touch `.secrets/`.
- At most 2 pytest workers. Run only the delta tests: planner, ledger, the Qwen client, the Gemini planner projection, WP13 producer and scorer, and the contract tests that touch the payload. Do not run the full suite.
- Targeted mutation testing: 3-10 mutants on the changed lines only (decision 110).
- Run ruff check, ruff format check, flake8 and mypy on the changed files.

## Configuration impact

- **Expected:** none. The planner schema, prompt and repair text are protocol-bound contract artifacts, not user settings.
- If you add or change any configurable value (for example a repair or structured-output toggle), it must:
  - live in validated `config.py` settings;
  - appear in `configs/dev.yaml`, `configs/linux-h200.yaml` and the examples;
  - have a non-default override test.
- If there is none, write `None` with the concrete reason.

## Required handoff

Append "Attempt 1" to this file. Include:
- the root cause, with evidence;
- the diff summary;
- the sibling sweep table;
- the tests and mutants, with the commands and results;
- the hash-scope impact;
- the Configuration audit, with every retained literal classified;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do** and **What must not be repeated**.

Write a one-page copy to `.tmp/pbfix-final.md` in the worktree.
