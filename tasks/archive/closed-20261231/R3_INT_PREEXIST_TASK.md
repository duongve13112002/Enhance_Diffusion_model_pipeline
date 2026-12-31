> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-INT-PREEXIST attempt 1

Developer and QA `sonnet-preexist3` (Claude Sonnet 5.5, medium). Branch `r3-int-preexist-20261010` on INT `ac07c7cb`. Brief: the 42 failures listed in `tasks/R3_INT_GENPIPE_FIX.md`.

## Task brief

- **Research required before code:** None. Project-owned test and parser repair; every claim below is source-verified in this repository (no external API).
- **Configuration impact:** None. No setting, schema or profile changes. The only production edit is the strictness of a harness parser (`wp8_live_io.parse_job_receipt`) for three optional wire fields the server already serializes.

## Completion report

- **Work completed:** root cause per group; groups 1, 3, 4 fixed; group 2 blocked (product defect in a hash-scoped module, not stale evidence).
- **Result:** 39 of 42 pass; 3 are strict-xfail `blocked: requalification`.

### Root causes

| Group | Tests | Root cause | Introduced by | Fix |
|---|---|---|---|---|
| 1 | `test_qwen_condition_size.py` (37) | Stale tests, not a lost production hand-off. `torch_precision_ownership` (called in `qwen21_editor.py` compute) needs an owned process policy; production gets it from process startup (`initialize_owned_torch_precision`). Test modules that use torch doubles are listed in `tests/conftest.py::labelled_precision_unit_ownership`; this file was not. Two further stale causes were hidden behind it: (a) the comparison ProcessDouble models two arms (A, B) as two processes but kept A's owner across arms; (b) `provenance` gained the nested model `execution_precision`, so the test's `json.dumps` of raw `getattr` values failed. | `41fe0186` (R3-PREC a2 fix round 1) added the ownership call in the Qwen editor; the test file never got the labelled owner | Added the file to the conftest list; `ProcessDouble.close` ends the virtual process's owner (test-only); expected bytes use `model_dump(mode="json")` values |
| 2 | `test_b3_tls_qualifier.py` (3) | Not stale evidence: the tests build their own evidence in `tmp_path`. Real product defect (R3-PREEXISTING Finding A): the qualifier records `edit_evidence_projection()` for a FLUX listener (no `images_generations`), but `validate_loopback_external_served_report` parses it as a full `LocalEditorSettings`, whose `require_explicit_profile` demands `images_generations` ("FLUX listener must declare images_generations explicitly"). | `c2305c03` (R3-FLUX2-GEN a1) | Turn 1 held it (**not fixed**, strict xfail); **fixed in turn 2**, see Turn 2. The fix edits `images_edit_served_evidence.py`, which is in the hash scopes of `flux2_private_http`, `gemini_reference_smoke` and `qwen21_qualification`; editing it invalidates committed evidence and needs the requalifying batch. The 3 cases are strict xfail with the reason `blocked: requalification` |
| 3 | `test_r3_semantic_attestation.py::...never_completes_a_placement_child` (1) | Stale test. Production now refuses a person-attested placement fork under an automatic profile (`AUTOMATIC_REVIEWED_FORK_UNAVAILABLE`, `correction_review_operator.py:1622`, `:2668`; covered by `test_automatic_mint.py::test_the_operator_refuses_a_reviewed_fork_under_an_automatic_profile`). The test expected the fork to succeed and pause. In this fixture the parent has no frozen mode, so the refusal fires after the claim and the child is settled `failed/placement_fork_failed` (fail-closed, never completes) | `f9b4af1c` (R3-AUTO-MODE a2) | Test now asserts the refusal, its cause code and the child settled FAILED (never reaches review) |
| 4 | `test_wp8_live_io.py::test_parity_constants_equal_the_server_code` (1) | Real client defect, wider than the brief: `CorrectionJobReceipt` has three optional fields, `effective_preservation_mode`, `preservation_mode_source`, `candidate_review_mode` (`correction_jobs_api.py:97-106`, serialized unless None, populated from the job: `correction_jobs.py:308-310`, `candidate_coordinator.py:788-790`). `parse_job_receipt` required the exact 7-key set, so it would refuse a real server receipt carrying any of them (`job receipt fields differ from the protocol`). Constants were not just un-updated | `671924b2` / `2bc5ad45` / `f9b4af1c` added the fields | `_RECEIPT_OPTIONAL_VALUES` in `wp8_live_io.py`: optional keys accepted only with allowed values; required keys unchanged; parity test compares required plus optional. Regression: `test_job_receipt_parser_accepts_the_optional_mode_fields` and three drift cases |

