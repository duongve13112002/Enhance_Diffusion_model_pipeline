> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-BATCH-TEST-REPAIR review (Claude)

Reviewer `opus-test-repair-rev` (Claude Opus 5.5, effort high), fresh, read-only. Scope `git diff a1eba7ec HEAD` (HEAD `f8bd14ec`, 18 files). R-255; decisions 111/112.

## Step 0

- **Unknowns (ranked):** (1) whether any changed assertion is weaker than its predecessor; (2) whether the schema-allowlist skip in `test_vlm_diagnostic_config` can hide a runtime profile; (3) whether the probe double's `declaration=None` matches the real gpu-lease/2 composition contract; (4) whether the inventory rows match real code sites; (5) whether the `src` changes alter any outcome beyond message text or depth bounding.
- **Questions:** none blocking (read-only role; continue).
- **Plan:** read the src and test diffs; check each against the code it exercises; run the touched test files through `test_slot.py` (`-n 2`); run up to 3 mutants on a scratch copy; write findings, coverage and verdict.
- **Finish check:** this file has findings with evidence, a coverage table and an ACCEPT/RETURN verdict; `.tmp/rev/` deleted.

## Findings

No P0-P2 finding.

| # | Severity | Bug class | File:line | Evidence | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P3 (nonblocking) | assertion precision | `tests/unit/test_b3_cluster_smoke.py:3224-3236` | reasoned: the old `request_deadline_seconds` variant matched the loader's exact text `segmentation must declare request_deadline_seconds explicitly` (`config.py:10675`). The new test only checks that the field name appears in `str(error) + str(cause)`. Both refusal paths still name the field, and both variants still require `ConfigurationError`. | The refusal is still proven; only the wording pin is looser. | Optional: match `declare <field> explicitly\|missing: <field>` per parameter. |

## Checks by brief item

1. **`src/`:** `_undeclared_settings` changes message text only. The validators keep the same `Mapping` guard, the same invariant-key difference and the same refuse/accept outcome. It adds no `Literal`, no default and no cap (decision 315 clean). The four `loads_bounded(..., max_depth=MAX_STORED_JSON_DEPTH)` sites reuse the existing bound. `loads_bounded` forwards `object_pairs_hook`/`parse_constant` (`json_depth.py:84-89`). Callers map the error: `load_source_report` catches `ValueError` (the parent of `JsonDepthError`); `_read_json` lists `JsonDepthError`; `read_dump` maps to `DumpError` (test-proven). `seal_file` raises `JsonDepthError` before any write, and the test checks that the file is unchanged.
2. **Tests:** no assertion was removed, and no skip or xfail was added. The cluster-smoke "omitted uses default" test became an omission refusal (stricter, decision 315) plus a declared-null test that keeps the old lease/overlay body. `test_fix282_bounds` pins the new message with `missing: max_edit_rounds`. Every depth-inventory row matches a real site: `automatic_review.py:704/747`, `gpu_preflight_profile.py:142-153`, `editor_worker_protocol.py:132` `_read_body`, `correction_review_operator.py:351` `_prior_count_sources`. The closed-inventory test passes. The reader row `count_route_reading.py read -> _read` is a real name collision (`:359-380`). The module's only `auto_reference_*` import is a word list.
3. **`vlm_diagnostic_config` sweep:** no false negative is possible. `RuntimeSettings` is `extra="forbid"` (`config.py:485`) and has no `schema` field, and nothing in `src` strips `schema`. A runtime profile that declares `schema: sam-count-sweep-profile/1` or `gpu-preflight-profile/1` therefore cannot load, so it cannot be a valid profile hidden by the skip. The allowlist matches exact values, and other schemas are still swept. Only 11 files declare these two schemas (10 preflight + 1 sweep). `swept >= 25` now counts the files actually checked, which is stricter than the old pre-skip `len(profiles)`.
4. **Probe double `declaration`:** the real compositions declare `declaration: GpuLeaseManager | None = None` (`embedding_server.py:173`, `knowledge_server.py:99`), and the `finally` retracts only when the value is non-None (`embedding_server.py:655`, `knowledge_server.py:364`). `None` is the real no-lease value, so the double matches.
5. **Environment:** canonical `.venv`; `PYTHONPATH` and `-o pythonpath` set to the worktree `src` with forward slashes; import origin asserted (worktree `src`); `ANTHROPIC_*` stripped (verified empty); basetemp and TEMP/TMP under `.tmp/rev/`; every run went through `test_slot.py` with `-n 2`.

## Commands and results

| Check | Result |
|---|---|
| 12 touched files (`vlm_diagnostic_config`, `json_depth`, `auto_reference_reader_inventory`, `language_tables`, `sam_count_dump`, `fix282_bounds`, `r3_precision_fix1`, `dino_service`, `b3_tls_qualifier`, `b3_correction_setup`, `b3_cluster_smoke`, `text_encoding_guard`), `-n 2` | 1042 passed, 4 skipped (symlink/platform) |
| `test_r3_precision_a2_fix1.py`, `test_r3_precision_a2_followup.py`, `-n 2` | 117 passed, 9 skipped (8 canonical-root children by design, 1 editor-wire) |
| Scratch baseline (`test_sam_count_dump`, `test_language_tables`) | 132 passed, 2 skipped |
| R1 `_read_json` bound +1 (off-by-one) | killed by `test_a_table_nested_past_the_stored_bound_is_refused_before_parsing` |
| R2 `seal_file` back to `json.loads` | killed (same test) |
| R3 `_parse_line` bound +1 (off-by-one) | killed by `test_a_dump_line_or_source_report_nested_past_the_stored_bound_is_refused_before_parsing` |

`not_run`:
- ruff, mypy and flake8: there was no concrete suspicion (decision 111), and the author ran them.
- The 8 canonical-root precision children: skipped by design outside the main checkout.
- Hypothesis explore: no grammar or parser logic changed.

## Coverage

| Dimension | Status |
|---|---|
| Correctness of src fixes | clean |
| Edge/failure paths (depth boundary, error mapping, no write on refusal) | clean (mutants R1-R3 killed) |
| Test weakening / refusal loss / skips | clean; F1 P3 only |
| Inventory rows vs code | clean |
| Sweep false-negative risk | clean (extra=forbid argument) |
| Double vs real contract | clean |
| Decision 315 / configuration audit | clean; no setting added |
| Security/secrets | clean; `.secrets/` not touched |
| Lifecycle/cleanup | `.tmp/rev/` deleted. I left `.tmp/precision-probe/` (empty) and `.tmp/tests/` in place: they belong to the test fixtures or predate this review. |
| Docs | task record consistent with code; it says the merge is "staged, not committed", but HEAD `f8bd14ec` is the merge commit, so that line is stale (P3) |

## Verdict

**ACCEPT.** There are no P0-P2 findings. The two P3 notes (F1, and the stale "staged" line in the task record) do not block.
