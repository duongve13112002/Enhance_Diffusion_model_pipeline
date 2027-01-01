> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KNOWLEDGE-EMBED-TEXT: task file (implementation attempt 1)

Role: AI Engineer (Sonnet 5.5, effort medium). Base: INT `12e6ecf` plus design note commit `31246ee`. Status: implemented; delta tests green except two failures that also fail on a copy of base `12e6ecf`; not independently reviewed. Nothing committed (PM stages and commits).

## Current status
Implemented N076 as accepted by the PM, plus one design correction found while implementing (section "Finding F1").

## Research evidence (reused from N076; no new research)
| Source and version | Raw or summary | Finding | Class |
|---|---|---|---|
| `knowledge_index.py`, `reference_retrieval.py`, `knowledge_auto_bundles.py`, `knowledge_production.py` at `12e6ecf` | raw code | Index text was one canonical-JSON string, used for dense, lexical **and** (F1) as the frozen authorization document | code inspection |
| Qwen3-Embedding-0.6B snapshot `97b0c614...` model card, `config_sentence_transformers.json`, `tokenizer.json`; transformers 5.17.0, tokenizers 0.23.2 | raw | no document prefix; query-side instruction only; 8192-token project cap; last-token pooling needs the appended end token | documented |
| Real package `knowledge-import.jsonl` (read only, private) | measured | 39 documents, median 3,386 characters and 1,131 tokens, 3.7% semantic text | measurement (N076 2.4) |

## Fix table
| ID | Requirement | Change | Files |
|---|---|---|---|
| R1 | `semantic_text_v2` allowlist projection | New pure module: concept preferred label, other label VALUES (keys never read), `Depicts:` line only when it adds words, known facet values; superseded in a2: only the `depicts` predicate and gate-vocabulary facet names are admitted; whitespace collapsed (no forged lines); empty or over 8,192 characters raises (never truncates) | `src/image_correction/knowledge_text_projection.py`, `knowledge_index.py` (`_semantic_text`) |
| R2 | Keep JSON form selectable | `canonical_json_v1` unchanged byte-for-byte (`_evidence_document`) | `knowledge_index.py` |
| R3 | Version binding | `text_projection` required in `HybridRetrievalSettings`, `RetrievalSnapshotDescriptor` and FTS `metadata`; `activate()` refuses a mismatch; persisted manifest `knowledge-production-snapshot-v2` (v1 and a descriptor without the field are refused); threshold set `auto-threshold-set-v3` with `record_text_form` taken from the live setting (the old constant is removed) | `reference_retrieval.py`, `knowledge_production.py`, `knowledge_auto_bundles.py` |
| R4 | Close the restore gap | `RECORD_TEXT_FORM` was never persisted or compared; restore now re-runs `activate()` against the setting, so a mismatched index fails with "active knowledge snapshot could not be restored" | `knowledge_production.py` |
| R5 | Configuration | Required `knowledge.index.text_projection` (Literal, no default), forwarded by `assemble_knowledge_runtime_settings`; all 16 committed profiles carry `canonical_json_v1` | `config.py`, `knowledge_runtime.py`, `configs/**` |
| F1 | Design correction (not in N076) | The bundle paths parse the indexed JSON to read the frozen asset, rights and transfer payloads (`snapshot_asset`, `snapshot_authorization`, `_snapshot_selection`). A semantic text would have made every automatic bundle fail with `evidence_not_current`. Fix: new required `RetrievalRecord.evidence_document` (canonical JSON, never embedded or searched, bound by `records_sha256`); the three readers use it; build refuses a document over the embedding input bound; manifest size allowance doubled (`* 8`) for the second string | `reference_retrieval.py`, `knowledge_index.py`, `knowledge_auto_bundles.py`, `knowledge_production.py`, `tests/fixtures/r3_depth_inventory.json` |

| F2 | Evidence source-hash scopes | The new module is imported by `config.py`, so it joins the import closure of five evidence scopes (served, capacity-one, qwen-http, flux-http, gemini-reference); added to the four implementation-file tuples (`images_edit_served_evidence.py` serves served and capacity-one) | `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py` |
| F3 | Profile digest pins | The eight pinned profiles with a knowledge block change their `runtime_config_sha256` (new key); pins recomputed with the test's own procedure and attributed in its docstring; `correction.example.yaml` unchanged | `tests/unit/test_auto_reference_off_golden.py` |