### Checks

| Check | Result |
|---|---|
| `test_qwen_condition_size.py` | 120 passed |
| `test_wp8_live_io.py` | 110 passed |
| `test_r3_semantic_attestation.py` | 244 passed |
| `test_evidence_hash_scopes.py` (unchanged, `PYTHONPATH` set) | 82 passed (a first run without `PYTHONPATH` failed one subprocess probe with `KeyError: 'PYTHONPATH'`, a runner omission, passes when set) |
| `test_b3_tls_qualifier.py` after the xfail edit, three affected tests | 23 passed, 3 xfailed (strict, reason `blocked: requalification`) |
| `test_b3_tls_qualifier.py` full file (before the xfail edit) | 3 failed, 81 passed (204 s), exactly the three Finding A cases; a first run under concurrent load showed 2 extra failures (qwen route) that pass alone and did not recur: unexplained contention flake, `not_run` to diagnose |
| `ruff format --check` | `6 files already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy src/image_correction/wp8_live_io.py` | `Success: no issues found in 1 source file` |

### Notes for the PM

- Turn 1 held group 2 as strict xfail; turn 2 (PM decision 252, in-scope content changes allowed) fixed it, see Turn 2.
- Sibling sweep for group 4: other `model_fields` parity checks over the receipt are limited to this one test; `JobReceipt` (harness dataclass) intentionally does not carry the optional fields (unused by the harness).
- Mutants: not run (changed lines are tests and a small parser; the new drift cases act as the focused checks). `not_run`: GPU, live and full-suite runs.

## Handoff

- **Current status:** all four groups fixed; no xfails left. Turn-1 files are staged, turn-2 changes unstaged (the PM stages and commits).
- **What was already done:** diagnosis with commits; fixes in `src/image_correction/wp8_live_io.py`, `tests/conftest.py`, `tests/unit/test_qwen_condition_size.py`, `tests/unit/test_r3_semantic_attestation.py`, `tests/unit/test_wp8_live_io.py`, `tests/unit/test_b3_tls_qualifier.py`.
- **What the next agent must do:** the PM requalifies the touched scopes once after code freeze (`config.py` and `images_edit_served_evidence.py` content changed, scope membership did not).
- **What must not be repeated:** do not regenerate or edit evidence; do not treat group 1 as lost production ownership (it is test setup); do not relax the automatic-mode fork refusal.

## Turn 2

### Group 2 fix (B3, Finding A)

- **Root cause:** the qualifier records `edit_evidence_projection()` (no `images_generations`, `flux_global_edit`, `reference_generation`; `EDIT_EVIDENCE_EXCLUDED_POLICIES`) so edit-evidence bytes stay stable. `validate_loopback_external_served_report` re-parsed it as a full `LocalEditorSettings`, whose before-validator (FLUX needs `images_generations`) and after-validator (managed FLUX needs both policies) refuse a projection. Introduced by `c2305c03`.
- **Fix (recorded evidence unchanged, no value invented):** `config.py` gains `EDIT_EVIDENCE_PROJECTION_CONTEXT`. Only under that Pydantic validation context, `require_explicit_profile` exempts the excluded policies from the "declare every setting" check and `validate_generation_listener` skips its policy cross-checks when both policies are absent (no subject). Every other setting is still required; a present policy is still validated; outside the context behaviour is unchanged (fail-closed). `images_edit_served_evidence.py` passes the context at its one parse site. The unset policies stay `None`; no consumer on that path reads them (checked: `validate_served_report`, `_require_served_configuration`, `editor_service_config_from_settings`, `managed_listener_budget`, `slot_gpu_leases_from_settings`).
- **Scope:** content of `images_edit_served_evidence.py` and `config.py` changed (one requalification, PM decision 252); no scope list changed; `tests/unit/test_evidence_hash_scopes.py` unchanged and passing.
- **Tests:** the 3 xfails and their helper are removed. `test_correction_serve_composition_enforces_b3_report` asserts a specific cause per change (`REFUSAL_CAUSES`), so a blanket refusal fails. The FLUX ca/key/mode/service_id/base_url cases used to refuse with "listener settings are invalid" for every change; they now refuse with their own producer-identity cause. New in `test_config.py`: `test_recorded_flux_listener_projection_parses_only_in_projection_context` (refused without the context, parses with it, round-trips, policies stay `None`) and `test_recorded_flux_listener_projection_still_requires_every_other_setting`.

