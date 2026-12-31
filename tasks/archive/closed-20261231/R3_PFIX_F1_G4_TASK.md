> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 product fixes P-F1 and P-G4 (fail-open regressions found by the C09 trace)

Branch `r3-pfix-f1g4` cut from `r3-batch-20261011` at 8b63d33b (C09 merged). Requirements: R-261.

## Brief header (decision 336)

- **Goal:** both fail-open regressions closed at their root cause, the 6 strict xfails of C09 turned into passing tests, no legitimate complete result refused.
- **Done check:** the 6 C09 strict xfail nodes (listed below) pass as normal tests with the xfail markers removed; the pre-mortem tests below added and passing; their controls pass; 3-8 killed mutants; Ruff, format, flake8, mypy clean.
- **Scope:** `src/image_correction/requirement_ledger.py`, `requirement_planner.py`, `merged_vlm_repair.py`, `observation_audit.py`, `text_expectations.py` if a consumer needs it, and their tests. No prompt, profile or contract wire change unless Step 0 proves it is needed (then a PM question).
- **Run limit:** CPU only; no GPU, network or provider call.
- **Trivial:** no.

## Task brief

- **Task name:** P-F1 repair unbound-text preservation; P-G4 typed negative-context completeness in placement.
- **Responsible role:** implementer (Codex gpt-6.2-sol, high).
- **Current status:** REVIEWING. Scoped fixes verified and broad acceptance remains open.
- **What was already done:** C09 trace (`tasks/R3_CI_FIX_C09_TASK.md` section C09 TRACE, merged) classified F1/F2/G1 and G4 as regressions of A2 (cbebd5be). Strict xfails exist. Gemini pre-mortem (verbatim below).
- **Expected output:** see header.
- **Constraints and security cautions:** fail-closed; never relax any other refusal; no per-language or keyword rules (decision 589, S27); no default for `depends_on`/`covered_by`; exact NFC quote binding stays (decision 631).
- **What must not be repeated:** the C09 trace; do not re-derive regressions already classified.
- **Ignored evidence paths:** None: CPU unit tests with tracked fixtures only.

### C09 strict xfail nodes to turn into passes

- `tests/unit/test_text_e2d_review.py::test_r1_1_a_repair_that_drops_an_unbound_text_still_reads_unverified[claude]`
- `tests/unit/test_text_e2d_review.py::test_r1_1_a_repair_that_drops_an_unbound_text_still_reads_unverified[qwen]`
- `tests/unit/test_text_e2d_review.py::test_r1_1_a_merged_repair_that_drops_an_unbound_text_still_reads_unverified[per_request]`
- `tests/unit/test_text_e2d_review.py::test_r1_1_a_merged_repair_that_drops_an_unbound_text_still_reads_unverified[arm]`
- `tests/unit/test_reviewed_placement_planning.py::test_placement_rejects_dropped_typed_negative_context[empty]`
- `tests/unit/test_reviewed_placement_planning.py::test_placement_rejects_dropped_typed_negative_context[partial]`

### Research required before code

1. Where exactly does the first reply's unbound text stop being counted (which emitter A2 removed, `requirement_ledger.py:1586-1608,1900,1964,1976-1987,2182`), and what does `carry_unbound_text` expect as input?
2. What is the authoritative source of typed negative indices for a placement group (`observation_audit.py:1858-1873`), and can `validate_placement` re-derive it from the ledger instead of trusting the group?
3. Which decision/contract text fixes the intended outcome (A2 task `tasks/R3_AUDIT_FIX_A2_TASK.md:42,161-170`, decision 630, `contracts/REQUIREMENT_PLANNER.md:179`)?

### Configuration impact

None. The proposed changes preserve evidence from existing attempts and compare placement context with typed ledger requirements. They do not change model/provider identity, endpoint or path, device/precision or resource budgets, workers/batches, inference geometry and parameters, retry/deadline settings, storage or lifecycle. No schema or profile value is proposed.

## Pre-mortem catalogue (Gemini 3.8 Flash, verbatim: `.tmp/pm-state/archive/pfix-premortem-1-gemini.md` in the root checkout)

### P-F1 invariant

A repaired ledger is admitted as trusted only if every first-reply declared text item is accounted for as an identically bound carrier or preserved as an unbound obligation (`unbound_text_items > 0`), forcing `needs_review` or `unverified`.

### P-F1 attack classes

- Unicode and spelling: prompt `Sign reading "CAFÉ"`; reply 1 gives NFD `"CAFÉ"`, fold `"café"`, or zero-width `"CAF​É"`; `_locate` (`requirement_ledger.py:1587`) rejects non-NFC; repair drops the item; with baseline unbound at 0, dropped text launders into trusted.
- Negation and quantity: negative text `"no text saying 'CLOSED'"` or quantity `"two posters reading 'SALE'"`; reply 1 declares unlocated text; repair omits it; the repaired ledger must retain the obligation as unverified.
- Identity and binding: reply 1 item 0 `"OPEN"` bound, item 1 `"LATE"` unbound; repair reorders, reuses index 0, or maps item 1 to item 0's span, omitting `"LATE"`; `text_carrier_spans` checks bound items only.
- Repair lineage: reply 1 unbound `"EXIT"`; repair 1 drops it and adds `"ENTER"`; repair 2 drops `"ENTER"`; recomputing the baseline from repair 1 severs lineage.
- Protocol and wire: `excerpt = null`, `segment = "zero"`, missing `kind`, extra keys; parser issues generic errors; repair drops the malformed item; baseline must still capture the obligation.
- Concurrency and state: `TextBaseline` consuming a generator; shared mutable dicts in `resolve_planner_payload`.

