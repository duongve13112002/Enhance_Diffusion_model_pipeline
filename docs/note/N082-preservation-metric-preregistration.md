# N082 Exterior-preservation metric: pre-registration (DRAFT)

Status: **draft, pending user approval.** Nothing in code treats this note as approved. Owner: `sonnet-presreport` (R3-PRES-REPORT, attempts 1 and 2). Created 2026-10-11. Requirements: R-059, R-060. Decisions: 169b, 184. Builds on [N066](N066-automatic-preservation-metrics.md) (candidate rank 1).

## Question

Can a CPU metric on the raw editor candidate separate edits that changed the unedited exterior perceptibly (bad) from edits that kept it (good), well enough to gate a route, while tolerating the changes the user accepts (sub-pixel shift, mild recompression, global colour gain/offset)?

## Hypotheses (to be tested on user labels, not assumed)

- H1: after masked registration and a robust colour fit, the share of exterior tiles with Lab ΔE76 above a threshold or an L* gradient residual above a threshold separates user-labelled bad from good rows.
- H2: the one-sided 95% Clopper-Pearson upper bound of the miss rate on bad evaluation rows (a bad row the metric would pass) is at most 0.05 for some pre-fixed decision band.
- H3: the false-review rate on good rows is low enough for the route to stay usable. Reported, not a gate condition.

If H2 fails for a route, that route stays in `report`; the gate is never relaxed to pass (R-060).

## Metric `aligned_tiled_residual_v1` (implementation version 2)

Exterior = pixels outside the approved support mask, eroded by one halo pixel plus `exterior_margin_px`. Steps: masked NCC registration with a sub-pixel peak and a trimmed second pass; edge-clamped bilinear translate; trimmed per-channel gain/offset fit; bounded local tile shift search; per-tile Lab ΔE76 and L* gradient-magnitude residual; flagged-tile ratio mapped to pass, review or reject by a two-point decision band.

Coverage (version 2): a tile straddling the mask boundary or the aligned-image border is scored on its usable exterior pixels when they reach `min_tile_exterior_fraction` of the tile; the result is unverifiable when the scored pixels are below `min_measured_exterior_fraction` of all pixels outside the support mask (margin, halo and unscored tiles count as unmeasured). Only a declared global edit is `not_applicable` and it never contributes a pass. An empty exterior (full-canvas mask, or a margin that swallows it), low coverage or any measurement fault is `unverifiable` and never passes. Rows the metric cannot measure are excluded from the label sheet and from calibration evidence, and are listed in the key. Report mode is `diagnostic_uncalibrated` and never changes an outcome.

## Pre-fixed before any label is seen

| Item | Value |
|---|---|
| Tile size, margin, registration and colour-fit bounds | Per-route config values; the first calibration run uses the values in `docs/examples/preservation-metric.example.yaml`, which are starting values, not fitted ones |
| ΔE and structure thresholds, decision band | Fitted on the `fit` split only, then frozen in config and in the manifest `parameters_sha256` |
| Evaluation split | Chosen by a seeded hash of the source digest; a source never appears in both splits |
| Miss definition | A bad evaluation row whose decision is `pass` |
| Acceptance bound | Upper bound ≤ 0.05 at confidence 0.95 (profile values) |
| Minimum bad evaluation rows | With zero misses, 59 rows give 0.0500 and 30 rows give 0.0950, so about 30 rows per route cannot reach 0.05 unless the user lowers the confidence or raises the bound. This is a user decision (see below) |

## Label protocol

Rows are real editor outputs only; synthetic perturbations are unit-test sensitivity checks, never calibration rows. The kit (`scripts/preservation_label_round.py sheet`) writes a blind sheet (paths, hashes, empty `label`) and a separate key; the user labels each row `bad` (a perceptible change outside the intended edit) or `good`. Unlabelled rows are refused. The metric decision is not shown while labelling. The key binds the metric id and version, the parameters digest, the pre-registration digest, the sheet digest and each row's source, candidate and mask hashes; the manifest is refused if any of them, or any non-label cell, differs. Thresholds are fitted only after labelling, on `fit` rows; the manifest is built from the filled sheet.

## Stopping rule

Stop a route's round when the planned number of rows is labelled. Do not add rows after seeing the evaluation result for the same route without a new pre-registration. A failed bound is reported as such.

## Open questions for the user

1. Decision 184 says about 30 bad rows per route; 30 zero-miss rows only reach an upper bound of 9.5%. Accept 59 bad evaluation rows, a 0.10 bound, or confidence 0.90?
2. Is the "bad" definition above (perceptible change outside the intended edit) the label you want?
3. Resolved by the PM: numpy is in `requirements.txt`; `requirements.lock` still needs a refresh.

## Evidence status

Metric validated on synthetic rasters only (unit tests). No real editor output was read, labelled or scored; the label round is `not_run`.
