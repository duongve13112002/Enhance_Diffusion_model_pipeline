# R3-E2E collector and generator task

## Task brief

- **Task name / responsible role:** decisions 182/200, AI engineer; requested Codex Sol/high effort. No subagents or skills required; actual session model metadata was not independently inspected.
- **Difficulty / effort reason:** high-risk provenance, spend and lifecycle boundaries. Existing Gemini pre-mortem was read before implementation; no new delegation.
- **Objective:** official-API licence-aware quarantine collector, budgeted Claude/user review and approved-hash promotion; backend-neutral production Images Generations runner, initially Qwen-Image-2.1.
- **Current status:** READY FOR INDEPENDENT REVIEW, CPU/source only. Not release/GPU/provider/quality acceptance.
- **What was already done:** implementation, 174 focused tests, self-review, six targeted mutants, real CLI dry-runs and docs.
- **Scope:** four new scripts, example YAML, two focused test modules, scripts README, this task, research note/index, implementation notes and lesson entries. Shared runtime source/dependencies/PM-owned files/instruction files untouched.
- **Expected output / acceptance:** bounded official acquisition with trustworthy licence attribution; no unreviewed references; exact generation identity/policy receipts; complete config audit, catalogue coverage and labelled evidence.
- **Constraints/security:** no network/GPU/model/provider calls, credential inspection, installs or Git writes. Canonical venv read-only; source/temp/cache under worktree; one CPU test command at a time, -n 0; no background owner remains.
- **What must not be repeated:** historical/full/GPU qualification, unchanged mutants, failed broad API assumptions or FLUX blank-canvas substitution.

### Research required before code

Commons/Openverse shapes and rights; installed script/client invocation and precision/lease ownership; all 28 pre-mortem attacks (brief said 25). Offline fallback was explicitly authorized; unverified upstream fields stay assumptions.

### Configuration impact (completed before first runtime edit)

Script-local Pydantic schemas in `scripts/r3_e2e/tool_config.py`; explicit example
`configs/evaluation/r3-e2e-collector.example.yaml`. Official HTTPS endpoints/contact,
quotas/pages/bytes/pixels/licences/timeouts/retries/backoff/pacing, network opt-in,
private quarantine/approved/generated paths, review records/profile/model/batch/calls,
and generation profile/seeds/steps/guidance/geometry/device. Decision 200 replaced
FLUX with the existing Images Generations client and added quarantine/review/promotion.
Model artifact identity/format, precision, GPU topology/leases, RAM/VRAM budgets,
concurrency, transport deadlines, negative prompt, encoding and lifecycle remain
validated by existing selected runtime profiles/services; this task adds no model
loader/cache/provider settings or hidden material inference defaults. APIs are
anonymous only. Endpoint values are safety assertions, not arbitrary deployment URLs.

## Completion report

- **Implemented:** strict canonical licence/deed reconciliation and attribution; duplicate/nonfinite JSON refusal; metadata policy refusal; checked public HTTPS socket with no redirects/proxies; bounded bytes/pixels/pages/retries/pacing; fresh metadata-free PNG; raw/stored hashes and optional remote SHA1; atomic directory publication and verified deduplicated cache.
- **Decision 200:** quarantine never authorizes use. Claude verification batches preflight entire spend and reuse shared durable ledger; flags/uncertainty become needs_user; manual label manifest works with existing page. Promotion checks hashes and publishes approved image/provenance/review together.
- **Generator:** uses production generation client only; listener owns model/precision/leases. Explicit seeds/settings; receipt identity/request/policy, geometry and output-hash checks; create-only run with preserved partial results and owned client close. No FLUX inpainting.
- **Risks:** all upstream API shapes remain unverified. Openverse fetches narrowed to Wikimedia-origin uploads. Unknown terms/categories/HTTP-date Retry-After refuse; safe-source quota can fail. OS resolver time is outside socket deadline. Stale lock/staging requires PM inspection; no lock stealing or historical deletion. Content review accuracy and model quality are unqualified.

### Research evidence

