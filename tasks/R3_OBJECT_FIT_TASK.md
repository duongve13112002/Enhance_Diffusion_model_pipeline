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
