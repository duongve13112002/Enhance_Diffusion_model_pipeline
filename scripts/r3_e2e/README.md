# R3-E2E offline label tooling

Generate a blind A/B page, then join its JSON or CSV rating export with the private
key and the registered prompts. This tooling supplies offline evaluation metrics;
synthetic tests do not qualify image quality or model inference.

The PM-supplied sources for this task are `.tmp/pm-input/E2E_LABEL_PAGE_SPEC.md`,
`.tmp/pm-input/QUALITY_ACCEPTANCE_PROTOCOL.md` (including its final CP correction)
and `.tmp/pm-input/E2E_PROMPTS.json`. They are supplied inputs, not tracked files.

## Commands

Run from the worktree using the canonical project environment read-only. On Windows:

```powershell
$project = (Resolve-Path ../../..).Path
$python = Join-Path $project '.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = (Join-Path (Get-Location) 'src').Replace('\', '/')
& $python scripts/r3_e2e/generate_label_page.py --manifest .tmp/e2e/manifest.json --seed 20261008 --output-dir .tmp/e2e/public --key-dir .tmp/e2e/private --page-version 1.0.0 --root-dir .
& $python scripts/r3_e2e/unblind_e2e_results.py --ratings .tmp/e2e/ratings.json --blinding-key .tmp/e2e/private/blinding_key.json --prompts .tmp/pm-input/E2E_PROMPTS.json --output-json .tmp/e2e/unblinded.json --output-report .tmp/e2e/report.md --root-dir .
```

On Linux use the canonical project's `.venv/bin/python` with the same script paths
and arguments. Prepare the manifest and images before generating the page. Keep
all inputs, outputs and temporary files under the configured root. Distribute only
`public/index.html` and `public/assets/`; keep `private/blinding_key.json` from raters.

Generator arguments: required `--manifest`, integer `--seed` (absolute value at most `2**53-1` for exact browser JSON identity), `--output-dir`,
`--key-dir`; `--page-version` defaults to `1.0.0` and accepts any nonblank string;
`--root-dir` defaults to `.` and must exist. Public/key directories must be disjoint
(neither contains the other). All output files are create-only; choose fresh paths
for another run. Every path component is checked for symlinks and Windows reparse
points, including existing assets directories and output files.

Unblinder arguments: required `--ratings`, `--blinding-key`, `--prompts`; optional
`--output-json`, `--output-report`; `--root-dir` defaults to `.`. Output paths must
be distinct and absent. Blank paths, links and paths outside the root are refused.
Without output arguments the command prints its report.

## Manifest and key

The manifest is a nonempty array with unique `case_id` values. Each row requires
`original_prompt`, a nonempty string list `checkable_requirements`, explicit
`edit_scope` (`local` or `global`), `generation_image_path` and `corrected_image_path`.
Relative image paths resolve against the manifest's directory, without fallback.
For the registered evaluation include every prompt and use its registered scope.

Example row (repeat for all registered prompts):

```json
{
  "case_id": "e2e-001",
  "original_prompt": "Copy the registered original prompt verbatim.",
  "checkable_requirements": ["Copy each registered atomic requirement verbatim."],
  "edit_scope": "local",
  "generation_image_path": "images/001-generation.png",
  "corrected_image_path": "images/001-final.png",
  "needs_reference": false,
  "reference_images": [],
  "hidden_arm_identity": {}
}
```

Reference cases require nonempty `reference_images`: objects with `path`, `license`
(`CC0 1.0` or `CC-BY-4.0`) and nonblank `attribution`. Both `needs_reference: true`
and the registered reference-concept IDs `e2e-041` through `e2e-050` enforce this.
Hidden identity is optional metadata and never decides no-op status or enters HTML.

The private key records seed, page version, case order, blind IDs, exact A/B roles,
hidden identity and `no_op[case_id]`. Each no-op entry records `is_noop`,
`generation_pixel_sha256` and `correction_pixel_sha256`. Comparison uses decoded,
EXIF-oriented RGBA8 pixels and dimensions of the actual sanitized candidate assets;
hashes bind `RGBA8:<width>:<height>:` plus those bytes. Identical labels, route names,
file encodings and manifest hash spellings cannot establish no-op status.

## Rating page and exports

