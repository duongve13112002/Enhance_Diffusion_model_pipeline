> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-CONCEPT-QUAL: qualification job for the cloud SAM concept translator (decision 564 rule 5)

R-IDs: R-236, R-261. Kind: feature. Trivial: no. Worktree `.tmp/worktrees/r3-concept-qual` at `f3836d00`.
Run limit: Step 0 reads only; later attempts have no GPU, no paid or network call (all doubles). The live Haiku run is a separate PM go.

## Brief header (decision 336)

- **Goal:** a cloud concept translator (`count_verification.sam.concept_provider_id` = `claude` or `gemini`) can be qualified end to end by `scripts/count_verifier_qualification.py`; a passing sam-route report binds its translator (provider + model), and `use: attest` loads only with such a report.
- **Done check:** see 0.4.
- **Scope:** `scripts/count_verifier_qualification.py`, `src/image_correction/count_qualification.py`, `concept_provider_clients.py`, `config.py` (one validator), new tests, docs touched once at acceptance.

## Step 0

### 0.1 What exists (source-read, nothing run)

- The CLI refuses a cloud translator on purpose: `_concept_client` raises `ValueError` for `concept_provider_id` not in `{None, local}` (`scripts/count_verifier_qualification.py:181-187`). It always uses `verification_client_context` (local VLM).
- The route identity already names a cloud translator: `sam_route_identity` -> `concept.translator` = `sam_translator_identity` -> `cloud_translator_identity` = `{provider_id, model_id}` (`count_qualification.py:1593-1618`, `1699`). `run_sam_qualification` digests it into every reading (`translator_sha256`, `2833`).
- `use: attest` reads a report in `verified_route` (`2140-2215`): digest, set, thresholds, route kind, then `route_differences(report route, route_identity(settings))` field by field, so a report made under claude/haiku binds only a profile with the same provider and model. It is applied at load by `config.py:14700-14720`.
- The only thing refusing a cloud translator under `use: attest` is an unconditional `raise` in `_validate_sam_concept_provider` (`config.py:12920-12924`).
- `run_sam_qualification` calls `concept_client()` and then `english_concept(client=...)`, but never calls `CloudConceptClient.bind_job` (only `SamCountRouteReader._read` does, `count_route_reading.py:535`). An unbound cloud client raises `sam_concept_job_not_bound`, so every converted row would end as a failed row. This is the real functional gap.
- A cloud call is admitted only for a job in the pinned arm manifest: `(mode "edit", original_sha256)` (`claude_reference_verifier.py:145-155`, `claude_arm_manifest.py:79`). A qualification run has no original prompt, so it has no registered identity.
- Calls per job are capped twice: `JobCallCounter(concept_max_calls_per_job)` and the ledger per-job cap. A job that needs more distinct conversions than the cap makes later keys `sam_concept_call_cap_reached` -> `sam_concept_vlm_failed` -> a failed row, and a failed row stops the report from passing.
- The repo holds no registered count set: only `configs/evaluation/count-verifier-set.example.json` (zero digests; refused) and the generation plan (60 images, 9 entity types). Profiles carry `set_sha256: 000...0`.

### 0.2 Unknowns and failure modes

- Number K of distinct converted (ENTITY text, claim language set) keys in the real set: unknown until the user's set exists; it is the exact Haiku call count of one run.
- The bound report is a full `sam` route report (SAM 3 on GPU for every image), not a translator-only test; the translator calls are a small part of it.
- Failure modes: unbound job (above); K above the per-job cap; manifest/window not holding the calls; a ledger-window mixup (qualification calls counted in a run window); a smoke call that leaves no trace in the report; a report made under one model and attested under another (covered by `route_differences`, to be tested); Gemini accidentally spending without its own go; any `ANTHROPIC_*` variable in the environment changing the endpoint.

### 0.3 Questions (ranked, with my default)

