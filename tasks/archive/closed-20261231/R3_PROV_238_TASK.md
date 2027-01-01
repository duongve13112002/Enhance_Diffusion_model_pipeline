> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-PROV: conditional licence provenance for generated and edited results (R-238, decision 240)

Step 0 only (decision 336). Read-only trace on branch `r3-config-499-20261028` at HEAD `c77fa518` plus the uncommitted T-CFG round-1 edits. No runtime file was changed. Provenance of every claim: file:line read in this worktree.

## Brief header

- **Goal:** a result records the licence and the attribution or ShareAlike duty of a reference only when a reference that carries that duty was actually used. Everything else adds nothing.
- **Done check:** the finish line below, all checkable by tests and one grep.
- **Scope (proposed, after approval):** `generation_pipeline.py`, `generation_references.py` (read), the correction result path (files named in the plan), `docs/generation-pipeline.md`, `docs/knowledge-platform.md`, `tasks/REQUIREMENTS.md` R-238 status, new tests.
- **Run limit:** CPU only, no network, no paid call, no GPU.
- **Trivial:** no.
- **R-IDs:** R-238 (R-230, R-185 and R-261 feed it). Decisions 240, 497, 498.

## 1. Trace: what exists

| Item | Where | Finding |
|---|---|---|
| Licence fields of a stored reference | `references.py:257-263` (`RightsPolicy.license_id`, `rights_holder`, `attribution_duties`), `knowledge_contracts.py:273-275` | The rights policy carries three licence fields. No structured `attribution_required`, `share_alike`, licence URL or source URL on the policy. |
| Collector/curator rules | `knowledge_curator_import.py:158-161` (`LicenseRule.attribution_required`, `share_alike`), `:195-213` (flags must agree with the licence id) | The two flags exist only in the import profile, not on the stored record. |
| What the import writes | `knowledge_curator_import.py:1021-1050` | For an attribution licence the duty string is `"<author>; licence <id> (<licence URL>); source <source URL>"`; for ShareAlike a second string `"ShareAlike: adaptations must be shared under <id> or a compatible licence"`; for CC0 no duty string. `rights_holder=author`. Title and source URL also live on the source-document record (`knowledge_contracts.py:151-158`, `source_locator`), written at `:1051-1053`. |
| Frozen into the generation bundle | `knowledge_auto_bundles.py:398-424` (`AutoBundleRights.license_id/rights_holder/attribution_duties`, filled at `:1419-1422`), `generation_references.py:276-288` and `:1240-1244` (`GenerationReferenceRecord`) | Licence terms are frozen with the bundle (PM-1), bound by `rights_policy_id`, `rights_version_id` and `rights_payload_sha256`. The source title and source URL are not frozen as fields; the source URL, licence URL and author reach the result only inside the free-text duty string. |
| Generation result provenance | `generation_pipeline.py:1492-1534` (`_has_duty`, `licence_duties`), `:3229-3243` (recorded once, from the post-downscale roster), `:4360-4361` (written into the final record), tests `test_generation_pipeline_failures.py:652-684` | A generation job records `record["licence"]`: one entry per used reference with `use` = `generator` or `enhancer_only`, licence id, holder, duties, policy id, version id, payload digest. A dropped reference nobody looked at adds nothing. A resumed job reuses the stored list (`:3229-3231`). Exposed by `generation_jobs_api.py:149` (the whole `record`). |
| The duty test | `generation_pipeline.py:1492-1493` | `_has_duty` is `bool(license_id or rights_holder or attribution_duties)`: any non-empty field counts. |
| User-supplied references (497) | `generation_pipeline.py:461,496,542-544` | They are request images, hashed and counted (`user_reference_count`, `user_references_sha256`), never a store record. They have no licence and add nothing, which matches R-238. No `user_reference_ids` symbol exists in `src`, `tests`, `docs` or `tasks` (grep); the E1 id list is not built in this tree. |
| The 46 `rights-class:rnd_noncommercial` assets (498) | `knowledge_infor_import.py:427-436` (`license_id=rights-class:<name>`, `attribution_duties=(class_rule.duty,)`), `configs/knowledge-curator-import.example.yaml:174-177` (duty text "R&D, non-commercial use only; image source unknown; ...") | Both fields are non-empty, so today `_has_duty` is true and a generation that sends one of these images records a `licence` entry (holder `None`, the class marker as licence id, the declaration as duty). That is generic licence metadata for the user's own images. |
| Edit/correction result provenance | `correction_pipeline.py:444,795-804` (`sent_references`), `reference_downscale.py:168-195` (`SentReferenceRecord`), `auto_reference_evidence.py:552-575` (`AutoReferenceAllocation`, `AutoEditAssignment`) | A correction result records which references were sent (ids, digests, sizes) and which were assigned to which edit. It records no licence, holder or duty (grep for `licen`, `rights`, `attribution` in `correction_*.py`, `reference_multipass.py`, `reference_pass_execution.py`, `edit_batching.py`, `edit_rounds.py`, `auto_reference_stage.py`: no match). |
| Generate+edit flow | `auto_reference_stage.py:128-162` (`FrozenBundleInput`) | The correction reuses the generation job's frozen bundle, so the duties are available at edit time, but the delivered result does not merge the generation `licence` list with the edit's. |

Answers to the two questions in the brief:

