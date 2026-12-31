> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E collector a2 independent Sol review

**Verdict: FAIL. The PM must not run the download on this revision.**

Reviewed `b4f8ee664c312988d5df6b18d9988ca07fb3a0a2` against
`049b7d2efd2b209f0a9dd2be2604bbf6d82000e0`, including the inherited acquisition
path. Windows CPU/source evidence only. Assigned fresh Sol/high; actual model
metadata was not independently inspected. No delegation, network, download,
provider call, credential access, source edit or Git write.

Configuration impact: **None**; this is a review. Implementer settings are audited
below. Only this report and reviewer-owned scratch were written. Source started
clean; all 20 author frozen hashes match the reviewed files. Prompt input matches
`470faa905aee3439e17acc24e26e26c85f53b67da5755afa6e270329e5f5eb6d`.

## Findings

Probe names below live in the retained
`.tmp/review-sol-a2/reports/test_review_sol_probes.py`. They ran against copied
source, with DNS, connection creation and the real exchange forbidden. Synthetic
API shapes are experiments, not observed live API responses.

| ID / severity | File:line | Probe / observed versus expected | Bug class / root cause / minimal fix | Evidence |
|---|---|---|---|---|
| S-01 / P1 | `scripts/r3_e2e/collect_references.py:204` (also 206-224) | `test_machine_license_is_required_and_reconciled`, four parameters: missing `License`, `cc-by-nc-4.0`, `pd`, and `cc-by-sa-4.0`, while display/deed/terms say BY 4.0. **Observed:** one image quarantined in every case. **Expected:** absent, excluded or conflicting machine licence identity refuses before binary fetch. | Licence authority taken from display text. Commons reads `LicenseShortName`, never the `License` identifier; `plain()` also strips markup before deriving identity. Verify the actual machine-field contract from the primary source, require its canonical allowlisted identity and reconcile every accompanying rights field; refuse missing/conflicting fields. Add class regressions for missing, NC/ND/PDM/unknown and contradictory permitted identities. The exact upstream identifier syntax remains unverified offline; the probe proves ignored authority, not a live upstream occurrence. | Reproduced; inherited P1 review miss. User's machine-field requirement independently applies to the full download path. |
| S-02 / P2 | `scripts/r3_e2e/collect_references.py:492` and `:560` (guard only at 591-600) | `test_lock_write_obeys_cap`: validated positive cap of 1 byte. **Observed:** `cached_assets` sees 19 stored bytes from the already-written lock, then the collector refuses. **Expected:** every write, including transient ownership metadata, stays within the configured cap. | Storage-accounting coverage gap. `output_lock` writes before any cap check; collection, review and promotion share it. Use a zero-payload exclusive lock, or reserve/count its payload under the same storage budget before writing. Check fresh and near-full resumed storage, including exception cleanup. | Reproduced; F-01 class remains open. Final cleanup does not erase the temporary ceiling breach. |
| S-03 / P2 | `scripts/r3_e2e/collect_references.py:725` | `test_approved_hit_count_is_unique_per_concept`: one approved digest, three queries returning that digest for a new concept, target 3. **Observed:** `total_images=1`, zero downloads, concept `count=3,status=complete`. **Expected:** unique concept count 1, incomplete. | Duplicate accounting. Approved manifests intentionally remain immutable, but no per-concept set records digests already matched during this run. Count each digest once per concept, regardless of query, source, page or URL alias; preserve pending concept review. | Reproduced; introduced a2 branch; F-06 deduplication is not closed as a class. |
| S-04 / P1 | `scripts/r3_e2e/collect_references.py:736` / `:751`; `scripts/r3_e2e/review_references.py:85` / `:480` / `:494` | `test_promotion_rejects_new_unreviewed_concept`: review one quarantined image using a labelled Claude double, recollect it for `new-concept` before promotion. **Observed:** manifest gains the new concept; promotion succeeds using the old approval, without another review. **Expected:** changed review context cannot inherit concept approval. | Stale review authority. `ReviewRecord` binds only pixel SHA, while collection mutates concept/origin context; promotion checks pixel SHA but never the frozen manifest/context digest. Bind approval to the exact reviewed manifest/concept context and revalidate it at promotion. Reject stale records without fabricating replacement decisions. Sweep pending approvals and already-promoted approvals, same URL and pixel aliases, adding/removing concepts and provenance. | Reproduced; inherited P1 review miss in a directly affected class. a2 protects already-promoted provenance only. |
| S-05 / P2 | `scripts/r3_e2e/generate_label_page.py:1335`, `:1272`, `:1279` | `test_add_model_identity_is_hidden`: valid ADD case ID `case-FLUX.2-vs-Gemini`, diagnostic `FLUX.2 verifier unqualified`. **Observed:** both names are embedded and rendered through the legend/diagnostic. **Expected:** generator/editor identities hidden. | Blinding allowlist gap. Only image paths are excluded; arbitrary case IDs and diagnostics flow into public display. Use anonymous display IDs with a private export mapping and fixed model-neutral diagnostic categories. Keep original evidence privately hash-bound; do not repair this with a model-name denylist. Sweep IDs, reasons, placement dictionaries and other provenance-bearing fields. | Reproduced in generated HTML; visible DOM sink verified by source. No real browser claim. |
| S-06 / P1 | `scripts/r3_e2e/add_review.py:144` / `:155`; `scripts/r3_e2e/generate_label_page.py:1353` | `test_add_verifier_rejects_changed_display_pixels`: generate ADD page, replace displayed candidate PNG with green pixels, leave original/manifest/export unchanged. **Observed:** `verify_add_reviews` accepts the export. **Expected:** verdict evidence for different displayed pixels refuses. | Display-to-verdict binding gap. Copies are checked during page creation only. Verification reloads originals and compares exported hash strings; it never rehashes the page assets the rater saw. Persist a private page/display binding, identify it in the export, and revalidate displayed and original source/candidate pixels at ingestion. Sweep source and candidate, integrated and standalone pages, original and displayed drift. | Reproduced; new ADD path. Handoff's “rehash originals and displayed copies” claim needs this qualification. |

