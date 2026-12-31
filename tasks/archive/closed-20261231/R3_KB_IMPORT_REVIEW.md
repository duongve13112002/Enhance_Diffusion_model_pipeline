> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-KB-IMPORT P2a review (Claude, single pass, decision 112)

Commit `b46ecc6a` against base `f5e1e16b`; worktree `r3-kb-import`. High-risk (rights class, evidence binding). Read-only review: no code, Git, network, GPU or paid call. Reviewer model: Claude Sonnet 5.5 (not an effort setting; none was set for this review).

## Step 0 (read-only role)

Scope: the checks in the brief, in one pass. Unknowns: none blocking. Plan: read the diff and the task file, probe the parser, fold, ranking and gates, sample 3 mutants on the riskiest code, run the new tests once with the `explore` Hypothesis profile. Finish line: findings with proof, coverage table, verdict.

## Verdict: **RETURN** (one P2: F1)

The rest is accepted: gates, binding, parser, fold and ranking behave as claimed. F1 is a wrong-authorization path that the profile map does not govern, and decision 130 says wrong-authorization defects always block. P3 items do not block.

## Findings

| ID | Sev | One line |
|---|---|---|
| F1 | P2 | The curator bundle freeze route (`create_bundle`) ignores `rights_class_uses`: a class without `editor_reference` / `local_vlm` still reaches the editor and verifier projections |
| F2 | P3 | `canonical_json_v1` indexes the first word of every description line after the first as `n<word>` (real recall defect; no effect on the 16 current files) |
| F3 | P3 | Source-evidence class check in `_join_assertion` is untested (reviewer mutant C survived) |
| F4 | P3 | `max_description_characters` may equal 8192, but `semantic_text_v3` caps at 8192 including labels and frame: one long description fails the whole index build; U12's "below the projection cap" is not enforced |
| F5 | P3 | `skipped_rights_class` is counted but no API, log or status ever reads it |
| F6 | P3 | Extreme bm25 weights (`1e308`, `1e-300`) pass validation and silently degrade ranking to `record_id` order |
| F7 | P3 | A `RightsClassRule` may grant `publish_output` / `train_or_finetune` (and `commercial_use_allowed: true`); the task text says the record denies them anyway, which holds only by omission, and no test pins the committed class |

### F1 (P2, reproduced at function level, route reasoned)