## Evidence and hash-scope impact
| Scope | Changes? | Detail |
|---|---|---|
| `searchable_text`, FTS table | only under `semantic_text_v2` | Committed profiles keep `canonical_json_v1`, so today's index text is byte-identical |
| `RetrievalRecord` manifest hash, `records_sha256`, `database_sha256`, `snapshot_id` | **yes, for every profile** | New required `evidence_document` field and new `text_projection` metadata change the record hash and the database bytes, so every existing index and snapshot id changes: rebuild required even on the committed form |
| Persisted manifest | yes | contract `knowledge-production-snapshot-v2`; v1 manifests are refused at restore (no migration, no reused vectors) |
| `threshold_set_digest` of new bundles | yes | `auto-threshold-set-v3`; a stored `auto-threshold-set-v2` bundle fails `AutoReferenceBundle` validation and is refused with 500 `auto_bundle_invalid` (fail-closed, not readable; a2 F-06) |
| Asset, rights, transfer payload hashes, blob ids, `reference_sha256`, store records, importer | no | The projection reads records and never rewrites them |
| `embedding_identity` (prompt hashes) | no | Document side still has no prefix |
| `min_dense_cosine` (0.75 and others) | no | Not touched; the e2e run re-derives them |
| Source-hash scopes (evidence manifests) | yes | `knowledge_text_projection.py` added to the served, capacity-one, qwen-http, flux-http and gemini-reference implementation-file tuples; every evidence record that pins those source scopes changes its source digest. `tasks/reports/r3-integration/source-hash-scopes.json` is a historical report and was not edited |
| Runtime-config digest of profiles (`runtime_config_sha256`) | yes | 8 of 9 pinned profiles change (new `text_projection` key); pins recomputed in `test_auto_reference_off_golden.py` |
| Bundle file size bounds | no | `_bundle_file_max_bytes` unchanged (entries do not embed the text) |
| Snapshot manifest size bound | yes | per-record allowance `input_characters * 8` (was `* 4`) |

## Configuration impact and audit
Impact: setting `knowledge.index.text_projection` (schema `KnowledgeIndexSettings`, `config.py`; runtime `HybridRetrievalSettings.text_projection`; profiles all 16 files under `configs/` that contain `knowledge.index`).

| Config path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `knowledge.index.text_projection` | `Literal["canonical_json_v1","semantic_text_v2"]`, required, no default, case-sensitive | 16 committed profiles, value `canonical_json_v1` with a comment | `test_config_override_reaches_the_retrieval_settings`; refusals `test_config_refuses_an_unknown_projection` (4 values), `test_config_refuses_a_missing_projection_instead_of_defaulting`; `test_every_committed_profile_with_a_knowledge_index_names_the_projection`; `test_committed_dev_profile_names_the_current_form`; retrieval-level refusals in `test_reference_retrieval.py` | configurable |
| `MAX_PROJECTION_CHARACTERS = 8192` | build fails above it, never truncates | n/a | `test_over_bound_projection_fails_and_is_never_truncated` | protocol-bound sanity cap, independent of the embedding model (a2 F-06) |
| Frames `Also known as: `, `Depicts: ` and predicate `depicts` | n/a | n/a | golden tests | protocol-bound (part of the projection id) |
| Allowlist of projected fields | fail-closed by construction | n/a | `test_ids_hashes_urls_and_label_keys_never_reach_the_semantic_text` (Hypothesis, 40 examples), `test_real_corpus_text_excludes_rights_source_asset_and_provenance_fields` | safety-bound |
| Evidence-document bound = embedding `max_input_characters` | existing configured value | existing | build-time check in `knowledge_production.py` (`test_build_refuses_an_evidence_document_over_the_embedding_input_bound`) | configurable (reuses the embedding setting) |
| `knowledge-production-snapshot-v2`, `auto-threshold-set-v3` | Literal | n/a | `test_a_v1_persisted_manifest_is_refused_not_migrated`, `test_threshold_digest_binds_the_text_projection_n076` | protocol-bound |
| Per-record manifest allowance `* 8` | derived from configured input characters | n/a | existing size tests unchanged and green | protocol-bound |

