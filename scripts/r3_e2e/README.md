# R3-E2E Blind Label Page & Un-Blinding Tooling

Production-grade evaluation tooling for the pre-registered R3-E2E benchmark across N=50 multi-class challenging prompts.

Implements the blind human evaluation workflow specified in:
- `input/E2E_LABEL_PAGE_SPEC.md`
- `input/QUALITY_ACCEPTANCE_PROTOCOL.md` (decision 185 / 186)
- `input/E2E_PROMPTS.json`
- `input/README_E2E_PROMPTS.md`

---

## 1. Architectural Overview & Workflow

```
┌─────────────────────────────────┐
│     manifest.json (50 cases)    │
│  - Raw Qwen-Image-2.1 outputs   │
│  - FLUX.2 / Composite outputs   │
│  - Reference images (41..50)    │
└────────────────┬────────────────┘
                 │
                 ▼
    generate_label_page.py
    (Deterministic seed shuffle, Pillow EXIF strip,
     anonymous asset copy, blinding key generation)
                 │
        ┌────────┴────────────────────────┐
        ▼                                 ▼
┌──────────────────┐            ┌───────────────────┐
│ index.html       │            │ blinding_key.json │
│ + assets/        │            │ (Hidden identity) │
└───────┬──────────┘            └─────────┬─────────┘
        │ (Offline evaluation)            │
        ▼                                 │
┌──────────────────┐                      │
│ r3_e2e_ratings   │                      │
│ .json / .csv     │                      │
└───────┬──────────┘                      │
        │                                 │
        └────────┬────────────────────────┘
                 ▼
      unblind_e2e_results.py
      (Verification gates 1-3, A/B un-blinding,
       exact Clopper-Pearson bounds computation)
                 │
        ┌────────┴────────────────────────┐
        ▼                                 ▼
┌───────────────────────┐       ┌────────────────────────┐
│ unblinded_labels.json │       │ unblinded_report.md    │
└───────────────────────┘       └────────────────────────┘
```

---

## 2. Generating the Evaluation Page

### CLI Command
```bash
python out/scripts/r3_e2e/generate_label_page.py \
  --manifest path/to/manifest.json \
  --seed 20261008 \
  --output-dir path/to/evaluation_page \
  --page-version 1.0.0 \
  --root-dir .
```

### CLI Arguments
- `--manifest`: Path to the input manifest JSON file.
- `--seed`: Integer seed for deterministic pseudo-random shuffling and A/B coin flips.
- `--output-dir`: Output directory to write `index.html`, `assets/`, and `blinding_key.json`.
- `--page-version`: Page version tag (defaults to `1.0.0`).
- `--root-dir`: Root directory boundary. All input and output paths are asserted to stay strictly inside this root.

### Blinding Guarantees & PM Decisions
1. **Asset Sanitization**: Generator copies all candidate images into sibling `assets/` as `{blind_id}_a.png` and `{blind_id}_b.png` re-encoded as PNG with Pillow, stripping all EXIF and text chunks. Original filenames, routes, and paths never appear in the HTML.
2. **Deterministic Order & Flipping**: Prompt order is shuffled via `random.Random(seed)`, and A/B identity is flipped per case with recorded seed.
3. **Reference Drawer**: Collapsible `<details open>` drawer rendered for reference prompts (`e2e-041..050`), open by default with license tag and attribution text.
4. **Offline Zero-CDN**: Single-page static HTML/CSS/JS works under `file://` offline on Windows and Linux without internet, server, or CDNs.

---

## 3. Human Rater Interface

### View Modes
- **Toggle View (Default)**: Single viewport displaying Candidate A or Candidate B with instant zero-layout-shift toggle (`Space` or `T`).
- **Side-by-Side View**: Dual-column viewport showing Candidate A and Candidate B simultaneously with synchronized zoom slider (`V`).

### Dual Candidate Scoring (PM Decision 1)
Raters independently evaluate:
1. **Requirement Fidelity** for Image A & B: `satisfied`, `partly`, `violated` (Keys `1`, `2`, `3`).
2. **Artefact Severity** for Image A & B: `none`, `minor`, `severe` (Keys `A`, `S`, `D`).
3. **Overall Usability** for Image A & B: `usable`, `unusable` (Keys `Y`, `N`).
4. **Exterior Preservation** (Pairwise B relative to A): `preserved`, `mild_drift`, `corrupted`, `not_applicable` (Keys `P`, `M`, `C`, `O`). Locked to `not_applicable` for global edit scopes.
5. **Notes**: Optional free-text notes.

