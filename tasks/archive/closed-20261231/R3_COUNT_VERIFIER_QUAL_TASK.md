> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-VERIFIER-QUAL: count-verifier qualification (R-073, R-253, R-110)

## Task brief

- **Task name:** R3-COUNT-VERIFIER-QUAL.
- **Responsible role:** `opus-count-verifier-qual` (implementer).
- **Task difficulty and assigned model:** high risk (gates `automatic_count_pass: count_verified`); Claude Opus 5.5 (`claude-opus-5-5`), Claude Code.
- **Reasoning effort and reason:** xhigh, as set by the PM brief: an evidence-binding and authorization gate.
- **Preloaded skills:** none.
- **Objective:** a labelled count set format with refusal rules, a qualification runner over the configured verifier route that reuses the F4 count-reading path, a hash-bound report, and a `count_verified` gate that requires a bound, passing report for the route in use (refused at load and at use).
- **Current status:** attempt 1 complete; awaiting review (high risk: two reviewers).
- **What was already done:** brief items 1-6 and the pre-mortem classes as tracked tests; checks, 10 mutants (all killed), audit (see the Completion report).
- **What the next agent must do:**
  - Reviewers: two fresh reviewers (high risk). Review the delta against `042c4111`.
  - PM: commit, run CI and apply the runbook snippet. Settle the PM-pending decisions with the user. Build the set per 308a; the user confirms every count.
- **Scope and affected files:** see the Completion report.
- **Expected output:** code, tests, docs, runbook snippet, configuration audit.
- **Acceptance criteria:** brief items 1-6; the checks run once; at most 10 mutants.
- **Constraints and security cautions:** CPU only; no model, network, provider or GPU; never touch `.secrets/`; no Git writes; PM-owned files unchanged.
- **What must not be repeated:**
  - ruff, flake8 and mypy, unless something specific looks wrong.
  - The scoped suite (4559 passed) and the 10 mutants.
  - Re-deriving that F4 reads exact totals only in the English grammar (N087 probe).
  - Re-proposing the review page for 308a (it is bound to ADD jobs).

### Research required before code

1. How is `count_verified` trusted today? Answer: it is a profile literal only (`config.py:5504`, `candidate_coordinator.py:1521`, `correction_review_operator.py:1814`). Nothing binds it to evidence.
2. Which prompt revisions does F4 accept? `_count_attested` refuses a global-structure job, so the revisions are V04 (counts) and V06 (counts plus SOURCE). V05/V07 never reach F4.
3. Does the VLM see the row kind of a SOURCE row? No: `verification_schema` and `render_verification_user_text` render a SOURCE row as `_count_item(text, source=True)` whatever its kind (`observation_verify.py:317-323, 391-395`). So a T2 removal reading has the same wire shape as a relative COUNT reading.
4. Which hash-bound qualification pattern applies? `preservation_calibration.py` (canonical digest, summary recomputed, the gate checked at load in `config._verify_preservation_metrics`).

### Configuration impact

- New `correction.review.count_verifier_qualification` with these fields:
  - `set_sha256`: the registered set's canonical digest; 64 zeros means not registered and is refused;
  - `min_cases` (PM default 30);
  - `max_false_attestation_rate` (PM default 0.0);
  - `confidence` (0.95 in the examples; used for the reported Clopper-Pearson bound);
  - `report_path` and `report_sha256`, required together and only with `automatic_count_pass: count_verified`.
- `count_verified` now requires that binding. The report is verified at load (`resolve_runtime_settings`) and again at composition (`candidate_settings_from_runtime`). Its route must equal the active route.
- Profiles: thresholds-only blocks in the examples. No tracked profile sets `count_verified`. Repin the golden if digests change.

## Design (attempt 1)

- **Set** `count-verifier-set/1` (`configs/evaluation/count-verifier-set.example.json`, zero digests, refused). Each case has:
  - `case_id` and `language` (one of the 13 grammar languages);
  - `entity` (the ENTITY text);
  - `source_image`, `source_sha256` and `source_count`;
  - `candidate_image`, `candidate_sha256` and `candidate_count` (0 allowed);
  - `claims` (user-registered texts).
  - **Why a SOURCE image:** `VisualVerificationRequest` requires a distinct SOURCE image.
  - **Claim reading:** the loader reads each claim with the production readers. `attested_total` gives kind `total`; `application_change` gives kind `relative`, expecting `source_count + change`. An unreadable claim refuses the set by name.
  - **Coverage:** each kind a case uses must cover the expected totals N, N−1 and N+1 wherever that total is 1..999, and for relative claims also M ≥ 1 and change ≠ 0.
  - **Integrity:** image paths must be under `data/` or `runs/`; zero digests are refused; the bytes are hashed again before every call.