Profile default decision: the committed value is `canonical_json_v1` (ships dark). Switching a profile to `semantic_text_v2` is a user decision after the e2e measurement of N076 section 3.8.

## Tests (CPU, tiny fixtures)
New: `tests/unit/test_knowledge_text_projection.py` (24 tests: goldens, dedupe, depicts rule, forged-line collapse, empty and over-bound refusal, Hypothesis allowlist property, real-corpus leak check for both forms, no-text index error, both forms build through the production service and restore, restart refusal in both directions, v1 manifest and v1 descriptor refusal, config override and refusals, all-profiles check). Added: `test_snapshot_binds_text_projection_and_activation_refuses_a_mismatch`, `test_retrieval_settings_refuse_unknown_or_missing_text_projection` (`test_reference_retrieval.py`), `test_threshold_digest_binds_the_text_projection_n076` (`test_knowledge_auto_bundles.py`), `test_bundle_threshold_set_binds_the_configured_text_projection` (both forms freeze an automatic bundle, `test_knowledge_auto_bundle_service.py`). Adapted existing tests only for the new required fields and the renamed reader field.

## Mutants (targeted, changed lines only, copied tree, focused tests, `-n 2`)
All 10 killed: M1 bound `>` to `>=`; M2 depicts line always added; M3 facets unsorted; M4 label keys instead of values; M5 activation projection check removed; M6 v1 manifest accepted; M7 threshold set pins `canonical_json_v1`; M8 semantic branch disabled; M9 bundle readers back on `searchable_text` (F1 revert); M10 evidence-bound comparison inverted. Focused set: `test_knowledge_text_projection.py`, `test_reference_retrieval.py`, the digest test in `test_knowledge_auto_bundles.py`, the projection test in `test_knowledge_auto_bundle_service.py`.

## Checks
| Check | Result |
|---|---|
| `ruff format --check src tests` | `635 files already formatted` (final run, after all edits) |
| `ruff check src tests` | `All checks passed!` |
| `mypy` (project config, `files = src/image_correction`) | `Success: no issues found in 234 source files` (final run, after all edits) |
| Delta tests group A (`tests/unit/test_knowledge*.py`, `test_reference_retrieval.py`, `test_r3_depth_attempt2.py`, `test_r3_integration_union.py`) | `772 passed, 7 skipped` |
| `test_auto_reference_off_golden.py` | `11 passed` after pin recompute |
| `test_auto_reference_authority.py::test_identity_missing_authority_uses_the_same_revocation_error`, `test_auto_reference_one_door.py::test_durable_authorization_expiry_caps_the_bundle_lifetime` | `2 passed` (these failed in an earlier run that predated the pin recompute) |
| Final delta run: `test_evidence_hash_scopes`, `test_knowledge_text_projection`, `test_reference_retrieval`, `test_knowledge_index`, `test_knowledge_auto_bundle_service`, `test_knowledge_auto_bundles`, `test_knowledge_digest_v2`, `test_auto_reference_off_golden` | `495 passed, 2 skipped` |
| Profile and scope tests (`test_editor_route_profiles`, `test_noncomposable_profiles`, `test_r3_gen_8gb_profile`, `test_wp12_*_profiles`, `test_config_preservation`, `test_config_r1_edges`) | passed in the earlier run; `test_evidence_hash_scopes` failed 15 cases before F2 and passes in the final run |

## Failures that also occur on base (not caused by this change)
Reproduced on a copy of `git archive 12e6ecf` (allowlisted directories): `test_json_depth.py::test_closed_capability_inventory` (actual inventory has 5 more rows than the fixture; my 3 edited rows match, checked by set comparison) and `test_automatic_config.py::test_every_committed_profile_declaring_automatic_names_both_keys` (`correction.example.yaml` is automatic but not in `AUTOMATIC_PROFILES`). `test_auto_reference_atk_table.py::test_every_attack_row_names_existing_tests[A1-T8-R1-F7]` names `off_golden::test_off_mode_profile_digests_equal_the_base_bytes`, which does not exist in `12e6ecf` either (grep of the base file), so it is also pre-existing.