Non-blocking N-01: `tool_config.py:46-78` accepts `CON`, `NUL`, `aux.txt`,
`COM1`, `LPT1.png` as contained paths on this Windows runtime. Five refusal probes
failed. No device write was attempted. Remote titles never become filenames:
stored names are hashes, fixed names and UUIDs. Traversal, trailing dot/space and
ADS probes refused. Thus no remote path escape or successful device publication
was demonstrated; do not promote this validator gap to a blocking exploit without
proving the downstream wrong result. Explicit reserved-name refusal remains useful.

**Additional readiness gate:** upstream licence-field, API-parameter and anonymous
rate-policy verification remains absent. The task and note explicitly say the
linked primary documents were not accessed. An offline review cannot certify
those rules merely from synthetic requests. This is a research/download-readiness
gate, not an invented runtime API failure. The no-network constraint was honored.

## a1 finding closure

All listed tracked regressions ran in the 368-test focused command.

| a1 finding | Current class result | Source / probe |
|---|---|---|
| F-01 | **FAIL**, image/metadata/atomic peaks fixed, lock write missed | Collector 591-600, 688-709; `test_total_stored_cap_before_write`, `test_normalized_bytes_not_download_bytes`, `test_metadata_write_and_atomic_peak_refuse`; S-02 |
| F-02 | PASS for configured 50-image sample | Review 163-237, 248-256, 374-388; `test_sample_budget_only_selected`, `test_stratified_sample_full_pool_deterministic`, `test_sample_is_not_replenished_on_resume` |
| F-03 | PASS, unreviewed assets remain unrecorded | Review 404-439; `test_failed_review_is_resumable_without_synthetic_records`, `test_partial_failure_only_records_evaluated_images`, failure/cancellation export-preservation test |
| F-04 | PASS for the explicitly permitted client-side fallback; upstream server parameter unverified | Collector 243, 395-400; `test_openverse_client_side_source_filter_and_unverified_query`; no guessed server filter sent |
| F-05 | PASS, conservative rejection retains later queries/sources | Collector 638-645, 770-775; `test_incomplete_categories_do_not_fail_concept` |
| F-06 | **FAIL** as a class: URL/pixel dedupe works, quota/context authority gaps remain | Collector 650-674, 722-755; approved URL/pixel/rerun tests pass; S-03/S-04 |
| F-07 | PASS, PDM excluded from schema/parser/profile and both sources | Config 32-39, 123-126; collector 91-113, 245-252; `test_pdm_rejected_in_schema_and_both_sources` |

