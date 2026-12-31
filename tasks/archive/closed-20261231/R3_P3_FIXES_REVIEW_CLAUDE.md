> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-P3-FIXES review (Claude)

- **Reviewer:** `opus-p3-fixes-rev` (`opus-qa-high`), Claude Opus 5.5, effort high. Single pass (decision 112) over `git diff e3f804c1 90d3bd04` in the worktree at `34ddde5e`.
- **Verdict: ACCEPT.** No P0-P2 finding. Four P3 findings and one note follow, none blocking.

## Findings (all P3, nonblocking)

| # | Sev | Bug class | File:line | Reproduction | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P3 | Unicode: incomplete fold sweep | `src/image_correction/sam_count_route.py:108-141`; scan `tests/unit/test_sam_concept_guard.py:299-302` | Probe: every `LATIN` name with STROKE/BAR/LIGATURE/DIGRAPH in the four covered blocks, put through `fold_letters` | 24 letters in the **covered** blocks stay non-ASCII, e.g. `ɵ` BARRED O, `ɟ` DOTLESS J WITH STROKE, `ᵻ`/`ᵾ` SMALL CAPITAL I/U WITH STROKE, `ᴌ`, the `ʣ`-`ʫ` digraphs, `ȸ ȹ`. The scan regex needs one capital letter right after `LETTER`, so names like `BARRED O` and `DOTLESS J WITH STROKE` never enter the expected set. The test name says "every" letter of these blocks; the task file says only Ext-D and non-Latin are left out | Widen the scan (or list these letters as documented exclusions). Folding more is a new rule revision. These are mostly phonetic letters, so a concrete false pass is not plausible |
| F2 | P3 | Fail-closed direction: rule revision is not a superset | `sam_count_route.py:224-230` | `concept_copies_entity("kok","kæk",1)`: v1 True, v2 False; same for `("porn","þorn",1)` | A fold to two letters (`æ→ae`, `þ→th`) can raise the edit distance when the phrase swaps that letter for an unrelated single letter, so v2 lets through a near-copy that v1 refused. Expected (not claimed by the task): every v1 refusal is still refused. Realistic VLM outputs (verbatim, diacritics stripped, `ae`/`a`/`e`) are all caught by v2 | Optionally treat a pair as a copy when it is one under either the v1 or the v2 letters. Or record it as a residual of v2 |
| F3 | P3 | Identity/binding: call-id key ≠ attempt-count key | `count_source_counter.py:537-539` vs `:644-655` | Reasoned: the attempt count filters on `counter_identity_sha256`, but the call id parts (`job, source sha, requirement, attempt-N`) do not include it. If the Claude counter identity changes inside one job (profile changed before a resume), the count restarts at 0 and the plain id is used again | The ledger refuses the reused id, so the target becomes `counter_refused`: fail-closed, no spend, no false pass. Expected: a fresh id | Count all earlier non-reused records of the job, source and requirement, whatever the identity, or put the identity digest in the id parts |
| F4 | P3 | Doc drift (outside the delta, at HEAD) | `configs/README.md:74` | The README says `use: attest` "loads only for `vlm` and `claude` … another route is refused at load until its production reader lands" | `config.py:5560` `COUNT_ATTEST_READER_ROUTES` = {vlm, claude, sam, agreement}, so a sam or agreement attest loads. The README contradicts the code | Rewrite the sentence when the docs are next touched |

**Note:** the origin "sweep" in `test_process_origin.py` is a regex text sweep, not an AST sweep. Its pin check is a substring search for a builder name, so an import alone would satisfy it. For `generate_count_sets` the real-child test (`test_managed_listener_child_names_this_process_package_root`) closes this. There are no other `-m image_correction` launchers in `scripts/`: `b3_launcher_mutations` runs pytest via `-c`, and the others call `nvidia-smi`.

## Answers to the brief

1. **Copy guard `entity_copy_v2`:**
   - Folding is NFKD, then mark stripping, then `casefold`, then the table. Upper-case forms reach the keys through casefold; I checked Ø Đ Ł Æ Œ Þ Ŋ Ƚ Ⱥ Ȼ Ɇ ẞ İ.
   - It folds both sides the same way, so equal spellings stay equal. More folding means more refusals, except for F2.
   - Route identity: `CONCEPT_COPY_RULE` is in `sam_route_identity` (`count_qualification.py:1650`). `copy_guard_distance` raises on any other rule (`:1669`), so the report validator rejects a v1 sam or agreement report at load, and rescoring one is also refused.
   - Hypothesis with `--hypothesis-profile=explore` passed over all 270 tests of the five files (including the 3 new properties and the old ones).
