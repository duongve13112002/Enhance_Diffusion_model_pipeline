# R3-E2E offline label tooling

Audit input migration: [required script inputs](../C56_INPUTS.md).

Generate a blind A/B page, then join its JSON or CSV rating export with the private
key and the registered prompts. This tooling supplies offline evaluation metrics;
synthetic tests do not qualify image quality or model inference.

The PM-supplied sources for this task are `.tmp/pm-input/E2E_LABEL_PAGE_SPEC.md`,
`.tmp/pm-input/QUALITY_ACCEPTANCE_PROTOCOL.md` (including its final CP correction)
and `.tmp/pm-input/E2E_PROMPTS.json`. They are supplied inputs, not tracked files.

## Commands

`run_recorded_audit.py` reuses the production managed local observation-first auditor
with a hash-checked planning record, its job request record and its recorded source.
Use `--help` for the inputs. An approved GPU preflight profile and `--confirm-live`
are required. The JSON report contains the configured audit provider and model,
per-case action, target, review codes, retained calls and elapsed seconds. The
harness performs no planner or editor work.

Run from the worktree using the canonical project environment read-only. On Windows:

```powershell
$project = (Resolve-Path ../../..).Path
$python = Join-Path $project '.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = (Join-Path (Get-Location) 'src').Replace('\', '/')
& $python scripts/r3_e2e/generate_label_page.py --manifest .tmp/e2e/manifest.json --seed 20261008 --output-dir .tmp/e2e/public --key-dir .tmp/e2e/private --page-version 1.0.0 --root-dir . --config configs/evaluation/r3-e2e-collector.example.yaml
& $python scripts/r3_e2e/unblind_e2e_results.py --metric-targets scripts/r3_e2e/metric_targets.example.json --ratings .tmp/e2e/ratings.json --blinding-key .tmp/e2e/private/blinding_key.json --prompts .tmp/pm-input/E2E_PROMPTS.json --output-json .tmp/e2e/unblinded.json --output-report .tmp/e2e/report.md --root-dir . --config configs/evaluation/r3-e2e-collector.example.yaml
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

Unblinder arguments: required `--ratings`, `--blinding-key`, `--config`; optional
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

Reference cases require nonempty `reference_images`: objects with a local image `path`. Both `needs_reference: true`
and the configured registry's `needs_reference` flag enforce this.
Hidden identity is optional metadata and never decides no-op status or enters HTML. The VLM
arm of a case (decision 412) is never written by hand: `hidden_arm_identity.run_directory`
(project-relative) names the evaluation run that produced the case, and the generator reads
`vlm-arm.json` and `run-summary.json` of that run and writes `vlm_arm`, `vlm_roles` and the
run directory into the key. A hand-written `vlm_arm` or `vlm_roles` must equal the run value,
one with no run record behind it (other than `unlabelled_legacy`) is refused, and a case whose
images sit inside a run that recorded an arm must name that run. The unblinder re-reads the
run files and refuses a key that omits, contradicts or invents the label, so a labelled run
is never reported as the single legacy result.

The private key records seed, page version, case order, blind IDs, exact A/B roles,
hidden identity and `no_op[case_id]`. Each no-op entry records `is_noop`,
`generation_pixel_sha256` and `correction_pixel_sha256`. Comparison uses decoded,
EXIF-oriented RGBA8 pixels and dimensions of the actual sanitized candidate assets;
hashes bind `RGBA8:<width>:<height>:` plus those bytes. Identical labels, route names,
file encodings and manifest hash spellings cannot establish no-op status.

New JSON and CSV ratings carry a v2 `display_digest`. Keep the original page and
assets available at unblinding. The private receipt verifies their bytes, the A/B
assignment, and any associated terminal files. Historical exports and keys are
readable as `legacy` with an excluded count and no acceptance verdict.

## Rating page and exports

Open `index.html` offline. Both candidates have requirement, artefact and usability
ratings. References show their local images without source-credit metadata. Global preservation is locked to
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
The example targets 25 per reference concept, up to 300 total, with 100 required;
shortfalls exit 2. Its storage ceiling is 600,000,000 bytes (decimal MB), including
reference pixels, provenance, collection/review reports and atomic-write peaks.
The ceiling cannot be raised; lower configured caps are supported.
All settings are required except network permission, which defaults false. Enable
`collector.network_enabled` for any network-capable entrypoint; replace the contact
placeholder before collection. All paths remain inside the selected project root.

Using the canonical interpreter/environment above, first inspect both plans:

```powershell
& $python scripts/r3_e2e/collect_references.py --project-root . --config configs/evaluation/r3-e2e-collector.example.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --dry-run
& $python scripts/r3_e2e/generate_images.py --project-root . --config configs/evaluation/r3-e2e-collector.example.yaml --prompts .tmp/pm-input/E2E_PROMPTS.json --dry-run
```

Authorized collection uses the local config and omits `--dry-run`. Only the configured
official APIs are queried, exhausting each concept's Commons queries before Openverse. Openverse is anonymous and only Wikimedia-origin uploads
are fetched. Downloads refuse redirects, proxies and private DNS; all binary hosts
are restricted to `upload.wikimedia.org` and approved thumbnail hosts. Source licensing
and attribution belong to administrators (decision635), with no licence admission gate.
Content policy comes only from the explicitly configured model, with exact NFC evidence
quotes. Incomplete categories still refuse. Insufficient results remain a shortfall.

Quarantine contains `<stored-sha256>/image.png` and `manifest.json`. Images are verified,
orientation-normalized and saved as fresh RGB PNG without embedded metadata. Manifests
bind API, original/download identity, title, retrieval time, raw/stored hashes,
size/dimensions and requested prompt IDs, including deduplicated origins. A remote SHA1
is checked when provided. Raw originals are not retained. Metadata policy flags are
refused before download; absence of flags never proves pixel safety. Quarantined assets
are never usable references. Approved cache entries are verified on collector reruns. Their approved provenance
stays immutable: new concept query hits go into the collection report with
requires_concept_review=true and do not expand an earlier review's scope.

Yield features (R-203, R-204, R-207, R-208, R-209; [task](../../tasks/archive/closed-20261231/R3_COLLECTOR_YIELD_TASK.md)):

- Renditions: an original longer than `collector.rendition_long_side` is fetched only as the
  source API thumbnail, bound by URL width, derived height and the
  `rendition_max_long_side` ceiling; the manifest keeps the original's API SHA1 and size.
  Openverse images are stored only when the original already fits.
- No licence, author, credit, jurisdiction or usage-permission fields are required or emitted.
  Obsolete profile keys are refused rather than silently ignored. The model receives the
  source's non-legal content evidence; its structured policy verdict remains mandatory.
- `--metadata-only --report-file <path>` runs the same search and admission without any
  download or quarantine write. The path must be a new file inside
  `collector.report_directory`; an existing file is never overwritten. Each rejection lists
  the decision site, matched text, the field it came from and a bounded text window
  (`field`, `context`), plus bounded categories, without raw legal/credit fields. The report has no
  hard-case selection.
- `--purge-quarantine` (dry run) and `--purge-quarantine --confirm-purge` remove only the
  collector's own quarantine entries before a re-collection; anything unexpected refuses
  the whole purge.

Review/promotion and generation commands are documented below. External API shapes
remain unverified in this offline implementation; see the [research note](../../docs/note/r3-e2e-acquisition-and-generation.md)
and [task audit/evidence](../../tasks/archive/closed-20261231/R3_E2E_COLLECTOR_TASK.md).

### Review and manual inspection

Configure an enabled Claude profile with `policy.allow_cloud`, verification role,
strict `json_schema`, the exact configured `review.model_id`, and a reviewed maximum
call count. The checked-in example has zero review calls and disabled provider settings.
The reviewer freezes a deterministic, seeded round-robin sample across concepts
(`review.sample_size: 50`, `sample_seed: 205`) before excluding existing records.
With batches of 10, PM configures `max_claude_calls: 5`; the remaining pool stays
quarantined and pending user review. The reviewer checks the selected batch count against its ceiling and the shared ledger's
remaining global, verification-role and error budgets before creating a client. Existing
atomic per-call reservations still refuse dispatch if concurrent spending reduces capacity.
All batches are prepared before spending; one failed/malformed response stops later calls.
Only evaluated images acquire review records. Reruns resume the frozen sample without
replenishing it. Pool/configuration changes refuse against `review.selection_file`;
PM must intentionally choose a new selection path for a new collection. The manifest
binds pool provenance hashes, prompt registry identity, selected hashes, concept strata
and hard-case selections. The ledger ceilings the reviewer accepts are the required config values
`review.max_ledger_successful_calls` and `review.max_ledger_api_errors` (the checked-in example
holds 60 and 20; R3-CONFIG-CLEANUP A4, decision 315: no constant in the script), with exact
`claude-haiku-5-5` evaluation identity. Count, size and retry values of the `collector`,
`review`, `hard_cases` and `agent_review` blocks have no source ceiling; only the provider API
page sizes and the seed wire range keep one.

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

### Promotion from an agent review (no provider call)

A review done by Claude Code CLI agents is promoted with `review_references.py promote-agent-review`
(add `--dry-run` to print the per-image outcomes only). The `agent_review` block of the evaluation
config names the directory of `verdicts-batch-N.json` and `batch-N.json` (N in 1..`batch_count`),
the exact reviewer label, the user-decision overlay file and id, the PM spot-check prefixes and the
JSON report path. Keep the inputs in the durable ignored copy under
`data/private/r3-e2e/agent-review/` (the example value), not under `.tmp/`, which is subject
to cleanup. Only those fixed file names are read; any other file in the directory (for
example `*.INVALID-*`) is ignored. The block is opt-in: promotion is refused while it is absent.

Fail-closed rules: the label and batch number must match exactly; every row must be `seen`;
each verdict SHA-256 is recomputed from the quarantine bytes, must belong to the sampled selection
and appear once across all batches; an agent `approved` with a person or logo flag, a null flag or no
shown concept is downgraded to `needs_user`; a `needs_user` row is promoted only by a user overlay
`approved`, and an overlay row for any other image is refused. An approved image is bound only to the
concepts (and queries) in `concepts_shown`. Each record carries `review_kind: agent_review` and its
provenance (verdict and batch file hashes, PM spot check, user decision id). Rejected and unresolved
images stay in quarantine.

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

### Export of the approved references to a knowledge import package

`review_references.py export-knowledge --project-root <root> --config <profile>` turns
`approved/` into the real knowledge-v1 import package (one `KnowledgeRecord` per JSONL line plus
a ZIP of the image bytes) and validates it with `KnowledgeImportValidator` and the
`knowledge.import_limits` of the configured `knowledge_export.knowledge_profile` before it
reports success. It is opt-in (`knowledge_export` block; absent means refused), has no dry run,
and does not import, index or serve anything: the store import is a separate step.

- Per image: asset, rights policy, applicability, transfer policy, provenance activity, source
  document, one assertion per shown concept; per concept: a concept record; per publisher: a
  publisher. All records use domain `other`, active lifecycle and an approved review by
  `reviewer_id`, or by `user_reviewer_id` for an image the user approved (decision 238a).
- The index embeds nearly the whole record graph as JSON (`knowledge_index.py` `_searchable_text`
  and `_join_assertion`), so ids are short: `<kind>-<first 12 hex of the image digest>` (a shared
  prefix is refused; the asset `sha256` keeps the full digest). The provenance method holds
  labels only; the verdict, batch and overlay file hashes are in `export-report.json`
  (`provenance`) and in `review-records.json`. The source title is a short description from the
  concept label and the approved query.
- Structured permissions remain exactly `index_text` and `use_as_editor_input`. Legal identity,
  holder and duty fields are absent from exported JSONL; source licensing is the admin's
  responsibility. `publisher_hosts` binds the technical original-download host to the graph's
  publisher identity; it does not establish a licence or require source-page credits.
- Fails closed on any approved/ versus review-record binding, hash or concept mismatch.
  Each file is staged, validated, then replaced atomically; the pair is not one transaction, and a
  mixed pair (new JSONL, old ZIP) is refused by the validator. The same input gives the same bytes.

### Rebuild the active Knowledge index in place

From the project root, run the operator command below in the project Python environment. Use the
profile pair for the actual store and snapshot namespace. The example is the demo706 local pair.

```powershell
.\.venv\Scripts\python.exe -B scripts/r3_e2e/knowledge_index_rebuild.py --project-root . --config configs/evaluation/demo706-knowledge.local.yaml --embedding-profile configs/evaluation/demo655-embedding-service.local.yaml --log-root runs --startup-timeout-seconds 420 --poll-seconds 2 --shutdown-timeout-seconds 60
```

The command needs both configured IPv4 loopback ports free. It starts and waits for the matching
embedding service and Knowledge service, then stops its children in reverse order. The embedding
profile owns GPU selection, resource budgets, lease, priming and unload behavior. The Knowledge
profile owns the index build deadline, HTTP limits and curator identity. Child logs are recorded
in a unique directory under the supplied existing run log root. The script prints the active
snapshot ID and aggregate catalogue coverage from authenticated index status.

To inspect an existing Knowledge listener, use `--project-root . --config <knowledge-profile>
--dry-run` with the same script. It issues one status GET. A null coverage report means current
coverage could not be evaluated. If a write request is interrupted or times out, check status
before replaying it with the reported `--idempotency-key`. A conflicting candidate or ETag
refuses activation. See the [Knowledge activation protocol](../../docs/knowledge-platform.md#changing-the-index-text-projection).

### Generation

The backend-neutral `AsyncImageGenerationClient` uses the production Images Generations
path. Decision 202e requires FLUX.2 Klein for R3-E2E on 8 GB. The current disabled
Qwen profile is a historical placeholder: PM replaces it only after R3-FLUX2-GEN
merges and its real generation profile exists. No FLUX configuration keys or blank
canvas are invented here; Qwen remains selectable for separately authorized runs.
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

## Configured prompt registry and class coverage

All acquisition/generation CLIs and E2E label/unblinding CLIs use the configured
prompt file, SHA256 and expected count. Optional `--prompts` asserts the same path;
it cannot substitute another registry. Label keys bind the registry identity and
the page refuses differing prompt text, requirements or scope. Hashing and parsing
use the same read of the prompt bytes. Manual reference inspection pages remain
independent of the E2E registry.

The approved SHA256 is `470faa905aee3439e17acc24e26e26c85f53b67da5755afa6e270329e5f5eb6d`:
60 prompts, e2e-001..060, with 25 single-class, 32 two-class and 3 three-class prompts.

| Class | Prompts |
|---|---:|
| attribute | 19 |
| count | 9 |
| event_action | 11 |
| global_context | 7 |
| missing_object | 8 |
| negation | 10 |
| reference_concept | 12 |
| spatial_relation | 15 |
| text_on_object | 7 |

Hard cases use an explicit OR rule: any configured class, or at least
`hard_cases.minimum_requirements` registered requirements. Per selected prompt,
reference hashes are deterministically ranked using the review seed and capped at
`hard_cases.references_per_prompt`. Collection/sample manifests record the rule,
seed, prompt IDs, reasons and chosen reference hashes; generation manifests record
prompt selections. Selection is evaluation intent, never proof of difficulty or
an approval to use quarantined references.

## ADD human review

Supply a JSON array at `add_review.manifest_file`. Required per case:
`case_id`, `source_image_path`, `candidate_image_path`, `source_pixel_hash`,
`candidate_pixel_hash`, `evidence_hash`, `added_object_text`, `target_count`,
`target_placement` (text or object), `unverifiable_reasons` (nonempty text list),
`job_status`. Normal ADD cases use `completed_unverified`; historical erroneous
`passed` records are accepted only for false-pass auditing. Paths are relative to
the manifest. Pixel hashes use the existing EXIF-oriented RGBA8/geometry contract.
Compute `evidence_hash(inputs)` using `scripts.r3_e2e.add_review.evidence_hash`:
SHA256 of UTF-8 JSON of all fields except evidence_hash, sorted keys, compact
separators, ASCII escaping, nonfinite numbers refused. Never mint a hash to hide
missing pipeline evidence.

For the integrated section, add `--add-manifest data/private/r3-e2e/add-cases.json`
to the label command. The simple ADD-only page uses configured paths:

```powershell
& $python scripts/r3_e2e/add_review.py page --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml
# Open add_review.page_directory/index.html offline; export ADD reviews.
# Save the exported JSON at the configured add_review.export_file.
& $python scripts/r3_e2e/add_review.py verify --project-root . --config configs/evaluation/r3-e2e-collector.local.yaml
```

Both views show Source/Candidate, requirement, count, placement and diagnostic
reasons, with models hidden. Verdicts are added_correctly, wrong_count,
wrong_placement_or_identity, damaged_elsewhere and cannot_judge. The separate
`r3_add_reviews_<timestamp>.json` export binds rater/time, both pixel hashes and the
evidence hash. Browser downloads require the user to save/move the file to the
configured private export path; the page cannot control the browser's destination.

Verification rehashes originals and checks the complete case set plus export
bindings. Displayed sanitized copies are also checked against the input hashes.
Drift refuses before reporting. Reports preserve original job statuses; human
approval never turns completed_unverified into passed. cannot_judge is reported
separately and excluded from false-pass k/n. Only judged historical auto-passes
enter that rate; all other ADD judgements remain human-audit evidence. The report
includes a one-sided 95% CP upper bound and the fixed 5% gate: 0/58 is insufficient,
0/59 meets it; zero denominators remain not_evaluable. This ADD-only rate does not
claim a complete pipeline false-pass qualification. Use `--include-add-review`
with unblinding to attach the configured ADD audit to the combined report.

Evidence classes: focused synthetic CPU and a labelled Node DOM double for the
real export script. Actual browser rendering, APIs, provider review, GPU generation
and user quality judgement are not_run in this attempt.

## Pre-run verdict gate (`previous_job_gate.py`, `pm_verdict.py`; T-AUDIT-GATES G2, R-261, R-028)

Standing rule S08 (one job, stop, a PM verdict per image after opening the ORIGINAL input) and S25 (references 0 = pipeline bug) as a refusal before the next GPU run. Both drivers take the required `--verdict-gate <yaml>` (example [`r3-verdict-gate.example.yaml`](../../configs/evaluation/r3-verdict-gate.example.yaml), every field required, repeated keys refused); there is no default, and every committed caller (the 20 kit steps in `configs/vast/l40s-host.json` and `rtx5090-host.json`, the runbook commands) passes it. `required: false` lets the run start and prints `verdict_gate: not_required`.

- **Between runs, not inside one.** Only jobs of runs that finished before this one are read: the config's `scan_roots` (project-relative directories below `runs/`; one that does not exist is listed `absent` and passes, a rental host has no laptop smoke runs) plus the plan's `output_root`, minus the run about to start. An unattended batch (decision 508) is not stopped by its own earlier flows.
- **Verdict record.** `pm_verdict.py --project-root . --config <gate yaml> --job-dir runs/<run>/<run id>/<case> --verdict <one of allowed_verdicts> --reason "<what the PM saw>" --opened-original [--original-input <source image of an edit>]` writes `pm-verdict.json` (`pm-verdict/1`) beside `job.json`. An existing verdict requires `--replace`. The run's wrapped `plan.json` supplies the job kind and unique case. The job markers, settled terminal status, job and case IDs, and SHA-256 of the case's exact UTF-8 prompt must agree. A generation receipt can prove the prompt through its admitted request before a planner ledger exists. An edit also binds the driver-submitted source digest and `<run-id>-<case-id>` request ID. `--original-input` must hash to the edit plan's source digest. `intent_met` requires a deliverable whose bytes hash to the terminal's declared digest. An imageless job can receive `unverifiable` or `intent_not_met`.
- **Evidence limits.** The PM's `--opened-original` statement accompanies the hashes. The gate verifies agreement among the driver artifacts and the verdict. A local writer with access to all artifacts can rewrite them consistently. The gate cannot rederive the store's durable request digest, and HTTP edit receipts omit it. `driver_submitted_prompts` lists the edits and early generation receipts whose prompt binds without a durable request digest. Files under `candidates/` are outside the verdict binding. A PM migration's `job.migration.json` is listed in `migrations` for provenance and grants no verdict authority.
- **Settled receipts with incomplete evidence.** A settled generation or edit receipt with driver status `evidence_incomplete` can receive `unverifiable`. A job still in progress cannot receive a verdict.
- **Legacy limits.** The 31 jobs under `runs/r3-e2e-8gb` with `r3-e2e-generation-plan/1` plans refuse with detail `plan_schema_invalid`. To continue, archive or move those runs outside the scanned roots, or use a different `output_root` and exclude the legacy root from `scan_roots`.
  If a generation receipt includes a request, an old request contract is refused as `generation_request_invalid` even when the top-level prompt digest is valid.
- **Refusals** (closed codes, nothing is written): `verdict_missing`, `verdict_invalid` (schema, keys, verdict not allowed, `opened_original` not true), `verdict_binding_mismatch`, `job_record_unreadable`, `too_many_jobs`, plus the S25 `references_zero` below; the driver reports them as `verdict_gate_refused`, `verdict_gate_binding_refused` or `verdict_gate_unusable` (bad config, unsafe path, over a byte or job budget). A link is never followed.
- **S25 run-level rule.** Only when the upcoming profile has `generation_pipeline.retrieval.mode: auto`, the latest attempt of each generation case must have sent a reference or prove a reason in `zero_reference_allowed_reasons` (same list and meaning as in the preflight config). A skipped retrieval is never allowed, and neither is a count that is not a recorded integer (`references_unrecorded`: missing, bool, string, float, negative): only a positive count, or a zero with an allowed reason, passes.
- **Standalone:** `previous_job_gate.py --project-root . --config <gate yaml> --output-root runs/<root> --run-id <run id> --references on|off`; exit 0 passed or not required, 1 refused, 2 cannot run. No model, network or paid call.
- **Resolution (decisions 728, 860 and 873).** `pm_resolution.py --project-root . --config <gate yaml> --job-dir runs/<run>/<run id>/<case> --fix-commit <40 hex> --evidence <file under evidence_roots> --reason "<what was fixed and measured>"` writes `pm-resolution.json` beside `job.json` (exit 0 written, 2 refused). `--replace` keeps the old file as `.superseded-<sha8>`. A resolution lifts `references_zero` for one final generation attempt. Infrastructure records use the job's `retrieval.failure` and its paths in `eligible_failures`. A `kind: planner_failure` record requires typed untrusted planner attribution, unavailable untrusted-segment retrieval with `cause` `model_reading_missing`, `no_mentions` or `model_quote_unbound`, and integer zero automatic, user and wire sends. For Claude `BadRequestError:400`, a bound failed receipt can also prove zero sends with both reference blocks absent, exactly one `planning` stage and the deciding Claude attempt in `failure_evidence`. The commit must touch an exact path in the required `planner_provider_fix_paths` for the Claude form or `planner_fix_paths` for model failures, and must predate the incoming run's gate check. Both use a fix commit that is an ancestor of HEAD and falls between `terminal_at` and `decided_at`. Preflight still records the original job's failure, and the S08 verdict is still required. Reports list `resolutions_applied` and `resolutions_ignored`. [Resolution checks](resolution_check.py) · [Decision 728](../../implementation-notes.md#decision-728-pm-resolution-of-an-infrastructure-failed-zero-reference-job-2026-11-25-r-261)
- **Claude planner reply-form resolution (decision 885).** Use `--fix-commit` with an exact path in `planner_provider_fix_paths` and pass the failed job's Claude planner call receipt as `--evidence`. The failed planning-only job must record `claude_response_failure` on its deciding `response_failure` attempt. Before checking the commit, the gate verifies the receipt's path, SHA-256, completed state, `end_turn` stop, model identity, job-and-attempt call ID, and response digest. [Resolution checks](resolution_check.py)
- **Claude planner payload resolution (decision 933, builds on 885).** A planning-only job whose every Claude attempt is a `response_failure` with the typed `schema_error_category` exactly `payload_validation` (a planner payload refusal, for example code `binding_kind`) records the sidecar `failure_code` `claude_payload_validation_failure` and takes the same call-receipt `--evidence`, but its `--fix-commit` must change an exact path in `planner_fix_paths` (planner, ledger, prompt segments), never only `planner_provider_fix_paths`. Any other category (`json_structure` or absent stays on 885's provider paths; `contract`, `other`, case, spacing or look-alike spellings, or a non-string value are refused), a mixed attempt sequence and a provider-only commit are refused. No config key is added. [Tests](../../tests/unit/test_r3_pm_claude_reply_resolution.py)
- **Claude configuration resolution (decision 882).** Use `--fix-config <runtime profile under configs/> --archived-config <previous profile under evidence_roots>` with the same writer. `--evidence` names the Claude planner's compiler HTTP 400 receipt. For a planning timeout, also supply `--failed-call-evidence` for the job's ambiguous planner receipt. The gate binds both calls by request digest and the ambiguous call by job identity. The required `pm_resolution.planner_provider_config_fixes` map lists allowed target values by profile key. The gate checks the archived profile against the failed run's recorded hashes and rechecks the new profile bytes and value at preflight. [Resolution checks](resolution_check.py)
- **Concept pool resolution (decision 893, R-261).** Use `--knowledge-profile <project-relative fixed profile>` and `--evidence <measured evidence file>`. The bound job must record integer zero references, explicit null retrieval failure, `pool_unavailable` for every requested requirement ID, and zero sends and drops. The gate requires a decision after the bound terminal receipt, ordinary untracked evidence, and the same SHA-256 of a loadable knowledge profile with `knowledge.concept_pool` enabled. The required `pm_resolution.knowledge_profile_roots` allowlist controls profile paths. The gate reports the admitted path and hash in `resolutions_applied`. The deployed service's availability is a separate live check. [Resolution checks](resolution_check.py)
- **Not run (ignored callers not visible from Git):** `.tmp/**/chain-*.ps1`, `.tmp/pm-scripts/*`, `runs/**` launch scripts, and the main checkout's ignored `configs/evaluation/r3-preflight-439.local.yaml` (it lacks the new required `zero_reference_allowed_reasons`); each needs the argument or field before its next use.

## Generation driver (`run_generation_e2e.py`)

Live harness for the final 8 GB batch: starts the real generation service in this
process from a validated profile (`--config`), submits each case of a plan file
(`--plan`, example `configs/evaluation/r3-e2e-generation-plan.example.json`) once and
in order, and writes one evidence folder per case under `runs/<output_root>/<run-id>/`.
Run it only through [the batch runbook](../../tasks/R3_GPU_BATCH_RUNBOOK.md); it needs
`--confirm-live` and the project `.venv`.

- Unfrozen proposals (Batch C, decisions 459, 460): a plan file whose name contains `proposal-unfrozen`, or whose `registered_set` starts with that marker (case and leading blanks ignored), is refused `plan_unfrozen_proposal` before any other check, so a draft in `configs/evaluation/` can never run; the marker is removed only when the user registers the set ([note](../../docs/note/R3-job-set-proposals.md)).
- Plan: `schema: r3-e2e-generation-plan/2` (a `/1` plan is refused `plan_schema_unsupported`),
  closed JSON keys, no source defaults (`output_root` under `runs/`, per-job and
  run deadlines, cancel grace, poll interval, inter-job cooldown, `gemini_success_budget`,
  and the cases with `case_id`, verbatim `prompt`, `n`, `generator_id`, `seed`,
  `allow_cloud`; `null` = the profile's `admission.default_allow_cloud`). A cloud-capable case must name `n`.
  Each case also names `aspect_ratio` (`W:H`) or `size` (`WxH`), or both `null` for the
  generator's `output_geometry.default_aspect_ratio`; the driver checks only the grammar
  (`plan_aspect_ratio_invalid`, `plan_size_invalid`, `plan_geometry_conflict`), and the
  generator's table and bounds decide at submit (`generation-jobs/2`). `method_comparison`
  still reads `/1` run evidence as the default geometry; a set geometry joins the prompt-set digest.
- Evidence per case: `job.json`, `terminal.json` (state, caps, result, candidate files),
  `timing.json` (VLM load, GPU wait, rewrite call; decision 250b), `calls.json` (Gemini
  and Claude counts), `candidates/`, `deliverable.<ext>`. An edit case's counts are read, never
  constants: Gemini calls from the profile's `gemini_vlm` ledger (read-only, by job id, stage and
  state; `gemini_call_record` is `ledger_read`, `unmeasured` with `gemini_call_unmeasured_reason`,
  or `not_configured`, and the counts are then `null`), Claude calls as `claude_call_delta` (the
  ledger snapshot difference across the case). An edit `terminal.json` also carries `result_gate`
  (each final report's stored status, terminal stage, reason codes, final decision and
  per-requirement and per-preservation verdicts; `unmeasured` with a reason when a service, such
  as the HTTP one, does not return them), so a candidate held for review shows why. Per run: `environment.json`,
  `plan.json`, `run-summary.json`. `environment.json` `methods` names the profile's
  speed-versus-certainty method labels (`method_comparison.METHOD_SETTINGS`, decision 305), read
  from the validated `--config`.
- `run-summary.json` `claude.before.usd` and `claude.after.usd` report the Claude month-to-date USD, today's allowance and the remaining credit (decision 297c); `unreadable` (error type only) when the ledger read fails.
- The script never repeats a submission (HTTP mode: the client may re-send a call with the same
  idempotency key after a transport error or 429/5xx; the service deduplicates). Gemini successes (provider response ids) count against the
  budget; failures do not. A case that could overspend is skipped; an overspend stops the
  run. A job that ignores the deadline cancel stops the run.
- Planner attribution (R3-HAIKU-ESCALATION): each row and `terminal.json` carry the job's `planner_attribution`; `run-summary.json` has a `planner_attribution` block (`jobs_total`, `unattributed`, `by_provider`, `untrusted_total`, `untrusted_by_cause`, `untrusted_by_reason`, `legacy_scope_mislabelled`) that reconciles with the rows: `by_provider` keys are the provider labels (`local`, `claude_haiku`, `gemini`, `mixed`, `none`, `unclassified`; an unlisted label counts as `unclassified`, never dropped), and `legacy_scope_mislabelled` is an audit count of older rows that recorded a non-local planner as `local` (it never changes `by_provider`). Cause classes `model` / `prompt_or_system` / `unclassified` come from the single table described in [generation-pipeline.md](../../docs/generation-pipeline.md).
- No file says a result is quality-accepted: `run-summary.json` records
  `quality.judged: false`; the user judges the registered R3-E2E criteria.
- Exit codes: 0 every case `completed`; 1 finished with other states or skips; 2 refused
  or failed setup (JSON line with the reason); 3 unexpected runtime error (one JSON line
  with `error_class`; an existing run folder keeps a `run-summary.json` with
  `abort_code: unexpected_error` and `incomplete`). Exit 1 is a finished run, never an
  error. Plan examples: `r3-e2e-generation-plan.example.json` (text-only prompts) and
  `r3-e2e-generation-reference-plan.example.json` (reference-concept prompts; needs the
  reference switches and a retrieval index, see the runbook).
- Modes. Without `--service-client` the service starts in this process and
  `environment.json` says `generation_service.mode: in_process`; a profile with
  `correction.mode: after_generation` is then refused (`correction_requires_http_mode`),
  never run with correction silently off. With `--service-client <client config under
  configs/>` (example `configs/evaluation/r3-gen-8gb-correction-client.example.yaml`) the driver
  loads no model and talks to a running `correction-serve` over the generation-jobs API
  (`generation_http_client.py`; every client setting is required, a non-loopback endpoint needs
  HTTPS, a key and `allow_remote_endpoint`, decision 265). It first reads
  `GET /v1/generation/service-info` and refuses a server whose contract or `service_id` is not the
  configured one, whose runtime digest is not `--config`'s (`server_profile_mismatch`) or whose
  correction mode or provider profile differs (`server_correction_mismatch`).
  `environment.json` then binds mode, endpoint, server-reported identity, both digests, the
  client-config hash and the correction route. Per case the driver downloads the raw candidates
  and the deliverable (the corrected image when the record names one, else the selected
  candidate), verifies each byte digest against the job record and writes `deliverable.<ext>`
  with `deliverable_kind`, `deliverable_sha256` and `raw_candidate_sha256` in `terminal.json`.
  A digest or a deliverable/selected-candidate binding it cannot verify ends the case
  `evidence_incomplete`. Any step whose outcome cannot be proven ends the run `service_error`
  (or `cloud_call_record_unreadable` for an omitted or unreadable record): a submit that times
  out, fails in transport or answers 5xx (the row keeps the `idempotency_key`; the job may exist
  on the server), a poll or cancel the service cannot answer. Only a 4xx refusal carrying the
  service's own error code (`submit_refused`) lets the next case start. The Claude
  ledger is the server's, so HTTP mode reads no counter (`claude_job_escalation` is
  `not_configured`); the PM reads the server ledger.
- Edit flow (decision 305, R-253): a plan with `schema: r3-e2e-edit-plan/1` (example
  `configs/evaluation/r3-e2e-edit-plan.example.json`) runs one edit prompt per case on a source
  image under `data/` or `runs/`, in process only (`--service-client` is refused,
  `edit_plan_needs_in_process`), through this host's durable correction
  service (`edit_e2e_service.py`: the `correction-serve` dispatcher, store and automatic pass,
  started through the app lifespan). The plan names `provider_profile_id` and the full
  `policy` (no source defaults) and, per case, `case_id`, verbatim `prompt`, `source_image` and
  its `source_sha256`. For the verdict gate, `source_image` names a project-local file under
  `data/` or `runs/`. Replace the example's zero digests with the real ones (the plan is
  refused otherwise, `plan_source_digest_mismatch`). The profile must enable the correction
  service with automatic candidate review and disable the generation pipeline (example
  `configs/evaluation/r3-gen-8gb-correction.example.yaml`); other profiles are refused
  (`edit_plan_needs_correction_profile`, `edit_review_mode_not_automatic`,
  `correction_service_disabled`). The in-process store must not be shared with a running
  `correction-serve` on the same database. `job.json` records `record.original_prompt_sha256`,
  `record.source_sha256` and `record.request_id` from the driver's submission.
  A profiled in-process edit also exports `vlm_backend_sharing` at the top level of
  `job.json`. Generation stores the list under `record.vlm_backend_sharing`. Each entry
  identifies the backend, provider, model ID and enabled roles that share it at submission.
  An empty list means no sharing. Older rows and HTTP edit receipts omit this diagnostic.
  It grants no attestation and makes no claim about calls actually made.
  HTTP receipt
  timestamps and durable request digest are null. `timing.json` holds
  each final report's `stage_timings` (editor, `visual_verify`, `identity_verify`, ...). A
  `completed` job is a pass only with its stored automatic disposition and the delivered image
  written as `deliverable.<ext>`; otherwise the case is `evidence_incomplete`. A job paused for a
  person (plan or candidate review) is recorded, never waited on. An edit plan may carry
  `policy.allow_cloud: true` only on a profile with a provider window that grants the edit planner
  (today the decision-412 Haiku primary arm: `claude.escalation.roles.merged_vlm_primary` with its
  declared window, merged step on, `policy.allow_cloud` true) and that enables no hosted surface
  whose provider lacks an adapter and window grant (decisions 526-528, `provider_windows.py`): no
  Gemini or third-party editor route, no `editor.gemini` (set `enabled: false`), no Gemini planner
  member or fallback, no VLM diagnostic; the verifier is `local` or `claude`, and `claude` only when
  the window lists `verification_primary` in its own `granted_roles` (a legacy 412/429/439/451
  window never grants it). Anything else, or a field the gate cannot read, is refused before a
  service starts (`plan_cloud_edit_unsupported`; the failure JSON adds `detail`, one of
  `cloud_policy_off`, `merged_step_off`, `no_window`, `edit_provider_unsupported`,
  `edit_verifier_not_granted`, `hosted_surface_not_ledgered`, `profile_unreadable`). A spent window
  makes the edit verification `window_exhausted`: the case ends `needs_review`, never a pass. The plan
  readers (`register_arm_jobs`, the preflight) check form only. The flag opens no cloud editor and no
  fallback, and `gemini_success_budget` stays 0. A plan with `allow_cloud: false` on the arm profile
  runs as before (the merged step then refuses `claude_setup_refused`, so the arm makes no call).

## Count-set generation (`generate_count_sets.py`)

Generates, reviews and registers the 60-image count-verifier set and the edit sources (R3-COUNT-SET-GEN; commands and options in [scripts/README.md](../README.md)). The plan `configs/evaluation/count-verifier-generation-plan.example.json` (`count-verifier-generation-plan/1`) holds the per-image prompts and seeds, the claim forms and ordered per-case `claim_numerals` records (`value`, exact `quote`) required by `numerals: words` cases; records must match each structural quantity and be consumed exactly once (no spelling table) and the `defaults` (size, chunk size, timeouts, retries, cool-down, GPU index, listener timing, re-seed stride) that the command line can override. The review page skeleton `count_review_page.template.html` is static and offline; the driver fills in the images (relative paths) and the embedded data.

Every claim is a registered `count-verifier-set/3` label (kind and expected total come from the ladder; no grammar reads the text, decisions 576, 577) carrying the case's required, plan-authored `noun_quote` (decision 637: each plan case declares it, the generator never derives it from `entity` or the `{noun}` slot, and every claim must contain it exactly once under NFC), and must quote the case entity as a whole word, so the ladder renders the plan noun for every numeral ("1 cups"; there is no `singular` key). Plan limits: a case whose source count is 0 is total-only. If the user's count leaves a case with no claim (for example a relative-only case whose source is really empty), `--build-set` names the case and asks for a regeneration.

## Method comparison report (`method_comparison_report.py`)

Compares finished driver runs per method (decision 305, R-253); it loads no model and calls
nothing. `--spec` (under `configs/` or `runs/`, example
`configs/evaluation/method-comparison-spec.example.json`) carries the latency target and its
percentile (50 or 95), the small-n threshold and each run folder with its declared `warm` or
`cold` state and optional user labels (`method-comparison-labels/1`, bound to the run id and plan
digest). `--output` is a new folder under `runs/`; it receives `report.json` and `report.md`.

- Groups: method labels, runtime digest, GPU inventory and warm/cold state; generation and
  edit runs never share a prompt set (`prompt_set.flow`). Per group: job counts by class, pass
  and unverified rates, nearest-rank p50/p95 of the passed jobs and of every job that ran
  (a timed-out wall time is a lower bound), the target verdict and the R-218 false-pass rate,
  which is measured only when every automatic pass has a user label.
- Target verdict: `met` only when both populations meet it, `normal_path` (the R-249 path:
  passed jobs, each timed-out job taken as infinitely slow, so a fast failure never lowers it)
  and `all_jobs`; `not_met` when either misses it for every possible timed-out latency;
  `undetermined` otherwise (no passed job, or a timed-out job decides it); `not_comparable` when a
  job never ran (skipped, refused).
- Warnings: `small_n`, `censored_latency`, `gpu_unknown`, `mixed_gpu`, `mixed_state`,
  `job_deadline_differs`, `same_methods_different_config`.
- Refusals (exit 2, one JSON line with `reason`): unequal prompt sets, an unknown driver status, a
  `completed` row without `pipeline_passed: true`, an unfinished or relocated run, conflicting
  method labels for one runtime digest, invalid spec or labels, an existing or out-of-`runs/`
  output. Exit 0 writes the report.
- Per-stage editor, verifier and `identity_verify` (identity-judge) timings are in each
  correction job's hash-bound `FINAL_REPORT` (`stage_timings`), not in this report.

## Evidence rebind helper (`rebind_evidence.py`)

Rewrites one `*_evidence_path` / `*_evidence_sha256` pair in every named profile after a
requalification (`--target PROFILE=COUNT` per profile, all-or-nothing, new report under
`runs/`; `--output-dir OLD NEW COUNT` also redirects HTTP qualification output directories).
Exit 0 rebound, 2 refused with nothing written. Used by
[the batch runbook](../../tasks/R3_GPU_BATCH_RUNBOOK.md); it loads no model.

## Run preflight gate (`preflight_check.py`)

One-job input gate (R-261, R-225): reads one finished job directory (`job.json`, `terminal.json`), the arm files above it (`vlm-arm.json`, `environment.json`), the loaded runtime profile and, only when an asset was dropped, a scratch copy of the knowledge store, and fails before a full run is spent. Arguments: `job_dir`, `--profile` (relative to `--root`), `--config` (`configs/evaluation/r3-preflight.example.yaml`, every field required), `--root`, `--kind auto|generation|edit`. Prints a JSON verdict; exit 0 pass, 1 FAIL, 2 the gate cannot run. It never writes the job directory or the profile and never opens the live store; no model, network or key is used. **S25 (T-AUDIT-GATES G1):** when the loaded profile has `generation_pipeline.retrieval.mode: auto` and the job sent no reference, the `references` check also FAILs `references_zero` unless the record proves a reason listed in the config's required `zero_reference_allowed_reasons` (`no_concept_matched`, `all_references_dropped`; `list_zero_reference_jobs.py` prints the same `zero_reason` per row). A skipped retrieval has no reason and is `retrieval_skipped`, never allowed.

A check passes only when its premise is proven from the record; anything missing, renamed or unclassified is a FAIL with a named reason code, and an unanticipated record shape is `record_unreadable` for that check, not a traceback.

| Check | Proves |
|---|---|
| `references` | Every dropped asset is a deliberate drop the record explains, or one the store proves unusable. A recorded `reference_send` (R3-GEN-REF-DOWNSCALE) must verify (digest, caps, size multiples, one size under `keep_first_size`, numbering 1..N, closed reasons, sent plus left-out equal the trim's assets, and the loaded profile's settings: `reference_send_invalid`); under a profile that declares the block, references sent to a self-hosted generator without one FAIL `reference_send_absent` (a cloud generator, a profile without the block and a text-only job have none). |
| `prompt` | The generator prompt equals the original unless an allowlisted lineage reason says otherwise. An enhancement `fallback` passes only as the plain prompt or as the original plus its recorded roster (see below). An accepted rewrite sent with references passes as `prompt_rewrite_composed` only with the recorded rewrite text (see below). |
| `verifier` | The recorded verifier block (`record.verifier`, written by the generation verifier route: provider, model, route, `calls_dispatched`, `calls_ok`, `arm_id`, `window_decision`, `ledger_calls`) matches the profile; a cloud verifier needs the profile's own window, no refusal and a ledger count covering its reports. |
| `arm_window` | With a primary VLM arm declared, the job is in the arm's job manifest (edit jobs fail closed unless configured not applicable). |
| `route_a` | With `retrieval.concept_selection` declared, `record.concept_selection` parses against `concept_selection_schema.parse_record`, equals the profile and this build's parser and pool contract, sits in the arm's window, counts no fewer calls than its rows and the ledger show, carries only `route_a_accepted_outcomes`, proves each outcome by its relations, picks inside its pool, binds only sent assets of the pick and binds at least `route_a_min_bound_keywords` keywords. Stage off or an edit job: `not_applicable` (and a block that exists there is a FAIL `route_a_unexpected`). |

**Fallback prompt (decisions 439 B, 442).** `allowed_fallback_reasons` (lineage reasons a fallback may pass with) and `plan_file_name` (the plan copy in the arm directory that holds the original text) are required preflight-config values. A `fallback` job passes only when its reason is allowlisted, the job is capped `enhancement_unavailable`, no enhanced prompt exists, and the generator prompt is proven: the original when nothing was sent, or `original + "\n" + roster` where the roster is recomputed by the one `compile_generation_roster` from the recorded `lineage.roster` basis (`generation_prompt_composition.py`) and the original text is the plan case whose UTF-8 SHA-256 equals `original_prompt_sha256`. `prompt.send_references` must be a bool equal to "the roster is non-empty". The roster ids must equal `reference_trim.sent` less the references the send plan left out, in send order (the runtime renumbers the survivors; without a plan record the trim is the roster, also when both are empty); a plan that does not verify against the trim is `prompt_roster_unbound`. The plan's `transmitted` flag (outside its digest) must equal `prompt.send_references` (`prompt_binding_mismatch`, field `reference_send.transmitted`; the references check refuses it as `reference_send_invalid`). References the trim and plan keep but the prompt did not send are `prompt_references_not_sent` (a capped runtime state, not a binding corruption). A retrieval stage with status `off`, `skipped` or `unavailable` holds no trim and binds only an empty roster: the prompt passes as plain (`retrieval_not_run` names the status) and the references check fails the job as `retrieval_skipped` or `retrieval_not_run`. Other codes: `prompt_fallback_reason_not_allowed`, `prompt_fallback_cap_missing`, `prompt_fallback_enhanced_present`, `prompt_roster_unrecorded` (a job from before the roster record), `prompt_roster_invalid`, `prompt_plan_unbound`, `prompt_binding_mismatch`.

**Rewrite sent with references (decision 1071).** An enhanced prompt that differs from the generator prompt passes (outcome `prompt_rewrite_composed`) only when the recorded rewrite text (`prompt.enhanced_prompt_text`, written only under `generation_pipeline.prompt_text_record.enabled: true`) composed with the recorded roster hashes to the generator prompt, and the lineage binds that rewrite: `enhanced_prompt_sha256` and `candidate_prompt_sha256` equal the rewrite's digest, `composed_prompt_sha256` equals the generator digest, and on an untrusted ledger the `same_intent` verdict is `same` with `accepted_by` recorded. A missing, null or different value is `prompt_binding_mismatch`, as is a record without the rewrite text and a bare prompt whose record claims a roster. An accepted rewrite sent without a roster is not yet bound to its lineage digests (known gap). On an untrusted ledger a rewrite whose composed prompt passes the generator's token limit is refused as `roster_over_budget` and the job sends the original prompt with its references; a judge failure is `same_intent_call_failed` or `same_intent_timeout`. A record edited consistently in every field, lineage included, still passes: the record is unsigned.

Route A is an experimental arm ([generation pipeline](../../docs/generation-pipeline.md#route-a-concept-selection-experimental-decisions-439-442)); `route_a_accepted_outcomes` (default policy `picked`, `picked_none`, `pick_ambiguous`, `pool_empty`) and `route_a_min_bound_keywords` (1; 0 disables the floor) are preflight-config values, not source constants.

**Route A record v2 (decision 446).** A version-2 block must equal the profile's `order_policy`, `context_mode`, `context_max_characters`, `missing_context`, `pool_concurrency` and `reply_excerpt_bytes`; a version-1 block (run 439 and earlier) passes only against a profile that orders by the planner and sends no sentence. Every row's `context` is checked: a `sent` row has a payload digest, at most `context_max_characters` characters, a source digest equal to the job's `original_prompt_sha256` (or the enhanced one) and a sentence recomputed from the plan file's text, the recorded keyword span and the limit (a forged offset or digest fails `context_text_mismatch`). The original prompt's text is the plan case `prompt`; the enhanced prompt's text is read from a plan case `enhanced_prompt` that hashes to the job's enhanced digest. The job record keeps only that digest, so when no plan case holds the text a sent `caller_enhanced` row fails `context_enhanced_unverifiable` (fail closed; every committed profile uses `keyword_source: original`, so a real run has no such row). The keyword span itself is code-derived from the planner ledger, which lives in the job store and is not a file the gate reads, so the gate cannot compare it with the ledger's offsets (the span is self-declared; `plan.json` cases carry no requirement spans, and a ledger-reading gate is a follow-up); the policy must match `missing_context` (`context_policy_mismatch`). Ranks must be `1..n` in the order the policy gives, `rank_score` must equal the pool's top score, and a keyword left to `job_cap` must not rank above one that got a call (`cap_spent_out_of_order`).

## pc_r2 measurement harness (`pcr2_measure.py`)

Decisions 450-452, R-261 (intent and cultural accuracy). It judges one frozen set of 20 single-keyword items (15 gated positives, 1 optional, 4 negatives; 8 context-dependent, 17 distinct prompts) with the guard prompts `pc_r1` and `pc_r2`. Gold is the **PM-confirmed** `evaluation-data/r3-a0/kb-keyword-map-v1.json` mirrored in `evaluation-data/r3-pcr2/item-spec-v1.json`, not a user-labelled set; spans are hand-frozen, not planner output. The PM runs it; each paid call needs the user's per-run go (decision 365). Harness profile: [`r3-pcr2-measure.example.yaml`](../../configs/evaluation/r3-pcr2-measure.example.yaml) ([keys](../../configs/README.md#route-a-provider-and-the-pc_r2-measurement-decisions-450-452)). Every command takes `--harness-profile`; those that build a runtime take `--runtime-profile`.

| Command | Cost | What it does |
|---|---|---|
| `manifest` | free, offline | Writes the window-451 job manifest of the item prompts (job hash = sha256 of the prompt bytes, the stage's own envelope hash). |
| `build-items --confirm-live` | free, needs the knowledge GPU | Fetches each item's `concept-pool-v1` pool once and writes the frozen item file; prints its sha256, which the PM pins. Run only after the user says the GPU is free. |
| `smoke --confirm-gpu --items-sha256 H` | free, local Qwen | Judges the same items through a runtime profile whose provider is `local` (the local Qwen role; managed pool stopped afterwards), replaying the frozen pools, and writes a `smoke-<arm>-<UTC>.json`. It checks the adapter end to end; its verdicts are labelled smoke, never the paid arms' evidence. Same GPU signal. |
| `plan --items-sha256 H --max-calls N` | free, offline | Prints the guards a `judge` run would face (provider, window, budget, manifest, ledger room, in-flight, day caps) without a call. |
| `judge --confirm-paid --items-sha256 H --max-calls N` | **paid**, CPU | One arm per run: the arm is the one the runtime profile declares (the context overlay makes `pc_r2`). Refuses unless planned calls <= min(`--max-calls`, `call_budget`), the harness manifest is the very file the runtime arm pins (so the harness window is the manifest's), the manifest is exactly the item prompts (`harness_manifest_is_not_the_item_set`), the window and the profile's day caps (40 in the measurement overlay, decision 453) hold them, no item's job already holds a call and the calls every arm of the profile already holds plus the planned ones stay within `call_budget` (the budget is cumulative across runs and arms). Reads only the frozen item file; the pool digest is job-bound, so the replay rebuilds a validated pool per job id. Writes a create-only journal `runs/r3-pcr2/judge-<arm>-<UTC>.jsonl` (header, then per item a `begin` and a `row` line with its replies, each flushed and fsynced before the next call, then an `end` line) and, at the end, `judge-<arm>-<UTC>.json` (same stem, `status: complete`). `smoke` writes the same pair. |
| `report --items-sha256 H --run A --run B` | free, offline | Per-item verdicts, accuracy over gated items, false picks, false rejects, `reply_failure` codes and reply lengths, and the paired comparison. `--run` takes a run document (`.json`) or a journal (`.jsonl`). Refuses a run of another item file, two runs of one arm, and runs that differ in `kind`, `provider_id`, `model_id` or `window_decision` (`runs_differ_in_<field>`). A journal without a complete `end` line is `status: partial` (finished rows kept, `interrupted_item` named, the rest `not_run`) and is never paired (`paired_refused: a_run_is_partial`); a run is `complete` only if its own rows prove it (rows and `not_run` are the item ids, no overlap, no row outside the item file, a `stop` the rows give; else `journal_end_disagrees_with_rows` or `run_rows_disagree_with_status`), and only two runs that both judged every item are paired (`a_run_stopped_early`, `more_than_two_runs`). A journal is chosen by its `.jsonl` suffix in any case; an unparsable run file is `run_file_is_not_valid_json`. |

Verdicts: `correct`, `tolerated` (the optional item), `false_pick`, `false_reject`, `ambiguous`, `reply_invalid`, `not_judged`. The confirm flags are checked before any file is read; a refusal prints only its closed code (never a prompt, reply or credential). The measurement overlay sets the day caps to 40 calls (host and key; decision 453, window 451 only), so both 20-call `judge` runs may be made on one day; run 439 and every other profile keep their 30/30. The count is the ledger's shared rolling 24 h over every escalation call, whatever its window, role or job, so the two runs need a 24 h window with no other escalation call (any call in it takes room from the 40), and a run-439 profile (30/30) is refused until the 40 measurement calls are older than 24 h. Route A makes no repair call and the profile has no SDK retry, so the 40 planned calls are the 40 booked ones; a refused reply still costs exactly one call. Scripts are outside the mypy scope (`not_run`).

**After a crash or interrupt of `judge`.** The journal keeps every finished row; read it with `report --run <journal>.jsonl` (a torn last line is dropped). The `interrupted_item` of the partial run may hold a booked call whose result is lost. The ledger never deletes or ages a row, so those calls stay counted in window 451 and in the day cap (no refund), and the arm cannot be run again (`a_job_of_this_arm_already_holds_a_call`). A `reserved` or `dispatch_started` row also keeps `in_flight` above zero, and `plan`/`judge` then refuse every later run (`the_ledger_has_no_clean_window`). No tool settles such a row: `ClaudeCallLedger.settle` needs the dead process's commit token, and the existing resume path (`exempt_interrupted_escalation_calls`, used by the pipeline's resume hook) exempts it only from the per-job cap, not from `in_flight`. The harness adds no spend path and no repair tool; the PM records the stranded call id in `tasks/STATUS.md` ("PM decision pending user review") and asks the user whether to accept the loss and how to clear the row. `plan` prints only the closed refusal code; the read-only `ClaudeCallLedger.escalation_counts()` shows `in_flight`, and `scripts/claude_usd_status.py` the USD held.

## Three-verdict judging report (`judging_report.py`, R-261)

CPU-only, offline, no provider call. It writes one static page into a run folder under `runs/`; open it in a browser (no network, no server). Code: `src/image_correction/judging_report.py` (data) and `judging_report_html.py` (page, configurable labels).

```powershell
& $python scripts/r3_e2e/judging_report.py --project-root . --run-dir runs/<run> --profile configs/evaluation/r3-judging-report.example.yaml --hardware l40s --cases <cases.json> --agent-verdicts <agent.json> --user-verdicts <exported-user.json> --output judging.html
```

- **Inputs:** `<case_id>/terminal.json` and an optional `judging-report-cases/1` file. Supply `source_image` and ordered `reference_images` as run-relative paths when they are part of judging. A declared image must be readable inside the run folder.
- **Verdicts:** `judging-agent-verdicts/2` and `judging-user-verdicts/2` bind the run ID, sorted case identities, terminal bytes, and every displayed image's role, position and byte hash. Keep the original run artifacts beside the page during review. V1 verdict files remain readable as `legacy`; the HTML and CLI show the count excluded from R-261. Re-judge the evidence with a v2 page to count those cases.
- The G14 agreement tool (`round_agreement.py`) builds a rubric with terminal paths. Its A0 Part A page exports a v2 digest of the rubric, displayed deliverables and terminal bytes. For new G14 acceptance, rebuild historical rubrics and re-judge with the refreshed page. Historical label files produce diagnostic agreement and an excluded count.
- **Three columns per case:** automatic (`pass` only for a completed job with `pipeline_passed` true and label `passed` or none; `unverified` for `unverified`/`awaiting_review`), PM/agent (visibly distinct, never feeds T1) and user (a form: choose, add a note, press export to download the JSON, import it again to continue). A missing verdict is **pending**, never pass.
- **Tables:** T1-T9 per flow (generation, edit, generate+edit) with the judge-agreement and false-pass counts; a metric is `met` only when every case is judged, the bound holds and the flow has at least `min_jobs_per_flow` cases. Rows labelled `reference_used_as_canvas` (decision 493) are in their own table, outside the main T4.
- **T9** counts each case once when the job record says `needs_review`, records the generation pause `awaiting_selection`, or records any correction pause (`awaiting_plan_review`, `awaiting_route_authorization`, `awaiting_candidate_review`). The `awaiting_review` deliverable label also counts. A case may lack an image. An `unverified` label alone supplies no review evidence. T9 uses the signals in the exported rows and cannot reconstruct earlier manual selection from a completed row without those signals.
- **Profile** supplies the thresholds, minimum job count, gate hardware and latency limits (`r3-judging-report-profile-v1`, every key required). Use `l40s` for the single pre-registered Vast gate run under decisions 505 and 508. Pass the actual hardware key for each run. H200 and 8 GB are report-only in the supplied profile. Keep development cases separate from the gate's pre-registered case set.
- Set `report_locale` to `vi` (the supplied selection) or `en`. When migrating, copy both `report_locale` and the complete `locale_labels` mapping from the example into your report profile. Every included locale must provide all 96 display strings with the specified placeholders, including inactive tables. Unknown selections, incomplete tables and invalid substitutions are refused. To compare languages use a different output name for each page. Original prompts, evidence, scores and verdict files keep their identities.
- **Output:** create-only (`xb`), a name matching `[A-Za-z0-9._-]{1,128}\.html`; the last stdout line is one JSON object (`written` with the digest, or `refused` with a closed reason, exit 2). All text is escaped, the page has exactly two script elements (a JSON data block and one fixed script), no `on*` attributes and a CSP that denies network access. Images are linked by relative path (the page must stay inside the run folder), not embedded.
- **Limits:** the page script is not executed by the CPU tests (no JavaScript runtime in the venv); the export round trip is tested through the Python export and the form state of the HTML. A separate [browser check](../../tasks/archive/closed-20261231/R3_LABELS_1008D.md) verified cross-language JSON import and export using synthetic cases. The driver does not yet write the canvas label into `terminal.json`; until it does, the label comes from the cases file.

## Zero-reference job list (`list_zero_reference_jobs.py`)

Planner retrieval can report `no_concept_matched` from either the versioned `retrieval.keyword_resolution` record (when a successful trusted keyword judge sent at least one request, the bound knowledge reply proves an empty eligible pool for every request, and the final trim has zero sent references and zero drops) or a complete, bound Route-A `concept_selection` (`record_version` `"2"` or `"3"`) proving every requested keyword evaluated cleanly to `picked_none` (with `calls >= 1` and 64-hex `reply_sha256`) or `pool_empty` (`calls: 0`) with integer `calls_ok == calls_dispatched == ledger_calls == sum(row.calls)`, `refusal: null`, `stage_outcome: null`, empty `candidates`/`verification`/`kept`/`sent`/`dropped`, valid canonical `stages.sha256`, matching `stages.job_id`, `service_bundle_sha256: null`, matching `bundle_sha256`, `catalogue_unselected == requested`, and matching `catalogue_selection`. Any deviation (`reply_invalid`, `job_cap`, `pick_ambiguous`, `pool_unavailable`, `picked`, `refusal`, `stage_outcome`, unreadable `ledger_calls`, partial selection, tampered `stages`, non-null `failure`, untrusted ledger, or missing proof) stays `reason_unrecorded` or `retrieval_failed:<code>`. Old planner records without the block still report `reason_unrecorded`. Preflight and the previous-job gate apply their configured allowlists to the same reason. [Record contract](../../docs/generation-pipeline.md#zero-reference-retrieval-evidence-s25-r-261-r-267)

CPU-only, read-only and offline: `python scripts/r3_e2e/list_zero_reference_jobs.py --project-root . runs/<run directory>` prints one JSON document with every job under the run directory (case, state, retrieval status, reference count, `cause` = `retrieval_skipped` / `no_reference_sent` / `has_references` (a positive integer count) / `references_unrecorded` (missing, not an integer or negative; listed for a rerun), the route-A outcome counts and `capped_keywords`, and `excluded_reasons`: the distinct reasons of the job record's `retrieval.excluded` (decision 538; only the closed set `negated`, `removed`, `count_zero`, `count_unproven`, `negation_scope_unproven`, `query_unsupported`, `keyword_limit_exceeded` is echoed, any other value is `unknown`), diagnostic only, never a zero-reference reason; the S25 gate repeats them in its `references_zero` detail and still refuses the job), `latest_attempt` and `rerun_cases`, the cases whose latest attempt sent no reference. It reads `job.json` strictly and bounded (16 MiB, 10,000 jobs), never through a link, refuses the bare `runs` root and a path outside the project (exit 2), and starts nothing. It decides no rerun. A rerun is a new run directory with a new run id: the service issues a fresh `gen-<24 hex>` job id per submission and the idempotency key is `<run_id>-<case_id>`, so the old job's ledger rows stay under the old id (a same-id job would be skipped as `resumed_job`) while the arm manifest, which admits by mode and original-prompt digest, still admits the case.

## Test UI (`test_ui_serve.py`, R-267, decision 542)

A loopback page to try the three flows by hand against services that are **already running** (it starts no model or service): generation (prompt in), edit (upload and prompt) and generate-then-edit (the edit takes the just-generated image, re-hashed against the report). Package `src/image_correction/test_ui/`, config `configs/evaluation/r3-test-ui.example.yaml` (every field required; its header comment lists the guards).

```
python scripts/r3_e2e/test_ui_serve.py --project-root . --config configs/evaluation/r3-test-ui.example.yaml serve --confirm-live
python scripts/r3_e2e/test_ui_serve.py --project-root . --config configs/evaluation/r3-test-ui.example.yaml export-labels --run-id <stage run id>
```

**Start recipe (8 GB laptop, nothing is started by the UI; every command below is `not_run` in this repository, no model was loaded to write it).** One `correction-serve` per leg, each on the runtime profile its catalog entry names, because the client refuses a service whose reported profile digest (`GET /v1/service-info`, `config_sha256`) is not that profile's (`server_profile_mismatch`) and the generation pipeline must be on for the generation leg and off for the edit leg. Use the project `.venv` and set nothing else.

1. **Edit only, no local copy (entry `local-8gb-edit`).** Terminal 1: `image-correction correction-serve --project-root . --config configs/evaluation/r3-gen-8gb-correction.example.yaml` (listener `127.0.0.1:8070`, the endpoint of `r3-edit-8gb-correction-client.example.yaml`). Needs the FLUX.2 Klein images-edit weights and a current FLUX qualification report under `runs/` (the tracked paths hold all-zero digests, so the service refuses until you re-qualify; see `configs/evaluation/r3-gen-8gb.example.yaml`). Terminal 2: the `serve` command above, open `http://127.0.0.1:8765`.
2. **Generation (entries `local-8gb`, `haiku-primary-arm`).** Make `configs/evaluation/r3-gen-8gb-correction.local.yaml` (ignored by Git; for the Haiku entry `r3-test-ui-haiku-gen.local.yaml`) by copying the tracked `r3-gen-8gb-correction.example.yaml` and flipping exactly what its header lists: the flux2-klein `images_generations.mode`, `generation_pipeline.enabled: true`, the flux2-klein client `request.mode`, plus the three `admission.prompt_text_hold_*` keys. Start `correction-serve` on it (port 8070, the endpoint of `r3-gen-8gb-correction-client.example.yaml`).

   The local Haiku profile must also state `claude.escalation.named_primary_roles.edit_call_demand`. This profile corrects after a generation, and the correction can call Claude; without the value every generation is refused with `paid_window_not_granted`. Or set `generation_pipeline.correction.mode: "off"`. Write the value into the local file, not into the overlay `c11-haiku-laptop-3-gen.example.yaml`, whose bytes are pinned. State the most calls one edit may need per role (example values; [keys](../../configs/README.md#claude-window-share)):

   ```yaml
   claude:
     escalation:
       named_primary_roles:
         edit_call_demand: {planner: 1, audit: 0, verification: 2, reader: 2, prompt_enhancement_primary: 1, reference_verify_primary: 2, concept_select_primary: 0}
   ```

3. **Generate-then-edit and the edit leg of those entries.** A second service on port 8071: copy the tracked profile to `configs/evaluation/r3-edit-8gb-correction.local.yaml` (Haiku: `r3-test-ui-haiku-edit.local.yaml`) with `generation_pipeline.enabled` left `false`, `correction.service.port: 8071` and its own `generation_pipeline.store.database_path` and `correction.store.database_path` (two services must not share a sqlite job store). Start a second `correction-serve` on it; its client is `r3-edit-8gb-correction-8071-client.example.yaml`. Both services share the host GPU lease directory and unload when idle, so on 8 GB they take turns; that the two coexist without a VRAM clash is **unproven**.
4. **Remote GPU host through an SSH tunnel.** Run the same `correction-serve` commands on the host (the services keep their loopback bind) and forward the two ports: `ssh -N -L 8070:127.0.0.1:8070 -L 8071:127.0.0.1:8071 <host>`. The tunnel is the encrypted channel, but the receiver-checked service key stays required (decision 265): put the key file in `.secrets/` as a direct child, name it in the client configs (`api_key_file`) and in the host profile's `inbound_api_key_file`. The paid window of a Claude entry is read from the ledger **on this machine**, so a remote host's ledger is unreadable and its paid runs are refused (fail closed).
5. **Check.** `serve` prints one JSON line per catalog entry (`ready` true, or a fixed `reason`: `local_profile_missing`, `runtime_profile_invalid`, `generation_pipeline_disabled`, `generation_default_cloud_off` (the entry allows cloud, the profile has no Gemini generator and its `admission.default_allow_cloud` is false: the plan case then carries `allow_cloud: null` only when the profile default is cloud, so the leg is refused instead of running without the entry's Claude permission), `correction_service_disabled`, `edit_plan_needs_correction_profile`, `edit_review_mode_not_automatic`, `client_config_invalid`, `paid_surface_unclassifiable`); `GET /api/profiles` returns the same as `ready` and `unready_reason`, and a start on an entry that is not ready is refused with that code. Readiness reads the profile files only: it does not prove a service is up or qualified.

- **Runs** reuse `run_generation_e2e.py`, one case per run. In generate-then-edit, the uploaded-image edit path takes the verified generation output after re-hashing it and uses the separately entered edit instruction. The page shows each stage's delivered image, status and evidence. The edit HTTP client checks the served runtime profile digest on startup and records both digests in the case environment.
- **Details.** Generation shows the owner-only, memory-held prompts and planner list, plus the selected raw candidate's verifier rows, new issues, reference evidence and timings. The UI copies held text once into `runs/test-ui/prompt-texts/<stage run id>/<case id>.json` under schema `r3-test-ui-prompt-text/2`. It joins the copy only to the same job. Local `/1` sidecars remain readable. Label export excludes the sidecar. Deploy the generation server and UI together for HTTP details `/2`. Update existing local generation profiles with both required `admission.verdict_*` values from the current example.
- **Edit details.** Uploaded-image edit and the edit leg of the chained flow display the existing hash-checked correction verdict, per-requirement checks, preservation and timings when available. The page labels the full planner list, new issues, rewritten prompt and references as unavailable on edit stages.
- **Reference pictures (R-267, decisions 1087, 1088):** an edit or generate-then-edit run of a catalog entry with `max_reference_images` above 0 takes up to that many pictures, each with an optional label (`references: [{image_base64, label}]` on `POST /api/runs`; the page draws thumbnails). The catalog states `max_reference_bytes`, `max_reference_pixels`, `max_reference_label_characters` and `accepted_image_media_types` (which also limits the source upload), and per entry `reference_cloud_comparison` (the page then says that the pictures also go to the cloud judge; it needs `allow_cloud`); all are required, and `max_request_bytes` must hold the base64 bodies. A picture given twice (or equal to the source), an animation, or a type, size or label outside these values is refused. Files are written create-only to `runs/test-ui/uploads/<run id>/`, the run record lists each input's role, SHA-256, type, size and label (never a prompt), a start that fails removes what it wrote, and `GET /api/runs/<id>/inputs/<source|reference>/<index>` serves only a recorded file whose bytes still match. A text-to-image run takes none. Only an entry with `edit_route: pipeline` sends them; with `correction` such a run is refused (`references_not_supported`). The tracked entries keep `max_reference_images: 0`.
- **Restore control (decisions 1211, 1212):** both forms that start an edit offer "Keep the unchanged parts of the source": no choice (the profile decides), on or off. `POST /api/runs` takes it as the optional boolean `keep_unchanged` and passes it on both edit routes (`policy.keep_unchanged` or the generation field `keep_unchanged`); the run record keeps it. The edit stage then shows what was applied, who decided and the restored share. A profile that sets `request_override: refuse` on any route of its chain (`restore_choice_refused` in `GET /api/profiles`) refuses an on or off with `keep_unchanged_override_refused` before anything runs. [Semantics](../../docs/note/T58-keep-unchanged.md#per-request-choice)
- **Edit route (`edit_route`, required per entry):** `correction` sends the edit to the correction service with `edit_provider_profile_id` and `edit_policy`, as before (all tracked entries). `pipeline` sends it, and the edit stage of generate-then-edit, to the generation pipeline as the laptop round does: the source as `input_image`, the pictures as `user_references` with their labels, the image bytes source first, and one result. Such an entry states the same runtime profile and client configuration for both legs and `null` for `edit_provider_profile_id` and `edit_policy` (the runtime's `generation_pipeline.correction` decides them). It is not ready when that runtime has the pipeline off (`generation_pipeline_disabled`), no `correction.mode: after_generation` (`edit_needs_after_generation`) or a lower `max_reference_images` (`reference_limit_above_runtime`). The edit's plan record names every sent image by project path and SHA-256 and holds the prompt's SHA-256, never its text; a file that changed since the upload is not sent (`source_digest_mismatch`). A plan file for the command line cannot carry images (`plan_request_images_unsupported`).
- **Guards:** loopback bind, Host and Origin allow-lists (421/403), per-process `X-UI-Token` (constant-time compare) and JSON content type on every state change, `Sec-Fetch-Site` same-origin, request-body limit, CSP nonce, no CORS or docs. Ids and upload paths are checked by grammar and containment under `runs/test-ui`. Runs beyond `max_concurrent_runs` get 429; shutdown cancels the remote jobs, closes the clients and leaves no task.
- **Paid profiles:** a profile with `paid` set runs only after `POST /api/paid-gate` issued a single-use token (bound to the profile and call count, valid for `confirm_token_lifetime_seconds`). The ledger window is read on the service host at issue and again at spend; an unreadable, unbounded or ungranted (`window_decision: null`) window is refused. The shipped `haiku-primary-arm` entry has no window granted and its local runtime profiles are not shipped: the user grants both before use. Which providers a run can spend through is **derived from the loaded runtime profile** (an enabled Claude role, a declared primary arm, an enabled Gemini block or generator, a cloud planner member; the escalation roles and the Gemini editor only when the plan sets `allow_cloud`), never from the entry's own `paid` block: a start whose derived providers the `paid` block does not name is refused (`paid_surface_undeclared`), and an entry that requests cloud must declare `paid` at load. `paid.calls_per_run` states one value for each flow of the entry and has no ceiling in source; a run whose quote is higher is refused (`paid_allowance_too_low`).
- **Quote (decision 1088):** the confirmation shows the calls this run may use, the calls left of the [window share](../../configs/README.md#claude-window-share) and its cap, of the whole window, and of its smallest role. They are read from the ledger without reserving. A generation's quote is derived from the runtime profile's per-job call limits, a pipeline edit's is its `edit_call_demand`, and generate-then-edit adds both (each times the attempts of one call). With `generation_pipeline.correction.mode: after_generation` a generation also counts the correction it can go on to: the `audit`, `verification` and `reader` values of `edit_call_demand`, for each of these roles that the profile enables. A Claude SAM concept route adds its `concept_max_calls_per_job` to each correction. A generation whose correction can call Claude on a profile without `edit_call_demand` is refused (`paid_window_not_granted`). A quote the share, the window or a role cannot cover is refused before the confirmation. The ledger still decides at each call: when another process fills the share later, the run ends as not passed with the refusing stage's code (for the planner `claude_budget_exhausted`). Calls of a Claude text reader (OCR) are not in the quote, because no profile value states them per run; the share still counts and caps them, and the page says so for an entry that sets `ocr_service_profile`.
- **Text reader owner:** the OCR service books its Claude calls through its own `owner_profile`. When the runtime profile declares a window share and lists the `claude` text reader, the entry's `ocr_service_profile` must name the OCR service's profile, and its `owner_profile` must be this runtime profile. Otherwise the entry is not ready (`ocr_owner_unknown`, `ocr_service_profile_invalid`, `ocr_owner_other_profile`), because those calls would be untagged and outside the cap. In every other case the key is `null` (`ocr_service_profile_unused`).
- **Labels (4A):** the newest create-only label under `runs/test-ui/labels/` binds the case and the UI's ordered stage images. `export-labels` rechecks the labeled bytes and writes `judging-ui-verdicts/2` for CLI judging-report import. Historical labels retain the legacy schema on export and are excluded from acceptance.
- **Result vs lifecycle (R-267):** a run's `state` (`running`, `completed`, `failed`, `cancelled`, `interrupted`) says only whether the run machinery finished; it is never the verdict. `GET /api/runs` and `/api/runs/<id>` add `outcome` and a one-line `summary`, computed once on the server by `src/image_correction/test_ui/outcome.py` (the page prints the tokens and holds no copy of the rule) from each stage's own record: the deliverable label the service returned (`passed`, `unverified`, `not_met`, `not_edited`, `awaiting_review`, the shared `deliverable_label.py` vocabulary) and the stage's `passed` flag. Absent label (a legacy record, or a service that returned none): the `passed` flag alone decides, true reads `passed`, false reads `not_passed` (the flag is the backend's derivation from a completed status, `pipeline_passed` and the delivered digest). A label the service returned that is not a lower-case token is stored as `unrecognised`, never as absent. A pass needs the flag and the `passed` label (or no label at all, above); a label outside the vocabulary (including `unrecognised`), a label that contradicts the flag (a `passed` label with `passed` false, or the reverse) and a legacy record without the flag read `unknown`, never a pass. A flow that did not complete keeps its lifecycle word; a skipped stage reads `not_run` and the flow outcome is the last stage that ran (generate-then-edit with a non-pass generation shows the generation label and "edit not run (generation not passed)"). Each stage also shows the label, the reason codes, the service status and the seed of the delivered candidate; an image is captioned DELIVERED only when its stage outcome is `passed`, otherwise "returned by the service, NOT a pass (<outcome>)". n and seed are not form fields (R-267: profiles are chosen from the dropdown, no free parameter editing); they come from the runtime profile and the seed used is shown.
- **Launcher (`test_ui_launch.py`, config `configs/evaluation/r3-test-ui-launch.example.yaml`, contract `r3-test-ui-launch/1`, every field required):** the one command for the start recipe above. `up` refuses unless every watched port (the services' own plus `sample.ports`, 8080 VLM and 8090 SAM) is free, the GPU holds at most `gates.max_gpu_used_mib` (skipped when `sample.gpu_command` is null) and at least `gates.min_free_ram_mb` MiB of RAM is free; it then starts the services in profile order (flux-editor 8101, correction-gen 8070, correction-edit 8071, test-ui 8765), records each PID and its process creation time inside the spawn call in `<log_dir>/state.json` (schema `r3-test-ui-launch-state/1`, checked on every read and against the profile's names and ports), waits for each `health_url` (loopback only, `health_timeout_seconds`) and, on any failure, stops what it started. Each service states `environment` (`{}` or some of `PYTHONHASHSEED`, `CUDA_VISIBLE_DEVICES`, `CUDA_DEVICE_ORDER`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS` with a plain token or comma list; any other name is refused, so no key or path can be set from a profile) and `ready_probe` (`null`, or `command` plus `timeout_seconds`): a one-shot step run after the service is healthy and before the next one, recorded in the state file, that must exit 0 in time (`ready_probe_failed`, `ready_probe_timeout`). `concept_pool_ready.py` is the probe of the knowledge service: it asks the runtime profile's concept pool for `--text` every `--poll-seconds` for at most `--wait-seconds`, waits only while the catalogue is unusable or the answer times out, and stops at once on any other answer. `sample` writes one JSONL row per `sample.interval_seconds` (VRAM, free RAM, which watched ports listen) and `sample-summary.json`, to see whether the managed 8080/8090 servers start on demand. `down` stops the recorded services in reverse order, each only while its PID still has the recorded creation time (Windows `GetProcessTimes`, Linux `/proc/<pid>/stat` field 22; a reused PID is reported `pid_reused` and never signalled), by `taskkill /T /F` (bounded by `stop_command_timeout_seconds`, success judged by the process being gone) or by POSIX process-group TERM then KILL after `stop_grace_seconds` (`stop_poll_seconds` is the wait interval). When the leader is already gone, `down` signals nothing, because a PID or group number cannot be proven ours any more: the entry reports `leader_gone`, counts as a failed stop (exit 2) and is listed in `leader_gone_survivors_possible`, and members of its group may still hold ports (the port check reports them). Only the `up` cleanup, which is the leader's own parent, still signals the group of a leader that already exited. A failing stop is reported and does not skip the others; a stopped entry is marked in the state file, so a second `down` stops nothing. It reports ports still listening and the GPU memory still in use (exit 2 when a stop failed or a port stays busy). An `up` state file written before this format is refused (`state_invalid`). Logs go to `runs/test-ui-launch/<stamp>/`; every command path must stay inside the project root and never in `.secrets`. A missing `*.local.yaml` profile refuses `up` before anything starts. Usage (`not_run` against real services; CPU tests use a labelled host double):

```
python scripts/r3_e2e/test_ui_launch.py --project-root . --config configs/evaluation/r3-test-ui-launch.example.yaml up
python scripts/r3_e2e/test_ui_launch.py --project-root . --config configs/evaluation/r3-test-ui-launch.example.yaml sample --log-dir <log_dir of up> --duration-seconds 120
python scripts/r3_e2e/test_ui_launch.py --project-root . --config configs/evaluation/r3-test-ui-launch.example.yaml down --log-dir <log_dir of up>
```

- **Limits:** the CPU tests execute only the label and restore parts of the page script (Node.js, a labelled element double); no live service, paid call or GPU was used to build it (`not_run`). The generation runtime profile must have `generation_pipeline.enabled: true` (tracked examples keep it false, so use a local copy, step 2). A run record still `running` after a UI crash is marked `interrupted` (`ui_interrupted`) the next time the page starts and holds its port (a second `serve` that fails to bind leaves the live page's records alone); its services' jobs are not cancelled by that. Mask input is out of scope of this page.
### Round flow on the page

The laptop round's own flow with typed prompts (decisions 1087, 1088): the [Test UI](#test-ui-test_ui_servepy-r-267-decision-542) above on a [window share](../../docs/note/R3-window-share.md), one service on port 8070 for all three flows. `not_run` against live services.

**Rules**
- Never open the page during a round job: the round runner counts every new ledger row as that job's call.
- Run round jobs only through the round profile, never through the web profile.
- A changed `share_id` or `max_calls` restarts or widens the share's count: it needs the user's approval.

**Files** (all ignored by Git; `configs/evaluation/`)

| Local file | Copy of | What to set |
|---|---|---|
| `fullon-ui.local.yaml` | the round's `fullon-edit.local.yaml` | every key of [`overlays/fullon-ui.example.yaml`](../../configs/overlays/fullon-ui.example.yaml), with `edit_call_demand` covering the most calls of each role over the edit job and its correction; a `claude.escalation.budget.usd.monthly_credit_usd` entry for the month of the run; leave `claude.ledger` path, window and ceilings unchanged |
| `fullon-embedding.local.yaml` | the round's embedding profile (same name) | nothing |
| `r3-test-ui-fullon.local.yaml` | `r3-test-ui-fullon.example.yaml` | `paid.calls_per_run` (below) |
| `r3-test-ui-launch-fullon.local.yaml` | `r3-test-ui-launch-fullon.example.yaml` | nothing |

`paid.window_decision` (`1062`) must equal the profile's `named_primary_roles.authorizing_decision`. The pinned job manifest, the key files under `.secrets/` and current FLUX evidence are the round's; check the new profile with `scripts/check_evidence_composition.py --project-root . configs/evaluation/fullon-ui.local.yaml`. The output must show `listener flux2-klein OK` with `+http` and `route flux2-klein-images-edit OK`; unrelated checks can fail and make the command exit 1. The checker does not compare `window_decision`.

**`calls_per_run`.** Print the two inputs (`PYTHONPATH=src`):

```
python -c "from image_correction.config import load_runtime_settings as load; s = load('configs/evaluation/fullon-ui.local.yaml', '.').settings; print(s.named_generation_call_demand(candidates=1), s.claude.escalation.named_primary_roles.edit_call_demand)"
```

`edit` = the sum of `edit_call_demand`; `generation` = the sum of the first figure plus `audit`, `verification` and `reader` of `edit_call_demand`; `generate_edit` = both added. A lower value refuses every run (`paid_allowance_too_low`).

**Start and stop.** The launcher passes your shell's environment on and can set no cache or offline variable from the profile, so first set in the shell `HF_HOME`, `HF_HUB_CACHE`, `HF_XET_CACHE`, `TORCH_HOME`, `XDG_CACHE_HOME`, `CUDA_CACHE_PATH`, `PYTHONPYCACHEPREFIX`, `TRITON_CACHE_DIR`, `TORCHINDUCTOR_CACHE_DIR`, `HOME`, `USERPROFILE`, `APPDATA` and `LOCALAPPDATA` to absolute paths inside the project (for example, `HF_HOME` to the project's `.cache/huggingface`); also set `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `DIFFUSERS_OFFLINE=1` and `PYTHONUTF8=1`.

```
python scripts/r3_e2e/test_ui_launch.py --project-root . --config configs/evaluation/r3-test-ui-launch-fullon.local.yaml up
python scripts/r3_e2e/test_ui_launch.py --project-root . --config configs/evaluation/r3-test-ui-launch-fullon.local.yaml down --log-dir <log_dir of up>
```

Then open `http://127.0.0.1:8765`. `up` can take many minutes (start limits are in the launch file).

**Confirmation.** Each paid run shows the calls it may use, the share left and its cap, the window left and its cap, and the smallest role left; with reference pictures it says they also go to the cloud judge ([quote rules](#test-ui-test_ui_servepy-r-267-decision-542)).

## Named-window edit CLI (decisions 798, 799)

Use `register_named_edit_jobs.py --project-root . --draft-profile <profile> --template <edit-template> --bound-plan <new-plan>` to create the manifest at the draft's configured path and a source-bound FLUX plan. Supply the reported manifest SHA-256 in the evaluation-local runtime profile. Start with one approved case and reconcile weighted reservation states before proceeding. The named run uses both profile approval pins and takes no `--source-approval` argument.

Before starting external peers, run `run_generation_e2e.py --project-root . --config <profile> --plan <bound-plan> --check-named-edit-slots`. It checks the approved sources and reads the planner slot in the configured ledger. A held slot returns `named_edit_slot_already_reserved`. A new run ID provides no additional slot. The live driver also runs the check, and the ledger enforces it atomically at reservation. Job, terminal and summary records can carry bounded `provider_failures` from the owned evidence. HTTP clients can request the same projection with `?version=2&diagnostics=1` on job details.

The FLUX run can export a frozen plan under the configured diagnostic directory. The PM prepares a reviewed intake index using the Codex renderer receipt, candidate PNG and that frozen plan. Run `verify_codex_edits.py --project-root . --config <profile> register --reviewed-index <draft> --output-index <new-index>`. After a paid-run go, use `verify --index <index> --index-sha256 <reported-pin> --case-id <case> --confirm-live` under the same command and profile. Each diagnostic is create-only. See [the named edit file contracts](../../contracts/named-edit-evaluation.md).