| Question | Source/version actually inspected | Raw/summary | Finding | Evidence class |
|---|---|---|---|---|
| Rights/API fields | N003, N014 and user brief | Raw | Notes cover provenance, not these API fields. Brief supplies field names; fixtures use only those shapes. Endpoint/pagination/source/usage-term/SHA1 forms unverified upstream. | documented local policy; external API assumption |
| API primary entrypoints | Research note links to MediaWiki Imageinfo/CommonsMetadata and Openverse API | Not accessed | No network permitted; links are future PM verification, never evidence of access. | unverified |
| Generation invocation | image_generation.py, image_generation_client.py, scripts/qwen21_generation_smoke.py; base 1173d30 | Raw | normalize_generation and AsyncImageGenerationClient return validated request/identity/images. Transport starts no service/model. | source-verified |
| Precision/lifecycle | resources.py, editor_service.py, editor_process.py, gpu_lease.py, flux2_editor.py; base 1173d30 | Raw | Existing ownership is reused. Base resources.py has no TF32 scope; later precision work is not imported or reimplemented. Listener owns Qwen compute/precision/cleanup. | source-verified |
| Claude review/budget | claude_client.py, claude_call_ledger.py, claude_runtime.py, claude_schema.py, claude_vlm_smoke.py | Raw | Verification admits image batches; prepare and complete schema/identity checks; durable reserve/adispatch; read-only preflight counts pending/ambiguous/error-held spend. | source-verified |
| External calls/classes | Python 3.12 socket/ssl/http.client source; Pillow 12.3.0 Image/ImageOps source; Pydantic 2.13.5 metadata | Raw/source | Checked IP socket retains hostname SNI; read1/close; image verify/reopen/orientation/fresh PNG; strict validators. Installed versions/origin in static report. | source-verified and synthetic experiments |
| Pre-mortem | .tmp/pm-input/r3-e2e-collector-premortem-gemini-20261008.md | Raw | 28 attacks; table below maps every one. Generic PD aliases refused under stricter brief. Crash remnants fail closed. GEN-02 checks selected service lease profile with doubles, not actual live contention. | documented; CPU contract evidence |

### Configuration audit

All rows use `configs/evaluation/r3-e2e-collector.example.yaml`; the test prefix is
`tests/unit/test_r3_e2e_collector.py::test_`. Every field has an override/refusal
parameter; official-endpoint non-default overrides are deliberately refused.
Applied transport/geometry/batching/spend/path tests supplement schema parameters.