### P-F1 sibling paths

`requirement_ledger.py:1586-1598` (generic `binding_unbound` instead of `_text_unbound`), `:1649-1662`, `:1689-1699`, `:1900`, `:1964`, `:1976-1987`, `:2182`; `requirement_planner.py:1514-1534`, `:1741-1753`, `:2142-2147`; `merged_vlm_repair.py:189-213`; `text_expectations.py:138-139`.

### P-F1 tests for attempt 1

- `test_fix1_repair_dropping_unbound_text_retains_unbound_count_and_reviews`: outcome needs_review, `unbound_text_items=1`.
- `test_fix1_merged_vlm_repair_carries_unbound_text`: outcome `unbound_text_items >= 1`, repair-changed-text refusal.
- the 4 C09 strict xfails pass.
- `test_fix1_repair_lineage_second_repair_preserves_baseline`: never trusted across repairs.
- Over-refusal control: prompt `Store with "OPEN" banner`, reply 1 `"OPN"` unbound, repair corrects to `"OPEN"` exact NFC: binds, `unbound_text_items=0`, trusted.

### P-G4 invariant

A placement decision is admitted with code `None` only if the group's `forbidden_indices` equal all typed `NEGATIVE` requirement indices of the authoritative ledger; missing, partial, empty-when-negatives-exist, duplicate, reordered-to-wrong-binding, non-negative-kind or out-of-range indices refuse.

### P-G4 attack classes

- Unicode/spelling: surface spelling of the negative is irrelevant; the allowlist uses typed kinds and indices.
- Negation and quantity: negatives 3 and 4, forged `(3,)`, reply `'none'` -> falsely accepted today.
- Identity: `(4, 3)`, `(3, 3)`, `(2, 3)` with 2 an `ENTITY`; `parse_placement_reply` (`observation_audit.py:2370`) maps `n0` through the forged tuple.
- Retry lineage: a retry must not shed negatives present in the ledger.
- Protocol/wire: `forbidden_conflict = null`, `"n99"`, `0`, extra keys; empty tuple makes `_placement_schema` omit the key and `getattr(..., 'none')` defaults to none.
- Concurrency/state: generator-derived indices consumed during schema generation; `replace(group, forbidden_indices=...)`.

### P-G4 sibling paths

`observation_audit.py:1858-1873`, `:2057-2058`, `:2158`, `:2318-2320`, `:2361-2371`, `:2557-2563`, `:2640`, `:2959-2979`, `:3005-3007`; the same question for `keep_indices`.

### P-G4 tests for attempt 1

- the 2 C09 strict xfails pass.
- intact `(3, 4)`: `'none'` -> None; `'n0'`/`'n1'` -> conflicts_with_negation.
- reordered/duplicate `(4, 3)`, `(3, 3)` refuse; non-negative kind `(2, 3)` refuses; forged empty `keep_indices` refuses (if keep is ledger-derived).
- Over-refusal control: ledger with zero negatives, `forbidden_indices=()`, clean placement -> None.

## Step 0 (decision 336)

**Unknowns and failure modes.** The four F1 C09 nodes require trusted visual coverage with text explicitly unverified. The catalogue also calls for `needs_review` and an accepted `OPN` → `OPEN` repair. The current wire does not give an unlocated declaration a source identity; segment, position and role alone can also match an unrelated exact text. The strict decoders can discard a malformed but structurally identifiable text declaration before the resolver runs. Multiple replies can carry different unbound declarations, and retrying from only the latest reply loses earlier evidence. In G4, caller-built group tuples can change which negative or keep row a positional token denotes. Raw reply parsing has an existing strict contract; introducing a new placement wire code or turning group errors into model schema retries would change that contract. The supplied C09 trace is the baseline; Step 0 ran zero tests and zero mutants.

**Ranked PM questions and proposed answers**

1. What structured evidence may discharge first-reply `OPN` when the repair binds `OPEN`? Proposed: require a source-identified, one-to-one link independent of spelling and reply list position. The current reply cannot establish that link for `OPN`. Keep that case unverified unless the PM approves additional explicit evidence and its scope. Use exact-NFC-equivalent and unchanged-bound-text controls for the current wire. A unique new carrier in the same segment can still be a substitution and cannot distinguish the existing refusal at `test_text_e2d_review.py:152–159`.
2. Which status applies when only text remains unresolved? Proposed: preserve the four C09 assertions for complete visual coverage plus `text_planner_unbound`, and use `needs_review` when an existing blocking binding or changed-carrier refusal applies. Confirm that the catalogue's drop test can assert text unverified for a visually complete repair. Making every such ledger `needs_review` would change the C09 assertions and the merged admission contract.
3. May the merged repair use the first reply's bounded raw object when a marked text item made the plan fail strict parsing? Proposed: yes, for conservative obligation accounting only, while keeping both strict decoders and their refusals. Approve adding `merged_vlm_service.py` if needed to pass its existing first-response content into the in-scope repair helper. Preserve the documented no-baseline case for invalid JSON or replies with no readable declaration. A valid object with an explicit text tag contributes unresolved evidence even if an item field is malformed.

