> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KNOWLEDGE-EMBED-TEXT attempt 1: first review (Claude)

Reviewer: QA, Opus 5.5, effort high (set by the PM brief). Scope: `git diff 31246ee 42f8ec9` in worktree `.tmp/worktrees/r3-knowledge-embed`. I did not write this code. Read only; nothing staged or committed.

## Verdict: FAIL

The attempt fails on two P2 findings, both reproduced:
- **F-01:** the semantic text depends on `PYTHONHASHSEED`, so the same store produces different snapshot ids.
- **F-02:** the allowlist admits any facet name, so a URL, licence id or hash can reach the index text.

The main design change, splitting `evidence_document` from the indexed text, is correct. The evidence document is hash-bound, is never embedded or searched, and all three readers use it. Versioning, configuration, golden digests and hash scopes are also correct.

## Findings (most severe first)

### F-01: P2. The semantic projection is not deterministic across processes (alias choice depends on the hash seed)
- **Where:** `src/image_correction/knowledge_text_projection.py:65-73`.
- **Bug:** label values are first collected into a `set`. They are then `sorted(key=_fold)`, which is stable, so values that fold to the same key (`Mug`/`mug`/`MUG`) keep the set's iteration order. That order depends on string-hash randomisation, and `_remember` keeps whichever spelling comes first.
- **Steps (reproduced):**
  1. Unit level: `semantic_text_v2([AssertionTextFacts("Cup", ("Mug","mug","MUG","Beaker","beaker"), "depicts", "Cup")], [])` run under `PYTHONHASHSEED=0..7`. It gave 5 distinct outputs, for example `Cup\nAlso known as: beaker; MUG`, `...Beaker; mug` and `...beaker; Mug`.
  2. End to end: probe script `probe_build.py`. It writes `_corpus()` with the concept labels `{"q1":"Shoulder Board","q2":"shoulder board","q3":"SHOULDER BOARD"}` and builds with `text_projection=semantic_text_v2` through `build_and_activate_knowledge_index`. Run under seeds 1-6, it gave three different alias lines and three different identities: `snapshot-5a2be71f…`/`79d7e2c5…`, `snapshot-3ad0f9ad…`/`54fbfc28…` and `snapshot-138bdab3…`/`0e060109…` (`records_sha256` prefix after each slash).
- **Observed vs expected:**
  - Observed: one unchanged store yields a different embedded text, `records_sha256`, `database_sha256` and `snapshot_id` per process.
  - Expected: N076 test 1 requires "byte-stable output across runs".
- **Why it matters:** the embedded string differs between builds, so the dense vectors, raw cosines and the N076 3.8 threshold re-derivation are not reproducible. The snapshot identity that bundles quote cannot be recomputed from the store.
- **Minimal fix:**
  - Replace the set with a deterministic order, for example iterate `sorted({_clean(v) for v in item.label_values if _clean(v)}, key=lambda v: (_fold(v), v))` and filter with `_remember`.
  - Add a test that pins the winner (for example `Also known as: MUG` for `("mug","MUG","Mug")`), plus one subprocess test under two `PYTHONHASHSEED` values.
- **Class:** hash-order dependence in evidence-bound output.
- **Sibling sweep:** each of these is deterministic:
  - facets: `sorted(known_facets)`
  - assertions: sorted by `assertion_id` in `_project_snapshot`
  - predicate and depicts lines: `_remember` inside ordered loops
  - `_evidence_document`: `canonical_json_bytes`, `sort_keys`
  - `_record_sha256`: `_canonical_value` sorts sets
  - FTS rows: inserted in `record_id` order
  - `canonical_json_v1`: unaffected, because the label mapping is serialised with sorted keys

  The set comprehension is the only instance.

### F-02: P2. The allowlist is a field allowlist, not a vocabulary allowlist: arbitrary facet names (and predicates) put URLs, licences and hashes into dense and lexical text
- **Where:** `src/image_correction/knowledge_index.py:629-633`, where every `FacetState.KNOWN` facet is passed whatever its name. Also `knowledge_text_projection.py:84-89`.
- **Background:** N076 3.2 says facet names are "the protocol vocabulary of `_FACETS_BY_GATE`". The module docstring says "Identifiers, hashes, URLs, licences … have no path into it, so a new payload field is excluded until a rule here names it". `ApplicabilityPayload` only bounds facet-name length (`knowledge_contracts.py:225-233`), so the store accepts any name.
- **Steps (reproduced, probe `probe_leak.py`):** call `_semantic_text` on the `_corpus()` records with these facets: `source_url=known "https://cdn.example.org/ref/a.png"`, `license_id=known "CC-BY-4.0"`, `asset_sha256=known "a"*64` and `season=known "winter"`. Add a second assertion with `predicate="source_locator"` and `object_or_value="urn:official:insignia:2026"`.
- **Observed output:**
  ```
  blue shoulder insignia
  color: blue
  source locator: urn:official:insignia:2026
  asset_sha256: aaaa…a
  license_id: CC-BY-4.0
  season: winter
  source_url: https://cdn.example.org/ref/a.png
  ```