### Keyboard Shortcuts
- `Space` / `T`: Toggle active image between Candidate A and Candidate B.
- `V`: Switch between Toggle View and Side-by-Side View.
- `[` / `]` or `J` / `K`: Navigate to Previous / Next case.
- `1` / `2` / `3`: Select Requirement Fidelity (`satisfied`, `partly`, `violated`).
- `A` / `S` / `D`: Select Artefact Severity (`none`, `minor`, `severe`).
- `Y` / `N`: Select Overall Usability (`usable`, `unusable`).
- `P` / `M` / `C` / `O`: Select Exterior Preservation.
- `Ctrl + S`: Export JSON dataset.

### Persistence
- All selections automatically persist to `localStorage` under key `r3_e2e_ratings_{page_version}_{seed}`.
- LocalStorage calls are wrapped in `try/catch`; if local storage is blocked by browser `file://` security policy, evaluation functions entirely in-memory without error.

---

## 4. Un-Blinding and Metrics Evaluation

### CLI Command
```bash
python out/scripts/r3_e2e/unblind_e2e_results.py \
  --ratings path/to/r3_e2e_ratings_user_timestamp.json \
  --blinding-key path/to/blinding_key.json \
  --prompts input/E2E_PROMPTS.json \
  --output-json path/to/unblinded_labels.json \
  --output-report path/to/unblinded_report.md \
  --root-dir .
```

### Verification Gates
- **Gate 1 (Seed Match)**: Aborts with `ValidationError` if export seed does not match `blinding_key.json`.
- **Gate 2 (Completeness)**: Aborts with `IncompleteEvaluationError` if fewer than 50 cases are answered, if any case is missing, or if requirement counts mismatch `E2E_PROMPTS.json`.
- **Gate 3 (Enum Integrity)**: Aborts with `InvalidEnumError` if any value falls outside protocol allowed sets.

### Metrics & Exact Statistical Bounds
Implements Section 2 & 3 of `QUALITY_ACCEPTANCE_PROTOCOL.md`:

| Plane | Metric | Formula | Target | 95% Clopper-Pearson Lower Bound |
|---|---|---|---|---|
| **Gen** | Requirement Satisfaction ($M_{\text{req\_sat}}$) | $\frac{\sum (\mathbb{I}_{\text{sat}} + 0.5 \cdot \mathbb{I}_{\text{part}})}{N_{\text{req}}}$ | $\ge 85.0\%$ | $\ge 79.8\%$ ($n \approx 160$) |
| **Gen** | Usable Generation Rate ($R_{\text{usable\_gen}}$) | $\frac{\sum \mathbb{I}_{\text{usable}}}{N}$ | $\ge 70.0\%$ | $\ge 57.6\%$ ($N = 50$) |
| **Gen** | Clean Artefact Rate ($R_{\text{clean\_gen}}$) | $\frac{\sum \mathbb{I}_{\text{artefact}=\text{none}}}{N}$ | Info | Observed ($N=50$) |
| **Corr** | Defect Repair Rate ($R_{\text{repair}}$) | $\frac{\sum \mathbb{I}(R_G \neq \text{sat} \land R_C = \text{sat})}{N_{\text{defects}}}$ | $\ge 70.0\%$ | $\ge 50.8\%$ ($n \approx 25$) |
| **Corr** | Exterior Preservation ($R_{\text{preserve}}$) | $\frac{\sum \mathbb{I}_{\text{pres}=\text{preserved}}}{N_{\text{edited}}}$ | $\ge 85.0\%$ | $\ge 68.3\%$ ($n \approx 25$) |
| **Corr** | Usable Correction Rate ($R_{\text{usable\_corr}}$) | $\frac{\sum \mathbb{I}_{\text{usable}}}{N}$ | Info | Observed ($N=50$) |
| **E2E** | End-to-End Usable Rate ($R_{\text{usable\_e2e}}$) | $\frac{\sum \mathbb{I}_{\text{usable\_final}}}{N}$ | $\ge 80.0\%$ | $\ge 68.8\%$ ($N = 50$) |
| **E2E** | Validated No-Op Accuracy ($R_{\text{noop}}$) | $\frac{\sum \mathbb{I}(\text{G clean} \land \text{no-op})}{N_{\text{clean\_gen}}}$ | $\ge 90.0\%$ | $\ge 75.8\%$ ($n \approx 25$) |
| **E2E** | Net Usability Yield ($\Delta Y$) | $R_{\text{usable\_e2e}} - R_{\text{usable\_gen}}$ | $\ge 0.0\%$ | Difference in observed rates |

*Note: Per Decision 186, R3 is judged on the observed rate over the 50 prompts, with the 1-sided 95% Clopper-Pearson lower bound reported beside each metric.*