- **Does any output carry the source of a duty reference that was used?** Yes, for generation only, and only as text: author, licence URL and source URL sit inside `attribution_duties[0]` for CC BY and CC BY-SA imports (CC0 has no duty string and, with the `_has_duty` rule, would still be listed because `license_id` is set). No structured `source_url`, `title` or `licence_url`. No edit or correction output carries any.
- **rnd_noncommercial (498) and user references (497):** the 46 class assets would wrongly appear in `licence` today (row above); user references add nothing (correct).

## 2. Gap list

| R-238 clause | Current behaviour | Evidence | Gap |
|---|---|---|---|
| Record the licence and duty of a duty-carrying reference that was actually used | Generation does it (`generator` / `enhancer_only`) | `generation_pipeline.py:1496-1534`, tests `lc02`, `lc03` | None for generation sends; structured source fields missing (see Q2). |
| Edits record it too | Not recorded | no match in the correction path; `sent_references` has no rights | **G1:** an edit that sent a CC BY or CC BY-SA reference records no duty. |
| Only when a reference carrying that duty was used; user images add nothing | Any non-empty licence field counts as a duty | `generation_pipeline.py:1492-1493`; `knowledge_infor_import.py:429-433` | **G2:** CC0 (licence id only) and every `rights-class:*` record (id plus declaration text) are recorded as if they carried a duty. This breaks "no generic licence metadata" the moment the user's own images are indexed. |
| No generic licence metadata on every output | Absent when no reference was sent (`test_generation_pipeline_failures.py:136`) | same | Holds only until G2 is fixed for the class records. |
| Used means used (dropped references add nothing) | Post-downscale roster; `enhancer_only` over-records by design (Q-2) | `generation_pipeline.py:3207-3243`, `:1517` | **G3 (decision needed):** a reference only the enhancer saw is recorded; R-238 says "actually used" (Q3). |
| Multi-pass, batched and round edits | Nothing recorded per pass | `reference_multipass.py`, `edit_batching.py`, `edit_rounds.py` carry no rights | **G4:** the union over the delivered chain's passes is not computed. |
| Generate+edit result | Generation list only | `auto_reference_stage.py:128-162` | **G5:** the delivered result needs one deduplicated list (generation plus edit), keyed by `rights_version_id`. |
| Resume | Generation resumes from the stored list | `generation_pipeline.py:3229-3231` | Unproven for the correction path; no test pins a resumed generation or edit job. |
| Rights stay `index_text` and `use_as_editor_input` for CC BY, CC BY-SA and CC0 | Import profile grants exactly those | `knowledge_curator_import.py:158-175`, `configs/knowledge-curator-import.example.yaml` | None; keep, and add one test that provenance work does not touch the grants. |
| Source-recording (user words 2026-10-28) | Source URL only inside the duty text | `knowledge_curator_import.py:1026-1029` | Q2. |

## 3. Questions (ranked; each with a recommendation)

1. **What counts as a "duty" (G2)?** Option A: a duty exists only for an attribution or ShareAlike licence, so CC0 and every `rights-class:*` record add nothing. Option B: also record a class declaration like `rnd_noncommercial`.
   - *Recommendation A.* Class records are the user's own images (498 default, "ko care quyền"); the declaration is a use limit already enforced by `rights_class_uses`, not an attribution. Test it without a schema change: duty = non-empty `attribution_duties` and `license_id` is not a rights-class marker (reuse `rights_class_of`, which already survives the R1-3 spoof fold). A deployment that wants a class to be recorded would need a per-class profile flag; skip that until asked.
   - *Example, one CC BY image and one user image, A:*
     ```json
     "licence": [{"roster_index": 1, "reference_asset_id": "asset-...", "use": "generator",
       "license_id": "CC-BY-4.0", "rights_holder": "Jane Doe",
       "attribution_duties": ["Jane Doe; licence CC-BY-4.0 (https://creativecommons.org/licenses/by/4.0/); source https://commons.wikimedia.org/wiki/File:Cat.jpg"],
       "rights_policy_id": "...", "rights_version_id": "...", "rights_payload_sha256": "..."}]
     ```
     The user's own image (class record or request image) has no entry. A result that used only user images has no `licence` key at all.
2. **Do we add structured `source_url`, `source_title` and `licence_url`?** Option A: no, keep the duty string. Option B: add the fields to `AutoBundleRights`, `GenerationReferenceRecord` and the policy (bundle version bump, digests change, collector re-import).
   - *Recommendation A for now:* the string already contains author, licence URL and source URL for the only duty licences (CC BY, CC BY-SA), and a schema bump is a large change for a presentation gain. Structured fields can follow if a consumer needs to parse them. Say so if you want B.
3. **Is a reference only the enhancer saw "used" (G3)?** Option A: keep `enhancer_only` (over-record, the Q-2 position). Option B: drop it, record only what the generator or editor received.
   - *Recommendation A:* it is labelled, rare (only when the roster was dropped after the enhancer looked at it) and the legal error is the safe one. R-238 says "actually used", so this needs your word.
4. **Edit scope (G1, G4, G5): what is "used" for an edit?** Recommendation: the references actually sent to the editor in the delivered candidate's chain (every pass, batch or round that ran), taken from the executed sends (`sent_references` plus the auto-reference record), not the planned assignments; unselected candidates and `dropped_*` allocations add nothing. For generate+edit, the result carries one list: generation entries plus edit entries, deduplicated by `rights_version_id`, each with `use` = `generator` | `editor` | `enhancer_only`.
   - *Example:* a generation that used CC BY image A, then an edit pass that sent A and CC BY-SA image B, gives two entries: A (`generator`, `editor`) and B (`editor`) with B's ShareAlike string.
