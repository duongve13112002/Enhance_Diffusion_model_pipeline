> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ROUTE-A-W1: knowledge service `concept-pool-v1` + auto-bundle request v3 `concept_id`

Requirements R-261, R-225. Decisions 440, 441, 439, 412, 315, 130, 336, 384, 309. Risk: **high** (service wire change, evidence binding). Route A with Haiku is a labelled experimental arm; its component FAIL stays on record (decision 440).

## Brief header (template)

- **Goal:** the knowledge service serves a measured concept pool and freezes a bundle for a picked concept, skipping only the cosine floor for that keyword.
- **Done check:** brief finish line (focused tests via `test_slot.py -n 2`, ruff/mypy clean, profiles load, mode-off golden, 6-10 mutants, audit rows).
- **Scope:** knowledge service only (W1 of `.tmp/pm-state/plans/R3_ROUTE_A_WIRE_STEP0.md`). Not W2 (generation stage) or W3 (preflight, rerun profile).
- **Run limit:** no live Claude call, GPU, network or download.
- **Trivial:** no.

## Step 0

Approved before this task started: [plan](../.tmp/pm-state/plans/R3_ROUTE_A_WIRE_STEP0.md) (facts F1-F9, failure table, Q1 = request-v3 `concept_id`, Q3 = measured scorer as an experimental overlay) and the Gemini pre-mortem `.tmp/pm-state/briefs/w1-premortem.md`. Nothing is re-opened here.

### Research required before code (answered in "Research evidence")

1. What does the production auto-bundle do with a keyword, and where does the cosine floor sit?
2. What can the service use as the concept to asset allowlist, and does it include rights gating?
3. Which pieces of the measured harness (vector texts, max-sim, pool rule, restorer use) move into `src`?
4. How do scopes, routes and service identity compose, so a new route needs no new auth path?

## Design decisions (W1)

| # | Decision | Why |
|---|---|---|
| D1 | New route `POST /knowledge-v1/concept-pool` (`concept-pool-v1`), scope `concepts:pool`, beside `concept-retrieval-v1`. Null `knowledge.concept_pool` = route absent | Plan s3 point 2; precedent `knowledge.concept_retrieval` |
| D2 | Pure scoring in `concept_pool_scoring.py`: two vectors per concept (label; label + `Description:` mark + first sentence cut at N characters), max-sim of the query vector over them, pool = top-k with score >= t. The harness `concept_route.py` imports it, so one implementation | "harness logic moves into `src`" |
| D3 | Query side as measured (E2): `normalize_ingress_text` (keyword form), restorer when profile `restoration` is on and the text is eligible (kept only when the restorer reports `restored`), then the query embedder. A restorer or embedder failure is a closed failure code, never an unaccented fallback | Pre-mortem 2, 35 |
| D4 | Catalogue = `build_concept_catalogue` over the current index revision (active, approved concepts with at least one rights-gated active asset). Revision-keyed, single-flight background build, a stale or rights-lapsed catalogue is never served | Reuses the C2 lifecycle rules; pre-mortem 25 |
| D5 | Item 10 binding: the pool result carries `pool_sha256` (covers job id, normalized query digest, identity, k/t/restoration echo, ordered pool entries). The service records each ok result in a bounded, TTL-bounded in-process registry keyed by (principal, `pool_sha256`) with the pool's concept to asset ids. Request v3 keyword = `concept_id` + `pool_sha256` (both or neither). The freeze accepts a concept only when the registry holds that result for the same principal, job and keyword text digest, under the current index revision, with `concept_id` in the pool. The client never supplies an asset list | Recorded and checkable; no product decision; no new secret; the service re-derives nothing heavy |
| D6 | v3 path in `resolve_keyword`: candidates = scored snapshot records whose asset id is in the bound concept's asset ids, ranked as before; the pool floor is skipped, every other gate stays (name key, media, rights horizon, cloud, rights class, facets, blob integrity and size, multiplicity clamp, per-keyword cap, candidate window). 0 usable assets: `no_match_above_threshold` with the per-asset drops, never a cosine fallback. An indexed concept with no candidate in the snapshot fails the request `409 concept_assets_not_indexed` | Pre-mortem 32, 33, 14 |
| D7 | The resolution records `concept_id` and `concept_pool_sha256` (excluded when None, so v1/v2 digests stay); request, operation and idempotency digests cover both for v3 only | Pre-mortem 15, 16 |