- **Where:** `knowledge_production.py:925-957` (`create_bundle` selects recomputed candidates and calls `build_frozen_reference_bundle`), `reference_bundles.py:202-282` and `:411-422` (`_may_enter_editor`, `_may_enter_cloud` read record-level grants only). `rights_classes` is imported by none of `reference_bundles.py`, `reference_pipeline.py`, `gemini_generator.py`.
- **Input:** a profile with `knowledge.index.rights_class_uses: {rnd_noncommercial: [text_index]}` (valid by the brief's design: editor and local VLM not permitted). A curator selects an `rnd_noncommercial` record that the index admitted (it has `text_index`) and freezes a bundle.
- **Probe (`probe_curator_bundle.py`):** a `RetrievedReference` whose policy has `license_id: rights-class:rnd_noncommercial` and record-level `use_as_editor_input: granted`, built with the tests' own helper, passed to `build_frozen_reference_bundle`.
- **Observed:** `editor_projection: ['asset-rnd']`, `verifier_projection: ['asset-rnd']`. The function signature `(settings, ledger, retrieval_results, *, evaluated_at)` has no way to receive the map.
- **Expected:** brief and PM approval: `editor_reference` and `local_vlm` are decided by the per-profile map for every use; a use absent from the map is skipped and counted. Only `_gate_candidate` / `editor_capable` in the automatic route apply it.
- **Impact:** with the committed experiment profiles (all four uses granted) nothing is wrong today. Any profile that withholds `editor_reference` or `local_vlm` is silently bypassed on the curator route, and `FrozenReferenceBundle` is consumed by the correction runtime. The docs (`docs/retrieval.md`, "Automatic bundles") scope the gate to automatic bundles, but "every use is decided by the map" is the stated rule.
- **Cloud is not affected:** `_may_enter_cloud` needs `send_to_cloud: granted`, and the importer denies it.
- **Minimal fix:** in `create_bundle`, after `candidates` are chosen, drop or refuse (422 `bundle_selection_rights_class`) selections whose `license_class_permits(..., EDITOR_REFERENCE | LOCAL_VLM)` is false, using `self._runtime.retrieval.rights_class_uses`; or pass the map into `build_frozen_reference_bundle` and filter the two projections. Add a test per use.
- **Bug class:** authorization gate placed on one of two parallel selection paths. Siblings probed: `gemini_generator.py:322-336` (needs `send_to_cloud`, denied: clean), `claude_visual_transport.py:63-67` (refuses automatic references: clean), `generation_retrieval.py` / `auto_reference_stage.py` (`destination="local"` bundles from the gated automatic route: clean), `knowledge_index.py` text index (gated: clean).

### F2 (P3, reproduced): newline residual is a real recall defect

- **Where:** `knowledge_index.py:704-721` (`_evidence_document` uses `canonical_json_bytes`, which JSON-escapes `\n` to the two characters `\` `n`).
- **Input (`probe_nl.py`):** description `"Dòng một.\nThìa đầu dòng hai."` under `exact_folded_vi_v1` on a `canonical_json_v1` document.
- **Observed:** queries `thia` and `Thìa` find nothing; `nthia` finds it. Mid-line words match.
- **Expected:** every description word searchable.
- **Impact:** the first word of every line after the first is lost for lexical ranking (dense retrieval still sees the text). The committed 8 GB profiles use `canonical_json_v1`, but all 16 real `infor.txt` files have one description line (probe `probe_real.py`: 3 split parts, last empty), so the current data is not affected. A future multi-line description is.
- **Minimal fix:** switch the experiment profiles to `semantic_text_v3` (its `_clean` collapses whitespace), which the PM already has as a pending decision; or document the limit in `docs/retrieval.md`.
- **Bug class:** serialization escapes leaking into tokens. Sibling probed: `\t` is refused at parse (Cc), `\u` escapes are off (`ensure_ascii=False`): clean.

### F3 (P3, reproduced): untested class check on source evidence

- `knowledge_index.py:590-593` raises when the source asset's class denies `text_index`. Mutant C removes the `class_permits` term: the focused tests still pass (`test_knowledge_auto_bundles.py`, `test_knowledge_infor_import.py`, `test_knowledge_text_projection.py`). The importer always makes source and asset one asset, so only a hand-built graph reaches it.
- **Fix:** one test with an assertion whose source document points at a class-denied asset.

### F4 (P3, reproduced): description bound versus the v3 cap

- `knowledge_curator_import.py:258-266` allows `max_description_characters` up to 8192; `knowledge_text_projection.py:192` refuses a projection over 8192 characters.
- **Input (`probe_misc.py`):** `semantic_text_v3` with a description of 8192 characters: `TextProjectionError` ("exceeds its character bound"); 8152 works. The index build raises for the whole build, not for that asset.
- **Impact:** needs a profile above the committed 4096 and the v3 projection. Fail-closed, but one record blocks every build. Step 0 U12 promised a bound "below the projection cap".
- **Fix:** validate `max_description_characters` against a cap that leaves room for the label, frame and `depicts` lines, or skip and count an over-long description in the build.

### F5 (P3, reasoned): skipped count never surfaces

- `knowledge_index.py:164, 188, 301, 382` carry `skipped_rights_class`; no other file reads it (grep). The author lists the status contract as a residual. With a map that omits `text_index`, an operator sees fewer hits and no reason (all skipped gives "no indexable authoritative assets").
- **Fix:** log it at build completion or add it to the status payload in a later contract change.

### F6 (P3, reproduced): weights without a sane range

- `knowledge_text_projection.py:102-112` only needs finite and positive. **Input (`probe_rank.py`):** `(1e308, 1.0)` gives `bm25` NULL (overflow) and `(1e-300, 1e-300)` gives all-zero scores; both leave ordering to `record_id`. `(100, 1)` saturates, as the docs say.
- **Impact:** a misconfigured profile loses ranking silently. Decision 315 forbids a source clamp, so the fix is a validated ratio or documented range, or a startup check that bm25 stays finite.

### F7 (P3, reasoned): publish and training are denied by omission only

- `knowledge_curator_import.py:216-235` (`RightsClassRule.validate_grants`) refuses only `send_to_cloud`. `granted_actions: [publish_output]` or `[train_or_finetune]` and `commercial_use_allowed: true` load. The task (Step 0 Q1 and "the record denies them anyway") and the brief expect these denied. For the committed example this holds (`RightsPolicy.decision_for` denies an omitted action, `references.py:275`), but no test pins the committed class's permissions for `publish_output` / `train_or_finetune`.
- **Fix:** add the two actions to `_REFUSED_LICENSE_GRANTS` for classes, or a test that pins the committed example; correct the sentence in the task.

## Rights class: answers to the brief

- **Drafts only:** `draft_record` stores `pending_review`; `test_unapproved_drafts_are_never_indexed` builds a real index from the stored drafts and gets "no indexable authoritative assets". Nothing in the diff approves, pins or activates (grep: no review-state change, no PIN code).
- **Uses:** text index (`knowledge_index.py:439-446`, source evidence `:590`), editor and local VLM on the automatic route (`knowledge_auto_bundles.py:757-781`, `:1068-1074`, `:950-953`, `_validate_resolution`), cloud editor needs a separate `cloud_editor_reference`. Unknown class: marker prefix with an unlisted name has no uses (`rights_classes.py:101-119`). Missing map: `parse_rights_class_uses(None)` refuses; config and retrieval settings both require the key. Gap: curator route (F1).
- **Cloud:** no path sends these references to a cloud provider now. Auto cloud destination drops them at `may_send_to_cloud` (`knowledge_auto_bundles.py:750`, `send_to_cloud` denied by `rights_permissions`, `knowledge_curator_import.py:742`); the curator cloud projections need `send_to_cloud` (`reference_bundles.py:419`); Gemini checks the same grant (`gemini_generator.py:330`); Claude transport refuses automatic references (`claude_visual_transport.py:63-67`). The committed `cloud_vlm` value therefore has no effect until P2b, as documented.
- **Publish and training:** absent from the committed map and from the example class grants; no consumer exists. See F7.

## Evidence binding

- **Legacy hash:** `probe_hash.py`: a concept without a description has no `description` key in `model_dump`, `model_dump(mode="json")`, `model_dump_json` or the payload JSON; an old JSON without the key loads and keeps its digest; a description changes it; JSON round trip is lossless. Mutant M10 of the author kills a `null` serialization.
- **New fields:** `lexical_form` and `rights_class_uses_sha256` are in the descriptor, FTS metadata, manifest v3 and threshold set v4; weights are in the threshold set only (query-time, so no rebuild is needed: correct). A v1/v2 manifest and a changed form or map give rebuild-required (`knowledge_production.py:2292-2366`).
- **Round trip and field loss:** `_neutral_payload` passes concepts unchanged; a reimport of a class-marked rights record is refused as an unknown licence (fail closed); `pending` shows the verbatim description; the frontend reads only `preferred_label`. No silent field loss found.

## Parser (decision 340)

`knowledge_infor_import.py:85-147`: BOM, CRLF/CR, NFC, edge blanks, empty and oversized files, binary (UTF-8 decode, control and default-ignorable refusals), mixed-script and NFKC keywords. No alias, translation or hint is added (`labels` stay empty). Verified on the real 16 files read-only (`probe_real.py`): no BOM, no CR, NFC, one description line each. Two properties and the whole new test set pass under `--hypothesis-profile=explore` (202 passed). Observation (nonblocking): U+0085, tab and NBSP-like separators are handled by refusal or edge trimming; NBSP/U+3000 at the edges are trimmed by `str.strip()` (not "verbatim" but edge-only, documented as "outer blank space").

## Folded search

- **Probe on the real descriptions (`probe_rank.py`, in memory, weights 2/1):** "banh bot loc" and "Bánh bột lọc" rank `banh_bot_loc` first; "hau dong" and "hầu đồng" rank `hau_dong` first; "dong" / "đồng" both find `đ` words; "pho bo" / "phở bò", "khan dong" / "khăn đóng" return the right folder first. Accented queries score about twice the unaccented score for the same hit, so exact accent ranks first. `đ`/`Đ` fold (`_FOLD_LETTERS`), NFD queries are NFC-normalized, and tokens are quoted so FTS operators are plain words. `{col} : (...)` is valid FTS5 and matches both columns.
- **Weights:** keys must equal the form's columns; non-finite or non-positive refused. See F6 for the range.
- **Residual:** F2.

## Configuration audit

- All 17 profiles that carry `text_projection` also carry `lexical_form`, `lexical_column_weights` and `rights_class_uses` (set difference of `git grep -l`, only docs/src/tasks differ). Only the two `r3-gen-8gb*` profiles use the folded form and the class map; the rest are `unicode61_v1`, `{exact: 1.0}` and `{}`.
- New curator-profile keys (`rights_classes`, `infor_import` and its five bounds) are in `configs/knowledge-curator-import.example.yaml` with override and refusal tests named in the audit table; I found no new key without a row.
- Retained literals classified in the task file are plausible; none is a deployment choice disguised as a safety value. F4 and F6 are range gaps on profile values.
- **Ignored local profiles needing the 3 keys:** the author's 19 are confirmed by `grep` in the main checkout (`configs/evaluation/`): `r3-a0-claude-planner`, `r3-a0-edit-1312`, `r3-a0-embed-gemma2-cpu`, `r3-a0-embed-qwen3-cpu`, `r3-count-agreement-run`, `r3-count-claude-run`, `r3-count-sam-run`, `r3-count-vlm-run`, `r3-e2e-knowledge-profile`, `r3-gen-8gb-e2e-correction`, `r3-gen-8gb-e2e-gemini.g3`, `r3-gen-8gb-e2e-gemini`, `r3-gen-8gb-e2e-reference`, `r3-gen-8gb-e2e`, `r3-gen-8gb`, `zz-2bdec-v1-think`, `zz-2bdec-v2-cap768`, `zz-2bdec-v3-reppen`, `zz-2bdec-v4-temp` (all `*.local.yaml`). There is no local curator-import profile.

## Tests, mutants, docs

- **Tests:** `test_knowledge_infor_import.py`, `test_rights_classes.py`, `test_folded_lexical_retrieval.py` once under `test_slot.py`, `-n 2`, `--hypothesis-profile=explore`: 202 passed. Not re-run: the other changed files, Ruff, mypy (no concrete suspicion; the author quotes clean runs). Full suite: `not_run` (worktree rule).
- **Reviewer mutants (scratch copy, focused files `test_knowledge_auto_bundles.py`, `test_knowledge_infor_import.py`, `test_knowledge_text_projection.py`):**

| Id | Mutant | Result |
|---|---|---|
| A | remove the `local_vlm` / `cloud_vlm` class check in `_gate_candidate` | killed (`test_rights_class_must_permit_the_destination_verifier`) |
| B | remove the `text_index` skip in `_project_snapshot_counted` | killed (`test_a_class_without_text_index_is_skipped_and_counted`) |
| C | remove the class term of the source-evidence check in `_join_assertion` | **survived** (F3) |

- **Docs:** `docs/knowledge-platform.md` and `docs/retrieval.md` match the code, apart from F1's scope (docs say "automatic bundles", true) and the unreported skip count (the docs say so). No `docs/note` row needed (no note written).

## Coverage table

| Dimension | Result |
|---|---|
| Authorization, drafts | clean |
| Rights class gates | F1 (curator route), F7; automatic route, index, config clean |
| Cloud leakage | clean (four independent denials) |
| Evidence binding, legacy hash, round trip | clean |
| Parser, Hypothesis `explore` | clean |
| Folded search, `đ`, ranking | clean; F2, F6 |
| Configuration audit | clean for keys and profiles; F4 and F6 range gaps |
| Concurrency, lifecycle | no new process, server or worker; nothing to clean |
| Secrets | none touched |
| Platform | `is_junction` needs 3.12 (pinned `>=3.12,<3.13`); fine |
| Tests and mutants | F3 |
| Docs | clean |

## `recall.py search` queries run

Topics searched with `recall.py search`: the rights class `rnd_noncommercial`, the folded lexical form `exact_folded_vi_v1`, and the `infor.txt` parser. The exact query strings and hit lists were not kept after the context was compacted; this section is a summary, not a transcript.

## Cleanup

Probes under `.tmp/r3-review/kbimport/` and the scratch mutant copy were deleted after this file was written. Nothing is running.

---

# Round 2: delta re-review of fix round 1 (`b46ecc6a..4db8894c`, decision 112 step 4)

Reviewer: Claude Sonnet 5.5 (no effort setting). Read-only: no code edit, Git write, network, GPU or paid call. Step 0 (read-only role): scope is each first-round finding plus regressions in the changed lines; plan is a scratch copy of `4db8894c` and of base `f5e1e16b`, probes, one run of the changed tests, 5 mutants; finish line is a per-finding table and a verdict.

## Verdict: **ACCEPT**

All ten first-round findings are fixed with evidence; no P0-P2 in the delta. Three P3 notes below, none blocking.

## Per-finding status

| ID | Sev | Status | Evidence |
|---|---|---|---|
| F1 | P2 | **fixed** | `create_bundle` refuses 422 `bundle_selection_rights_class` (count, no bundle file written) before the freeze; `build_frozen_reference_bundle(..., rights_class_uses)` is required and narrows selection (`local_vlm`), editor (`editor_reference`), cloud editor (`+cloud_editor_reference`), cloud verifier (`cloud_vlm`). Route tests pass; mutants MF (cloud editor drops the editor term) and MH (precheck removed) killed. Only caller of the builder in `src`/`scripts` is `knowledge_production.py` |
| F-01 / F2 | P1 / P3 | **fixed** | Probe (v1, v2, v3, folded form, description `Zorbaxil..\nQuuxandra..\nLast line Vexwort..`): v1 and v2 find none of the description words and not `nquuxandra`/`nvexwort` (no `n<word>` token; evidence document has no description); v3 finds `Zorbaxil`, `Quuxandra`, `quuxandra`, `Vexwort` (text `Description: ...` on one line) and no `n<word>`. Mutant MB (description back in the evidence document) killed |
| v1/v2 bytes unchanged | - | **verified** | Same probe test run on base `f5e1e16b` (before any description) and on `4db8894c` over the `test_knowledge_index` corpus: `(record_id, searchable_text, evidence_document)` digests are identical for `canonical_json_v1` (`828aaeb5...`) and `semantic_text_v2` (`815c7e0e...`); import origin of each tree asserted. The author's legacy payload-digest pin stays green |
| F-02 | P2 | **fixed** | `test_every_committed_profile_with_a_knowledge_index_names_the_projection` expects `semantic_text_v3` when `rights_class_uses` is non-empty (2 profiles) and `canonical_json_v1` otherwise (>= 15); any other id is a failure by equality |
| F3 | P3 | **fixed** | `test_source_evidence_whose_class_denies_text_index_is_refused`, with a permitted control. Mutant C of round 1 is covered by that test (author mutants only; I did not re-run C) |
| F4 | P3 | **fixed** | `max_v3_description_characters(1024)` = 6120; `InforImportRule` refuses above it at load (6121 and 8192 refused, 6120 accepted); the exact-fit test builds the 8192-character projection with two 1024-character labels and shows 6121 fails. Mutant MI (room off by one) killed. See N2 |
| F5 | P3 | **fixed** | `skippedRightsClass` in `IndexStatus` (API), manifest (required, `ge=0`, missing refused) and production state (default 0 for an older state); build, activate and restart tests pass. No frontend or `contracts/` schema lists the status fields, so nothing else breaks (`frontend/src/api/types.ts` ignores the extra field). See N1 |
| F6 | P3 | **fixed** | `0.01 <= weight <= 100.0`, finite, validated at config load (`config.py:4840`) and in the retrieval settings; refusals 1e308, 100.001, 1e-300, 0.0099 and both bounds accepted. Probe at the corners `(100,100) (100,0.01) (0.01,100) (0.01,0.01)` over 43 rows: scores are finite and the exact-accent hit still ranks first (1.0 vs 0.5) |
| F7 | P3 | **fixed** | Committed class grants exactly `index_text` + `use_as_editor_input`; the committed map of both experiment profiles permits exactly four uses (no publish, training or cloud editor) |
| F-03 | P3 | **fixed for v3**, residual for v1 | v3 text holds keyword and description only (probe text `Wug Kind\nDescription: ...`); six locator/folder terms find nothing under v3. `canonical_json_v1` still indexes the whole evidence document; documented, and the R3 profiles use v3 |

## Regression sweep (changed lines)

- **Every path from a record to an editor reference, verifier/VLM input or cloud call consults the map:** index (`knowledge_index.py:442` and the source-evidence check at `:594`, skip counted); automatic bundles (`_gate_candidate`, `_validate_resolution`, unchanged); curator freeze (fixed); explicit references (`reference_pipeline.py:157` subset check, then only the projections are passed to the editor and verifier); audit `knowledge_candidates` (no producer in `src`/`scripts`; default `()`); Gemini and Claude transports (need `send_to_cloud`, which the importer denies); `retrieve` (curator output). No other builder of `FrozenReferenceBundle` in `src`/`scripts`. Counting: the index and the freeze refusal count; the per-projection narrowing in the builder is not counted (the author lists it as a residual, contract change).
- **Config-load validation:** description bound (curator profile) and weight range (retrieval and config) refuse at load, each with a refusal and an override test.
- **Manifest:** `knowledge-production-snapshot-v3` is itself new in `b46ecc6a` (base has v2), so a v3 manifest lacking the new count only exists on this unmerged branch; no migration is owed.

## New findings (all P3, nonblocking)

| ID | Sev | Where | Finding | Evidence |
|---|---|---|---|---|
| N1 | P3 | `knowledge_production.py:692` | The state repair at startup (state's `active_revision` differs from the loaded manifest, as after a crash after the pointer write) copies `skipped_rights_class` from the manifest, but no test covers it. Mutant MG (`0` instead of the manifest value) survived `test_knowledge_curator_review.py` (65 passed). Wrong output: `skippedRightsClass: 0` after such a recovery although records were skipped. Minimal fix: one assertion in the existing post-pointer-crash restart test (`test_restart_selects_new_complete_generation_after_post_pointer_crash`) that the status carries the manifest's count | reproduced (mutant) |
| N2 | P3 | `references.py:166`, `knowledge_text_projection.py:131` | The 6120 room protects the importer only. `ReferenceConcept` still accepts a description up to 8192, and a hand-written record of about 8150+ characters (with its label) makes `semantic_text_v3` raise for the whole index build, the failure mode of F4. Needs a direct store write above the importer path; fail-closed. Minimal fix: lower `MAX_CONCEPT_DESCRIPTION_CHARACTERS` to the v3 room, or skip and count such a record | reasoned (round 1 reproduced the build error at 8192; a 7000-character description with a short label fits, probed) |
| N3 | P3 (docs) | `docs/retrieval.md` ("Curator bundles"), task sweep row "Explicit references" | "Explicit editor references must be selected entries, so they inherit the gate" is true for `local_vlm` only. A record whose class lacks `editor_reference` is selected but absent from the editor projection, so an explicit reference to it passes the subset check and is silently not given to the editor. Fail-closed and the same as a record-level `use_as_editor_input` denial | reasoned (`reference_pipeline.py:157-171`) |

Observation, not a finding: a curator bundle frozen before a profile narrows the class map is not re-gated when read (`get_bundle`); the same holds for record-level rights after freeze, and the bundle expires with its rights.

## Checks run

- Changed tests, once, through `test_slot.py`, `-n 2`, on a scratch copy of `4db8894c`: `test_reference_bundles.py`, `test_knowledge_curator_review.py`, `test_knowledge_api.py`, `test_knowledge_infor_import.py`, `test_rights_classes.py`, `test_folded_lexical_retrieval.py`, `test_knowledge_text_projection.py`, `test_r3_gen_8gb_profile.py`: **489 passed**.
- Mutants (scratch copy, focused files, 5): MB killed, MF killed, MH killed, MI killed, **MG survived** (N1).
- Probes: v1/v2/v3 multi-line description, digest comparison against base, weight corners, description room. Hypothesis `explore`: `not_run` (no parser or grammar change in this round). Ruff, mypy: `not_run` (author ran them once; no concrete suspicion). Full suite: `not_run` (worktree rule).
- Cleanup: `.tmp/r3-review/kbimport2/` (probes, base and mutant copies, temp dirs) deleted; nothing is running.