**Fail-closed invariants**

- P-F1: An accepted repair's text can attest only when every carried first-reply declaration retains its exact source identity and any later unresolved declaration is still accounted for. Emit `text_unbound` once per unresolved marked item alongside the existing blocking issue. Keep the existing exception for an explicitly plain negative. Snapshot immutable typed obligations across a repair lineage and retain unresolved counts in the resulting ledger, independently of reply ordering, new-carrier count or dropped items. A new, moved, re-typed or re-polarised bound carrier still goes through the existing refusal. Unresolved evidence yields `text_planner_unbound` on a visually complete ledger or remains `needs_review` where coverage is refused.
- P-G4: Placement can return code `None` only with a canonical, ordered, strictly integer negative tuple from every typed `NEGATIVE` row, and a canonical keep tuple from every eligible non-target row. Derive both from the authoritative ledger and the rebound target indices through the same projection used at group construction. Require ordered equality before any admission. Keep the existing model conflict and geometry refusals. `visible_keep_indices` additionally uses the observation verdicts; inspect its immutable construction and session binding since the ledger alone cannot re-derive visibility.

**Plan and files**

1. In `requirement_ledger.py`, restore typed accounting at failed/ambiguous quote binding, unbound dependencies/carriers and conflicting duplicates using the resolver's existing item identity and trace. Keep `depends_on` and `covered_by` checks and exact NFC untouched. In `requirement_planner.py` and `merged_vlm_repair.py`, carry immutable baseline evidence across the existing repairs, with a bounded structural path for malformed declared text if approved. Sweep the listed lines, `_review_ledger`, both merged-service consumers and all readers of the four named fields. Edit `merged_vlm_service.py` only if required and approved. Inspect `text_expectations.py` first; its existing text planner already refuses a positive count for trusted coverage. Keep compatible attempt detail and diagnostics and record every sibling with its disposition and line.
2. In `observation_audit.py`, share the ledger context projection between group construction and `_validate_placement`. Reuse existing reason codes for context mismatch. Sweep schema, rendering, wire decode and the first/merged/chunk admission paths. Confirm whether those consumers handle only session-bound groups or need the same context guard before dereferencing indices. Keep valid wire fields, ordering, prompt digests and strict schema refusals.
3. Main tracked tests are `tests/unit/test_text_e2d_review.py` and `tests/unit/test_reviewed_placement_planning.py`. Edit their closely related fixtures or importer tests only where the changed invariant requires it. Remove the six xfail nodes' markers after they exercise the corrected path. If the literal manifest covers a changed source file, rebind its compatible in-scope inventory and prove the key set is unchanged. Record the full class sweep, tests, mutation paths, commands and audit here.
4. Run one foreground pytest through the canonical `test_slot.py` over changed tests and all six requested sets, with `-n 2`, `-p no:cacheprovider`, worktree `src` for both import settings and absolute `.tmp/pfix/bt`. Assert import origin first. Kill 3–8 focused mutants in scratch copies through the limiter. Run Ruff, `ruff format --check`, flake8 and mypy once over their scoped targets. Record counts and exact format output, classify literals, and remove own scratch. The branch stays uncommitted and no Git command runs.

**Tracked tests from the pre-mortem**

| Class | P-F1 in `test_text_e2d_review.py` | P-G4 in `test_reviewed_placement_planning.py` |
|---|---|---|
| Catalogue regressions | Four C09 nodes; `test_fix1_repair_dropping_unbound_text_retains_unbound_count_and_reviews`; `test_fix1_merged_vlm_repair_carries_unbound_text` including changed-text refusal; `test_fix1_repair_lineage_second_repair_preserves_baseline` on the shared hold if profile entry points stop after one repair. | Two C09 nodes; retain the intact `(3, 4)` `none`/`n0`/`n1` cases; reject `(4, 3)`, `(3, 3)`, `(2, 3)`, out-of-range/false integer aliases and missing keep context. |
| Unicode, negation and quantity | Exact NFC equivalence includes NFD `CAFÉ` matching `CAFÉ` when uniquely located. Case changes and zero-width insertions remain unbound. Exercise flagged negative text and multiple declared displays without interpreting quantity prose. | Vary negative surface spelling independently of typed kind. Test a partial tuple and a clean reply against two negative rows. |
| Identity, lineage and state | Reorder and reuse positions with one bound and one unbound declaration, and ensure an unrelated binding cannot discharge it. Carry distinct unbound texts across two repairs; exercise immutable snapshots and replay. | Reject replacement tuples with wrong identity; exercise session retry and chunk admission using the same authoritative context. |
| Protocol | `excerpt: null`, noninteger `segment`, missing `kind` and an extra key on a text-marked item; verify the strict parse refusal and preserved unresolved evidence for a dropping repair, subject to question 3. | Strictly refuse `forbidden_conflict` missing with negatives, null, unknown token, numeric value and extra fields. |
| Over-refusal controls | Requested `Store with "OPEN" banner` / `OPN` → `OPEN` with a source-identity link, pending question 1; also retain trusted exact unchanged-carrier and NFC-equivalent controls. | A ledger with zero typed negatives, `forbidden_indices=()`, and clean geometry admits placement. |
| Hypothesis | Generate unique exact source text plus distinct unbindable marked declarations, role and repair permutations/drops. Assert none disappears from the text verdict across a lineage and valid exact bound controls stay eligible. | Generate canonical typed negative indices and candidate tuples with omissions, alternates, duplicates, permutations and invalid indices. With otherwise valid geometry and no conflict, assert admission iff the candidate equals the strictly typed canonical negative tuple and keep context is intact. |

