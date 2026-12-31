> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KNOWLEDGE-EMBED-TEXT attempt 2: delta re-review (Claude)

Reviewer: QA, Opus 5.5, effort medium (set by the PM brief). Scope: `git diff 42f8ec9 0851ddd`, worktree `.tmp/worktrees/r3-knowledge-embed`. I did not write this code. Read only except this file; nothing staged or committed. Sole reviewer before acceptance (decision 243).

## Verdict: PASS

F-01 to F-07 are fixed as classes. The a1 reproductions no longer reproduce. The PM decision (only `depicts` is admitted) holds on the single projection path. The changed lines show no regression. Four P3 notes remain (wording, docs, test hygiene); none blocks.

## a1 findings re-checked

| a1 | Check | Result |
|---|---|---|
| F-01 hash order | a1 unit reproduction (`Cup`, aliases `Mug/mug/MUG/Beaker/beaker`) under `PYTHONHASHSEED=0..7` | 8 of 8 give `Cup\nAlso known as: Beaker; MUG` (a1: 5 distinct). End to end: tracked `test_same_store_gives_the_same_text_and_snapshot_under_every_hash_seed` (seeds 0-5, text, `snapshot_id`, `records_sha256`, `database_sha256`) passes. Class sweep: the `(fold, value)` key is a total order over a set of distinct strings; no other set or dict-order source reaches the text (`knowledge_text_projection.py:104-118`) |
| F-02 facets | a1 leak probe plus near misses (`Season`, `season `, `locale\n`, `ſeason`, `ﬁ`, `source_url`, `license_id`, `asset_sha256`) | Only `season: winter` is emitted. The name is compared exactly (`:120`) and emitted unaltered. `SEMANTIC_FACET_NAMES` equality with `_FACETS_BY_GATE` is pinned by a test |
| F-02 predicates (PM decision) | Predicates `source_locator`, `color`, `Depicts`, `depicts`+U+200B | All omitted. `SEMANTIC_PREDICATE_FRAMES.get` is an exact lookup (`:111`). `_semantic_text` (`knowledge_index.py:617`) is the only caller of `semantic_text_v2` in `src`, so no second path exists |
| F-03 | `test_records_sha256_and_snapshot_id_bind_the_evidence_document`; curator bundle parametrised over both forms | Present and passing (author M5 and M9 killed) |
| F-04 | `--hypothesis-profile=explore` | 2,000 passing, 505 invalid (`assume`), 5.6 s; the generator now varies facet names, predicates and alias case |
| F-05 | Restore error and doc procedure | `_SnapshotRebuildRequiredError` is raised only for a v1 or projection-mismatched manifest. The candidate path still maps it to 409 through `except Exception` (`knowledge_production.py:2258`). Doc claims verified: all sidecars derive from the `snapshot_path` name (`:610-619`), and the routes `/index/builds`, `/index/status` and `/index/builds/{build_id}/activate` exist (`knowledge_api.py:1561-1585`). See N-02 |
| F-06 | Wording | Fixed in the module, the task file and N076; see N-01 for a new overclaim |
| F-07 | `PreparedKnowledgeIndex.text_projection` and the finalize refusal | Present (`knowledge_index.py:178, 327`); tested in both directions |

## Findings

No P0-P2 findings.

### N-01: P3 (claim wording). The "no URL under any name" invariant overstates the guarantee
- **Where:** `knowledge_text_projection.py:13-15` ("Identifiers, hashes, URLs, licences … values have no path into the text under any field, predicate or facet name") and task file invariant 1.
- **Steps (reproduced):** call `semantic_text_v2` on a `depicts` assertion whose value is `https://cdn.example.org/depicts-url`. The output contains `Depicts: https://cdn.example.org/depicts-url`. An admitted facet value, a label or an alias holding a URL is emitted the same way.
- **Observed vs expected:** the code keeps these free-text fields by design (N076 3.2), so its behaviour is correct, but the prose claims more. The allowlist closes names and fields, not the contents of admitted free-text values.
- **Minimal fix (wording, PM at integration):** "no id, hash, URL, licence or provenance *field* reaches the text; admitted free-text values (labels, `depicts` value, gate facet values) are emitted as written by the curator."

### N-02: P3 (docs). The rebuild procedure omits the `If-Match` header that activation requires
- **Where:** `docs/knowledge-platform.md`, "Changing the index text projection", step 3.
- **Reasoned:** `activate_index` declares `If-Match` as a required header (`knowledge_api.py:1588`), so following the step literally gets a 422. The service test passes `expected_etag=ready.etag`.
- **Fix:** "… then `POST /index/builds/{build_id}/activate` with `If-Match: <etag from the ready build status>`."