Sample size is configurable 1..300 (`tool_config.py:152`); **50 is the approved
example/PM setting, not an immutable 50-image ceiling**. Freeze that setting for
the authorized run; larger configurations must not be presented as the approved
“about 50” evaluation. Error/success ceilings are separate and immutable above
their permitted maxima in the selected review path.

## Coverage

| Dimension | Result / evidence, including no-finding dimensions |
|---|---|
| Acquisition closure | Read CLI → config/prompt loader → lock/cache/storage → Commons/Openverse search → candidate rights/policy → HTTPS fetch → SHA1 → decode/reencode → staging/atomic manifests/report; shared `json_depth.py` inspected. All collection source, relevant callers, a2 delta, tests/profile/handoff and PM triage inspected. |
| Official hosts / redirects / SSRF | PASS local contract: only Commons/Openverse API hosts, upload.wikimedia.org binary host; explicit HTTPS/443, credentials/control characters/private DNS refusal; checked IP with host SNI; no proxy use or redirect follow. Collector 63-65, 116-138, 280-332, 342, 361-375. Fake redirect/private DNS/pinned socket/cleanup tests and four additional bad-URL probes pass. This policy is narrower than unrestricted Openverse binary origins and is documented in the note. |
| Licence allowlist / attribution | FAIL S-01. Openverse directly checks machine `license`/version/deed and exact Wikimedia source/mature false; PDM/NC/ND/unknown/Unicode parsing refusals pass. Commons title/Artist/Credit/deed/source and retrieval/hash/geometry/origins persist; records do not silently become approved. |
| Bytes / counts / resume | FAIL S-02/S-03. Decoded PNG, provenance, existing approved/quarantine/report bytes and atomic peaks guarded. Unique global union ≤300; cached hash/size/policy mismatch and unfinished staging refuse. URL and normalized-pixel aliases avoid duplicate storage; concept accounting does not. |
| Decode / bomb / metadata | PASS bounded payload/mime/pixels/single frame, verify/reopen, EXIF orientation, fresh RGB PNG, normalized output cap; invalid HTML/format/hash and geometry tests pass. Pillow 12.3.0 itself raises above 2× its bomb threshold and warns above its normal threshold; configured 100M pixels can enter its warning range but remains explicitly bounded. No heavy image allocation or live bomb was run. |
| Paths / quarantine / privacy | PASS remote filename containment and link/reparse/ADS/traversal refusal; all references remain under configured private area until promotion. N-01 reserved-name helper gap qualified above. No source pixels/assets published, no credential directory examined. |
| Review sample / budgets | PASS deterministic seeded concept strata, selection manifest binds pool manifest digests including reference SHA, exact prompt configuration, seed and chosen hashes before first call; resume refuses changed selection, no replenishment after records/promotion. Review 163-237, 374-388. ≤60 success/≤20 error profile checks at 382-383; shared ledger reserves in `BEGIN IMMEDIATE` with spent/error-held counts (`claude_call_ledger.py:103-172`). Failures stop the review immediately. Unit/double/source evidence, not live spend qualification. |
| Review/promotion authority | FAIL S-04. Pixel hash enforcement and promotion tamper refusal work; exact reviewed concept/provenance context is missing from approval. |
| Credential and provider lifecycle | Source PASS for selected composition: `claude_runtime.py:15-36`, `claude_client.py:640-656`, `:725-751`; project Python loads only at call time, passes directly to SDK, refuses matching request/response material and sanitizes receipts/log transport; official HTTP client disables redirects/env proxies. SDK close/ledger settlement use owned cleanup. Tests use labelled doubles; no actual key loading/provider call exercised here. |
| Prompt registry / unblinding | PASS configured SHA+exact count from same parsed bytes (config 353-365); generation/label CLI uses bound registry; E2E CLI refuses omitted config. Label manifest IDs/text/requirements/scope match registry (label 1412-1466); unblinding compares key binding then exact registry case count/set (unblind 795-814, 428-450). 60-prompt join/refusal tests pass. |
| Label page blinding / offline / XSS | PASS ordinary A/B projection excludes hidden arm identities and original filenames, key directory disjoint, anonymous assets, metadata stripped, script escaping/CSP/no remote requests. FAIL ADD model-neutral projection S-05. Real browser visual assessment not_run; Node DOM double test passed. |
| ADD evidence / statistics | FAIL S-06 display drift. Original pixel/evidence/hash/case-set refusal tests pass. `cannot_judge` excluded from numerator/denominator and counted separately (ADD 162-196); completed_unverified remains unchanged, zero denominator does not pass; 58/59/60 CP boundary tests pass. ADD-only audit is not whole-pipeline qualification. |
| Configuration / literal audit | Explicit schema and example; strict types/extra/NaN/duplicate-key/path checks, override/refusal tests pass. Functional gaps S-01..S-06 prevent blanket acceptance; row audit below. |
| Failure / cancellation / cleanup | Invalid candidates/concepts remain rejected/incomplete; no synthetic decisions; original cancellation/provider failure preserved when exports fail. Collector lock/staging and network socket cleanup tested. No native crash/hang or detached process observed. |
| Docs / research / release claims | Handoff correctly distinguishes upstream assumptions, CPU doubles and live not_run, but first-download readiness remains unverified. Claims about complete cap/approved-context/display binding require corrections listed above. FLUX profile remains a separate pending merge; no guessed keys or GPU acceptance. |

