> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-FIX-282-B attempt 2: delta re-review (opus-fix282-gen-rerev)

- **Reviewer:** `opus-fix282-gen-rerev` (`opus-qa-high`), Claude Opus 5.5, effort high. Fresh session, read-only on tracked files.
- **Scope:** `git diff 01178470 83b9b769` (42 files, +1576/-315), reviewed under decision 112 step 4. Requirements: R-221, R-216, R-219, R-225, R-226, R-239, R-050. Decisions: 278, 282a, 282g.
- **Verdict:** **ACCEPT** (focused-suite result below). Every listed finding is fixed, and no P0-P2 defect turned up in the changed lines. The P3 items go to the PM as residuals or questions.

## Round-1 findings

| Finding | Status | Evidence |
|---|---|---|
| Opus F-1 = Gemini F-01: `n` > 64 refused | fixed | Probe: `resolve_count(65)` and `resolve_count(10000)` are admitted; `10001` raises `RequestParserBoundError`. Tracked: `test_generation_n_bound.py` (n=65 is served and index 64 is fetchable; index 9999 gives 404 and 10000 gives 400). |
| Opus F-2: the generations route and `canvas=none` refuse `n` > `max_n` | fixed | `normalize_generation_calls` (`image_generation.py:590-610`) splits by consecutive seed. `editor_service._run_items_in_order` (`:2065-2096`) is shared by the generations route, `canvas=none` and `images_edit_many`. It runs in order, all or nothing, and gives 504 `*_deadline_infeasible`. The pre-mortem case `n: 9` with batch 2 is tracked: `test_generation_route_serves_n_9_with_batch_2_in_five_calls` checks seeds (5,2),(7,2),(9,2),(11,2),(13,1) and the request digests. |
| Opus F-3: `test_closed_capability_inventory` | fixed | The `json.loads` was removed from `images_edit_endpoint.py`. `precisions` is keyed by canonical text and the value is taken with `next(iter(...))`. `test_json_depth.py` is in the focused run. |
| Gemini F-02 = Opus P3-a: `_CORE_STEMS` prefix rule | fixed | The stems were removed and `_word_cue` matches exact whole words only. Probe: "An exceptional cake", "An absentee ballot", "A lackluster painting" and "A vase of prohibitive cost" give `denial_cues() == ()`. "a cat without a hat" with no ledger refuses; with an untrusted ledger it gives `LEDGER_UNTRUSTED`; with a trusted waiver it gives `negation_scope_unproven`. |
| 8 GB example mirror | fixed | `r3-gen-8gb.example.yaml` mirrors the dev `20261011-200332` rebind (the only remaining dev-only `200332` path is the FLUX local-service concurrency evidence; the example binds it to its own `runs/r3-ready-8gb/` run, `example.yaml:808`). `measured_binding_sha256: null` was added to both generator blocks. `test_r3_gen_8gb_profile.py` is in the focused run. |
| P3-c: Greek final sigma | fixed | Normalization id is now `...-casefold-final-sigma-v3`, and a v2 peer is refused by the literal. Probe: `ΧΩΡΙΣ`, `χωρισ` and `χωρις` all fold to `χωρις`, and `ΌΣΟΣ ΣΟΦΟΣ` folds to `όσος σοφος`, so the result depends on position, not input form. A length change raises (fail-closed). |
| P3-e: measured timing bound to the backend | fixed | `measured_binding_sha256` = `batch_measurement_binding` (runtime, base_url, identity, request). It is required exactly when `status: measured` and recomputed at config load. The measurement script writes it. |
| P3-i: measurement output overwrite | fixed | `output.open("xb")` now runs before any call (`scripts/generation_batch_measure.py`), so an existing file is refused before the calls are spent, and `finally` cannot mask the error. |
| P3-d: task-file hash scope | fixed | It includes `config.py` and the embedding-smoke and gemini-smoke evidence. qwen-http and qwen-service are marked "stale, requalify off the dev machine (decision 280)". |
| Kana and Hangul | fixed (documented) | `configs/README.md:391`, `docs/generation-pipeline.md:112-113`, N083:66-68 and the gate docstring all say `han` admits kana and Hangul with no cue list, so ない and 없는 rely on the ledger. R-F2 is kept. |