Rejected: re-querying by label (Q1(b)); a client-supplied asset list; a per-request re-derivation of the pool inside the freeze (needs the restorer on the bundle path); a durable registry (a restart makes a new freeze `concept_binding_unknown`, which the caller reports as an explicit route-A failure; replays of a frozen bundle never read the registry).

## Pre-mortem disposition (decision 130)

Allowlist invariant (in code: `concept_candidates` docstring and `_bound_assets`): every asset emitted through `concept_id` belongs to the asset ids the service itself recorded for an ok pool result of that principal, job and keyword, and every other gate still runs on it. A `concept_id` without that record is refused before any retrieval.

| Items | Disposition | Test |
|---|---|---|
| 1 NFD/NFC | tracked | `test_pool_nfd_and_nfc_queries_are_one_result` |
| 2 restorer failure | tracked | `test_pool_restorer_failure_is_closed` |
| 3 homoglyph, 5 invisible, 4 case | tracked (wire pattern, exact match) | `test_v3_concept_id_wire_is_ascii_exact` |
| 6 negative keyword | tracked (model literals) | `test_v3_negative_or_non_entity_keyword_is_refused` |
| 7 one `concept_id` per request | **rejected**: route A picks per keyword, up to `max_keywords` (plan s3.4, W2); each keyword carries its own binding | n/a |
| 8 per-keyword cap, 9 multiplicity | tracked | `test_concept_path_respects_cap_and_clamp` |
| 10 query vs concept | tracked, D5 | `test_binding_*` family |
| 11 unknown, 12 retired, 13 unapproved, 14 no assets | tracked: the pool catalogue never lists them, so the binding never holds them | `test_pool_catalogue_excludes_*`, `test_unknown_concept_is_refused` |
| 15, 16 digest, idempotency | tracked | `test_v3_digest_*`, `test_v3_idempotency_*` |
| 17-22 gates under the floor skip | tracked | `test_concept_path_keeps_every_gate` (one case per gate) |
| 23 admission, 26 cancel | tracked | `test_pool_admission_*`, `test_pool_cancellation_*` |
| 24 concurrent identical freezes | existing lock; one tracked v3 case | `test_v3_concurrent_identical_freezes` |
| 25 stale catalogue | tracked | `test_pool_catalogue_rights_lapse_is_unusable` |
| 27 unsupported version | tracked | `test_v4_version_is_refused` |
| 28 v3 field on v1/v2 | tracked | `test_concept_id_needs_v3` |
| 29 payload bounds | tracked (wire cap, route body reader, depth) | `test_pool_wire_bounds` |
| 30 non-finite k, t | tracked | `test_pool_config_refuses_*` |
| 31 platform digests | tracked: canonical bytes, fixed digest | `test_pool_digest_is_pinned` |
| 32, 33 silent fallback, silent drop | tracked | `test_concept_path_no_cosine_fallback`, `test_concept_path_drops_are_audited` |
| 34 missing profile fields | tracked | `test_pool_config_*` |
| 35 embedder failure | tracked | `test_pool_embedder_failure_is_closed` |
| 36 blob integrity | existing check runs unchanged; one tracked v3 case | `test_concept_path_blob_integrity` |

## Configuration impact

| Setting | Schema | Profile source |
|---|---|---|
| route on/off, k, t, restoration, description cut, restorer pool profile, prompt bound, deadlines, admission, binding TTL and entries | `knowledge.concept_pool` (`KnowledgeConceptPoolSettings`, all fields required, null = no route, omitted from dumps while null) | `configs/overlays/concept-pool-route-a.example.yaml` (experimental overlay); the 13 committed knowledge profiles declare `concept_pool: null` |
| scope that opens the route | `KNOWLEDGE_AUTO_BUNDLE_SCOPES` gains `concepts:pool` (protocol-bound) | overlay principal list |
| request version, keyword fields | `auto-bundle-request-v3`, `concept_id`, `pool_sha256` (wire, protocol-bound) | wire |
| catalogue rights gate, embedding, index revision | existing `knowledge.index`, `knowledge.embedding` (unchanged) | existing |

