> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-P3-FIXES: accumulated nonblocking review findings (R-256, R-073)

- **Task name:** R3-P3-FIXES. **Role:** `sonnet-p3-fixes`, implementer (Claude Sonnet 5.5, effort high). **Worktree:** `.tmp/worktrees/r3-p3-fixes`, branch `r3-p3-fixes-20261014`, base `e3f804c1`. Nothing is committed (the brief footer forbids `.git` writes; the brief's "commit locally" conflicts with it, so the conservative reading holds and the PM commits).
- **Preloaded skills:** none.
- **Objective:** fix nine deferred P3 findings at their bug class and record the sibling forms checked.
- **Research required before code:** none beyond the table below (project-owned code and the Unicode database of the project interpreter; no external API).

## Findings: fix, bug class, siblings checked

| # | Finding | Fix | Bug class and siblings checked |
|---|---|---|---|
| 1 | copy guard did not fold stroke and ligature letters | `entity_copy_v2`: `fold_letters` (NFKD, strip marks, casefold, explicit 30-letter table) in `sam_count_route.py`; tests incl. a name scan of four Latin blocks and 3 Hypothesis properties | Class: letters that NFKD does not decompose. Siblings: `ß`, `ſ` (casefold), `ĳ`/ligature compatibility forms (NFKD), `ǣ ǽ ǿ` (NFKD reaches the table letters); both directions and upper case tested. Not covered, documented: Latin Extended-D (`ꝁ`), non-Latin scripts. The rule name is in the route identity: a sam or agreement route that attests needs a new or rescored report (no stored report embeds `entity_copy_v1`) |
| 2 | agreement equality and `reader_admits` escalation untested | `test_an_agreement_needs_equal_observed_counts_of_two_satisfied_members` (both member orders, counts 2/3/1) and `test_an_agreement_on_a_relative_row_needs_equal_source_counts` (forged SOURCE count 3/4, SAM first; found by mutant M3 surviving, see below); `test_reader_admits_is_exactly_the_qualified_reader_without_escalation` (576 cases) | Class: unguarded conjuncts of an allowlist predicate. Siblings: relative `source` equality (M3 below), provider, model, revision, kind and counter in the same predicate are in the 576 cases |
| 3 | coordinator accepted a sam or agreement attest without a reader | `CandidateCoordinator.__init__` raises a setup `ValueError` for any route outside vlm/none that attests (`count_verified`) without `count_reader`; the reader/route mismatch refusal stays | Class: a configured attest that can silently never attest. Siblings: claude (already refused, message now shared), sam, agreement; `qualify_only` and vlm/none compose without a reader (tested). Production passes the reader (`correction_production._count_route_reader`). Two old tests assumed the silent G17: `test_a_report_of_another_route_kind_never_attests` moved to the reader tests (sam, agreement with a composed reader and a vlm qualification) |
| 4 | `rescored_from` source not re-checked | `_recheck_rescore_source` in `verified_route`: while the source file exists under `runs/`, re-load it (digest) and recompute the rescoring; refuse on a changed file, a failing source or rows that differ. A missing file keeps today's behaviour (provenance only) | Class: a bound provenance link trusted without re-verification. Siblings: path outside `runs/` (refused through `approved_directories`), wrong digest, live source that no longer verifies, rows not the source's readings: one test each; pruned source: test |
| 5 | editor listener of `generate_count_sets.py` unpinned | `ManagedListener.start` passes `child_origin_environment()`; the AST sweep reads `src` and `scripts` and requires this launcher; a real-child test asserts the env | Class: project child launched without the origin pin. Siblings: every launcher found by the sweep over `src` was already pinned; `scripts/` holds no other `-m image_correction` launcher (the sweep would fail) |
| 6 | Claude source counter: blocks a running loop; failed target cannot be re-asked | (a) `_run_coroutine` refuses inside a running loop (`ClaudeSetupError`, so `counter_refused` for every target, no reservation or request); (b) `run_counter_sources` passes `attempts` (earlier non-reused records of the same job, source, requirement, counter); call id `attempt-N` for N>0, N=0 keeps the old id | Class: lifecycle of the synchronous bridge, and single-use ledger ids. Worst-case reservation (decision 321(2)) untouched: every call still goes through `controller.complete` and the per-job cap (real-ledger test: first id single-use, re-ask id new, third refused by the cap). The VLM counter accepts and ignores `attempts` (no ledger id). Residual: a crash before the grant stored its records re-uses the first id and the ledger refuses it (fail-closed, no spend) |
| 7 | COUNT-REMOVE N1 two-route resume test | Already in the tree: `test_a_partial_grant_set_resumes_with_fresh_evidence_for_every_route` (R3-MINT-HARNESS `56364093`) asserts one SAM preview, the selection derived again and route 1 minted. Verified by mutant M8 (`all` -> `any`) | none new |
| 8 | MASKFREE N1/N2 | Already fixed by `d793b6a3`: `CandidateRouteRefusalError` names the plan refusal (`test_automatic_coordinator.py`) and the `route_ineligibility` docstring qualifies the preflight. Verified in the code and the passing tests; no change here | none new |
| 9 | CVQ N1 `report_bytes_bound` multiplicity | `test_the_report_bound_grows_by_each_text_bytes_once_per_place_it_is_written` (non-ASCII, 3 suffixes, claim 2k, case id and language 1+rows, entity k). The N2 doc fix in `R3_COUNT_VERIFIER_QUAL_TASK.md:229` was not requested and is untouched | Class: byte arithmetic of a bound. Siblings: case id, language, entity |

## Configuration impact

None: no new operational value. Reasons: (1) the fold table is part of the rule revision `entity_copy_v2` (the distance stays the profile value `count_verification.sam.concept_copy_max_distance`, unchanged); (2) the reader requirement, the `rescored_from` re-check, the listener origin pin and the in-loop refusal are safety invariants that add no choice; (3) `attempts` is derived from persisted evidence, not configured, and each call stays under the existing `count_verification.claude.max_calls_per_job` and the ledger budget. No profile, schema or `configs/` value changes, so no golden repin is needed (the route identity of a sam route changes by the rule name; no tracked profile reads with SAM).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Copy distance | `count_verification.sam.concept_copy_max_distance` | strict int >= 0, no ceiling (unchanged) | `configs/README.md` row `.sam`; run-only copies | `test_sam_concept_guard.py` distances 0/1/2 incl. the folded cases | configurable |
| Rule name `entity_copy_v2` and fold table (30 letters) | none (rule revision; route identity binds the name) | test scan of four Latin blocks; Hypothesis | `configs/README.md` | `test_every_stroked_barred_or_ligature_latin_letter_of_the_covered_blocks_folds` | protocol-bound |
| `_COPY_KEPT_LETTERS = 2` | none (part of the rule) | unchanged | n/a | `test_sam_concept_guard.py` | protocol-bound |
| Reader requirement for claude/sam/agreement attest | `count_verification.use`, `.route`, composition | `ValueError` at construction | n/a | `test_every_attesting_reader_route_needs_its_reader_at_startup` | safety-bound |
| Agreement pair size 2, equal observed counts and sources | none | unchanged | n/a | `test_an_agreement_needs_equal_observed_counts_of_two_satisfied_members` | protocol-bound |
| `rescored_from` re-check | `REPORT_DIRECTORIES = {"runs"}` (unchanged) | path containment, digest, recomputation | n/a | four tests in `test_count_rescoring.py` | safety-bound |
| Listener origin env | none | `child_origin_environment()` | n/a | `test_managed_listener_child_names_this_process_package_root`; sweep | safety-bound |
| In-loop refusal of the Claude source counter | none | `ClaudeSetupError` | n/a | `test_the_claude_counter_refuses_inside_a_running_loop_before_any_call` | safety-bound |
| Attempt ordinal and the `attempt-N` id part | derived from persisted records; cap `count_verification.claude.max_calls_per_job` (unchanged) | ledger reservation | `configs/README.md` row `.claude` | `test_a_failed_claude_target_is_asked_again_under_a_new_call_id`, real-ledger cap test | protocol-bound |
| `report_bytes_bound` terms | `MAX_REPORT_BYTES` (unchanged) | set validator | n/a | the new multiplicity test | protocol-bound |
| Test values (suffixes, counts, ids) | none | none | none | none | test-only |

Retained literals in the changed path, classified: the fold table, rule name, `_COPY_KEPT_LETTERS`, the call-id prefix and `attempt-N` suffix: protocol-bound; the reader requirement, in-loop refusal, `rescored_from` re-check, origin env: safety-bound; test values: test-only. No `defect` left.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Which stroke and ligature letters does NFKD leave undecomposed | `unicodedata` of the project interpreter (Python 3.12.10, Unicode database of that build), scan in `test_sam_concept_guard.py` | raw (names of U+0000-02AF, 1D00-1DBF, 1E00-1EFF, 2C60-2C7F) | 30 letters need the explicit table; `ß` and `ſ` fold through `casefold`; note `docs/note/R3-sam3-counting-analysis.md` (addendum) | experiment |
| Does the ledger reuse or refuse a settled call id | `claude_call_ledger.py` (`reserve_escalation`, `resumed_escalation_call_id`), `test_claude_count_route.py::_reserve` | raw | a reused id is `ClaudeLedgerError` (fail-closed); a resume only replaces ids it exempted | source-verified |
| Where does the mint call the source counter | `correction_review_operator.py:312`, `correction_production.py:697` (sync call chain) | raw | synchronous; the in-loop refusal does not affect the production path (full `test_correction_production.py` passes) | source-verified |
| Reviews being fixed | `.tmp/pm-state/reviews/R3_COUNT_ROUTES_2C_REVIEW_CLAUDE.md`, `cvq-a2-opus.md`, `tasks/R3_COUNT_REMOVE_REREVIEW_CLAUDE.md`, `tasks/R3_MASKFREE_ROUTES_REREVIEW_CLAUDE.md` | raw | the nine findings above | source-verified |

## Completion report

- **Work completed:** findings 1-6 and 9 coded with tests; 7 and 8 verified as already in the tree; docs updated once (`configs/README.md`, `docs/verification.md`, `docs/gpu-execution.md`, `scripts/README.md`, `docs/note/R3-sam3-counting-analysis.md` and its index row, `implementation-notes.md`, the `config.py` comment).
- **Checks run once:** see the Verification block below.
- **Important changes and reasons:** the rule revision `entity_copy_v2` changes the route identity of a sam route (the fold changes verdicts, so it is a new rule); a sam or agreement attest without a reader is now a startup error (it silently never attested).
- **Problems, risks and remaining work:** PM decision pending user review: a pruned `rescored_from` source stays provenance only (refusing would strand every report whose source was pruned). A sam or agreement report measured under `entity_copy_v1` would not bind (none is stored). Latin Extended-D and non-Latin scripts are not folded.

## Verification

All run once on the final bytes, project `.venv` (Python 3.12.10), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, scratch under `.tmp/p3` (deleted).

| Check | Command (changed `.py` files: 16) | Result |
|---|---|---|
| ruff | `python -m ruff check --no-cache <16 files>` | `All checks passed!` |
| ruff format | `python -m ruff format --check --no-cache <16 files>` | `16 files already formatted` |
| flake8 | `python -m flake8 <16 files>` | no output, rc 0 |
| mypy | `python -m mypy --platform win32` and `--platform linux` (project config, `src/image_correction`) | `Success: no issues found in 288 source files` (both) |
| focused pytest | `test_slot.py -- python -X faulthandler -m pytest -n 2` over `test_sam_concept_guard`, `test_sam_count_route`, `test_count_qualification`, `test_sam_count_attestation`, `test_count_attestation`, `test_claude_count_attestation`, `test_count_rescoring`, `test_process_origin`, `test_count_set_generation`, `test_count_source_counter`, `test_mint_two_route`, `test_relative_count_method` | `1473 passed in 168.66s` |
| structural digests | same runner over `test_evidence_hash_scopes.py` and `test_editor_route_profiles.py` | 97 passed, 15 failed: `test_top_scope_equals_full_project_import_closure[*]` and `test_closure_equality_rejects_mutated_manifest[*]`. The same 15 fail at base `e3f804c1` (extracted with `git archive` into scratch): the `capacity-one` manifest lacks `count_source_counter.py`, reached through `candidate_coordinator.py:3034` (R3-COUNT-ROUTES `dc56fc63`). Not caused by this task and not repinned here (PM-owned manifest rebind) |

Golden digests: none changed (no profile, schema or `configs/` value moved), so no repin.

### Mutants (decision 110, scratch copy of `src tests prompts configs contracts scripts tasks`, focused tests only, `-n 2`)

| # | Mutant (changed line) | Focused tests | Result |
|---|---|---|---|
| M1 | fold table drops `đ` | `test_sam_concept_guard.py` | killed |
| M2 | agreement observed equality off | `test_sam_count_attestation.py` | killed |
| M3 | agreement relative SOURCE equality off | `test_sam_count_attestation.py`, `test_claude_count_attestation.py` | first run SURVIVED (also against a real SAM/Claude pair: a source mismatch is already refused earlier, because `sam_reading` ties observed to M + k and the Claude request carries the stored M). Added `test_an_agreement_on_a_relative_row_needs_equal_source_counts` (forged Claude SOURCE count, SAM first); re-run: killed |
| M4 | `reader_admits` ignores escalation | `test_count_qualification.py` | killed |
| M5 | no reader requirement at startup | `test_sam_count_attestation.py` | killed |
| M6 | `rescored_from` source not re-checked | `test_count_rescoring.py` | killed |
| M7 | listener env not pinned | `test_count_set_generation.py`, `test_process_origin.py` | killed |
| M8 | resume `all` -> `any` (`correction_review_operator.py`) | `test_mint_two_route.py` | killed |
| M9 | report bound drops the claim row | `test_count_qualification.py` | killed |
| M10 | re-ask keeps the first call id | `test_count_source_counter.py` | killed |
| M11 | running loop runs the coroutine | `test_count_source_counter.py` | killed |

11 mutants, 11 killed after the M3 test was added; none replaces a tracked test.

### `not_run`

- Full test suite in the worktree: the Ubuntu CI of the push is canonical (workflow rule 111).
- Windows plus Ubuntu CI by manual dispatch, GPU, live, paid and network tests: out of scope, not available.
- Hypothesis `explore` profile: only the derandomized `ci` profile ran.

## Addendum (PM request): evidence-scope manifests after the R3-COUNT-ROUTES merge

- **Cause:** `37f84502` added five modules to the correction path (`claude_count_route`, `count_route_reading`, `count_source_counter`, `process_origin`, `sam_count_route`); four manifests listed four of them, none listed `count_source_counter.py`, so the 15 closure tests failed at base `e3f804c1`.
- **Fix:** `"count_source_counter.py"` added to `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (capacity-one, global edit and `images_edit_*qualification` aliases derive from it) and `qwen21_qualification.HTTP_IMPLEMENTATION_FILES`.
- **Bug class (a hand-listed manifest drifting from the import closure):** the closure test already derives the expected set from each root, so no new module can slip past it. Added `test_top_scopes_hash_the_count_route_modules_and_not_the_offline_sweep`: all five R3-COUNT-ROUTES modules are in every top scope; the six R3-SAM-COUNT-SWEEP modules (`sam_count_dump`, `sam_count_dump_records`, `sam_count_sweep`, `sam_count_sweep_profile`, `sam_mask_rle`, `sam_phrase_variants`) are in none and no root reaches them.
- **Batch `5ac383c2` not merged in git:** five of its files (`configs/README.md`, `docs/verification.md`, `docs/note/R3-sam3-counting-analysis.md`, `docs/note/README.md`, `scripts/README.md`) overlap this attempt's uncommitted docs, so a merge would be refused or entangle the commit. Instead the batch tree plus this diff was extracted to scratch (deleted): `test_evidence_hash_scopes.py` there: 87 passed, and no sweep module enters any closure. The PM's merge needs only the usual doc conflict resolution.
- **Checks (once, final bytes):** `test_evidence_hash_scopes.py` + `test_editor_route_profiles.py` in the worktree: 117 passed; ruff, `ruff format --check` ("21 files already formatted"), flake8, mypy win32 and linux clean; the 12 focused files: 1473 passed.
- **Digests that change (regenerate in the GPU round):** the implementation digests of `gemini-reference`, `flux-http` (`flux2_private_http`), `qwen-http` (`HTTP_IMPLEMENTATION_FILES`), `served` micro-batch, `capacity-one`, and `global-edit` (all five top scopes plus the global-edit scope derived from capacity-one) change, because their manifests gained a file and list the edited `candidate_coordinator.py`, `count_qualification.py`, `count_source_counter.py`, `sam_count_route.py`, `config.py` and each other. Also changed by a single edited file: `qwen21_qualification` `BASE_` and `SERVICE_IMPLEMENTATION_FILES` (list `qwen21_qualification.py`) and `embedding_live_smoke._IMPLEMENTATION_FILES` (lists `config.py`, comment edit). Unchanged: the `flux2_service_concurrency_smoke` and `editor_concurrency_smoke` service scopes.

## Handoff

- **Current status:** implementation, docs and checks done; changes are uncommitted in the worktree for the PM.
- **What was already done:** findings 1-6 and 9 fixed with tests; 7 and 8 verified in the tree; docs updated once; ruff, flake8, mypy (win32, linux) and the focused suites run once.
- **What the next agent must do:** review the delta (one pass); the PM commits, rebuilds any evidence manifest that binds `sam_count_route.py`, `count_source_counter.py`, `candidate_coordinator.py` or `count_qualification.py` if one exists, and runs the Ubuntu CI. The implementation digests of the evidence scopes that list `candidate_coordinator.py`, `count_qualification.py`, `count_source_counter.py` or `sam_count_route.py` (`images_edit_served_evidence`, `qwen21_qualification` and kin) change with this diff and need a PM rebind; the 15 base-failing closure tests (Verification) need the same manifest work.
- **What must not be repeated:** the Unicode fold survey (documented table and test), the real-ledger cap check, the mutant batch below.
