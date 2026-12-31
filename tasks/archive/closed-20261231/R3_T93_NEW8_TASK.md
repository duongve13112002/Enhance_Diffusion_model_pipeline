> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 T93-NEW8: the 8 CI failures new since baseline run 45036391896

Template: [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md).

## Brief header (decision 336)

- **Goal:** root cause of the 8 CI nodes that fail on e911f4d2 (run 45090845753) and did not fail on f77dbde1 (run 45036391896), then one complete fix per cause.
- **Done check:** Step 0 table of 8 rows (node, first wrong value, cause file:line + decision, class, planned fix); after approval, the 8 nodes pass with honest fixes and the class sweep is recorded.
- **Scope:** Step 0 writes only this file and `.tmp/`; fixes are planned in Step 0 and approved by the PM.
- **Run limit:** CPU only; no GPU, network or provider call.
- **Trivial:** no.

## Task brief

- **Task name:** T93-NEW8
- **Responsible role:** Codex implementer (R-261)
- **Current status:** REVIEWING (implementation and verification complete)
- **What was already done:** PM extracted the CI failure list (`.tmp/pmcheck/ci-45090845753-unique.txt` in the root checkout).
- **Expected output:** Step 0, then STOP.
- **Constraints and security cautions:** see the brief Limits.
- **What must not be repeated:** the 26 known-cluster nodes belong to `tasks/R3_CI_TRIAGE_93_TASK.md` groups; do not fix them here.
- **Ignored evidence paths:** CI job logs under the root `.tmp/ci-logs/` (Git-ignored; the failure tracebacks).

### Research required before code

None for external APIs: the failures come from project-owned changes between f77dbde1 and e911f4d2.

### Configuration impact

None. The changes are limited to tests and this report. The tests exercise existing `claude.ledger` settings (`path`, `reader_window`, `role_limits.reader`, `named_escalation_role_limits`, `budget_binding_migration_from_sha256`, `busy_timeout_ms`) and the named SAM pairing. The projected fixture hashes below apply only to temporary SQLite databases.

## Step 0

1. **Unknowns and failure modes.** The CI log uses short tracebacks, so the same exception can mask setup failure or a genuine preflight failure. The timeout inventory checks expressions, so a safe local assignment can look unbounded. A byte pin requires the full authorized delta; a matching new hash alone proves nothing about the old behavior. Baseline membership is from the assignment and PM triage, with the current run checked against the failure export.
2. **Ranked questions for PM review.**
   1. May the two byte pins advance after byte-exact witnesses for decision 664 and an old-ledger replay? Proposed answer: approve only the witnessed bytes under decisions 648 and 664. Hold any pin with unexplained differences.
   2. May the adjacent count-route property be corrected with the failed label property? Proposed answer: include it as the same stale oracle. It missed the admitted SAM pair in this CI run.
3. **Plan and finish line.** Review the eight rows below and approve the test-only changes. Establish both byte witnesses before updating either pin. Fix the independent label oracle, the timeout scanner's treatment of bounded local assignments, and the two synthetic ledger fixtures. After approval, require 8/8 original nodes to pass and retain the table's refusal cases and the sibling coverage below. Treat any newly evidenced wrong runtime result as a separate PM finding.

### Eight new nodes (R-261)

The run 45090845753 failure export contains **68 records and 34 unique nodes**. Each of the eight below appears twice. Traceback locations use filenames under the root `.tmp/ci-logs/`. For the two pins, the first 12 hex digits are shown here; `job-137419798686.log:27044–27051` contains the complete expected and actual digests.

