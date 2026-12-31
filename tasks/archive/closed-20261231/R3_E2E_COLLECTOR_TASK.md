> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector and generator task

Follow-up on collection yield (renditions, licence admission, metadata-only, purge): [R3_COLLECTOR_YIELD_TASK.md](R3_COLLECTOR_YIELD_TASK.md).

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
- FLUX generation live: not_run in a1. Superseded by decision 202e: R3-E2E requires FLUX.2 Klein Images Generations, with the profile deferred to R3-FLUX2-GEN merge. No blank-canvas substitution.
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

## Attempt 2

### Task brief

- **Task name / responsible role:** R3-E2E collector a2 / AI engineer.
- **Task difficulty and assigned model:** fresh Sol, high requested; actual model metadata not independently inspected.
- **Reasoning effort and reason:** high: storage limits, resumable spend, evidence binding.
- **Preloaded skills:** none; no delegation.
- **Objective:** F-01..F-07; configured hash-bound prompts, sampled review, hard-case manifests, offline ADD review/statistics.
- **Current status:** READY FOR INDEPENDENT REVIEW; base 049b7d2, a1 e45313c; CPU/source only.
- **What was already done:** supplied handoffs/specs/requirements and affected code read.
- **Scope and affected files:** scripts/r3_e2e, evaluation YAML, focused tests, scoped docs.
- **Expected output / acceptance criteria:** reproductions, class fixes, focused tests, 5-10 copied-source mutants, Ruff/mypy, audit and PM commands.
- **Constraints and security cautions:** no network/download/cloud/GPU/install/Git writes; PM files untouched; canonical venv, owned scratch, one test command (sandbox exception).
- **What must not be repeated:** full suite, unchanged mutants, historical qualification, FLUX blank-canvas substitution.

### Research required before code

Official API fields/parameters, continuation, rate limits/contact policy; quarantine/review/unblinding; installed image/validation APIs. Network prohibited. F-04 retains client-side filtering unless a local primary source verifies the query parameter.

### Configuration impact

Completed before runtime edits: tool_config.py/example YAML: collector.max_total_bytes (positive, ceiling 600,000,000 decimal bytes); review sample size/seed and durable selection path; hard-case classes/minimum requirements/reference quota; prompt file/SHA256/expected count; ADD manifest/page/export/report paths. Review bounded at 60 successful calls/20 API errors through existing ledger. Acquisition targets 300, Commons before Openverse. No FLUX profile keys invented: disabled Qwen profile remains a historical placeholder until R3-FLUX2-GEN merges. Every new field gets override/refusal tests.

### Research evidence (before runtime edits)

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Search / rights / continuation | https://www.mediawiki.org/wiki/API:Search ; https://www.mediawiki.org/wiki/API:Imageinfo ; https://www.mediawiki.org/wiki/API:Categories ; https://www.mediawiki.org/wiki/API:Continue ; https://www.mediawiki.org/wiki/Extension:CommonsMetadata | Not accessed: network prohibited | All existing query/metadata fields remain upstream assumptions pending PM verification. | assumption |
| Contact / limits / Openverse filter | https://www.mediawiki.org/wiki/API:Etiquette ; https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy ; https://docs.openverse.org/api/reference.html ; https://api.openverse.org/v1/ | Not accessed | No server-side source parameter invented; client-side exact Wikimedia filter retained. Contact/pacing/retries are local policy, not claimed upstream rate limits. | assumption |
| Quarantine / review / join | collect_references.py:475-728; review_references.py:130-360; unblind_e2e_results.py:405-640 at base 049b7d2 | raw | Missing cumulative cap; all pending planned; synthetic records prevent resume. Join already uses registry equality, lacks hash/count config. | source-verified |
| ADD | supplied ADD spec/PM notes; REQUIREMENTS R-075/R-163 | raw | Human review separate; cannot_judge excluded from false-pass k/n; never upgrades completed_unverified. | documented |
| Libraries | a1 evidence; installed Pillow 12.3.0, Pydantic 2.13.5, Python 3.12 | reused | Reuse strict models and oriented RGBA8 hashing; changed uses checked locally. | source-verified |

### Plan

1. Offline reproductions and baseline failures.
2. Normalized-byte cap, approved dedupe, candidate-local category rejection, exact licences.
3. Persistent stratified seeded sample, resumable records, hard-case choices.
4. Prompt hash/count binding; integrated ADD controls and verified audit statistics.
5. Focused tests/mutants/static checks, self-review, docs, scratch cleanup.

### Completion report

- **Work completed:** F-01/F-02/F-03/F-05/F-06/F-07 class fixes; F-04 authorized client-side fallback; configured prompts, stratified seeded Haiku sample, hard-case manifests, integrated/simple ADD page and verified export/audit.
- **Result:** PASS focused Windows CPU/source checks; READY FOR INDEPENDENT REVIEW. Not download authorization, full-pipeline false-pass qualification, GPU/provider/quality acceptance.
- **Important changes:** normalized PNG, metadata and atomic peaks count toward storage; sample is fixed across retries; only evaluated images acquire records; human audit preserves job status. Original cancellation/provider failure survives a secondary export failure.
- **Remaining work:** official API contracts unverified offline; actual browser/live quality not_run; PM supplies contact/enabled local config/provider profile; FLUX generation profile deferred to its real merge.

### Fix table and sibling sweep

Baseline had six tracked failures before runtime edits. F-06 initially reproduced
different-URL identical-pixel duplication; strengthened URL and hash regressions now
exercise both branches. All tests below live in test_r3_e2e_a2.py unless stated.

| Finding / class | Reproduction and class fix | Tracked tests (test_ prefix) |
|---|---|---|
| F-01 aggregate stored bytes | No cap; oversized normalized pixels published. Check physical acquisition/review bytes and temporary JSON peaks before every write; cached excess refuses before queries. | total_stored_cap_before_write; normalized_bytes_not_download_bytes; storage_includes_approved_and_existing_reports; metadata_write_and_atomic_peak_refuse; review_storage_cap_guard; storage_ceiling_refusal |
| F-02 review-all deadlock | Two assets with one-image/one-call sample still planned two calls. Seeded hash ranking and concept round-robin; freeze before excluding records. | sample_budget_only_selected; stratified_sample_full_pool_deterministic; sample_is_not_replenished_on_resume |
| F-03 fabricated incomplete decisions | First failed call minted records for every unevaluated image. Removed synthetic rows; retain pending user manifest and resume only unfinished selected images. | failed_review_is_resumable_without_synthetic_records; partial_failure_only_records_evaluated_images; review_preserves_original_failure_when_export_fails |
| F-04 upstream source spelling | Query lacks verified source parameter. No network/local primary document: retained exact Wikimedia client-side filtering, as explicitly permitted. | openverse_client_side_source_filter_and_unverified_query; existing metadata/source refusals |
| F-05 truncated category batch | clcontinue aborted concept. Reject candidates in incomplete batch conservatively, then continue other queries/source. | incomplete_categories_do_not_fail_concept; commons_all_queries_before_openverse; existing bounded pagination |
| F-06 approved-cache duplication | URL and normalized-hash lookups omitted approved assets. Both use verified union without duplicate pixels. Approved provenance stays immutable; new concept hits are unqualified report metadata requiring concept review. Existing duplicate roots refuse. | approved_asset_new_concept_no_redownload; approved_pixel_alias_not_stored_twice; preexisting_approved_quarantine_duplicate_refuses |
| F-07 PDM allowlist | Profile/schema/parser accepted PDM. Removed in every path, including Openverse forms. User 207b/207d resolves old pending proposals: CC0/BY/BY-SA only; Commons primary. | committed_licenses_exclude_pdm; pdm_rejected_in_schema_and_both_sources; existing licence property |

### Research evidence delta