### N-03: P3 (diagnostic wording). Any invalid `descriptor.text_projection` is reported as "a version-1 manifest"
- **Where:** `knowledge_production.py:2282-2286`.
- **Reasoned:** a hash-pinned v2 manifest carrying an unknown projection id (for example from a newer build with `semantic_text_v3`) fails validation at `("descriptor", "text_projection")`, and the message calls it a version-1 manifest. The result is still a refusal with the right recovery step, so this is fail-closed and only the wording is wrong.
- **Fix:** use "a manifest of another version or projection", or pass the failing loc into the message.

### N-04: P3 (test hygiene). The hash-seed child process does not assert its import origin
- **Where:** `tests/unit/test_knowledge_text_projection.py:784-795`.
- **Why it matters:** CLAUDE.md §4 requires asserting the `image_correction` import origin in child processes too. The child relies on `PYTHONPATH` order alone; correctness today is not affected.
- **Fix:** have `_hash_seed_probe` print `image_correction.__file__`, and have the parent assert it is under `project_root/src`.

## Mutants (2, copied allowlisted tree `src tests configs contracts prompts scripts`, focused file, `-n 2`)

| Id | Mutation | Result |
|---|---|---|
| R1 | Every manifest `ValidationError` is mapped to the rebuild error (`if True:`) | Killed by `test_a_corrupt_manifest_keeps_the_generic_restore_error` |
| R2 | Facet name compared after NFKC, strip and casefold | Killed by 3 near-miss cases and the Hypothesis property |

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Determinism (F-01 class) | OK | seeds 0-7 unit probe; tracked seeds 0-5 end-to-end test |
| Facet and predicate allowlist (F-02 class, PM decision) | OK; wording N-01 | leak probe with near misses; single-caller sweep; R2 killed |
| Evidence binding (`evidence_document` → `records_sha256` → `snapshot_id`) | OK | tamper test passes |
| Restore and candidate paths, error mapping | OK; N-03 wording | code read at `:2204-2291`; R1 killed; candidate path unchanged (409) |
| Prepared/finalize projection binding | OK | `knowledge_index.py:178, 307-314, 327` |
| Rebuild documentation | OK except N-02 | paths `:610-619`; routes `knowledge_api.py:1561-1597` |
| Configuration | No new setting; literal classes in the task file are correct (`SEMANTIC_*` protocol-bound, seeds test-only) | task file a2 audit delta |
| Tests and property | OK; N-04 | runs below |
| Security and secrets | No finding | no secret paths touched |
| Lifecycle | No finding | the service tests `close()`; no processes left running |

## Commands run
Used the project `.venv` with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src` (import origin asserted, also for each mutant copy), and `TEMP`/`TMP`/basetemp under `.tmp/r3-embed-a2-review/`. Every pytest call went through `test_slot.py`.

| Run | Result |
|---|---|
| `test_knowledge_text_projection`, `test_knowledge_index`, `test_reference_retrieval` (`-n 2`) | 149 passed, 2 skipped (symlinks unavailable) |
| `test_knowledge_auto_bundles`, `test_knowledge_auto_bundle_service`, `test_r3_depth_attempt2`, `test_evidence_hash_scopes` (`-n 2`) | 314 passed |
| Property with `--hypothesis-profile=explore` | 1 passed (2,000 examples) |
| Hash-seed and leak probes (scratch scripts, no pytest) | as reported above |

## not_run
- `ruff` and `mypy`: no concrete suspicion (decision 111).
- `test_r3_integration_union` and `test_auto_reference_off_golden`: no a2 code path changes their inputs beyond what the files above cover; the author ran them green. Full suite: CI and the PM own it.
- Live embedding and threshold re-derivation (N076 3.8), and Linux: out of scope.

## Handoff
- **Current status:** re-review complete; verdict PASS.
- **What was already done:** the a1 reproductions were re-run, each a1 finding was checked as a class, the delta tests and the explore property were run, and 2 mutants were killed.
- **What the next agent must do:** the PM fixes N-01 and N-02 wording at integration; N-03 and N-04 are optional residuals; the PM decides the open predicate-vocabulary item in the task file.
- **What must not be repeated:** the seed and leak reproductions, the delta tests on these bytes, R1 and R2.
- **Cleanup:** scratch `.tmp/r3-embed-a2-review/` removed (about 42 MB); no processes left running.