### Research evidence

| Question | Source (brief baseline `8b63d33b`, with A2 provenance as noted) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where does first-reply text stop counting? | `requirement_ledger.py:1586–1608,1649–1699,1900,1936–1987,2182`; `requirement_planner.py:1514–1537,1741–1753,1856–1872` | Raw source | The resolver records generic binding issues. Both the baseline and ledger count only `text_unbound`. `carry_unbound_text` takes a `TextBaseline` and raises the ledger count to at least the baseline count. The standalone baseline reader requires a strictly validated payload. | Source-verified |
| Which repair callers and readers matter? | `merged_vlm_repair.py:177–215`; `merged_vlm_service.py:1157,1284,1346,1434–1465`; `text_expectations.py:133–139,257–269`; C09 tests | Raw source and tests | The merged hold receives the first parsed reply and the caller retains first raw content. The text planner adds the closed problem for a positive count on trusted coverage. C09 tests explicitly distinguish visual coverage from the text result. | Source-verified |
| What is G4's authority? | `observation_audit.py:1858–1873,2318–2320,2355–2370,2557–2563,2878–2930,2959–3007` | Raw source | Construction enumerates all typed negatives and eligible keeps. The decoder uses positional context tokens. Validation rebinds the target and relation, and session admission validates first and merged placement evidence. | Source-verified |
| What exact quote and repair behaviour is required? | `tasks/R3_AUDIT_FIX_A2_TASK.md:42,161–170` (`cbebd5be`); `tasks/DECISIONS_INDEX.md:157–158` (630/631); `contracts/REQUIREMENT_PLANNER.md:179–182`; `prompt_segments.py:387–396,467–475`; `test_a2_model_intent.py:626–635` | Raw decisions, contract, source and tests | Use typed model evidence with exact NFC equality. Canonically equivalent NFD is compatible with that rule. The contract forbids carrier substitutions and requires a dropping repair to keep text unverified. | Documented and source-verified |
| Which raw input can contribute conservative evidence? | `qwen_client.py:2150–2178`; `merged_vlm_contract.py:802–844,874–900`; live environment package metadata for Pydantic 2.13.5 | Raw source and installed version | The shared wrapper checks UTF-8 response bytes and finite, unique-key JSON with the stored-container depth bound. The role's strict model validates the parsed object separately. The fallback reads bounded fields only after that model refuses. | Source-verified |

Recall used an explicit worktree scratch database (`indexed=258`, `chunks=6501`, `refused=0`) and searched `unbound text` and `placement negation`. The host rejected the cleanup command. `.tmp/pfix/recall.sqlite` measured 12,513,280 bytes before that rejection. The authoritative rows above came from the direct source reads. No external API change is proposed.

### PM go

- Current wire has no source-identified one-to-one link for `OPN` → `OPEN`. Keep the first declaration unresolved. Legitimate typo-correcting repairs leave text unverified. The PM will measure the frequency in the demo before any separately decided wire change. Use the exact-NFC-equivalent and unchanged-bound-carrier controls.
- Preserve visually complete coverage plus `text_planner_unbound` for the four C09 text nodes and the catalogue drop test. Existing binding and changed-carrier refusals still yield `needs_review`.
- Use the first bounded raw object to account for explicitly text-tagged malformed items while preserving strict decoding and refusals. `merged_vlm_service.py` is in scope for passing first-response content. Invalid JSON or no readable declaration keeps the documented no-baseline case.
- G4 approval includes testing that `visible_keep_indices` is either independently derived or immutable and session-bound. All other scope and verification limits remain in force.

## Steps

- Step 1: restored typed unresolved text issues and wired immutable repair evidence through planner and merged admission.
- Evidence: both strict parse paths remain in place. The bounded malformed-reply path can contribute only an unresolved count.
- Step 2: shared the canonical context projection between placement group creation and final admission, and tied session parsing to the issued call.
- Evidence: negative and keep order are checked against ledger kinds. Observation-derived visible keeps remain on the frozen, session-bound group.
- Step 3: converted the six strict xfails to regular tests and added attack, control and property coverage.
- Evidence: four tracked test modules cover repair and attempt-detail paths, plus the placement context and its shape controls. All fixtures are scripted doubles or synthetic ledgers.
- Step 4: rebound two existing literal manifest hashes and started the foreground CPU verification.
- Evidence: unchanged literal key set, 343 unchanged parser inventory rows, and clean targeted static checks.
- Step 5: checked the final test and source delta after the foreground run. The first focused run reproduced that the durable contract refuses duplicate repair attempt kinds for one provider. Removed the unsupported same-provider fixture and extra planner plumbing, and tested the successive evidence snapshots at the shared hold.
- Evidence: final focused run 214 passed. Six scratch mutants killed. Static checks passed on the final files. Owned test scratch was reclaimed.

## Completion report

### Verification commands and evidence

