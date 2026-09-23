# Pixel-Exact Preservation Strategies and Real-Raster Qualification

## Task brief

- **Task name:** PX-01 explicit `native_only` and `deterministic_composite` strategies
- **Responsible role:** Developer/AI Engineer with independent visual QA
- **Task difficulty and assigned model:** Hard; GPT-6 Sol (`gpt-6-sol`) after R1 baseline closure
- **Reasoning effort and reason:** Planned `high` because exact-pixel contracts, mask geometry, provenance and leakage are safety-critical; PM confirms or revises at dispatch.
- **Objective:** Make the user-selected `pixel_exact` policy operational without hiding generative leakage or overstating native backend preservation.
- **Current status:** `PLANNING`, queued behind R1 `TESTING` closure. The existing runtime returns unsupported/review for unqualified strict edits.
- **What was already done:** The combined plan defines two explicit strategies, canonical EXIF-corrected RGBA8 source, lossless PNG final output, zero outside-mask decoded-pixel mismatch, raw/final provenance and real-raster visual review. Synchronized agent rules now state the narrow, visible deterministic-composite exception.
- **Scope and affected files:** After R1 delivery, inspect `editor_contracts.py`, support/mask assembly, editor response/candidate handling, technical verification, correction gate/coordinator, configuration/profiles, API artifacts and tests. Keep raw backend output immutable and separate. Do not alter unrelated Qwen package code in this task.
- **Expected output:** Strategy-aware request/capability/provenance contracts; source/mask/raw/final hash evidence; strict decoded-pixel comparator; explicit unsupported paths; CPU adversarial and real-image qualification matrix; visual review of seams and naturalness.
- **Acceptance criteria:** No implicit strategy fallback. `native_only` passes only for exact model/runtime/topology evidence. `deterministic_composite` changes pixels solely inside a reviewed binary support mask, preserves zero decoded-pixel mismatch outside it, and never claims the backend itself did so. Reject wrong canvas, crop/resize, missing/mismatched hashes, alpha/EXIF ambiguity and a full/global mask with no protected outside area; empty mask is a verified no-op. Real-raster cases plus independent naturalness review and cleanup are required before advertising a passing capability.
- **Constraints and security cautions:** Source pixels cannot be reinserted as hidden repair; only the explicit user-selected composite may reuse them with visible provenance. No reference-asset paste, silent edit-permission expansion or cloud fallback. Use project-local `.venv` and artifacts; never inspect real credential contents.
- **What must not be repeated:** Do not reinterpret C06 Gemini canvas failure as pass, infer `pixel_exact` from mask support or HTTP 200, or claim a CPU synthetic comparator test is real image-editor evidence.

### Configuration impact

This task will change runtime behavior and requires a precise pre-edit amendment after R1 closure. Inventory `pixel_exact` strategy selection and per-route qualification binding; canonical output/media and EXIF/alpha handling; binary support-mask source/threshold/morphology and validation; canvas and image limits; preservation comparator behavior; retained raw/final artifact paths and sizes; candidate timeout/resource/cancellation limits; backend capability identity and strategy-specific evidence. Use `src/image_correction/config.py` plus explicit `configs/` profiles as the source of truth for user-controlled choices, and classify fixed wire/safety invariants explicitly. Every changed operational value needs a non-default override or failure test and a completed audit row. `None` is not valid for the future runtime edits.

## Completion report

- **Work completed:** Pending R1 closure and assignment.
- **Result and evidence:** Pending.
- **Important changes and reasons:** Pending.
- **Problems, risks and remaining work:** Native strict capability may remain unsupported if no backend passes real-raster qualification.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Complete one row per changed operational value before handoff | Pending | Pending | Pending | Pending | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:** `pixel_exact` strategy work is approved and queued; runtime support is not yet certified.
- **What was already done:** The two-strategy behavior and transparent-composite exception are documented; R1 remains the prerequisite.
- **What the next agent must do:** Wait for PM acceptance of R1, complete the precise Configuration impact amendment, implement isolated strategy work and run the full real-raster gate.
- **What must not be repeated:** Do not silently composite, hide raw outputs, conflate semantic preservation with exact pixels or weaken the zero-mismatch gate.