| Node under `tests/unit/` | First wrong value (Ubuntu / Windows evidence) | Source and decision | Class | Planned change after approval |
|---|---|---|---|---|
| `test_edit_arm_verifier.py::test_the_ledger_code_is_the_base_code_byte_for_byte[src/image_correction/call_limits.py]` | `bbed149a975c…` vs `d3c26412cf28…`. `job-137419798686.log:27042–27046` / `job-137419798703.log:872–876`. | `call_limits.py:60–62` adds `named_escalation_role_limits` to YAML mapping handling used by `config.py:583–605`. Decision 664 authorizes the named role ceilings under 457's configurable-limit policy. The 664 task scopes this file at lines 39 and 360. | Stale pin, witness pending | Isolate the mapping-key byte change against the old hash. Advance only the witnessed pin, with decision 664 and decision 648's per-byte requirement recorded. Check omitted/null/valid input and the old-ledger replay. |
| `test_edit_arm_verifier.py::test_the_ledger_code_is_the_base_code_byte_for_byte[src/image_correction/claude_arm_manifest.py]` | `07c4243e65f4…` vs `a5e9918901b4…`. `job-137419798686.log:27048–27052` / `job-137419798703.log:878–882`. | `claude_arm_manifest.py:163–209` binds named SAM to the ledger path, budget and edit-job manifest. Decision 664 authorizes SAM in the named window; `R3_WINDOW_ESC_664_TASK.md:220–235` explicitly approves the separate grant and job/digest binding; 669 specifies the existing 649 identity. | Stale pin, witness pending | Account for the full manifest delta, including imports and schema, with a byte-exact witness under 648. Keep the decision-412 primary-arm manifest, reject wrong digest/job/mode/budget, and prove the old ledger still extends. |
| `test_claude_arm_labels.py::test_property_a_label_is_admitted_exactly_by_the_closed_pairing_table` | `('sam_concept', 'named_sam_concept')` returns `True`; old oracle expects `False`. `job-137419798763.log:29086–29095` / `job-137419798782.log:992–1000`. | `claude_settings.py:282–290` admits that pair in addition to the primary-arm pairing; decision 664 and its PM answer 2 (`R3_WINDOW_ESC_664_TASK.md:223`). `test_claude_arm_labels.py:87–91` knows only the primary pairing. | Stale expectation | Add exactly this pair to the independent expected table. Exercise it deterministically as well as with Hypothesis, and preserve the refusals for other roles, unknown labels and fallback mispairings. |
| `test_float_ceilings.py::test_every_platform_limited_sink_receives_a_bounded_duration` | `['claude_call_ledger.py:570: timeout']` vs `[]`. `job-137419798635.log:32111–32120` / `job-137419798468.log:959–968`. | Decision 669's reviewed zero-wait cutover (`R3_WINDOW_ESC_664_TASK.md:393–404`) selects `0` or `bounded_wait(milliseconds_to_seconds(...))` at `claude_call_ledger.py:564–574`. `sqlite_driver.py:203–204` forwards that value. `test_float_ceilings.py:355–372,448–454` sees the bare name and misses its bounded assignment. | Stale scanner expectation | Have the scanner prove the local assignment where both conditional branches are bounded. Keep unresolved or reassigned names and any unbounded branch detectable, with positive and negative scanner checks. |
| `test_store_transfer_config.py::test_vast_haiku_preflight_uses_overridden_window_and_refuses_missing_or_spent` | `ClaudeLedgerError` creating the fixture at test line 137, after the missing-window assertion and before the available/spent checks. `job-137419798763.log:29136–29137` / `job-137419798782.log:1041–1042`. | The fixture changes the name and reader ceiling to 2 at lines 112–117, retaining the 649 source SHA from `vast-knowledge-service.yaml:67–85`. Decision 669 compares that SHA to the fixture's legacy projection at `claude_call_ledger.py:284–286,356–361,1529–1553`. | Missing fixture binding | Build the synthetic source SHA independently from the final fixture settings. Keep the missing/file-absent, available, one spent attempt still available and two attempts spent checkpoints. |
| `test_store_transfer_reader_off.py::test_a_malformed_window_row_is_the_named_unreadable_error[ValueError]` | `ClaudeLedgerError` at fixture creation (test line 254), before injection of `ValueError`. `job-137419798635.log:38749–38750` / `job-137419798468.log:7597–7598`. | The renamed window at test lines 248–251 inherits the 649 SHA from `vast-knowledge-service.yaml:67–69`. Decision 669 refuses the mismatch at `claude_call_ledger.py:356–361`; parsing would occur at line 1709. | Missing fixture binding | Use the matching synthetic binding. First prove clean reader preflight, then inject `ValueError` and retain exact code `store_transfer_window_unreadable`. |
| `test_store_transfer_reader_off.py::test_a_malformed_window_row_is_the_named_unreadable_error[TypeError]` | `ClaudeLedgerError` at fixture creation, before injection of `TypeError`. `job-137419798635.log:38752–38753` / `job-137419798468.log:7600–7601`. | Same decision 669 mismatch at `claude_call_ledger.py:356–361` and test lines 248–254. | Missing fixture binding | Share the corrected fixture and retain the `TypeError` case and exact unreadable code. |
| `test_store_transfer_reader_off.py::test_a_malformed_window_row_is_the_named_unreadable_error[KeyError]` | `ClaudeLedgerError` at fixture creation, before injection of `KeyError`. `job-137419798635.log:38755–38756` / `job-137419798468.log:7603–7604`. | Same decision 669 mismatch at `claude_call_ledger.py:356–361` and test lines 248–254. | Missing fixture binding | Share the corrected fixture and retain the `KeyError` case and exact unreadable code. |

