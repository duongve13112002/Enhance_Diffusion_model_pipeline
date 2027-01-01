> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-OBJECT-FIT: object-fit margin profile option, default OFF (decisions 473, 474)

Requirements: R-022, R-051, R-193/R-194, R-261, R-265. Implementer: Sonnet 5.5. Worktree `r3-object-fit`, branch `r3-object-fit-20261023` (base `f5a1eaf2`). Work stays uncommitted. No GPU, network or paid call.

## Step 0 (decision 336)

### Research answers (code inspection, read raw)

1. **Where the replacement support is built.** The FLUX adapter takes the mask as given: `flux2_editor.py:372-380` decodes `request` inputs, `:427-465` passes `mask_image` unchanged. The support comes from the provider-neutral `support_assembly.py`: `_resolve_regions` (`:982`) makes one mask per region (EXISTING = SAM silhouette via `build_edit_support`, `:1164`; HOST_SUBREGION/PLACEMENT = pixel box, `masking.py:371`), `_edit_request` (`:1958-1966`) unions them and clips to the user mask (`_clip_to_user_mask`, `:2017`), and `_assemble_support` (`:667-697`) builds the same union as `diagnostic_support_mask_png`. A REPLACE edit (`EditOperationKind.REPLACE`, `audit_plan.py:191`) has no box of its own: its support is the old object's silhouette. The R1-R5 box was a driver input, not a production geometry. The option belongs in `support_assembly.py` (new step after `_out_of_region_scope`, `:623-634`, before `_edit_request`, `:654`), never in the adapter.
2. **Protected regions and envelope.** Protected masks: `request.evidence.protected_masks`, merged by `_protected_mask` (`:2223`), used for the conflict check (`:1008`, `:1320-1326`). The approved envelope exists only for plural `approve_envelope` selections (`:1194-1213`); a singular REPLACE region has no envelope, so its only approved extent is the silhouette. The other bounds in force are the frame and the user mask (`user_mask`, AND-clip). So `envelope ∩ frame − protected` does not exist for a singular REPLACE; see question 1.
3. **Record carrying final support geometry.** `CorrectionPipelineInput.diagnostic_support_mask_png` (`correction_pipeline.py:234`), `edit_request.native_mask.image` (sha256 in the summary `binding()`, `:2737-2759`), and `support_envelopes: EnvelopeSupportEvidence` (`support_preview.py:188`, plural envelopes only). Nothing records a requested vs applied box or a clip reason, so a new frozen evidence model (requested box, applied box, area, clip flags/reason per side, mask sha256) is needed on `CorrectionPipelineInput` and in the `:2750` summary, omitted from dumps when empty so OFF keeps today's canonical bytes.
4. **Requalification.** Yes. `support_assembly.py`, `config.py`, `correction_pipeline.py` are in the source-digest lists of `qwen21_qualification.py` (`:296`, `:347`, `:540`), `images_edit_served_evidence.py` (`:231-234`, `:448`), `flux2_private_http.py` (`:168`, `:228`, `:426`), `gemini_reference_smoke.py:481`; also `MANIFEST.json`, `tests/support/config_effect_allowlist.py:803`, `tests/fixtures/r3_depth_inventory.json`. Any digest-bound served evidence goes stale; the PM decides when to requalify. Existing precedent for dilation (`mask_dilation_px`) is `native_only`-forbidden (`config.py:7655`) and placement-forbidden (`support_assembly.py:905`); the new option is a separate mechanism and keeps `placement_support_dilation_forbidden` for ADD/placement.

### Unknowns and failure modes

- A silhouette has no "box" to scale; scaling a rectangle changes the mask shape for OFF-identical callers if not isolated (guard: OFF returns the same `region_masks` object).
- A region shared by a REPLACE and a non-REPLACE edit would widen the other edit's permission.
- Expansion can touch protected masks, other regions' supports, the user mask edge; relation envelopes and plural envelopes are digest-bound and must not be transformed (`envelope_transform_unqualified`, `:799-804`).
- 12 tracked profiles carry `support_preview:` and need the new block; ignored `.local` profiles will be refused until updated (by design).

### Questions (ranked, with proposed answers)