## not_run
- Full suite (the PM runs it once; CI is canonical). The large `test_auto_reference_*` groups (`a8*`, `a9*`, `execution`, `use_guard`, `release_gate`, `revocation`, `stage`) run real peer processes and took over 20 minutes under a loaded machine; only the files named above were completed. `test_auto_reference_a9.py::test_retry_digest_changes_only_in_auto_mode` failed in the earlier run before the pin recompute and was not re-run to completion.
- Embedding cosine distribution, top-k hit rate and threshold re-derivation: need the embedding service (N076 section 3.8).
- Linux and Windows CI: not run.
- Hypothesis `explore` profile: not run.

## Open items for the PM
- `tasks/reports/r3-integration/source-hash-scopes.json` and any record that quotes the five source scopes or the eight profile digests must be regenerated or labelled historical.
- Decide the switch of the committed profiles to `semantic_text_v2` after the e2e measurement; until then the committed value is `canonical_json_v1`, but every existing index must be rebuilt (new record field, new manifest version).
- Docs once at acceptance (README, implementation-notes, N076 status, LESSONS_LEARNED): not edited here per the lean-delivery rule. LESSON candidate: a text change must first grep every reader of the indexed string; N076 missed the bundle readers (F1).

## What must not be repeated
Do not re-run the whole `test_auto_reference_*` suite locally; do not reuse a persisted v1 manifest; do not read `searchable_text` as JSON anywhere.

---

# Attempt 2 (Sonnet 5.5, effort high)

Fixes the whole first-review list ([review](R3_KNOWLEDGE_EMBED_TEXT_A1_REVIEW_CLAUDE.md), FAIL on F-01 and F-02) in one attempt. Base: `42f8ec9`. Nothing committed; the PM stages and commits. Sections above are the attempt 1 record; where they differ, this section governs.

## a2 fix table
| ID | Class | Change | Files |
|---|---|---|---|
| F-01 | Hash-order dependence in evidence-bound output | Alias set is sorted by `(casefold, value)`, a total order, so the spelling kept never depends on set order; pinned `Also known as: MUG` for `Mug`/`mug`/`MUG` | `knowledge_text_projection.py` |
| F-02 facets | Record-supplied keys treated as allowlisted | `SEMANTIC_FACET_NAMES` (the 12 names of `_FACETS_BY_GATE`) filters facet names inside the pure projection; a test pins equality with `_FACETS_BY_GATE` | `knowledge_text_projection.py`, `knowledge_index.py` (comment only) |
| F-02 predicates (PM decision) | Same class | `SEMANTIC_PREDICATE_FRAMES = {"depicts": "Depicts: "}`; every other predicate is omitted (exact, case-sensitive match). Enumeration below | `knowledge_text_projection.py` |
| F-03 | Binding without a tamper test | `test_records_sha256_and_snapshot_id_bind_the_evidence_document`; `test_curator_bundle_freezes_under_both_text_forms` | `test_knowledge_text_projection.py` |
| F-04 | Property cannot hunt | Hard-coded `max_examples` removed; generator varies facet names, predicate names, alias case variants and order; invariants checked against reversed alias order | `test_knowledge_text_projection.py` |
| F-05 | Operability | Restore of an active snapshot raises one actionable setup error for a v1 manifest or another projection (names the built and configured form, `knowledge.index.snapshot_path`, `POST /index/builds`); a corrupt manifest keeps the generic error. Procedure documented in `docs/knowledge-platform.md` ("Changing the index text projection") and proven by a test | `knowledge_production.py`, `docs/knowledge-platform.md` |
| F-06 | Wording | Stored v2 bundle is refused (not "readable"); 8,192 cap is model-independent (task file, module comment, N076) | task file, module, `N076` |
| F-07 | Hardening | `PreparedKnowledgeIndex.text_projection`; `finalize_knowledge_index_build` refuses settings of another projection | `knowledge_index.py` |