- **Expected:** only gate-vocabulary facets (`jurisdiction`, `locale`, `organization`, `branch_or_unit`, `role`, `role_or_duty`, `rank`, `version`, `valid_time`, `depiction_time`, `season`, `season_or_climate`) reach the text.
- **Why it matters:**
  - This is the brief's first invariant, and the module's own fail-closed claim, and both are violated.
  - Key and URL tokens are exactly the shared noise N076 2.4 measured (more wrong-concept lexical matches). N076 test 6 requires that a query made of a URL host does not match.
  - Facets outside the vocabulary are never gate inputs (`_evaluate_gates` iterates `_FACETS_BY_GATE`), so nothing designed them to be searchable.
- **Minimal fix:**
  - In `_semantic_text`, keep only `name in AUTO_FACET_NAMES`, the same set as `_FACETS_BY_GATE` (define it in `knowledge_index` to avoid an import cycle).
  - Extend the Hypothesis property with sentinel facet names.
- **Predicate sibling (needs a PM/user decision, not a defect against N076):** rule 3 of N076 renders `{predicate}: {value}` for any non-`depicts` string predicate, so the `source locator: urn:…` line follows the design as written. To make the invariant a true allowlist, either name the admitted predicates (`depicts` plus explicitly listed attribute predicates) or record a residual. In both cases correct the module docstring and N076 3.4.
- **Class:** record-supplied keys treated as allowlisted.
- **Sweep:**
  - Facet names: open (defect).
  - Predicates: open (design).
  - Label keys: never read (correct, M4 killed by the author).
  - Label values, preferred label and depicts value: free text by design.
  - Qualifiers, ids, selector and review fields: not read (property test covers them).
  - Source document, publisher, provenance, rights, transfer: not read (the real-corpus test covers them).

### F-03: P3. Test gap: nothing proves `records_sha256` covers `evidence_document`; there is also no curator-bundle test under `semantic_text_v2`
- **Steps (reproduced):**
  - Mutant mA: `_record_sha256` dumps with `exclude={"evidence_document"}` (`reference_retrieval.py:872`). It survived 358 focused tests: `test_reference_retrieval`, `test_knowledge_text_projection`, `test_r3_depth_attempt2`, `test_knowledge_index`, `test_knowledge_auto_bundle_service`, `test_knowledge_auto_bundles` and `test_r3_integration_union`.
  - Mutant mC: `_snapshot_selection` reads `searchable_text` again. It was killed only by the depth tests that set the two fields apart. No test freezes a curator bundle under `semantic_text_v2`; the author's form-parametrised test covers the automatic path only.
- **Today's code is correct:** `model_dump` includes the field, and I traced the binding chain `_record_sha256` → `records_sha256` → FTS metadata → `database_sha256` → `snapshot_id`, plus the pointer-pinned manifest. This is a coverage gap on the brief's central question, not a wrong result.
- **Minimal fix:**
  - Add a test where a snapshot differs from a built one only in one record's `evidence_document`; `activate()` must raise "snapshot record manifest is invalid".
  - Parametrise one curator `freeze_bundle` test over both forms.
- **Class:** binding without a tamper test.
- **Sweep:** every other field is covered by existing tamper tests: `searchable_text` (lexical consistency check, `reference_retrieval.py:681`), `vector`, and the descriptor `text_projection` (mB killed by `test_snapshot_binds_text_projection_and_activation_refuses_a_mismatch`).

### F-04: P3. The allowlist property cannot hunt: a hard-coded `max_examples=40` overrides the `explore` profile, and the risky inputs are fixed
- **Where:** `tests/unit/test_knowledge_text_projection.py:186`.
- **Steps (reproduced):** `--hypothesis-profile=explore` on `test_ids_hashes_urls_and_label_keys_never_reach_the_semantic_text` finished in 1.43 s (40 examples).
- **What the generator varies:** only ids and hashes. These are fixed:
  - facet names (`season`)
  - the predicate (`depicts`)
  - the object (= label)
  - one alias, with no case variants

  So the property could find neither F-01 nor F-02.
