> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Review: R3-P3-FIXES (Count Attestation & Evidence-Binding)

- **Reviewer:** Gemini 3.8 Flash (High) (independent model family reviewer per brief)
- **Base / Scope:** `notes/delta.diff` (29 files, ~1000 lines) against workspace commit `90d3bd04`
- **External files outside workspace:** `.tmp/pm-state/reviews/R3_COUNT_ROUTES_2C_REVIEW_CLAUDE.md`, `.tmp/pm-state/reviews/cvq-a2-opus.md`, `tasks/DECISIONS_INDEX.md`, and standalone `tasks/R3_P3_FIXES_TASK.md` noted as **not checked** (the task definition was verified directly from `notes/delta.diff`).

---

## 1. Assessment of Brief Checks

1. **Copy Guard `entity_copy_v2`:**
   - **Letter folding:** `fold_letters` decomposes via NFKD, drops combining marks, casefolds (folding `ß` -> `ss`), and applies an explicit 30-character stroke/bar/ligature translation table (`_STROKE_AND_LIGATURE_FOLD`). Verified by `test_every_stroked_barred_or_ligature_latin_letter_of_the_covered_blocks_folds` scanning Latin Unicode blocks U+0000–02AF, 1D00–1DBF, 1E00–1EFF, 2C60–2C7F. Hypothesis tests confirm idempotence, zero lingering combining marks, and matching plain spellings across case and word boundaries.
   - **Fail-closed:** Untranslated concepts return `refusal="sam_concept_untranslated"` with no SAM call; `guarded_counts` returns `(None, None)` for non-English claims or suppresses count 0 to `None` for English claims to prevent zero-attestation; `sam_reading` returns `UNVERIFIABLE`.
   - **Route Identity & Refusal of v1:** `CONCEPT_COPY_RULE = "entity_copy_v2"` is embedded in route identity; reports with `"entity_copy_v1"` produce a route mismatch in `route_differences` and are rejected by `copy_guard_distance`.

2. **Startup Refusal for Uncomposed Readers:**
   - `CandidateCoordinator.__init__` enforces that if `settings.count_route not in ("vlm", "none")` and `automatic_count_pass == "count_verified"`, `count_reader` must be provided and its `route_kind` must match.
   - **Config sweep:** All committed configs (`configs/dev.yaml`, `configs/linux-h200.yaml`, etc.) specify `route: vlm` and `use: qualify_only` (or compose production readers via `_count_route_reader`). No committed profile fails to load.

3. **`rescored_from` Recheck & Pruned Sources:**
   - `_recheck_rescore_source` resolves source path within `REPORT_DIRECTORIES = {"runs"}`. If present, it verifies SHA-256 and ensures re-rescoring matches the report byte-for-byte (`again == report`).
   - **Pruned source behavior:** If absent, it returns cleanly, treating `rescored_from` as provenance. Does this open a false-pass path? The primary trust root remains the profile's `report_sha256` plus full recomputation of summary/verdict over `count-verifier-set/2`. A pruned source cannot silently alter row flags or verdicts, but it leaves historical call provenance unverified against the `/1` raw output. This is a known PM tradeoff pending user review; it does not bypass runtime candidate verification or allow false attestation of an unqualified candidate.

4. **Claude Source Counter:**
   - **Event loop safety:** `_run_coroutine` detects active loops via `asyncio.get_running_loop()` and immediately raises `ClaudeSetupError` before making any reservation or call.
   - **Call ID uniqueness:** Re-asks append deterministic `attempt-N` parts (`N` = count of earlier non-reused records in persisted evidence). Joined via `escalation_call_id` using null-delimited hashing.
   - **Worst-case reservation & double spend:** Every call routes through `_controller.complete`, reserving `1 + sdk_max_retries` under `max_calls_per_job`. Ledger call IDs are single-use; duplicate IDs or exhausted budgets fail closed.