5. **Where do edit-only jobs publish it?** Recommendation: a top-level `licence` list in the correction job's result record, the same shape and name as generation's, absent when empty; no separate endpoint or response header. The exact file is chosen after reading `correction_jobs.py` and `correction_jobs_api.py` (not yet read).

## 4. Plan

1. **Duty classifier (G2):** one function `reference_has_duty(record)` in a small module used by generation and correction; unit-tested with CC BY, CC BY-SA, CC0, `rights-class:rnd_noncommercial`, a spoofed marker (U+2212, Cyrillic і), a missing licence. Replaces `_has_duty`.
2. **Edit side (G1, G4, G5):** read the correction result and job records; add a pure function that builds the entries from the executed sends and the frozen bundle rights (never a later registry read); merge with the generation list for generate+edit; persist in the same record the result is written to, so a resume reuses it.
3. **Docs once at acceptance:** `docs/generation-pipeline.md` (shape and rule), `docs/knowledge-platform.md`, R-238 status in `tasks/REQUIREMENTS.md`, `implementation-notes.md`.
4. **Tests (new file `tests/unit/test_r3_prov_238.py`, plus extending the generation failures file):**
   - a duty reference used (generation, edit);
   - a duty reference retrieved but dropped (no entry), and enhancer-only per Q3;
   - only user images, class records and CC0 (no `licence` key);
   - ShareAlike (the string appears; CC BY-SA also carries the attribution string);
   - multi-pass, batched and round edits (union, deduplicated, order stable);
   - generate+edit (one merged list);
   - a resumed generation job and a resumed edit job (list identical to the uninterrupted run, no second computation);
   - a Hypothesis property: a result has an entry iff some used reference passes the classifier;
   - grants unchanged: CC BY, CC BY-SA and CC0 import grants are exactly `index_text` and `use_as_editor_input`.
5. **Mutants:** 3 to 5 on the classifier and the merge (drop the class exclusion, drop the dedupe, count planned instead of sent).
6. **High-risk handling (decision 130):** this is provenance and legal-record binding; one pre-mortem pass by another model family on the classifier and the merge before code, one fresh reviewer.

### Configuration impact

None expected: the rule is a fixed legal-record rule, not a deployment, cost or quality choice, and no model, path, device, timeout or concurrency value is touched. It would become one validated profile field only if Q1 answers B (per-class recording) or Q3 answers a per-deployment choice; then the row needs a committed value, an override test and a refusal test. Retained literals in the changed path to classify at handoff: `use` values `generator`/`enhancer_only`/`editor` (protocol-bound), the `licence` key (protocol-bound).

### Finish line (checkable)

1. `rg "_has_duty"` finds no remaining use; the classifier tests above pass.
2. A generation using one CC BY image and one user image gives exactly one `licence` entry; using only user images, class records or CC0 gives no `licence` key (test).
3. An edit chain with two passes and a batch gives the union of the references actually sent, once each (test); a generate+edit result gives one merged list (test).
4. A resumed job gives the same list (test).
5. Ruff and mypy once; focused tests through the test slot; `rights_class_uses`, grants and the committed profiles are unchanged (existing profile tests pass).
6. R-238 status and the docs updated once; nothing left running; scratch removed.

### Research required before code

None external. The rule is project-owned and the licence terms are already frozen in the bundle. Read before code: `correction_jobs.py`, `correction_jobs_api.py`, `reference_pass_execution.py`, `edit_batching.py`, `edit_rounds.py` and the result writer, to find the single place the delivered chain's sent references are known. Decision 240 has no row in `tasks/DECISIONS_INDEX.md` (grep), so its wording is taken from R-238 only.

### Not done (Step 0)

No code, config, or test change; no test was run in this step.

## Build (after decision 512 approval)

### Base re-check (c77fa518 to HEAD 5f2fa9b9, 55 commits, 58 `src` files)

- `_has_duty` and `licence_duties` unchanged in meaning (`generation_pipeline.py` moved by about +500 lines). The call site now skips user references (`is_user_reference`, E1 user references are synthetic `GenerationReferenceRecord`s with `license_id None`, `rights_policy_id user_supplied`, `generation_request_images.py:140-160`).
- New: generation edit flow (`edit_source`): no generator prompt, `send=False`, so generation records no licence there; the correction supplies it. New: user references reach the editor (`reference_pass_execution.py` `user_ids`, `support.user_references`); they are not bundle entries, so no rights.
- Edit side unchanged in the facts that matter: `auto_references.allocate_references` sends bundle entries (`entry.rights` is `AutoBundleRights`), `AutoReferenceRecord` is stored in the candidate summary (`candidate_coordinator.py:4463`), a multi-pass chain lists each pass in `summary["multipass"]`.

### Design (fixed by decision 512, additive, no schema version bump)

- `licence_provenance.py` (leaf module): `has_licence_duty` (not a `rights-class:` marker, and a non-blank duty string or a `CC-BY*` id; CC0 and classes add nothing), `LicenceEntry` (generation shape plus `uses`, the ordered union of `generator`/`editor`/`enhancer_only`; `use` stays the first), `merge_licence` (one entry per `rights_version_id`, conflicting terms of one version raise `LicenceProvenanceError`), `licence_from_summary` (own record plus every pass of a chain).
- Edit: `PreparedAutoReferences.licence` is built from the references actually sent in an attempt (`_sent_licence`, `use editor`); `AutoReferenceRecord.licence` (omitted while empty, so digests of attempts without duties are unchanged); `correction_licence.delivered_licence` reads it back from the stored report of the deliverable's candidate; the correction job receipt gets top-level `licence` (omitted while empty) and `licence_unreadable` (never an empty list for an unreadable record).
- Generate+edit: `CorrectionOutcome.licence`/`licence_unreadable`; the correction record keeps its own list; the job-level `licence` merges generation and correction only when the delivered image is the correction's (`delivery.kind == "correction"`).
- Not covered by design (stated): identity-judge views of a reference are verification, not use.