- **Fix:** drop the per-test `max_examples` so the profiles apply. Generate sentinel facet names and predicates, and case-variant label lists.
- **Reviewer probe:** a scratch property at 2,000 examples checked these invariants: no empty or blank lines, no over-bound output, collapsed whitespace, label-order independence up to fold. It passed.

### F-05: P3 (operability, docs). A projection switch or the v1-to-v2 upgrade makes the knowledge service refuse to start, with no documented recovery
- **Reasoned:** `ConcreteKnowledgeProductionService.__init__` calls `_load_active_snapshot` (`knowledge_production.py:655`). An active pointer to a v1 manifest, or to a snapshot built under the other projection, raises `KnowledgeRuntimeConfigurationError("active knowledge snapshot could not be restored")`. The author's restart tests reproduce this.
- **Consequence:** the `dev.yaml` comment "Changing it needs an index rebuild" cannot be followed through the service API, because the service will not start to accept a build. Recovery requires one of two undocumented steps:
  - delete the hidden `.<snapshot>.active-manifest.json` pointer, or
  - give the new form its own `knowledge.index.snapshot_path`.

  The same pattern already exists for embedding identity changes. Fail-closed, so non-blocking.
- **Fix:** document the procedure at acceptance (recommended: a new `snapshot_path` per projection), or decide on an explicit operator reset.

### F-06: P3 (claims, wording)
- `tasks/R3_KNOWLEDGE_EMBED_TEXT_TASK.md` says "v2 bundles stay readable only as history". In fact a stored `auto-threshold-set-v2` bundle now fails `AutoReferenceBundle` validation (`AutoThresholdSet.version` is `Literal["auto-threshold-set-v3"]`). `_load_auto_bundle` maps that to 500 `auto_bundle_invalid` (`knowledge_production.py:1677-1682`), so these bundles are refused, not readable. This is fail-closed; only the wording is wrong (reasoned).
- `knowledge_text_projection.py:23-25` ties `MAX_PROJECTION_CHARACTERS` to "an 8192-token window", but the embedding model is configurable (EmbeddingGemma profiles have other windows). The configured `max_input_characters` is the real enforcement. Reword it as a projection sanity cap.

### F-07: P3 (hardening). A prepared index does not record its projection
- **Bug:** `PreparedKnowledgeIndex` (`knowledge_index.py:173-177`) does not carry the projection it was built with. `finalize_knowledge_index_build`, which is exported in `__all__`, stamps the descriptor from its own `settings.text_projection`. A caller that finalized with different settings would get a descriptor that mislabels the text.
- **Current impact:** none. Every caller (`knowledge_index.py:255/267`, `knowledge_production.py:1930/1999`) passes the same settings object, so there is no wrong result today.
- **Fix:** store the projection in the prepared object and refuse a mismatch in finalize.
- **Sibling:** the embedding model, revision and dimensions in `IndexEmbeddingRequest` are not compared at finalize either (pre-existing).

## Non-blocking notes
- The `text_projection` row in the FTS `metadata` table is never read back. The descriptor copy is the one enforced, and it is bound by the pointer-pinned manifest hash. That is acceptable, because the row is still covered by `database_sha256`.
- The `* 8` per-record manifest allowance is justified. The manifest holds two strings, each at most `max_input_characters` (the embedding service bounds the semantic text and the new build check bounds the evidence document). `_encode_json` uses `ensure_ascii=False`, so a character is at most 4 bytes; the escaped controls already present in the evidence JSON cost about 7 bytes per 6 characters. The database bound stays `* 4` because the database stores only `searchable_text`.

## Coverage table