| Operational value | Configuration path | Validation | Example/profile | Non-default override and refusal test parameters | Literal class |
|---|---|---|---|---|---|
| collector.commons_endpoint | collector.commons_endpoint | Exact official HTTPS action API; no alternate origin/path | example YAML | every_configuration_override[collector-commons_endpoint]; every_configuration_refusal[collector-commons_endpoint] | safety-bound |
| collector.openverse_endpoint | collector.openverse_endpoint | Exact official HTTPS images API; no alternate origin/path | example YAML | every_configuration_override[collector-openverse_endpoint]; every_configuration_refusal[collector-openverse_endpoint] | safety-bound |
| collector.user_agent | collector.user_agent | Tool/version with HTTPS contact or email; live refuses placeholder | example YAML | every_configuration_override[collector-user_agent]; every_configuration_refusal[collector-user_agent] | configurable |
| collector.per_concept_limit | collector.per_concept_limit | Strict integer 1..300, no larger than total; loop quota | example YAML | every_configuration_override[collector-per_concept_limit]; every_configuration_refusal[collector-per_concept_limit] | configurable |
| collector.total_limit | collector.total_limit | Strict integer 1..300; unique quarantined/approved union cap | example YAML | every_configuration_override[collector-total_limit]; every_configuration_refusal[collector-total_limit] | configurable |
| collector.minimum_total | collector.minimum_total | Strict integer 1..total; incomplete result fails count gate | example YAML | every_configuration_override[collector-minimum_total]; every_configuration_refusal[collector-minimum_total] | configurable |
| collector.max_pages_per_query | collector.max_pages_per_query | Strict integer 1..100; bounded page loop | example YAML | every_configuration_override[collector-max_pages_per_query]; every_configuration_refusal[collector-max_pages_per_query] | configurable |
| collector.page_size | collector.page_size | Strict integer 1..50; actual API query argument | example YAML | every_configuration_override[collector-page_size]; every_configuration_refusal[collector-page_size] | configurable |
| collector.max_bytes | collector.max_bytes | Positive strict integer; raw/normalized/cached byte bounds | example YAML | every_configuration_override[collector-max_bytes]; every_configuration_refusal[collector-max_bytes] | configurable |
| collector.max_pixels | collector.max_pixels | Positive strict integer; decode and cached dimensions bound | example YAML | every_configuration_override[collector-max_pixels]; every_configuration_refusal[collector-max_pixels] | configurable |
| collector.max_api_bytes | collector.max_api_bytes | Positive strict integer; API/manifest/review-record read bound | example YAML | every_configuration_override[collector-max_api_bytes]; every_configuration_refusal[collector-max_api_bytes] | configurable |
| collector.accepted_licenses | collector.accepted_licenses | Unique nonempty canonical subset; live/cached refusal | example YAML | every_configuration_override[collector-accepted_licenses]; every_configuration_refusal[collector-accepted_licenses] | configurable |
| collector.request_timeout | collector.request_timeout | Positive finite strict float; connect/TLS/body after OS DNS | example YAML | every_configuration_override[collector-request_timeout]; every_configuration_refusal[collector-request_timeout] | configurable |
| collector.retries | collector.retries | Strict integer 0..10; transient/429 attempts only | example YAML | every_configuration_override[collector-retries]; every_configuration_refusal[collector-retries] | configurable |
| collector.backoff_seconds | collector.backoff_seconds | Positive finite float no greater than maximum; exponential delays | example YAML | every_configuration_override[collector-backoff_seconds]; every_configuration_refusal[collector-backoff_seconds] | configurable |
| collector.max_backoff_seconds | collector.max_backoff_seconds | Positive finite float; cap and Retry-After refusal | example YAML | every_configuration_override[collector-max_backoff_seconds]; every_configuration_refusal[collector-max_backoff_seconds] | configurable |
| collector.requests_per_second | collector.requests_per_second | Positive finite float; pacing covers searches/downloads/retries | example YAML | every_configuration_override[collector-requests_per_second]; every_configuration_refusal[collector-requests_per_second] | configurable |
| collector.output_directory | collector.output_directory | Contained no-link private references path; equals quarantine | example YAML | every_configuration_override[collector-output_directory]; every_configuration_refusal[collector-output_directory] | configurable |
| collector.network_enabled | collector.network_enabled | Exact bool; default false; all network CLI entrypoints opt in | example YAML | every_configuration_override[collector-network_enabled]; every_configuration_refusal[collector-network_enabled] | configurable |
| generator.model_profile | generator.model_profile | Contained no-link configs path; existing runtime loader owns profile | example YAML | every_configuration_override[generator-model_profile]; every_configuration_refusal[generator-model_profile] | configurable |
| generator.seeds | generator.seeds | Unique nonempty strict integers, 0..2**63-1; normalizer also enforces profile bounds | example YAML | every_configuration_override[generator-seeds]; every_configuration_refusal[generator-seeds] | configurable |
| generator.steps | generator.steps | Positive strict integer; normalized through selected request bounds | example YAML | every_configuration_override[generator-steps]; every_configuration_refusal[generator-steps] | configurable |
| generator.guidance | generator.guidance | Nonnegative finite strict float; normalized with profile negative-prompt policy | example YAML | every_configuration_override[generator-guidance]; every_configuration_refusal[generator-guidance] | configurable |
| generator.width | generator.width | Positive strict integer; profile geometry validation | example YAML | every_configuration_override[generator-width]; every_configuration_refusal[generator-width] | configurable |
| generator.height | generator.height | Positive strict integer; profile geometry validation | example YAML | every_configuration_override[generator-height]; every_configuration_refusal[generator-height] | configurable |
| generator.device | generator.device | cpu/cuda; must equal matching local listener; CUDA lease and one worker/GPU | example YAML | every_configuration_override[generator-device]; every_configuration_refusal[generator-device] | configurable |
| generator.output_directory | generator.output_directory | Contained no-link private generated path; exclusive fresh directory | example YAML | every_configuration_override[generator-output_directory]; every_configuration_refusal[generator-output_directory] | configurable |
| review.model_profile | review.model_profile | Contained no-link configs path; existing runtime loader owns profile | example YAML | every_configuration_override[review-model_profile]; every_configuration_refusal[review-model_profile] | configurable |
| review.batch_size | review.batch_size | Positive strict integer; batch builder; Claude prepare also enforces image caps | example YAML | every_configuration_override[review-batch_size]; every_configuration_refusal[review-batch_size] | configurable |
| review.max_claude_calls | review.max_claude_calls | Nonnegative strict integer; entire plan checked before client construction | example YAML | every_configuration_override[review-max_claude_calls]; every_configuration_refusal[review-max_claude_calls] | configurable |
| review.model_id | review.model_id | Nonempty identifier grammar; exact match to Claude profile | example YAML | every_configuration_override[review-model_id]; every_configuration_refusal[review-model_id] | configurable |
| review.quarantine_directory | review.quarantine_directory | Contained no-link private references path; must equal collector output | example YAML | every_configuration_override[review-quarantine_directory]; every_configuration_refusal[review-quarantine_directory] | configurable |
| review.approved_directory | review.approved_directory | Contained no-link private references path; disjoint quarantine | example YAML | every_configuration_override[review-approved_directory]; every_configuration_refusal[review-approved_directory] | configurable |
| review.records_file | review.records_file | Contained no-link private path; outside output directories; strict review records | example YAML | every_configuration_override[review-records_file]; every_configuration_refusal[review-records_file] | configurable |