Open `index.html` offline. Both candidates have requirement, artefact and usability
ratings. References show their license/attribution. Global preservation is locked to
`not_applicable`; local scope disallows that option. Text is rendered literally.
Selections persist in localStorage when available, with an in-memory fallback.

- Space/T: toggle candidate. V: toggle/side-by-side view. J/K or [/]: previous/next case.
- 1/2/3: satisfied/partly/violated on the focused requirement row and candidate.
- A/S/D: none/minor/severe artefacts; Y/N: usable/unusable on the selected candidate pane.
- P/M/C: preserved/mild drift/corrupted for local scope. Global scope is automatic.

Clicking or focusing a requirement/pane sets shortcut context; radio clicks retain
shortcuts. Ctrl/Alt/Meta combinations and typing controls do not change ratings.
Use the Export JSON/CSV buttons. JSON preserves rater identity; the protocol CSV
has no rater-ID column, so unblinding records that identity as null.

## Metrics and refusals

The join validates every row, case-set equality, requirement counts, all enums,
registry scope, key roles/pixel evidence, seed and export/key page-version equality.
Duplicate JSON cases or CSV case/requirement pairs, unknown cases, inconsistent CSV
metadata/ratings and missing or malformed evidence are refused before aggregation.
Old keys without decoded-pixel evidence must be regenerated.

Generation satisfaction gives `partly` 0.5 credit; repair counts originally defective
requirements repaired to `satisfied`. `N_edited` excludes pixel-identical no-ops:
correction usability counts all edited outputs; preservation counts edited local
outputs, excluding registered global scope. End-to-end usability counts all finals.
No-op accuracy is the fraction of clean generations (all requirements satisfied,
artefact `none`) whose decoded pixels were unchanged. Delta Y is informational.

Observed targets: requirement satisfaction/preservation 85%, generation
usability/repair 70%, end-to-end usability 80%, no-op accuracy 90%. Reports calculate
one-sided 95% Clopper-Pearson lower bounds from each actual k/n; there are no fixed
`target_cp` values. Fractional k uses the protocol's continuous beta extension,
not an exact binomial confidence statement. Zero denominators yield null rates,
bounds and pass flags, displayed as `n/a (n=0)` / `not_evaluable`. Every targeted
metric must be evaluable and meet its observed target for acceptance.


## Collector, content review and generation (decisions 182, 200)

Copy `configs/evaluation/r3-e2e-collector.example.yaml` to an ignored `.local.yaml`.
The example targets 20 per concept, 200 total, with 100 required; shortfalls exit 2.
All settings are required except network permission, which defaults false. Enable
`collector.network_enabled` for any network-capable entrypoint; replace the contact
placeholder before collection. All paths remain inside the selected project root.

Using the canonical interpreter/environment above, first inspect both plans:

```powershell
& $python scripts/r3_e2e/collect_references.py --project-root . --config configs/evaluation/r3-e2e-collector.example.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --dry-run
& $python scripts/r3_e2e/generate_images.py --project-root . --config configs/evaluation/r3-e2e-collector.example.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --dry-run
```

Authorized collection uses the local config and omits `--dry-run`. Only the configured
official APIs are queried. Openverse is anonymous and only Wikimedia-origin uploads
are fetched. Downloads refuse redirects, proxies and private DNS; all binary hosts
are restricted to `upload.wikimedia.org`. Unknown/mixed licences, NC/ND, generic PD,
PD-old and PD-US-expired are refused. Canonical CC0/PDM/BY/BY-SA identifiers must agree
with their HTTPS Creative Commons deed. Attribution is mandatory. Incomplete
categories or unrecognised usage terms refuse. Insufficient results remain a shortfall.

Quarantine contains `<stored-sha256>/image.png` and `manifest.json`. Images are verified,
orientation-normalized and saved as fresh RGB PNG without embedded metadata. Manifests
bind source URL/API, licence/deed, author/credit, title, retrieval time, raw/stored hashes,
size/dimensions and requested prompt IDs, including deduplicated origins. A remote SHA1
is checked when provided. Raw originals are not retained. Metadata policy flags are
refused before download; absence of flags never proves pixel safety. Quarantined assets
are never usable references. Approved cache entries are verified on collector reruns.

