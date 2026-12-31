> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282: bring the editing and generation pipelines in line with decisions 278-282

Owner: PM. User go-ahead (2026-10-12): "ok bắt đầu, gộp GPU nha". Sources: decisions 278-282 (`tasks/DECISIONS_INDEX.md`) and three audits: [R3_DECISION_AUDIT_TASK](R3_DECISION_AUDIT_TASK.md) (D1-D8), [R3_AUDIT_EDIT_TASK](R3_AUDIT_EDIT_TASK.md), [R3_AUDIT_GEN_TASK](R3_AUDIT_GEN_TASK.md). Requirements: R-050, R-195, R-216, R-221, R-225, R-226, R-239, R-165; CLAUDE.md sections 5, 8, 10.

## User rules this work implements (quotes in decisions 278-282)

1. **No product caps on quantities (278).** Only named capability, feasibility or protocol limits refuse a request; paid budgets stay.
2. **Many images:** use the backend's own batching (largest measured batch per call); the rest are queued and never refused. "mấy BE như SGlang với vllm cho generate nhiều ảnh cùng lúc mà sao cần phải làm tuần tự ta" (281a, 282a).
3. **Multi-kind ADD:** two config modes, default one pass that adds all kinds in one edit, the other sequential. A missing kind is retried alone in the next round and the present kinds are kept (282b).
4. **Edit rounds:** a config maximum, default 2. A round is edit, verify, then re-edit the missing part with the same editor. Editor fallback is a separate configured list, FLUX.2 only on dev (280, 282c).
5. **ADD semantics:**
   - "add 3 apples" means 3 more.
   - An unquantified "add apples": the VLM picks a natural count, with no hard bound; the chosen count is recorded.
   - "add a second mug": exactly 1 existing adds 1; more than 1 adds nothing; 0 goes to review (282e).
6. **Multilingual ADD, all languages:** the VLM reads the original text with the image in one call. A digit cross-check runs over all numeral systems, plus final verification. The English closed grammar no longer decides (282d). Research the VLM's documented language coverage first.
7. **Negation in generation:** the VLM decides, not word suffixes (`-less`, `-free`, `remov`, `drop`) (282g, R-050, R-239).
8. **Reference retrieval:** multilingual, after research on the embedding model's language coverage (282g).

## Work split (separate worktrees and branches; each owns its files)

| Item | Owner | Source finding |
|---|---|---|
| Rounds = same-editor re-edit, config max default 2; separate editor fallback list; dev = FLUX.2 only; request `max_edit_rounds` actually used | A (editing) | AUDIT-EDIT P2, 280, 282c |
| Multi-kind ADD one-pass and sequential modes; retry missing kind | A | D2, 282b |
| ADD count semantics (more, VLM-chosen, ordinal rule) | A | 282e, R-195 |
| Multilingual ADD (VLM reads original + image; digit cross-check across numeral systems) | A | 282d |
| VLM placement chunking beyond 64 boxes | A | D4 |
| Plural candidates up to the SAM protocol bound or chunked | A | D5 |
| Keep/forbidden limit by VLM context size, not count 16 | A | D6 |
| Reference-image default follows route capability | A | D7 |
| H200 SDXL `deterministic_composite` (203a); drop `allow_partial_result`; `docs/editors.md:294` | A | AUDIT-EDIT |
| n by backend batching + queue, no `n_exceeds_profile_limit` refusal; batch size from measured per-backend config | B (generation) | D1, 282a |
| Images Edit `n` > 1 through backend batch or loop (endpoint) | B | D3 |
| Negation decided by the VLM in the keyword gate | B | AUDIT-GEN F1 |
| Retrieval multilingual (scripts/languages), research-gated | B | AUDIT-GEN F2 |
| AUTO-ADD 273 values marked provisional (configs, note) | A | D8 |
| REQUIREMENTS parity row; explicit H200 `correction` block | B | AUDIT-GEN F4, F5 |
| Live batch-size measurement script (dev FLUX; SGLang later) | B | 282a |

Shared files (`config.py`, `configs/*.yaml`, `docs/`): each owner edits only its own sections. The PM merges A, then B, and resolves conflicts. The e2e driver and the HTTP client belong to R3-CORRECT-HTTP; B does not edit them.

## Process

1. **Pre-mortem first** (Gemini, decision 130). The attack-class catalogue lands in `.tmp/agy-work/fix282-premortem-g/out/premortem.md`; A and B turn it into tracked attempt-1 tests.
2. **Research before code** (section 3 gate), with notes in `docs/note/`:
   - VLM language coverage and numeral systems;
   - embedding model language coverage;
   - FLUX.2 Klein batch generation and the SGLang/vLLM-Omni `n` fields.
3. **QA:** an Opus plus Gemini single-pass review of each branch. Delta re-review only.
4. **One combined FLUX-only GPU round on dev after the merge:**
   - requalify the affected FLUX routes;
   - embedding;
   - batch measurement;
   - index build and activation;
   - e2e arms A and B, plus correction-on;
   - Gemini smoke (at most 4 calls).
5. **One CI run, then the R3 merge to main (260).**
6. **Two Fable 5.1 end-to-end flow audits** (282h).