1. **What bounds the ring, given a singular REPLACE has no approved envelope?** Proposed: enabling the block is the admin's labelled permission for the ring (recorded as extra editable support); the ring is clipped to frame ∩ user mask (if any) − protected masks − every other region's support, and refused outright (`object_fit_scope_unsupported`) for plural/envelope, relation, count, placement and global regions. Needs your confirmation because it is a deliberate, opt-in widening of the reviewed silhouette.
2. **Geometry.** Proposed: applied support = original silhouette ∪ (silhouette bbox scaled by `factor` about its centre, as a filled rectangle) clipped as in 1; optional `keep_aspect` (per-side clip is re-balanced to keep the box aspect) and `per_side_cap_px`. A rectangle matches the R4/R5 evidence; a dilated silhouette was not measured. OK?
3. **Block shape.** Proposed: `correction.object_fit: {enabled: bool, factor: float|null, per_side_cap_px: int|null, keep_aspect: bool|null}`, required in every tracked profile (`enabled: false`, rest null), `factor` finite and > 1.0 when enabled, null when disabled; no source ceiling. Name `object_fit` OK?
4. **Which edits qualify.** Proposed: a region whose every edit is `REPLACE` and whose kind is EXISTING or HOST_SUBREGION; anything else is untouched.
5. **Requalification.** Proposed: report it only; no digest refresh in this task.

### Configuration impact

New `ObjectFitSettings` on the correction config (`config.py` next to `support_preview`, `:8563`), loaded from the profile; plumbed to `SupportAssemblyRequest` like `support_preview_settings`. Values: enabled, factor, per_side_cap_px, keep_aspect (all deployment choices, profile values, no source default or ceiling). Retained literals: none expected beyond geometry limits (frame bounds = `safety-bound`).

### Plan and finish line

1. Settings model + validators, add the block to the 12 tracked profiles (OFF), docs line in `configs/README.md`.
2. Pure geometry function (module `object_fit.py`, no I/O): scale bbox, clip per side, return applied mask + evidence record.
3. Wire into `_assemble_support` for `region_masks` before `_edit_request` and the diagnostic union; evidence on `CorrectionPipelineInput` and the summary (omitted when empty).
4. Tests: config override + refusal (missing block, factor <= 1, NaN/inf, null factor when enabled), geometry (frame, user mask, protected, other region, aspect), OFF identity (mask bytes, `EditRequest` native mask sha, summary document), record fields; 3-5 mutants; ruff and mypy once.
5. Docs once at acceptance (`implementation-notes.md`, `docs/`, AGENTS.md/CLAUDE.md only if a rule changes).

Finish line: focused tests pass through the slot limiter, OFF-identity test green, mutants run, audit rows complete, scratch cleaned.

## Steps

PM go received: Q1-Q5 accepted as proposed (notes: closed refusal codes, margin recorded as editable region, requalification reported only, branch merges after run 439 so keep self-contained).

1. Config: `ObjectFitSettings` (`config.py`, before `validate_knowledge_client_url`), required `CorrectionSettings.object_fit`, block `enabled:false` + nulls added to the 12 tracked profiles; the nine pinned config digests in `test_auto_reference_off_golden.py` re-pinned (each changed by the block alone).
2. Geometry: new `src/image_correction/object_fit.py` (pure `fit_object`, `ObjectFitEvidence`, closed reason names). Wiring: `support_assembly._apply_object_fit` (after the out-of-region scope, before `_edit_request`), `SupportAssemblyRequest.object_fit_settings` (set at the four `correction_review_operator` sites; popped from the stored authorization when off), `CorrectionPipelineInput.object_fit` / `CorrectionPipelineResult.object_fit` (omitted when empty), identity document key (only when fitted), coordinator summary key (only when fitted).
3. Tests written: `tests/unit/test_object_fit.py` (geometry, Hypothesis property, assembly wiring, OFF identity, refusals). Still to do: `test_object_fit_config.py` (override, refusal, digest-strip proof, profiles), authorization wire test, FLUX fake-pipeline call test, mutants, ruff/mypy, docs (note + index, configs README, implementation-notes), cleanup of `.tmp/r3-object-fit`.