1. **Set and exact call count.** No real set exists in the repo. Default: qualify on the user's registered 60-image set (no new set, no new pass rule: the profile's `min_cases`, `max_false_attestations`, `confidence` apply unchanged). A no-call `concept-plan` command prints K from the set; the run is refused unless `1 smoke + K <= --max-concept-calls` (CLI value, at most 10 for Haiku under decision 564). If K > 9, I stop and ask; I do not shrink the set.
2. **Full sam-route report.** Default: yes. `run --route sam` with the cloud translator is the qualification (SAM on GPU; the L40S or the 8 GB machine). My attempts run it only with doubles; the live run (smoke 1, then K) is a separate PM go with a GPU preflight.
3. **Job registration.** Default: the qualification job's original-prompt identity is derived from the set digest and the concept prompt revision (`sha256("sam-concept-qualification" NUL set_sha256 NUL SAM_CONCEPT_REVISION)`); a new `concept-job` subcommand prints the `("edit", digest)` manifest entry without any call. The PM adds it to the pinned arm manifest, grants `sam_concept` and sets the window/job/ledger values (decision-563 pool, ledger path, `window_calls >= 1 + K`); I never edit a manifest under `configs/` or a `*.local.yaml`.
4. **Translator identity.** Today a cloud translator is `{provider_id, model_id}` only. Default: for `claude` also bind the SDK `runtime_revision` and the `sam_concept` role-inference row (thinking, effort), since they change the reading; local identity is untouched (no existing pin moves) and no cloud report exists yet. Gemini keeps provider + model plus its `sam_concept` stage inference if the settings expose it.
5. **Gemini and the loader.** Default: lift the unconditional attest refusal for both providers, because attestation still needs a bound passing report (fail closed through `verified_route`) and no Gemini report can exist without a Gemini run. The CLI treats both providers through one seam; no Gemini live run is made or planned here (it needs its own go). Alternative: keep Gemini refused under `use: attest` by a source check; I advise against it (source clamp, decision 315).

### 0.4 Plan and finish line

Steps (each two task-file lines):

1. Research evidence table and Configuration impact below (no code).
2. `count_qualification`: `run_sam_qualification` binds a cloud client to the registered qualification job (`bind_job(job_id, allow_cloud=True, original_prompt_sha256=derived)`) before the first call; a client that is not bound or not admitted fails closed (a failed row, never a silent skip). Add `concept_plan(settings, count_set)` (K, no call) and `concept_job_sha256(set_sha256)`.
3. `cloud_translator_identity`: add the Claude fields of Q4; update the digest-pin tests that really move (expected none: local only).
4. CLI: `_concept_client` returns the cloud factory (`cloud_concept_client_factory`) for claude/gemini; new `--max-concept-calls` (required for a cloud concept run; hard ceiling over the smoke and the run), `--concept-smoke` (one real ENTITY conversion, prints the record, writes no report, books one `sam_concept` call), `concept-plan`, `concept-job` subcommands; whole-batch preflight like `_claude_reader` (K + smoke against the ledger window and the cap) before the first call.
5. `config.py`: replace the unconditional `use: attest` refusal by the existing report binding (load-time `verified_route`), keep every other cloud-concept check (cloud policy, window, `sdk_max_retries` 0, caps).
6. Tests (CPU, labelled doubles, no network): see finish line. Mutants 3-10 on the changed lines. Docs once at acceptance (script docstring, `docs/note` row, `tasks/R3_CONCEPT_QUAL_TASK.md` audit).

Finish line (all checkable):

- A run of `run_sam_qualification` with a double Claude verifier binds the job, books exactly `K` calls, writes a report whose route names `{claude, haiku model}`; the same report loads under `use: attest` with the same provider and model, and is refused with another model, another provider, a local translator, a failed report or a different prompt revision (each a test).
- The unbound, unregistered job, `allow_cloud` false, over-cap (K above the cap or `--max-concept-calls`) and provider-failure cases each give a closed refusal or a failed row, with zero extra calls (test counts calls).
- `concept-plan` and `concept-job` make no call; the smoke books 1 call, writes no report; total calls never exceed `--max-concept-calls` (<= 10).
- `use: attest` with a cloud translator and no report (or a zero set digest) is still refused at load; the local path and all existing reports are unchanged.
- Test sets from the brief pass through `test_slot.py` (count-qualification, `test_vlm_gaps_1b_*`, configs sweep only if a profile changes, the four digest-pin suites, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, every importer of a changed module), `ruff format --check`, ruff, mypy once.