- Import preflight from the canonical `.venv/Scripts/python.exe` verified `image_correction` resolved to this worktree's `src/image_correction/__init__.py`. Installed dependencies: Pydantic 2.13.5, Hypothesis 6.168.3.
- Foreground: canonical `python.exe -B <root>/tools/agent-workflow/test_slot.py -- <same-python> -B -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/pfix/bt <227 paths>`. Both `PYTHONPATH` and pytest `pythonpath` designate the worktree `src`. The 227 unique `tests/unit/test_*.py` paths take the union of changed tests, `profile` in the filename and `test_config`/`test_config_key_effect` (26 paths), `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` (one path each), token `digest`, `golden`, `pin` or `pins` in filename (8), direct AST imports of the five changed modules (191), and the literal ratchet/gate (2). Both existing text importer files updated for the restored issue were already selected. `test_zz_measure_659.py` was excluded.
- Static: `.venv/Scripts/python.exe -B -m ruff check --no-cache <5 runtime + 4 test files>` (exit 0, `All checks passed!`), `-m ruff format --check --no-cache <same 9>` (exit 0, exact output `9 files already formatted`), `-m flake8 <same 9>` (exit 0, no findings), `-m mypy --cache-dir <worktree>/.tmp/pfix/mypy <5 runtime files>` (exit 0, `Success: no issues found in 5 source files`; existing scoped-check note for unused `surya.*` override). An earlier check caught an omitted `Sequence` import, fixed before collection.
- Inventory preflight used the same limiter and canonical interpreter for the worktree's `literal_table_scan.gate_scope` and `json_parser_inventory.inventory`. Post-rebind exits 0. Both runner and test subprocesses have user-site and bytecode disabled, and point scratch and tool caches inside `.tmp/pfix/`.
- Foreground result: exit 1, **12,139 passed, 58 failed, 52 skipped, 4 warnings in 1,651.01 s**. All six C09 nodes passed. Seventeen failures came from xdist's earlier copies of `test_planner_obs_text_paths.py` (8) and `test_text_binding.py` (9). The traceback includes the removed absence assertions and an old test name. A focused run on all four final test files verifies the test delta without repeating the foreground selection.
- Focused verification: canonical limiter and interpreter, `-B -m pytest -q -n 0 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/pfix/probe-bt tests/unit/test_planner_obs_text_paths.py tests/unit/test_reviewed_placement_planning.py tests/unit/test_text_binding.py tests/unit/test_text_e2d_review.py`. First run 212 passed and two failed at durable validation of the unsupported same-provider duplicate-repair fixture. Final run after the fixture and runtime simplification: **214 passed in 17.38 s**, including all six C09 nodes, both Hypothesis properties and all approved controls. No repeat of the 227-file selection.
- The other 41 failures span generation enhancement (22), WP8 evaluation (5), generation correction adapter (2), A1 merged projection pins (2), and one each in correction gate prior, editor placement schema pin, auto-reference golden, profile migration, fold order, planner flag wording, planner v7 wording, requirement reconciliation, reviewed authorization and provider-neutral profile pin. A2 already records the editor-schema and reviewed-authorization failures at the same lines. The remaining traces include frozen hashes, previously pinned prompt wording, generation binding/negation behavior and WP8 evidence revision. No unrelated pins or fixtures were rewritten. There was no exact base-byte replay of these 41 failures.
- Mutants used one changed-module copy per case and the canonical limiter with `-B -m pytest -q -n 0 -p no:cacheprovider -p pfix_mutant --tb=line -o pythonpath=<worktree>/src --basetemp <mutant scratch>/bt <focused node>`. Module import origin was asserted in the pytest plugin. **6/6 killed**, each with pytest exit 1 from the substantive assertion:

| Mutation | Focused regression result |
|---|---|
| Suppress typed `text_unbound` issue | Two standalone C09 drop cases failed. |
| Discard earlier unresolved declarations on lineage union | Both final shared-hold lineage cases failed. |
| Discard bounded malformed text evidence | All 16 malformed planner and merged cases failed. |
| Remove canonical negative tuple comparison | Both G4 C09 cases failed. |
| Remove canonical keep tuple comparison | Dropped-keep case failed. |
| Remove session equality check from reply parsing | Session visible/negative context retry case failed. |

- Cleanup removed 560,198,687 measured bytes of test, static-check and mutation scratch. `.tmp/pfix/recall.sqlite` remains at 12,513,280 bytes from Step 0 after the host denied its removal. All owned test processes exited. The patch is uncommitted.
- `not_run` by scope: whole worktree suite, GPU, model inference, provider and network calls, live R-261 measures, and Git. The typo-repair frequency is reserved for the PM demo.

### Consumer sweep and self-review