Decisions taken in the build (all reversible, PM to review): a HOST_SUBREGION target's margin is also clipped to its parent host mask (reason `host_region`); only regions in `_effective_region_ids` that a REPLACE edit targets are fitted (a host parent is not a target); `other regions` = every resolved region except the targets and their hosts; only `MaskTransport.NATIVE_MASK` routes accept the option (`object_fit_mask_unsupported` otherwise); `mask_dilation_px != 0` refuses (`object_fit_dilation_forbidden`); a REPLACE region also edited by another operation refuses (`object_fit_mixed_operations`); a fully clipped margin is not an error (silhouette kept, reasons recorded). Authorization stored bytes unchanged when off; when on, the stored authorization carries the settings. Config digests of every profile change (block is required, not omitted from dumps); reported as requalification impact.

Fix found by the focused run: a disabled block is dropped from the stored authorization, so the reloaded request differed from the stored one (`CorrectionJobConflictError` in `test_operator_review_registers_only_current_exact_evidence`); `SupportAssemblyRequest.__post_init__` now normalizes a disabled block to `None`. The exact-field inventory in `test_reviewed_authorization_bindings.py` lists `object_fit_settings` with its reason.

## Research evidence

| Question | Source | Class | Result |
| --- | --- | --- | --- |
| Where is the replacement support built, and does an adapter see a box? | `support_assembly.py` (`_resolve_regions`, `_edit_request`, `_assemble_support`), `flux2_editor.py:372-465` | code inspection | Provider-neutral; the adapter reads only `EditRequest`. Test: `test_object_fit_changes_only_the_mask_the_pipeline_receives` |
| Protected masks, envelope, record fields | `_protected_mask`, `support_preview.py`, `correction_pipeline.py` | code inspection | No envelope for a singular REPLACE; new evidence model added, omitted when empty |
| Requalification | digest lists in four evidence modules, `MANIFEST.json` | code inspection | Reported in `docs/note/R3-object-fit.md` section 5 |
| Pillow `ImageChops.darker/subtract/lighter`, `paste` on mode `L` | Pillow 12.3.0 in `.venv`, exercised by the geometry tests | experiment | Saturating per-pixel min/subtract/max as used |

## Configuration audit

| Item | Config key / test | Override test | Refusal test | Class |
| --- | --- | --- | --- | --- |
| enable the margin | `correction.object_fit.enabled`, `false` in 12 profiles | `test_dev_profile_accepts_other_valid_values_and_each_changes_the_profile`, `test_replacing_with_the_option_on_widens_the_native_mask_and_the_diagnostic_support` | missing block, non-bool, `None` (`test_an_invalid_block_is_refused`, `test_a_profile_without_the_block_is_refused`) | configurable |
| scale factor | `object_fit.factor` | 1.3, 1.01, 7.5 | `None`, 1.0, 0.9, -2, NaN, inf, `"1.3"`, `True`; set while off | configurable, no source ceiling (`test_the_block_has_no_source_ceiling_and_no_source_default`) |
| per-side cap | `object_fit.per_side_cap_px` | 1, 10, 100000; cap geometry test | 0, -3, 2.5, `True`; set while off | configurable |
| keep aspect | `object_fit.keep_aspect` | true and false geometry tests | `None` when enabled, `1`; set while off | configurable |
| effect reaches production | operator passes the block at all four `SupportAssemblyRequest` sites | AST test `test_every_production_support_request_carries_the_profile_block` | n/a | configurable |
| model, endpoint, device, dtype, workers, retries, deadlines, paths, lifecycle | none: pure CPU geometry, no I/O, no model, no process | n/a | n/a | not applicable (stated) |
| refusal names `object_fit_*` (4), clip reasons (6) | `object_fit.py` constants | refusal parametrization in `test_object_fit.py` | same | protocol-bound |
| frame bounds in the clip | image size | frame geometry test | n/a | safety-bound |
| `ceil` outward rounding, `ObjectFitEvidence.factor gt=1.0` | `object_fit.py` | `test_a_centred_margin_scales_the_bounding_box_by_the_factor` (mutant M4) | factor <= 1 refused | protocol-bound (mirrors the profile validator) |
| `max_length=512` on the evidence tuples | `correction_pipeline.py` | n/a | n/a | protocol-bound (parser bound beside the sibling tuples) |
| test fixtures (sizes, factors) | tests | n/a | n/a | test-only |

No literal is classified `defect`.

## Checks and mutants