## New findings in the delta (none blocking)

| ID | Sev | File:line | Finding | Evidence | Suggested fix |
|---|---|---|---|---|---|
| RR-1 | P3 | `generation_pipeline.py:1021,2640` | **Candidate memory has no budget.** `_Run.candidates` keeps every candidate's bytes in RAM until acceptance, even though each one is also stored by `add_artifact`. Memory is bounded only by n ≤ 10,000, `max_candidate_bytes` (16 MiB in dev), the generation deadline and throughput. Attempt 1's cap of 64 implicitly held a job to about 1 GiB; nothing validates the new worst case. The task file's residual says it is "bounded by the record bound", which is wrong: the record holds hashes, not bytes. | Reasoned along the full path. On H200 (1800 s, 4 concurrent jobs), at 1 s per image and 1.5 MB per PNG, that is about 2.7 GB per job and 11 GB per host, with no check. Not reproduced (no backend). | Either read candidates back from the artifact store for acceptance, or add a configured per-job candidate RAM budget with a named feasibility refusal at admission, such as `generation_memory_infeasible` (n × `max_candidate_bytes` > budget). |
| RR-2 | P3 | `generation_acceptance.py` (sequential verify) | **No feasibility check for verification time at admission.** A large n ends in the named `verification_timeout` cap after all generation compute is spent. It fails closed and is not a hidden refusal, but the check comes late. | Reasoned. | Add a measured per-candidate verification time to the deadline-feasibility check alongside `seconds_per_call`. |
| RR-3 | P3 | `generation_registry.py:141-149`, `image_generation.py:71` | **Two different bounds share one name.** The jobs API refuses above 10,000 as `n_exceeds_request_parser_bound` ("request parser bound"), but the real source is the 4-digit candidate-index grammar (`CANDIDATE_INDEX_DIGITS`, published in `f55961f0` on 2026-10-10, before decision 278). The service routes use `ROUTE_N_PARSER_BOUND = 999_999`. I accept 10,000 as protocol-bound (an admitted candidate must be addressable), but the error text names the wrong limit. | Code reading, plus `git log -S`. | Make the detail say "candidate index route bound", or move to a versioned wider index grammar. |
| RR-4 | P3 | `generation_keyword_gate.py:150-200` | **The never-lifted classification departs from the PM's F-4 rule, in the fail-closed direction.** The PM rule keeps unliftable only cues that "can never be affirmative in their exact form". The implementation keeps every core negator, privative and exceptive unliftable by role, with the reason ATK-NEG-05 (a planner typing "trừ rượu" as ENTITY). This is documented as Q4 (pending user review) and R-F4. R-F4's list is incomplete: it also over-refuses German "noch" ("noch ein Hut"), Polish "tak" ("yes"), French "sauf" ("safe"), "nul" and Portuguese "nada" ("swims"). Separately, the R-F4 line in the task file says homographs "need a ledger lift", but a ledger cannot lift these. | Probe: "sans serif" and "senza" give `negation_scope_unproven` even under a trusted affirmative waiver. "sin", "ne … pas", unmarked "khong" and "missing" lift. | The PM rules on Q4. Complete the R-F4 list and correct its wording. |
| RR-5 | P3 (nit) | `generation_jobs.py:60` | `RECORD_BYTES_PER_CANDIDATE` is commented "Protocol-bound", but the audit row calls it safety-bound. | Code against the task-file audit. | Use one class. |

## Coverage (delta only)