### 0.5 Configuration impact (draft, completed at step 1 after the go)

| Value | Source | Notes |
|---|---|---|
| Translator provider and model | `count_verification.sam.concept_provider_id`, `claude.model_id` / `gemini_vlm.model` | existing; part of the route identity |
| Calls per job | `count_verification.sam.concept_max_calls_per_job` (profile) | existing; must hold K |
| Run call ceiling | new CLI `--max-concept-calls` (no source default; required) | refusal test: missing, 0, below 1 + K |
| Window, ledger path, granted roles, per-day limits | profile `claude.escalation.primary_vlm_arm` + pinned manifest (PM-owned) | no source value |
| Qualification set, thresholds | `count_verification.qualification` | unchanged |
| Qualification job identity | derived from set digest (protocol-bound, classified) | printed by `concept-job` |
| Timeouts | `concept_timeout_seconds`, `timeout_seconds` | existing |

`None` of these is a new source default; no model, budget or cap is pinned in source.

## Steps (attempt 1, GO: CPU, doubles only; PM answers Q1-Q5 yes, plus: `use: attest` with a cloud translator needs the provider in `verification.attesting_providers`; registering the job in the pinned manifest is NOT in scope)

1. `count_qualification.py`: `cloud_translator_identity` now binds provider, model, `runtime_revision`, role/stage label and the reply-changing client settings (Claude: `CLAUDE_CONCEPT_FIELDS` + `sam_concept` role_inference row; Gemini: window sampling/thinking/output bounds); local identity untouched. Added `CONCEPT_JOB_LABEL`, `concept_job_sha256(set)`, `ConceptPlan`/`concept_plan`, `bind_concept_client` (provider-matched client, bind to `count-qual-<set12>.<owner_run_id>`, admission refusal before the first call), `run_concept_smoke`; `run_sam_qualification` binds through `bind_concept_client`.
2. `concept_provider_clients.py`: `CloudConceptClient.admission_refusal()`, optional run `ceiling` counter (`RUN_CEILING_KEY`), `cloud_concept_client_factory(call_ceiling=)`. `config.py`: the unconditional `use: attest` refusal is replaced by "provider must be listed in `verification.attesting_providers`" (the report binding stays `_verify_count_qualification` -> `verified_route`, field by field). `correction_production.py`: comment only.
3. `scripts/count_verifier_qualification.py`: cloud `_concept_client(resolved, call_ceiling)`, `_check_concept_calls` (1 + K <= `--max-concept-calls`, K <= profile cap), `run --concept-smoke`, `--max-concept-calls`, `concept-plan`, `concept-job`; a cloud sam run starts no local VLM (preflight group `sam3` only).
4. Tests: new `tests/unit/test_concept_qualification.py`; updated `test_vlm_gaps_1b_{cloud_route,concept_composition,config}.py` (old "refused under attest"/"provider+model only"/"CLI refuses cloud" assertions). `docs/note/R3-vlm-gaps-1b.md` updated once (identity, attest condition, qualification section).

## Research evidence

| Question | Source | Status |
|---|---|---|
| Why the CLI refused a cloud concept | `scripts/count_verifier_qualification.py` `_concept_client` (code inspection, pre-change) | code inspection |
| How a report binds a route | `count_qualification.verified_route` / `route_differences` / `sam_translator_identity` | code inspection + new tests |
| Admission of a cloud call | `CloudConceptClient.bind_job`, `ArmJobManifest.admits` (`(edit, original_sha256)`) | code inspection + doubles |
| Ledger call ids | Claude ledger derives ids from job id + digest, so the ledger job id is per run | code inspection + test |
| Decision 537 listing | `verifier_may_attest(provider, attesting_providers)` | code inspection + both-direction tests |
| Live Haiku/Gemini behaviour | none | `not_run` (no paid or network call) |

## Configuration impact and audit