- Focused tests (slot limiter, `-n 2`): 679 passed, 1 skipped (pinned FLUX tokenizer files absent locally) over the config gates, golden digests, new tests, `test_flux2_editor.py`, authorization bindings and review operator; the earlier 12-file wiring run had 704 passed and the 2 failures above, now fixed.
- Ruff check on the 12 changed Python files: `All checks passed!`; `ruff format --check`: `12 files already formatted`; mypy on the 7 changed source files: `Success: no issues found in 7 source files`.
- Mutants (scratch copy, focused tests only, 8 run, all killed): M1 protected masks not subtracted (2 failed), M2 host clip dropped (1), M3 dilation refusal skipped (1), M4 `ceil` to `floor` (2), M5 `keep_aspect` ignored (1), M6 other regions not subtracted (1), M7 mixed-operation refusal dropped (2), M8 off still fits (1).
- `not_run`: broad suite (worktree rule; Ubuntu CI is canonical), Windows/Ubuntu CI dispatch, any GPU or live FLUX run, quality effect of the margin, `MANIFEST.json` and `tests/fixtures/r3_depth_inventory.json` regeneration (PM at integration).

## Handoff

- **Current status:** implemented and self-reviewed, uncommitted in the worktree; docs written once (`docs/note/R3-object-fit.md` + index, `configs/README.md`, `implementation-notes.md`).
- **What was already done:** config block in 12 profiles, `object_fit.py`, wiring, evidence, authorization handling, tests, mutants, requalification impact reported.
- **What the next agent must do:** PM review and commit; regenerate `MANIFEST.json` and the depth inventory; merge only after run 439; requalify served evidence; decide on the pending decisions listed above.
- **What must not be repeated:** the mutant set, the digest re-pin, the focused runs on unchanged bytes.

## Review (single reviewer, Sonnet 5.5, read-only, commit `d560b2fc`, range `f5a1eaf2..d560b2fc`)

**Verdict: NOT READY** (one P2; the P3s are non-blocking). OFF identity is clean; the P2 is a permission-class defect when the option is ON.

### Findings

| # | Sev | Where | Finding |
| --- | --- | --- | --- |
| F1 | P2 | `support_assembly.py:2104-2111` (`hosts`/`others` in `_apply_object_fit`) | The "other regions" exclusion set is global, not per target: it drops every target and every host from `others`. A replaced region's margin can therefore cover another replaced region's silhouette, and a target's margin can cover the host region of another target. This contradicts the contract (task Q1, `docs/note/R3-object-fit.md` section 1: "support of every other region") and `object_fit.py` docstring. |
| F2 | P3 | `object_fit.py:84-85` | `math.ceil((factor-1)*size/2)` raises `OverflowError` for `factor` >= ~1e307 (config accepts any finite float > 1; no ceiling by decision 315). The job crashes inside assembly instead of a closed `object_fit_*` refusal. |
| F3 | P3 | tests | Test gaps: the `relation_masks` guard in the scope refusal survives deletion (mutant M1 below); count, relation and non-EXISTING/HOST kinds have no assembly-level refusal test; no multi-target test; the Hypothesis property never sets `host_png` and has one target. |
| F4 | P3 (observation, expected per brief) | `config.py:12598` (`runtime_settings_identity_payload`) | The required block is dumped even when disabled, so every runtime/profile config digest moves for OFF too. Every stored authorization, review bundle and job bound to the old `config_sha256` is refused after the merge (`reviewed_authorizations.py:598, 1735`), and nine golden digests were re-pinned. The `references.multipass` precedent in the same function pops a disabled block from the identity payload, which would keep OFF digests byte-identical. Option, not a defect. |

**F1 probe** (`.tmp/r3-object-fit-review/test_probe_multi.py`, deleted; reproduced): 8x8 frame, two REPLACE edits on EXISTING regions A=(1,1,3,3), B=(4,4,6,6), `factor=3.0`, `_apply_object_fit(...)`. Observed: A's fitted mask overlaps B's silhouette on bbox (4,4,5,5), A's `clip_reasons == ('frame',)` (no `other_region`). Expected: A's margin excludes B's pixels, `other_region` recorded. Impact: a reference pass (`reference_pass`, `_edit_request` filters the plan to the pass edits) for edit A sends an editor mask that covers pixels of region B, which belongs to a different edit; within a single combined request the union is unchanged, which is why no existing test sees it. The host sub-case (target C's margin entering the host mask of target B's HOST_SUBREGION) follows from the same line (`other_id not in hosts`), `reasoned`, not run. Evidence for non-pass targets is also recorded for regions the pass never edits (minor).
Minimal fix: build `others` per target inside the loop: every resolved region except this target and this target's own `parent_region_id`; add the multi-target and host-of-other-target tests, and make the property test draw `host_png` and a second target.
Bug class: exclusion set computed once for all targets instead of per target. Siblings probed: dropped targets (stay in `others`, correct), relation masks (refused earlier), envelope/plural (cannot coexist with REPLACE: `LAYOUT_CHANGING_OPERATIONS` excludes it, `support_assembly.py:1203`), protected and user mask (clipped per ring, correct).