## Research evidence

No primary URL was fetched: **network prohibited**. URLs below are citation
targets for verification, not evidence that their contents/policies were checked.
Reuse `docs/note/r3-e2e-acquisition-and-generation.md:38-53` and task research rows
261-262; both explicitly classify upstream behavior as assumptions.

| Question / claim | Primary source / version | Read / result / evidence class |
|---|---|---|
| Action API search parameters, namespace 6, generator prefix and pagination | [API:Search](https://www.mediawiki.org/wiki/API:Search), [API:Continue](https://www.mediawiki.org/wiki/API:Continue) | URL only; search/cursor spelling and service behavior unverified. Local request/continuation checks inspected/tested. |
| Imageinfo fields and Commons machine licence metadata | [API:Imageinfo](https://www.mediawiki.org/wiki/API:Imageinfo), [CommonsMetadata](https://www.mediawiki.org/wiki/Extension:CommonsMetadata) | URL only; field grammar/rights semantics unverified. S-01 synthetic ignored-field result reproduced; require primary-contract verification before acceptance. |
| Categories/cllimit/clcontinue | [API:Categories](https://www.mediawiki.org/wiki/API:Categories) | URL only; upstream assumption, conservative local batch rejection tested. |
| Openverse anonymous endpoint/query/result/licence/source/maturity/pagination and usage limits | [Openverse API reference](https://docs.openverse.org/api/reference.html), [API entrypoint](https://api.openverse.org/v1/) | URL only; no source-parameter/rate-limit claim verified. Client-side Wikimedia filter is the permitted fallback. |
| Wikimedia contact/User-Agent and pacing/backoff policy | [Wikimedia User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy), [API etiquette](https://www.mediawiki.org/wiki/API:Etiquette) | URL only; actual published requirements unverified. Local configurable UA/pacing/Retry-After behavior tested; 1 request/sec is a profile value, not a certified upstream limit. |
| TLS/socket/HTTP read and closure | Installed CPython 3.12.10 `Lib/http/client.py:655,:1454`; collector 280-332 | Installed raw source/source inspection and labelled socket double; no live HTTPS. OS DNS and header operations are not independently proven to have a total wall-clock deadline. |
| Decode/bomb bounds | Installed Pillow 12.3.0 `PIL/Image.py:86,:3564`; collector 409-433 | Raw bomb source and local decode path inspected; tiny synthetic regressions. Pillow warning/error thresholds distinguished. |
| Strict validation / bounded JSON | Installed Pydantic 2.13.5 `main.py:694`; project `json_depth.py:59-89`, config 272-316 | Installed/source inspection and focused strict/duplicate/depth-refusal tests. |
| Sampling/authority/statistics/client budgets | Local source at b4f8ee6, cited coverage paths | Raw source, 368 tracked cases and copied reviewer probes; no external algorithm/model-quality claim. |

## Configuration audit

Every value below appears explicitly in
`configs/evaluation/r3-e2e-collector.example.yaml`. `O/R` denotes the tracked
`test_every_configuration_override[section-field]` and
`test_every_configuration_refusal[section-field]`; schema tests do not alone prove
application. Specific behavioral tests supplement them. Material literals are
classified separately from the configurable value they constrain.

| a2 value | Validation / behavioral test | Class / review result |
|---|---|---|
| collector.max_total_bytes | Strict 1..600000000; O/R, storage ceiling, normalized bytes, metadata/atomic peak/review storage guard | configurable; ceiling safety-bound; **FAIL S-02** |
| collector.per_concept_limit | Strict 1..300 ≤total; O/R, quotas | configurable; **FAIL S-03** |
| collector.total_limit | Strict 1..300; unique quarantine/approved union; O/R, existing duplicate/alias tests | configurable; 300 ceiling safety-bound; PASS global cap |
| collector.accepted_licenses | Unique nonempty canonical subset; O/R, PDM/schema/both-source property tests; reviewer subset mutant baseline | configurable; CC grammar protocol-bound; **FAIL Commons S-01** |
| review.sample_size | Strict 1..300; O/R, sample-only budget/stratification/frozen resume | configurable; approved example 50; PASS with operational qualification above |
| review.sample_seed | Strict 0..int64 max; O/R, seeded strata/determinism/boundary refusals | configurable; integer envelope protocol-bound; PASS |
| review.selection_file | Contained/disjoint; O/R, new-path refusal, frozen selection/promotion resume | configurable; containment safety-bound; PASS selection binding |
| review.max_claude_calls | Strict 0..60; O/R, selected budget and profile ceiling tests | configurable; 60 ceiling safety-bound; PASS |
| review.model_id | Exact claude-haiku-5-5; intentional non-default refusal; profile mismatch tests | artifact-bound; PASS configured identity |
| prompt_set.file | Contained/no links, optional CLI argument can assert only same path; O/R, configured prompt path/hash/count tests | configurable; PASS |
| prompt_set.sha256 | Lowercase SHA256, hash same bytes parsed; O/R, mismatch and 60-case join | artifact-bound; hash grammar protocol-bound; PASS |
| prompt_set.expected_count | Strict positive, exact loaded length; O/R, mismatches/60-case join | configurable; PASS; no hidden 50/60 join literal |
| hard_cases.classes | Unique nonblank approved taxonomy; O/R, hard-case rule override/refusal | configurable; taxonomy protocol-bound; PASS |
| hard_cases.minimum_requirements | Strict positive, applied OR selection rule; O/R, rule override/refusal | configurable; PASS |
| hard_cases.references_per_prompt | Strict 1..300, seeded ranking quota; O/R, reference override/refusal | configurable; PASS |
| add_review.manifest_file | Contained/disjoint; O/R, ADD schema/pixel/evidence/path mismatch | configurable; original evidence bound; S-05/S-06 affect downstream use |
| add_review.page_directory | Contained/disjoint/create-only; O/R, ADD page/path/XSS tests | configurable; **FAIL S-05/S-06** |
| add_review.export_file | Contained/disjoint, exact case/verdict/rater/time/hash; O/R, export drift/DOM tests | configurable; **FAIL S-06** |
| add_review.report_file | Contained/disjoint/create-only; O/R, non-retroactive/cannot_judge tests | configurable; PASS status/count behavior; evidence acceptance S-06 |

Carried a1 audit, checked against current schema/profile and the same focused tests:

| Value | Validation / applied evidence | Literal class / result |
|---|---|---|
| collector.commons_endpoint | Exact official URL; O/R; search parameter/host tests | safety-bound; local PASS, upstream unverified |
| collector.openverse_endpoint | Exact official URL; O/R; search/host tests | safety-bound; local PASS, upstream unverified |
| collector.user_agent | Contact grammar, placeholder live refusal; O/R; UA test | configurable; local PASS, published policy unverified |
| collector.minimum_total | Strict 1..total; O/R; incomplete count gates | configurable; PASS |
| collector.max_pages_per_query | Strict 1..100; O/R; bounded pagination test | configurable; PASS |
| collector.page_size | Strict 1..50; O/R; fake query parameters | configurable; local PASS, API ceiling unverified |
| collector.max_bytes | Positive strict; O/R; raw/normalized/cached oversized tests | configurable; PASS |
| collector.max_pixels | Positive strict; O/R; geometry refusal | configurable; PASS bounded decode; no heavy memory qualification |
| collector.max_api_bytes | Positive strict; O/R; bounded API/cache/record reads | configurable; PASS |
| collector.request_timeout | Positive finite; O/R; pinned socket double | configurable; local PASS; total DNS/header deadline not qualified |
| collector.retries | Strict 0..10; O/R; transient/exhausted/permanent error tests | configurable; PASS |
| collector.backoff_seconds | Positive finite ≤maximum; O/R; rate-limit test | configurable; local PASS |
| collector.max_backoff_seconds | Positive finite; O/R; Retry-After overbudget/date refusal | configurable; local PASS |
| collector.requests_per_second | Positive finite; O/R; pacing fake clock/sleep | configurable; local PASS, upstream quota unverified |
| collector.output_directory | Private references, equals quarantine, no links; O/R; containment tests | configurable; PASS download names; N-01 helper gap |
| collector.network_enabled | Strict bool, explicit false default; O/R; disabled test | configurable; opt-in default safety-bound; PASS |
| generator.model_profile | Contained configs YAML; O/R; generation profile test | configurable; PASS static, actual FLUX profile deferred |
| generator.seeds | Unique int64 nonnegative; O/R; plan seed tests | configurable; envelope protocol-bound; PASS |
| generator.steps | Positive strict; O/R; request normalization | configurable; PASS doubles |
| generator.guidance | Nonnegative finite; O/R; normalization | configurable; PASS doubles |
| generator.width | Positive strict; O/R; geometry tests | configurable; PASS doubles |
| generator.height | Positive strict; O/R; geometry tests | configurable; PASS doubles |
| generator.device | cpu/cuda, matches managed listener/lease; O/R; device/lease tests | configurable; PASS doubles, GPU not_run |
| generator.output_directory | Contained generated/create-only; O/R; exclusive output test | configurable; PASS |
| review.model_profile | Contained configs; O/R; profile mismatch/ceiling tests | configurable; PASS selected profile preflight, live not_run |
| review.batch_size | Positive strict; O/R; batch override/hash binding | configurable; PASS doubles |
| review.quarantine_directory | Equals collector output/private/no links; O/R; layout tests | configurable; PASS |
| review.approved_directory | Private, disjoint quarantine; O/R; promotion tamper/refusal tests | configurable; **FAIL contextual approval S-04** |
| review.records_file | Private/disjoint, strict records; O/R; resumable failure tests | configurable; **FAIL record context binding S-04** |

Other retained literals: official/public HTTPS restrictions, ≤300/600MB/60-call/
20-error ceilings, containment/no-link/create-only rules are **safety-bound**;
HTTP/status/schema/query/CC/hash/PNG/RGBA8 names, parser/buffer/integer envelopes,
95%/5% statistical protocol are **protocol-bound**; exact Haiku identity and approved
prompt hash are **artifact-bound**; tiny pixels/transport/provider/DOM doubles and
mutations are **test-only**. Profile values are **configurable**. Lock payload
`r3-e2e-collector-v1` has a **defect** placement outside accounting (S-02), even
though its text is a protocol marker. No new service/device/model deployment
defaults or dependency changes were found. Audit does not accept the defects.

## Commands and evidence

Canonical interpreter:
`D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`;
Python 3.12.10, pip 25.0.1, Pillow 12.3.0. Import origin asserted first, and again
inside each copied runner. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`;
TEMP/TMP=`<worktree>/.tmp/review-sol-a2/temp`, Hypothesis storage under the same
scratch. One test command at a time, `-n 0`, sandbox slot-limiter exception.

Read-only Git: `git status --short`, `git rev-parse HEAD`,
`git diff --stat 049b7d2 b4f8ee6`, scoped delta inspection,
`git diff --check 049b7d2 b4f8ee6` (exit 0).
`Get-FileHash -Algorithm SHA256 .tmp/pm-input/E2E_PROMPTS.json` matched the supplied
hash. Source-hash/author-mutant audit: retained `reports/evidence-audit.json`.

Focused tracked command (canonical absolute interpreter, worktree cwd):

```text
python.exe -B -X faulthandler -m pytest tests/unit/test_r3_e2e_a2.py tests/unit/test_r3_e2e_add_review.py tests/unit/test_r3_e2e_collector.py tests/unit/test_r3_e2e_generator.py tests/unit/test_e2e_label_tooling.py -o pythonpath=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector/src -o addopts= -n 0 --basetemp=D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-e2e-collector/.tmp/review-sol-a2/baseline -q
```

Result: **368 passed in 32.99s**, `reports/baseline.txt`. This is the affected five
modules, not the full suite.

Copied source: explicit `src`, `scripts/r3_e2e`, selected tests, test fixture cleanup/
package/conftest, pyproject and example profile, excluding credential/model/data
trees. Probe runner used canonical absolute interpreter and:

```text
-B -X faulthandler -c "import pathlib,sys,image_correction; assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path('src').resolve()); import pytest; sys.exit(pytest.main(sys.argv[1:]))"
```

Cwd `<scratch>/copy`; PYTHONPATH and `-o pythonpath` set to its absolute `src`
(forward slashes), `-o addopts= -n 0 -q`, absolute owned basetemp. First probe
argument `tests/unit/test_review_sol_probes.py`, basetemp `<scratch>/probes`:
**13 failed, 8 passed in 2.10s** (`reports/probes.txt`): eight blocking expectations
across S-01/S-02/S-03/S-05/S-06 and five nonblocking reserved-path expectations.
Second command selected `test_promotion_rejects_new_unreviewed_concept`,
`test_configured_license_subset_enforced`, `test_private_area_containment_enforced`,
and tracked `test_total_stored_cap_before_write`; basetemp `<scratch>/probes-extra`:
**1 failed, 3 passed in 1.06s**, `reports/probes-extra.txt`. Failure is S-04; the
other three establish valid baselines for reviewer mutants. Probes deliberately
assert the required refusal/count/binding, rather than treating unsafe acceptance
as a passing regression.

| Reviewer mutant (only three) | Changed copied statement / focused node | Result |
|---|---|---|
| M1-cap | Collector `storage_bytes + extra > max_total_bytes` → `False`; tracked `test_total_stored_cap_before_write` | KILLED, 1 failed in 0.83s; wrong stored-image count assertion |
| M2-license | First Commons `license_code not in config.accepted_licenses` → `False`; reviewer `test_configured_license_subset_enforced` | KILLED, 1 failed in 0.82s; configured-subset refusal missing |
| M3-path | `area` containment guard → `False`; reviewer `test_private_area_containment_enforced` | KILLED, 1 failed in 0.79s; private-area refusal missing |

`reports/mutants.json` retains exact absolute argv, substitutions and results;
`reports/M*.txt` retains actual assertion failures. Mutants ran sequentially on the
copy and were restored. Author mutant summaries/substitutions were inspected and
their frozen bytes verified; no redundant historical mutant replays.

Ruff format command: canonical Python `-B -m ruff format --check scripts/r3_e2e`
plus the same five test files, `--no-cache`. **Exact output:**

```text
13 files already formatted
```

No lint/mypy rerun: existing author results and matching frozen hashes reused;
no concrete typing/lint suspicion warranted redundant checks.

## not_run and handoff

- Live Wikimedia/Openverse documents, APIs, downloads, DNS/TLS behavior, real
  licence values/continuations and anonymous quota compliance: prohibited network;
  unverified primary contracts remain a first-download gate.
- Claude/provider calls, real credential loading, live model response identity,
  accuracy, budget contention and billed spend: prohibited; source/doubles only.
- GPU/model loads/FLUX generation, memory/performance/quality, H200/Linux,
  full suite/CI, integration/commit/push: outside review authorization.
- Actual browser rendering: not_run; generated HTML/source and tracked Node DOM
  double only. Large image/bomb allocations: not_run; bounded tiny fixtures and
  installed Pillow source used.
- Author/historical mutants beyond the three reviewer mutants, unrelated tests,
  broad Hypothesis explore reruns and repeated lint/mypy: not_run, unchanged bytes
  or no new evidence expected. No probe reruns to hide failures.
- Windows reserved-device writes: not_run; helper acceptance tested without
  touching a device. No escape/publication claim inferred from that probe.

**Current status:** FAIL / NOT READY FOR DOWNLOAD. Six proven blocking defect
classes plus an explicit upstream-research readiness gate; N-01 is nonblocking.

**What was already done:** complete scoped source/delta review, focused tracked
tests, copied offline probes, three killed mutants, all 20 author hashes checked,
configuration/literal and no-finding coverage audits, this report.

**What the next agent must do:** PM deduplicates/triages S-01..S-06 before fixing;
fix each class with tracked regressions, verify upstream licence/API/rate policies
from primary sources in an authorized research step, and obtain fresh delta review.
Preserve quarantine, failed evidence and pending user references. Do not use this
report to authorize collection or Haiku calls.

**What must not be repeated:** full suite, historical mutants, provider/download/
GPU calls, speculative upstream parameters, image-only contextual approvals,
synthetic unreviewed records or human verdicts promoted into automatic passes.

Final bound-input check loaded the example through production `load_config` and
`configured_prompts`: **60 approved prompts, 12 reference concepts**, no transport
constructed. Canonical import origin asserted again before this check.

Cleanup: removed 6,471 files and 1,026 directories, zero links; reclaimed
17,296,261 bytes (16.50 MiB), plus the small cleanup helper subsequently deleted.
Kept only cited small evidence/code reports under `.tmp/review-sol-a2/reports/`;
receipt `reports/cleanup.json`. No source copy, basetemp, test runner or background
command remains. Every started command completed; no server/provider process was
started. Final `git diff --check` passed. `git status --short` contains only:

```text
?? tasks/R3_E2E_COLLECTOR_A2_REVIEW_SOL.md
```
