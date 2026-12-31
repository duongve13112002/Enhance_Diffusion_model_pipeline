> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX2 review (single pass, decision 112)

Reviewer: fresh, read-only (Opus 5.5). Target: `fe05912d` against `57b8f71d`, worktree `r3-ci-fix2`. Verdict: **ACCEPT** (no P0-P2; four P3 notes, nonblocking).

## Step 0 (read-only role, decision 336)

- Unknowns: CPython 3.12.15 parser behaviour (not installed; G12 reasoned only); Ubuntu-only ids (G5, G12, G15c) not runnable here; G15d root cause unknown.
- Questions: none blocking (Q1-Q5 already settled by the PM in the task file).
- Plan / finish line: read the task file and the full diff; AST-check that G9 only adds `encoding="utf-8"`; read the four code fixes against their callees; run the 65 ids plus every touched test file once through the limiter; at most 3 mutants; write this file.

## Evidence

- Recall: `recall.py build` (164 docs indexed), search on marked-section refusal: no prior decision beyond the task file.
- Import origin: `image_correction` from `<worktree>/src`, `.venv` Python 3.12.10.
- One pytest run through `test_slot.py` (`-n 2`, `-p no:cacheprovider`, `-o pythonpath=<worktree>/src`, basetemp/TEMP under `.tmp/r3-ci-fix2-review/`), args = 65 CI ids + 38 touched test files (`git diff --name-only -- tests/unit`) + `test_sqlite_driver.py`, `test_process_origin.py`, `test_r3_precision_a2_fix1.py`, `tools/agent-workflow/tests/test_tool_guard.py`: **7124 passed, 10 skipped, rc 0** (454 s). Skips: symlink permission (`test_r3_e2e_yield.py:1429`), 8x `test_r3_precision_a2_fix1.py:100` (integrated source+venv), 1x `:346` (embedding has no editor wire). None is new in this diff.
- G9 AST check (`.tmp/r3-ci-fix2-review/ast_cmp.py`, removed): after stripping `encoding="utf-8"` keywords, `test_r3_e2e_a2/_a3/_a3_followup/_collector_a7/_yield/_yield_a2/_yield_a4/_yield_a5` are AST-identical to `57b8f71d`; the other codemod files differ only in the G3/G10/G11/G12/G13/G14 hunks read below. 123 keywords added (120 codemod + 3 in new test code).
- `ruff format --check tools/agent-workflow/tests/test_tool_guard.py`: `1 file already formatted`; the hunk only re-wraps tuple `N1-7` and moves its comment after `),` (same five values).
- Probe (`probe_marked.py`, removed) on 3.12.10: `<![foo[ x ]]>` raises `AssertionError: unknown status keyword 'foo'`; `a <![CDATA[ x ]]> b` and `<![if !supportLists]>x<![endif]>` are **accepted** (reported through `unknown_decl`).
- Stdlib read (3.12.10 `html/parser.py:256-273`, `_markupbase.py:141-160`): the only `AssertionError` reachable from `HTMLParser.feed` input is `parse_marked_section` (`<![`); `parse_declaration`/doctype subsets are not called by `HTMLParser`. So the `<![` pre-check covers the whole 3.12.10 refusal set.

## Reviewer mutants (scratch copy of src/tests/prompts/configs/contracts/scripts + pyproject, `-n 0`, focused tests; baseline 4 passed)

| Id | Mutant | Result |
| --- | --- | --- |
| R1 | `budget_remaining` drops the `role == "verification"` filter | killed (`assert 1 == 2`) |
| R2 | `flux_stage` env order swapped (`{**child_origin_environment(), **os.environ}`) | killed, but only because the parent `PYTHONPATH` text (forward slashes) differs from `str(package_root())`; see P3-2 |
| R3 | `load_config` drops the guard and calls the strict `configure_language_data_root(root)` | killed by `test_load_config_never_replaces_a_configured_language_root` |

## Findings

**P3-1 (comment accuracy / undocumented widening), reproduced.** `scripts/r3_e2e/collect_references.py:143-145` and `tests/unit/test_r3_e2e_a4.py:497-499` say 3.12.10 "raises AssertionError from _markupbase" for a marked-section opener. Probe: 3.12.10 accepts `<![CDATA[ x ]]>` and `<![if ...]>`/`<![endif]>` (content reached the markup view via `unknown_decl`); only unknown keywords raise. The new rule therefore also refuses values 3.12.10 admitted, including Commons values whose escaped `&lt;![if ...]&gt;` decodes into `<![if` in `text_views`. Expected: the fail-closed widening is the approved Q5 design and matches the CDATA over-refusal precedent (`tests/unit/test_reviewed_ledger_attempt6.py:61`), so behaviour is acceptable; the comments and task file should state it. Impact: possible yield loss, no safety loss. Minimal fix: reword both comments ("unknown keywords raise on 3.12.10, CDATA and conditional sections were accepted; every `<![` is now refused") and record the widening in the task file / implementation notes.

