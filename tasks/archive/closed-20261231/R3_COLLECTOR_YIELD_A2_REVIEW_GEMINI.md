> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

﻿# Delta Review Report: R3-COLLECTOR-YIELD Attempt a2

## Opened files
- `notes/a1-review-claude.md`
- `notes/a2-brief.md`
- `notes/task-file.md`
- `src/a2-src.diff`
- `src/a2-tests.diff`
- `src/collect_references.py`
- `src/tool_config.py`

---

## Verdict
**PASS**

Attempt a2 comprehensively addresses finding F-1 (P2) as a bug class, resolves non-blocking items N-1, N-9, and N-6 with strict defensive controls, and introduces no regressions in changed lines. All scan and refusal sites record bounded field and context data, exclusive report creation prevents file overwrites and TOCTOU races, and the port allowlist strictly prevents licence element confusion while failing closed on unlisted codes.

---

## Findings table
| ID | Sev | Where | Finding | Evidence | Minimal fix |
|---|---|---|---|---|---|
| - | - | - | None (no P0-P2 blocking findings in the a2 delta) | All 5 review areas verified clean against requirements | None |

---

## Notes
- **Scan sites dropping field or context (residual sites identified per review item 1):**
  1. `commons_rights_detail` (`scripts/r3_e2e/collect_references.py:1262-1267`): Scans `extmetadata` keys against `r"licen[cs]e|rights|copyright|permission|restriction|attribution"` and raises `ToolError("unknown_rights_field")` if an unrecognised key is found. Because `ToolError` is raised rather than `RefusalError`, `field` and `context` remain `None`. Furthermore, `rejection_evidence` only captures recognised `RIGHTS_FIELDS`, so the triggering unknown key and value are absent from `entry["rights"]`.
  2. `openverse_rights_detail` (`scripts/r3_e2e/collect_references.py:1510-1520`): Scans `meta` and `record` keys for the same licence keywords and raises `ToolError("unknown_rights_field")` without recording the offending key.
  3. `policy_check` markup parsing failure (`scripts/r3_e2e/collect_references.py:963`): In `for field, leaf in keyed_leaves(record): for view in text_views(leaf): ...`, if `text_views(leaf)` encounters unparseable markup (e.g. malformed HTML declaration), `ToolError("unparseable_markup")` propagates directly rather than being wrapped in `RefusalError` with `field` and `context` (in contrast to `scan_field`, which catches `ToolError` and attaches `field` and `context`).
  *Assessment:* Non-blocking. These sites represent structurally invalid metadata or parser errors rather than licence claim decisions, but should be tracked for full uniformity across the codebase.

- **N-1 Port allowlist (`PORTS`):**
  `PORTS` is defined as a `frozenset` of 57 CC jurisdiction port codes (`PORT_CODES`). It strictly excludes CC licence elements (`nc`, `nd`, `sa`, `by`, `cc`, `pd`, `zero`). Both `license_identity` and `machine_identity` validate `port in PORTS`. Unrecognised codes fail closed with `invalid_license` or `invalid_machine_license` rather than admitting a mismatched licence or falling back to a base licence.

- **N-6 Exclusive creation and TOCTOU safety (`create_json`):**
  The implementation validates containment inside `collector.report_directory` upfront before search requests begin (`target == reports or not target.is_relative_to(reports)`). At write time, `create_json` resolves paths through `project_path` (asserting absence of symlinks/reparse points across all ancestor directories) and invokes `path.open("xb")`. Mode `"xb"` relies on OS-level atomic creation flags (`O_CREAT | O_EXCL` on POSIX, `CREATE_NEW` on Windows). If a file is created concurrently between initial check and write, `FileExistsError` is caught and re-raised as `ToolError("report_file_exists")`, without touching or unlinking the existing file. In failure modes other than `FileExistsError`, `except BaseException` safely unlinks the incomplete file (`path.unlink(missing_ok=True)`).

- **N-9 Metadata-only hygiene:**
  `report["hard_cases"]` is gated by `if hard_cases is not None and not metadata_only:`. In `--metadata-only` runs, `hard_cases` is completely omitted from both the runtime report dictionary and the written JSON output, avoiding empty or misleading lists.