- **Runner** (`image_correction/count_qualification.py` plus `scripts/count_verifier_qualification.py`):
  - one live call per claim through the configured Qwen `VisualVerifier.verify_live` (observation-first);
  - the request has a single COUNT row bound to the entity;
  - a relative row sets `count_source` and an oracle reference (the registered M) in place of SAM.
  - **Attestation** uses the production functions: `attested_match` for totals and `relative_attested(SAM_CROSS_CHECK, ...)` for relative claims, plus the `SATISFIED` status.
  - **Per row it records:** expected total, offset, status, typed values, observed and source counts, attested, false attestation, exact, unverifiable, latency (an injectable monotonic clock) and the call outcome.
  - **Report:** written atomically (temp file plus `os.replace`) under `runs/`.
- **Report** `count-verifier-qualification/1` contains:
  - the embedded validated set and `set_sha256`;
  - the route identity and `route_sha256`, prompt fingerprints per revision and the thresholds;
  - the rows, and a per-kind summary recomputed on load (cases, trials, negatives, false attestations, rate, Clopper-Pearson bound, exact accuracy, unverifiable, failed calls, latency p50/p95/max by nearest rank, per-language counts, max total);
  - a verdict.
  - **Pass rule (attempt 2, decisions 308b, 309):** run-wide: distinct CANDIDATE images ≥ `min_cases`, false attestations ≤ `max_false_attestations`, zero failed calls, ≥1 negative, and rows that equal the set's claims exactly (no exclusions); per-kind values are reported, not gated.
- **Route identity** (an allowlist of fields that affect the reading):
  - verification: provider, model and protocol (qwen with `observation_first_v1` only; claude-api is refused by name);
  - from vision: runtime, release, revision, OS, architecture, accelerator, distribution, placement, deployment mode, model alias, weight format, bits, quantization variant, weight quantization, artifact repository and revision, gguf and mmproj names and sha256, context size, parallel slots, image min/max tokens, structured output, server reasoning, and `request_parameters("verification")`;
  - a prompt fingerprint (system text plus a rendered canonical probe for V04 and V06).
- **At use** (`_count_attested`):
  - `CandidateCoordinatorSettings.count_qualification` (a `QualifiedCountRoute`) is required for `count_verified`;
  - provenance must match: provider and model, no escalation, and the prompt revision qualified for each kind used (totals: `total`; relative COUNT and T2: `relative`);
  - every attested total must be ≤ the kind's qualified maximum.

## Pre-mortem classes (Gemini) and decisions