| Consumer | Disposition |
|---|---|
| `requirement_ledger.py:1587–1608,1650–1720` | All item-indexed binding refusals reach the typed emitter once. A conflicting duplicate marks the disagreeing entries. An explicitly plain negative retains the existing exclusion. Generic blocking findings are still issued. |
| `requirement_ledger.py:1784–1833,1921,1945–2053,2248,2434,2491` | Analysis records the closed advisory issue through the same resolver. The ledger counts it, the internal baseline retains occurrence identities, and only the count is durable. Exact quote offsets and the joined-carrier comparison are preserved. Zero remains omitted by the existing serializer. |
| `requirement_planner.py` (`_attempt`, `_hold_repair_to_first_reply`, `_reply_text_carriers`, `_feedback_text`, `_review_ledger`) | Standalone repair seeds from the prior reply. An unresolved repair can add to the same baseline before review. The review wrapper copies the count. The durable ledger permits one repair attempt kind per provider. Multiple evidence snapshots are exercised directly through the shared baseline carry. Existing feedback and every bound-obligation/edit-flag refusal still apply. Duplicates in a reply retain their multiplicity. |
| `merged_vlm_repair.py:183–213`; `merged_vlm_service.py:1154–1169,1278,1351–1353,1443–1474,1523` | Both paid-route doubles use the bounded first raw response only when strict parsing produced no typed reply. A malformed plan contributes only unresolved evidence. An accepted plan and the structured review ledger both retain the repair count. Neither the provider call policy nor the strict parser changed. |
| `text_expectations.py:133–139,253–278` | Unchanged consumer. Positive count causes `text_planner_unbound` on complete visual coverage. A blocking coverage ledger already reports planner unavailable. |
| `observation_audit.py:1802–1819,1876–1913,2564–2579` | Construction and admission use the same ledger-kind projection. Ordered context equality and strict integer types guard both negative and keep aliases at the admission boundary. |
| `observation_audit.py:2034–2065,2164–2165,2291–2326,2362–2377` | The schema, rendered context and parser retain positional alias behavior on the issued group. Session parsing checks equality with the issued call. Non-session replay rebuilds its group from the ledger and verdicts in `auto_reference_synthesis.py:975–1009` and `reviewed_placement.py:359–371,1019–1036`. Strict reply-model fields remain required when negatives exist. |
| `observation_audit.py:1550–1561,1907–1912,2594,2832,2893–2943,2978–3023` | Visible keeps are derived from the authoritative observation verdicts in the sole production group constructor. The plan and groups are frozen and share immutable tuples through batching and chunks. Both parse and record check the issued call. First and merged chunks share the rebind gate. Intermediate chunks retain per-reply conflict refusal. The retry test rejects replacement of visible keeps and negatives. |
| `audit_service.py:1008`; `automatic_placement.py:482–492` | Production sessions take the output of ledger/observation placement planning. Source search found one production constructor for nonempty groups. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Existing text declaration fields and typed issue | None, existing planner protocol | Explicit `change_kind`, negative flag, item offset and closed issue code. Plain negatives retain existing excluded state. | Existing planner and merged wire | `test_fix1_dropped_text_keeps_spelling_and_polarity_refusals`, `test_r1_2_a_plain_negative_with_an_unbound_text_tag_is_refused_like_any_unbound_item` | `protocol-bound` for field names, `binding_`/`text_unbound` and closed flags |
| No usable source binding across repair | None, integrity invariant | Maintain per-reply occurrence identities and retain accumulated unresolved evidence. A fingerprint never authorizes a quote. | No profile change | `test_fix1_repair_lineage_second_repair_preserves_baseline`, `test_fix1_a_bound_nfc_equivalent_carrier_is_a_trusted_repair`, F1 property | `safety-bound` for unresolved accounting, `protocol-bound` for ASCII JSON encoding and typed issue detail |
| Bounded malformed first response | Existing planner `max_response_bytes` passed to the existing decoder | Existing strict JSON/depth/byte refusal. A valid raw object can supply only marked rows. | Existing planner and merged profiles | `test_fix1_a_malformed_text_declaration_survives_strict_parse_and_repair`, existing unreadable-first controls, `test_non_default_response_limit_rejects_oversized_qwen_content`, `test_wire_level_refusals`, `test_json_depth` | `protocol-bound` for `plan`, `requirements`, `kind`, `segment`, `requested_edit`, `change_kind`, `excerpt` keys. No changed byte value. |
| Typed placement context must match authority | None, ledger/session integrity invariant | Reproject ordered indices and reject noninteger aliases or a different issued call. Report the existing response-invalid code. | Existing placement schema and profiles | G4 property, `test_placement_with_zero_negatives_accepts_empty_context`, `test_placement_retry_keeps_the_session_visible_and_negative_context` | `safety-bound` for canonical context equality, `protocol-bound` for existing refusal code |
| Applicable operational settings | No new or edited profile values | Model/provider, endpoints, compute/topology, queue/batch, inference geometry and schedules, timeouts/retries, paths and lifecycle are unchanged. | Existing committed profiles | Config profile and key-effect suites included in foreground verification. | `configurable` for existing unchanged values, `test-only` for synthetic fixture shapes and spellings |

The literal scanner located two rows for changed modules, both in `merged_vlm_service.py`. Before rebinding, old and new key sets were exactly equal. Rebound only each `source_sha256` from `aa79e0c897f69ce5ac3229c60ce5b996b744cd0bed1c1a4ce9a6eca185874058` to `f670009befd6efb1a777aca1031f2e4580cceb5cd53bc15c766e04dcf6bf24c2`. The post-rebind check passed with two matching rows and 343 matching parser inventory rows. The new bounded merged call uses the existing `parse_single_json_object` wrapper and does not add a JSON decoder capability.

## Handoff