| Value | Config home | Example/profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| Run call ceiling | CLI `--max-concept-calls` (no source default) | script docstring, `concept-plan` prints the minimum | ceiling 1+K accepted, exact K calls | missing, 0, below 1+K, local provider with a ceiling | configurable |
| Calls per job | profile `concept_max_calls_per_job` | existing profiles | K at the cap accepted | K above the cap refused (off-by-one mutant M9 killed) | configurable |
| Translator provider/model | `concept_provider_id`, `claude.model_id` / `gemini_vlm.model` | existing | another model/provider/setting = another digest | report of another translator refused at load | configurable |
| Translator reply settings (Claude: max tokens, temperature, response mode, prompt bytes, geo, snapshot, `sam_concept` inference; Gemini: tokens, thinking, temperature, response bytes) | existing profile keys, now part of the identity | existing | each changed setting changes the digest | stale report refused | configurable |
| `use: attest` listing | `verification.attesting_providers` | existing | listed -> loads (both providers) | unlisted -> refused (both providers); `qualify_only` needs none | configurable |
| Window, manifest, ledger, per-day limits | profile + pinned manifest (PM-owned) | not touched | n/a | unregistered job refused before the first call | configurable (PM) |
| Set, thresholds, timeouts | `count_verification.qualification`, `concept_timeout_seconds` | unchanged | unchanged | unchanged | configurable |

Retained literals: `CONCEPT_JOB_LABEL`, `RUN_CEILING_KEY` and `CLAUDE_CONCEPT_FIELDS` are `protocol-bound` (identity/counter keys, not deployment choices). No `defect`. No profile under `configs/` changed, so the configs sweep was not required. Local identity and all existing pins unchanged (proved by `test_the_local_translator_identity_is_unchanged_by_the_cloud_identity_fields` and the digest-pin suites below).

## Results (all FOREGROUND via `test_slot.py`, `-n 2`, private basetemp; doubles only)

| Set | Result |
|---|---|
| New `test_concept_qualification.py` (40 tests) | pass |
| Count-qualification suites (b1) | 1617 passed |
| sam route, `test_vlm_gaps_1a/1b_*`, new tests (b2) | 456 passed |
| Digest pins, `test_json_depth`, bound-scope, le_cap, literal tables (c1) | 1117 passed |
| `test_config_key_effect`, config_effect gates/scan (c2) | 124 passed |
| `test_evidence_hash_scopes` (c3) | 96 passed |
| Other importers of changed modules (c4) | 948 passed, 1 skipped (no symlinks) |
| `ruff format --check`, `ruff check`, flake8 (changed files) | clean |
| `mypy` whole `src/image_correction` | no issues, 462 files |

Mutants (scratch copy, focused tests, once): M1 admission refusal dropped, M2 provider match dropped, M3 job digest ignores the set, M4 run ceiling not enforced, M5 attest listing not required, M6 ceiling forgets the smoke call, M7 claude identity drops the inference row, M8 job id ignores the run, M9 per-job cap off by one, M10 smoke takes the last key: all 10 KILLED.

`not_run`: any live Haiku or Gemini call; GPU SAM run; the full suite (CI is canonical); Windows+Ubuntu CI dispatch; the configs sweep (no profile changed); registering the job in the pinned arm manifest (PM-owned, rule 3).

## Live-run commands for the PM (all with `--project-root <root>`, absolute interpreter, profile = the PM's cloud-concept sam profile)

1. `count_verifier_qualification.py concept-job --set <set>`: no call; prints the `("edit", original_sha256)` entry to register.
2. `count_verifier_qualification.py concept-plan --config <profile> --set <set>`: no call; prints K, `min_max_concept_calls` = 1+K, the profile cap, the translator digest.
3. `count_verifier_qualification.py run --config <profile> --route sam --set <set> --concept-smoke --max-concept-calls <N> --confirm-live --preflight-profile <p>`: one `sam_concept` call, no report.
4. `count_verifier_qualification.py run --config <profile> --route sam --set <set> --output runs/count-qualification/<name>.json --concurrency <n> --max-concept-calls <N> --confirm-live --preflight-profile <p>`: needs GPU SAM; 1+K <= N <= 10 for Haiku. After a pass, bind `report_path` / `report_sha256` and set `use: attest` with the provider in `verification.attesting_providers`.

## Handoff labels