### Result (attempt 1, uncommitted, no git writes)

Behaviour, per decision 512: an entry only for an attribution or ShareAlike duty (CC0 and `rights-class:*` add nothing, `_has_duty` removed); `enhancer_only` counts as used; edit "used" = allocation outcome `sent` in the delivered chain, one entry per `rights_version_id` with the union of `uses`; edit-only job: top-level `licence` on the correction receipt; generate+edit: merged only when the correction's image is delivered; unreadable or clashing report: `licence_unreadable: true`, never an empty list. No schema bump (all new fields `exclude_if` falsy).

Changed: new `licence_provenance.py`, `correction_licence.py`; `generation_pipeline.py`, `generation_correction.py`, `auto_references.py`, `auto_reference_evidence.py`, `correction_jobs_api.py`, `rights_classes.py`, `wp8_live_io.py` (receipt parity: optional keys `licence`, `licence_unreadable` and their shape check), the four evidence manifests (`flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py`, `qwen21_qualification.py`: the two new leaf modules). Tests: `tests/unit/test_r3_prov_238.py` (new, 60 cases incl. a Hypothesis property), `test_generation_correction_adapter.py` (fake store gains `candidates_for_job`), `tests/fixtures/r3_depth_inventory.json` (one BOUNDED row), `tests/support/config_effect_allowlist.py` (`LicenceEntry` skipped root, evidence data). Docs: `docs/generation-pipeline.md`, `contracts/README.md`, `implementation-notes.md`.

### Configuration audit