- **Current status:** REVIEWING. P-F1 and P-G4 are implemented and the scoped checks passed. Broad acceptance remains open after the 227-file foreground result.
- **What was already done:** Restored typed text carry through planner and merged repairs and authoritative negative/keep context checks in placement. Verified all six C09 nodes, 214 focused passes, six killed mutants, static checks and the two-row manifest rebind.
- **What the next agent must do:** Review the patch and the remaining 41 broad failures. Measure legitimate typo repairs in the demo before proposing a wire identity link.
- **What must not be repeated:** The C09 trace or the 227-file foreground run on the same inputs. Preserve exact NFC, the existing refusal codes, and the pinned qualification evidence.

## Worker completion

- [x] Changes: Five runtime modules, four test modules, two literal manifest digests and this task file. Left uncommitted.
- [x] Checks: Six C09 passes, 214 final focused passes, 6/6 killed mutants, four clean static checks and the configuration audit. Foreground 12,139 passed, 58 failed and 52 skipped. The final focused run cleared the 17 stale test assertions in the foreground run.
- [x] Cleanup: Removed 560,198,687 measured scratch bytes. Step 0's 12,513,280-byte recall database remains after the host denied removal.
- [x] Remaining: PM review of the patch and 41 other foreground failures. Typo-repair frequency and live R-261 measures are `not_run`.

## QA fix round 1 (R-261)

### Configuration impact

None. Count unresolved text from the resolver's carrier state, retain duplicate-conflict accounting, and validate the shape of observation-derived visible keep indices against the ledger. These evidence checks consume existing wire fields. They introduce no model, provider, path, endpoint, device, dtype, memory, concurrency, inference, retry, deadline, storage or lifecycle setting.

### Plan

Track which declarations reach binding and which conflict, then exercise a dependency-only repair and a dependency with no carrier. Check visible keeps against the canonical keep order and exercise the accepted group and forged indices. Run one scoped foreground suite, the inventory gate, focused scratch mutants and static checks. Leave the changes for PM review.

### Research evidence