- **Current status:** attempt 1 complete on CPU with doubles; nothing committed (PM commits).
- **What was already done:** steps 1-6, tests, mutants, static checks, one docs update.
- **What the next agent must do:** PM go for the live run: register the job (command 1), choose the set and N, run 2-4 on the GPU host.
- **What must not be repeated:** the test groups and mutants above on these bytes; Gemini qualification (needs its own go).

## Fix round 1 (reviews A and B of `f3836d00..da11ebe4`; decision 568)

Step 0 was approved earlier; the PM brief of this round is the plan. Root causes and sweep confirmed before any edit:

| Class | Confirmed root cause | Sweep result (before any edit) |
|---|---|---|
| 1 Vacuous pass (B-F1) | `run_sam_qualification` skips every translator step when `converted` is empty; nothing in the report or in `verified_route` requires a translator reading, so a K = 0 report binds `use: attest` to a translator that never read. | `summarise` passes on `images`, `false`, `failed`, `negatives` only. vlm/claude/gemini rows: `validate_outcome` makes every answered row prompted and `failed == 0` is required, so a passing report always holds >= 1 verifier reading (structural; test added). Agreement: its members are those routes; its `sam` member has the K = 0 shape (same count over `member.sam`). Local translator: same K = 0 shape (pre-existing). **STOP check:** `use: attest` appears in no committed `configs/**/*.yaml` (every `use:` is `qualify_only`), and the repository holds no committed report and no `runs/count-qualification/`, so no committed report is invalidated; the class is fixed for local too. |
| 2 Listing bypass (A-F5, B-F2) | decision-537 listings live only in pydantic validators; `model_copy`/`model_construct` skip them; `_verify_count_qualification` repeats only the report binding. | Eight validator-only sites by content: reference verifier (`_require_reference_provider_listed`), gemini and claude model-memory confirmers, claude verification escalation, claude count counter, the new sam concept attest, gemini count counter, and the gemini edit verifier (`require_listed_verifier`; an eighth the brief did not list). |
| 3 Ceiling (A-F3/F4, B-F3/F4) | the ceiling is a per-process `JobCallCounter`; ledger job ids differ per process (`...smoke.<owner>` vs `...<owner>`, forced by unique call ids), so a smoke and a run each get the whole ceiling; no window preflight; the smoke prints a literal `calls: 1`. | Ceilings the CLI takes: `--max-concept-calls` (fixed here) and the claude/gemini count readers' own ledger preflight (`_claude_reader`/`_gemini_reader`, already ledger-based, unchanged). Ledgers booked into: the Claude arm ledger (role `sam_concept`) and the Gemini VLM ledger (stage `sam_concept`); both get a read-only family count and a window read. |

### Fix round 1: changes, tests and mutants per finding