**F2 probe** (`test_probe_cfg.py`, deleted): `factor=1e30` fine, `1e308` and `1.797e308` with `keep_aspect` true and false: `OverflowError: cannot convert float infinity to integer`. Minimal fix: bound the growth by the frame (`min(ceil(...), max(width, height))` computed in float before `ceil`) or return a closed refusal. Bug class: unbounded config number reaching an int conversion.

### Coverage

| Dimension | Result |
| --- | --- |
| OFF identity | Clean. `object_fit_settings` normalized to `None` in `SupportAssemblyRequest.__post_init__`, popped from the stored authorization (`reviewed_authorizations.py:2738`), identity document key and summary key only when non-empty, `exclude_if` on both pipeline models, `_apply_object_fit` returns the same mapping. Authorization decode path takes the default `None` (`_SupportWire` field default), so a pre-change stored authorization reloads; reload with ON round-trips (`test_a_stored_authorization_keeps_its_bytes...`). Only the config digest moves (F4). Resume, operator review and served evidence read the stored request or the hash-bound summary and ignore a missing key (`candidate_coordinator.py:1515` checks `relation_envelopes` only). |
| Permission ON | Frame, user mask, host (HOST_SUBREGION), protected, other non-target regions: clipped, property-tested (2000 examples, `--hypothesis-profile=explore`: 72 passed over both new test files). Plural/ALL/COUNT/relation/placement/global/non-REPLACE: refused or untouched by closed code; ADD keeps `placement_not_permitted`. Gap: F1. The ring is part of `native_mask` and `diagnostic_support_mask_png`, so leakage/preservation checks treat it as editable region and still see outside pixels; the silhouette is never reduced. |
| Config | Required block in all 12 tracked profiles (grep: 12 of 12), missing/`None`/non-bool/factor <= 1/NaN/inf/null-when-enabled/set-when-off refused, no source ceiling or default (`test_object_fit_config.py`); `per_side_cap_px`, `keep_aspect` tested. F2 is the only config-to-geometry hole. |
| Geometry | `paste` box is half-open, requested 16-pixel case matches; frame sides use `box.x0` and `width - box.x1` (correct); `ceil` never yields 0 for factor > 1; `keep_aspect` with a frame-touching object gives no growth by design (documented); a fully clipped margin keeps the silhouette and records reasons. F2. |
| Hypothesis | Present (`test_property_the_margin_never_leaves_what_was_already_free`), passes under `explore`; see F3 for its scope. |
| Lifecycle, secrets, docs, audit | Pure CPU function; no process, model, path or secret. Docs and audit rows consistent with the code except the "every other region" claim (F1). |

### Checks and mutants

- One focused run, `--hypothesis-profile=explore`, slot limiter, `test_object_fit.py` + `test_object_fit_config.py`: 72 passed. Probes: two throwaway files (F1, F2/geometry), reproduced as above.
- Mutants (scratch copy `.tmp/r3-object-fit-review/mut`, import origin asserted): M1 delete the `relation_masks` / COUNT clause in the scope refusal, `test_object_fit.py`: **survived** (23 passed). The COUNT clause is redundant with `PLURAL_SELECTIONS`, so the real survivor is `relation_masks`. Mutants 2 and 3 (host clip, user-mask clip) `not_run`: the worker's M2 and the host/user tests already cover them.
- `not_run`: broad suite, Windows/Ubuntu CI, ruff/mypy (author ran them), GPU or quality effect.

## Fix round 1 (decisions 473, 474; implementer Sonnet 5.5, uncommitted on `d560b2fc`)

Supersedes the earlier statements that every config digest moved and was re-pinned (F4). `implementation-notes.md` and `configs/README.md` still carry that wording; the PM updates them at integration (brief limited docs to the note and this file).