No model, device, GPU-lease or path setting is added: the restorer runs in the existing model pool named by `model_pool_profile`; the pool service writes no file.

## Steps

Env for every command: root `.venv` python (`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`), `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` = `<worktree>/src`, every pytest through `tools/agent-workflow/test_slot.py -- ... -n 2`, basetemp/TEMP/TMP under `<worktree>/.tmp/r3-route-a-w1/`.

1. Read plan, pre-mortem, harness, catalogue, contracts, service, auto-bundle, production freeze, config, identity, API, server (done).
   Facts: v1/v2 exist, v3 is new; `score_records_async` scores every record untruncated; snapshot record -> asset via `candidate.reference_asset_id`; `active_revision` equals the snapshot id; one listener process; the harness read `Description:` only when no alias line precedes it (assumption, see Research evidence).
2. Done: `concept_pool_scoring.py` (moved logic), harness imports it (error wrappers keep `RouteError`), `concept_pool_contracts.py`, `concept_pool_binding.py`, `config.py` (`KnowledgeConceptPoolSettings`, scope `concepts:pool`, validators), `knowledge_runtime.py`.
3. Done (src written, NOT yet run through ruff/mypy/tests): `concept_pool_service.py`; `knowledge_service_identity.py` (route + scope); `knowledge_api.py` (`ConceptPoolPort`, `_concept_pool_router`, lifespan start/close, pool closes before retrieval); `knowledge_server.py` (`compose_model_pool`, `compose_concept_pool_service`, shared lender, registry made before the production service; `compose_concept_retrieval_service` keeps its 6 positional args and gains a 7th `models`, because `test_knowledge_concept_composition` wraps it with `*args`); `knowledge_auto_bundles.py` (v3 version, keyword `concept_id` + `pool_sha256` both-or-neither, v1/v2 refuse them, digest v3 covers both, `concept_candidates`, `resolve_keyword(allowed_assets=)`, resolution fields `concept_id` + `concept_pool_sha256`, bundle validator skips only the raw-cosine floor for concept keywords).
4. Done: `knowledge_production.py` (`pool_bindings` ctor param; `_bound_concept_assets` runs before any embedding and refuses with `concept_pool_disabled` 503, `concept_binding_unknown`, `concept_binding_mismatch`, `concept_binding_stale`, `concept_not_in_pool` 409; `bound_assets` per requirement id reaches `resolve_keyword(allowed_assets=)`). ruff format/check and mypy clean on the 11 changed `src` files. 13 profiles declare `concept_pool: null`. Overlay `configs/overlays/concept-pool-route-a.example.yaml` written (measured k=1, t=0.35, restoration on, 300 chars).
5. Done, tracked tests written and green (CPU, `test_slot.py -n 2`): `test_concept_pool_config.py`, `test_concept_pool_scoring.py` (scorer, registry, wire, pinned digest, Hypothesis `ci`), `test_concept_pool_service.py`, `test_auto_bundle_v3.py` (pure path, wire, digests, Hypothesis), `test_auto_bundle_v3_service.py` (real index, binding refusals, end-to-end with the real pool service), `test_knowledge_concept_pool_route.py`, `test_knowledge_concept_pool_composition.py`. Existing affected suites green: auto_bundle_service/auto_bundles, concept_wiring_config, concept composition/route, harness route tests (3 files), off-golden, reader inventory, json depth.
6. Evidence-scope closure: `test_evidence_hash_scopes` failed for 5 scopes (the four new modules entered the import closure of `qwen21_qualification`, `images_edit_served_evidence`, `gemini_reference_smoke`, `flux2_private_http`); the four names were added to each sorted list; the test now passes (93 passed). This is the requalification trigger, see the list below.
7. Mutants on a scratch copy, audit rows, requalification list, docs list, literals, research evidence table and handoff are below.
8. Open risk, resolved in fix round 1 (below): harness vectors used the description only when no alias line preceded it; the product keeps it whenever the concept has one (PM ruling), a documented and tested difference.

## Checks run (final bytes)