### Configuration audit

| Value | Configuration path | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `EDIT_EVIDENCE_PROJECTION_CONTEXT = "edit_evidence_projection"` | none (Pydantic context key, not a setting) | exact equality in two validators | n/a | the two new `test_config.py` tests, `enforces_b3_report` | protocol-bound |
| `_RECEIPT_OPTIONAL_VALUES` (`wp8_live_io.py`: `effective_preservation_mode` {semantic, pixel_exact}, `preservation_mode_source` {request, deployment_default}, `candidate_review_mode` {automatic, always_review, policy_selectable}) | none (server wire schema, not a setting) | membership and `isinstance(str)` check in `parse_job_receipt` | n/a | `test_parity_constants_equal_the_server_code` (names and values vs server `Literal`s), `test_job_receipt_parser_accepts_the_optional_mode_fields`, non-string refusal tests | protocol-bound (PM row at integration, Gemini F1) |

No deployment setting, profile or example changed.

### Commands

All through `test_slot.py`, with `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` set to the worktree `src`, basetemp/TEMP/TMP under `.tmp/preexist`.

- `pytest -q tests/unit/test_b3_tls_qualifier.py`, three times in sequence: 84 passed each (214 s, 203 s, 206 s).
- `pytest -q -n 2 tests/unit/test_evidence_hash_scopes.py tests/unit/test_images_edit_served_evidence.py tests/unit/test_config.py tests/unit/test_wp8_live_io.py tests/unit/test_images_edit_qualification.py tests/unit/test_flux2_generation.py`: 668 passed.
- `ruff format --check` (5 changed files): already formatted. `ruff check`: All checks passed. `mypy` on `config.py`, `images_edit_served_evidence.py`, `wp8_live_io.py`: no issues.

### Mutants (decision 110)

Run on a copied tree (allowlist `src tests prompts configs contracts scripts tasks`, plus pyproject and requirements files), focused file, `-x`, one worker. The scratch runner was removed. All killed.

| # | Mutant | Focused test | Result |
|---|---|---|---|
| M1 | wp8: accept extra receipt keys | `test_wp8_live_io.py` | killed |
| M2 | wp8: accept missing required keys | `test_wp8_live_io.py` | killed |
| M3 | wp8: skip the optional value check | `test_wp8_live_io.py` | killed |
| M4 | wp8: add `manual` to the allowed review modes | `test_wp8_live_io.py` | killed |
| M5 | config: projection still requires the excluded policies | `test_config.py` | killed |
| M6 | config: projection skips the missing-setting refusal | `test_config.py` | killed |
| M7 | config: projection branch always on | `test_config.py` | killed |
| M8 | config: after-validator skips whenever the context is set | `test_config.py` | ~~killed~~ survived (corrected in attempt 2) |
| M9 | served evidence: drop `context=` | `test_b3_tls_qualifier.py -k enforces_b3_report` | killed (first attempt errored on a requirements file missing from the copy, a harness gap; rerun after copying it) |
| M10 | config: after-validator never skips | `test_config.py` | killed |

### Qwen-route failures seen under load

`not reproduced (3 runs)`. Seen once in turn 1 while other test commands ran: `test_correction_serve_composition_enforces_b3_report[ca-qwen-image-2048-images-edit]` and `test_normal_external_consumer_refuses_unchanged_b3_evidence[qwen-image-2048-images-edit]` (errors: "service TLS files are unavailable", "artifact manifest could not be loaded safely", "configured editor package identity is unavailable"). Three sequential whole-file runs gave 84 passed each. No further retry. Cause unproven; likely transient contention.