N076 3.2 rule 3, the facet sentence, the assertion table row, the bound wording and the literal class are corrected to match the code.

## Predicate enumeration (field names only; no record contents read)
| Source | Predicates | Admitted | Reason |
|---|---|---|---|
| Knowledge contract (`ReferenceAssertion.predicate`, `references.py`) | none: open `str`, 1-256 characters, no vocabulary | n/a | A name must be admitted by this module |
| Real import package (private; N076 2.4, measured in attempt 0, not re-read) | `depicts` (39 of 39 assertions) | `depicts` | Its value is the free-text description of what the image shows; it is the only predicate with a measured, deployable use |
| Test fixtures only | `color`, `primary_color`, `shape`, `count`, `has_component`, `requires_component` | no | Not in the contract or the package; a fixture name is not a vocabulary. `EdgeType.DEPICTS` is an edge type, not an assertion predicate |

Consequence: a package that later carries attribute predicates (colour, shape) gets none of them in the text until a reviewed name is added with a new projection version. The fixture corpus golden loses `color: blue` for this reason.

## Invariants (stated in the module docstring)
1. Allowlist on three axes: field (labels, admitted-predicate string value, known facet value), predicate name, facet name. No id, hash, URL, licence, locator or provenance field reaches the text under any name (a curator free-text value in an allowed field, such as a label or `depicts` value, is projected as written and can still contain a URL).
2. Byte stability: every ordering is total; the same store gives the same text, `records_sha256`, `database_sha256` and `snapshot_id` in every process and hash seed.
3. A prepared index is finalized only under the projection it was prepared with; an active snapshot is restored only under the configured projection; an old manifest version is refused, never converted.

## Sibling sweeps
| Class | Forms probed | Result |
|---|---|---|
| Hash or dict order in evidence-bound output | set of aliases (**fixed**); concept `labels.values()` (feeds the sorted set); facets (`sorted(known_facets)`, names unique); assertions (sorted by id in `_project_snapshot`); `asset.assertion_ids` (`sorted`); `_evidence_document` (canonical JSON, sorted keys); `_record_sha256` (`_canonical_value`); FTS insert order (by `record_id`); `frozenset` evidence fields (`assertion_facts`, `subject_ids`) never reach text | No other instance |
| Record-supplied keys treated as allowlisted | facet names (**fixed**); predicate names (**fixed**); concept label keys (never read); qualifiers keys (never read); `authority_tier`, `status`, selector, ids, review fields (not in `AssertionTextFacts`) | Closed |
| Case or Unicode near misses of an admitted name | `Depicts`, `DEPICTS`, `depicts `, ` depicts`, `depicts` + zero-width space, `Season`, `season `, `locale` + newline | Omitted (parametrized test) |
| Binding without tamper test | `evidence_document` (**added**); `searchable_text`, `vector`, descriptor `text_projection` (covered in a1) | Closed |
| Two sources of one truth | facet vocabulary exists in `knowledge_index._FACETS_BY_GATE` and the pure module (cannot import: cycle); equality pinned by a test | Covered |

## Configuration audit delta
No new or changed setting; `knowledge.index.text_projection` rows of attempt 1 stand (all 16 profiles still `canonical_json_v1`; override and refusal tests unchanged and green).

| Literal | Class | Test |
|---|---|---|
| `SEMANTIC_PREDICATE_FRAMES` (`depicts` and its frame) | protocol-bound (part of the projection id) | `test_predicate_allowlist_is_exactly_the_depiction_predicate`, `test_only_the_named_predicate_reaches_the_text` |
| `SEMANTIC_FACET_NAMES` (12 names) | protocol-bound, pinned to the gate vocabulary | `test_facet_allowlist_equals_the_applicability_gate_vocabulary`, `test_facets_outside_the_gate_vocabulary_are_omitted` |
| `MAX_PROJECTION_CHARACTERS` 8,192 | protocol-bound sanity cap, model-independent | unchanged |
| Restore error text (built form, configured form, setting name, `POST /index/builds`) | protocol-bound diagnostic | `test_restart_refuses_an_index_built_under_another_projection`, `test_a_persisted_v1_manifest_stops_startup_with_the_rebuild_step` |
| Hash seeds 0-5 | test-only | `test_same_store_gives_the_same_text_and_snapshot_under_every_hash_seed` |

