# R3 refon: reference refill root cause and correction references (decision 942; R-261, R-260)

Status: CPU tests and the real config loader only. No GPU, no paid or network call; nothing here is live evidence.

## Root cause of the empty reserve (lr779 `gen-vn-01`, pool 4, reserve 0)

The refill (`generation_reference_verification._RefillState.refill`, decision 477) only draws what the knowledge service returned as a reserve entry. The service returned none for two reasons found in `knowledge_auto_bundles.resolve_keyword` and `knowledge_production`:

| Cause | Where | Effect |
| --- | --- | --- |
| A. The reserve view reads only the import-time raster row (`knowledge_blob_rasters`, `knowledge_production._auto_reserve_metadata`). A blob imported before that table existed has no row, so the candidate was dropped as `dropped_blob_metadata_unavailable`. | `knowledge_production.py` | Every reserve candidate of a legacy corpus was dropped; the client saw `refill_none_available`. |
| B. A dropped extra still held its slot, and the resolver stopped drawing candidates at `per_keyword_max_references`. | `knowledge_auto_bundles.py` `resolve_keyword` | The other approved assets of the pool were never tried. |

## Change

- `knowledge_production._auto_reserve_verifier`: a blob with a raster row is judged from the row alone (never opened, as before). A blob without a row is verified once by the request's own primary verifier (read, hash, decode; cached per digest). A blob that cannot be verified is dropped as `blob_metadata_unavailable` (fail closed, never a request failure); the request deadline still raises.
- `resolve_keyword`: a reserve-slot candidate that is dropped frees its slot and the next gate-accepted pool candidate takes it, bounded by `candidate_window` and the pool. A replacement of another identity clamps every extra exactly as an initial one does. Primary slots keep decision D7 (dropped, not replaced).
- Caps are unchanged and never raised: `reserve_per_keyword`, `max_refills_per_concept`, `max_calls_per_job`, `max_references_per_call`. The refill ends silently, with no refill row, when `max_calls_per_job` cannot admit the call (`config.refill_reserve_per_keyword` is 0 when `max_calls_per_job` is 1). In the lr779 laptop profile (`max_calls_per_job: 2`, `max_references_per_call: 2`) a first round of three or more references already uses both calls, so the refill is blocked by that cap.

## Correction references

- Laptop: `configs/overlays/demo-8gb-correction-references.yaml` (mode `auto`, knowledge client, correction principal `concepts:pool` scope) then `configs/overlays/c11-haiku-laptop-gen-references.example.yaml` (`negation_judgement.mode: second_reader`, required by the load beside a listed C11 authority, decisions 706, 712). Compose order: `r3-gen-8gb-correction.example.yaml`, `demo-8gb-generation-flow.yaml`, the C11 window overlay, then these two. Window 1 loads; windows 2 and 3 load only after their PM registration (pre-existing) and their overlays do not touch `correction`. The committed profiles keep references `off`.
- L40S: `vast-edit.yaml` (references `auto`) is composed before `vast-generate-edit.yaml` in `generate-edit-config` and `followups-config` (`configs/vast/flow-profiles.json`); no change needed.
- Editor wiring (item 3, existing): `auto_reference_execution.prepare_auto_reference_support` -> `auto_references.allocate_references` (`editor_entries(..., kept=catalogue_kept)`: only catalogue-verified entries when a catalogue audit exists; otherwise the non-reserve members of the frozen bundle) -> `evidence.reference_bindings` / `reference_images` -> support request -> `openai_images_editor` `input_images.extend(reference.image ...)` (FLUX.2 Klein reference input). No source change was needed.

## Accepted limit and open questions (PM decision pending user review)

- Fixed in refon2 (review P2-1): with a populated reserve (`reserve_per_keyword 1`) every job withheld the frozen bundle (`frozen_member_unverified`) because `generation_references.frozen_member_bindings` counted unused reserve entries, so the correction ran text-only. Reserve entries are no longer members (a used reserve member is in the kept set; the editor never takes an unkept one). Both callers share it (`generation_pipeline._frozen_withheld`, `generation_correction._frozen`). Pinned by `test_an_unused_reserve_member_does_not_withhold_the_frozen_bundle` (all-keep verdicts, unused reserve: bundle reused, only the kept references are editor entries).
- Accepted limit: a frozen service bundle is still withheld whole when a non-reserve member was dropped without a replacement (`FROZEN_MEMBER_UNVERIFIED`, `test_a_dropped_reference_never_reaches_the_correction`, `test_a_dropped_primary_without_a_refill_stays_withheld_beside_a_reserve`); a dropped primary that a refill replaced is withheld too, because the dropped primary is still a service member. Passing only the kept subset needs `FrozenBundleInput` and the `CorrectionHandoff` region of `generation_pipeline.py` (corfix scope, not edited).
- `second_reader` adds one reader call per correction job to the C11 window's `reader` role (limit 100 in window 1, total 300); no cap was raised. At more than about 50 jobs (generation already uses about one reader call per job) the ledger refuses fail-closed.