**P3-2 (test sensitivity), reproduced/reasoned.** `tests/unit/test_r3_a0_scripts.py:654-688` does not set a conflicting parent environment. R2 (parent environment overriding the pins) was killed only by the slash form of this run's `PYTHONPATH`; in a parent with no `PYTHONPATH`/`PARENT_PACKAGE_ROOT` (reasoned: e.g. a CI step relying on the `pyproject` `pythonpath`), the swap yields the same dict and survives. Minimal fix: `monkeypatch.setenv("PYTHONPATH", "<other>")` and `monkeypatch.setenv(PARENT_PACKAGE_ROOT, "<other>")` before calling `flux_stage`.

**P3-3 (report fidelity), reasoned.** `scripts/r3_a0/planner_only.py:51-62`: with a profile that has no `claude` block, `ledger_counts` now returns `{}` even when the `--claude-ledger` file exists with rows (before: the real counts). `calls_between` stays 0 either way and no Claude call is possible without the block, so the local-route guard is not weakened; but `ledger_counts_before/after` in the report read as "empty ledger" rather than "not read". Minimal fix: return/report an explicit "not read: profile has no claude block" marker (for example `None` in the report) instead of `{}`, or keep as is and say so in the report schema.

**P3-4 (task-file count).** `tasks/R3_CI_FIX2_TASK.md:22` says `test_missing_object_placement` (12); the CI list has 11 (1 + 10 round-trip ids), so the group counts sum to 66, not 65. Every id is still covered (table below).

## Coverage

| Dimension | Result |
| --- | --- |
| 65 CI ids | All mapped: G1 10, G2 12, G3 15, G4 12 (11 + 1), G5-G11 1 each, G12 2, G13 1, G14 1, G15a 1, G15b 1, G15c 2, G15d 1 = 65. 63 pass locally; G15c 2 skipped by the test itself (fixture fix verified by reading `precision_entrypoint_probe.py:243` against `editor_worker` launch keys, same key as the passing G15b test); G15d passes locally, unchanged, not reproduced (no weakening) |
| No weakened assertion (G1-G8, G15a-c) | Clean. Each cites its contract commit; G1 asserts the removed key is absent and keeps the required-key refusal; G3 selects by `GenerationPipelineSettings.model_fields` (registry base model in `generation_registry.py:490`; the full block model `config.py:7901` extends it, no aliases); G6 matches `editor_capacity_wire` (`editor_service.py:1234`) and the driver's own `- {"residency"}` check (`images_edit_qualification.py:2041`); G7 adds the accept-4 assertion and keeps refuse-5; G8 reader is fixed-argv `text=True` without `input` (`gpu_preflight.py:187-194`); G15a same domain, health check on |
| New skips (G4) | Only schema `gpu-preflight-profile/1` and the collector example by name. `RuntimeSettings` is `extra="forbid"` (`config.py:497`, `:7980`), so a real runtime profile cannot carry `schema:` and cannot be hidden |
| G2 doubles | `preflight_gate_passes` is the labelled double of `tests/unit/gpu_preflight_support.py:1`; the real gate stays tested elsewhere |
| G9 | Only `encoding="utf-8"` (AST check above) |
| G10 | Synthetic 60 rows; `sha256` and `expected_count` computed from the written bytes; `E2E_PROMPTS.json` not tracked (`git ls-files` empty) |
| G11 | Guarded by `language_data_root_configured()`; never replaces (R3 killed); `_if_present` on a missing root only drops a root that was not configured anyway (`language_tables.py:367-389`); fresh-process test passes |
| G12 | Fail-closed regardless of parser; covers decoded layers in `text_views`; siblings `_PermissionAudit`/`_TemplateAudit` already fail closed on comments/declarations, so a bogus-comment reading cannot admit there; P3-1 |
| G13 | `SqliteDriver(settings.sqlite_policy()).connect(f"{uri}?mode=ro", uri=True, timeout=busy/1000)` (`claude_call_ledger.py:1006-1028`); absent file returns `{}` without connecting; no `sqlite3` import left in `scripts/`/`src` except `correction_jobs.py` (allowed); `test_sqlite_driver.py` exception list unchanged; spy test proves `mode=ro` and a refused write; R1 killed |
| G14 | `env={**os.environ, **child_origin_environment()}` pins `PYTHONPATH` and `PARENT_PACKAGE_ROOT` (`process_origin.py:35-39`); sweep passes; P3-2 |
| Security / secrets | No secret, credential or network path touched |
| Configuration audit | Rows match the code; no new user choice; ledger timeout/policy come from the profile |
| Lifecycle / cleanup | Fake Popen only; fresh-process test bounded by `timeout=60`; no process left by me |
| Docs | Task file only (lean delivery); P3-1, P3-4 |

## not_run

- Ubuntu / Python 3.12.15 cases (G5, G12, G15c): not available locally; reasoned.
- `ruff check`, `mypy`, `flake8`: author and PM ran them; no concrete suspicion (decision 111).

Scratch (`.tmp/r3-ci-fix2-review/` scripts, basetemp, scratch copy) removed; `run1.txt` kept as the cited run log.