| Class | Applied as | Deviation and reason |
|---|---|---|
| 1 set triviality | per-kind, per-language and magnitude breakdown; N±1 coverage | Diversity (occlusion, decals) is not machine-checkable without labels; the user judges the registered set |
| 2 identity drift | route identity allowlist plus prompt fingerprint; a mismatch of any one field refuses | none |
| 3 stale or replay | report refused on a route, prompt, set, threshold or schema mismatch; the route includes OS and accelerator | TTL and git-HEAD binding not adopted: no recorded decision, and HEAD changes on unrelated commits (decision 309: no TTL or HMAC needed) |
| 4 tampering | set digest pinned in the profile before the run; every image re-hashed; summary recomputed | HMAC signing not adopted: no key infrastructure; the profile hash pin is the authority, as for preservation calibration |
| 5 off-by-one, zero, large | N±1 required; true count 0 allowed; attested totals capped at the qualified maximum | Tiers by magnitude reduced to a single per-kind maximum (decision 309) |
| 6 grammars | unreadable claims refuse the set; the 13-language allowlist | Full-width digits read as cardinals (existing decision 298e, `_count_phrase`) |
| 7 hedged readings | untyped or unknown readings are counted as unverifiable and never attested | none |
| 8 method B | the oracle M replaces SAM in qualification; at use the stored SAM M is still required | Relative COUNT attests under method B (decision 304 supersedes the pre-mortem's "never") |
| 9 multipass | the at-use check also applies to whole-chain verification | Decision 303a allows chain attestation; not forbidden |
| 10 profile without evidence | refused at load, at composition and at use | none |
| 11 paths and OS | `ProjectPaths` containment; POSIX relative paths in the report; canonical JSON digests; case-folded path collisions refused | Lower-casing paths before hashing not adopted (images are hashed by bytes) |
| 12 partial or TOCTOU | atomic write; rows must equal the set's claims; the verified in-memory route is the authority | none |
| 13 statistics | denominator = all negative probes; any failed call fails the run; Clopper-Pearson reported | The gate is the absolute run-wide false-attestation count ≤ max (decision 308b; a bound ≤ 0.0 is impossible); no abstention cap (not in the brief; reported) |

The table's rulings are approved as decision 309 (2026-10-13).

## Implementation notes (attempt 1, live)

- **Done:** `visual_verifier.observation_prompt(request, images=None)` is the pure prompt rendering. `build_observation_call` uses it; the qualification fingerprint uses it on a canonical probe (no images read).
- **Done:** config `CountVerifierQualificationSettings` and the `CorrectionReviewSettings` field and validator rules. `_verify_count_qualification` runs in `resolve_runtime_settings` and calls `count_qualification.verified_route(settings, project_paths)`.
- **Hash scopes:** `config` and `candidate_coordinator` are in all five top-scope closures. So `count_qualification.py` (plus `method_comparison.py` and `verifier_switch.py`, for `nearest_rank`) must be added to the manifests in `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification`, after `count_source.py`.
- **JSON-depth inventory:** add the new parser rows to `tests/fixtures/r3_depth_inventory.json`.
- **Done:** `count_qualification.py` first half: `read_claim`, `CountCase`, `case_trials` (coverage), `CountVerifierSet`, `set_digest`, `load_set`, `TrialRow` (carries `language`), `row_flags`, `KindSummary`, `Thresholds`, `summarise`. The duplicate `_omit_absent` was removed (config uses the `lambda value: value is None` idiom).
- **Done:** second half of the module (`CountQualificationReport`, `load_report`, `write_report`, `route_identity`, `route_differences`, `QualifiedCountRoute.admits`, `verified_route`, `read_image`, `trial_request`, `run_qualification`). Ruff clean; mypy on the module and config was clean after two annotation fixes.
- **PM addendum, decision 308 (applied):**
  - 308b: `max_false_attestation_rate` was replaced by `max_false_attestations` (an int ≥ 0, absolute and run-wide over all probes). `summarise` now returns `QualificationSummary`: images, trials, negatives, false_attestations, the Clopper-Pearson bound over negatives, failed_calls, `kinds` (per-kind `passed` = min_cases, ≥1 negative, no failed call), and `passed`. The examples use min_cases 60, max 1 and confidence 0.95.
  - 308a: the existing review page (`automatic_add_review_page`) is bound to ADD jobs and does not fit. Document the PM confirmation procedure instead (decision 309); never mark a case confirmed.
  - Per-kind `min_cases` (attempt 1) was replaced in attempt 2 by the run-wide count of distinct CANDIDATE images (decision 309).
- **Done:**
  - coordinator: the `count_qualification` field, the `__post_init__` rule (count_verified ⇔ qualification), `candidate_settings_from_runtime` re-verifies, and `_count_attested` calls `admits`;
  - the script `scripts/count_verifier_qualification.py` (`digest`, and `run` with `--confirm-live`; exit 0/1/2);
  - the example set `configs/evaluation/count-verifier-set.example.json` (zero digests; en/de/vi/es; claims verified readable by a probe);
  - the profile blocks in `configs/services/correction.example.yaml` and `configs/evaluation/r3-gen-8gb-correction.example.yaml`;
  - the test double `tests/unit/count_qualification_doubles.py`; `automatic_settings` and `test_count_attestation.run` inject `suite_route()` for count_verified.
- **Finding:** F4 exact totals read only English-grammar forms (`_count_phrase`). Digit+noun forms pass in de/es/fr, but "2 cốc", "3个杯子" and "три кружки" never read as totals. Relative changes read in many languages. A qualification set can only hold readable claims (the set refuses others by name).
- **Done (tests, existing):** count_verified callers fixed. test_edit_batching_counts qualifies the chain's own verifier (gemini/test-model) via `qualified_route`; test_count_attestation `run(..., qualification=)` plus a real bound-report override test; `planned_b` binds a real report once per root (one config digest). 502 passed in the 7 affected files before the new file.
- **Fixes found while writing properties:**
  - `route_differences` joined keys with dots, so `{"a.b":1}` equalled `{"a":{"b":1}}` while the digests differed. It now flattens on tuple paths; "no difference" ⇔ equal canonical digest (Hypothesis test).
  - `report_path` was any string, and a backslash form loaded on Windows only. It is now POSIX under runs/ (config pattern).
- **Double:** `ScriptedVerifier.lies` and `fail` are keyed by request id (`case.index`) or by claim.
- **Done (session 2):** `test_count_qualification.py` 154 passed (bt4); 6 affected files 501 passed (bt5). Hash-scope manifests: `count_qualification.py`, `method_comparison.py`, `verifier_switch.py` added after `count_source.py` in the 4 manifests; the depth inventory row `count_qualification._read_json`; hash scopes + json_depth 231 passed (bt7). Golden: only `correction.example.yaml` changed (it gained the thresholds block); repinned to `2f4f5fd5e592…`, 11 passed. Docs updated: verification.md (also fixed the stale "relative COUNT never attests" line, per decision 304), N087 (F4 row plus the readable-total probe), R3-method-metrics, configs/README (3 rows), scripts/README, README, docs/note/README, implementation-notes. Lint: ruff check clean; `ruff format --check` → "861 files already formatted" (after formatting visual_verifier.py:1411, my extraction); flake8 clean (2 E501 fixed by typing `CountKind`); mypy win32 and linux: "Success: no issues found in 282 source files".
- **Self-review fix (session 2):** `write_report` checked `path.exists()` and then called `os.replace`, which overwrites, so a concurrent writer could replace a report (fail-closed: the digest no longer binds). It now publishes with `os.link` (refuses an existing file atomically). Test `test_a_concurrent_writer_never_overwrites_a_report`. Also explicit `@example`s pin the dotted-key and 1/1.0/true collisions in the route property.
- **Mutant finding (session 2):** M3 (`admits` ignores an escalation) survived the derandomized allowlist property, which rarely draws an escalated call that is otherwise admitted. Two explicit `@example`s were added (positive control and escalated); replayed, killed.
- **Runbook impact (for the PM):** `R3_GPU_BATCH_RUNBOOK.md` 5a(a) inserts a bare `automatic_count_pass: count_verified`. That now fails at load unless `count_verifier_qualification.report_path` and `report_sha256` are inserted with it; see the snippet below.
- **Decision 309:** a mixed V06 call never attests a total (the total kind is qualified at V04); `max_count` = largest true count with a positive probe.
- **Rows are built like production:** see `visual_composition.py:730` for the request.
- **Claude-api route:** not qualifiable (the runner is qwen-only). At use an escalated report never attests. Both are decision 309.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| How is `count_verified` trusted before this task? | `config.py:5504`, `candidate_coordinator.py:1521`, `correction_review_operator.py:1814` at `042c4111` | raw | A profile literal only; nothing bound it to evidence | source-verified |
| Which prompt revisions reach F4? | `candidate_coordinator._count_attested`, `observation_verify.py` | raw | V04 (counts) and V06 (counts plus SOURCE); a global-structure job is refused, so V05/V07 never attest | source-verified |
| Does the VLM see a SOURCE row's kind? | `observation_verify.py:317-323, 391-395` | raw | No: relative COUNT and T2 rows have one wire shape, so one `relative` kind qualifies both | source-verified |
| Which hash-bound qualification pattern applies? | `preservation_calibration.py`, `config._verify_preservation_metrics` | raw | Canonical digest, summary recomputed on load, gate checked at load; reused | source-verified |
| One-sided binomial upper bound | `preservation_calibration.clopper_pearson_upper` (existing, tested) | raw | Exact Clopper-Pearson; 1.0 with no trials; reused, not reimplemented | source-verified |
| Percentile | `method_comparison.nearest_rank`, [R3-method-metrics](../docs/note/R3-method-metrics.md) | note | Nearest rank; reused | source-verified |
| Publishing a report once | Python 3.12 `os.link` docs; POSIX `link(2)` EEXIST; Win32 `CreateHardLinkW` | summary | `os.link` fails with `FileExistsError` when the target exists (both OS); `os.replace` overwrites | documented + experiment (Windows test; Linux by CI) |
| Pydantic strict types and patterns | Pydantic 2.13.5; [R3-method-metrics](../docs/note/R3-method-metrics.md) | note | A strict float accepts an int; `pattern` applies to `StrictStr` | experiment |
| Which total claims F4 reads per language | probe of `count_qualification.read_claim` ([N087](../docs/note/N087-count-surplus-deficit-support.md)) | raw | English forms plus a digit before an ASCII-letter noun; Cyrillic, CJK, Vietnamese diacritics and non-English word numerals do not read | experiment |
| Hypothesis explicit examples | Hypothesis docs (`@example` with `@given`) | summary | Examples always run, also in the derandomized `ci` profile | documented |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Registered set | `correction.review.count_verifier_qualification.set_sha256` | `Sha256Digest`; zeros refused at run, load and digest | zeros in both examples | `test_the_run_refuses_before_any_call`, `test_count_verified_is_refused_at_load_by_name`, script refusal | configurable |
| Distinct CANDIDATE images, run-wide | `.min_cases` | `StrictInt` 1..10000 | 60 | `test_a_non_default_threshold_override_reaches_the_runner_and_the_report` (2), `test_threshold_settings_are_validated`, `test_min_cases_counts_distinct_images_run_wide_at_the_threshold`, `test_a_kind_with_fewer_images_than_min_cases_still_passes_a_run_that_meets_it` | configurable |
| False attestations allowed | `.max_false_attestations` | `StrictInt` 0..10000, absolute and run-wide | 1 | override (3), `test_the_gate_is_an_absolute_run_wide_false_attestation_count` (max 0, 1, 2) | configurable |
| Reported bound confidence | `.confidence` | `StrictFloat` in (0, 1) | 0.95 | override (0.99), validation | configurable |
| Report binding | `.report_path`, `.report_sha256` | together; only with `count_verified`; POSIX under `runs/`; digest, set, thresholds, route, verdict at load and composition | absent in every tracked profile | load refusals, `test_the_report_binding_is_a_posix_path_under_runs_on_windows_and_linux`, `test_composition_reverifies_the_report_after_load`, `test_no_tracked_profile_enables_count_verified` | configurable |
| Attestation at use | `CandidateCoordinatorSettings.count_qualification` (from the verified report only) | exactly with `count_verified`; `admits` | n/a | `test_an_attested_total_must_lie_inside_the_qualification_at_use`, `test_admits_is_exactly_the_qualified_allowlist` | configurable (derived) |
| Run concurrency | CLI `run --concurrency` (required) | int 1..64 | runbook snippet (2) | `test_calls_overlap_up_to_the_configured_concurrency` (1, 2, 64), `test_the_run_refuses_a_concurrency_outside_its_bound` | configurable |
| Set, output paths | CLI `--set` (configs/data/runs), `--output` (new file under runs/) | `ProjectPaths` containment; output must not exist | runbook snippet | `test_load_set_refuses_by_name`, script second run refused, concurrent-writer test | configurable |
| Verifier route, model, deadline, slots | existing `verification` and `vision` blocks | existing validation; the runner refuses a non-Qwen or non-observation-first route | tracked profiles | `test_only_the_qwen_observation_first_route_can_be_qualified`, route-difference refusals | configurable (existing) |
| Lifecycle | `qwen_visual_verifier_from_settings`: managed servers on demand; `transport.close()` in `finally` | existing | n/a | script tests with a labelled transport double | n/a |
| Latency clock | `run_qualification(clock=...)`, default `time.monotonic` | n/a | n/a | measures test (step 0.25) | test-only override |

**Retained literals (`count_qualification.py`, config):**
- **protocol-bound:**
  - `SET_SCHEMA`, `REPORT_SCHEMA`, `UNREGISTERED_SHA256`, `REQUIREMENT_ID`, `KIND_REVISIONS`;
  - `ROUTE_VISION_FIELDS` (the allowlist);
  - the fingerprint probe (`_PROBE_ENTITY`, `_PROBE_CLAIMS`, a 1×1 PNG);
  - parser limits (`MAX_SET_BYTES` 8 MiB, `MAX_REPORT_BYTES` 64 MiB, `MAX_CLAIMS_PER_CASE` 16, `MAX_COUNT_QUALIFICATION_CASES` 10000, path/id/claim/entity lengths and patterns);
  - `MAX_CONCURRENCY` 64 (the bound of a configurable value);
  - the project areas `IMAGE_`/`SET_`/`REPORT_DIRECTORIES`;
  - the p50/p95 report fields;
  - the `_without_bounds` 0.0 comparison placeholder.
- **safety-bound:** `_BOUND_TOLERANCE` 1e-9 (libm ulp across OS).
- **test-only:** the double's digests and `LENIENT` thresholds.
- **defect:** none.

## Runbook snippet (for `R3_GPU_BATCH_RUNBOOK.md` 5a(a); the PM edits the runbook)

Replace "No runner or registered set exists yet (P2)" and the bare key insertion with the following. The set is user-confirmed first (308a, below). Use one report per distinct route: the route identity covers the verification and vision blocks, the request parameters and the prompt fingerprints, so profiles with an equal route and equal thresholds may bind the same report.

```powershell
$set = "runs/count-verifier/<set_id>/set.json"
& $py scripts\count_verifier_qualification.py --project-root . digest --set $set   # user confirms set_sha256; PM pins it in count_verifier_qualification.set_sha256 of E, B, C
& $py scripts\count_verifier_qualification.py --project-root . run --config $cfgE --set $set --output "runs/count-verifier/<set_id>/report-E.json" --concurrency 2 --confirm-live
# exit 0 passed: bind it; 1 failed: keep the report as evidence, leave count_verified unset, never rerun for a pass; 2 refused: nothing written
```

Only after exit 0, add to the profile's `count_verifier_qualification` block `report_path: runs/count-verifier/<set_id>/report-E.json` and `report_sha256: <printed>`, plus `automatic_count_pass: count_verified` under `review` (all three together; a bare key now fails at load). Then rerun `doctor`, which re-verifies the report.

## Set confirmation procedure (decisions 308a, 309)

The existing review page (`automatic_add_review_page`) is bound to ADD jobs, so it does not fit. Procedure:

1. The PM generates the SOURCE and CANDIDATE images with FLUX.2 on the dev GPU under `runs/count-verifier/<set_id>/images/` (ignored). At least `min_cases` (60) distinct CANDIDATE images are needed over the whole set; each image is one case (decision 309), and one case can carry total and relative claims.
2. The PM writes a CSV with these columns: `case_id`, `language`, `entity`, `source_image`, `candidate_image`, `source_count`, `candidate_count`. The count columns are left empty. The PM also writes a static HTML page that shows each image pair and its row.
3. The user fills in every count. The PM copies the user's numbers verbatim into `set.json` (with the claims N−1, N and N+1, and the relative claims), runs `digest`, and shows the user the `set_sha256`, cases and trials.
4. Only after the user confirms is the digest pinned in the profiles. A case the user did not confirm is left out. Agents never fill in a count.

## Progress

- [x] Configuration block and load gate (config side)
- [x] Module: set, report, runner and route
- [x] Coordinator at-use check
- [x] Script
- [x] Profiles and example set
- [x] Tests (including Hypothesis)
- [x] Docs
- [x] Checks
- [x] Mutants
- [x] Audit

## Attempt 2 (opus-cvq-a2; reviews cvq-a1-opus, cvq-a1-gemini; decision 309)

**Current status:** implemented, self-reviewed and checked; awaits the PM's review and commit. Base `4c77e401`, uncommitted (10 files).

**Fixes (all findings, one attempt):**

| Finding | Change | Tests |
|---|---|---|
| F1 / F-01 (P2/P1) | `summarise`: pass = images ≥ `min_cases`, false attestations ≤ cap, failed calls == 0, negatives ≥ 1, all run-wide; `KindSummary.passed` removed; per kind reported only (cases, negatives, false attestations, bound, `max_count`) | `test_min_cases_counts_distinct_images_run_wide_at_the_threshold`, `test_a_kind_with_fewer_images_than_min_cases_still_passes_a_run_that_meets_it`, property `test_the_pass_rule_is_exactly_decisions_308b_and_309` (+ `@example` of a kind under min_cases) |
| F2 (P2) | `validate_cases` refuses one CANDIDATE digest in two cases (any path, any SOURCE); `Trial`/`TrialRow.candidate_sha256`, bound by `validate_evidence`; images and kind cases = distinct digests | `test_one_candidate_image_belongs_to_one_case` (same path, other path, other source), `test_a_source_image_may_serve_several_cases`, `test_summary_images_are_distinct_candidate_digests_not_case_ids` |
| F3 | `_json_defect` names the first non-finite number or non-UTF-8 text/key: `_read_json` (`CountQualificationError`; `ConfigurationError` at load), set validation; script `set_digest` inside the try (exit 2) | `test_a_non_finite_number_or_lone_surrogate_is_refused_by_field_at_load`, `test_the_script_refuses_a_set_with_unencodable_text_by_field`, property `test_a_json_defect_is_found_exactly_when_the_canonical_digest_cannot_encode` |
| F4 | `ROUTE_VISION_FIELDS` += `server_gpu_layers`, `server_split_mode`, `server_strategy`, `server_tensor_split`, `server_device`, `server_gpu_devices`, `server_main_gpu` (tuples as JSON lists) | `test_a_report_of_another_compute_path_is_refused` (7 fields) |
| F5 | `QualificationSummary.measured_request: "single_count_row"`; module docstring, verification.md, script output | report tests; script output |
| F6 | `report_bytes_bound` (set text + Σ(`ROW_FIXED_BYTES` + row texts) + `REPORT_RESERVE_BYTES`) refused at set validation; route > `MAX_ROUTE_BYTES` refused before any call; `write_report` checks the encoded size before staging | `test_the_row_byte_bound_covers_the_longest_row`, `test_a_real_report_fits_its_set_bound`, `test_a_set_whose_report_could_exceed_the_bound_is_refused`, `test_an_oversized_route_is_refused_before_any_call`, `test_write_report_never_publishes_an_unloadable_report` |
| F7 | — | `test_an_under_or_over_claim_lie_of_either_kind_is_a_false_attestation` (N−1, N+1, relative) |
| F8 | — | admits property `@example`s: V05 and the relative revision on a total reading |
| Gemini F-02 | shared parent parser, `--project-root` `default=SUPPRESS`; `main` requires it | `test_the_project_root_is_accepted_before_or_after_the_subcommand` |

**Bug-class sweep:**
- F1 (gate scope): every per-kind term left the gate (min_cases, negatives, failed calls); the verdict reads only run-wide totals. Probed: a kind under min_cases, a kind with no negative in a run with one (M=998, N=999 or M=2, N=1 are the only zero-negative relative cases (a2 review N2); its bound is reported as 1.0), failed calls in one kind.
- F2 (image identity): same digest at the same path, at another path, with another SOURCE; images and kind cases count digests, not case ids or paths; a shared SOURCE stays allowed. The existing path/digest and case-fold collision rules are unchanged.
- F3 (strict JSON): non-finite by overflow (`1e999`), NaN; lone surrogates in values and keys; in the set, the report, the config load and the script digest path. A surrogate in a total claim's entity is already refused by `read_claim`, so the set-level walk is defense in depth, covered by the `_json_defect` property.

**Decision 309** (user, 2026-10-13): rulings 1-6 and one image per case approved; the config-to-report hash binding is kept, with no HMAC or TTL.

**Configuration audit (new and changed rows):**

| Value | Path | Validation | Example | Test | Class |
|---|---|---|---|---|---|
| Distinct CANDIDATE images, run-wide | `.min_cases` | `StrictInt` 1..10000 | 60 | see F1 tests and override test | configurable |
| Route compute path | existing `vision.server_*` fields | existing; now in the route identity | tracked profiles | F4 test | configurable (existing) |
| `ROW_FIXED_BYTES` 1 KiB, `REPORT_RESERVE_BYTES` 1 MiB, `MAX_ROUTE_BYTES` 256 KiB | module constants | pinned by the row-bound test | n/a | F6 tests | protocol-bound (report size accounting under `MAX_REPORT_BYTES`) |
| `measured_request` `single_count_row` | report summary | `Literal` | n/a | report tests | protocol-bound (disclosure) |

No other row changed; defect: none.

**Checks (each once, through the limiter, `-n 2`):**

| Check | Result |
|---|---|
| import origin | worktree `src`, `no_user_site=1` |
| `test_count_qualification.py` (final bytes, bt4) | 182 passed |
| count_attestation, edit_batching_counts, relative_count_method, r3_e2e_edit_driver, method_comparison, automatic_coordinator, golden, evidence_hash_scopes, json_depth, r3_depth_attempt2/3 (bt3) | 802 passed; golden unchanged (comment-only profile edit) |
| ruff check (4 changed .py) | "All checks passed!" |
| `ruff format --check` (4 changed .py) | "4 files already formatted" (after formatting 2 of them); test file after its last edit: "1 file already formatted" |
| flake8 (4 changed .py) | exit 0 |
| mypy `--platform win32` / `linux` | "Success: no issues found in 282 source files" (each) |
| repo-wide `ruff check .` / `ruff format --check .` (ruff 0.16.7) | 306 errors / "71 files would be reformatted, 1813 files already formatted": all outside the changed files (tracked `tasks/reports/*.py`, `.md` files); attempt 1's "861 files" predates this ruff behaviour; not fixed (out of scope) |

**Mutants** (scratch copy, `-X faulthandler`, `-x`, baseline 181 passed):

| Mutant | Result |
|---|---|
| M1 images counted by case id | survived (equivalent under a valid set); `test_summary_images_are_distinct_candidate_digests_not_case_ids` added; replay killed |
| M2 repeated CANDIDATE digest accepted | killed |
| M3 `_read_json` skips the defect walk | killed |
| M4 `server_main_gpu` dropped from the route | killed |
| M5 set report bound removed | killed |
| M6 route bound removed | killed |
| M7 negative probe not required | killed |
| M8 failed calls allowed | killed |
| M9 per-kind `min_cases` gate reintroduced | killed |
| M10 parent parser default not suppressed | killed |

**not_run:** live qualification (no GPU or live authorization, no registered set); full suite (rule 111, push CI is canonical); other config tests (config.py changed only in a docstring).

**Docs:** verification.md (one image per case, run-wide pass rule, representativeness limit, compute path), configs/README row, correction.example.yaml comment, scripts/README, implementation-notes (decision 309, attempt 2).

**What the next agent must do:** review the delta (F1-F8, F-02); the PM commits and runs CI.
**What must not be repeated:** the checks and mutants above on the same bytes; reintroducing a per-kind gate.

## Completion report (attempt 1)

**Result:**
- `count_verified` now needs a bound, passing qualification report for the route in use. It is refused by name at load (`config._verify_count_qualification`), at composition (`candidate_settings_from_runtime`) and at use (`_count_attested` → `QualifiedCountRoute.admits`).
- No tracked profile sets it. The runner reuses F4 `_count_attested` and the production observation request.

**Files:**
- New: `src/image_correction/count_qualification.py`, `scripts/count_verifier_qualification.py`, `configs/evaluation/count-verifier-set.example.json`, `tests/unit/count_qualification_doubles.py`, `tests/unit/test_count_qualification.py`.
- Changed (26, `git diff --stat 042c4111`):
  - src: config, candidate_coordinator, visual_verifier, visual_composition (pure prompt and request extraction), and 4 hash-scope manifests;
  - 2 profiles;
  - tests: 6 test files and the depth fixture;
  - docs: README, configs/README, scripts/README, docs/verification.md, N087, R3-method-metrics, docs/note/README, implementation-notes.

### Checks

All ran once each, through the limiter, with `-n 2`.

**Lint and types**

| Check | Command | Result |
|---|---|---|
| ruff check | `.venv/Scripts/python.exe -m ruff check .` | All checks passed! |
| ruff format | `ruff format --check .` | "861 files already formatted" |
| ruff format, test file after its last edit | `ruff format --check` | "1 file already formatted" |
| flake8 | `-m flake8` on the changed Python files | exit 0 |
| mypy | `-m mypy --platform win32` and `--platform linux` from the worktree root | "Success: no issues found in 282 source files" (each) |

**pytest**

| Run | Scope | Result |
|---|---|---|
| bt11 | `tests/unit/test_count_qualification.py` (final bytes) | 155 passed |
| scoped suite | import origin, touched modules, `*config*`, r1_local_routes, `count*`, `edit_batching*`, `method*`, visual_verifier/visual_composition importers, golden | 4559 passed in 560.90s, exit 0 (before the `write_report` fix and the `@example`s, which bt11 covers) |
| bt5 | 6 affected files | 501 passed |
| bt7 | hash scopes plus json_depth | 231 passed |
| bt9 | golden | 11 passed (repinned `correction.example.yaml` to `2f4f5fd5e592…`: it gained the thresholds-only `count_verifier_qualification` block) |

### Mutants

There were 10, on a scratch copy, each run with focused tests (`-X faulthandler`, `-n 2`, `-x`). The baseline was 46 passed.

| Mutant | Result |
|---|---|
| M1 at-use `admits` skipped | killed |
| M2 `admits` drops the qualified maximum | killed |
| M3 `admits` ignores an escalation | survived; `@example`s added; replay killed |
| M4 route paths joined with dots | killed |
| M5 `report_path` pattern removed | killed |
| M6 false-attestation gate off by one | killed |
| M7 `os.replace` instead of `os.link` | killed |
| M8 load skips the thresholds comparison | killed |
| M9 image bytes not re-hashed | killed |
| M10 runner accepts another prompt revision | killed |

### not_run

- **Live qualification run** (GPU or VLM): there is no hardware or live authorization, and no registered set exists. This blocks binding a real report.
- **Linux execution of the `os.link` race test:** runs in Ubuntu CI.
- **Full suite:** per rule 111, push CI is canonical.
- **Hash scopes, json_depth and golden after the last edits:** not rerun. The only changes since were formatting and the body of `write_report`; no import or config changed.

### Open (attempt 1; settled by decision 309, 2026-10-13)

1. `min_cases` is applied per kind (attempt 2: run-wide distinct images).
2. 308a uses the CSV + static page procedure, not the review page.
3. The Claude route is not qualifiable, and an escalated call never attests.
4. A mixed V06 call never attests a total.
5. `max_count` is the largest true count with a positive probe.
6. TTL/HEAD binding and HMAC were not adopted.
7. Magnitude tiers were reduced.