5. **Child-Process Origin Pinning:**
   - `ManagedListener` in `scripts/r3_e2e/generate_count_sets.py` passes `child_origin_environment()`. The AST sweep in `test_process_origin.py` was extended to inspect `scripts/**/*.py` alongside `src/`, ensuring complete coverage.

6. **`report_bytes_bound` & Allowlist Predicates:**
   - `test_the_report_bound_grows_by_each_text_bytes_once_per_place_it_is_written` validates UTF-8 byte multiplicity (claim: 2, entity: 1, case_id/language: 1 + rows).
   - `test_an_agreement_needs_equal_observed_counts_of_two_satisfied_members` and `test_an_agreement_on_a_relative_row_needs_equal_source_counts` rigorously test count equality in both member orders.
   - `test_reader_admits_is_exactly_the_qualified_reader_without_escalation` checks all 576 parameter combinations, verifying escalation rejection.

7. **Evidence-Scope Manifest Pinning:**
   - `"count_source_counter.py"` added to all four top-scope manifests.
   - Guarded by `test_top_scopes_hash_the_count_route_modules_and_not_the_offline_sweep`, which pins all five count-route modules and excludes offline sweep modules. Bug class closed.

8. **Decision 315 / Configuration Audit:**
   - No hardcoded deployment constants or unclassified literals. Fold table, rule revisions, and call ID prefixes are protocol-bound; in-loop checks and path bounds are safety-bound; thresholds are configurable.

---

## 2. Findings

- **P0–P2:** None. No blocking defects or false-attestation vulnerabilities identified.
- **P3 (Informational / Architectural Note):**
  - *File/Line:* `src/image_correction/count_qualification.py:2014` (`_recheck_rescore_source`)
  - *Observation:* If a `/1` report is deleted from `runs/`, a rescored report with `rescored_from` cannot re-verify its original raw readings. As logged in `implementation-notes.md`, this is an accepted PM decision pending user review to prevent stranding valid reports upon log cleanup.

---

## 3. Review Coverage Table

| Dimension | Scope / Target | Assessment | Evidence |
|---|---|---|---|
| Copy Guard | `sam_count_route.py` (`entity_copy_v2`, `fold_letters`) | Clean | 30-char fold table; scan of 4 Latin blocks; Hypothesis properties |
| Route Identity | `count_qualification.py` (`CONCEPT_COPY_RULE`) | Clean | Refuses v1 reports; verified via `route_differences` |
| Startup Refusal | `candidate_coordinator.py` (`CandidateCoordinator`) | Clean | Fail-closed `ValueError` on missing reader; 0 committed profiles broken |
| Rescore Verification | `count_qualification.py` (`_recheck_rescore_source`) | Clean | Strict equality check when source present; pruned source non-blocking |
| Claude Source Counter | `count_source_counter.py` (`ClaudeSourceCounter`) | Clean | In-loop `ClaudeSetupError`; `attempt-N` uniqueness; ledger worst-case cap |
| Process Origin | `generate_count_sets.py`, `test_process_origin.py` | Clean | `child_origin_environment()` merged; AST sweep covers `scripts/` |
| Byte Bounds | `count_qualification.py` (`report_bytes_bound`) | Clean | Multiplicity test validates UTF-8 bytes per write occurrence |
| Allowlist Testing | `test_sam_count_attestation.py`, `test_count_qualification.py` | Clean | 576-case escalation matrix; member order & relative SOURCE equality tests |
| Manifest Scopes | `flux2_private_http`, `gemini_smoke`, `served`, `qwen21` | Clean | `count_source_counter.py` added; new pin test guards all top scopes |
| Config Audit (D315)| All touched modules | Clean | Complete classification; no unclassified literals or defects |

---

## 4. Verdict

**ACCEPT**

The implementation correctly resolves all targeted findings across their respective bug classes without introducing regressions, unhandled edge cases, or false-pass pathways in count verification attestation and evidence binding.