- `ruff format --check` on the 11 changed `src` files, the harness and the 7 new test files: all formatted; `ruff check`: `All checks passed!` (whole `src` and `scripts/retrieval_eval`: `388 files already formatted`).
- `mypy` (`MYPYPATH=src`) on the 11 changed `src` files: `Success: no issues found in 11 source files`.
- New tests (7 files) through `test_slot.py -n 2`: 292 passed, including the Hypothesis `ci` profile properties (v3 wire/binding invariant, request digest separation, pool top-k rule).
- Existing affected suites through `test_slot.py -n 2`: `test_knowledge_auto_bundle_service`, `test_knowledge_auto_bundles`, `test_concept_wiring_config`, `test_knowledge_concept_composition`, `test_knowledge_concept_route`, the three `test_retrieval_eval_concept_route*`, `test_auto_reference_off_golden`, `test_auto_reference_reader_inventory`, `test_json_depth`: passed; `test_evidence_hash_scopes`: 93 passed after the four-name list update (it failed first, see step 6).
- Every committed profile loads: `test_every_committed_knowledge_profile_loads_and_dumps_without_the_pool` (13 profiles).
- Mode-off golden: the 13 profile dumps hold no `concept_pool` key (same test), v1 and v2 request digests equal an independent derivation (`test_the_v1_and_v2_digests_are_exactly_the_previous_form`), a keyword without a concept dumps the v2 form, and `test_auto_reference_off_golden` is green.
- Route A on with a missing field is refused: `test_a_missing_key_is_refused` (every key) and `test_a_profile_with_the_route_on_and_a_missing_field_is_refused`.

## Targeted mutants (scratch copy, focused tests only, 4 files, `-n 2 -x`)

Driver `.tmp/r3-route-a-w1/run_mutants.py`, log `.tmp/r3-route-a-w1/mutants.log`. Twelve mutants, all killed by the tracked tests; none survived.