| # | Fix | Tests |
| --- | --- | --- |
| F1 | `support_assembly._apply_object_fit` builds `others` inside the target loop: every resolved region except this target and its own `parent_region_id` (silhouettes of the originals, not other margins). | `test_object_fit_multi.py`: `test_a_margin_never_covers_another_replaced_object` (A=(1,1,3,3), B=(4,4,6,6), factor 3.0, both orders, `other_region` named), `test_a_margin_never_enters_the_host_of_another_target`, `test_property_no_target_margin_reaches_a_pixel_it_does_not_own` (two targets, host, user mask, protected) |
| F2 | `object_fit.fit_object` computes growth and the keep-aspect scale with `fractions.Fraction`: no float product, no config ceiling, no new refusal. The record holds the exact unclipped request. | `test_a_huge_finite_factor_clips_to_the_frame_instead_of_overflowing` (1e30, 1e307, max float; both aspect modes; cap; JSON dump) |
| F3 | Relation-scope refusal test; property in `test_object_fit.py` now draws `host_png`; new multi-target property above. | `test_a_relation_region_in_the_request_refuses_the_option_by_name` |
| F4 | `runtime_settings_identity_payload` pops a disabled `correction.object_fit`; golden pins in `test_auto_reference_off_golden.py` restored to the root values (file identical to `f5a1eaf2`). Block still required, missing block still refused. | `test_object_fit_config.py`: `test_the_disabled_block_leaves_each_pinned_config_digest_unchanged`, `test_the_enabled_block_changes_each_pinned_config_digest`, existing missing-block refusal |

**Sweep (bug class: exclusion set built once for all targets).** `object_fit.py` is pure and per call; its only caller is `_apply_object_fit`, the only place a set spans targets. Probed siblings: `protected` and `user_mask` are one value per request (correct, not per region); `relation_masks` guard is request-wide by design (refuses); no other caller of `fit_object`; the evidence list is built per target. Residual by design: two targets' margins may overlap each other on free pixels.

**Configuration audit deltas.** Retained literals in the change: none new. F2 adds no limit (exact arithmetic), so decision 315 holds (`configurable`, no ceiling). F4 changes digest projection only (`protocol-bound`, mirrors `references.multipass`). Override test: enabled block changes the digest; refusal test: missing block, `factor` <= 1/NaN/inf (unchanged).

**Checks.** Focused, slot limiter, `-n 2`: object-fit trio 91 passed; config/golden/support assembly/authorization/operator 254 passed; wider 13-file digest-touching set 853 passed, 1 skipped (pinned FLUX tokenizer files absent locally). Mutants (scratch copy, focused tests, all killed): M1 relation guard deleted, M2 global exclusion set restored, M3 own host not freed (first run survived; assertion on the sub-region's applied box added, then killed), M4 float growth, M5 disabled block kept in identity. Ruff check and format: clean after one line wrap; mypy on the 3 changed source files: `Success: no issues found in 3 source files`. `not_run`: broad suite, CI, GPU. Scratch `.tmp/r3-object-fit` removed.

## Delta re-review of fix round 1 (single reviewer, Sonnet 5.5, read-only, `d560b2fc..ff049177`)

**Verdict: READY.** No finding.

- F1 fixed: `others` is built per target (`support_assembly.py:2108-2117`). Mutants killed by `test_object_fit_multi.py`: MA (all hosts freed, the old host sub-case) failed the host test and the multi-target property; MB (own host not freed) failed the host test.
- F2 fixed: `fit_object` uses `Fraction` for growth and scale (`object_fit.py:84-101`); the huge-factor test passes. F3: multi-target and host properties and the relation-refusal test are present and pass.
- F4 fixed: `config.py:12608` pops a disabled block. OFF digest checked independently on `dev.yaml` (52a50006...) and `linux-h200.yaml` (7409ad32...): both equal the pins stored at `f5a1eaf2`; the golden test file is identical to that commit.
- Checks: one focused run, `--hypothesis-profile=explore`, slot limiter, `-n 2`: object-fit trio + golden digests, 102 passed. In the scratch mutant copy `test_a_stored_authorization_keeps_its_bytes...` also fails unmutated (project-path check under the nested copy); it passes in the real worktree, so it is not counted as a kill. Scratch removed.
- `not_run`: broad suite, CI, ruff/mypy (author ran them).