Review/promotion and generation commands are documented below. External API shapes
remain unverified in this offline implementation; see the [research note](../../docs/note/r3-e2e-acquisition-and-generation.md)
and [task audit/evidence](../../tasks/R3_E2E_COLLECTOR_TASK.md).


### Review and manual inspection

Configure an enabled Claude profile with `policy.allow_cloud`, verification role,
strict `json_schema`, the exact configured `review.model_id`, and a reviewed maximum
call count. The checked-in example has zero review calls and disabled provider settings.
The reviewer checks the whole batch count against its ceiling and the shared ledger's
remaining global, verification-role and error budgets before creating a client. Existing
atomic per-call reservations still refuse dispatch if concurrent spending reduces capacity.
All batches are prepared before spending; one failed/malformed response stops later calls.

```powershell
& $python scripts/r3_e2e/review_references.py review --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --dry-run
# PM only, after authorizing the exact planned calls:
& $python scripts/r3_e2e/review_references.py review --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --confirm-cloud
& $python scripts/r3_e2e/review_references.py promote --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml
```

Review records are a JSON array at `review.records_file`, one unique stored hash per row:

```json
[{
  "sha256": "REPLACE_WITH_FULL_64_HEX_STORED_IMAGE_HASH",
  "decision": "approved",
  "reviewer": "user",
  "reason": "No identifiable person or logo; every assigned concept matches.",
  "timestamp": "2026-10-09T00:00:00+00:00"
}]
```

Decisions are `approved`, `rejected`, `needs_user`. Claude flags and null/uncertain
answers become `needs_user`, even if it suggests approval. Promotion rehashes pixels,
refuses mismatches and moves only approved directories, publishing `approval.json`
beside image/provenance. Only an asset in `review.approved_directory` with that matching
approved record is usable. The acquisition manifest retains `status: quarantined` as
historical provenance; it does not grant usage. Rejected/uncertain images stay quarantined.

For a zero-call/manual workflow or a refused call plan, export label inputs offline:

```powershell
& $python scripts/r3_e2e/review_references.py label-manifest --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml
& $python scripts/r3_e2e/generate_label_page.py --manifest data/private/r3-e2e/references/quarantine/needs-user-label-manifest.json --seed 182 --output-dir data/private/r3-e2e/content-review-page --key-dir data/private/r3-e2e/content-review-key --page-version content-review --root-dir .
```

The label manifest shows the same reference in both A/B slots with content checks.
This is an inspection aid; its export never auto-approves pixels. Check the listed prompt
IDs against registered concept queries, write the user's decision against the full hash
in the review-record array, then promote. Automated review also exports this manifest.

Recovery: stale `.collector.lock`, interrupted `.staging-*`, unexpected artifacts or
inconsistent caches refuse. After proving the owner stopped, the PM inspects and removes
only its interrupted staging/lock. The tools never steal locks or delete historical
images. Directory publication keeps pixels and provenance together. DNS uses the OS
resolver; configured timeout bounds connect/TLS/body operations after resolution.


### Generation

The backend-neutral `AsyncImageGenerationClient` uses the production Images Generations
path, initially Qwen-Image-2.1. No FLUX blank canvas or second pipeline is introduced.
Select a local profile with matching `generation` client/listener policy and an explicit
qualification/qualified mode. The checked-in Qwen profile has generation disabled.
The PM starts/stops that service separately; this script starts no model/server.
CUDA requires one configured GPU/worker and the service's GPU lease; the selected device
must match. Precision, negative prompt, output encoding, bounds, transport deadlines,
artifact closure and lifecycle remain owned by the profile/service. The client makes
one request at a time and does not acquire a conflicting second lease.

```powershell
& $python scripts/r3_e2e/generate_images.py --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --confirm-live
```

Choose a fresh `generator.output_directory` inside `data/private/r3-e2e/generated/` for
another run. Per-image records bind prompt ID, explicit seed, provider/model/model
revision/runtime revision, request policy digest, effective settings, profile hash and
actual output SHA256. `run-manifest.json` preserves completed images if a later call
fails. Qualification flags are transport evidence; `quality_acceptance` stays
`not_evaluated`. No GPU, live review, image quality or performance is qualified here.

API and stored JSON also refuse duplicate binding/rights keys, nonfinite numbers and excessive nesting; conflicting repeated licence tags cannot be hidden by a last-value override.
