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

## Generation driver (`run_generation_e2e.py`)

Live harness for the final 8 GB batch: starts the real generation service in this
process from a validated profile (`--config`), submits each case of a plan file
(`--plan`, example `configs/evaluation/r3-e2e-generation-plan.example.json`) once and
in order, and writes one evidence folder per case under `runs/<output_root>/<run-id>/`.
Run it only through [the batch runbook](../../tasks/R3_GPU_BATCH_RUNBOOK.md); it needs
`--confirm-live` and the project `.venv`.

- Plan: closed JSON keys, no source defaults (`output_root` under `runs/`, per-job and
  run deadlines, cancel grace, poll interval, inter-job cooldown, `gemini_success_budget`,
  and the cases with `case_id`, verbatim `prompt`, `n`, `generator_id`, `seed`,
  `allow_cloud`; `null` = the profile's `admission.default_allow_cloud`). A cloud-capable case must name `n`.
- Evidence per case: `job.json`, `terminal.json` (state, caps, result, candidate files),
  `timing.json` (VLM load, GPU wait, rewrite call; decision 250b), `calls.json` (Gemini
  and Claude counts), `candidates/`, `deliverable.<ext>`. Per run: `environment.json`,
  `plan.json`, `run-summary.json`. `environment.json` `methods` names the profile's
  speed-versus-certainty method labels (`method_comparison.METHOD_SETTINGS`, decision 305), read
  from the validated `--config`.
- `run-summary.json` `claude.before.usd` and `claude.after.usd` report the Claude month-to-date USD, today's allowance and the remaining credit (decision 297c); `unreadable` (error type only) when the ledger read fails.
- The script never repeats a submission (HTTP mode: the client may re-send a call with the same
  idempotency key after a transport error or 429/5xx; the service deduplicates). Gemini successes (provider response ids) count against the
  budget; failures do not. A case that could overspend is skipped; an overspend stops the
  run. A job that ignores the deadline cancel stops the run.
- Planner attribution (R3-HAIKU-ESCALATION): each row and `terminal.json` carry the job's `planner_attribution`; `run-summary.json` has a `planner_attribution` block (`jobs_total`, `unattributed`, `by_provider`, `untrusted_total`, `untrusted_by_cause`, `untrusted_by_reason`) that reconciles with the rows. Cause classes `model` / `prompt_or_system` / `unclassified` come from the single table described in [generation-pipeline.md](../../docs/generation-pipeline.md).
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
  its `source_sha256`; replace the example's zero digests with the real ones (the plan is
  refused otherwise, `plan_source_digest_mismatch`). The profile must enable the correction
  service with automatic candidate review and disable the generation pipeline (example
  `configs/evaluation/r3-gen-8gb-correction.example.yaml`); other profiles are refused
  (`edit_plan_needs_correction_profile`, `edit_review_mode_not_automatic`,
  `correction_service_disabled`). The in-process store must not be shared with a running
  `correction-serve` on the same database. Evidence uses the same folders; `timing.json` holds
  each final report's `stage_timings` (editor, `visual_verify`, `identity_verify`, ...). A
  `completed` job is a pass only with its stored automatic disposition and the delivered image
  written as `deliverable.<ext>`; otherwise the case is `evidence_incomplete`. A job paused for a
  person (plan or candidate review) is recorded, never waited on.

## Count-set generation (`generate_count_sets.py`)

Generates, reviews and registers the 60-image count-verifier set and the edit sources (R3-COUNT-SET-GEN; commands and options in [scripts/README.md](../README.md)). The plan `configs/evaluation/count-verifier-generation-plan.example.json` (`count-verifier-generation-plan/1`) holds the per-image prompts and seeds, the per-language claim forms and the `defaults` (size, chunk size, timeouts, retries, cool-down, GPU index, listener timing, re-seed stride) that the command line can override. The review page skeleton `count_review_page.template.html` is static and offline; the driver fills in the images (relative paths) and the embedded data.

English cases may carry a `singular` noun used for the numeral 1 ("1 cup", "add 1 more cup"); the production grammar reads those forms, and other languages keep the plan noun. Plan limits: totals read only for ASCII nouns (production `attested_total`), so Japanese and non-ASCII nouns (cốc, Äpfel) are relative-only cases, and a case whose source count is 0 is total-only. If the user's count leaves a case with no claim (for example a relative-only case whose source is really empty), `--build-set` names the case and asks for a regeneration.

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
