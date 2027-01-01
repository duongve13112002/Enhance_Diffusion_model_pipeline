> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Windows Extended-Drive Path Containment Fix

## Task brief

- **Task name:** R1-PM-WINDOWS-EXTENDED-PATH.
- **Responsible role:** PM/developer; bounded local correction.
- **Task difficulty and assigned model:** Small, direct PM work; no agent delegation.
- **Reasoning effort and reason:** Medium; preserve security semantics across two equivalent Windows path spellings.
- **Objective:** Stop false project-root escape rejection when Windows resolves a contained drive path using the `\\?\D:\...` namespace spelling while the same root is represented as `D:\...`.
- **Current status:** A real concurrent artifact-bootstrap test intermittently fails with `ProjectPathError`; captured traceback identifies the two equivalent path spellings at `resolve_project_path`.
- **What was already done:** The bootstrap test exception was exposed without changing runtime; one traced failure points to `.tmp/model-bootstrap` under the same project root. Existing path traversal and symlink/junction escape policies remain required.
- **Scope and affected files:** `src/image_correction/paths.py`, path and artifact-bootstrap tests, this brief, implementation plan, status and test report. No model/provider code.
- **Expected output:** Normalize only equivalent Windows drive namespace spelling for containment/drive comparison, keep real-path escape rejection, and prove concurrent bootstrap and prefix/path-adversarial behavior.
- **Acceptance criteria:** `\\?\D:\root\child` and `D:\root\child` compare as the same real location; foreign drives, device namespaces, UNC escapes, traversal and symlink/junction escapes still fail. Windows focused repeats, full suite/coverage and Windows/Ubuntu CI pass.
- **Constraints and security cautions:** Never broaden containment by string prefix matching; canonicalize only the well-defined drive-letter extended prefix after real resolution. No filesystem outside project writes, secrets, downloads or GPU use.
- **What must not be repeated:** Do not dismiss the error as test flakiness or change the 85% coverage gate.

### Configuration impact

None: this changes the interpretation of an operating-system path namespace alias, not any user-selected root, model, path, cache, resource, concurrency or lifecycle setting. Existing project-local path settings and approved-directory validation remain unchanged. The namespace pattern is a safety/protocol invariant, not a configurable deployment choice. The example profiles require no new field; the test must exercise equivalent and rejected spellings.

## Completion report

- **Work completed:** Added a drive-letter-only extended namespace comparison helper and used it in foreign-drive and resolved containment checks. The resolved real path is returned unchanged; traversal, approved-directory and real target checks remain in place. Added equivalent-drive, other-drive, UNC/device namespace and real Windows resolver tests. Kept exception traceback diagnostics in the concurrent bootstrap regression.
- **Result and evidence:** Focused path/bootstrap/probe tests passed 32 with one expected Windows symlink-permission skip. The formerly failing two-thread artifact-bootstrap test passed 40 consecutive Windows repetitions after the fix. The final full Windows suite passed 2,320 tests/16 expected skips/one upstream warning at exact 85.056283% branch-aware coverage; the separately targeted coverage report passed 85.056283%. Full Ruff check/format, Flake8, strict mypy on 109 source files, compileall and pip check passed. Commit `11c98a8` was pushed; [Actions run `35840657909`](https://github.com/duongve13112002/Enhance_Diffusion_model_pipeline/actions/runs/35840657909) passed Windows/Ubuntu Python and both frontend jobs.
- **Important changes and reasons:** Only `\\?\<letter>:\` is treated as the same drive spelling as `<letter>:\`; broad `\\?\` stripping would conflate device/UNC namespaces and is deliberately rejected. This repairs a real Windows API spelling race without weakening containment.
- **Problems, risks and remaining work:** The observed bootstrap exception was intermittent; repetitions plus the cross-platform CI pass reduce but do not eliminate all concurrency risk. The first separate coverage command accidentally read the unrelated default `.coverage` and failed; rerunning with the aggregate's explicit project-local `COVERAGE_FILE` passed, without changing the test result or threshold.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Windows extended-drive alias in root containment | No new configuration; existing project root and artifact paths in `ProjectPaths`/profile remain authoritative | Normalize only `\\?\<ASCII letter>:\` for comparison after real `Path.resolve`; retain resolved target and approved-directory checks | All existing project-local profiles unchanged | `test_extended_drive_alias_does_not_normalize_other_device_namespaces`, `test_windows_extended_drive_alias_stays_within_real_project_root`, concurrent bootstrap 40 repeated passes | Safety-bound OS namespace syntax; not a deployment default |
| Non-drive device, UNC, foreign drive and traversal rejection | Existing `resolve_project_path` safety policy | Narrow helper leaves other prefixes unchanged; foreign drive and real-target containment still reject | All profiles unchanged | Existing traversal/foreign-drive/symlink tests plus new device/UNC/other-drive assertions | Safety-bound |

## Handoff

- **Current status:** DONE for the bounded path fix; local and cross-platform CPU/contract gates pass.
- **What was already done:** Root cause traced, narrow path comparison implemented, adversarial tests, 40 concurrency repetitions, full Windows aggregate, static checks, commit/push and four-job CI passed.
- **What the next agent must do:** Continue Sprint 5 reference quality/service gates; no path-fix work remains unless new evidence appears.
- **What must not be repeated:** Do not disable real-path containment or weaken global coverage.