| # | Mutant | Result | Killing test family |
|---|---|---|---|
| M1 | job check removed in `_bound_concept_assets` | killed | binding refusals (`other_job`) |
| M2 | keyword text check removed | killed | binding refusals (`other_text`) |
| M3 | stale index revision check removed | killed | binding refusals (`stale_revision`) |
| M4 | concept membership ignored (first concept's assets) | killed | binding refusals (`concept_not_in_pool`) |
| M5 | cosine floor never skipped (validator) | killed | concept freeze and below-floor validator tests |
| M6 | allowlist filter in `concept_candidates` dropped | killed | `test_only_assets_of_the_allowlist_enter_whatever_their_score` |
| M7 | both-or-neither check removed | killed | request wire tests |
| M8 | request digest ignores `concept_id` | killed | digest and idempotency tests |
| M9 | empty concept pool not refused | killed | `test_a_concept_with_no_record_in_the_snapshot_is_refused_not_matched_by_cosine` |
| M10 | binding never expires | killed | registry TTL tests, expired-binding freeze test |
| M11 | restorer failure falls back to the unaccented text | killed | `test_pool_restorer_failure_is_closed` |
| M12 | v1 and v2 accept a concept id | killed | `test_concept_id_needs_v3` |

Not mutated: the shared-pool composition, the route scope check and the config cross-field rules (each has a refusal test); named here so the omission is visible.

## Fix round 1 (PM list: F1 scorer fidelity, P3-a)

**PM ruling on F1 (P2, Sonnet; P3 informational, Gemini).** Keep the structured `item.description` as the source of vector 2. Do not copy the harness rule "no description when an alias line comes first": after the alias import (batch 2) Vietnamese concepts hold both, and that rule would drop their description vector. The measured vector set (label, label plus first description sentence) is what the structured path yields; the 27 frozen concepts hold a description in 16 rows and none in 11 (the frozen texts carry no alias vector), and the parity test shows the served texts equal the measured ones on all 27.

Changes (`concept_pool_scoring.py`, `concept_pool_service.py`):
- New `clean_text` (NFC, whitespace collapsed: the cleaning `knowledge_text_projection._clean` applies) and `concept_texts(label, description, max_characters)`. Both texts are cleaned before the first-sentence cut and the embedding.
- Label-duplicate check, same comparison as the projection that produced the measured text (`_remember`: NFC then `casefold`, on the whole cleaned description against the cleaned label): equal means no second vector. The harness had no separate check; the projection dropped the `Description:` line and the harness then found no description.
- `_build_catalogue` calls `concept_texts`; the pool wire `description` is the same short text.
- The store refuses a non-NFC description at the contract (`a concept description must be NFC text`), so the service-level NFD input cannot occur today; the cleaning keeps service and projection equal if that rule loosens. NFD equality is therefore proven at the scorer level, and a service test pins the store refusal.

New tracked tests: `test_alias_and_description_embed_exactly_the_label_and_the_first_description_sentence`, `test_a_description_equal_to_the_label_gives_one_vector` (3 spellings), `test_a_description_that_only_starts_with_the_label_still_gives_two_vectors`, `test_the_store_refuses_a_non_nfc_description_before_the_service_cleaning` (service); `test_the_service_texts_equal_the_measured_vector_texts_of_every_frozen_concept` (all 27 rows of `concept-texts-v1.csv`, 16 with a description), `test_a_longer_store_description_cuts_to_the_measured_first_sentence`, `test_an_empty_or_label_equal_description_has_no_second_vector`, `test_label_and_description_are_nfc_cleaned_before_the_sentence_cut` (NFD equals NFC vectors) (scorer).

Checks (final bytes): `ruff format --check` on the 2 changed `src` and 2 changed test files: `4 files already formatted`; `ruff check`: `All checks passed!`; `mypy` on the 2 changed `src` files: `Success: no issues found in 2 source files`. Focused run through `test_slot.py -n 2`: scoring and service files 90 passed; the 10 affected files (new route-A tests, harness route tests, evidence scopes) 518 passed and 5 failed, all five test errors in my new tests (a wrong CSV loader call: 2; NFD or whitespace descriptions the store refuses: 3); corrected, then the two touched files rerun green (90 passed). The other eight files were not rerun (unchanged bytes).

Mutants (scratch copy, focused tests, `-n 2 -x`; scratch removed): M11 replayed (same file as the changed build): killed. New: M13 label-equal description keeps a second vector, killed (`..._equal_to_the_label_gives_one_vector`); M14 no NFC cleaning, killed (scorer NFC test); M15 description dropped whenever present (the rejected alias-first rule), killed (alias+description test). M1-M10 and M12 target unchanged files and lines: replay `not_run`, superseded.

**P3-a (binding store eviction across principals): residual, not fixed.** A per-principal cap is a new deployment value (decision 315: a profile field with a committed value, an overlay entry, a digest change, a refusal test), so it is not a one-line fix. Effect today: a burst by one principal can evict another's live binding; the other freeze then refuses with `concept_binding_unknown`, never a wrong grant. Sized by `binding_max_entries` (1024 in the overlay). Candidate follow-up: a `binding_max_entries_per_principal` profile field.

**P3-b (floor skip in the validator trusts `concept_id`):** unchanged; bundles are digest-bound and service-created (reviewer: not an authorization break).

## `not_run`

- Full suite: not run (worktree rule; the Ubuntu CI of the push is canonical).
- Windows plus Ubuntu CI, GPU, live model, live Claude call, network, download: not run (brief).
- Replay of old mutants: none existed.
- `mypy` on the new test files: not run (the brief names changed `src` files).
- A pool run against a real catalogue of the production store with the real restorer and embedder: not run (no GPU, no store snapshot).

## Research evidence

Every row is code inspection of this worktree (documented behaviour of a library is not relied on beyond what the repository already uses).

| # | Question | Source inspected | Finding | Class |
|---|---|---|---|---|
| 1 | What does the auto-bundle do with a keyword and where is the floor? | `knowledge_auto_bundles.py` `resolve_keyword` (pool line `item.raw_cosine >= policy.min_dense_cosine`), `_gate_candidate`, `_validate_resolution` | The pool is the ranked snapshot records at or above the profile cosine; every gate (name key, media, rights horizon, cloud, rights class, facets, blob) runs per candidate; the stored bundle re-checks the floor. The floor is the only rule a concept keyword may skip | code inspection |
| 2 | What can serve as the concept to asset allowlist, with rights gating? | `concept_catalog.py` `build_concept_catalogue`; `test_concept_catalog.py` | The catalogue lists only active, approved concepts that have at least one asset whose rights policy grants text indexing and has not expired; the pool route takes its `asset_ids` from it, so a concept without a usable asset is never offered. Retired, unapproved and asset-less concepts have test coverage | code inspection and tests |
| 3 | Which harness pieces move into `src`? | `scripts/retrieval_eval/concept_route.py` (`first_sentence`, vector texts, `rank_concepts`, `pool_of`) and `concept_retrieval_service.py` restorer use | The pure scoring moved verbatim to `concept_pool_scoring.py`; the harness now delegates (`test_the_spike_harness_calls_the_service_implementation`); the restorer is used as `restore_prompt` and kept only when it reports `restored` | code inspection |
| 4 | How do scopes, routes and identity compose? | `config.py` `KNOWLEDGE_AUTO_BUNDLE_SCOPES`, `knowledge_service_identity.py` `_SERVICE_ROUTES` (set equality check at import), `knowledge_api.py` `_require_service_scope` | A new route needs one scope in the set, one row in `_SERVICE_ROUTES` and the router's own `_require_service_scope` check; no new authentication path | code inspection |

Ruled in fix round 1: the harness vectors used the description only when no alias line preceded it; the product keeps the structured description for every concept that has one. On the 27 frozen concepts both give the same vector texts (parity test); they differ only for a concept with both an alias line and a description, a case the 27 rows do not exercise.

## Allowlist invariant and item 10

Every asset emitted through a `concept_id` belongs to the asset ids the service itself recorded for an ok pool result of the same principal, job id, keyword text digest and index revision, and every other gate still runs on it. Code: `concept_candidates` (docstring) and `ConcreteKnowledgeProductionService._bound_concept_assets`. Item 10 needed no product decision: the binding is a server-side record, so an unrelated query paired with a `concept_id` fails with `concept_binding_mismatch` (text) or `concept_not_in_pool` (concept), never a bundle.

## Pre-mortem rejections (one line each)

| Item | Rejected because |
|---|---|
| 7 one `concept_id` per request | Route A picks per keyword (up to `max_keywords`); each keyword carries its own binding (plan s3.4); the guard is per keyword in `_bound_concept_assets` (`knowledge_production.py:1601`) |

## Retained literals in the changed path

| Literal | Where | Class |
|---|---|---|
| `concept-pool-v1`, `/knowledge-v1/concept-pool`, `concepts:pool`, `auto-bundle-request-v3` | contracts, identity, auto-bundle | protocol-bound |
| concept id pattern, pool digest pattern, job/asset/restoration patterns, `MAX_WIRE_POOL_CONCEPTS` 256, `POOL_FAILURES` | `concept_pool_contracts.py`, `knowledge_auto_bundles.py` | protocol-bound |
| `max_prompt_characters` ceiling 65 536 | `config.py` (pinned equal to `MAX_WIRE_TEXT_CHARACTERS` by `test_the_prompt_ceiling_is_the_pool_wire_limit`) | protocol-bound |
| `"\nDescription: "` frame, sentence-end rule | `concept_pool_scoring.py` | protocol-bound (the measured vector text frame; the cut length is a profile value) |
| closed HTTP statuses and refusal codes | `knowledge_production.py`, `knowledge_auto_bundles.py` | protocol-bound |
| `documents_per_call=1` for a pool that owns its own model pool | `knowledge_server.compose_concept_pool_service` | protocol-bound: the pool route never calls the reranker; 1 is the smallest valid value for the shared profile loader |
| `field="keyword"` normalization, mixed-script refusal | `concept_pool_service.py` | protocol-bound (same rules as the bundle keyword) |
| `restoration` outcome names `off`, `not_eligible`, `restored` | `concept_pool_contracts.py` | protocol-bound |
| fixture vectors, digests, principals, texts | the new tests | test-only |

No `defect` and no retained deployment choice: k, t, restoration, cut length, restorer pool profile, prompt bound, deadlines, admission, binding TTL and entries are profile values (decision 315).

## Configuration audit

Inventory: model family/variant (embedder: existing `knowledge.embedding`, restorer: member of the pool profile; both unchanged and none added), provider/endpoint (none added), device/dtype/RAM/VRAM (pool profile, unchanged), workers/concurrency (rows 9, 10), geometry/steps/guidance/seed (n/a), retries/deadlines (rows 7, 8; no retry added), cache/temp/output paths (none: the pool catalogue is in memory and the service writes no file), lifecycle (see below).

| # | Value | Config path | Validation | Example or profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|---|---|
| 1 | route on or off | `knowledge.concept_pool` (null = no route) | scope holder and block exist together | overlay; 13 profiles null | `test_the_overlay_validates_on_the_knowledge_service_profile`, `test_the_profile_block_composes_a_served_route_and_loads_no_model` | `test_a_scope_holder_without_the_route_is_refused`, `test_the_route_needs_the_enabled_service_and_a_scope_holder`, `test_a_supplied_service_without_the_block_is_refused` | configurable |
| 2 | k | `.k` | `StrictInt ge=1` | 1 | `test_a_non_default_value_is_stored[k]`, `test_the_pool_is_the_top_k_at_or_above_t_and_k_is_a_profile_value` | `INVALID` k rows, missing key | configurable |
| 3 | t | `.t` | `StrictFloat` in [-1, 1], finite | 0.35 | stored `[t]`, service k/t test | nan, inf, 1.5, string, missing | configurable |
| 4 | restoration | `.restoration` | `StrictBool`; restorer profile set exactly when on | true | stored `[restoration]`, `test_restoration_off_scores_the_normalized_text_and_runs_no_restorer` | `test_the_restorer_profile_is_set_exactly_when_restoration_is_on` | configurable |
| 5 | description cut | `.description_max_characters` | `StrictInt ge=1` | 300 | stored, digest test | 0, bool, missing | configurable |
| 6 | restorer model pool | `.model_pool_profile` | relative project path, same profile as concept retrieval when both | dev 8 GB pool profile | stored, `test_both_routes_share_one_model_pool_when_the_pool_restores` | absolute, `..`, drive, empty, `test_the_two_routes_share_one_model_pool_profile` | configurable |
| 7 | prompt bound | `.max_prompt_characters` | `le` the wire cap; 4x within request bytes; within embedding input and index query bound | 2000 | stored | cap + 1, `test_the_prompt_bound_must_fit_the_request_bytes_and_one_embedding_input` | configurable (cap: protocol-bound) |
| 8 | pool deadline | `.pool_seconds` | finite > 0, below the API deadline, embedding retries fit | 60.0 | stored, `test_the_deadline_stops_a_slow_stage_and_frees_the_slot` | `test_the_pool_deadline_must_be_below_the_api_deadline`, `test_embedding_retries_must_fit_the_pool_deadline` | configurable |
| 9 | catalogue build deadline | `.catalogue_build_seconds` | finite > 0 | 900.0 | stored | 0, inf, missing | configurable |
| 10 | admission | `.max_concurrent_requests`, `.max_queue_requests` | >= 1 and <= API concurrency; queue >= 0 | 2, 8 | stored, `test_pool_admission_is_bounded_and_a_waiting_request_runs_when_a_slot_frees`, `test_pool_two_admitted_requests_overlap` | `test_the_admission_must_fit_the_api_concurrency`, negative queue | configurable |
| 11 | binding TTL and entries | `.binding_ttl_seconds`, `.binding_max_entries` | finite > 0, >= 1 | 600.0, 1024 | stored, expiry and eviction tests | 0, inf, bool, missing | configurable |
| 12 | request version and keyword fields | wire | exact patterns, both or neither, v3 only | wire | `test_a_v3_request_with_a_concept_is_accepted_and_round_trips` | `test_concept_id_needs_v3`, `test_v4_version_is_refused`, ascii-exact tests | protocol-bound |

Lifecycle: the pool service is started and closed with the app, before production (`test_the_pool_service_starts_with_the_app_and_closes_before_production`; closing before the retrieval service: `test_the_pool_closes_before_the_retrieval_service_that_may_share_its_lender`); the catalogue build is single-flight and cancelled at close (`test_the_build_is_single_flight`, `test_close_stops_a_running_build`); the restorer is lent per request through an async context manager and returned on success and failure (`test_an_unaccented_query_is_restored_and_scored_as_restored`, `test_pool_restorer_failure_is_closed`; cancellation relies on the context manager and has no separate test); the lender is closed only by its owner (`close_models`, shared-pool case in `test_both_routes_share_one_model_pool_when_the_pool_restores`). The binding registry is in memory, bounded and TTL-limited.

## Requalification list

Changed and new source files: `config.py`, `knowledge_runtime.py`, `knowledge_service_identity.py`, `knowledge_api.py`, `knowledge_server.py`, `knowledge_auto_bundles.py`, `knowledge_production.py`, `concept_pool_scoring.py`, `concept_pool_contracts.py`, `concept_pool_binding.py`, `concept_pool_service.py`, plus the four hash lists. Evidence manifests whose import closure now holds them (computed with the manifest lists, `.tmp/r3-route-a-w1/scope_report.py`, and checked by `test_evidence_hash_scopes`, 93 passed):

- `qwen21_qualification.HTTP_IMPLEMENTATION_FILES` (qwen-http) and its bound base/service digests that include the changed files
- `images_edit_served_evidence.MICRO_BATCH_IMPLEMENTATION_FILES` (served), `images_edit_served_evidence.CAPACITY_ONE_IMPLEMENTATION_FILES` (capacity-one), `images_edit_served_evidence.GLOBAL_EDIT_IMPLEMENTATION_FILES`
- `images_edit_qualification.IMPLEMENTATION_FILES`, `images_edit_capacity_one_qualification.IMPLEMENTATION_FILES`
- `flux2_private_http.IMPLEMENTATION_FILES` (flux-http), `flux2_global_edit_qualification.IMPLEMENTATION_FILES`
- `gemini_reference_smoke.IMPLEMENTATION_FILES` (gemini-reference)
- `embedding_live_smoke._IMPLEMENTATION_FILES` (holds `config.py` and `knowledge_runtime.py` only)

Every one of these hashes changed, so each existing evidence report bound to them needs a rerun before it can be cited for the new code. The route-A overlay is off in every committed profile, so no behaviour of those reports changes; only their file digests.

## Docs list for acceptance (decision 113)

`docs/knowledge-platform.md` (route, scope, request v3, binding record, failure codes), `docs/retrieval.md` (pool route and the v3 candidate path), `docs/note/R3-concept-wiring.md` or a new `docs/note/R3-route-a-w1.md` plus `docs/note/README.md` index row, `configs/README.md` (overlay `concept-pool-route-a.example.yaml`, key table), `prompts/README.md` (request version table), `implementation-notes.md` (decisions, assumption about the description vector), `AGENTS.md` and `CLAUDE.md` together if the rules table cites the route list, `tasks/STATUS.md` (PM-owned), `tasks/DECISIONS_INDEX.md` (PM-owned).

## Handoff

- **Current status:** W1 implemented and self-reviewed on this worktree, uncommitted; READY for review. Behaviour: with `knowledge.concept_pool` null (all 13 committed profiles) nothing changes; with the overlay, `POST /knowledge-v1/concept-pool` serves the measured pool and request v3 freezes a bundle for a recorded `concept_id`.
- **What was already done:** all items above; changed files: 11 `src` modules (4 new), 4 evidence hash lists, `scripts/retrieval_eval/concept_route.py`, 13 profiles, 1 overlay, 7 new test files, this task file.
- **What the next agent must do:** review the delta once (decision 112); at acceptance update the docs in the list above; rerun the evidence reports in the requalification list when they are next cited; W2 (generation stage that calls the pool and sends v3 keywords) and W3 (preflight, rerun profile) remain.
- **What must not be repeated:** the mutant set, the scope-closure check and the profile sweep (all recorded here). Note for W2: a v3 freeze fails with `concept_binding_unknown` after a service restart or after `binding_ttl_seconds`; the caller must report that as an explicit route-A failure and call the pool again, never fall back to a cosine keyword silently.
- **Open assumption:** none on the vector texts after fix round 1. Residual: a concept with an alias line and a description (after the alias import) has two vectors in the service and had one in the harness; no measurement covers that case.
- **Git:** nothing committed or pushed (brief).