Configuration impact: None. The rule is a fixed legal-record rule, not a deployment, cost, quality, model, path, device, timeout or concurrency choice; no profile, key or default changed (committed profiles untouched, so no digest-pin suite needed a re-pin). Decision 512 fixed the rule values.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Which references record a duty | None (fixed rule, decision 512) | `has_licence_duty`, `LicenceEntry` model (extra forbid, bounded) | n/a | classifier param tests and Hypothesis property; malformed entry refused (`test_a_malformed_entry_is_refused_not_dropped`) | safety-bound |
| `LICENCE_USES` / `LicenceUse` (`generator`, `editor`, `enhancer_only`) | None | `Literal`, ordered unique `uses` validator | n/a | uses-union test; unknown or unordered use refused | protocol-bound |
| `_ATTRIBUTION_FAMILY` (`CC-BY*` id counts without a duty string) | None | regex, prefix match | n/a | `CC-BY-4.0` with no duties records; CC0 and look-alikes do not (mutant M5 killed) | safety-bound |
| `_MAX_LICENCE_ID`, `_MAX_HOLDER`, `_MAX_DUTIES`, `_MAX_DUTY_CHARACTERS` | None (the frozen bundle's own bounds) | field constraints | n/a | oversized entry refused (malformed-entry cases) | protocol-bound |
| `_MAX_SUMMARY_DEPTH = 4` (chain and pass nesting) | None | `LicenceProvenanceError` over depth | n/a | `test_an_over_nested_summary_is_refused` | safety-bound |
| `_EDITED_KINDS` (deliverable kinds that carry an edit) | None | frozen set | n/a | source deliverable returns `[]`; edited kinds are read (FakeStore tests) | protocol-bound |
| `licence`, `licence_unreadable` record and receipt keys | None | pydantic fields, optional, `exclude_if` falsy | n/a | present/absent tests; `test_parity_constants_equal_the_server_code` | protocol-bound |
| Call, budget, route, model, device, path, timeout, concurrency | not touched | n/a | n/a | n/a | none changed |

No retained literal in the changed path is `defect`.

### Checks (all tests through `test_slot.py -n 2`, `PYTHONPATH` unset)

- New file: 60 passed. Sweep of the new file plus the 173 test files that import a changed module (incl. `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`): 11934 passed, 21 failed, 18 skipped. After fixing the 19 caused by the change (evidence manifests x15, adapter fake store, depth inventory, `wp8_live_io` parity, config-key-effect skipped root) the failed files were re-run: 828 passed, 1 failed.
- Remaining failure, not caused by this change: `test_auto_reference_revocation.py::test_revocation_coordinates_another_process`. Its subprocess asserts `image_correction` is imported from the worktree `src`; with `PYTHONPATH` unset it imports the main checkout's package (the `is_relative_to` assert, line 5 of the child code), so it cannot pass in a worktree. Not re-run on the base. `test_generation_correction_lifecycle` failed once under load (timing-window test) and passed in the re-run.
- `ruff check src tests`: All checks passed. `ruff format --check src tests`: 1396 files already formatted. `flake8 src tests`: no output. `mypy` (run once on the final logic; one error-text edit after): Success, no issues found in 437 source files.
- Mutants (5, scratch copy, focused file, each killed by a named assertion): M1 class exclusion removed (`test_only_an_attribution_or_sharealike_duty_counts[rights-class...]`), M2 uses union dropped (`test_one_rights_version_is_one_entry_that_lists_every_use`), M3 edit duties merged when the generation image is delivered (`test_a_correction_that_is_not_delivered_adds_no_edit_duties`), M4 record accepts an unsent reference (`test_a_record_naming_an_unsent_reference_is_refused`), M5 CC-BY id without duty string ignored (`..._counts[CC-BY-4.0-duties3-True]` and the property test). A first mutant run was invalid (backslash `pythonpath` made every run a collection error) and was discarded.

### Residuals

- "Sent" is the attempt's allocation outcome, not proof the provider received the bytes; doubles only, no live editor call.
- Identity-judge views of a reference are verification, not use, and are not recorded. URLs live inside `attribution_duties` text (no structured URL field).
- The hashed scopes of the served evidence moved (changed `src` files and four manifests); evidence bound to them must be regenerated.

### Handoff

- **Current status:** built and checked as above; uncommitted; no git writes.
- **What was already done:** code, tests, docs once, sweeps, lint, mypy, mutants.
- **What the next agent must do:** review the diff (high-risk: provenance), commit, and let the Ubuntu CI confirm `test_auto_reference_revocation` (a worktree-only failure).
- **What must not be repeated:** the sweep and the mutants; `_has_duty` is gone, do not reintroduce a licence-id-or-holder test.

## Review 1

Reviewer 1 of 2 (Sonnet 5.5, read-only, single pass, decision 112). Subject: `git show 01af2f79` (21 files). **Verdict: FAIL (1 P2 blocks; 1 P2 needs a PM scope ruling).** Bug class for F1: a fail-open path beside a fail-closed one (a record that cannot be read says so, a record that is absent says nothing).

### Findings

| # | Sev | File:line | Probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P2 | `generation_correction.py:383-388` (with `generation_pipeline.py:1232`, `:1458`) | Scratch test: store with no `current_deliverable` record, disposition = automatic pass, delivered candidate report holding a CC-BY `auto_references.licence` entry; `adapter(...).correct(handoff())` | `passed=True`, `delivered_sha256=None`, `licence=()`, `licence_unreadable=False`; expected the entry, or `licence_unreadable=True` | `licence` is read only when `offered_sha256 is not None`, but a bound pass is accepted with `offered_sha256 None` (`claim.offered_sha256 in {None, result_sha256}`) and the correction image is then delivered from the claim. A delivered generate+edit result with a CC-BY/ShareAlike reference gets no entry and no flag. The existing test `test_a_correction_without_a_stored_deliverable_offers_nothing` is exactly this state, and no test pins its licence | In `_outcome`, when `delivered` (the claimed pass) is not None and `offered_sha256 is None`, set `licence_unreadable = True` (or read the candidate whose digest equals `delivered`); add the test | adapter step reproduced; pipeline step reasoned from the two cited lines |
| F2 | P2 (PM ruling) | `reference_bundles.py:64-81` (`FrozenReferenceEntry`), `correction_runtime.py:471` | Read only | A correction job may carry a caller `reference_bundle` (explicit references). Its entries hold `rights_policy_id`/version only, no licence id, holder or duties, and nothing builds an entry for them | A duty-carrying knowledge reference sent through this route reaches the delivered edit with no entry and no `licence_unreadable`; neither the task residuals nor the docs name the route | Either state it as a residual and refuse or flag `licence_unreadable` when the delivered chain sent an explicit-bundle reference, or freeze the terms into the entry | reasoned (route live: `correction_jobs_api.py:121`; not run) |
| F3 | P3 | `licence_provenance.py:188-207` | `licence_from_summary` on a chain with pass 1 = `a`, pass 2 = `b` | Order `["b","a"]` (stack pop, reverse pass order); docs and `merge_licence` say first-seen order | Deterministic, so digests are stable, but a client reading the list sees the last pass first and the Step-0 example (A then B) does not hold | Iterate children in order (`reversed` push or an index queue); add an order assertion | reproduced |
| F4 | P3 | `docs/generation-pipeline.md` (Rule bullet), `generation_pipeline.py:3398` | Read | Doc: "a user reference that itself carries a licence duty is recorded". Call site filters `is_user_reference` out before `licence_duties`; only the direct function call (test) records it | Docs vs code; a user reference has `license_id None` by construction, so no wrong result | Reword the doc to "the classifier would record it; the generation call site never offers user references" | reasoned |
| F5 | P3 | `licence_provenance.py:188-207` | Mutant: drop `"edit_rounds"` from the key tuple | Survives (59 passed) | No wrong result today: `edit_rounds.py:161` refuses rounds on any automatic-reference route, so no round carries a record. The key is dead and untested | Remove the key or test it | reproduced |

### Checked and clean

- Dedup by `rights_version_id` keeps two versions apart (`test_two_versions_stay_two_entries_in_first_seen_order`); one version with different payload digest, holder, duties, policy or asset is refused (`LicenceProvenanceError`), killed by the mutant that drops `rights_payload_sha256` from `_identity`. Rights are minted one per image (`rights-<sha>`/`...-ref-v1`, `knowledge_curator_import.py:1106-1118`), so the asset-id term of `_identity` cannot raise for a real bundle.
- Multi-pass and batched chains: every pass writes its own `auto_references` record (`reference_pass_execution.py:470`, `_result_summary` nested at `candidate_coordinator.py:4461,4476`); the terminal copy is merged once. A pass that ran but whose output was not kept is over-recorded (safe direction). Edit rounds never run with automatic references (`edit_rounds.py:161`).
- The edit chain reads the deliverable's own candidate (`ordinal == candidate_index`, report hash verified, killed by the hash mutant), not an intermediate; `source` deliverable gives `[]`; `raw_candidate`/`composite_candidate` are the only edited kinds (`correction_jobs.py:283-288`).
- Generate+edit: merged only when `delivery.kind == "correction"`; a clash keeps the generation list and sets `licence_unreadable`. User references and `rights-class:*`, CC0 add nothing; `is_rights_class_license` is an exact prefix test, so a look-alike marker keeps its duty (over-record). Classifier look-alike ids (`CC–BY`, full-width, zero-width) with a blank duty string yield no entry, but the importer only writes ASCII ids from the CC0/CC BY/CC BY-SA allowlist and always writes the duty string, so no reachable path.
- No schema bump: `licence`, `licence_unreadable`, `AutoReferenceRecord.licence` are `exclude_if` falsy. `wp8_live_io` parity accepts the two keys.
- Residual "sent = allocation outcome, not proof of receipt": acceptable. A delivered attempt's result was produced by the editor call that carried those bindings; a reference trimmed or failed after allocation can only over-record. State it as the safe direction; no live editor call ran (doubles only), which the task already says.

### Run

| Command | Result |
|---|---|
| `test_r3_prov_238.py` + `test_generation_correction_adapter.py` via `test_slot.py -n 2`, `PYTHONPATH` unset | 124 passed |
| `test_r3_prov_238.py --hypothesis-profile=explore -k property` | 1 passed |
| Probes (scratch copy, `tests/unit/test_probe_prov.py`) | F1 and F3 reproduced; look-alike ids as above |
| Mutants (3, scratch copy, `test_r3_prov_238.py`) | M1 drop `edit_rounds` key: survived (F5); M2 drop `rights_payload_sha256` from `_identity`: killed by `test_one_version_with_two_different_terms_is_a_binding_error`; M3 skip report-hash check: killed by `test_an_unreadable_delivered_report_raises_never_an_empty_list[hash]` |
| `not_run` | ruff, mypy, full suite (author ran them once); a live editor call; a real HTTP receipt test (no test drives `_licence_entries` through the app; only the pure pieces and parity are tested) |

### Coverage

| Dimension | Result |
|---|---|
| Missing attribution (multi-pass, batch, retry, re-added reference, variants) | F1, F2; the rest clean |
| Entry for an unsent reference | Clean (record validator refuses it; mutant M4 of the author) |
| Dedup collapse of two rights versions | Clean |
| Intermediate vs delivered result | Clean |
| Ordering and digest stability | F3 (order), digest clean |
| Malformed rights metadata | Clean (missing holder records; unknown id with a duty records; look-alike class spellings keep the duty) |
| Docs vs code | F4 |
| Tests | F5; no HTTP-level test of the receipt |
| Configuration audit | Clean (no deployment value; classes accurate) |
| Secrets, lifecycle | Clean: nothing started; scratch removed |

## Fix round 1

Findings to fix in ONE attempt (decision 112): F1 a claimed pass with nothing offered skips the licence read (set `licence_unreadable`); G-F1 non-mapping or non-list stored licence data must raise `LicenceProvenanceError` (+ Hypothesis property, + API-level receipt test); R1-F2 caller `reference_bundle` route (PM ruling: record if the terms resolve, else `licence_unreadable: true`); F3 multi-pass order; F4 pass all references to `licence_duties`; F5 dead `edit_rounds` key.

Plan and findings so far (code inspection):

- `delivered_licence(store, job_id, *, must_deliver=False)` raises when a pass is claimed (the delivered digest is known) but no edited deliverable record exists; `_outcome` reads whenever `offered_sha256 is not None or delivered is not None`.
- `merge_licence` validates group type (list or tuple) and item type (Mapping) and catches `(ValueError, TypeError)`; `_collect` becomes an ordered queue; `licence_from_summary` checks Mapping; the `edit_rounds` key is dropped (`edit_rounds.py:161` refuses rounds on automatic-reference routes, so no producer writes it).
- R1-F2: `FrozenReferenceEntry` (`reference_bundles.py:64`) keeps only `rights_policy_id` and `rights_policy_version_id`; the correction service has no rights registry (the knowledge service is separate and reached only over its versioned protocol); `bind_schema_06_request` feeds `bundle.editor_projection` to the editor. Still to check: whether a sent explicit-bundle reference can be told apart in the delivered candidate summary (`sent_references`, `reference_pass`).
### Per-finding table

| Finding | Fix | Tests | Bug-class sweep |
|---|---|---|---|
| R1-F1 (P2): claimed pass, nothing offered, skips the read | `delivered_licence(..., must_deliver=True)` raises when no edited deliverable record exists; `_outcome` reads when `offered_sha256 is not None or delivered is not None` | adapter: `test_a_correction_without_a_stored_deliverable_offers_nothing` now asserts `licence_unreadable True`; `test_a_stored_deliverable_gives_the_outcome_its_licence_entries`; `test_a_corrupt_stored_licence_list_is_flagged_on_the_outcome`; prov: `test_a_claimed_pass_without_an_edited_deliverable_raises` (source kind, no record) | Sibling forms: deliverable kind `source` with a claimed pass (raises), no record (raises), unclaimed job (empty, as before), pass with edited kind (reads). Pipeline merge reads `CorrectionOutcome.licence_unreadable` unchanged. |
| G-F1 (P2): `TypeError` on malformed stored data | `merge_licence` checks group type (list/tuple) and item type (Mapping), catches `(ValueError, TypeError)`; `licence_from_summary` checks Mapping; `_collect` checks `multipass` is a list of Mappings and `licence` a list. Every `dict(...)`/iteration over stored summary data in `licence_provenance.py` and `correction_licence.py` was reviewed (the only others are `loads_bounded` output, type-checked before use) | prov: 11 malformed-summary cases, 6 non-list groups, 5 non-object summaries; Hypothesis `test_property_stored_summary_data_gives_a_valid_list_or_the_modules_error` (arbitrary JSON in licence/multipass/auto_references) and `test_property_merge_takes_arbitrary_groups_or_raises_the_modules_error`; API: `test_a_corrupt_stored_licence_list_gives_200_with_the_unreadable_flag` (4 corruptions, 200, flag, no `licence`), plus a valid receipt and a no-duty receipt | Sibling forms probed: non-mapping entry, non-list `licence`, non-mapping pass, non-list/non-mapping `multipass`, non-object summary, arbitrary nesting. The status route's `except Exception` → 422 stays as the last resort. |
| R1-F2 (P2, PM ruling): caller `reference_bundle` route | `_refuse_caller_bundle`: a stored `REFERENCE_BUNDLE` artifact with a non-empty `editor_projection` and an edited deliverable raises, so the result says `licence_unreadable: true`; an unreadable, ambiguous or corrupt stored bundle raises too. The bundle is read with `loads_bounded` (depth inventory row added) | prov: `test_an_edit_from_a_caller_bundle_that_offered_a_reference_is_unreadable`, `..._that_only_verifies_offers_the_editor_nothing`, `..._beside_an_unedited_source_has_no_licence`, ambiguous and corrupt bundle, automatic-bundle-only job unchanged | **Record branch not implemented, unreachable:** `FrozenReferenceEntry` holds only `rights_policy_id` and the policy version id; the correction service has no rights registry (the knowledge service owns the terms and is reached only over its own protocol, independent-deployment rule); adding terms to the entry changes the hashed `reference_bundle_v1` contract (schema bump, forbidden by decision 512). Over-flag: a bundle with a non-empty editor projection is flagged even if the route dropped every reference (the summary does not name the explicit-bundle references sent; safe direction). |
| F3 (P3): multi-pass order | `_collect` visits `multipass` children in execution order first, then the node's own copy of the terminal pass | prov: `test_a_chain_lists_the_passes_in_the_order_they_ran` (refs first seen in pass 0 and pass 2, root copy = pass 2; the reversed chain flips the result) | Same-order rule for the batched chain (same `multipass` key). |
| F4 (P3): user filter at the call site | `licence_duties(references, ...)` receives every reference; the edit path (`_sent_licence`) never had a user filter | prov: `test_a_user_reference_that_carries_a_duty_is_recorded` (existing) | Checked `auto_references.py`, `generation_pipeline.py`: no other user-role filter on the licence path. A user-supplied request image has `license_id None`, no duties, so nothing is added. |
| F5 (P3): dead `edit_rounds` key | Removed. No producer: `edit_rounds.py` refuses rounds on an automatic-reference route, so no `edit_rounds` record carries `auto_references` | prov: `test_an_edit_rounds_key_is_not_a_source_of_entries` | `_MAX_SUMMARY_DEPTH` stays 4 (chain, pass). |

Other fallout fixed: `auto_reference_evidence.py` error text shortened to one line (ruff E501/format); `SKIPPED_ROOTS` entry for `reference_bundles.FrozenReferenceBundle` (stored evidence data); depth-inventory row for the bundle read.

### Checks (all through `test_slot.py`, `PYTHONPATH` unset, `-n 2`)

- New and changed tests: `test_r3_prov_238.py` (94 tests, was 60), `test_r3_prov_238_api.py` (6), `test_generation_correction_adapter.py` (67): all passed (94 + 6 + 67 in three runs).
- Importer sweep: 148 files (`rg -l` of the six modules in `tests/`, plus `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`, `test_wp8_live_io`): 10 637 passed, 18 skipped, 4 failed. Fallout: `test_config_key_effect` (SKIPPED_ROOTS entry) and `test_json_depth` (inventory row) fixed, re-run green with the digest-pin suites (1 196 passed); `test_automatic_p3_lifecycle::test_a_window_that_closes_after_a_candidate_returns_it_unverified` is the known load-flaky test and passed alone; `test_auto_reference_revocation::test_revocation_coordinates_another_process` fails only in worktrees (environment: separate process cannot see the worktree; unchanged by this task).
- After the last one-line message edit in `auto_reference_evidence.py`, the 14 test files naming it plus the digest-pin and evidence suites were re-run: 1 324 passed.
- Lint on the final bytes: `ruff format --check src tests` → `1397 files already formatted`; `ruff check src tests` → `All checks passed!`; `flake8 src tests` → no output; `mypy` → `Success: no issues found in 437 source files`.

### Mutants (scratch copy of `src`, forward-slash `pythonpath`, focused files, 8 run)

| Mutant | Result |
|---|---|
| M1 drop the claimed-pass read (`or delivered is not None`) | killed (adapter test) |
| M2 child objects unchecked | killed |
| M3 passes in reverse order | killed (order test) |
| M4 caller bundle not refused | killed (2 tests) |
| M5 `must_deliver` ignored | killed |
| M6 `multipass` type unchecked | killed |
| M7 verifier-only bundle refused (condition inverted) | killed |
| M8 `licence` list type unchecked in `_collect` | survived: equivalent mutant, `merge_licence` checks the group type itself (defence in depth) |

### Configuration audit delta

No deployment, model, path, device, worker or budget value was added. Literals: `_MAX_SUMMARY_DEPTH = 4` (safety-bound, unchanged), `_EDITED_KINDS` (protocol-bound: the deliverable roles that carry an edited image), the `REFERENCE_BUNDLE` / `editor_projection` check (safety-bound: never claim "no duty" for terms nobody could read). The retained residual list of the build stands, plus: the caller-bundle record branch is unreachable (reason above).

Retest 1 P3 (same class as G-F1): `_collect` now raises `LicenceProvenanceError` for a present non-mapping `auto_references` (also inside a pass); an absent key still means none. Sibling keys `multipass` and `licence` already raised; 6 cases added to `test_any_malformed_stored_licence_data_is_the_modules_own_error`; no producer writes `auto_references: null` (`candidate_coordinator.py:4461`). Checks: `test_r3_prov_238.py` + `_api.py` 106 passed, flake8 clean, ruff format clean.

### Residuals and `not_run`

- Caller `reference_bundle`: flag only (over-flags when the editor projection is non-empty but nothing was sent).
- "Sent" is the allocation outcome, not proof of provider receipt; doubles only, no live editor call (`not_run`: live GPU/provider runs).
- Scratch `.tmp/r3-prov-238/` is deleted at handoff.

## Retest 1

Reviewer 1 of 2, delta only (`git show 2c83eb4e`, 14 files), single pass (decision 112 point 4). **Verdict: PASS.** No new P0-P2 in the changed lines; two P3 notes.

| Finding | Result | Evidence |
|---|---|---|
| R1-F1 claimed pass, no stored deliverable | Fixed | `generation_correction.py` reads the licence when `delivered is not None` and passes `must_deliver`; `delivered_licence` raises when the deliverable is absent or `source`. `test_a_correction_without_a_stored_deliverable_offers_nothing` now asserts `licence_unreadable is True`; author mutants M1/M5 killed |
| G-F1 malformed stored data | Fixed, one P3 left | `merge_licence` checks group and item types and catches `TypeError`; `_collect` checks pass and list types; `delivered_licence` catches `TypeError`/`KeyError`. Three properties pass under `--hypothesis-profile=explore`; the receipt test returns 200 with `licence_unreadable: true` for 4 corrupt reports. P3-a below |
| R1-F2 caller `reference_bundle` | Fixed by flag (PM ruling) | `_refuse_caller_bundle` raises when the stored bundle's `editor_projection` is non-empty. `cloud_editor_projection` is validated as a subset of `editor_projection` (`reference_bundles.py:126-131`), and `reference_pipeline.py:162` reads only those two for the editor, so every editor-bound bundle reference trips the flag; the verifier projections never reach the editor (verification, not use). Generate-then-edit submits no `REFERENCE_BUNDLE` (`generation_correction.py:254`), so the automatic route is not over-flagged. The over-flag (offered, not sent) says "terms unreadable", never "none", so it errs safe. Mutant (mine) `editor_projection` -> `cloud_editor_projection`: killed |
| R1-F3 = G-F3 order | Fixed | `_collect` visits children first, own record last; `test_a_chain_lists_the_passes_in_the_order_they_ran` checks both directions |
| R1-F4 = G-F2 | Fixed (docs now match) | Call site passes every reference. Mutant (mine) restoring the `is_user_reference` filter: survived. Equivalent for every reachable input (a user record has `license_id None` and no duties, so the classifier adds nothing), so no test can fail without the fix; the docs are the change. P3-b |
| R1-F5 `edit_rounds` key | Fixed | Key removed; `test_an_edit_rounds_key_is_not_a_source_of_entries`. Only `edit_rounds.py:306` writes `edit_rounds`, and it returns before any round when `auto_references` or `first.auto_references` is set (`:161`); multipass returns on `ROUND_SCOPE_UNSUPPORTED` the same way |
| Side changes | None weakens a guard | `SKIPPED_ROOTS` entry covers a stored data model (it carries rights ids and projections, no profile keys; limits come from the scanned `ReferenceBundleSettings`); `test_config_key_effect` passes. The `loads_bounded` read has `max_depth=MAX_STORED_JSON_DEPTH` and a BOUNDED inventory row whose call text matches; `test_json_depth` passes. The shortened message is not matched by any test or src text (grep) |
| M8 (`licence` list type unchecked in `_collect`) | Equivalent, confirmed | A non-list from JSON reaches `merge_licence`, which refuses any group that is not a list or tuple with the same `LicenceProvenanceError`; JSON cannot produce a tuple, so only the message differs |

Notes (P3, nonblocking):
- **P3-a** `licence_provenance.py` `_collect`: a non-mapping `auto_references` (`"credit"`, `5`, a list holding a valid entry, `true`) is skipped, so `licence_from_summary` returns `[]` instead of raising (reproduced on a scratch copy, 4 of 4). The claim "raises on every read path" does not hold for this one shape, and the property accepts `[]` as a valid list. Unreachable today: the writer always dumps a mapping and the report is hash-verified. Minimal fix: raise when `auto_references` is present and not a mapping, and add the case to the parametrized test.
- **P3-b** R1-F4 has no failing-without-fix test (equivalent behaviour, above).

Run (through `test_slot.py -n 2`, `PYTHONPATH` unset): `test_r3_prov_238.py`, `test_r3_prov_238_api.py`, `test_generation_correction_adapter.py`, `test_json_depth.py`, `test_config_key_effect.py`: 340 passed; `test_r3_prov_238.py --hypothesis-profile=explore -k property`: 3 passed. Mutants (2 of mine, scratch copy): bundle projection swap killed; user-filter restore survived (equivalent). `not_run`: ruff, mypy, the full suite (unchanged bytes, author ran them); a live editor call.