| Dimension | Result | Evidence |
|---|---|---|
| Allowlist (ids, hashes, URLs, licences, lifecycle, provenance) | **F-02** (facet names; predicate design residual) | probe `probe_leak.py`; code `knowledge_index.py:609-637` |
| Determinism and byte stability | **F-01** | seeds 0-7 unit probe; seeds 1-6 end-to-end build |
| Empty refusal and over-bound refusal without truncation | OK | `knowledge_text_projection.py:91-94`; tests; scratch property (2,000 examples) |
| `evidence_document` in `records_sha256` and snapshot id; never embedded or searched | OK in code; **F-03** test gap | `reference_retrieval.py:269-295, 871-880`; embedding request uses `searchable_text` only (`knowledge_index.py:306`); FTS inserts `searchable_text` only |
| All bundle readers use `evidence_document` | OK | sweep of `src`, `scripts`, `tests`, `contracts` and `docs`: only `snapshot_asset`, `snapshot_authorization` and `_snapshot_selection` parse it; no other `searchable_text` JSON parser remains |
| Version binding: descriptor, FTS metadata, v2 manifest, threshold set v3 from the live setting | OK | `reference_retrieval.py:277, 315, 351`; `knowledge_production.py:512, 1450`; mB killed |
| Activation and restore refuse a mismatch in both directions; v1 refused | OK; operability **F-05** | restart tests (both directions); candidate load maps to 409 |
| No path mixes forms | OK in current callers; **F-07** hardening | caller sweep |
| Configuration: required key, 16 profiles, override and refusal tests, literal classes | OK | the config diff is exactly comment + key in all 16 `lexical_backend` profiles; no profile outside `configs/`; refusal and override tests pass |
| Manifest allowance `* 8` | justified | note above |
| Eight golden digests | explained by the delta only | the config diff adds only `text_projection` and a comment; `test_auto_reference_off_golden.py` passes |
| Five hash scopes | OK | the 4 implementation tuples gained the module; `test_evidence_hash_scopes` passes; `embedding_live_smoke` and `gemini_smoke` list direct files, not closures, so no gap |
| `r3_depth_inventory.json` edits | OK | the 3 rows match; the head and base mismatch sets are identical (7 missing, 2 extra rows, all outside this delta) |
| Claimed pre-existing failures on `12e6ecf` | confirmed | all 3 fail on a `git archive 12e6ecf` copy |
| Security and secrets | no finding | no secret paths touched; text index is internal (not in API responses) |
| Lifecycle and cleanup | no finding | no processes started by the delta |
| Tests | **F-03**, **F-04** | |
| Docs | deferred to acceptance per decision 113; wording in **F-06** | the N076 facet-vocabulary statement and the code currently disagree (F-02) |

## Commands run
All runs used the project `.venv`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src`, and the import origin asserted. Every pytest call went through `test_slot.py` with `-n 2` or serial. Basetemp, `TEMP` and `TMP` were under `.tmp/r3-embed-review-claude/`.

| Run | Result |
|---|---|
| Delta set (12 files): `test_knowledge_text_projection`, `test_reference_retrieval`, `test_knowledge_auto_bundles`, `test_knowledge_auto_bundle_service`, `test_knowledge_index`, `test_r3_depth_attempt2`, `test_r3_integration_union`, `test_auto_reference_off_golden`, `test_evidence_hash_scopes`, `test_json_depth`, `test_automatic_config`, `test_auto_reference_atk_table` | 727 passed, 2 skipped (symlinks unavailable), 3 failed: the three pre-existing failures |
| Same 3 tests on a base `12e6ecf` copy | 3 failed, 103 passed (pre-existing confirmed) |
| `--hypothesis-profile=explore` on the allowlist property | 1 passed in 1.43 s (see F-04) |
| Scratch property probe, 2,000 examples | 1 passed |
| One representative each: `a8`, `a8_fix1`, `a8_regressions`, `a8_storage`, `a9::test_retry_digest_changes_only_in_auto_mode`, `a9_fix1`, `execution`, `use_guard`, `release_gate`, `revocation`, `stage`, plus the `authority` and `one_door` tests named by the author | 49 passed (parametrised cases included) |
| Mutants (copied allowlisted tree, focused tests) | mA (`evidence_document` excluded from the record hash): **survived** 358 tests (F-03). mB (FTS metadata `text_projection` removed): killed by `test_snapshot_binds_text_projection_and_activation_refuses_a_mismatch`. mC (curator reader back on `searchable_text`): killed by 3 depth tests |

## not_run
- `ruff` and `mypy`: no concrete suspicion (decision 111).
- Full suite: CI and the PM own it.
- The remaining `test_auto_reference_*` cases beyond one representative per group: excluded by the brief.
- Live embedding, cosine and lexical quality on the real package: needs the embedding service (N076 3.8). Not in scope.
- Linux: not run.

## Handoff
- **Current status:** review complete; verdict FAIL (F-01, F-02 at P2).
- **What was already done:** every dimension in the coverage table. Base failures confirmed, digests and scopes explained, three mutants run.
- **What the next agent must do:**
  1. Fix F-01 and F-02 (facets) as classes, with tests for both, and fold in F-03 and F-04.
  2. Get the PM's decision on the predicate vocabulary (F-02 sibling) and F-05.
  3. The PM fixes the F-06 wording at integration.
  4. Re-review covers the delta only.
- **What must not be repeated:** the base-failure confirmation, the digest and scope analysis, the inventory comparison, and the representative `auto_reference` runs, unless those files change.
- **Cleanup:** my scratch tree `.tmp/r3-embed-review-claude/` was removed; no processes are left running. The empty `.tmp/tests/` directory, created by the test fixtures, was left in place.