**Binding calculation.** An independent in-memory SHA-256 of the sorted legacy JSON documented by `test_claude_window_escalation.py:350–355` reproduced the committed `store-transfer-649` SHA `75ba40e13e13f8f70ec558a898e9d2d5278f3c5aa16cea0c8da9acc0b87bcbf7`. With the same total (5000), error ceiling (20) and other role ceilings (audit/planner/verification = 0/0/5), the `labelled-store-reader` fixture (reader 2) projects to `2a5b8565468c53f27f46ba191167d082d0b2492db7ffeb4fcb392c789178cf16`; `labelled-malformed` (reader 5000) projects to `356663161afcaa43073f3d8f8880884355bce516c61b2127e296370a3371aee7`. This is a calculation from profile and fixture source. The runtime refusal comes from the cited CI logs.

### Class sweep and verification plan

- **Pins:** `test_edit_arm_verifier.py:573–608` holds all four stack pins. `arm_window_store.py` passed (`job-137419798686.log:2858)); the `claude_call_ledger.py` pin belongs to C19. The test search found no second byte pin for the two scoped files. `test_edit_arm_verifier.py:223,343,367,640` covers denied grants, wrong manifest and the old-ledger cycle; `test_claude_window_escalation.py:900,909,924` covers named SAM budget, bytes/mode and unbound jobs.
- **Row format and binding:** `test_claude_window_escalation.py:334,381,504,524,572,623` covers the legacy hash, preserved rows, corrupt legacy/target rows, foreign bindings and fresh creation. `test_store_transfer_index.py:59,83–90,119–124` independently builds both bindings for a stamped-store replay. `test_demo_overlay_655.py:113` covers the real 649 overlays' common declarations.
- **Pairing:** `test_claude_count_route.py:192–233` omits the same pair but passed (`job-137419798763.log:1518`). Preserve the refusal controls in `test_claude_arm_labels.py:94–120` and `test_generation_verifier_select.py:993–994`. Require the named pair to pass and an unrelated role with the same trigger to fail.
- **Wait:** `test_float_ceilings.py:234,249,275,283,457` covers platform limits, oversized input and the unwrapped-sink sentinel. `test_claude_window_escalation.py:646` verifies zero wait is limited to cutover (passed at `job-137419798763.log:2978`). Require the scanner to flag the same conditional if either branch loses its guard.
- **Finish checks:** After approval, run the eight nodes and selected siblings through the canonical foreground limiter, with worktree imports and scratch. Map the required sets to the touched 649/profile cases and `test_config.py` for `config_profiles`, `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, the stack/overlay and other affected `digest_pins`, and the ledger/manifest consumers for `changed_module_importers`. Record exact selectors, failures and exit codes. Require all eight original nodes and the scoped controls to pass, with no skip/xfail or weakened assertion. Report unrelated failures separately. Check touched tests with Ruff, use targeted scratch mutants for the changed checks, and clean owned scratch before handoff.

## Steps

- **Pairing:** Added the decision-664 SAM binding to both independent test oracles.
  Each property runs explicit positive and mispair examples alongside generated coverage.
- **Timeout scanner:** Resolved an immediately preceding, same-block single assignment and required both conditional branches to be bounded.
  Tracked controls cover either unbounded branch, reassignment, a conditional-only assignment and a walrus at the sink.
- **Fixture bindings:** Reused the independent legacy SHA-256 serializer for both renamed, temporary Vast ledgers.
  After binding, the malformed-row test uses the current two-argument parser and requires the exact injected exception as its cause.
- **Pin witnesses:** Inverted the named-window source hunks in memory on CRLF-normalized input and reproduced both old pins.
  The legacy edit cycle passed in `41.39s` before either pin moved. Only these two digest entries advanced.

### Byte witnesses

Command (static calculation, no module under test executed): project Python `-B -I .tmp/t93new8/witness.py <worktree>`, exit 0. Each inverted span occurred exactly once. The current SHA-256 values also equal the CI digests.

| Source | Decision-664 inverse | Current bytes and SHA-256 | Reconstructed old bytes and SHA-256 |
|---|---|---|---|
| `call_limits.py` | Replace the three-line `CALL_LIMIT_MAPPING_KEYS` definition with the original one-line `frozenset({"role_limits", "monthly_credit_usd", "stage_limits"})` assignment. Removing only the new key left the insertion's line wrapping, which hashed to `579d33ef77d577c14a7d4e726e658517413373b8da4e4dde94bcc3abebba66a3`. | 5192, `bbed149a975c32500bd2a066762ad9aebf47df6f8bc6f4af9d4243524b877d8d` | 5154, `d3c26412cf288ccc0bf24a6a0049c790d2c389ae6a1e5adc770aae7db5f4776c` |
| `claude_arm_manifest.py` | Remove the `claude_window_budget_hash` and `ClaudeSettings` imports, remove `MAX_MANIFEST_BYTES, ` from the job-manifest import, remove `NAMED_SAM_MANIFEST_RULES` and remove the two named-SAM functions through the following blank lines. | 9191, `07c4243e65f48c3fec0c814c8808cf8488c044193ed4d1a6fd41441399dea699` | 6755, `a5e9918901b46ad13cbe44cefd4b8265c9b491ecd36395e4d80227576165417a` |

Replay command: project Python `-B <project>/tools/agent-workflow/test_slot.py -- <project-python> -B -m pytest -q -n 0 --hypothesis-profile=ci -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/t93new8/replay tests/unit/test_edit_arm_verifier.py::test_a_plan_edit_verify_cycle_extends_an_old_ledger_without_touching_its_rows`. Result: `1 passed in 41.39s` (exit 0).

### Foreground verification

Windows project Python 3.12.10 resolved `image_correction` to this worktree's `src/image_correction/__init__.py`. Scratch recall indexed 258 files and 6,511 chunks. `ANTHROPIC_BASE_URL` was unset. The suite ran once through the canonical `test_slot.py` with `-B -m pytest -q -n 2 --hypothesis-profile=ci -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/t93new8/suite --junitxml=<worktree>/.tmp/t93new8/suite.xml`. Result: `670 passed, 1 warning in 1270.76s (0:21:10)` (exit 0). The warning was Starlette's `anyio.abc.BlockingPortal` deprecation in `test_jsonl_units_are_guarded_independently`. The XML confirmed all eight Step 0 nodes passed.

| Target or sibling | Selected coverage | Passed |
|---|---|---:|
| `test_edit_arm_verifier.py` | Two repaired stack pins, unchanged-store pin, denied window/manifest checks | 7/7 |
| `test_claude_arm_labels.py`, `test_claude_count_route.py`, `test_generation_verifier_select.py` | Arm label module, count pairing property, arm-only verifier label and legacy manifest | 68/68, 1/1, 2/2 |
| `test_float_ceilings.py` | Entire wait/sink module, including six local-assignment controls | 269/269 |
| `test_store_transfer_config.py`, `test_store_transfer_reader_off.py` | Config module and three malformed row parameters | 6/6, 3/3 |
| `test_claude_window_escalation.py` | Omitted/null limits, legacy digest, preservation, corrupt legacy/target rows, rebound source, fresh creation, zero wait, named SAM manifest and dispatch refusal | 35/35 |
| `test_store_transfer_index.py` | Stamped store replay across the cutover | 1/1 |
| `test_demo_overlay_655.py` | 8 GB pins, overlay composition and common 649 bindings | 5/5 |
| `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_cpu_profile_import_graph.py` | Requested configuration, evidence, depth and importer coverage | 24/24, 96/96, 150/150, 3/3 |

Project Python `-B -m ruff check`, `-B -m ruff format --check`, and `-B -m flake8` exited 0 on all ten changed test files. The first group was `claude_fixtures.py` and the tests for arm labels, count route, window escalation, demo overlay, float ceilings, store transfer config, store transfer index and store reader off. The second was `test_edit_arm_verifier.py` after the pin update. Exact formatter output: `9 files already formatted` and `1 file already formatted`.

### Mutation verification

Each isolated copy ran with the canonical limiter and project Python `-B -m pytest -q -n 0 --tb=short -p tests.conftest -p no:cacheprovider --hypothesis-profile=ci -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/t93new8/<mutant> <copied-file>::<focused-node>`. Four mutations were killed (runner exit 0). The test exits below are the expected negative results.

| Mutant | Focused node | Observed failure (each exit 1) |
|---|---|---|
| Remove the decision-664 pair from the arm oracle | `test_property_a_label_is_admitted_exactly_by_the_closed_pairing_table` | Explicit example returned `True` against `False`; `1 failed in 9.68s`. |
| Accept a conditional when either branch is bounded | `test_the_ledger_checks_both_paths_to_a_local_timeout` | Both one-unbounded-branch cases returned `[]` instead of `['timeout']`; `2 failed, 4 passed in 0.31s`. |
| Reuse the committed 649 SHA for the renamed two-call fixture | `test_vast_haiku_preflight_uses_overridden_window_and_refuses_missing_or_spent` | `ClaudeLedgerError` opening the synthetic ledger at `claude_call_ledger.py:361`; `1 failed in 12.06s`. |
| Restore the one-argument malformed-row double | `test_a_malformed_window_row_is_the_named_unreadable_error[ValueError]` | The exact-cause check caught the argument-count `TypeError` in place of the injected `ValueError`; `1 failed in 11.26s`. |

## Completion report

- **Work completed:** Corrected both label oracles, the bounded-assignment scanner, and the two synthetic ledger fixtures. Strengthened all three malformed-row cases to check their exact causes. Advanced the two decision-664 pins after their byte witnesses and replay.
- **Result and evidence:** 8/8 original nodes passed. Windows CPU verification had 670 passed and one Starlette warning in the targeted suite, plus one passing legacy replay. Four of four scratch mutations were killed. Ruff, Ruff format and flake8 passed on ten test files.
- **Important changes and reasons:** Shared the independent legacy serializer across synthetic fixture, migration and overlay tests. The checked parser cause distinguishes an intended malformed row from an argument-count error.
- **Problems, risks and remaining work:** PM review and integration pending. C19 has a separate owner. Linux rerun, live GPU/provider, R-261 quality and latency measurements, and Git were `not_run` by scope. Changes are uncommitted.
- **Cleanup:** Test and mutation processes exited. The cleanup command verified the owned path and removed `.tmp/t93new8` with 15480096 retained bytes (0.015480 GB). Cumulative writes were unmeasured.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What did the named window authorize? | `DECISIONS_INDEX.md:174,175,184,190,195`; `R3_WINDOW_ESC_664_TASK.md:220–235,393–405`; `R3_WINDOW_ESC_669_REVIEW_SONNET.md:11` | Decision rows, approved design and review verdict | Shared role ceilings, named SAM grant and explicit migration provenance. | documented |
| What reaches SQLite and what trips setup? | `claude_call_ledger.py:356–361,564–574,1529–1553`; `sqlite_driver.py:203–204`; `wait_limits.py:27,38–50,94–102` | Raw source and cited CI excerpts | Zero or bounded wait reaches the driver; a mismatched predecessor fails before the read-only checks. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Synthetic named reader window | `claude.ledger.path`, `reader_window`, `role_limits.reader`, `named_escalation_role_limits`, `budget_binding_migration_from_sha256` | `claude_settings.py:385–467`; derived predecessor checked at `claude_call_ledger.py:356–361` | `vast-knowledge-service.yaml:67–85`; two temporary fixture identities | Named override with two reader attempts, missing/spent checkpoints, three unreadable causes, and unknown-source refusal passed. See foreground verification. | configurable; synthetic values test-only |
| SQLite wait and named SAM label | `claude.ledger.busy_timeout_ms`; label is a wire pairing | `claude_settings.py:275–290,390`; `claude_call_ledger.py:564–574` | `vast-knowledge-service.yaml:77`; named SAM fixture at `test_claude_window_escalation.py:75` | Wait override and cutover-only zero wait, unbounded branch refusal, admitted named SAM pairing and forbidden pairings passed. | configurable wait; protocol-bound pairing; safety-bound platform wait cap |
| Byte compatibility | Ledger source artifacts | SHA-256 with normalized line endings in `test_the_ledger_code_is_the_base_code_byte_for_byte` | Scoped `BASE_LEDGER_STACK` entries | Old-ledger replay passed. Both old hashes reproduced and the two updated pin cases and the store pin passed. | artifact-bound |

## Handoff

- **Current status:** REVIEWING. The approved test-only fix passed all eight original nodes and the scoped sibling checks.
- **What was already done:** Verified both inverse byte witnesses and the legacy replay, repaired the fixture and scanner checks, and killed four focused mutants.
- **What the next agent must do:** Review the test delta, the witness evidence and the configuration audit before PM integration.
- **What must not be repeated:** Use the recorded author results for the same bytes. A digest refresh alone would lose the prior-byte guarantee. C19 has a separate owner.

## Worker completion

- [x] Changes: Ten test files and this task report contain the approved fixes and witnesses.
- [x] Checks: 8/8 original nodes passed, 670 targeted passes, one legacy replay pass, four mutant kills, and clean Ruff, format and flake8.
- [x] Cleanup: Verification processes exited and the owned `.tmp/t93new8` tree was removed.
- [x] Remaining: PM review and integration. C19 belongs to its existing owner.