The [parameter-by-parameter primary-source matrix](../docs/note/r3-e2e-acquisition-and-generation.md#attempt-2-boundary-2026-10-09)
names every relied-on API query/field, continuation and policy entrypoint. Links were
not accessed: network prohibited. No unverified Openverse source parameter was invented.

| Question | Source/version actually read | Finding | Class |
|---|---|---|---|
| External image/validation/JSON functions | Pillow 12.3.0 Image.py:925; Pydantic 2.13.5 main.py:693; CPython 3.12 json/__init__.py:183; a1 research | Reuse oriented pixels, strict model_validate/model_dump, deterministic sorted JSON/SHA256; no new SDK/dependency. | source-verified |
| Storage/quarantine/review | collect_references.py:449/:465/:541; review_references.py:163/:211/:240, base plus a2 delta | Physical bytes/atomic peaks bounded; sample fixed independently of records; no synthetic decisions; hash-bound promotion retained. Final-source-hashes.json identifies delivered bytes. | source-verified; synthetic CPU |
| ADD and join | add_review.py:118/:141; generate_label_page.py:1345/:1371; unblind_e2e_results.py:745 | Rehash originals and displayed copies; exact export hash/case binding; registry hash/count and key binding; status never rewritten. | source-verified; CPU and Node DOM double |
| Statistics | Existing unblind_e2e_results.py CP implementation; supplied ADD spec/R-075 | cannot_judge excluded; k=0 upper bound exactly 1-0.05**(1/n); 58/59/60 boundary tests. ADD-only audit cannot qualify whole pipeline. | local protocol; numerical tests |

### Configuration audit delta

All rows are explicit in configs/evaluation/r3-e2e-collector.example.yaml.
Every row has generic every_configuration_override[section-field] and
every_configuration_refusal[section-field] tests in the collector module. The model
identity override is intentionally refused. Applied/refusal tests below are additional.

| Changed value | Configuration path | Validation / behavior | Applied override or refusal test | Literal class |
|---|---|---|---|---|
| Aggregate byte cap | collector.max_total_bytes | strict positive <=600000000; acquisition/review metadata and atomic peaks included | storage_ceiling_refusal; normalized_bytes_not_download_bytes; metadata_write_and_atomic_peak_refuse; review_storage_cap_guard | configurable; ceiling safety-bound |
| Concept target 25 | collector.per_concept_limit | strict 1..300, <=total; collection loop | generic override/refusal; existing quota tests | configurable |
| Full-set ceiling 300 | collector.total_limit | strict 1..300; verified unique union; existing duplicates refuse | generic; approved dedupe tests; existing count caps | configurable; ceiling safety-bound |
| Licences | collector.accepted_licenses | unique nonempty canonical CC0/BY/BY-SA subset; all PDM forms excluded | pdm_rejected_in_schema_and_both_sources; licence property | configurable; grammar protocol-bound |
| Sample size 50 | review.sample_size | strict 1..300; selected count bounded before budget | stratified_sample_full_pool_deterministic; sample_budget_only_selected; new_config_boundary_refusals | configurable |
| Sample seed 205 | review.sample_seed | strict 0..signed-int64 maximum; deterministic hash ordering | stratified_sample_full_pool_deterministic; new_config_boundary_refusals | configurable; envelope protocol-bound |
| Frozen sample path | review.selection_file | private contained/no links, disjoint; pool/config must match on resume | new_path_containment_refusals; sample_is_not_replenished_on_resume | configurable |
| Review call budget | review.max_claude_calls | strict 0..60; zero disables calls; selected plan/shared ledger preflight | generic; budget tests; new_config_boundary_refusals | configurable; ceiling safety-bound |
| Evaluation identity | review.model_id | exactly claude-haiku-5-5; selected profile agrees; existing ledger ceilings <=60 successes/20 errors | generic intentional override refusal; review_profile_budget_ceiling_refusal | artifact-bound; ceilings safety-bound |
| Prompt file | prompt_set.file | contained/no links; CLI assertion cannot substitute | configured_prompts_hash_count_and_path; new_path_containment_refusals | configurable |
| Approved prompt SHA256 | prompt_set.sha256 | lowercase SHA256; same bytes hashed/parsed; key bound | configured_prompts_hash_count_and_path; configured_sixty_prompt_label_join (ADD module) | artifact-bound |
| Expected count 60 | prompt_set.expected_count | strict positive; loaded count exact; no runtime literal 50/60 join size | configured_prompts_hash_count_and_path; configured_sixty_prompt_label_join; boundary refusals | configurable |
| Hard-case classes | hard_cases.classes | unique/nonblank approved taxonomy; OR requirement-count rule | hard_case_rule_and_reference_override; boundary refusals | configurable; taxonomy protocol-bound |
| Hard-case requirement count | hard_cases.minimum_requirements | strict positive; applied to registered requirements | hard_case_rule_and_reference_override; boundary refusals | configurable |
| Hard-case reference quota | hard_cases.references_per_prompt | strict 1..300; seeded per-prompt hash ranking | hard_case_rule_and_reference_override; boundary refusals | configurable |
| ADD manifest | add_review.manifest_file | private contained/no links, disjoint; strict evidence/pixel binding | new_path_containment_refusals; ADD manifest/path/hash tests | configurable |
| ADD page | add_review.page_directory | private contained/no links, disjoint; create-only sanitized output | new_path_containment_refusals; add_html_xss_escaping_and_export_hash_binding | configurable |
| ADD export | add_review.export_file | private contained/no links, disjoint; exact cases/verdict/rater/time/hash | new_path_containment_refusals; add_hash_mismatch_rejected; add_dom_export_executes_offline | configurable |
| ADD audit | add_review.report_file | private contained/no links, disjoint; create-only; original status retained | new_path_containment_refusals; add_non_retroactive_gate_and_cannot_judge | configurable |

No new service/model deployment settings. Generator seeds/geometry/steps/guidance,
device/profile, transport and model lifecycle remain a1-audited/profile-owned.
FLUX generation configuration is deferred to its actual merge, without guessed keys.

Retained literals: configurable values are the YAML rows/a1 settings; protocol-bound
values are schema/status/verdict names, CC/deed/API grammar, JSON/PNG/RGBA8, hashes,
integer/parser envelopes and the fixed 95%/5% evaluation protocol; artifact-bound
values are approved prompt SHA and exact Haiku/profile identities; safety-bound
values are user byte/image/call/error ceilings, official/public HTTPS confinement,
network opt-in, containment/no links and create-only publication; test-only values
are synthetic pixels/API/provider/Node DOM doubles, tiny geometries and mutants.
Defect: none accepted in changed paths; no hidden material default/platform literal.

### Checks

Canonical Python 3.12.10/pip 25.0.1; Pillow 12.3.0, Pydantic 2.13.5, pytest 9.1.1,
Ruff 0.16.7, mypy 2.3.1. Interpreter/pip and worktree/src image_correction origin
verified first. One pytest command at a time, -n 0, sandbox slot-limiter exception;
child/copy runners assert origin. No faulthandler timers or detached processes.

Reports: .tmp/r3-e2e-a2/reports/.

| Check | Actual evidence |
|---|---|
| a1 reproductions | baseline.txt: six failures before runtime fixes |
| Collector/generator/label/ADD/a2 modules | final-tests.txt: 366 passed in 35.56s |
| Final review/failure/cancellation delta | final-review-delta.txt: 54 passed, 181 deselected in 3.43s; two newly added cases, 368 distinct tracked cases overall |
| Copied-source mutants | mutants.json: 10 killed by assertions; valid copied baseline; moved M3 target alone replayed after preservation change (baseline passed, mutant killed) |
| Approved-context final delta | final-approved-delta.txt: 10 passed, 225 deselected in 2.00s; immutable approved provenance and unreviewed new associations |
| Ruff check | ruff-check.txt: All checks passed! |
| Ruff format --check, exact output | format-check.txt: 13 files already formatted |
| Runtime mypy (strict) | mypy-final.txt: Success: no issues found in 7 source files; final changed review delta mypy-review-delta.txt and collector delta mypy-approved-delta.txt: Success: no issues found in 1 source file each |
| Test mypy | mypy-tests-final.txt: Success: no issues found in 5 source files; final a2 delta mypy-test-delta.txt: Success: no issues found in 1 source file |
| Real CLI dry-runs | collector and generator exit 0 with configured approved prompts; no client/model/server calls; generator shows disabled historical Qwen profile |
| Git / self-review | scoped diff --check pass, CRLF normalization warnings only; branch r3-e2e-collector-20261009; HEAD 049b7d2efd2b209f0a9dd2be2604bbf6d82000e0; no Git writes |

Actual focused pytest command, after environment below:

    D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B -X faulthandler -m pytest tests/unit/test_r3_e2e_a2.py tests/unit/test_r3_e2e_add_review.py tests/unit/test_r3_e2e_collector.py tests/unit/test_r3_e2e_generator.py tests/unit/test_e2e_label_tooling.py -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector/src -o addopts= -n 0 --basetemp=.tmp/r3-e2e-a2/final-tests -q

Final review delta: same interpreter/flags, a2 and collector modules,
-k 'review or sample or flagged or budget', basetemp final-review-delta.
Ruff: python -B -m ruff check / format --check, scripts/r3_e2e and five test files.
Runtime mypy: --explicit-package-bases --namespace-packages --follow-imports=silent,
seven scripts, MYPYPATH=worktree/src, owned scratch cache, repository strict settings.
Test mypy runs five -m test_* modules with task-local config: Python 3.12,
namespace/explicit bases, follow_imports=silent, check_untyped_defs=true,
warn_unused_ignores=true, mypy_path=src,tests/unit, yaml.ignore_missing_imports=true.
It checks labelled test bodies without requiring all inherited doubles' signatures.

mutants.json owns exact argv/old/new/assertion summaries. Initial copied baseline
omitted shared fixture_cleanup/package marker and was rejected; explicit fixture
closure corrected it. M5-initial-wrong-anchor.txt preserves a survivor targeting the
count loop instead of URL lookup; corrected context kills the intended assertion.
Intermediate type-check failures were corrected and are not acceptance evidence.

### Self-review coverage

| Dimension | Result |
|---|---|
| Correctness / edge / failure classes | PASS raw-vs-normalized/metadata/peak/cached/approved bytes, quota/deduplication, sample/no-resample/partial failure, original failure preservation, registry/key/hash binding |
| Licence / source / network / secrets | PASS local strict policy and exact PDM refusal; Commons ordering/official transport retained; no credential inspection; upstream behavior remains assumptions |
| Authority / statistics | PASS hash-bound promotion/ADD; cannot_judge separate; completed_unverified unchanged; no complete-pipeline statistical qualification |
| Spend / concurrency / lifecycle | PASS selected ceilings/shared ledger source reuse and no fabricated records; locks/staging released; own commands terminated; live races/provider/model lifecycle not_run |
| Configuration / platform | PASS explicit audited settings and override/refusal tests; no new OS-specific runtime value; Windows CPU only |
| Tests / docs / scope | PASS focused modules/properties/10 mutants/static/dry-run; notes index/FLUX claim corrected; no full suite or PM-owned edits |

### not_run

- Official docs/API/download/licence/source/continuation/rate-limit validation:
  network prohibited. PM verifies primary documents before acquisition. F-04
  client-side filtering remains until query spelling is verified.
- Live Claude/credentials/provider accuracy, spend contention and content quality:
  prohibited; labelled doubles only, evaluation budget only.
- GPU/model loading, actual FLUX/Qwen generation, VRAM/lifecycle, performance,
  H200/Linux and actual browser rendering: unavailable/not authorized. Node
  executes real export JS on a labelled DOM double, not a real browser.
- Full suite/CI/integration/independent review/commit/push: PM-owned later gates.
- Historical/unchanged mutants, unrelated tests and broad explore properties:
  unchanged targets/no new evidence needed. Only moved M3 replayed; M5/M6 target statements stayed unchanged, with final approved-context regressions instead of redundant mutants.
- FLUX generation profile/live qualification: separate pending merge; no keys guessed.

### Exact PM download / Haiku commands (not run here)

After independent acceptance, copy the example to ignored
configs/evaluation/r3-e2e-collector.local.yaml. Set real User-Agent contact,
collector.network_enabled=true, review.max_claude_calls=5, sample_size=50,
sample_seed=205 and a PM-approved enabled review.model_profile. That Claude
profile must select claude-haiku-5-5, verification/json_schema, explicit cloud
policy and existing ledger ceilings <=60 successful calls/20 API errors.
Preserve the approved prompt SHA/count, 600000000-byte and 300-image ceilings.
Do not run generation until the FLUX profile is actually merged/selected.
Shortfalls remain explicit; never relax source/licence rules to fill quotas.

    $python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
    $root = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector'
    Set-Location -LiteralPath $root
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONPATH = "$root/src"
    New-Item -ItemType Directory -Force "$root/.tmp/r3-e2e-pm/temp" | Out-Null
    $env:TEMP = "$root/.tmp/r3-e2e-pm/temp"
    $env:TMP = $env:TEMP
    $env:HYPOTHESIS_STORAGE_DIRECTORY = "$root/.tmp/r3-e2e-pm/hypothesis"
    & $python -B -c "import pathlib,image_correction; assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path('src').resolve())"
    & $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --dry-run
    # Authorized full collection, after primary API verification:
    & $python -B scripts/r3_e2e/collect_references.py --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml
    & $python -B scripts/r3_e2e/review_references.py review --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --dry-run
    # Authorized ~50-image sample, at most five successful batches:
    & $python -B scripts/r3_e2e/review_references.py review --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml --confirm-cloud
    & $python -B scripts/r3_e2e/review_references.py promote --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml
    & $python -B scripts/r3_e2e/review_references.py label-manifest --project-root $root --config configs/evaluation/r3-e2e-collector.local.yaml

### Handoff

- **Current status:** READY FOR INDEPENDENT REVIEW, CPU/source only; local changes
  uncommitted. Independent acceptance/API/live gates outstanding.
- **What was already done:** fixes, prompts/sample/hard-case/ADD tooling, scoped
  tests/static/mutants/self-review, docs and obsolete FLUX correction.
- **What the next agent must do:** review delta/audit; verify upstream assumptions;
  configure approved contact/provider; run authorized full acquisition and sampled
  Haiku only; preserve pending quarantine; select real FLUX profile after merge;
  qualify user quality separately. PM owns Git/state.
- **What must not be repeated:** unchanged/full/GPU/provider qualification,
  historical mutants, synthetic unreviewed decisions, silent resampling, human
  ADD verdicts interpreted as automatic passes, or guessed FLUX configuration.


### Brief footer (current user override)

# Agent brief footer (append verbatim to every brief; decision 183)

Rules that agents most often break. Breaking one fails the handoff.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` set to your worktree `src` with forward slashes; assert the `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP` and `TMP` under `<worktree>/.tmp/<task>/`. No installs, GPU, model loading, downloads, provider or network calls unless the brief allows them.
2. **Never** open, list, search, copy or print `.secrets/`; never run Git commands that write `.git` (the PM stages and commits); never edit PM-owned files (`tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md`, `tasks/IMPLEMENTATION_PLAN.md`, `tasks/DECISIONS_INDEX.md`).
3. **Do not assume.** Verify every library behaviour, default and file claim against installed source or a primary document and cite it; label anything unverified as an assumption. If the brief is ambiguous about product semantics, permissions or model identity, stop and report the question instead of guessing.
4. **Report truthfully:** quote the exact output of `ruff format --check`; list every test and mutant not run as `not_run` with a reason; never describe a test double as live evidence.
5. **Mutants and probes** run on a copied source tree under your scratch directory, never in place (another agent may be reading the worktree).
6. **Subprocess and multi-process tests** enable `faulthandler` only as `-X faulthandler` / `faulthandler.enable()`. **Never** use pytest `faulthandler_timeout`, `faulthandler.dump_traceback_later` or any repeating faulthandler timer: on this Windows CPython 3.12.10 they cause native access violations and a blocking "python.exe - Application Error" dialog on the user's screen (lessons 2026-10-08 and 2026-10-09). Bound hangs with the tests' own timeouts instead. A worker crash, access violation or hang is a finding to diagnose and report, never ignored or retried away.
7. **Leave nothing running:** stop every server, worker, test runner and background command you started; no detached processes after your reply.
8. **Clean up** your own scratch before the handoff, keeping only small reports the handoff cites; never recurse through links or junctions.
9. **Configuration:** no hardcoded deployment or user choice; every new or changed setting is validated, in the relevant example or profile, and has an override and a refusal test; classify every retained literal.

10. **Test concurrency (decision 197):** run every pytest, mutant or probe test command through the machine-wide slot limiter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/pm-scripts/test_slot.py -- <absolute interpreter path> -m pytest ...` (absolute paths only). It allows at most 4 test commands at once (2 while a GPU job runs); never bypass it or run test commands in parallel outside it. Exception: a Codex sandbox cannot write the shared lock directory, so Codex agents run tests directly (one test command at a time, -n at most 2) and the PM enforces the limit by scheduling at most 4 test-running agents (2 during GPU jobs).

One-line form for Gemini prompts (agy accepts one line without double quotes):

Rules: work and read only inside your workspace; no subagents, file explorers, web, URL or network tools, read the exact files the task names and finish in this one session; never read or mention any .secrets path; run no commands unless the task says so; do not assume - cite the file or primary source for every claim and label anything unverified as an assumption; if the task is ambiguous, write the question instead of guessing; report truthfully and list what you could not check; leave nothing running.

### Cleanup and final transport

Removed 24515 owned scratch files, 3711 directories, 0 owned link entries without traversing them: 454914062 bytes (433.84 MiB). Kept only cited small reports under .tmp/r3-e2e-a2/reports/. Root .tmp/hypothesis and preexisting .ruff_cache were not deleted because ownership was not journaled. No running owner remains. Cleanup receipt: reports/cleanup.json; exact source binding: reports/final-source-hashes.json. The retained test-mypy.ini reproduces the test check configuration. Dry-run plans were reduced to dry-run-summary.json (12 concepts, 60 requests, zero network permission).


## a3

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

### Task brief

- **Task name:** R3-E2E collector a3; S-01..S-06 and N-01.
- **Responsible role:** delegated implementer; PM owns Git and independent review.
- **Task difficulty and assigned model:** high-risk; user assigned Astra/high tier 2 on Codex. No child agents.
- **Reasoning effort and reason:** high assigned for network, licence and evaluation authority.
- **Preloaded skills:** repository config-audit and handoff-report, read in this attempt.
- **Objective:** fix every triaged class with regressions and bounded CPU evidence.
- **Current status:** REVIEWING: CPU fixes ready for independent review; live acquisition BLOCKED by the documented contract gate.
- **What was already done:** read a2 review, retained probes/mutants, a1/a2 handoffs, briefs/specs, Gemini pre-mortem and affected code/tests.
- **Scope and affected files:** scripts/r3_e2e collector/review/config/label/ADD/unblind; directly affected tests; example YAML; this file and acquisition note only for docs.
- **Expected output:** uncommitted a3 fix, research/audit tables, focused test and mutant reports.
- **Acceptance criteria:** triaged probes tracked; sibling/property tests; 3-10 targeted mutants plus three reviewer mutants; changed-file Ruff/mypy; no live qualification claim.
- **Constraints and security cautions:** documentation web reads only; no API/image downloads, providers, GPU, installs, Git writes or PM-owned edits. Direct sequential pytest under sandbox slot exception; owned scratch only.
- **What must not be repeated:** no display-derived licence authority, stale approvals, repeated digest quotas, provenance in public IDs/diagnostics or verdict acceptance without display rehash.

### Research required before code

Verify Commons extmetadata licence authority/syntax/rights, User-Agent/etiquette and Openverse licence/source/anonymous-rate/attribution documentation. Findings and unresolved facts are in the table below; no image-service requests are evidence.

### Configuration impact

CollectorConfig: existing accepted_licenses, max_total_bytes, per_concept_limit, requests_per_second and output_directory retain ceilings/defaults. ReviewRecord gains mandatory reviewed-manifest/context hashes (protocol, not user settings). AddReviewConfig gains required binding_directory, explicit in configs/evaluation/r3-e2e-collector.example.yaml, contained/private/disjoint and override/missing/refusal tested. Existing label key_dir owns its private mapping; ADD exports gain mandatory binding identity. No model/device/topology/inference/batch/seed/provider budget changes. Lock lifetime unchanged with zero payload. Page-version text is restricted to numeric components; ADD placement is projected only from neutral region/normalized-box forms. Fixed rights grammar, neutral diagnostics, anonymous ID and evidence schemas are protocol/safety constants, not configurable choices.

### Completion report

- **Work completed:** S-01..S-06 and N-01 repaired as local fail-closed contracts; all retained reviewer probes are tracked in `test_r3_e2e_a3.py`. Seven runtime files, four test files, example YAML and the two authorized documents changed; `display_binding.py` and the a3 tests are new.
- **Result and evidence:** 482 affected tests passed; copied-source baseline 113 passed; seven a3 mutants plus the reviewer's three all killed by intended assertions. Windows CPU synthetic/replay/double evidence only.
- **Important changes and reasons:** raw rights evidence and exact manifest/context bindings are mandatory; old manifests/reviews/ADD exports refuse instead of being upgraded into authority. Public IDs are anonymous; arbitrary diagnostics become fixed neutral categories. Unprojectable placement refuses; numeric page versions prevent provenance disclosure. Prompt text and legally required reference attribution remain content, not inferred model provenance.
- **Problems, risks and remaining work:** research did not establish a guaranteed Commons canonical `License` contract or Openverse numeric anonymous limits. Per the explicit brief, real acquisition now refuses before transport with `acquisition_contract_unverified`; no production-ready download claim. This is an intentional safety refusal requiring primary evidence and independent acceptance before a follow-up can enable transport. No user/PM evidence was deleted or rewritten.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Commons rights authority | https://www.mediawiki.org/wiki/Extension:CommonsMetadata (oldid 8636328), retrieved 2026-10-09 | Rendered primary documentation | License is explicitly a best guess that may change; LicenseShortName is human-readable; multi-licence values unreliable. Require machine identity, reconcile all rights fields; do not certify upstream canonical authority. | documented; canonical guarantee unverified |
| CC forms | https://commons.wikimedia.org/wiki/Commons:Choosing_a_license/en ; https://commons.wikimedia.org/wiki/Commons:Copyright_tags/Commonly_used_licenses ; https://commons.wikimedia.org/wiki/Commons:Machine-readable_data (retrieved 2026-10-09) | Rendered documentation | CC0 1.0; BY/BY-SA 1.0/2.0/2.5/3.0/4.0; licence templates/short/long names and flags. Does not establish a stable extmetadata License grammar for every version. | documented; exact API mapping unverified |
| Image/search/continuation | https://www.mediawiki.org/wiki/API:Imageinfo ; https://www.mediawiki.org/wiki/API:Search ; https://www.mediawiki.org/wiki/API:Query ; https://www.mediawiki.org/wiki/API:Continue ; https://www.mediawiki.org/wiki/API:Categories (retrieved 2026-10-09) | Rendered docs | imageinfo extmetadata is HTML, expensive; use few results; url/size/sha1 fields, generator prefix, bounded continuation. | documented, no live API |
| User-Agent / pacing | https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy ; https://www.mediawiki.org/wiki/API:Etiquette (retrieved 2026-10-09) | Rendered docs | Descriptive client/version/contact; serial requests, considerate rate and backoff. Existing 1 request/sec is local profile policy, not a certified server limit. | documented |
| Openverse metadata | https://docs.openverse.org/meta/media_properties/api.html (retrieved 2026-10-09) | Rendered generated documentation | license names rights, license_version names version; creator/creator_url, foreign_landing_url, source versus provider documented; metadata may supply license_url. | documented |
| Openverse wire/rates | https://docs.openverse.org/api/reference/authentication_and_throttling.html ; https://docs.openverse.org/api/guides/quickstart.html ; https://api.openverse.org/v1/ (retrieval attempted 2026-10-09) | Rendered docs; public reference unavailable to web tool | Throttling architecture documented, numeric anonymous limits and source query spelling not confirmed. Retain client-side exact source filter; live acquisition must fail closed pending authoritative contract evidence. | unverified |
| Python/Pillow/Pydantic | a1/a2 task research; installed CPython 3.12.10 `Lib/uuid.py:723`, `Lib/pathlib.py:1005`; Pillow 12.3.0, Pydantic 2.13.5 | Reused source plus raw installed functions read in a3 | uuid4 uses 16 OS-random bytes; Path.open forwards mode/newline to io.open. Create-only receipts, canonical JSON, RGBA hashes and strict validation exercised by the affected tests. | source-verified and synthetic experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Licence policy and required raw rights | collector.accepted_licenses; Candidate.license_evidence | strict canonical subset; machine identity/deed/terms/flags must agree; no display-derived authority; cached evidence revalidated | unchanged example licence list | every_configuration_override/refusal; machine_license_property; required_rights_fields; rights_sibling_refusal_before_binary; cc0_and_attribution_override; openverse_conflicting_rights | configurable list; protocol-bound grammar/field names; safety-bound refusal |
| Stored bytes, including locks/metadata | collector.max_total_bytes; output_directory | existing 1..600000000; every payload write guarded; lock has zero bytes; atomic peaks counted | unchanged example | lock_write_obeys_cap; lock_near_full_and_exception_cleanup; a2 total_stored_cap_before_write/metadata tests; configuration O/R | configurable cap/path; safety-bound zero payload and ownership |
| Concept/global counts | collector.per_concept_limit; total_limit; minimum_total | existing bounds; unique digest set per concept; count after durable context write; immutable promoted approval | unchanged example | approved_hit_count_is_unique_per_concept; digest_count_across_sources_pages_and_pixel_aliases; failed_context_write_does_not_count_concept; O/R | configurable quotas; safety-bound uniqueness |
| Review authority/context | review.records_file/selection_file/quarantine_directory/approved_directory; prompt_set.file/sha256/expected_count | mandatory manifest_sha256/context_sha256/concepts; exact bytes and current registered queries; no migration defaults | unchanged paths/60-prompt binding | stale_approval_sweep (pending/promoted, membership/provenance/bytes/registry); pending_approval_url_and_pixel_alias; existing selection resume tests | configurable paths/registry; protocol-bound hash encoding; safety-bound stale refusal |
| Live acquisition/pacing | collector.network_enabled, user_agent, requests_per_second, retries/backoff | existing validators remain; live transport explicitly refuses unresolved contract even when enabled; injected test transports retain pacing checks | unchanged false network opt-in and 1 request/sec | live_acquisition_refuses_unverified_contract; existing opt-in/UA/pacing/backoff/O/R tests | configurable existing settings; safety-bound readiness refusal, no bypass setting |
| Private ADD receipts | add_review.binding_directory (new required AddReviewConfig field) | private contained directory, disjoint from page and configured output paths; create-only UUID receipt | `data/private/r3-e2e/add-display-bindings` in example YAML | binding_configuration_missing_override_and_overlap; every_configuration_override/refusal[add_review-binding_directory]; standalone_binding_private_directory | configurable directory; protocol-bound UUID/receipt filename/schema |
| Public identity and diagnostics | existing label key_dir; AddCase inputs; fixed projection | anonymous IDs/private inverse map; fixed neutral diagnostic allowlist; unknown diagnostic becomes verification_unavailable; arbitrary placement refuses | key_dir remains explicit CLI; ADD binding directory above | add_model_identity_is_hidden; label_anonymous_ids_and_private_join; unprojectable_placement_refuses; existing XSS/Node export tests | protocol-bound ID/category/region grammar; safety-bound provenance exclusion; user requirement text retained |
| Page version | existing --page-version / generate_label_page argument | numeric version components only; no provenance string accepted | existing example 1.0.0 retained; CLI override 4.2 | page_version_cannot_carry_provenance; generator_cli_overrides_and_refusals; seed_and_root_overrides_are_effective | configurable version; protocol-bound grammar |
| Display-to-verdict identity | AddVerdict.binding_id; exact manifest/page/pixel receipts | exact receipt ID and case set; rehash both displayed and original source/candidate; no legacy export fallback | existing add manifest/page/export/report settings plus binding_directory | add_display_and_original_drift; integrated_display_binding_drift; display_binding_tamper_refuses; existing ADD original/evidence/statistics tests | protocol-bound receipt/hashes; safety-bound fail-closed comparisons |
| Contained paths on every OS | project_path and both page/unblind validators | device names, any case/extension, rejected lexically before filesystem access; includes PRN and superscript digit aliases | applies to all existing configured paths | reserved_path_property; path_refuses_reserved_and_traversal; unblind_reserved_path_sibling; private_area_containment_enforced | safety-bound device namespace, not deployment configuration |
| Unchanged service/inference budgets | generator/review model/profile, device, geometry, seeds, workers/batch, sample_size/sample_seed/max_claude_calls; hard_cases | no runtime defaults or ceilings changed; existing validated schema/profile retained | existing example (50 sample, <=60 success/20 API errors, 300 images, 600 MB) | existing affected collector/a2/generator/configuration tests | configurable existing values; safety-bound approved ceilings |

Literal sweep: all added runtime strings are schema fields, fixed refusal/UI categories, neutral spatial enums, anonymous filenames or canonical JSON delimiters (protocol-bound); zero lock bytes, containment, allowed rights and equality checks are safety-bound. Existing endpoint/artifact identities and configurable profile defaults are unchanged. Fixture colors, IDs, tiny sizes and attack strings are test-only. No retained defect literal or new hidden deployment default. No new model/GPU/topology setting applies to this offline tooling delta.

### Fix and self-review coverage

| Finding/dimension | Root cause, class repair and sibling evidence | Result |
|---|---|---|
| S-01 licensing | Display-derived authority replaced with required raw machine identity plus all recognized rights reconciliation; cache retains evidence; missing/NC/ND/PD/PDM/unknown/conflicting/Unicode/markup/multi/version and Openverse nested rights probed | CPU PASS; upstream canonical contract unverified; real transport refuses |
| S-02 storage/lifecycle | Lock payload bypass removed; fresh 1-byte and resumed near-full storage, competing lock and exception release checked; existing atomic/report/review cap coverage retained | PASS |
| S-03 uniqueness | One per-concept digest set across queries/pages/APIs/URL and pixel aliases; new promoted-context matches remain pending; failed context writes do not count | PASS |
| S-04 authority | Exact reviewed manifest bytes, registered prompt context, current prompt hash and promoted approval revalidated; pending/promoted/context/origin/URL/pixel-alias drift refuses without replacement decisions | PASS |
| S-05 blinding/XSS | Explicit public projections; anonymous label/ADD IDs; private join; fixed diagnostics, numeric page-version grammar and neutral placement allowlist; input provenance excluded, user requirements/credits retained | PASS; actual browser visual QA not_run |
| S-06 display evidence | Private create-only receipt identifies exact page/manifest/case mapping; both original and displayed images rehashed at ingestion; source/candidate, integrated/standalone, receipt/page/export tampering checked | PASS |
| N-01 platform paths | Shared reserved-component helper used by collector, label and unblind path validators; case/extension/digit families and properties | PASS on Windows; Linux live not_run |
| Security/secrets/network | No credential inspection, real exchange, server, provider, download or GPU action. Existing SSRF/redirect/pinned transport tests retained with doubles | PASS scoped CPU |
| Budget/statistics | Sample/ledger limits, cannot_judge exclusion, CP boundary and non-retroactive completed_unverified remain covered; no statistical or model-quality acceptance inferred | PASS scoped CPU |
| Docs/configuration/Git | Row audit above; acquisition note corrects old unverified claims; only two authorized documents edited; PM files and Git metadata untouched | PASS; independent review/commit/push pending PM |

### Checks and retained evidence

Reports are under `.tmp/r3-e2e-a3/reports/`; exact pytest argv arrays (including
absolute interpreter/source/basetemp paths) are in `*-command.json`. Every run
asserted source origin and used one direct test command at a time, `-n 0`, under
the sandbox exception to the shared slot limiter. No faulthandler timer.

| Check | Actual result / report |
|---|---|
| Pre-fix retained probes, copied a2 bytes | 14 failed, 10 passed; `baseline-probes.txt`. Initial copy lacked tests.fixture_cleanup and exited during collection; repaired copy before trusting evidence. |
| Final affected selection | **482 passed in 47.91s**, `final-affected.txt`; collector, a2, ADD, generator, label and a3 modules only. Includes Hypothesis licence/path properties and Node DOM-double export. |
| Copied final source baseline | **113 passed in 9.84s**, `copy-baseline.txt`; a3 module plus reviewer cap target. |
| Targeted mutants | **10/10 killed**, `mutants.json` and `A3-M*.txt`/`Review-M*.txt`; manually inspected intended assertion failures, not just exit status. |
| Ruff check | `All checks passed!`, `ruff-check.txt`. |
| Ruff format --check | Exact stdout: **`11 files already formatted`**, `format-check.txt`. |
| Mypy changed runtime | `Success: no issues found in 7 source files`, `mypy-runtime.txt`; strict project config, namespace/explicit package bases, source-root MYPYPATH. |
| Mypy changed tests | `Success: no issues found in 4 source files`, `mypy-tests.txt`; retained `test-mypy.ini`, check_untyped_defs; no suppression added. |
| Example dry-run | Full subprocess exit captured in `final-check-commands.json`; `dry-run.txt` retains only safe summary. Earlier display-only shell pipe stopped after seven lines and is not successful-run evidence. |
| Byte/source freeze | `final-source-hashes.json`; changed Python/YAML/note LF checked. YAML newline normalization after tests changes no parsed setting. |

Execution entrypoints (from the worktree root, canonical interpreter):

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
& $python -B .tmp/r3-e2e-a3/run.py tests final-affected
& $python -B .tmp/r3-e2e-a3/mutants.py
& $python -B .tmp/r3-e2e-a3/static.py
```

Those executed wrappers are retained under `reports/` after cleanup, with cwd-based
root resolution for reproduction; their expanded commands/flags and exact mutant
replacements are retained. Python 3.12.10; pytest 9.1.1; Hypothesis 6.168.3;
Pillow 12.3.0; Pydantic 2.13.5; Ruff 0.16.7; mypy 2.3.1.

Mutant observations: M1 admitted all four missing/excluded/conflicting machine
identities; M2 stored 19 > 1 byte; M3 reported count 3 for one digest; M4 accepted
changed pending provenance/bytes; M5 exposed FLUX.2/Gemini ID; M6 accepted changed
display source/candidate; M7 admitted five device names. Reviewer cap mutant
stored an over-cap image; licence/path mutants failed their expected refusals.

Intermediate checks: a stale public-ID assertion and two legacy free-text
page-version fixtures failed after intentional contract changes and were updated;
final affected tests include them. Initial runtime mypy invocation lacked explicit
namespace bases/source-root MYPYPATH and was not valid type evidence. One converted
probe callback needed an explicit return type/body. No crash, hang or retry-away.
Prevention for PM lesson integration: copy root test helpers before collection;
use namespace-aware source-root mypy for these scripts; audit all version/ID fixtures
when tightening public projections. PM owns the lessons file, so it was not edited.

### not_run and operational handoff

- Downloads/image APIs/provider/Claude/GPU/model loading: prohibited. Live transport
  is additionally fail-closed pending canonical licence/rate evidence. The a2 PM
  download/Haiku commands remain historical instructions, **not executable approval
  on a3**. Do not enable or bypass the gate under this handoff.
- Numeric Openverse anonymous rates, server-side source parameter and stable Commons
  machine-identifier authority: unverified from accessible primary docs; no guessed
  query/rate/mapping is promoted to qualified evidence.
- Real browser rendering, Windows live network/provider processes, Linux/H200,
  quality and performance: not_run; tiny synthetic pixels/Node DOM double only.
- Full suite, CI, integration, fresh independent reviewers, commit/push: not_run;
  explicitly outside implementer scope and PM-owned. Branch is
  `r3-e2e-collector-20261009`, base HEAD `16162a1` over a2 `b4f8ee6`; changes uncommitted.
- Historical/unchanged mutants and unrelated tests: not_run; no changed target or
  new evidence. The specifically requested three reviewer mutants were replayed.
- Local profiles copied before a3 need explicit `add_review.binding_directory`.
  Existing approvals/exports without new bindings must be reviewed again; never
  manufacture their missing hashes. Arbitrary placement forms require an explicitly
  reviewed neutral region/box input. The note index and PM-owned files stay untouched
  under the user's narrower document scope.

### Handoff

- **Current status:** REVIEWING; CPU/source fix READY for independent review. Acquisition BLOCKED by primary-contract evidence, not qualified for download.
- **What was already done:** every triaged probe tracked; class/sibling/property tests; 482 affected tests and 113 copied baseline pass; 10 killed mutants; changed-file Ruff/mypy pass; research and row audit complete with unverified facts explicit.
- **What the next agent must do:** review only a3 delta and reports; resolve the Commons canonical-authority and Openverse anonymous-policy evidence before proposing a gate change; update ignored local binding paths; PM owns acceptance, integration and Git.
- **What must not be repeated:** no live calls/downloads until independent approval and readiness evidence; no full-suite/worktree replay, historical mutant replay, stale-review re-authoring, inferred model-quality pass or display-text licence fallback.

Cleanup receipt: `.tmp/r3-e2e-a3/reports/cleanup.json`; only task-owned scratch is removed,
small cited reports retained. All launched test/static/mutant commands completed; no
server, worker or detached process started. Removed 34,583 owned files and 7,305 directories, reclaiming 265,290,832 bytes (253.00 MiB); zero links traversed. Only the cited reports directory remains.


## a3 follow-up

This section supersedes a3's unconditional acquisition refusal and evidence blocker. Earlier a3 results remain historical; this follow-up changes no download authorization.

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

### Task brief

- **Task name:** PM readiness conditions, 2026-10-09; base cd781de.
- **Responsible role:** delegated implementer; PM owns independent acceptance and Git.
- **Task difficulty and assigned model:** a3 Astra/high assignment, Codex; high-risk follow-up; no subagents.
- **Reasoning effort and reason:** Astra/high assigned in the active a3 brief; network/rights integrity.
- **Preloaded skills:** repository config-audit and handoff-report, reused from a3.
- **Objective:** Replace unconditional refusal with strict rights reconciliation and bounded source throttling.
- **Current status:** REVIEWING; offline fix ready for independent review; PM decision pending user review.
- **What was already done:** a3 code/review/properties/mutants and primary documentation reused; current HEAD and clean scoped status verified.
- **Scope and affected files:** collector, tool_config, example profile, affected collector tests, task and acquisition note.
- **Expected output:** uncommitted fix, focused offline tests, targeted mutants, static checks and configuration audit.
- **Acceptance criteria:** every PM condition and sibling form tested; existing applicable a3 refusals retained; no live transport.
- **Constraints and security cautions:** No downloads/image API/provider/GPU calls, installs, Git writes or PM-owned edits; direct sequential sandbox pytest, no full suite.
- **What must not be repeated:** No invented upstream guarantee or anonymous numeric allowance; no loss of raw rights; no silent throttled-source drop.

### Research required before code

Reuse the primary Commons/Openverse pages; verify Retry-After numeric/HTTP-date semantics and installed parsing before code. Evidence below. The PM substitutes consistency checks for the unavailable stronger contract; that is a PM decision, not an upstream guarantee.

### Configuration impact

CollectorConfig.requests_per_second retains explicit profile 1.0 and gains a safety ceiling of 1.0 (slower overrides allowed). New required CollectorConfig.max_consecutive_throttles is a positive strict integer, example 3, per source across retries/requests. Existing retries/backoff/max_backoff_seconds govern finite retries and Retry-After wait/refusal. Required Commons Restrictions, singular rights and raw evidence are protocol/safety invariants, not deployment options. Optional Openverse deed derives a deterministic canonical attribution link from the explicit machine identity; all supplied raw fields retained. No model/device/geometry/batch/storage/sample/ledger caps or paths change. All settings are in configs/evaluation/r3-e2e-collector.example.yaml and get override/missing/refusal tests. Serial transport and per-source stop/report lifecycle are tested.

### Completion report

- **Work completed:** Removed the blanket refusal; Commons admits only singular machine/short/deed/terms/flags agreement with explicitly empty Restrictions. Full raw extmetadata/categories persist. Ambiguous supplementary licence prose, multiple licence claims and conflicting category/URL identities refuse before fetch. Openverse requires explicit machine/version, reconciles optional deeds, retains the full raw record and exact source filter.
- **Result and evidence:** Final rights delta 395 passed; affected a2 delta 47 passed; ADD's 29 passed in the earlier 466-test selection. Copied final follow-up baseline 91 passed; nine intended mutant kills. Ruff and both mypy selections pass. CPU synthetic evidence only.
- **Important changes and reasons:** Serial requests share pacing, bounded Retry-After and source throttle counts. Shared binary origins cannot bypass advice/stop through the other API. Source stops persist for the client/run and remain incomplete-concept evidence even if secondary results meet quota. Transport errors do not impersonate HTTP 503. Caps, quarantine, bindings and verdict semantics are unchanged.
- **Problems, risks and remaining work:** Upstream metadata remains fallible; PM chose consistency checks, not a stronger upstream guarantee. Unsupported/over-budget Retry-After and ambiguous supplementary rights conservatively stop/refuse. Old partial raw-evidence manifests fail closed; no migration or replacement approvals. Independent acceptance and user review of the PM decision remain pending.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Commons metadata limitations | https://www.mediawiki.org/wiki/Extension:CommonsMetadata#Returned_data, oldid 8636328; PM and agent retrieval 2026-10-09 | Rendered primary text | Exact excerpts: License is "a best guess at the license of the image"; "LicenseShortName is probably more reliable"; multi-licensed metadata: "these values are currently unreliable". No stronger guarantee asserted. | documented; PM consistency decision pending user review |
| Openverse limits | https://docs.openverse.org/api/reference/authentication_and_throttling.html ; retrieved 2026-10-09 | Complete primary article body | Exact excerpt: “The ‘scope’ defines the rate.” Observation: this page publishes no anonymous numeric limits. PM's 1 request/sec ceiling is local policy, not a claimed upstream allowance. | documented statement and observed absence |
| Retry-After | https://www.rfc-editor.org/rfc/rfc9110.html#name-retry-after ; retrieved 2026-10-09 | Primary RFC | Delay is an HTTP-date or nonnegative decimal seconds; applies to 503. Use existing bounded wait budget, refuse malformed/over-budget advice and stop the source rather than retry early. | documented and local safety policy |
| Prior external/source evidence | a3 research table and tests, CPython 3.12.10, Pillow 12.3.0, Pydantic 2.13.5 | Reused | Strict JSON/rights fields, storage, raw hashes and quarantine unchanged. | source-verified and CPU synthetic |
| Date parsing | Installed CPython 3.12.10 Lib/email/utils.py:313, inspected before runtime edits | Source: parsedate_to_datetime and format_datetime | Invalid parse raises ValueError; unknown zone can return naive datetime. Reject naive dates and require canonical format round-trip. Only IMF-fixdate admitted; other forms stop conservatively. | source-verified; synthetic date/refusal tests |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Pacing | collector.requests_per_second | Required strict float, >0 and <=1 | 1.0 | test_source_threshold_across_calls_and_isolation uses 0.5 and observes 2s; test_pacing_ceiling_refusals; test_required_transport_configuration | configurable; ceiling 1 safety-bound local PM policy |
| Throttle threshold | collector.max_consecutive_throttles | Required strict integer >=1, counts across calls/retries, separate sources | 3 | test_source_threshold_across_calls_and_isolation uses 2; test_throttle_threshold_refusals; test_required_transport_configuration; existing config override uses 4 | configurable; requiredness safety-bound |
| Retries/wait budgets | collector.retries, backoff_seconds, max_backoff_seconds | Existing validation retained; advice never truncated to budget | Existing explicit fields | test_retry_after_and_exponential_pacing overrides backoff 2; test_retry_advice_survives_exhausted_call overrides retries 0; test_unsafe_retry_after_stops_source; existing config overrides/refusals | configurable; HTTP status and Retry-After syntax protocol-bound |
| Serial admission/lifecycle | collector.request_timeout; source order/endpoints | Lock admission bounded by timeout; single exchange; stopped source/shared host cannot resume in this run | Existing timeout and Wikimedia-primary order | test_serial_requests_and_pacing_under_concurrent_callers; test_shared_binary_origin_cannot_bypass_stop_or_advice; test_stopped_source_incomplete_and_secondary_continues | configurable timeout; serial ownership and incomplete reporting safety-bound |
| Rights/raw evidence | collector.accepted_licenses, Candidate/manifest | Exact allowlisted identity; independent fields agree; Restrictions required empty; supplied optional deed agrees; full raw evidence | Existing accepted list; no mapping setting added | test_all_single_rights_identities; test_rights_reconciliation_property; restrictions/multilicensing/supplementary/Openverse refusals; test_raw_rights_and_attribution_persist_verbatim | identifier/version/deed grammar and field names protocol-bound; agreement/refusal safety-bound |
| Parser/lifecycle literals | No setting | Retry-After 128-character bound; zero elapsed wait/local transport-error sentinel; initial counts/times; exponential factor 2; fixed reasons/source keys | Not deployment choices | unsafe/date/exponential, non-throttle reset, exhausted-call and filled-quota tests | parser bound/sentinel safety-bound; exponential factor/schema/source keys protocol-bound |
| Models/devices/dtype/geometry/workers/batch, paths/storage/sample/ledger caps | Existing profile | Unchanged; no new hidden deployment choice | Existing values unchanged | Collector/a2/a3/ADD affected checks; no live inference claim | retained settings configurable; 300/600MB and 60/20 caps safety-bound |
| Fixtures | Tests only | Synthetic pixels, identities, clocks, HTTP and bounded thread barriers | Not runtime | New module autouse fixture forbids DNS/socket/real exchange | test-only; no artifact-bound value or known defect literal introduced |

An unclassified runtime literal, ignored configured field, hidden material default or missing override/failure test is a release blocker.

### Checks and retained evidence

Reports: `.tmp/r3-e2e-a3-followup/reports/`. Exact test commands are in
`*-command.json`; retained run.py/check.py/mutants.py reproduce scoped checks from
the worktree root with the canonical interpreter. Tests ran directly, sequentially,
-n 0 under the sandbox slot-limiter exception; import origin asserted for worktree
and copy. No faulthandler timers. Versions unchanged from a3.

| Check | Actual result and report |
|---|---|
| New regressions on copied cd781de | 15 failed, 9 passed in 2.12s; before-fix.txt; expected missing Restrictions, optional deed, ceiling and blanket-refusal failures |
| Five-module selection | 466 passed in 24.30s; final-affected.txt, before last supplementary-prose cases |
| Final rights delta | 395 passed in 15.79s; rights-delta.txt, collector/a3/follow-up, including five supplementary-prose cases and Hypothesis |
| Final affected a2 callers | 47 passed in 4.35s; a2-final-delta.txt; ADD's 29 passed in earlier selection, unaffected by final rights-only extension |
| Copied final baseline | 91 passed in 2.70s; copy-baseline.txt |
| Targeted mutants | 9/9 killed; mutants.json and F1-F9 logs; intended assertions inspected. F1 missing restrictions admitted; F2 wrong deed accepted; F3 multiple licence accepted; F4 missing stop; F5 early retry; F6 shared-origin early retry; F7 incorrect complete; F8 raw rights lost; F9 rate ceiling bypass. Copied source only, restored between cases. |
| Ruff check | All checks passed!; ruff-check.txt |
| Ruff format --check | Exact stdout: `6 files already formatted`; format-check.txt |
| Mypy runtime/tests | Success: no issues found in 2 source files / Success: no issues found in 4 source files; mypy-runtime.txt / mypy-tests.txt. One assignment ignore is limited to the test's instrumented lock double. |
| Example dry-run / freeze / cleanup | dry-run.txt, final-check-commands.json, final-source-hashes.json, cleanup.json |

Executed wrappers (retained under reports after cleanup), from the worktree root:

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
& $python -B .tmp/r3-e2e-a3-followup/run.py tests final-affected
& $python -B .tmp/r3-e2e-a3-followup/run.py tests rights-delta tests/unit/test_r3_e2e_collector.py tests/unit/test_r3_e2e_a3.py tests/unit/test_r3_e2e_a3_followup.py
& $python -B .tmp/r3-e2e-a3-followup/run.py tests a2-final-delta tests/unit/test_r3_e2e_a2.py
& $python -B .tmp/r3-e2e-a3-followup/mutants.py
& $python -B .tmp/r3-e2e-a3-followup/check.py static
```

Self-review: missing/conflicting/multiple/alias rights; exact raw evidence; serial
ownership and cleanup; search/binary throttle paths, repeated calls, separate
sources/shared hosts; incomplete reporting; configuration missing/override/refusal;
unchanged bindings/caps/statistics; document consistency. Initial Ruff naming and
Unicode-fixture findings corrected before final checks. No crash/hang, failed worker
or retry-away. All launched commands completed.

### not_run and handoff

- Image APIs, downloads, provider/Claude, GPU/model loading: **not_run**, prohibited.
- Full suite, CI, Linux/H200, browser visual QA, quality/performance: **not_run**, outside this offline delta.
- Prior a3/reviewer three mutants: **not_run** in this follow-up because targets are unchanged; their earlier results remain above. No redundant replay of historical probes now tracked.
- Independent acceptance, integration, commit/push: **not_run**, PM-owned. Branch r3-e2e-collector-20261009, base cd781de; follow-up changes uncommitted. No Git write.
- Ignored local profiles need required max_consecutive_throttles and requests_per_second <=1. Partial raw evidence or stale authority is refused, never automatically rewritten. Existing a3 binding-directory setup still applies.
- **Current status:** REVIEWING; offline fix READY for independent review. PM readiness decision pending user review; no download authorization inferred.
- **What was already done:** Consistency gates, raw evidence, bounded serial pacing/throttling and incomplete status implemented; applicable a3 refusals retained; affected tests, properties, nine mutants and static checks pass.
- **What the next agent must do:** Review follow-up delta/evidence; PM obtains independent acceptance and resolves pending user review before acquisition. Update ignored local profiles explicitly.
- **What must not be repeated:** No invented upstream guarantee/anonymous numeric allowance, live calls, full-suite replay, discarded raw rights, fabricated approvals or silent source drops.

Cleanup is limited to owned follow-up scratch, retaining cited small reports;
prior a3/reviewer evidence untouched. Receipt records exact reclaimed bytes.

## a4

### Task brief

- **Task name / role:** R3-E2E collector a4; delegated implementer, PM owns review and Git.
- **Model / tier / effort:** Claude Opus 5.5 (`opus-implementer-high`), tier 3; high-risk (licence compliance, network acquisition). No subagents.
- **Objective:** fix the PM-triaged list as classes: S-07 (P2), secondary licence claims (P2; Gemini G-P2-2 plus S-08), policy attribute text (P3; G-P2-1), redirect and mixed-source pacing test gaps (P3), S-07 literal classification. Requirements R-185 (210c) and 207b, quoted in the brief, unchanged.
- **Scope:** `scripts/r3_e2e/collect_references.py`; new `tests/unit/test_r3_e2e_a4.py`; fixtures in `test_r3_e2e_collector.py`, `test_r3_e2e_a3.py`, `test_r3_e2e_a3_followup.py`; this section. Docs/notes untouched (docs once, at acceptance).
- **Base:** HEAD `263016e`. Changes uncommitted; no Git writes.

### Research evidence

| Question | Source (accessed 2026-10-09, WebFetch, raw wikitext summarised by the fetch tool) | Exact strings found | Class |
|---|---|---|---|
| BY-SA deed and names | https://commons.wikimedia.org/w/index.php?title=Template:Cc-by-sa-layout&action=raw | `licensetpl_link`: `<nowiki>https://</nowiki>creativecommons.org/licenses/by-sa/` + version, then `/{country}/deed.en` only when a country is set; no trailing slash. `licensetpl_short`: `CC BY-SA ` + version + ` {{{country\|}}}`; `licensetpl_long`: `Creative Commons Attribution-Share Alike ` + version + ` {{{country\|}}}`; `link_req`/`attr_req` `true`. `deed.en` is hardcoded. | documented |
| BY deed and names | https://commons.wikimedia.org/w/index.php?title=Template:Cc-by-layout&action=raw | Same structure: `https://creativecommons.org/licenses/by/` + version; short `CC BY ` + version + country; long `Creative Commons Attribution ` + version + country. | documented |
| CC0 deed and names | https://commons.wikimedia.org/w/index.php?title=Template:Cc-zero&action=raw | link `http://creativecommons.org/publicdomain/zero/1.0/deed.en`; short `CC0`; long `Creative Commons Zero, Public Domain Dedication`; `link_req` and `attr_req` `false`; includes `{{CC-Layout}}` (not read). | documented |
| Class semantics | https://commons.wikimedia.org/wiki/Commons:Machine-readable_data (last edited 4 October 2026, 20:14) | `licensetpl_link` "The link to the license deed", example `www.creativecommons.org/licenses/by-sa/XXX/YYY` (no scheme, no trailing slash); `licensetpl` "should be a SINGLE license, not a multi license"; `licensetpl_long` example "Creative Commons Attribution-Share Alike 3.0". No example HTML block. | documented |
| CommonsMetadata copies span text verbatim into `LicenseUrl`/`LicenseShortName`/`UsageTerms`; whether it trims the trailing `{{{country}}}` space | Reasoned from class names (a3 review); extension source not read | Whitespace folded on short name and usage terms, so either output is admitted. | assumption |
| HTML parser failure mode | Installed CPython 3.12.10 `Lib/_markupbase.py:130-390`; probe: `HTMLParser().feed("<![foo[ x ]]>")` | Raises `AssertionError` (not `ValueError`); `close()` is required to flush text held behind an unterminated tag or entity. | source-verified; experiment |
| Openverse `attribution` text shape | Not read (network limited to the four pages above) | Fixture uses the assumed form "... is marked with CC BY 4.0 ... visit <deed>". | assumption |

Forms **confirmed** from documentation: `https://creativecommons.org/licenses/{by,by-sa}/<version>` (no slash) and `http://creativecommons.org/publicdomain/zero/1.0/deed.en`; short names `CC BY <v>`, `CC BY-SA <v>`, `CC0`; long names above. Forms **assumed** (PM-mandated in the brief, not observed in CommonsMetadata output): other scheme per family, `//`, trailing `/`, `/deed.<lang>` other than `en`, `/legalcode`; trimmed versus untrimmed country space.

### Configuration impact

None for user settings: no new or changed configuration field, profile or default. The accepted deed grammar, licence vocabulary and decode bound are fixed protocol/safety literals, not deployment choices (classified below). `collector.accepted_licenses`, pacing, throttle and byte settings are unchanged.

### Fix table and sibling sweep

| Finding / class | Root cause and class fix (`collect_references.py`) | Sibling sweep | Tracked tests (`test_r3_e2e_a4.py` unless named) |
|---|---|---|---|
| S-07 P2: real Commons rights forms refused | `license_identity` compared `urlsplit` parts to an invented `https` + trailing-slash path. Now an exact prefix (`https://`, `http://`, `//` + `creativecommons.org/`) plus exact family/version base plus an allowlisted suffix (empty, `/`, `/deed.<lang>`, `/legalcode`); `urlsplit` was dropped because it lowercases schemes and deletes tab/CR/LF. `commons_rights` folds whitespace in short name and usage terms; CC0 long name is the documented one; the invented `Creative Commons CC0 Waiver` is removed. | Openverse canonical deed (trailing slash, still admitted); cached-manifest revalidation (`Candidate.validate_identity` uses the same function); raw-JSON URL claim scan now strips trailing punctuation and reports `multiple_license_claims` instead of `license_url_mismatch` (Gemini P3); host case, `www.`, port, userinfo, query/fragment, `%2e`, `/./`, `//`, country ports, `legalcode.<lang>`, `/deed.en/`, combining marks refuse. | documented_commons_template_values_are_admitted (11 licences x country space); documented_commons_collection_outcome (3 images, 0 rejections); cc0_usage_terms_allowlist; usage_terms_whitespace_insensitive; deed_forms_never_cross_identity (property); collector `reject_license_url_mismatch` (+13 forms), `canonical_licenses` (+5) |
| Secondary licence claims P2 (G-P2-2, S-08) | Claim scan ran on raw JSON and only for `CC BY...`. New `text_views` reads every string as: fully entity-decoded source, and per decoding layer (at most 4, deeper refuses) the HTML data glued, data spaced, and markup text (tag/attribute names and values, comments, declarations); `fold` applies NFKD/NFKC, drops format (zero-width) and combining marks, casefolds and collapses whitespace. `refuse_foreign_claims` blanks only exact own mentions (own deed URL, own documented long name, own `CC` claim with exact family and version) and refuses any remaining licence sign: CC tokens incl. CC0/zero/NC/ND/PDM, NC/ND glued before CC/BY/SA or after BY/SA, `NonCommercial`, `NoDeriv`, `ShareAlike`, `public domain`, `Creative Commons`, GFDL/GPL/FAL/copyleft, `PD-*`, multi/dual licensing, foreign or unparsable CC URLs. Licence-word refusal now runs on the remainder, so own deed URLs (`/licenses/`) are no longer refused. | Commons supplementary fields (ImageDescription, Credit, Artist, Attribution, ObjectName, any non-rights key), page categories and `Categories`; **Openverse** non-rights fields (title, creator, tags, attribution, `meta_data` except `license_url`), inside `openverse_rights` so cached Openverse origins are revalidated too; `plain()` now flushes with `close()`. | second_licence_in_non_rights_field_refuses_before_fetch (44 forms x 6 fields); openverse_second_licence_refuses_before_fetch (44 x 4); own_licence_mention_is_not_a_second_claim (21 own forms + 9 category forms); obfuscated_second_claim_property; nc_nd_cannot_hide_in_supplementary_text (property); cached_openverse_origin_revalidates_supplementary_claims; openverse_own_attribution_text_admitted |
| Policy attribute text P3 (G-P2-1) | `policy_check` parsed a JSON dump and dropped attributes. Now scans every key and string leaf through `text_views`. | Commons and Openverse records; entity-encoded markup, comments, glued tags, fullwidth, zero-width. | policy_scans_markup_attribute_text (10 x 2 sources); policy_markup_control_admitted |
| New (found in sweep), P3: parser crash | CPython 3.12 `HTMLParser` raises `AssertionError` on `<![foo[`; it escaped every `except` in `collect` and would end the whole run. `_parse` converts it to `ToolError("unparseable_markup")`, a per-candidate rejection. | `plain()` (author/title/attribution) and all views share `_parse`. | unparseable_or_deep_markup_is_a_candidate_refusal |
| Test gaps P3 | No tracked 3xx or mixed-source pacing tests. | API and image hosts; real `_exchange` with a labelled connection double. | cross_host_redirect_refused_without_follow (301/302/303/307/308 x 4 hosts, one exchange); real_exchange_returns_redirect_without_second_request; openverse_to_commons_mix_keeps_configured_pacing (rates 0.25 and 1.0: every gap equals `1/rate`, Openverse Retry-After delays only Openverse, upload origin keeps pacing) |
| S-07 literal classification | Rows below split confirmed and assumed deed forms. | | |

Fail-closed invariant: in non-rights text the only admitted licence signs are exact mentions of the image's own reconciled identity; any other licence vocabulary, or an unparsable claim, refuses before the binary fetch. Known over-refusals (accepted, fail-closed): own licence named without its version for BY/BY-SA, "photo by NC/ND ...", "125 cc by ...", accented policy words, attribute values containing policy words (for example `title='User:Brandon'`). Residual (not fixed, no wrong-rights outcome because the reconciled rights fields still agree): cross-script confusables such as Cyrillic `СС0` are not mapped (NFKC does not fold them).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Accepted licences | `collector.accepted_licenses` (unchanged) | existing strict canonical subset | example YAML unchanged | existing every_configuration_override/refusal; `all_licences()` override admits all 11 documented identities | configurable |
| Documented deed forms (`https://.../licenses/{by,by-sa}/<v>`, `http://.../publicdomain/zero/1.0/deed.en`), short and long names | none (`DEED_PREFIXES`, `DEED_SUFFIX`, `LONG_WORDS`, CC0 terms) | exact host/family/version; suffix allowlist | not a setting | documented_commons_template_values_are_admitted; deed_forms_never_cross_identity | protocol-bound (confirmed from template source) |
| Assumed deed forms: other scheme per family, `//`, trailing `/`, `/deed.<lang>` other than `en`, `/legalcode` | none (same constants) | same exact host/family/version; cannot change identity | not a setting | canonical_licenses (assumed rows); deed_forms_never_cross_identity | protocol-bound (reclassified in a5, N-4: CC deed pages give the canonical trailing-slash URL and other-language deeds of the same licence; CommonsMetadata keeps only http/https `LicenseUrl`; review (a)) |
| Retained a3 usage-term forms (short name, canonical code, BY/BY-SA long name without version) | none | exact after whitespace folding | not a setting | rights_reconciliation_property; machine_license_versions_local_contract | protocol-bound (assumed, identity-equivalent) |
| Licence vocabulary and separators (`SEP`, `CC_CLAIM`, `CC_URL`, `FOREIGN_CLAIM`, `LICENCE_WORD`, `URL_TRAILER`, `OPENVERSE_RIGHTS_KEYS`) | none | regex grammar on folded text | not a setting | second_licence_*; own_licence_mention_*; properties | protocol-bound vocabulary; refusal is safety-bound |
| Decode depth `MAX_DECODE_ROUNDS = 4` | none | deeper nesting refuses `unbounded_markup_encoding` | not a setting | unparseable_or_deep_markup_is_a_candidate_refusal | safety-bound (bounded parser limit) |
| Parser failure category `unparseable_markup` | none | AssertionError from CPython parser mapped to a refusal | not a setting | same test; mutant M8 | protocol-bound category |
| CC0 `Copyrighted == "False"` expectation (unchanged a3 literal) | none | exact | not a setting | existing flag tests | defect (reclassified in a5, N-4; fixed in a5 F-1: CommonsMetadata emits `True` for CC0) |
| Pacing, throttle, retries, timeout | unchanged settings | unchanged | unchanged | new mixed-source test overrides `requests_per_second` 0.25 and `max_backoff_seconds` 10 | configurable |
| Test fixtures (documented template strings, attack strings, transport doubles) | tests only | | | | test-only |

No hidden default, ignored field or new deployment literal. Literal scan of the runtime diff found only the rows above.

### Checks and evidence

Canonical `.venv` Python 3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` at the tree's `src`; import origin asserted before every pytest run; every pytest command through `.tmp/pm-scripts/test_slot.py`, `-n 2`, `-o addopts=`, `-p no:cacheprovider`, basetemp/TEMP/TMP/Hypothesis storage under `.tmp/a4/`. No faulthandler timer. Runner: `.tmp/a4/run.py`; reports: `.tmp/a4/reports/` (argv in `*-command.json`).

| Check | Result (label) |
|---|---|
| Affected modules: a4, collector, a2, a3, a3_followup, add_review, generator | **1050 passed in 21.61s** (`affected-2.txt`; unit/mock_contract) |
| Copied-tree final baseline (a4 module) | 549 passed (`copy-baseline.txt`) |
| New regressions on HEAD collector source | 256 failed, 293 passed (`copy-head-source.txt`); Commons claim cases masked by the S-07 refusal of the new documented fixture |
| Same, with the HEAD-era trailing-slash fixture | **395 failed, 154 passed** (`copy-head-old-fixture.txt`): 138 Commons and 172 Openverse second-licence cases admitted, 31 own-mention cases refused, policy-attribute and parser cases fail; redirect and pacing tests pass on HEAD (test-gap closure, not behaviour change) |
| Targeted mutants (copied tree, focused tests only) | **10/10 killed** by the intended assertions (`mutants.json`, `M*.txt`): M1 deed suffix (DID NOT RAISE), M2 usage-terms whitespace, M3 format/combining-mark folding, M4 glued data view, M5 claim tail, M6 licence word on raw view (own URL refused), M7 policy without markup, M8 parser AssertionError (escaped), M9 Openverse sibling scan, M10 glued NC before CC |
| Ruff check (5 changed files) | `All checks passed!` |
| Ruff format --check | exact stdout: `5 files already formatted` |
| flake8 (5 changed files) | exit 0 (fixed a pre-existing E501 at `test_r3_e2e_a3_followup.py` admission-observer line) |
| mypy runtime / tests | `Success: no issues found in 1 source file` / `Success: no issues found in 4 source files` (`test-mypy.ini` from the a3 follow-up) |
| CRLF | none in changed files |

Final SHA-256: `collect_references.py` 40093b6b814ba6d33f481cf862f8a42731610aee3b2a9846d89c669e7f43d35a; `test_r3_e2e_a4.py` af356e3e4157c7421020838940b35e42c11d5242e99b100edb14ddb953bc0889.

### not_run

- Live Commons/Openverse API, downloads, DNS/TLS: prohibited. Template strings are documented; their exact CommonsMetadata output (trimming, scheme) is not observed.
- Reviewer probe files (`.tmp/review-claude-a3/reports/test_review_claude_a3.py`, Gemini table items): superseded by tracked a4 tests (decision 111).
- Explore-profile Hypothesis hunt: reviewer's role; derandomized `ci` properties only.
- Historical a1-a3 and reviewer mutants: targets unchanged except `license_identity`/`commons_rights` (covered by M1/M2 and the full affected selection).
- Full suite, CI, Linux, GPU, provider calls, browser: out of scope.
- Docs/notes/index/implementation-notes/lessons: deferred to the accepted attempt (decision 113).

### Open questions for the PM

1. Assumed deed forms (row marked defect): confirm from CC or CommonsMetadata documentation (needs WebFetch beyond the four pages) or remove them; they cannot change identity either way.
2. CC0 `Copyrighted`: the code requires `False` for CC0; the CommonsMetadata value for `{{Cc-zero}}` is unverified. If it is `True`, every Commons CC0 file still refuses (fail-closed, zero CC0 yield).
3. Openverse `attribution` text and `license_url` exact shapes (for example a `?ref=` query) are unverified; a query would refuse every Openverse candidate.

### Handoff

- **Current status:** REVIEWING; a4 fix ready for delta re-review (two reviewers, high-risk). No download authorization inferred.
- **What was already done:** all five triaged items fixed as classes plus one found sibling (parser crash); 1050 affected tests, HEAD baselines, 10 killed mutants, Ruff/format/flake8/mypy pass; research recorded above.
- **What the next agent must do:** re-review only this delta (decision 112); resolve the three open questions; then the accepted attempt or PM updates the acquisition note, notes index, `implementation-notes.md` and lessons.
- **What must not be repeated:** invented upstream shapes in rights fixtures; scanning licence claims on raw JSON only; `urlsplit` for deed identity; live calls before acceptance.

### Lessons learned (PM to append)

- Edit/Write tool input turned single-backslash `\uXXXX` escapes into literal characters (Ruff RUF001 caught it; a doubled backslash stayed literal text). Prevention: write non-ASCII test strings through a patch script using `chr(92)`, then check bytes or Ruff before tests.
- CPython 3.12 `HTMLParser` raises `AssertionError` for malformed marked sections, which escapes `ValueError` handlers. Prevention: wrap every metadata parser call and map it to a fixed refusal.
- A shared fixture change (S-07) masked the old-code baseline of unrelated regressions. Prevention: when a fix changes what a shared fixture is, also run the old code with the old-accepted fixture.

Cleanup: removed 9,699 owned scratch files, 430,488,723 bytes; zero links seen or traversed. Kept 45 files, 1,476,984 bytes (`.tmp/a4/reports/`, runner, mutant, HEAD-fixture and cleanup scripts, `test-mypy.ini`). Receipt: `.tmp/a4/reports/cleanup.json`. Nothing left running.

## a5

### Task brief

- **Task / role:** R3-E2E collector a5, redesign to a stated invariant after the a4 review chain (Claude Opus 5.5, `opus-implementer-high`, tier 3 second attempt; high-risk: licence compliance, network acquisition). Brief: `.tmp/codex-prompts/r3-e2e-collector-a5-opus.md`. No subagents.
- **Inputs:** `tasks/R3_E2E_COLLECTOR_A4_REVIEW_CLAUDE.md` (F-1, F-2, N-1..N-4), `tasks/R3_E2E_COLLECTOR_A4_REVIEW_GEMINI.md`, `.tmp/review-claude-a4/` probes. Requirements R-185 (210c) and 207b unchanged.
- **Scope:** `scripts/r3_e2e/collect_references.py`; new `tests/unit/test_r3_e2e_a5.py`; fixtures in `test_r3_e2e_a4.py`, `test_r3_e2e_a3.py`, `test_r3_e2e_a3_followup.py`; this section (plus N-4 reclassification of two a4 audit rows above). Base HEAD `521b67c`, uncommitted, no Git writes, no live calls.

### Admission invariant (stated in `refuse_foreign_claims` and tested)

An image is admitted only if (1) every structured rights field agrees on exactly one allowlisted identity (unchanged a4 reconciliation, F-1 flag fix) and (2) in every reading of every non-rights string (entity layers, HTML data glued and spaced, markup text, verbatim decoded source; each folded twice: format characters and standalone combining marks dropped, and replaced by spaces with letter-producing symbols set apart; NFKC, casefold, Cyrillic/Greek lookalike skeleton), after removing exactly the image's own canonical mentions, no licence-family sign remains. Own mentions: own deed URL (`license_identity`), and per identity only `cc <by|by sa> <version>`, `creative commons attribution [share alike] [<version>]`, `cc0|cc zero [1.0]`, `creative commons zero [public domain dedication]`, each bounded by non-alphanumerics and not followed by a digit. Family signs: any word made only of CC element codes and digits (`nc`, `by`, `sa`, `nd`, `cc`, `pd`, `zero`, `cc0`, `bync`, `nc4`; `sand` excepted because SA and ND never co-occur); any word starting with `cc`/`nc`/`nd` or ending with `cc`/`cc0`; `attribution`, `commercial`, `deriv`, `sharealik`, `copyleft`, `creativecommons`, `publicdomain`, `gfdl`, `odbl` anywhere in a word; whole words `agpl fal fdl gpl lgpl pdm`; `licen[cs]` anywhere (reason `ambiguous_supplementary_rights`); phrases `public domain`, `creative commons`, `share alike`, `rights reserved`, `art libre`, `free art`; a leftover CC version number (1.0, 2.0, 2.5, 3.0, 4.0); a copyright sign or `(c)`; any other `creativecommons.org` URL. Anything else refuses before the binary fetch. Openverse's generated `attribution` counts as an own mention only when it equals the documented template exactly (title and creator are scanned in their own fields). The Commons page title is now scanned too (fresh and cached).

### Research evidence

| Question | Source and version (accessed 2026-10-09, WebFetch; summaries by the fetch tool) | Finding | Class |
|---|---|---|---|
| CommonsMetadata `Copyrighted` (F-1) | `raw.githubusercontent.com/wikimedia/mediawiki-extensions-CommonsMetadata/master/src/TemplateParser.php` (master, about lines 486-488) | `$licenseData['Copyrighted'] = ( $licenseData['UsageTerms'] === 'Public domain' ) ? 'False' : 'True';` only when `UsageTerms` is set; field map `licensetpl_long`->`UsageTerms`, `licensetpl_attr_req`->`AttributionRequired`, `licensetpl_link`->`LicenseUrl`; trim `'/^\s+\|\s+$/'`. CC0 `UsageTerms` "Creative Commons Zero, Public Domain Dedication" (Template:Cc-zero, a4 research) gives `True`. | source-verified (extension source; no observed API payload) |
| Openverse attribution text | `github.com/WordPress/openverse` main: `api/api/models/media.py` (`attribution` property calls `License(license, version).get_attribution_text(title, creator, license_url)`); `packages/python/openverse-attribution/src/openverse_attribution/license.py` and `license_name.py` | Template `"{title} {creator} {marked-licensed} {license}. {view-legal}"`; title `f'"{title}"'` or `"This work"`; creator `"by {creator-name}"` or empty; `"is marked with"`/`"the terms"` for public-domain slugs, else `"is licensed under"`/`"a copy of this license"`; `"To view {terms-copy}, visit {url}."`; whitespace runs `\s{2,}` collapsed and ends stripped; display names `CC BY`, `CC BY-SA`, `CC0` plus ` <version>`; URL `https://creativecommons.org/<fragment>/` with no `?ref=`. | source-verified for main; that `PUBLIC_DOMAIN_SLUGS` contains `cc0` is confirmed by the schema example (review (c)); that the API `title`/`creator`/`license_url` fields equal the model values passed is an assumption (a mismatch only refuses) |
| Deed URL forms (N-4) | Review (a): CC deed pages `by-sa/4.0/deed.en` and `deed.de` (canonical URL with trailing slash), CommonsMetadata `LicenseUrl` http/https only | Reused, not refetched (decision 111) | documented (reviewer) |

### Fix table and sibling sweep

| Finding / class | Fix (`collect_references.py`) | Sibling sweep | Tracked tests (`test_r3_e2e_a5.py` unless named) |
|---|---|---|---|
| F-1 P2: invented CC0 `Copyrighted == "False"` (S-07 upstream-format class) | `commons_rights` requires `Copyrighted == "True"` for every family (cited source line); `AttributionRequired` stays `false` for CC0, `true` otherwise. | `AttributionRequired` from `licensetpl_attr_req` (correct already); `NonFree` absent from templates (unchanged: absent or `false`); Openverse has no flag. Fixtures corrected: `test_r3_e2e_a4.py` `documented()`, `test_r3_e2e_a3_followup.py` `rights_page()`, `test_r3_e2e_a3.py` `test_cc0_and_attribution_override`. | documented_cc0_copyrighted_true_is_admitted (collect, 1 image); rights_flags_follow_commonsmetadata (11 licences x `False`, empty, flipped attribution flag) |
| F-2 P2: qualifier next to own mention loses its anchor; bare foreign names | Replaced the blank-then-pattern grammar (`CC_CLAIM`, `FOREIGN_CLAIM`, `LONG_*`, `_claim_identity`) with `own_mentions()` removal plus the remainder invariant above. | Commons non-rights ext keys, `Attribution`, categories and `Categories`, page title (new); Openverse all non-rights fields incl. `meta_data`, attribution (exact-template carve-out); cached revalidation of both. Spelling class: glued words, symbol-made letters (U+2103), format characters and standalone combining marks between words (U+06DD, U+200B, U+0301), Cyrillic/Greek lookalikes (closes the a4 residual for those scripts), square CC (U+33C4). | review_forms_refuse_in_commons_and_openverse (110 forms: every review-listed and enumerated form x 3 own licences x both sources); review_form_refuses_before_fetch; nc_nd_next_to_own_claim_any_ascii_separator (33 separators x 3 templates x 3 licences x 2 sources); nc_nd_next_to_own_claim_unicode_separator (property, empty to 3 chars of P/S/Zs/Cf/Mn); sibling_forms_refuse (27 forms x 3 licences x 2 sources); commons_page_title_is_scanned_before_fetch; cached_commons_title_is_revalidated; openverse_* attribution tests |
| N-1 P3: no bare `BY-NC 4.0` test (reviewer R3 survived) | Covered by the element-run rule. | `BY-ND`, `SA-NC`, `NC-ND`, `BY`, `by-sa`, `BYNC`. | bare_by_nc_without_cc_refuses (9 forms x 3 licences x 2 sources) |
| N-4 audit wording | Two a4 rows reclassified in place above: assumed deed forms -> protocol-bound; CC0 `Copyrighted == "False"` -> defect (fixed by F-1). | | |
| Property (item 5) | | | invariant_own_licence_and_neutral_words_admitted (300 examples: own documented form + neutral words, both sources admitted); invariant_own_licence_plus_family_token_refused (400 examples: own form + any of 32 family forms + neutral words, arbitrary P/S/Z/Cf/Mn separators, both sources refused) |
| Self-review hunt finding (P2 class, fixed): glued `CC0NonCommercial` admitted; `Basenji` + U+06DD + `NC` admitted | Licence words matched inside words; `GLUED_CODE`; isolation view turns Cf/Mn into spaces. | `NonCommercialCC0`, `CC BY 4.0Attribution`, `NCphoto`, `cc0public domain`, `publicCC BY 4.0`, U+200B, U+0301. | sibling_forms_refuse rows; property separators now include Cf and Mn |

Also changed (fixture semantics, a4): `OWN_FORMS` drops `CC <b>BY</b> 4.0` and the mixed "Sand dunes; stand by; 125 cc engine; photo by Ann" string (now over-refused, listed below); `test_openverse_own_attribution_text_admitted` uses the documented "is licensed under ... a copy of this license" wording instead of the invented "marked with CC BY 4.0".

### Known over-refusals (fail closed, yield only; `test_known_over_refusals` pins 16 of them)

Standalone `by` ("Photo by Ann", "transferred from en.wikipedia by Ann"), `cc` ("125 cc engine"), `zero`, `sa` (for example `lang="sa"`), `2nd`/`22nd` (element run), `commercial`, `derive`/`derivative` prose, `attribution` anywhere, any `licen[cs]` word ("Licensed under CC BY 4.0", "this license"), a digit right after the own mention ("CC BY 4.0, 2019"), a stray CC version ("Bluetooth 4.0", "f/2.5"), `(c)`, version-less short names ("CC BY"), CC deed titles ("Attribution 4.0 International" even on CC-BY-4.0), tag-split own names in the verbatim source view ("CC <b>BY</b> 4.0"), "Public Domain Dedication" without "Creative Commons Zero", `www.`/`legalcode.<lang>` deed forms in text (a4), words starting with `cc`/`nc`/`nd` or ending with `cc`, Openverse records whose attribution differs from the generated template (including any title/creator mismatch), upload paths with a `/c/cc/` hash directory or UUID segments made of element codes (N-3). Admitted controls: "Sand dunes", "A Basenji dog in Kenya, 2019", Commons user links and description divs, "CC BY 4.0 International", "Version 1.2 of the photo".

Residuals (fail-closed side unaffected): non-English licence prose without CC element codes, licence words or a CC version (for example a localised name with no version); lookalikes outside the Cyrillic/Greek map (for example Cherokee or mathematical alphanumerics not folded by NFKC); `&` followed by text that forms an HTML entity changes the rendered text itself (rendered and source views agree, so no hidden claim).

### Configuration impact

None for user settings: no new or changed configuration field, profile or default. The rights grammar is protocol-bound to the CC, CommonsMetadata and openverse-attribution sources; the refusal vocabulary is a safety invariant.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Accepted licences | `collector.accepted_licenses` (unchanged) | existing | unchanged | `all_licences()` admits all 11 in a5 tests; existing refusal tests | configurable |
| `Copyrighted == "True"`, CC0 `AttributionRequired == "false"` | none | exact, case-insensitive (unchanged comparison) | not a setting | rights_flags_follow_commonsmetadata; documented_cc0_copyrighted_true_is_admitted; mutant M1 | protocol-bound (CommonsMetadata source) |
| Own-mention grammar (`own_mentions`, `SEP`, `EDGE_*`) | none | exact words, edges, digit lookahead | not a setting | invariant properties; sibling_forms_refuse; M4 | protocol-bound |
| Refusal vocabulary (`LICENCE_ELEMENTS`, `ELEMENT_RUN_WORDS`, `LICENCE_TOKENS`, `LICENCE_STEMS`, `GLUED_CODE`, `LICENCE_PHRASES`, `LICENCE_WORD`, `LICENCE_VERSION`, `COPYRIGHT_SIGN`) | none | regex on folded words | not a setting | review/sibling/bare/property tests; M2, M3, M8, M10 | protocol-bound vocabulary; refusal safety-bound |
| `CONFUSABLES` map, symbol/format/combining isolation view | none | fixed map, only Latin targets | not a setting | skeleton_and_symbol_isolation_are_fail_closed; M5, M6 | safety-bound |
| Openverse attribution template (`openverse_attribution`) | none | exact string equality | not a setting | openverse_* attribution tests; M7 | protocol-bound (openverse-attribution source) |
| Commons page-title scan | none | same invariant | not a setting | commons_page_title_*; cached_commons_title_*; M9 | safety-bound |
| Test fixtures and attack strings | tests only | | | | test-only |

Literal scan of the runtime diff (`git diff -U0 -- scripts/`) found only the rows above; no hidden default, ignored field or deployment literal.

### Checks and evidence

`.venv` Python 3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` at the tree `src`, import origin asserted by the runner before every pytest; every pytest through `.tmp/pm-scripts/test_slot.py` (max 1 slot during this task), `-n 2`, `-o addopts=`, `-p no:cacheprovider`, basetemp/TEMP/TMP/Hypothesis storage under `.tmp/a5/`. No faulthandler timer. Runner `.tmp/a5/run.py`; reports `.tmp/a5/reports/` (argv in `*-command.json`).

| Check | Result (label) |
|---|---|
| Affected modules (a5, a4, collector, a3, a3_followup, a2, add_review, generator), final code | **1348 passed in 24.66s** (`affected-final.txt`; unit/mock_contract). After the last parameter addition to one a5 test, `test_r3_e2e_a5.py` alone: **309 passed** (`a5-final.txt`) |
| Copied tree, unmutated a5 module | 300 passed (`copy-baseline.txt`; before the last N-1 parameters) |
| a5 module on HEAD collector source | **153 failed, 147 passed** (`copy-head-source.txt`): review forms, F-1, separators, bare codes, siblings, title scan, attribution, both properties fail on a4 code |
| Targeted mutants, final code (copied tree, focused tests only) | **10/10 killed** by the intended assertions: M1 CC0 `False` (rejection `rights_flag_mismatch`), M2 no element runs (reviewer R3 analogue; first survived, killed after adding `BY`/`by-sa`/`BYNC` to the N-1 test: 9 failed), M3 no version residue, M4 no left edge (`NCC BY 4.0`), M5 no isolation view (U+2103, U+06DD), M6 no confusables, M7 attribution always own (DID NOT RAISE), M8 no phrases, M9 no title scan (DID NOT RAISE), M10 stems prefix-only (glued forms). Round 1 (pre-hunt code) also killed an own-mention digit-lookahead mutant, only through the pinned over-refusal "CC BY 4.0, 2019" (`mutants-round1.json`) |
| Self-review hunt (random Hypothesis, 3 properties x 3000 examples, P/S/Z/Cc/Cf separators; `reports/test_a5_self_hunt.py`) | Found `CC0NonCommercial` and U+06DD gluing (fixed, now tracked); final two runs **3 passed** each (`self-hunt-3.txt`, `self-hunt-4.txt`) |
| Ruff check (5 files) | `All checks passed!` |
| Ruff format --check | exact stdout: `5 files already formatted` |
| flake8 (5 files) | exit 0 |
| mypy (`.tmp/a4/test-mypy.ini`) runtime / tests | `Success: no issues found in 1 source file` / `Success: no issues found in 4 source files` |
| CRLF / non-ASCII bytes in changed files | none / none |

Final SHA-256: `collect_references.py` dcdb46f45c3b34962fbcf1ce14035fdd2165f6c4569a66799275a7e11a3e65ac; `test_r3_e2e_a5.py` 6ff9d87b085faf7691614b34625932658d1303dd746a040652adaef15bc895e8; `test_r3_e2e_a4.py` 2c8908f7d9ad988cad27cef34de628562af42925d5348664921ecdb9c1abb311; `test_r3_e2e_a3.py` 2bbc0bd5ac5c585dbc1eb0e04568651e561abc3178847bbae255a1ed881387dd; `test_r3_e2e_a3_followup.py` 74ccba1094b7ad27ea7b395a6ac0cb72a9e3a96cfb2ddf5e9adc4d07c15c2174.

### not_run

- Live Commons/Openverse calls, downloads, DNS/TLS: prohibited. CommonsMetadata and Openverse outputs are inferred from source, not observed payloads.
- Reviewer probes `.tmp/review-claude-a4/reports/*`: superseded by tracked a5 tests (decision 111).
- a4 mutants M5, M6, M10 (targets deleted); a4 M1-M4, M7-M9 (targets unchanged or covered by the a5 affected run): not replayed. Reviewer R1 (`LONG_FOLLOWERS`, deleted) and R2 (equivalent): not replayed; R3 replaced by M2.
- Full suite, CI, Linux, GPU, provider calls: out of scope. Explore-profile hunts beyond the author's self-hunt: reviewer's role.
- Docs, notes, index, `implementation-notes.md`, lessons: deferred to acceptance (decision 113).

### Handoff

- **Current status:** REVIEWING; a5 redesign ready for review (high-risk: two reviewers). No download authorization inferred.
- **What was already done:** F-1, F-2, N-1, N-4 and the invariant property fixed as classes; two further sibling escapes found by the self-hunt and fixed; 1348 affected tests, HEAD baseline, 10/10 mutants, lint/format/flake8/mypy clean; research table above.
- **What the next agent must do:** review the a5 delta against the invariant (reviewers: hunt `refuse_foreign_claims` with own forms plus any family sign); if accepted, the PM updates the acquisition note, notes index, `implementation-notes.md` and lessons, then decides on the authorized download.
- **What must not be repeated:** blanking own mentions and then pattern-matching anchored foreign claims (an adjacent qualifier loses its anchor); invented upstream values in fixtures (CC0 `Copyrighted`, Openverse "marked with CC BY"); live calls before acceptance.

### Lessons learned (PM to append)

- A denylist of anchored foreign-claim patterns kept leaking adjacent and bare forms across three attempts. Prevention: state the allowlist invariant (remove exact own mentions, refuse any remaining family word) and test it with a property over separators, including empty, format and combining characters.
- Unicode separators can glue words (format characters dropped, compatibility symbols that decompose to letters) as well as split them. Prevention: fold each text twice (drop and space) and require both readings to pass.
- Write-tool content again turned a backslash-u escape for U+00A9 into a literal character. Prevention (a4 lesson holds): patch non-ASCII escapes with `chr(92)` and check bytes before tests.

Cleanup: removed 6,962 owned scratch files, 228,358,746 bytes (copied tree, basetemps, Hypothesis, Ruff and mypy caches); no links found or traversed. Kept 53 files, about 180 KB: `.tmp/a5/reports/`, `run.py`, `mutants.py`, patch scripts and `new_grammar.txt`. Nothing left running.

## a6

### Task brief

- **Task / role:** R3-E2E collector a6, targeted fix after the a5 reviews (Claude Sonnet 5.5, `sonnet-implementer-high`; high-risk: licence compliance). Brief `.tmp/codex-prompts/r3-e2e-collector-a6-sonnet.md`. Inputs: `tasks/R3_E2E_COLLECTOR_A5_REVIEW_CLAUDE.md` (F-A, N-A, N-C, N-E), `tasks/R3_E2E_COLLECTOR_A5_REVIEW_GEMINI.md`. Requirements R-185 (210c), 207b unchanged. Base HEAD `1aba11a`, uncommitted, no Git writes, no live API calls or downloads (WebFetch only for Unicode documents).
- **Scope:** `scripts/r3_e2e/collect_references.py`, `tests/unit/test_r3_e2e_a5.py`, this section. Invariant unchanged from a5: after removing exactly the image's own canonical licence mentions, the remainder of every normalised text field contains no licence-family sign; anything else refuses before the binary fetch. Over-refusal is acceptable and recorded.

### Research evidence

| Question | Source and version (accessed 2026-10-09) | Finding | Class |
|---|---|---|---|
| Which code points are licence or copyright symbols (F-A sweep) | UCD names and categories from CPython 3.12.10 `unicodedata` (Unicode 15.0.0), scan of all 0x110000 code points in `.tmp/a6/sweep.py`, `sweep2.py` | Names with COPYRIGHT/COPYLEFT: U+00A9, U+2117, U+1F12F. Creative Commons symbols (names carry no "CREATIVE COMMONS"): U+1F10D, 1F10E, 1F10F, 1F16D, 1F16E, 1F16F, U+229C. Circled/squared C that NFKC-folds to `c`: U+24B8, U+24D2, U+1F12B, U+1F132 (and U+1F152, U+1F172 by name). U+1F112 and U+249E decompose to `(c)`. U+33C4 folds to `cc` | UCD data (local, version 15.0.0) |
| Anything added after 15.0.0 | WebFetch of `www.unicode.org/versions/Unicode16.0.0/`, `Unicode17.0.0/`, `Unicode18.0.0/` (page summaries) and `Public/UCD/latest/ucd/NamesList.txt` (header NamesList-18.0.0, first 100,000 of 2,103,340 characters only) | The version pages list no individual characters, so absence of new rights symbols in 16.0-18.0 is NOT verified. NamesList 18.0.0 (read part) cross-references under U+00A9: U+2117, U+1F12F, U+1F1AD, U+24B8 | summary by the fetch tool; partial |
| Confusable letters for N-A | WebFetch of `Public/security/latest/confusables.txt`, header `Version: 18.0.0`, `Date: 2026-08-06, 01:05:35 GMT` (a pre-release header: the 18.0.0 page says "preliminary draft"; `security/17.0.0/confusables.txt` returned HTTP 404). Chunks 0-600,000 of 687,584 characters read with filtered line listings | Latin-letter targets for Cherokee (13A0-13F4), Lisu (A4D0-A4F4), IPA/Phonetic letters (for example `1D04 ; 0063`, `028F ; 0079`, `A731 ; 0073`, `A4E0 ; 004E`, `A4DA ; 0043`, `13DF ; 0043`) were taken from the listings. The file also has `24B8 ; 00A9` and `24C5 ; 2117`, which fed the symbol set. U+0274 is not a confusables.txt line, so Latin small capitals come from UCD names `LATIN LETTER SMALL CAPITAL <X>` | summary by the fetch tool (not raw bytes); a7 correction: the test checks the 25 small capitals against exact UCD names and, for every other key, only that it is a letter (Cherokee and Lisu: the script prefix of the UCD name) mapped to one ASCII character |
| Reviewer reproduction | `tasks/R3_E2E_COLLECTOR_A5_REVIEW_CLAUDE.md` F-A, N-A, N-C, N-E | Reused, not refetched (decision 111) | documented (reviewer) |

### Fix table and sibling sweep

| Finding / class | Fix (`collect_references.py`) | Sibling sweep | Tracked tests (`test_r3_e2e_a5.py`) |
|---|---|---|---|
| F-A P2: non-letter licence and copyright symbols (and circled C that `fold()` turns into `c`) | `LICENCE_SYMBOL_POINTS` (17 code points) and `PRE_FOLD` table applied at the start of `fold()`, before NFKD/NFKC/casefold: each symbol becomes ` (c-sign) `, which `COPYRIGHT_SIGN` refuses in the remainder. Applies to every view of every non-rights field and the Commons title, fresh and cached. Added: U+1F10D, 1F10E, 1F10F, 1F12F, 1F16D, 1F16E, 1F16F, 229C, 24B8, 24D2 (brief) plus the sweep additions below | Sweep list with UCD 15.0.0 names: U+2117 SOUND RECORDING COPYRIGHT; U+24C5 CIRCLED LATIN CAPITAL LETTER P (confusables.txt `24C5 ; 2117`); U+1F12B CIRCLED ITALIC LATIN CAPITAL LETTER C; U+1F132 SQUARED LATIN CAPITAL LETTER C; U+1F152 NEGATIVE CIRCLED LATIN CAPITAL LETTER C; U+1F172 NEGATIVE SQUARED LATIN CAPITAL LETTER C; U+1F1AD MASK WORK SYMBOL (NamesList cross-reference under U+00A9). Already refused, kept as is: U+00A9; U+249E and U+1F112 (decompose to `(c)`, now asserted); U+33C4 SQUARE CC (folds to `cc`, also a legitimate CC0 spelling, deliberately not a symbol); letter forms that fold to `c` (fullwidth, mathematical, U+2102, U+212D, U+216D, U+217D, U+1D9C, U+A7F2) stay letters. Closure check: no code point normalises (NFC/NFD/NFKC/NFKD, casefold) into a symbol (`closure.py`, and a tracked test) | licence_symbol_refuses_next_to_own_claim (17 symbols x 3 licences x 4 positions x 2 sources); licence_symbol_refuses_before_fetch; licence_symbol_names_are_ucd_names; runtime_symbol_set_equals_the_pinned_set; ucd_sweep_symbols_all_refuse (rescans the interpreter's Unicode data); no_codepoint_normalises_into_a_licence_symbol; parenthesized_c_keeps_its_copyright_form; sibling_forms_refuse (symbols alone, glued to a word, as `&#x..;` entities, reviewer compositions, in a tag); `SYMBOL_FORMS` also in the Hypothesis family list |
| N-C P3: version after a period (`.4.0:CC BY 1.0` on CC-BY-1.0) | `LICENCE_VERSION` lookbehind is `(?<![0-9])(?<![0-9]\.)` | `x.3.0`, `(.3.0`, `...2.0`, `a.2.5`, `.3.0 CC0` on CC BY, CC BY-SA and CC0; longer dotted number `1.2.4.0` stays admitted (control) | version_after_period_refuses (8 forms x 2 sources); neutral control "Build 1.2.4.0 of the photo" |
| N-E gaps | `photoCC0`, `photoCC` and the symbol/look-alike forms added to `SIBLING_FORMS` and `FAMILY_FORMS`; generated Openverse attribution followed by ` NC`, ` ND`, preceded by `NC `, or followed by U+1F10F | | R1 and R3 replays killed (below) |
| N-A residual: look-alikes outside Cyrillic/Greek | `CONFUSABLES` extended: 98 entries: 25 Latin small capitals (UCD names), 16 other Latin lookalikes, 31 Cherokee capitals, 26 Lisu (sources in the code comment); `PRE_FOLD` also maps the parenthesized letters U+249C-U+24B5 and U+1F110-U+1F129 (except `c`) to bare letters, so `(n)(d)` glues to `nd` | Cherokee keys are capitals because casefold maps small Cherokee to them; digit U+13CE (4) kept for versions | confusable_map_matches_ucd_names; confusable_letters_fold_to_latin (9 reviewer and mapping cases); lookalike_forms_refuse (5 forms x 3 licences x 2 sources); skeleton test (every key is a letter mapped to ASCII) |

### Known over-refusals added by a6

Any of the 17 symbols anywhere (including a lone circled P, squared C, mask work symbol and a CC badge glyph used as decoration), a licence version after a single period (`x.4.0`, `Photo.3.0`), and text made of Cherokee, Lisu or small-capital letters that spell a licence word. Realistic Commons and Openverse records carry none of these in plain descriptions; the cost is yield on rare records only.

### Residuals (recorded, not changed)

- N-B non-English NC/ND prose without CC code or version; N-D (other licence names, crafted own deed URL suffix, end-glued `PhotoNC`); N-F `policy_check` yield on Flickr-imported Commons files; N-G UUID over-refusal 3.6% (all out of scope, unchanged).
- Confusable map is partial: only Latin-letter targets were taken, and the confusables.txt listing came from fetch-tool summaries of a pre-release 18.0.0 header (not raw bytes). Not mapped: non-Latin targets, digits other than U+13CE, Coptic (U+2C97 and siblings), mathematical alphanumerics outside NFKC, Canadian Syllabics lookalikes, Arabic/Hebrew/CJK confusables. Fail-open class, P3, same level as the a5 residual.
- Symbols added to Unicode 16.0, 17.0 or 18.0 are not verified (version pages list no characters; NamesList read in part). `test_ucd_sweep_symbols_all_refuse` rescans whatever Unicode version the interpreter ships, so a newer Python fails visibly if it adds a code point matching the name patterns.

### Configuration impact

None for user settings: no new or changed configuration field, profile or default. The symbol set, confusable map and version grammar are safety-bound to the licence invariant and to Unicode data; versions are protocol-bound.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| `LICENCE_SYMBOL_POINTS` (17 code points), `SIGN_MARK`, `PRE_FOLD` | none | fixed table; runtime set equals the pinned test set | not a setting | licence_symbol_refuses_next_to_own_claim; runtime_symbol_set_equals_the_pinned_set; ucd_sweep_symbols_all_refuse; mutants M1, M2, M3 | safety-bound (R-185/207b: no rights sign beside the own licence; a deployment choice cannot weaken it) |
| Parenthesized-letter range maps (U+249C, U+1F110 bases, skip `c`) | none | arithmetic over two UCD blocks, test checks every letter | not a setting | parenthesized_c_keeps_its_copyright_form; lookalike_forms_refuse; mutant M4 | safety-bound |
| `CONFUSABLES` additions (98 entries) | none | every key a letter with a UCD name, mapped to one ASCII character | not a setting | confusable_map_matches_ucd_names; confusable_letters_fold_to_latin; lookalike_forms_refuse; mutants M7, M8, M9 | safety-bound (mapping data from UCD names and confusables.txt, residual partial) |
| `LICENCE_VERSION` lookbehind | none | regex | not a setting | version_after_period_refuses; neutral control `1.2.4.0`; mutants M5, M6 | protocol-bound grammar of CC versions, refusal safety-bound |
| `VERSIONS = {"1.0","2.0","2.5","3.0","4.0"}` (`collect_references.py` line 61) | none (the accepted set is `collector.accepted_licenses`, which can only narrow what this code allows) | membership test in `openverse_rights` and in the leftover-version regex | not a setting | `all_licences()` admits all 11 identities; openverse_version_outside_list_refuses; neutral control "Version 3.1 of the photo" (the leftover-version regex); mutant M11 | protocol-bound (Creative Commons licence version numbers: BY and BY-SA 1.0, 2.0, 2.5, 3.0, 4.0; CC0 1.0; no deployment choice) |
| Identity allowlist `{"cc0", "by", "by-sa"}` in `openverse_rights` (line 837) | none (`collector.accepted_licenses` selects among the 11 admitted identities) | exact set membership before any other rights check | not a setting | openverse_slug_outside_allowlist_refuses (`by-nc`, `by-nd`, `by-nc-sa`, `by-nc-nd`, `sampling+`, `nc-sampling+`, `pdm`, `cc0 `); mutant M10 is equivalent (below) | protocol-bound (Openverse `license` slugs) and safety-bound (207b: NC and ND are never admitted) |
| Test fixtures and attack strings | tests only | | | | test-only |

Literal scan of the runtime diff (`git diff -U0 -- scripts/`) found only the rows above; the 17 code points, the Cherokee/Lisu/Latin map entries and the lookbehind are the changed literals; no hidden default, ignored field or deployment literal.

### Checks and evidence

`.venv` Python 3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` at the tree `src`, import origin asserted by the runner (`.tmp/a6/run.py`, copy of the a5 runner) before every pytest; every pytest through `.tmp/pm-scripts/test_slot.py`, `-n 2`, `-o addopts=`, `-p no:cacheprovider`, basetemp/TEMP/TMP/Hypothesis storage under `.tmp/a6/`. No faulthandler timer. Reports in `.tmp/a6/reports/`.

| Check | Result (label) |
|---|---|
| Affected modules (a5, a4, collector, a3, a3_followup, a2, add_review, generator), final code | **1691 passed in 27.98s** (`a5-final.txt`; unit/mock_contract; 1676 before the audit-row tests were added) |
| a5 module alone, first run | 628 passed in 6.87s (`a5-first.txt`; now 643 tests with the audit-row cases) |
| a5 module (copied tree) on HEAD collector source | **307 failed, 321 passed** (`tree-head-source.txt`): symbol, look-alike, version-after-period, `photoCC0`, attribution-suffix and both property tests fail on a5 code |
| Mutants on changed lines (copied tree, focused a5 module) | **11/11 killed** (`mutants.json`): M1 drop U+1F16F (16 failed), M2 no `PRE_FOLD` translate (242), M3 sign mark replaced by `x` (235), M4 parenthesized `c` mapped (1: parenthesized_c_keeps_its_copyright_form), M5 single version lookbehind (1: the `1.2.4.0` control), M6 old version lookbehind (7), M7 drop U+0274 (9), M8 drop Lisu A4E0 (8), M9 drop Cherokee 13DF (8); replays **R1** (`GLUED_CODE` without `cc0?$`) killed (7 failed, `photoCC0`, `photoCC` and property) and **R3** (attribution `startswith`) killed (3 failed, the ` NC`/` ND`/U+1F10F suffix cases) |
| Audit-row mutants (added after the first run; copied tree) | M11 `VERSIONS` plus `3.1`: **killed** (neutral control "Version 3.1 of the photo", 1 failed; first survived until that control was added). M10 allowlist plus `by-nc`: **survives, equivalent**: `openverse_rights` passes the slug on to `license_identity`, whose regex (`CC-(BY\|BY-SA)-<version>`) raises `invalid_license` for `CC-BY-NC-4.0` anyway, so the allowlist at line 837 is defence in depth and the outcome is pinned by openverse_slug_outside_allowlist_refuses (`mutants2.json`) |
| Explore-profile run of the invariants (`--hypothesis-profile=explore`, `-k "invariant or unicode_separator or ucd"`) | 22 passed (`explore.txt`) |
| Ruff check (collector, a5 test) | `All checks passed!` (after fixing C420 `dict.fromkeys`) |
| Ruff format --check (collector, a5, a4, a3, a3_followup) | exact stdout: `5 files already formatted` |
| flake8 (2 files) | exit 0 |
| mypy (`.tmp/a4/test-mypy.ini`) collector and a5 test | `Success: no issues found in 2 source files` |
| CRLF / non-ASCII bytes in changed files | none / none |

Final SHA-256: `collect_references.py` 6518999a604cb41d4c021f437708c0317046df6b66387700f2e9eb7af24955bb; `test_r3_e2e_a5.py` 8b3c6126550291cd7e2a386b389c2b12f745c599f86c400e7fa82ef48371b84b (other test files unchanged since a5).

### not_run

- Live Commons/Openverse calls, downloads: prohibited. Full suite, CI, Linux, GPU: out of scope. Docs, notes, index, `implementation-notes.md`, lessons: deferred to acceptance (decision 113).
- Raw confusables.txt and full UnicodeData for Unicode 16.0-18.0 (WebFetch returns summaries; see residuals). Reviewer probes from `.tmp/review-claude-a5/`: superseded by tracked tests.
- a5 mutants M1-M10: targets unchanged except where replaced by M1-M9 above; not replayed.

### Handoff

- **Current status:** REVIEWING; a6 ready for a delta review (high-risk: licence compliance). No download authorization inferred.
- **What was already done:** (a6) F-A closed as a class (17 symbols checked before `fold()` can erase them, UCD sweep re-run in a test); N-C, N-E (R1 and R3 now killed) and N-A fixed; 1691 affected tests, HEAD baseline (307 fail), 11/11 symbol/look-alike/version/replay mutants plus M11 (M10 equivalent), lint/format/flake8/mypy clean; audit rows for `VERSIONS` and the identity allowlist added.
- **What the next agent must do:** review the a6 delta (`git diff -- scripts/r3_e2e/collect_references.py tests/unit/test_r3_e2e_a5.py`): hunt symbol and look-alike forms next to every own licence; check the confusable sources if raw bytes are available (the fetch tool only summarised). If accepted, the PM updates the acquisition note, notes index, `implementation-notes.md` and lessons, then decides on the authorized download.
- **What must not be repeated:** adding symbols one by one from the review list (use the UCD sweep test); normalising before checking symbols (NFKC erases circled C); taking confusable data from memory.

### Lessons learned (PM to append)

- Symptom: the refusal vocabulary only saw alphanumeric words, so licence symbols (CC icons, circled C) escaped for two attempts. Root cause: the invariant was written over words. Prevention: for any "no licence-family sign" invariant, add a symbol class to the pre-mortem and a test that rescans the interpreter's Unicode data by character name.
- Symptom: a symbol check placed after `fold()` could not see U+24B8 (NFKC makes it `c`). Prevention: check or substitute signs before normalisation.
- WebFetch summaries of large data files are not raw data: list the coverage (character ranges read) and keep every derived key under a name-based test.

Cleanup: removed about 5,900 owned scratch files, about 227 MB (copied tree, basetemps, Hypothesis and mypy caches); no links found or traversed. Mistake: the final sweep also deleted `.tmp/a6/reports/` (per-run outputs and `mutants.json`, `mutants2.json`); every result they held is recorded in this section, and only `reports/a5-final.txt` and `a5-final-command.json` were regenerated (rerun of the affected selection, same 1691 passed). Kept in `.tmp/a6/`: runner, mutant, sweep, closure and count scripts and the regenerated report. Nothing left running.

## a7

### Task brief

- **Task / role:** R3-E2E collector a7, redesign of the symbol rule to a category invariant after the a6 Opus FAIL (Claude Sonnet 5.5, `sonnet-implementer-high`, Sonnet attempt 2 of 2; high-risk: licence compliance). Brief `.tmp/codex-prompts/r3-e2e-collector-a7-sonnet.md`. Inputs: `tasks/R3_E2E_COLLECTOR_A6_REVIEW_CLAUDE.md` (F-B, N-1..N-4), `tasks/R3_E2E_COLLECTOR_A6_REVIEW_GEMINI.md`, reviewer probes `.tmp/review-opus-a6/` (starting point of the tracked tests). Requirements R-185 (210c) and 207b unchanged. Base HEAD `fca45d9`, uncommitted, no Git writes, no live API calls, downloads or network.
- **Scope:** `scripts/r3_e2e/collect_references.py`; `tests/unit/test_r3_e2e_a5.py` (obsolete list assertions replaced, generators widened); new `tests/unit/test_r3_e2e_a7.py`; this section. Out of scope, recorded residuals: N-4 dict keys, N-B, N-D, N-F, N-G.

### Invariant as implemented (`is_licence_sign`, `SIGN_TABLE`, `COPYRIGHT_SIGN`)

Every character of every scanned text view is classified on the raw text at the start of `fold()` (before NFKD, NFKC, casefold or the confusable map can drop or rewrite it, reviewer mutant RM1). A character is a **licence sign**, and is replaced by a spaced copyright sign that `refuse_foreign_claims` refuses in the remainder (after the image's own canonical mentions are removed), when it is:

1. of general category **Me**, **Co**, **Cn** (unassigned in the interpreter's UCD) or **Cs** (unpaired surrogate; added by a7, a superset of the brief);
2. of category **So** unless listed in `NEUTRAL_SYMBOLS` (below), which covers the CC and copyright symbols, circled, squared, parenthesized and regional-indicator letters and keycaps as a class;
3. any non-number (category other than No) character of Enclosed Alphanumerics U+2460-24FF or Enclosed Alphanumeric Supplement U+1F100-1F1FF, which `NEUTRAL_SYMBOLS` cannot override;
4. (sibling sweep, not in the brief) an **Sm** operator whose UCD name has the word CIRCLED or SQUARED (36 code points; U+229C CIRCLED EQUALS, the ND sign, is Sm, not So) or an **Mn** combining overlay (14 code points whose name ends in OVERLAY: `$` + U+0338 is a crossed dollar without any Me mark);
5. words, copyright sign and version rules unchanged; `COPYRIGHT_SIGN` now also matches `c`, reversed c U+2184 or open o U+0254 (casefold targets of U+2183 and U+0186) inside any Ps/Pi ... Pe/Pf bracket pair with optional spaces (N-1).

Unicode 15.0.0 (`unicodedata.unidata_version`, CPython 3.12.10): 971,556 of 1,114,112 code points are signs by rule (So 6,632, Cn 825,345, Co 137,468, Cs 2,048, Me 13, Sm 36, Mn 14). `LICENCE_SYMBOL_POINTS` and `PRE_FOLD` are deleted; the 17 reviewer/a6 points are now a pinned test subset (`LICENCE_SYMBOLS` in `test_r3_e2e_a5.py`) that must be signs by rule.

**Deviation recorded:** the brief's rule 3 says to map enclosed letters to their bare letter first and then refuse them by rule 2. Both paths refuse the view, so the mapping cannot change an outcome and was not added; rule 3 is implemented as an override that the allowlist cannot weaken (`test_allowlist_cannot_override_the_enclosed_blocks`, mutant M7) and element-code spellings in all eight enclosed alphabets are tested directly.

### So allowlist (`NEUTRAL_SYMBOLS`; each entry pinned in `test_neutral_symbol_allowlist_is_pinned_and_reasoned`)

| Code point | UCD name | Reason (kept in the code) | Evidence class |
|---|---|---|---|
| U+00B0 | DEGREE SIGN | temperatures, camera and GPS angles; found by the reviewer in realistic own-work records | reviewer reproduction (a6 review), reasoned |
| U+2116 | NUMERO SIGN | Cyrillic and Romance numbering ("No. 3"); found by the reviewer in realistic records | reviewer reproduction, reasoned |

Nothing else was added: I have no observed Commons or Openverse payload that proves another symbol, so every other So character stays refused and is listed as an over-refusal below for the PM.

### Research evidence

| Question | Source and version (accessed 2026-10-09/10) | Finding | Class |
|---|---|---|---|
| Which characters are Me, Co, Cn, Cs, So, Sm-enclosed, Mn-overlay; which blocks hold enclosed letters | CPython 3.12.10 `unicodedata` (UCD 15.0.0), full scan of all 0x110000 code points (`.tmp/a7/counts.py`, output `reports/counts.txt`) | Me = 13 (U+0488-0489, 1ABE, 20DD-20E0, 20E2-20E4, A670-A672); So = 6,634; U+2460-24FF = 82 No + 78 So; U+1F100-1F1FF = 187 So, 56 Cn, 13 No; Ps/Pi = 91 and Pe/Pf = 87 characters, all in plane 0 | UCD data (local, version 15.0.0) |
| Are the 17 a6 points covered by the category rule | same scan | 16 are So; U+229C is Sm (hence rule 4) | UCD data |
| Remaining shapes outside the rule | `.tmp/a7/sweep.py` over every code point whose name mentions CIRCLED, SQUARED, PARENTHESI, NEGATIVE, REGIONAL, ENCLOS, SLASH, OVERLAY, STROKE, COPY, DOLLAR, EQUALS, PROHIBIT, HUMAN and similar | Not signs by rule and admitted: ordinary Sc/Sm/Sk, accents, letters with strokes, double-width punctuation; no further circled, squared, enclosing, overlay or copyright shape (report `sweep.json`) | UCD data, name-based sweep |
| Unicode 16-18 additions | not fetched (version pages list no characters, a6 research) | Cn refusal makes any code point unassigned in the interpreter fail closed; a newer interpreter re-runs the sweeps | assumption, residual |
| Reviewer reproductions (RM1, RM3, probes) | `tasks/R3_E2E_COLLECTOR_A6_REVIEW_CLAUDE.md`, `.tmp/review-opus-a6/` | Reused, replayed as M10 and M14 | documented (reviewer) |

### Fix table and sibling sweep

| Finding / class | Fix | Sibling sweep | Tracked tests (`test_r3_e2e_a7.py` unless named) |
|---|---|---|---|
| F-B P2: signs as a class (Me marks, enclosed letters without decomposition, regional indicators, U+1F15F) | Category invariant above, applied before any normalisation | Me x {C, c, $, =, P, 0, reversed c} for all 13 marks; So (all 6,632 non-allowlisted) in both positions; all non-number characters of both enclosed blocks; Co (all of the BMP private use area, samples from planes 15-16); Cn (every 997th unassigned code point over all planes plus noncharacters); Cs; Sm circled/squared (36); Mn overlay (14) x 6 bases; enclosed-letter spellings (nc, nd, by, sa, by-nc, sa nd) in 8 alphabets glued, mixed with plain letters and spaced; parenthesized letters; keycap; flags | every_me_mark_on_every_base_refuses (39: 13 marks x 3 licences x 7 bases x 2 positions x 2 sources); composed_sign_refuses_before_fetch (5); overlay_on_every_base_refuses (42); enclosed_operators_refuse; every_so_outside_the_allowlist_refuses_in_both_positions; sampled_so_characters_refuse_in_both_sources; every_non_number_in_the_enclosed_blocks_refuses; enclosed_letter_spellings_of_element_codes_refuse (24); enclosed_styles_are_consecutive_ucd_letters; private_use_*; unassigned_code_points_refuse_across_all_planes; allowlist_cannot_override_the_enclosed_blocks; allowlist_is_the_only_lever_for_other_so; signs_are_set_before_normalisation (RM1); no_codepoint_normalises_into_a_licence_sign (whole UCD, NFKC and NFKD); `test_r3_e2e_a5.py`: licence_symbol_names_are_ucd_names, parenthesized_letters_are_all_licence_signs |
| Generators (why F-B was missed) | `SEPARATOR_CHARS` adds Me, Co, Cn (So was present); `FAMILY_FORMS` adds Me/overlay compositions, negative circled/regional/circled spellings of nd, bracket forms; new properties over arbitrary Me/Co/Cn/So characters, base + Me/Mn-overlay, enclosed spellings in 8 alphabets, 98 bracket forms | self-hunt: the 7 properties at 3,000 random examples each, 7 passed (`reports/hunt.txt`) | property_any_sign_character_beside_the_own_licence_refuses; property_base_plus_combining_mark_beside_the_own_licence_refuses; property_enclosed_letter_element_codes_refuse; property_bracketed_c_forms_refuse; a5 invariant and separator properties |
| N-1 P3: `(ↄ)`, `(ɔ)`, ornament and spaced brackets | `COPYRIGHT_SIGN` matches the sign or [c, U+2184, U+0254] inside any Ps/Pi ... Pe/Pf pair with optional spaces | 7 bracket pairs (round, square, curly, fullwidth, ornament U+2768/2769, angle U+27E8/27E9, guillemets) x 7 c-shapes (c, C, U+2184, U+2183, U+0254, U+0186, Cyrillic es) x with and without spaces = 98, x 3 licences x 2 sources x 2 positions; bracket class vs whole UCD | bracketed_c_forms_refuse; bracket_class_covers_the_ucd; bracket_letters_without_a_bracket_are_admitted (controls) |
| N-2 P3: RM3 survived | refusal case `"CC BY 2.0 " + U+13CE + ".0"` on CC-BY-2.0 | control: plain `CC BY 2.0` admitted | cherokee_digit_makes_a_foreign_version |
| N-3 wording | comment in `collect_references.py` corrected (above `CONFUSABLES`); a6 research-table claim corrected in place | the test derives the 25 small capitals from exact UCD names and checks only letter category, script prefix (Cherokee, Lisu) and one ASCII target for every other key; not strengthened because most targets are not derivable from names | `test_confusable_map_matches_ucd_names` (unchanged) |
| Changed a6 behaviour | U+33C4 SQUARE CC (So) is refused on CC0 too; a6 had admitted it as a spelling of CC0 | `chr(0x33C4) + " zero"` still refused everywhere (`CC0_SPELLINGS` in the a5 test shrinks to the Cyrillic spelling) | sibling_forms_refuse |

### Known over-refusals (fail closed, yield only; pinned by `test_known_over_refused_symbols`)

Every So character except the two allowlisted: male and female signs (U+2642/2640, for example "male (♂)" in species descriptions), registered and trade mark signs, degree Celsius and square units (U+2103, U+338F, U+33A1), parenthesized ideograph stock (U+3231, Japanese company names), stars, notes, check marks, emoji, keycaps, flags (regional indicator pairs), any private use or unassigned code point, any Sm circled/squared operator, any Mn overlay, bracketed or spaced `(c)`/`[c]`/`{c}` (a list item "(c)" was already refused), plus the a5/a6 list. Realistic own-work text in Latin, Cyrillic, Greek, Japanese, Devanagari, Arabic, Vietnamese, NBSP, U+2011, combining accents, degree and numero signs stays admitted (`test_realistic_own_work_text_is_admitted`, 11 texts x 3 licences x 2 sources). **I have no observed payload showing a whole source refused for documented output**; candidates for the allowlist if the PM sees them in a real payload: U+2642, U+2640, U+2103, U+2109, U+338F-33A1 (each a neutral So character, each needs a pinned name and reason). Decision for the PM; not added without evidence.

### Residuals (recorded, not changed)

- N-4 dict keys, N-B, N-D, N-F, N-G (out of scope, unchanged from a6).
- Unicode 16-18 characters are unassigned (Cn) in this interpreter, so letters of scripts added after 15.0.0 are refused as well as any new sign (fail closed; a newer interpreter re-runs the UCD sweeps).
- Signs rendered by sequences of ordinary characters ("(" + "c" + ")" is covered; "C" + ")" or a figure built from ASCII art is not), and bare lookalike letters outside the confusable map (a6 residual) remain.
- Invisible tag characters (Cf, U+E0020-E007F) are dropped by `fold()` as before; they render nothing.

### Configuration impact

None for user settings: no new or changed configuration field, profile or default. The category rule and the So allowlist are safety-bound to R-185/207b and the Unicode data; the allowlist is not a deployment choice.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Category set Me, Co, Cn, Cs and the So rule (`is_licence_sign`) | none | fixed rule on the interpreter's UCD | not a setting | every_me_mark_on_every_base_refuses; private_use_*; unassigned_*; every_so_outside_the_allowlist_refuses_in_both_positions; mutants M1-M5 | safety-bound (R-185, 207b) |
| `NEUTRAL_SYMBOLS` (U+00B0, U+2116) | none | pinned names and reasons in a test; cannot hold enclosed-block characters | not a setting | neutral_symbol_allowlist_is_pinned_and_reasoned; allowlisted_symbols_are_admitted_in_both_sources; allowlist_cannot_override_the_enclosed_blocks; allowlist_is_the_only_lever_for_other_so; mutants M6, M7, M15 | safety-bound (reviewed neutral symbols) |
| `ENCLOSED_BLOCKS` (U+2460-24FF, U+1F100-1F1FF) | none | whole-block test over the UCD | not a setting | every_non_number_in_the_enclosed_blocks_refuses; circled_numbers_are_numbers_not_signs; mutant M7 | protocol-bound (Unicode block ranges) with safety-bound use |
| `ENCLOSURE_NAME`, `OVERLAY_NAME` (Sm circled/squared, Mn overlay) | none | UCD names | not a setting | overlay_and_operator_sets_are_the_ucd_sets; overlay_on_every_base_refuses; enclosed_operators_refuse; mutants M8, M9 | safety-bound |
| `SIGN_MARK` (U+00A9), `SignTable`, translate at the start of `fold()` | none | sign set before normalisation | not a setting | signs_are_set_before_normalisation; mutants M10 (RM1 replay), M16 | protocol-bound (the sign) and safety-bound (order) |
| `bracket_class` scan bound `range(0x20000)`, `C_SHAPES` (c, U+2184, U+0254), `COPYRIGHT_SIGN` | none | whole-UCD coverage test for brackets | not a setting | bracketed_c_forms_refuse; bracket_class_covers_the_ucd; mutants M11-M13 | safety-bound (all current brackets are in planes 0-1; the test rescans the full range) |
| `CONFUSABLES` key `0x13CE: "4"` (unchanged value) | none | map | not a setting | cherokee_digit_makes_a_foreign_version; mutant M14 (RM3 replay) | safety-bound |
| Deleted: `LICENCE_SYMBOL_POINTS`, `PRE_FOLD`, parenthesized-letter range map | | | | covered by the rule; pinned subset in the a5 test | |
| Test fixtures and attack strings (including the multilingual fixtures) | tests only | | | | test-only |

Literal scan of the runtime diff (`git diff -U0 -- scripts/`): the literals are the rows above; no hidden default, ignored field or deployment literal.

### Checks and evidence

`.venv` Python 3.12.10, `unicodedata.unidata_version` 15.0.0; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` and `-o pythonpath` at the tree `src`, import origin asserted by the runner (`.tmp/a7/run.py`) before every pytest; every pytest through `.tmp/pm-scripts/test_slot.py`, `-n 2`, `-o addopts=`, `-p no:cacheprovider`, basetemp/TEMP/TMP/Hypothesis storage under `.tmp/a7/`. No faulthandler timer. Reports in `.tmp/a7/reports/`.

| Check | Result (label) |
|---|---|
| a7 module alone | **209 passed in 7.73s** (`a7-final.txt`; unit/mock_contract/property) |
| Affected modules (a7, a5, a4, collector, a3, a3_followup, a2, add_review, generator), final code | **1899 passed in 29.22s** (`affected-final.txt`) |
| a7 and a5 modules (copied tree) on HEAD (a6) collector source | **159 failed, 692 passed** (`tree-head-source.txt`; 31 fail on the missing `is_licence_sign` / `NEUTRAL_SYMBOLS` names and 128 are behavioural: a6 admits the Me-mark, overlay, enclosed-spelling, bracket, composed-sign and So cases, and the four new properties fail) |
| Targeted mutants on changed lines (copied tree, focused a7 + a5, `-x`) | **16/16 killed** (`mutants-all.json`): M1 no Me, M2 no Co, M3 no Cn, M4 no Cs, M5 So never a sign, M6 allowlist ignored, M7 no block override (killed only by allowlist_cannot_override_the_enclosed_blocks), M8 no overlay clause, M9 no Sm-enclosed clause, **M10 = reviewer RM1 replay** (signs set after normalisation), M11 no Pi/Pf-style initial brackets, M12 no open o, M13 no spaced brackets, **M14 = reviewer RM3 replay** (drop the Cherokee four), M15 drop numero, M16 sign mark not a sign |
| Self-hunt (7 properties x 3,000 random examples, seed 0; `hunt.py`) | 7 passed (`hunt.txt`); `--hypothesis-profile=explore` on the same selection: 7 passed (explicit per-test settings override the profile, so the hunt copies raise `max_examples`) |
| Sibling sweep over every shape-named code point (`sweep.py`) | no further circled, squared, enclosing, overlay or copyright shape admitted (`sweep.json`) |
| Ruff check (collector, a5, a7) | `All checks passed!` |
| Ruff format --check (collector, a5, a7, a4, a3, a3_followup) | exact stdout: `6 files already formatted` |
| flake8 (3 files) | exit 0 |
| mypy (`.tmp/a4/test-mypy.ini`) collector, a5, a7 | `Success: no issues found in 3 source files` |
| CRLF / non-ASCII bytes in changed files | none / the six multilingual fixture strings in `test_r3_e2e_a7.py` only (CLAUDE.md section 1) |

Final SHA-256: `collect_references.py` 4637572adb79545083b7c1be1a88e683608123e48948e8c2a7770ecf2223cfab; `test_r3_e2e_a5.py` f50f545efae7c2903eb93049f3d590a7d7a0c3c9654bbc4ad72d62d84fee034b; `test_r3_e2e_a7.py` 0d3346c4150d2c17a6e22f34523baedd40f26e8c32e2a6c0cf8bb42f17d755f5 (other test files unchanged since a5).

### not_run

- Live Commons/Openverse calls, downloads, DNS/TLS: prohibited. Full suite, CI, Linux, GPU, provider calls: out of scope.
- Unicode 16-18 data and raw confusables.txt (no network); Python 3.13+ re-run of the sweeps.
- Reviewer probes `.tmp/review-opus-a6/`: superseded by tracked tests (decision 111); the probe's end-to-end collect cases are `test_composed_sign_refuses_before_fetch`.
- a6 mutants M1-M11 and R1/R3: targets deleted or covered by the affected run; not replayed except the reviewer's RM1 (M10) and RM3 (M14).
- Docs, notes, index, `implementation-notes.md`, lessons: deferred to acceptance (decision 113).

### Handoff

- **Current status:** REVIEWING; a7 ready for review (high-risk: licence compliance). No download authorization inferred.
- **What was already done:** F-B closed as a class (category invariant before normalisation, UCD-derived tests, generators widened), N-1, N-2, N-3 fixed, sibling classes (Sm enclosed operators, Mn overlays, Cs) added, 16/16 mutants incl. RM1/RM3 killed, 1899 affected tests, HEAD baseline fails, lint/format/mypy clean.
- **What the next agent must do:** review the a7 delta (`git diff -- scripts/r3_e2e/collect_references.py tests/unit/test_r3_e2e_a5.py` and the new `tests/unit/test_r3_e2e_a7.py`): hunt sign shapes outside categories Me/Co/Cn/Cs/So, Sm-enclosed and Mn-overlay; decide whether to add observed neutral So symbols (male/female, degree Celsius, square units) to the allowlist; if accepted, the PM updates the acquisition note, notes index, `implementation-notes.md` and lessons, then decides on the authorized download.
- **What must not be repeated:** adding code points one by one from a review list; normalising before classifying; trusting a probe list instead of a whole-UCD test; a generator without Me, Co, Cn and enclosed letters.

### Lessons learned (PM to append)

- Symptom: licence signs escaped a third time (composed with combining enclosing marks, as enclosed letters without decomposition). Root cause: a code-point denylist instead of an invariant over Unicode categories. Prevention: classify by category and block on the raw text before normalisation, test against the interpreter's whole UCD, and put the same categories in the property generators.
- A category rule needs an explicit, pinned allowlist for the symbols real data carries (name, reason, test) and a statement of which rules the allowlist cannot override.

Cleanup: removed 6,120 owned scratch files, 227,391,720 bytes (copied tree, basetemps, Hypothesis, Ruff and mypy caches, superseded intermediate reports); no links found or traversed. Kept 57 files, 225,272 bytes, in `.tmp/a7/`: runner, mutant, baseline, hunt, sweep, count and patch scripts and `reports/` (cited results). Nothing left running.