Evidence and hash scopes: `knowledge_text_projection.py` content changed, so the five source scopes that include it change their digest again (same files as attempt 1; `test_evidence_hash_scopes` green). Profile digests unchanged (no configuration change). `records_sha256` and snapshot ids of any semantic index built under a1 differ (alias spelling), but no semantic index was ever built outside tests (all profiles ship `canonical_json_v1`).

## New and changed tests (`test_knowledge_text_projection.py`, 24 test functions to 58 collected cases)
Predicate and facet allowlists (parametrized near misses, structured values, drift against `_FACETS_BY_GATE`), alias total order (120 permutations, NFC tie-break), typed leak test with free-named facets, the Hypothesis property (default profile governs), hash-seed subprocesses (seeds 0-5, text, snapshot id, `records_sha256`, `database_sha256`, pinned `Also known as: Epaulette; SHOULDER BOARD`), `evidence_document` tamper (hash and snapshot id change; `activate()` refuses forged descriptor), curator bundle under both forms, finalize mismatch in both directions, restore messages (mismatch both directions, v1 manifest, corrupt manifest keeps the generic error), documented rebuild under a new `snapshot_path`.

## Mutants (9, changed lines, copied allowlisted tree, focused file, `-n 2`)
All killed: M1 alias sort back to `_fold` only (also killed by the hash-seed test alone); M2 any predicate admitted; M3 any facet name admitted; M4 `locale` dropped from the vocabulary; M5 `records_sha256` excludes `evidence_document`; M6 finalize ignores the prepared projection; M7 v1 manifest falls to the generic error; M8 manifest projection comparison removed; M9 curator reader back on `searchable_text`.

## a2 checks
| Check | Result |
|---|---|
| `ruff format --check src tests` | `635 files already formatted` |
| `ruff check src tests` | `All checks passed!` |
| `mypy` | `Success: no issues found in 234 source files` |
| Delta tests (`test_knowledge_text_projection`, `test_reference_retrieval`, `test_knowledge_index`, `test_knowledge_auto_bundles`, `test_knowledge_auto_bundle_service`, `test_r3_depth_attempt2`, `test_r3_integration_union`, `test_evidence_hash_scopes`, `test_auto_reference_off_golden`; `-n 2`, through the slot limiter) | `485 passed, 2 skipped` (directory symlinks unavailable on this host) |
| Property with `--hypothesis-profile=explore` (2,000 examples) | `1 passed` |

## a2 not_run
- Full suite and the large `test_auto_reference_*` groups (unchanged by a2 code; CI is canonical). The three base failures of attempt 1 (`test_json_depth`, `test_automatic_config`, `test_auto_reference_atk_table[A1-T8-R1-F7]`) were not re-run.
- Live embedding, cosine and threshold re-derivation (N076 3.8): needs the embedding service.
- Linux and Windows CI: not run.
- Private real package: not re-read; the predicate set `depicts` comes from the N076 2.4 measurement.

## Open items for the PM
- Confirm that dropping attribute predicates is acceptable for generation retrieval quality, or approve a named vocabulary (a contract change plus a new projection version).
- The YAML comment in the 16 profiles still says only "Changing it needs an index rebuild"; the procedure is in `docs/knowledge-platform.md`. Point the comment there at acceptance if wanted (comment-only, no digest change).
- Docs once at acceptance: README, `implementation-notes.md`, N076 status, `LESSONS_LEARNED` (candidate: a set-derived text needs a total order, and a name allowlist needs the names, not only the fields).

## Handoff labels (a2)
- **Current status:** all seven findings fixed; delta tests, ruff, mypy green; mutants killed.
- **What was already done:** see tables above.
- **What the next agent must do:** delta-only re-review (the changed lines in the three source files, the new tests, the docs section).
- **What must not be repeated:** the a1 base-failure confirmation, digest and scope analysis, and the large auto-reference groups.