| Finding | Root cause (class) | Sibling sweep | Change | Test | Mutant (all KILLED) |
|---|---|---|---|---|---|
| B-F1 (A) vacuous pass | a K = 0 set skips every translator step and nothing demands a reading; `summarise` has no translator term | vlm/claude/gemini rows always hold >= 1 verifier reading (`validate_outcome`); agreement's `sam` member and the local translator have the same shape | `require_translator_reading` before any call in `run_sam_qualification`, `_check_concept_calls`, `concept-plan`, `command_run` (route sam, cloud and local, before the preflight); `verified_route` refuses a translator route whose report has 0 readings (`translator_reading_count`, `_route_has_translator`) | `test_a_set_that_converts_nothing_is_refused_before_any_call[claude/gemini/local]`, `test_verified_route_refuses_a_passing_report_with_no_translator_reading[x3]` (hand-built K = 0 report), CLI K = 0 tests, `test_a_translator_reading_is_...` | M1 guard `< 0`; M2 reading check `< 0` |
| A-F5 / B-F2 listing bypass | decision-537 listings only in validators; `model_copy`/`model_construct` skip them | 8 validator-only sites (reference verifier, 2 model-memory confirmers, Claude escalation, Claude and Gemini count counters, sam concept attest, Gemini edit verifier incl. `verification.provider_id`) | `config._verify_attestation_listings`, called from `resolve_runtime_settings`; validators kept | `test_attestation_listing_resolve.py`: one `model_copy` probe per site (10 cases) + wiring through the public resolver | M7 call dropped (10 fail); M8 count.claude site dropped |
| A-F3/F4, B-F3/F4 ceiling | per-process counter; smoke and run have different ledger job ids so each got the whole ceiling; no window preflight; smoke printed a literal `calls: 1` | Claude arm ledger and Gemini VLM ledger both get a read-only family count (`...count-qual-<set12>.` prefix) and a window read | `CloudConceptClient.capacity_refusal` (seeds the ceiling from the ledger, then window; unreadable ledger refuses; codes `sam_concept_ceiling_short`, `_window_short`, `_ledger_unreadable`) run by `bind_concept_client(calls=K)` before the first call; `ConceptSmoke.booked` = ledger after - before, printed as `calls_booked` | ceiling-below-K, prior bookings, smoke-then-run, window short/exact, unreadable ledger, smoke books 2 rows -> `booked == 2`, ledger family-count tests (both ledgers) | M3 seed dropped; M4 window `< 0`; M9 `calls=0`; M10 literal `booked = 1`; M11 cancelled rows counted (both ledgers) |
| A-F1 factory | no test drove the real factory with `call_ceiling` | n/a | none (test gap) | `test_the_real_factory_applies_the_ceiling_to_a_run` and `..._counts_the_ledger_window_...`, through `script._concept_client` and the real `cloud_concept_client_factory` (only the provider composition replaced) | M5 factory ignores `call_ceiling` |
| A-F2 identity sweep | identity keys were checked only in groups | both providers, every reply-changing key + `model_id` + the `sam_concept` inference row | none (test gap); key list written out, not derived from the constant | `test_a_changed_reply_changing_setting_refuses_the_bound_report` (18 cases) + completeness test | M6 `max_response_bytes` dropped (3 tests fail) |
| B-F5 `max_response_bytes` | Claude concept identity omitted a bound that decides whether a reply is refused | One rule: a setting is named when a different value can change a row; Gemini already named it; local identity and `CLAUDE_ROUTE_FIELDS` untouched | `CLAUDE_CONCEPT_FIELDS` gains `max_response_bytes` | `test_max_response_bytes_binds_the_claude_concept_identity_and_no_other_pin` | M6 |
| A-F6 | prompt-revision mismatch and `command_run` past the preflight untested; docstring line 15 contradicted `use: attest` | n/a | docstring now says a qualify-only run needs none | `test_a_report_of_another_prompt_revision_is_refused[2]`, `test_a_cloud_run_passes_the_preflight_with_the_sam_group_and_forwards_its_ceiling` | covered by the tests above |
| 5 revert | comment-only edit of `correction_production.py` | n/a | reverted; `git diff f3836d00 -- src/image_correction/correction_production.py` is empty | n/a | n/a |

Existing tests changed by the new rules: `tests/unit/test_edit_arm_verifier.py` (the byte-pin of `claude_call_ledger.py` moves to the new sha, with a comment: one read-only SELECT added, no table, row check or reservation rule changed); `count_qualification_doubles.with_block` now lists the provider a cloud counter needs (the old helper built an unlisted Claude counter with `model_copy`, exactly the bypass now refused at resolve); `english_only_reports` fixture (test-only switch of the K = 0 guard) for the report/combination/dump tests that deliberately use an exactly-English SAM set (`test_agreement_count_route.py` module mark, 2 tests in `test_sam_count_route.py`, 1 in `test_sam_count_dump.py`); `test_the_script_runs_the_sam_route_with_its_concurrency` now uses a set that converts one text; `test_vlm_gaps_1b_concept_clients.DoubleVerifier` gained the ledger side.