### not_run

GPU, live and full-suite runs; mutants beyond the ten; requalification itself (PM, after code freeze).

### Turn-2 handoff

- **Current status:** done; turn-2 changes unstaged.
- **What was already done:** the fix, the tests, the ten mutants, the flake check.
- **What the next agent must do:** requalify the touched scopes once after code freeze.
- **What must not be repeated:** the three B3 runs and the mutants; do not reintroduce xfails or defaults for the excluded policies.

## Attempt 2 (test gaps from both reviews; tests only, no production change)

### Changes

| Item | Tests added | Where |
|---|---|---|
| A. A present policy under `EDIT_EVIDENCE_PROJECTION_CONTEXT` | `test_projection_context_refuses_one_present_flux_policy[images_generations]` and `[flux_global_edit]` assert "managed FLUX requires explicit FLUX generation and global edit objects"; `test_projection_context_refuses_an_enabled_reference_generation_alone` asserts "reference generation requires an enabled generation" (a disabled `reference_generation` is not coupled to the other two, so it is not refused); `test_projection_context_outcome_follows_the_policy_coupling` (Hypothesis, derandomized, all 8 present/absent combinations): accepted exactly when generation and global edit are both present or both absent, the parsed policies are present exactly as given, and with all three present the result equals full validation without the context | `tests/unit/test_config.py` |
| B. wp8 `isinstance` guard | `test_job_receipt_parser_refuses_a_non_string_optional_mode`: for each of the 3 optional fields, list, dict, int, `None`, bool and empty string are refused with `WP8LiveError` naming the field | `tests/unit/test_wp8_live_io.py` |
| C. Parity of values | `test_parity_constants_equal_the_server_code` now also compares each `_RECEIPT_OPTIONAL_VALUES` set with the `Literal` values of the matching `CorrectionJobReceipt` field | `tests/unit/test_wp8_live_io.py` |

### Commands

Through `test_slot.py`, `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = worktree `src`, basetemp/TEMP/TMP under `.tmp/pre2`.

- `pytest -q tests/unit/test_config.py tests/unit/test_wp8_live_io.py -k "projection or receipt or parity"`: 46 passed.
- `ruff format` / `ruff check` on both test files: unchanged / All checks passed.

### Mutant ledger (corrected)

Copied tree (allowlist plus pyproject and requirements), focused tests, `-x`.

| # | Mutant | Focused tests | Result |
|---|---|---|---|
| M8 (survived the attempt-1 tests) | after-validator skips whenever the context is set | `test_config.py -k projection` | killed now |
| R1 (Opus) | `gen is None and global_edit is None` -> `or` | `test_config.py -k projection` | killed now |
| R2 (Opus) | drop the `isinstance(..., str)` guard | `test_wp8_live_io.py` | killed now |
| N1 | skip the coupling when only generation is absent | `test_config.py -k projection` | killed |
| N2 | skip the coupling when only global edit is absent | `test_config.py -k projection` | killed |
| N3 | `isinstance` guard also accepts `list` | `test_wp8_live_io.py` | killed |
| N4 | drop `semantic` from the allowed effective modes | `test_wp8_live_io.py` | killed |
| N5 | add `env` to the allowed preservation sources | `test_wp8_live_io.py` | killed |

Correction to the turn-2 ledger: M8 was recorded as killed, but the turn-2 tests contained no case with a present policy under the context, so M8 survived them. The other turn-2 entries stand.

### Handoff

- **Current status:** items A, B, C done; changes unstaged.
- **What was already done:** the tests above, the mutant re-runs.
- **What the next agent must do:** the PM adds the `_RECEIPT_OPTIONAL_VALUES` audit row and the requalification note wording at integration, then requalifies once after code freeze.
- **What must not be repeated:** the eight mutants; the flake stays `not reproduced (3 runs)`.
- **not_run:** full suite, B3 file (no production or B3 test change in this attempt), GPU and live runs.

## PM integration note

- The B3 fix changes `config.py` and `images_edit_served_evidence.py` content, so every evidence scope that hashes them (the five qualified top scopes plus the `config.py`-hashing embedding and Gemini smoke scopes) is requalified in the final GPU batch (decision 252). Scope membership is unchanged.