Retained-literal inventory: configurable values are solely the YAML/schema rows;
protocol-bound values are CC identifier/deed grammar, HTTP codes/headers/query keys,
MIME/PNG storage representation, manifest/review schemas/statuses and client field
names; artifact-bound values come from selected generation/Claude profiles and their
existing runtime pins. Safety-bound values include official/download hosts, public-IP
restriction, no redirects/proxies, positive/integer/seed bounds, parser/transfer buffer
bounds, private containment/no links, opt-in false, exactly one image per request and
one selected CUDA worker/GPU. Test-only values are synthetic pixels/API shapes,
fixture identities and mutated statements. No retained defect literal is accepted.
No new checkpoint/model-family/scheduler/resource default exists in these tools.

### Pre-mortem tracked test table

Prefix every listed name with `test_`; collector/reviewer tests live in
`test_r3_e2e_collector.py`, generation tests in `test_r3_e2e_generator.py`.
All rows PASS as CPU fixtures/doubles, not live capabilities.

| Attack | Tracked regression(s) |
|---|---|
| ATK-LIC-01 | reject_missing_nc_nd_unverified_license; missing_metadata_refused |
| ATK-LIC-02 | reject_missing_nc_nd_unverified_license |
| ATK-LIC-03 | reject_license_url_mismatch; license_parser_allowlist_invariant |
| ATK-LIC-04 | reject_missing_attribution_fields; missing_metadata_refused |
| ATK-LIC-05 | reject_missing_nc_nd_unverified_license; canonical_licenses |
| ATK-POL-01 | content_policy_metadata_refusals; every_flag_or_uncertainty_requires_user |
| ATK-POL-02 | content_policy_metadata_refusals; every_flag_or_uncertainty_requires_user |
| ATK-POL-03 | content_policy_metadata_refusals |
| ATK-POL-04 | content_policy_metadata_refusals |
| ATK-POL-05 | content_policy_metadata_refusals |
| ATK-DWN-01 | reject_ssrf_hosts; reject_ssrf_redirect_and_private_dns; pinned_dns_transfer_bounds_and_cleanup |
| ATK-DWN-02 | reject_html_payload |
| ATK-DWN-03 | abort_oversized_download; pinned_dns_transfer_bounds_and_cleanup |
| ATK-DWN-04 | prevent_path_traversal_and_no_os_temp_pollution |
| ATK-DWN-05 | sanitize_exif_metadata |
| ATK-API-01 | handle_rate_limiting_and_user_agent; api_parameter_contract_and_retry_after_limits |
| ATK-API-02 | bounded_pagination_and_isolated_concept_failure |
| ATK-API-03 | handle_rate_limiting_and_user_agent; network_disabled_and_contact_placeholder |
| ATK-API-04 | no_retry_on_4xx |
| ATK-API-05 | bounded_pagination_and_isolated_concept_failure |
| ATK-API-06 | idempotent_rerun_and_deduplicate_identical_images; rerun_after_promotion_never_redownloads |
| ATK-INT-01 | corrupt_payload_hash_mismatch; cached_hash_and_staging_crash_refusals; promotion_refuses_tampered_hash |
| ATK-INT-02 | idempotent_rerun_and_deduplicate_identical_images |
| ATK-INT-03 | atomic_manifest_commit; cached_hash_and_staging_crash_refusals |
| ATK-STR-01 | reject_external_output_dir; links_are_refused_on_both_lexical_and_resolved_paths |
| ATK-STR-02 | prevent_path_traversal_and_no_os_temp_pollution |
| ATK-GEN-01 | generation_manifest_complete; generation_receipt_binding_and_cleanup; generated_manifest_validation_hash_invariant |
| ATK-GEN-02 | gpu_lease_conflict_refusal; model_not_loaded_on_disabled_mode_and_failure_stops |