Results (FOREGROUND via `test_slot.py`, `-n 2`, doubles only, none over 9 min): `test_concept_qualification.py` + `test_attestation_listing_resolve.py` + `test_vlm_gaps_1b_concept_clients.py` 148 passed; the 90 importers of the changed modules (and `test_sam_count_route`, `test_vlm_gaps_1b_*`) in two slices: 3468 + 3029 passed, 19 failed on first run, all 19 fixed as listed above and the 10 touched files rerun: 654 passed; digest pins + `test_json_depth` 1018 passed; `test_config_key_effect` 24 passed; `test_evidence_hash_scopes` 96 passed (one part); configs sweep (398 test files that name `configs/` or import `image_correction.config`, in 14 runs) all passed, 0 failed (skips only for symlink/OS/absent local artifacts). Mutants: 11, all killed (list above). `ruff check`: `All checks passed!`; `ruff format --check`: `19 files already formatted`; `flake8`: no output; `mypy` (project config, `src/image_correction`): `Success: no issues found in 462 source files`.

Manifests that still move (B-F6, not re-pinned): the `count_qualification.py`, `config.py`, `claude_call_ledger.py`, `claude_reference_verifier.py`, `concept_provider_clients.py`, `gemini_generation_verifiers.py`, `gemini_vlm_ledger.py` and `gemini_vlm_provider.py` bytes are listed in the implementation-file digests of `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.IMPLEMENTATION_FILES`, `images_edit_served_evidence` (micro-batch and capacity-one lists) and `qwen21_qualification` (so their `implementation_sha256` moves, as it already did at `da11ebe4`); `config.py` alone is also listed in `embedding_live_smoke`, `gemini_smoke`, `scripts/wp9_gemini_diagnostic.py` and `scripts/wp10_vlm_live_requalification.py`. `correction_production.py` no longer moves them. No test pins these digests (sweep passed); any already-recorded qualified run keyed on them needs the PM's requalification decision.

Configuration audit delta (no new tunable; no profile under `configs/` changed): ceiling (`--max-concept-calls`) now counts the ledger window's family bookings, so smoke + run share it (override: ceiling 3 with 1 prior accepted; refusal: ceiling 2 with 1 prior, window short, ledger unreadable); window capacity comes from the existing ledger window (no new value); `max_response_bytes` is an existing profile key now in the Claude concept identity (override: changing it refuses the report; class `configurable`); `verification.attesting_providers` is re-checked at resolve (10 `model_copy` refusal probes). New literals: ledger codes `sam_concept_ceiling_short/_window_short/_ledger_unreadable` and `RUN_CEILING_KEY` are `protocol-bound`; no `defect`.

`not_run`: any live call, GPU run, the full suite and the Windows+Ubuntu CI dispatch (CI is canonical), registering the job in the pinned manifest (PM-owned). Live-run command 3/4 above: the ceiling `N` must now hold the calls already booked for the set (a smoke books 1) plus K; `concept-plan` still prints `1 + K` as the minimum for a fresh ledger.

## AUTO PROGRESS 2026-11-06T00:10:06+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual):
  - `## r3-concept-qual`
  - `M scripts/count_verifier_qualification.py`
  - `M src/image_correction/claude_call_ledger.py`
  - `M src/image_correction/claude_reference_verifier.py`
  - `M src/image_correction/concept_provider_clients.py`
  - `M src/image_correction/config.py`
  - `M src/image_correction/correction_production.py`
  - `M src/image_correction/count_qualification.py`
  - `M src/image_correction/gemini_generation_verifiers.py`
  - `M src/image_correction/gemini_vlm_ledger.py`
  - `M src/image_correction/gemini_vlm_provider.py`
  - `M tasks/R3_CONCEPT_QUAL_TASK.md`
  - `M tests/unit/test_concept_qualification.py`
  - `M tests/unit/test_gemini_vlm_ledger.py`
  - `M tests/unit/test_route_a_ledger.py`
  - `... 4 more lines`
- last changed files: `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\tests\unit\test_concept_qualification.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\tests\unit\test_gemini_vlm_ledger.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\.tmp\cq\pt.sh`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\tests\unit\test_attestation_listing_resolve.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\tests\unit\test_vlm_gaps_1b_concept_clients.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\tasks\R3_CONCEPT_QUAL_TASK.md`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\tests\unit\test_route_a_ledger.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\src\image_correction\config.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\scripts\count_verifier_qualification.py`; `D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-concept-qual\src\image_correction\count_qualification.py`
- last assistant text: Jobs 0–15 are registered, so I'll use job 12 instead of 20 for the prefix-collision case.