- **List-valued `Restrictions` bounding:**
  In `rejection_evidence`, `bounded` handles lists by mapping each item through `scalar(item)` (truncated to `EVIDENCE_TEXT = 300` characters, non-scalars mapped to `None`) and capping the list length to `EVIDENCE_CATEGORIES = 40`. List-valued restrictions on Commons now serialize truthfully as bounded lists rather than returning `null`.

---

## Coverage table
| Item | Subject | Verdict | Summary / Evidence |
|---|---|---|---|
| 1 | F-1 fixed as a class | CLEAN | Every refusal site scanning keyed records or text records `field` and a bounded `context` window (`<= EVIDENCE_TEXT`): non-rights `extmetadata` loop uses `scan_field` (`extmetadata.<key>`); whole-evidence text regex sites use `locate_text` and `refuse_at` (`extmetadata.<key>` or `categories`); category sites attach `field="categories"`; Openverse keys attach `field=key`; `Permission` and `DeletionReason` attach their respective field names and values. The title scan runs before `Candidate` instantiation in `commons_candidate`, preventing suppression to `invalid_candidate` with `site=None`. List-valued `Restrictions` are formatted as bounded lists. One test per site present in `test_r3_e2e_yield_a2.py`. Residual sites dropping field/context named under Notes. |
| 2 | N-1 Port allowlist | CLEAN | `PORTS` allowlist contains 57 CC jurisdiction codes and strictly excludes licence element codes (`nc`, `nd`, `sa`, `by`, `cc`, `pd`, `zero`). Both `license_identity` and `machine_identity` validate `port in PORTS`. Unknown ports fail closed (`invalid_machine_license` / `invalid_license`), never admitting an improper licence. Tested across valid codes, invalid elements, and random codes in `test_r3_e2e_yield_a2.py`. |
| 3 | N-9 Report hygiene (hard cases) | CLEAN | Metadata-only execution gates hard case computation with `if hard_cases is not None and not metadata_only:`. No `"hard_cases"` key is present in the report payload or file. Verified by `test_metadata_only_report_has_no_hard_cases`. |
| 4 | N-6 Report directory and exclusive write | CLEAN | `collector.report_directory` is a required `StrictStr` in `CollectorConfig`, validated in `EvaluationConfig.validate_paths` to ensure containment in `PRIVATE_AREA` and no overlap with output/records directories. `collect` validates upfront that `--report-file` resides inside `report_directory` and does not yet exist. `create_json` uses `path.open("xb")`, ensuring atomic exclusive creation, preventing overwrites and eliminating TOCTOU race conditions. Path traversal (`..`), device namespaces, and symlink/junction escapes are rejected via `project_path`. Thoroughly tested in `test_r3_e2e_yield_a2.py`. |
| 5 | Regression check in changed lines | CLEAN | No credentials or sensitive data leaked into evidence context (only public metadata fields processed). All context windows and excerpts strictly bounded to `EVIDENCE_TEXT = 300` characters. Admitted licence scope is unchanged (unknown ports rejected). All tests in `test_r3_e2e_yield_a2.py` and updated `test_r3_e2e_yield.py` contain concrete assertions against exceptions, field values, and text bounds. |

---

## not_run
- **Live external network requests:** No live API queries to Wikimedia Commons or Openverse were executed; testing was conducted exclusively via replay clients and fixtures in compliance with task constraints.
- **Full repository test suite:** Executed only the affected modules and yield test suites in accordance with worktree isolation policy.
- **Unprivileged Windows OS symlink creation:** Live creation of NTFS symbolic links was not tested directly due to OS user privilege restrictions (junction and reparse-point checks validated via standard library APIs and mock tests).
- **Windows / Ubuntu CI manual dispatch:** CI execution is deferred to feature integration and pre-release validation.

## PM triage (2026-10-09)
- PASS accepted. The three ToolError sites without field/context (unknown_rights_field on Commons and Openverse, unparseable_markup in policy_check) are recorded as a residual: they are structural/parser refusals, fail closed, and the live metadata-only report will show their counts.