### Commands and results

Canonical executable: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`.
Environment: `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONFAULTHANDLER=1`,
`PYTHONPATH=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector/src`;
TEMP/TMP and Hypothesis storage under `.tmp/r3-e2e-collector/`. Initial parent and
copied-tree child `image_correction` origins asserted. Sandbox exception to shared slot
lock applied: direct tests, one command at a time, `-n 0`. No full-suite run.

```text
<canonical-python> -B -m pytest tests/unit/test_r3_e2e_collector.py tests/unit/test_r3_e2e_generator.py -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector/src --basetemp=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector/.tmp/r3-e2e-collector/pytest6 -n 0 -q
174 passed in 7.19s
<canonical-python> -B -m ruff check <four new scripts> <two focused test files>
All checks passed!
<canonical-python> -B -m ruff format --check <same six files>
6 files already formatted
```

Exact expanded Ruff commands, versions and import origin: [static-checks.json](../.tmp/r3-e2e-collector/reports/static-checks.json).
Both real CLI dry-runs exit 0: 10 concepts, 50 generation requests; generation service
mode disabled; no output directories/network/model/credential work. Captured complete
commands/results: [dry-runs.json](../.tmp/r3-e2e-collector/reports/dry-runs.json).
An earlier display-only Select-Object pipeline returned native exit 1 after truncating
stdout; that pipeline is not accepted evidence. Complete captured dry-runs above are.
Initial test issues were fixture-only: SQLite transaction context did not close its
connection (163 pass/1 fail), and the label-page probe passed a wrong positional
signature (168 pass/1 fail). Both were fixed, with final evidence above; no crashes/hangs.

### Targeted mutation evidence

Copied src/scripts/configs/tests under owned scratch, canonical interpreter and exact
copied source root; baseline selection passed before changes. Six changed-gate mutants,
focused tests only, one command at a time. Actual argv and assertion classifications:
[mutants.json](../.tmp/r3-e2e-collector/reports/mutants.json).

| Mutant | Removed gate | Observed killing assertion |
|---|---|---|
| M1 | Licence URL path/version agreement | DID NOT RAISE on NC/version-mismatched deed |
| M2 | Remote SHA1 agreement | Quarantined 1 asset vs expected 0 |
| M3 | Identifiable-person false check | approved vs expected needs_user, for true and unknown |
| M4 | Generation runtime identity comparison | DID NOT RAISE for substituted runtime |
| M5 | Review configured maximum calls | DID NOT RAISE for over-budget plan |
| M6 | Duplicate JSON binding-key refusal | DID NOT RAISE on conflicting licence and hash keys |

M4 initially survived: the double returned 8x8 for a 32x32 request, so unrelated
geometry failure masked the removed gate. Fixed the double to valid 32x32; reran only
its baseline and mutant, which killed at the intended assertion. Initial survivor log
is preserved; no unchanged mutant replay. Later label-manifest/strict JSON work did not alter M1-M5 target statements; M6 covers
the new duplicate-key gate. Reports retain individual logs and baseline results, not copied trees.

### Self-review coverage

| Dimension | Result |
|---|---|
| Correctness, bounds, malformed metadata and failure paths | PASS synthetic regressions; quota/unknown policy fail closed |
| Licences/attribution/provenance | PASS CPU parser/manifest/property tests; external fields unverified |
| Content/authority | PASS quarantine, flag/uncertainty refusal, exact hash promotion; live accuracy not_run |
| Spend/concurrency | PASS whole-plan limits, read-only preflight, stop after failure, shared ledger source verification; live races/contention not_run |
| Paths/secrets/storage | PASS traversal/link/reparse, no OS temp, atomic publication; credentials never inspected |
| Lifecycle/precision | PASS client close/disabled admission/lease profile tests; existing service owns model and precision; no model/process started |
| Configuration | PASS every changed field override/refusal; no runtime field silently ignored |
| Tests/docs | PASS 174 focused tests, 6 mutants, Ruff/format, real offline dry-runs and label-page consumption |
| Platform/quality/performance | Windows CPU only; Linux/GPU/provider/quality/performance not_run |

### not_run

- Official upstream documentation/API/download verification: network prohibited; PM must verify before acquisition.
- Live Claude review, credentials, paid calls and review-quality benchmark: prohibited here; dummy clients only.
- GPU/model load, live generation, live GPU-lease contention, actual VRAM/process-closure evidence: prohibited; service profile/source and client doubles only.
- Linux, H200, full suite, CI, integration and independent reviews: PM-owned later steps; worktree cannot run full suite.
- Mypy: conditional brief applies only when tools live under src; scripts only, no src edits.
- Broad/explore property sweep and historical mutants: not needed; derandomized focused properties and six changed-gate mutants used.
- FLUX text-only/blank-canvas generation: excluded by decision 200; no implementation or simulation.
- Git add/commit/merge/push: forbidden; PM owns .git. No Git writes performed.

## Handoff

- **Current status:** CPU/source PASS; READY FOR INDEPENDENT REVIEW. Release/live quality NOT READY.
- **What was already done:** implementation/config/docs, 174 tests, 6 killed mutants, Ruff/format and real offline CLI plans. Cleanup figures recorded below.
- **What the next agent must do:** independent reviews; verify official API contracts online; set actual contact/network/local generation and Claude profiles and reviewed budgets; run authorized acquisition/review or manual labels/promote; separately qualify live generation/content accuracy/quality/performance. PM stages/commits/integrates.
- **What must not be repeated:** old failures/mutants/full suite, historical qualification, FLUX substitution or credential inspection. Keep failed evidence and source-only/live distinctions.

Git: branch `r3-e2e-collector-20261009`, HEAD `1173d30a7f61446e7870881e5a9afa369f92bb78`.
Only requested/task-support files changed; untracked implementation awaits PM staging.
Instruction files remain unchanged. Scoped git diff --check passed (CRLF normalization
warnings only). No servers, workers, GPU jobs or detached test processes were started.

Cleanup: removed 1037 owned scratch files, 7,738,045 bytes (7.38 MiB); kept 21,946 bytes of cited reports under `.tmp/r3-e2e-collector/reports/`. No copied sources, basetemps, Hypothesis storage or TEMP trees remain. Existing root `.ruff_cache` was not deleted because ownership was not journaled. [Cleanup receipt](../.tmp/r3-e2e-collector/reports/cleanup.json); [final source hashes](../.tmp/r3-e2e-collector/reports/final-source-hashes.json).