| Question | Primary evidence | Conclusion |
|---|---|---|
| Can a binding refusal coexist with a carrier? | `requirement_ledger.py:1613–1627,1653–1717` and [F-1 reproduction](R3_PFIX_F1_G4_REVIEW_SONNET.md#f-1-p2-reproduced-text_unbound-is-also-emitted-for-text-items-that-did-bind-so-a-repair-that-only-adds-depends_on-reads-text-unverified) | Missing metadata reaches the binder. An unbound referenced row skips it. A conflicting duplicate still leaves both implicated declarations unresolved. |
| Which source establishes visible keeps? | `observation_audit.py:1802–1819,1876–1912,2574–2605,2936–2945` | The ledger establishes canonical keep order. Observation verdicts establish visibility, and the session checks equality with its issued call. The direct validator can check ordered subset membership. |
| Does this affect an external API? | `requirement_ledger.py:1918–1920,2014–2026`, `observation_audit.py:2530–2550,2565–2590` | Both guards use existing in-process fields and refusal codes. No external class, function call or wire change. |

### Resumed implementation and class sweep

The restart preserved both runtime changes and the tracked regressions. The resume adjusted the placement guard's formatting and restored verification with the canonical interpreter and limiter.

| Site | Disposition |
|---|---|
| `requirement_ledger.py:1588–1627,1633–1645,1653–1717,1741–1747` | `_text_unbound` now takes item resolution state. Exact-quote failures, ambiguity and unresolved dependency or command targets skip the binder. Missing dependency or coverage declarations can still bind and remain blocking metadata issues. Conflict tracking includes the retained row and each disagreeing duplicate. Nonvisual, atomicity and segment issues still report their own evidence. |
| `requirement_ledger.py:284–296,372,515–521,1430–1431,1760–1777,1825–1870` | Blocking flags and counts are defined by the attempt protocol. Unmatched/invalid source and uncovered-word counters count their corresponding typed findings. These checks describe diagnostics and do not infer a carrier from a generic issue. |
| `requirement_ledger.py:1918–1919,1958–1991,2017–2050,2212–2246` | The typed issue is emitted only by the resolution-state gate. The baseline and stored count consume that issue. Malformed raw replies count explicit structural declarations after bounded parsing. Blocking admission and empty requirements/folds continue to follow existing binding refusals. |
| `requirement_planner.py:1513–1538,1732–1777,1860–1879,2104–2158,2298–2303,2420–2444` | Standalone repair uses the first reply's resolved baseline and the ledger's count. Issue-code dispatch formats repair feedback and schema diagnostics. The review ledger deduplicates diagnostics by code and copies the authoritative count. |
| `merged_vlm_repair.py:92–112,183–213` | Closed issue codes control repair eligibility and rendering. The baseline comes from the shared resolver or the bounded malformed-plan path. Carrier comparison uses resolved requirements. |
| `merged_vlm_service.py:1100–1114,1154–1169,1246,1288,1351–1358,1430–1474,1523,1640–1643` | Closed codes label call failures and guard repair eligibility. The plan-binding result supplies trust and the text count. The service carries the resolver baseline into accepted and review ledgers. |
| `observation_audit.py:1635–1645,1841–1848,1907–1919,2565–2605,2779–2795,2936–2968,2987–3025,3044` | Placement codes are terminal outcomes assigned after structured checks. Admission, batch refusal and session stop use those outcomes. The validator checks canonical integer keep/negative indices, then the ordered visible subset before checking boxes. The session binds the issued group and checks every chunk's status, conflicts, and final fit. |
| `text_expectations.py:133–139` | The downstream text gate consumes the authoritative count and requires review for a positive value. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Unresolved text accounting | None. In-process evidence integrity. | Emit the existing `text_unbound` issue for unbound or conflicting declarations. Existing binding issues still control first-reply admission. | Existing planner wire. | Override inapplicable. `test_fix1_repair_adds_missing_dependency_metadata_to_bound_text`, `test_fix1_repair_dropping_text_with_an_unbound_dependency_keeps_the_count`, four F1 C09 refusals. | `safety-bound` for resolution state and conflict precedence. `protocol-bound` for the existing typed issue. |
| Visible keep indices | None. Ledger and observation integrity. | Exact integer aliases must form an ordered, unique subset of canonical keeps. The existing placement group and reply contracts supply both tuples. | Existing placement wire. | Override inapplicable. `test_placement_requires_an_ordered_subset_for_visible_keep_context`, `test_placement_retry_keeps_the_session_visible_and_negative_context`. | `safety-bound` for context membership and order. `protocol-bound` for `int` indices and `RESPONSE_INVALID`. |
| Runtime settings | No affected settings or profiles. | No model, provider, endpoint/path, device/topology, dtype, resource, worker/batch, geometry/inference, retry/deadline, storage or lifecycle inputs in these checks. | Existing committed profiles. | Override and refusal tests inapplicable to this delta. Broad profile and key-effect suites `not_run` in the scoped rerun. | `configurable` for existing profile values. `test-only` for synthetic carrier and alias fixtures. |

### Completion report

- Static command: `& ./.tmp/pfix/run.ps1 -Mode Static`. Final exit 0. Ruff: `All checks passed!`. Exact format result: `9 files already formatted`. flake8: zero findings. Mypy: `Success: no issues found in 5 source files` with the unused `surya.*` override note.
- Inventory command: `& ./.tmp/pfix/run.ps1 -Mode Inventory` through the root limiter, exit 0. Two stored and two scanned keys in the five modules matched SHA-256 `f670009befd6efb1a777aca1031f2e4580cceb5cd53bc15c766e04dcf6bf24c2`. Neither QA-edited file has an inventoried row. The scan saw 96 gate rows. No manifest rewrite was needed.
- One scoped foreground command, `& ./.tmp/pfix/run.ps1 -Mode Foreground`, exited 0. The canonical Python 3.12.10 interpreter confirmed the worktree import origin and ran the root `test_slot.py` wrapper with `-B -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp <worktree>/.tmp/pfix/focused-bt --junitxml <worktree>/.tmp/pfix/foreground.xml`. Only the four named files were selected. The six C09 nodes were collected within those files. Exact `run.log` result was `223 passed in 137.10s (0:02:17)` with zero failures, errors or skips.
- The JUnit report recorded 27 passes in `test_planner_obs_text_paths.py`, 41 in `test_reviewed_placement_planning.py`, 42 in `test_text_binding.py` and 113 in `test_text_e2d_review.py`. The six C09 nodes and all nine new cases passed. No source or tracked test edits were needed in this verification turn.
- The 227-file invocation from the preceding turn is `not_run` evidence. It exceeded the brief's selection and ended without a summary or run log. The PM confirmed session 49300 was gone at 23:43. The separately listed broad profile, key-effect, evidence-hash, JSON-depth, digest-pin and importer selections were excluded from the scoped rerun. Earlier interrupted runs, GPU/model/provider calls, live R-261 quality/performance, and base failure replay are also `not_run`.
- `& ./.tmp/pfix/run.ps1 -Mode Mutants` used the root limiter with the same pytest options, `-n 0 -p pfix_mutant --tb=line`, and one regression file per scratch source copy. The plugin verified the loaded module path for each run. Four killed, zero survived. Each pytest exit was 1 from the assertions below.

| Scratch mutant | Observed assertion delta | Pytest counts |
|---|---|---|
| `bound_metadata` | Dependency-only repair recorded 1 unresolved text item, expected 0. | `1 failed, 112 passed in 26.93s` |
| `lost_dependency` | Repair dropping text with an unbound dependency recorded 0, expected 1. | `1 failed, 112 passed in 32.58s` |
| `unordered_visible` | Reordered and duplicate aliases were admitted, expected `RESPONSE_INVALID`. | `2 failed, 39 passed in 21.44s` |
| `visible_type_alias` | Float and boolean aliases were admitted, expected `RESPONSE_INVALID`. | `2 failed, 39 passed in 20.36s` |

- All scoped subprocesses exited. `& ./.tmp/pfix/run.ps1 -Mode Cleanup` removed the owned tree (348,799,519 measured bytes), including the obsolete broad-run fixtures. The first byte count refused a fixture link. The final count used the link entry's metadata and cleanup removed it without traversal. The patch remains uncommitted.

### Handoff

- **Current status:** REVIEWING. Scoped verification complete.
- **What was already done:** Fixed the resolver-state over-count and validated visible keep order and integer membership. Verified 223 cases including six C09 and nine new cases, killed all four mutants, and removed `.tmp/pfix`.
- **What the next agent must do:** Review the uncommitted patch and the scoped evidence.
- **What must not be repeated:** The C09 trace, the 227-file selection for this fix round, or completed checks on the same bytes.
