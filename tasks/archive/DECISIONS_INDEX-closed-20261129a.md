# Decisions Index: closed rows 2026-11-29 (pending-marker triage)

Rows moved verbatim from the [live index](../DECISIONS_INDEX.md) after their evidence markers were updated. Decisions 624 and 750 are retired by decisions 625 and 761, respectively, in the live index.

<!-- manifest ids=365,466,497,542,624,636,637,644,750,734,707,593,561; sha256=15b45c71c9cccbfdca20c12be129cea76c8e3303e8b851a6c1ed5763a63c2a26 -->

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 365 | 2026-10-15 | Every paid API call (Claude Haiku, Gemini API, any priced provider) runs only after the user explicitly allows that run; earlier budgets (e.g … (condensed) applied: tasks/USER_STANDING_RULES.md | Remainder: no paid-call permission rule in CLAUDE.md or PM docs; [full](archive/DECISIONS_INDEX-pending-full-20261016.md) |
| 466 | 2026-10-22 | Cut orchestration waste, never gates. [full](archive/DECISIONS_INDEX-condensed-rows-20261108.md) | applied: tasks/PM_POLICY.md, AGENTS.md | PM_POLICY |
| 497 | 2026-10-23 | User references allowed in edits as a job-bound `user_supplied` class. [full](archive/DECISIONS_INDEX-condensed-rows-20261108.md) | applied: src/image_correction/user_supplied_references.py, src/image_correction/auto_reference_execution.py, tests/unit/test_user_supplied_references.py | feature E1b item 1 |
| 542 | 2026-10-30 | User "Các gợi ý của bạn ok nha" (`q-20261030-test-ui`, 1A-5A): test UI is requirement R-267. | applied: tasks/REQUIREMENTS.md | R3-TEST-UI |
| 624 | 2026-11-08 | Gemini dropped from the 623 audit; its parts (P2, P4, P8 process) run on GPT 6 Luna (codex-scout); superseded by 625. [full](archive/DECISIONS_INDEX-condensed-rows-20261121.md) | applied: tasks/DECISIONS_INDEX.md | ops |
| 636 | 2026-11-09 | quote not in digest: implement `max_resident_heavy_models`; `quality_generations_per_row` stays removed. | applied: src/image_correction/wp8_contracts.py, src/image_correction/wp8_evaluation.py | residency |
| 637 | 2026-11-09 | labels part B: registered claims get a required exact-NFC `noun_quote`; new `/3` set under `configs/evaluation/`. [full] | applied: configs/evaluation/count-verifier-set.example.json, tests/unit/test_count_noun_quote_637.py | labels |
| 644 | 2026-11-22 | "option A" (noun vs entity): a count claim's `noun_quote` may be more specific than the case `entity` (entity `cups`, claim "3 red cups", noun `red cups`); no equality rule. [full] | applied: tests/unit/test_count_noun_quote_637.py | count |
| 750 | 2026-11-27 | Q54 A (user picked "A: nâng lên 16"): agy probe cap for 2026-11-27 only is 16 turns (was 10), still <= 2 at once, a warning or 403 stops and asks, peer PMs coordinated per turn. | applied: tasks/DECISIONS_INDEX.md | 742, 710 |
| 734 | 2026-11-25 | Q41 A: `CALL_LIMIT_STORAGE_BOUND` (SQLite INTEGER max, `call_limits.py:21-23`, the stored form of an unlimited call limit) stays a protocol-bound literal; `_MAX_CALL_NUMBER` is deleted with no new key (bounded by `mixed_span_repair_max_calls`). | applied: src/image_correction/call_limits.py, src/image_correction/auto_reference_stage.py, src/image_correction/generation_pipeline_runtime.py | 731, 315 |
| 707 | 2026-11-24 | Q18 A, Q19 A: 5 model-answer codes escalate within budgets; 2 dead codes removed. [full] | applied: src/image_correction/prompt_enhancement.py, tests/unit/test_client_failure_codes.py | 456 |
| 593 | 2026-11-07 | Fable 5.1 iff Opus 5.5 cannot. | applied: tasks/PM_POLICY.md | ops |
| 561 | 2026-11-05 | V22 edit-verb flag; fold only flagged, on Images Edit jobs. [full](archive/DECISIONS_INDEX-applied-20261031b.md) | applied: src/image_correction/requirement_ledger.py, tests/unit/test_ledger_fold_marker.py | T-LEDGER-FOLD |

### Full-text sources

- 561 — [DECISIONS_INDEX-applied-20261031b.md](DECISIONS_INDEX-applied-20261031b.md)
- 466, 497 — [DECISIONS_INDEX-condensed-rows-20261108.md](DECISIONS_INDEX-condensed-rows-20261108.md)
- 624 — [DECISIONS_INDEX-condensed-rows-20261121.md](DECISIONS_INDEX-condensed-rows-20261121.md)
- 637, 644, 707 — [DECISIONS_INDEX-full-pending-20261124.md](DECISIONS_INDEX-full-pending-20261124.md)
- 365 — [DECISIONS_INDEX-pending-full-20261016.md](DECISIONS_INDEX-pending-full-20261016.md)

[full]: DECISIONS_INDEX-full-pending-20261124.md