2. **Startup refusal:** correct for claude, sam and agreement, and `qualify_only` still composes. Production passes `_count_route_reader` (`correction_production.py:389,609`). Sweep of `configs/**/*.yaml`: every committed profile is `route: vlm` with `use: qualify_only`, so no reader is needed and no profile changes behaviour (the config validator is not in the delta).
3. **`rescored_from` re-check:** a present source with the wrong sha is refused (`load_report` with `expected_sha256`). So are a failing source and substituted rows; the tests at `test_count_rescoring.py:259-304` cover all three. A **pruned source opens no new false-pass path.** The bound report is pinned by the profile's `report_sha256`. Its own validator re-derives every row against the set, plus the flags, the route reading and the summary/verdict (`count_qualification.py:1105-1185`). That is the same trust a live report gets. When the source is absent, `rescored_from` adds no trust beyond what a live report already has. Its provenance claim is simply not verified, so it should not be cited as evidence.
4. **Claude source counter:**
   - In a running loop, `_run_coroutine` raises before calling the factory, so no coroutine, reservation or request is made. `route_refusal` maps `ClaudeSetupError` to `counter_refused`.
   - Every production caller reaches the mint through `run_non_abandonable_thread` (`correction_jobs_api.py:576,671`, `correction_runtime.py:1654`).
   - Ids: `sha256("\x00".join(parts))`. The attempt ordinal grows with each persisted non-reused record, so ids are unique per re-ask (except F3).
   - Worst case: `controller.complete` with `role_cap` is unchanged, so every re-ask is reserved at `1 + sdk_max_retries` and counted under the per-job cap.
   - No double spend: one serial mint per job; a reused id is a `ClaudeLedgerError`; a crash before the records are stored ends in a fail-closed refusal.
5. **Child-process origin:** the listener gets `{**os.environ, **child_origin_environment()}`, and the real-child test asserts the root and `PYTHONPATH`. The sweep now reads `scripts/` and requires this launcher (see the Note above).
6. **Bound and agreement tests:**
   - `report_bytes_bound`: the multiplicity test is exact (2 for the claim, 1+rows for case id and language, 1 for the entity), with non-ASCII text.
   - Agreement: equality is tested for both member orders and counts 2/3/1, plus the relative SOURCE sibling.
   - `reader_admits`: 576 cases including escalation, with the expected value derived as a closed conjunction.
7. **Manifests:** `count_source_counter.py` is added to the 4 hand lists. The new pin test plus the existing closure-equality test (expected set derived from each root) close the bug class: a missing module now fails the closure test. Not rerun: the PM ran it on `34ddde5e` (98 passed).
8. **Decision 315:** no new operational value. The fold table, rule name and `attempt-N` part are rule or protocol revisions (protocol-bound). The reader requirement, origin pin, in-loop refusal and re-check are safety-bound. The distance stays the profile value. I agree with the task's audit rows.

## Mutants (scratch copy of `src tests prompts configs contracts scripts tasks`, focused tests, `-n 2`)

| # | Mutant | Tests | Result |
|---|---|---|---|
| R1 | startup refusal exempts `agreement` (`candidate_coordinator.py:477`) | `test_sam_count_attestation.py -k needs_its_reader_at_startup` | killed |
| R2 | `again != report` → `False` (`count_qualification.py:2005`) | `test_count_rescoring.py` | killed |
| R3 | translate before casefold (`sam_count_route.py:229-230`) | `test_sam_concept_guard.py` | killed (2 failed) |

## Coverage

| Dimension | Result |
|---|---|
| Correctness, edge/failure paths | F1-F3 (P3); otherwise clean |
| Security, secrets | clean (no `.secrets` access, no credential path in the delta) |
| Evidence binding, attestation | clean (v1 refused, re-check sound, pruned source adds no trust) |
| Configuration audit (315) | clean |
| Lifecycle, cleanup, processes | clean (listener env only; in-loop refusal leaves nothing running) |
| Concurrency | clean (serial mint per job; thread hop verified) |
| Tests | strong; F1 scan gap |
| Docs | delta docs consistent; F4 pre-existing drift |

## Commands (once each)

- `test_slot.py -- .venv python -X faulthandler -m pytest -n 2 --hypothesis-profile=explore` over `test_sam_concept_guard`, `test_count_source_counter`, `test_count_rescoring`, `test_process_origin`, `test_count_set_generation`: `270 passed in 110.03s`.
- Fold and v1-vs-v2 probe (`.tmp/rev/probe_fold.py`, deleted): F1 and F2 above. `image_correction` origin asserted as the worktree `src`.
- Mutants R1-R3 above.

## not_run

- The large attestation and qualification files (`test_sam_count_attestation`, `test_count_qualification`, `test_count_attestation`, `test_claude_count_attestation`) in full: the implementer ran them on the same bytes (rule 111); only the R1 subset ran.
- `test_evidence_hash_scopes`, golden: the PM ran them on `34ddde5e`.
- Ruff and mypy: no concrete suspicion (rule 111).
- GPU, live, network: out of scope.

Scratch under `.tmp/rev/`, plus the `.tmp/hypothesis` cache and the empty `.tmp/tests` my runs created, has been deleted.