| Dimension | Result |
|---|---|
| Correctness (split, seeds, merge, ordering, all or nothing) | Clean. Property `test_property_split_calls_cover_exactly_the_requested_seeds` passes under explore. Merging refuses a seed gap or an empty list. |
| Edge and failure paths | Clean. A failed call ends the request (`sent == [5, 7]`). A deadline gives 504 with its own code. The parser bound refuses before any batch. |
| Negation class and the never-lifted list | Fixed. RR-4 is P3. `_RUSSIAN_IMAGE` covers every case form of the 5 lemmas and is a superset of the Russian entries in `auto_reference_safety._RAW_IMAGE_NOUNS`. |
| `n` bound under decision 278 | Protocol-bound (RR-3 wording). Record: 1 MiB + 10,000 × 4096 B ≈ 42 MB, which is plausible because the per-candidate summary has a fixed shape and full verdicts go to a separate artifact. Acceptance: RR-2. Memory: RR-1. Progress rewrites are O(n²) bytes, bounded by the deadline. |
| Security and secrets | Clean. There is no new credential path, and `.secrets/` was not opened. |
| Evidence binding | Clean. The 8 GB mirror follows dev. `measured_binding_sha256` is recomputed at load. |
| Configuration audit | Clean apart from RR-5. RR-1 lacks a RAM-budget row. |
| Lifecycle and cleanup | Clean. The ordered loop starts nothing after a failure or cancellation. |
| Tests and docs | Clean. There are tracked tests for every finding, and the docs match the code (kana/Hangul, R-F2). |

## Checks run

- **Import origin:** asserted to be the worktree `src`. `ANTHROPIC_*` variables were unset, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, the canonical `.venv`, and `test_slot.py` for every command.
- **Focused suite:** 127 test modules that import the touched modules (`tests/fixtures/*probe.py` excluded), plus `test_json_depth.py`, `test_r3_gen_8gb_profile.py` and `test_evidence_hash_scopes.py`. Run with `-n 2 -p no:cacheprovider` and `--basetemp` under `.tmp/rerev/`. Result: **12602 passed, 24 skipped (platform), 1 failed** in 19m38s.
  - The failure is `test_editor_service.py::test_short_caller_deadline_does_not_cancel_compatible_sibling`, which saw `max_batch_size` 1 where it expected 2.
  - It is a timing flake under load, not a regression:
    - neither the test nor `EditorManagedService` (`editor_service.py:310-610`) is in the diff (diff hunks start at `:1797`, the routes);
    - the test passed 5 out of 5 runs when rerun alone.
  - It is a P3 note for the PM: a 0.15 s caller deadline is load-sensitive with `-n 2`.
  - `test_json_depth.py`, `test_r3_gen_8gb_profile.py` and `test_evidence_hash_scopes.py` all passed.
- **Explore profile:** `--hypothesis-profile=explore` (2000 examples) on 18 gate, registry, route-split and auto-bundle properties: **18 passed** (79 s).
- **Probes (scratch, now deleted):**
  - negation: 18 passed;
  - `resolve_count` bounds;
  - final-sigma fold.
- **Mutants:** 3, run in scratch copies with only the focused tests. All 3 were killed.
  - M1, `"seed": call.seed + 1` in `normalize_generation_calls`: killed by `test_only_the_parser_bound_and_the_seed_range_refuse_a_count` and another test.
  - M2, the deadline check in `_run_items_in_order` set to `if False`: killed by `test_ordered_loop_stops_before_an_item_that_cannot_fit_and_counts_images`.
  - M3, `_FOREIGN_NEVER_LIFTED` treated as liftable: killed by `test_every_never_lifted_list_has_a_reason_and_holds_only_cues`.

## not_run

- **Ruff and mypy:** not run (decision 111; no suspicion).
- **Full suite:** not run (Ubuntu CI is canonical).
- **Live backend, GPU or VLM:** not run (out of scope; no hardware, network or model calls).
- **RR-1 and RR-2:** reasoned only. There is no backend to measure RAM or verification time.
