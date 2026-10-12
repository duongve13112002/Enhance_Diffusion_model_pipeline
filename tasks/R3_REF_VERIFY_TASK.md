# R3-REF-VERIFY: optional VLM verification of retrieved generation references (R-250)

## Task brief

- **Task name:** R3-REF-VERIFY
- **Responsible role:** implementer `opus-refverify`
- **Task difficulty and assigned model:** high; Claude Code CLI, Claude Opus 5.5 (`claude-opus-5-5`), no agent definition named in the brief
- **Reasoning effort and reason:** high (VLM gate inside the evidence-hashed generation pipeline; changes which references reach the generator; binds a new VLM reply into job evidence)
- **Preloaded skills:** none named
- **Objective:** after retrieval and before the first generator call, one VLM step checks every reference the frozen bundle would send against the ORIGINAL request (text + trusted ledger) and drops each one that conflicts (negated object/attribute, wrong sense, off concept). Configurable, on by default; off = today's behaviour.
- **Current status:** attempt 1 complete, ready for review (see Handoff).
- **What was already done:** see Progress log.
- **Scope and affected files:** generation retrieval sections only (`config.py` generation retrieval settings, `generation_pipeline.py`, `generation_pipeline_runtime.py`, new module, prompt contract, profiles, tests). Implementer A edits `config.py` editing sections in parallel.
- **Expected output:** code, tests, prompt, profiles, note, this file.
- **Acceptance criteria:** brief "Design rules" and "Gates".
- **Constraints and security cautions:** no live calls, no GPU, no `.secrets`, no `.git` writes.
- **What must not be repeated:** research rows below.

### Research required before code

1. VLM client image path (images per request, runtime multi-image support, byte/pixel/token budgets, chunking).
2. Where the frozen bundle is built; R-225 overflow; R-229 `retrieval_unavailable` cap.
3. Structured-reply validation, depth inventory.
4. Evidence hash scopes of the touched files.

### Configuration impact

New block `generation_pipeline.retrieval.reference_verification` (schema `config.GenerationReferenceVerificationSettings`, explicit-profile validator, every field required):

- `mode` on|off (lifecycle/behaviour; profiles `on` per user "Default bật nha").
- `vlm_stage` verification|audit: which configured VLM stage connection, request parameters and lease serve the call (provider/model reuse; no new endpoint).
- `timeout_seconds` (stage deadline; counted with the other generation stage seconds against `deadlines.job_seconds` while on).
- `max_references_per_call` (images per VLM call; RuntimeSettings refuses a value whose `n * image_max_tokens + stage max_output_tokens` does not fit the per-slot context, or whose `n * max_image_bytes` exceeds `vision.max_total_image_bytes`).
- `max_image_pixels`, `max_image_bytes` (per-reference input bound; `max_image_bytes <= vision.max_image_bytes`).
- Profiles: `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb{,-correction}.example.yaml`, `configs/qwen-image-2-1.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`. GPU lease: existing orchestrator heavy slot (no new setting). Concurrency: per job, no new setting.

## Progress log

- 2026-10-12 16:28 pre-mortem not yet present; polling every 2 min until 17:28 at the latest.
- Research Q2 done: bundle built in `generation_retrieval.retrieve_generation_references` (allocation in `generation_references.allocate_generation_references`); orchestrator `GenerationPipelineService._retrieve` (`generation_pipeline.py` ~2487) stores `bundle`, `service_bundle`, `reference` artifacts and `run.record["retrieval"]`; R-229 cap `CAP_RETRIEVAL_UNAVAILABLE` added there; bundle validator requires `retrieval_failure` => text_only + `retrieval_unavailable`. Cloud Gemini `forbidden` drops every allocation `dropped_cloud_destination` (bundle text_only).
- Research Q1 partial: generation verifier (`visual_verifier.VisualVerifier.build_generation_call`) already sends candidate + all references in ONE call through `visual_composition.QwenVisualVerifierTransport`; budgets `VisualVerifierSettings.max_images/max_image_bytes/max_total_image_bytes`.
- 16:34 pre-mortem arrived (`.tmp/agy-work/refverify-premortem-g/out/premortem.md`, Gemini). Mapping in "Pre-mortem mapping" below.
- Research Q1 more (source-verified): `qwen_client.request_inline_completion` bound 66 images/request, per-image `max_image_bytes`, total `max_total_image_bytes` (vision block); `config.py` ~1222 static guard `max(stage output) + image_max_tokens < context_size // server_parallel_slots`; `RuntimeSettings._validate_generation_enhancement` (~7250) refuses `max_reference_images * image_max_tokens + max_output_tokens >= per-slot context` -> copy that rule for `max_references_per_call`. Dev vision: ctx 16384, 2 slots, image_max_tokens 1024, max_output 4096 -> at most 3 images/call.
- Stage client: `qwen_client_from_settings(resolved, stage=...)` / `managed.lease_factory(stage)`; stages limited to `VLM_STAGE_ROLES` (`base, planner, audit, verification, prompt_enhancer`); request params `vision.request_parameters(stage)`; `inline_judgement(..., timeout_seconds=, deadline_monotonic=)` override per call. The `stage` string passed to `request_inline_completion` is free (owner pattern), e.g. `reference_verify`.
- Q2 more: orchestrator `_stage(run, name, seconds, call, heavy)` appends `run.timeline` entries {stage, queued_at, started_at, finished_at, overrun} (the 250b timing; stored at terminal write) -> a separate stage `reference_verification` gets timing for free. Resume from RETRIEVING re-runs planning+retrieval (so verification re-runs); resume past ENHANCING reads the stored bundle via `read_verified_bundle` -> storing the VERIFIED bundle makes resume + correction reuse it.
- Q3: depth inventory `tests/fixtures/r3_depth_inventory.json` rows are {file, function, parser, ordinal, call, bounded, class, reason}; `test_closed_capability_inventory` compares AST inventory to the fixture -> new `_parse` in a new module needs a BOUNDED row (copy `auto_reference_audit.py::_parse`).
- Q4: probe of hash scopes: `config.py`, `auto_reference_audit.py`, `qwen_client.py` are in top scopes gemini-reference, flux-http, qwen-http, served, capacity-one; generation_* modules are in none. Top scope test = import closure of roots -> the NEW module must not be imported by config.py or any scoped module (otherwise manifests break). config.py edit stales those 5 routes (also stale from implementer A's config edits).
- 17:05 ctx-nudge. Ledger payload decided: trusted ledger requirements as `{id, kind, text}` (`requirement_ledger.LedgerRequirement`), request text verbatim from `run.submission.prompt` (checked against `plan.ledger.original_prompt_sha256`). Client wiring: copy `build_production_stages` verification/audit contexts (`managed.lease_factory(stage)` or `qwen_client_from_settings`) and `auto_reference_audit.inline_judgement(..., timeout_seconds=)`. Heavy slot: default priority (like planning). Only two test factories need the new block: `tests/unit/test_generation_retrieval.py::retrieval_settings` and `test_generation_retrieval_config.py::_off`. Next: code (config -> profiles -> generation_references -> new module -> runtime stage -> orchestrator -> prompt doc -> tests).
- Profiles with a retrieval block (6): `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/evaluation/r3-gen-8gb.example.yaml`, `configs/evaluation/r3-gen-8gb-correction.example.yaml`, `configs/qwen-image-2-1.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml` (all retrieval `mode: "off"` today). Test factories building retrieval settings: `tests/unit/test_generation_retrieval{,_config,_attacks}.py`, `test_generation_keyword_scripts.py`.

- 17:40 ctx-nudge. DONE: config model + RuntimeSettings check + job-deadline validator (`config.py`); block in all 6 profiles (dev/8gb: 300 s, others 120 s); test factories (`REFERENCE_VERIFICATION` constant in `test_generation_retrieval.py`, factory default mode off; `_off` uses on); `generation_references.py`: 3 drop outcomes, `VERIFICATION_DROP_OUTCOMES`, cap `reference_verification_unavailable`, models `GenerationReferenceVerdictRecord`/`GenerationReferenceVerificationRecord`, bundle field `reference_verification` (exclude_if None) + `_validate_verification`. Decisions: VLM verdict enum adds `unknown` (= failure, whole verification unavailable); VLM identity = reported wire `model` (client already refuses `model != expected_model`); request digest = sha256(UTF-8 prompt) (`prompts.build_prompt_envelope`). NEXT: new module `generation_reference_verification.py` (template, `qwen_reference_verifier`, `_parse`, `verify_generation_references` + apply), runtime `verify_references`, orchestrator stage in `_retrieve`, prompt doc, depth row, tests, note.
- 18:30 ctx-nudge. DONE: new module (`parse_verdicts`, `apply_reference_verdicts`, `is_verification_of` = orchestrator re-derives the result bundle from its record, `qwen_reference_verifier`); orchestrator `_verify_references` in `_retrieve` (heavy stage `reference_verification`, priority = enhancement; overrun -> `stage_timeout`, error -> `orchestrator_error`, wrong result -> `verification_binding_mismatch`, all unavailable+cap; Deadline/Cancel/StageFailure re-raised); runtime `ProductionGenerationStages.verify_references` (per-call timeout = min(stage end, job deadline)) + `reference_verifier` kwarg (None -> `verifier_not_configured` fail-closed) + wiring by `vlm_stage`; prompt doc `prompts/vlm/generation-reference-verify.md` + README row; depth row; `ScriptedStages.verify_references` double; CAP allowlist pin updated in `test_generation_references.py`; `tests/unit/test_generation_reference_verification.py` (53/54 pass; injection test needs a ledger-trusted text). Existing 6 generation suites green (352). NEXT: fix injection test; orchestrator tests (timeline heavy, overrun cap, cancel, stored bundle verified, R-225 in job); config override/refusal tests + profiles on; run json_depth/hash_scopes/8gb/http suites; ruff/mypy; mutants; note + task-file sections.

## Design (written before code)

- **Placement:** new orchestrator stage `reference_verification` in `GenerationPipelineService._retrieve`, after the bundle binding check and BEFORE artifacts are stored, so the stored bundle, resume and correction all see only the verified bundle. `_stage(..., heavy=True)` (GPU lease on 8 GB; VLM unload is the existing managed-pool idle lifecycle), stage seconds = `reference_verification.timeout_seconds`, timing in `run.timeline`.
- **Skip rules (no VLM call, no cap):** mode `off` -> bundle unchanged (today's behaviour), record `{"status":"off"}`; bundle has no references (text-only, Gemini `forbidden` R-232, cap overflow to zero) -> `not_applicable`.
- **Module** `generation_reference_verification.py` (not imported by config.py): code-owned template `GENERATION_REFERENCE_VERIFY_V01` + digest; pure `verify_generation_references(judge, bundle, images, request_text, ledger, settings...) -> ReferenceVerificationOutcome`; strict parser; `apply_reference_verdicts(bundle, ...) -> GenerationReferenceBundle` rebuild.
- **Wire:** per call, images in roster order labelled `reference_id` = `R<roster_index>` mapped back to blob sha256 in code; response schema enum = exactly the call's ids; reply `{"verdicts":[{"reference_id","verdict","reason"}]}`; verdict enum `keep|drop_conflict|drop_off_concept`; reason bounded string. Request text verbatim + trusted ledger requirements (text, polarity) as JSON data; references show keyword ids/subject.
- **Fail closed (all-or-nothing):** any chunk transport failure, timeout, non-strict JSON, duplicate/unknown/missing id, oversize reply, or digest-unbound reply -> status `unavailable`: zero references (bundle rebuilt text-only, allocations `dropped_reference_unverified`), cap `reference_verification_unavailable` added to `CAP_REASONS` and run caps. Never keep.
- **Drops are not caps (R-225):** new outcomes `dropped_reference_conflict`, `dropped_reference_off_concept` NOT in `_CAP_REASON_BY_OUTCOME`; keyword resolution stays `matched`; roster renumbered 1..N; status `text_only` if none remain. No refill from extras (frozen allocation; open question).
- **Multi-keyword reference:** one verdict per reference against the whole request; a drop removes it for all its keywords.
- **Evidence:** optional bundle field `reference_verification` (default None, excluded when None so old bundle digests and resume stay valid): mode, status, template id+sha256, request text sha256 (= original_prompt_sha256), ledger_sha256, VLM identity (stage role + model id), per-reference verdict {blob_id, reference_asset_id, verdict, reason}, reply sha256s, calls. Bundle digest binds it.
- **Images:** bytes as retrieved; per-reference pixel bound (`max_image_pixels`, header read) and byte bound (`max_image_bytes`) - an over-bound reference makes verification `unavailable` (fail-closed; no resampling, so the VLM sees exactly what the generator would). Open question: downscaled VLM view.
- **Config** `generation_pipeline.retrieval.reference_verification`: `mode on|off`, `timeout_seconds`, `max_references_per_call`, `max_image_pixels`, `max_image_bytes`, `vlm_stage` (`verification|audit`, reuses the configured VLM connection of that stage). Explicit-profile validator; RuntimeSettings check: `max_references_per_call * image_max_tokens + stage max_output_tokens < per-slot context` and `max_image_bytes <= vision.max_image_bytes`, `max_references_per_call <= 66`. Deadlines: `timeout_seconds` counted with the other stage seconds against `job_seconds` when mode on.
- **No chunk cap on references:** calls = ceil(N / per_call), all run (N bounded by `total_reference_limit` <= 64); no "extra calls" product cap.

## Pre-mortem mapping (attempt-1 tests)

| Item | Disposition | Test |
|---|---|---|
| 1.1 bind by identity | ids map to blob sha256 in code; Hypothesis permutation | property test |
| 1.2 dup/missing/extra | whole reply invalid -> unavailable | parser property + unit |
| 1.3 stale cache | no cache; per-job call; verdict bound to bundle/job | unit (two jobs same blob) |
| 1.4 digest mismatch | request text checked against `original_prompt_sha256` before the call | unit |
| 2.1 failure=keep | fail closed, cap | unit per failure kind |
| 2.2 partial | missing id invalid | unit |
| 2.3 chunk boundary | all-or-nothing, global ids | unit |
| 2.4 ghost id | schema enum + parser | unit |
| 2.5 empty bundle | not_applicable, no call, no cap | unit |
| 3.1-3.3 multilingual/negation/sense | model behaviour: prompt instructs; CPU tests only prove verbatim pass-through + drop application; live quality `not_run` | unit (verbatim request bytes) |
| 3.4 injection | request text only inside JSON data; system text says data-not-instruction | unit |
| 4.1 concurrency | no shared state; concurrent run test | unit |
| 4.2 lease | `heavy=True` stage | orchestrator test |
| 4.3 cancel | CancelledError propagates, no cap | orchestrator test |
| 4.4 timing | `run.timeline` entry; overrun -> unavailable cap | orchestrator test |
| 5.1 llama.cpp multi-image | project already sends multi-image inline calls; chunk size configurable incl. 1 | unit (per_call 1 vs N) |
| 5.2 size | bound refusal (fail closed) instead of resample | unit |
| 5.3 depth | loads_bounded + inventory row | test_json_depth |
| 6.1 R-225 | no refill, no cap | unit |
| 6.2 R-229 | own cap name | unit |
| 6.3 Gemini | not_applicable | unit |
| 6.4 correction | stored bundle is the verified one | orchestrator test |
| 6.5 digest/resume | optional field excluded when None | unit (old bundle digest unchanged) |

## Research evidence

Base commit `3a929196`; installed `.venv` packages unchanged.

| Source (version) | Raw/summary | Finding | Class |
|---|---|---|---|
| `qwen_client.request_inline_completion` (worktree src) | summary | At most 66 inline images per request; per-image `max_image_bytes`, total `max_total_image_bytes`; refuses `model != expected_model` | code inspection |
| `config.py` static VLM guard and `RuntimeSettings._validate_generation_enhancement` | summary | Rule `n * image_max_tokens + max_output_tokens < context_size // server_parallel_slots`, copied for `max_references_per_call` | code inspection |
| `generation_pipeline._stage` / `_HEAVY_PRIORITY` | summary | Timeline entries `{stage, queued_at, started_at, finished_at, overrun}`; heavy slot = GPU lease | code inspection |
| `generation_jobs.read_verified_bundle` (line 1179), resume path | summary | Resume past retrieval reads the stored bundle, so storing the verified bundle makes verification once per job | code inspection |
| `generation_retrieval` / `generation_references.allocate_generation_references` | summary | Bundle built and frozen there; R-229 cap and Gemini `forbidden` (all `dropped_cloud_destination`) | code inspection |
| `requirement_ledger.LedgerRequirement`, `prompts.build_prompt_envelope` | summary | Ledger payload `{id, kind, text}`; request digest = sha256(UTF-8 prompt) = `original_prompt_sha256` | code inspection |
| `tests/fixtures/r3_depth_inventory.json`, `test_closed_capability_inventory` | summary | New `loads_bounded` parser needs a BOUNDED row | code inspection |
| `test_evidence_hash_scopes.TOP_SCOPES` probe | raw: every top scope contains `config.py` and none of the `generation_*` modules | See Hash scope | experiment |
| Pre-mortem `.tmp/agy-work/refverify-premortem-g/out/premortem.md` (Gemini) | summary | Catalogue mapped above | agent finding |
| Qwen3.5-2B GGUF multi-image verdict quality | none | Not measured; the prompt contract is the only lever; live quality `not_run` | assumption |

## Changes

| File | Change |
|---|---|
| `src/image_correction/generation_reference_verification.py` (new) | Template V01, strict parser `parse_verdicts`, `verify_generation_references`, `apply_reference_verdicts`, `is_verification_of`, `qwen_reference_verifier` |
| `src/image_correction/generation_references.py` | 3 drop outcomes, cap `reference_verification_unavailable`, verdict/verification records, optional bundle field plus `_validate_verification` |
| `src/image_correction/generation_pipeline.py` | Stage `reference_verification` in `_retrieve` (heavy, timed, fail closed, result re-derived); `GenerationStages.verify_references` |
| `src/image_correction/generation_pipeline_runtime.py` | `verify_references` (per-call timeout = min(stage end, job deadline)); `reference_verifier` kwarg, unconfigured means fail closed; wiring by `vlm_stage` |
| `src/image_correction/config.py` (retrieval section only) | `GenerationReferenceVerificationSettings`, job-deadline validator, RuntimeSettings connection fit check |
| 6 profiles | Block, `mode: "on"` |
| `prompts/vlm/generation-reference-verify.md` (new), `prompts/README.md` | Contract plus row |
| `tests/fixtures/r3_depth_inventory.json` | BOUNDED row `parse_verdicts` |
| `docs/note/N084-generation-reference-verification.md` (new), `docs/note/README.md` | Note plus index row |
| Tests | New `test_generation_reference_verification.py` (54), `test_generation_reference_verification_pipeline.py` (10); config tests in `test_generation_retrieval_config.py`; factories in `test_generation_retrieval.py`; double in `generation_pipeline_doubles.py`; CAP pin in `test_generation_references.py` |

## Tests and checks

All runs used `.tmp/r3-ref-verify/run.sh` (footer environment, `test_slot.py`, `-n 2`).

- New, generation and required suites:
  - `test_generation_reference_verification{,_pipeline}.py`, `test_generation_retrieval{,_config}.py`, `test_generation_references.py`, `test_generation_pipeline*.py` (10 files), `test_json_depth.py`, `test_evidence_hash_scopes.py`, `test_r3_gen_8gb_profile.py`, `test_generation_http_client.py`, `test_auto_reference_reader_inventory.py`.
  - Result: **1152 passed, 1 warning**.
- Neighbouring suites:
  - `test_generation_correction_*` (4), `test_generation_enhancement.py`, `test_generation_jobs{,_api}.py`, `test_generation_resume_*` (4), `test_gemini_generator.py`, `test_config.py`.
  - Result: **1012 passed**.
- After the last test edits (the `scripted()` helper and the config tests), I reran only the pipeline file (10 passed) and the config file (93 passed). The full lists above were not rerun.
- Ruff on the 11 changed Python files:
  - `ruff check`: `All checks passed!`
  - `ruff format --check`: `11 files already formatted`
- mypy, project scope `src/image_correction`: `Success: no issues found in 266 source files`. Tests are outside the configured mypy scope; an ad-hoc run that included test files showed errors, mostly in existing test helpers. I fixed the 3 errors in my new pipeline test (the `scripted()` helper) and did not rerun mypy on the tests.

## Mutants

Driver `.tmp/r3-ref-verify/mutate.py` (deleted). Each mutant ran on a copy of `src tests prompts configs contracts tasks`, with focused tests only, `-n 2 -x`.

| Mutant | Result |
|---|---|
| M1 orchestrator skips `is_verification_of` | killed (foreign-bundle test) |
| M2 stage `heavy=False` | killed (heavy-slot peak) |
| M3 `unknown` verdict accepted | killed |
| M4 repeated id check removed | **survived, equivalent**: entry count = id count and final `set(result) == known` reject any repeat; check kept as defence in depth |
| M5 per-call timeout ignores remaining stage time | killed |
| M6 model change between calls accepted | killed |
| M7 bundle validator drops request/ledger binding | killed |
| M8 config ignores total image bytes | killed |

## Configuration audit

| Setting | Config path | Validation | Example/profile | Override / refusal test | Literal class |
|---|---|---|---|---|---|
| mode | `generation_pipeline.retrieval.reference_verification.mode` | `Literal["off","on"]`, required | 6 profiles `"on"` | `test_every_reference_verification_field_flows_through_with_non_default_values` / `..._refuses_invalid_values` (`maybe`, `True`); `test_every_tracked_generation_profile_turns_reference_verification_on` | configurable |
| vlm_stage | `.vlm_stage` | `verification`/`audit`; RuntimeSettings resolves the stage connection | `verification` | override `audit`; refusal `planner` | configurable |
| timeout_seconds | `.timeout_seconds` | 1..86400; sum with stage deadlines <= `job_seconds` | dev/8 GB 300, others 120 | override 17; refusals 0, 86401, float; `test_reference_verification_counts_against_the_job_deadline` | configurable |
| max_references_per_call | `.max_references_per_call` | 1..64; per-slot context and total-bytes fit | 2 | override 5; refusals 0, 65; `test_reference_verification_must_fit_its_vlm_connection` | configurable |
| max_image_pixels | `.max_image_pixels` | 1..32768^2 | 16777216 | override; refusals 0, ceiling + 1; unit `pixel bound` | configurable |
| max_image_bytes | `.max_image_bytes` | 1..134217728; <= `vision.max_image_bytes` | 16777216 | override; refusals 0, ceiling + 1, > vision | configurable |
| every field declared | block | explicit-profile validator | all 6 profiles | `test_reference_verification_declares_every_setting` (6 cases) | n/a |
| Model/provider/endpoint/device/lease | reuses the configured VLM stage connection and managed lease | existing | existing | Qwen adapter lease test | configurable (existing) |

Retained literals in the changed path:

- protocol-bound:
  - template id `generation_reference_verify_v01`, `_SYSTEM`, `VERDICTS`, `_CALL_STAGE`;
  - drop outcome and cap names, wire ids `R<n>`;
  - Pydantic ceilings 64 (= `total_reference_limit` ceiling), 32768^2 (inline attachment side), 134217728 (vision ceiling).
- safety-bound:
  - `_MAX_RESPONSE_CHARACTERS` 65536 (oversize reply invalid);
  - `MAX_VERDICT_REASON_CHARACTERS` 512;
  - `_CODE` and `_SHA256` regexes (evidence sanitising);
  - `[:64]` failure code bound;
  - `_HEAVY_PRIORITY` entry = enhancement priority (stage ordering, not a deployment choice).
- test-only: test constants (`REFERENCE_VERIFICATION`, sleeps 1.4 s, 0.1 s).
- defect: none.

## Hash scope

- `config.py` is in every top scope, so the change makes routes **gemini-reference, flux-http, qwen-http, served and capacity-one** stale. The same routes are stale from implementer A's `config.py` edits anyway.
- No other touched file is hash-scoped. The new module is not imported by `config.py` or any scoped module (probe above).

## Open questions (PM decision pending user review; conservative choice implemented)

1. **No refill after a drop.** The frozen allocation is not re-queried. Recommend keeping it: a refill would need a second retrieval plus verification round inside the deadline.
2. **Oversize reference is refused, not downscaled** (fail closed). Recommend keeping it: the VLM sees exactly what the generator receives. Revisit if the 8 GB live run shows frequent caps.
3. **`unknown` verdict makes the whole verification unavailable.** Alternative: drop only that reference. Recommend keeping it, because the user asked that a wrong VLM never silently passes.
4. **Mode on while retrieval is off is allowed**: no call, record `not_applicable`. Recommend keeping it, so profiles carry the user default.
5. **Stage overrun records `calls=0`**: the worker result is lost after the overrun. Recommend accepting it, since the cap and timeline carry the evidence.
6. **Resume never re-verifies.** A job first run with mode off and resumed with mode on stays unverified. Recommend accepting it (once per job; frozen bundle).

## not_run

- Live Qwen3.5-2B verdict quality, negation and word-sense accuracy, multilingual requests: no GPU or model loads allowed.
- 8 GB llama.cpp multi-image behaviour with `max_references_per_call` 2: needs the server.
- Windows and Ubuntu CI: the PM runs them.
- Full suite: worktrees never run it.
- Re-runs of the 2164-test lists after the final small test edits: superseded by the focused re-runs listed above.

## Handoff

- **Current status:** attempt 1 complete, uncommitted in the worktree; checks green as listed.
- **What was already done:**
  - stage, binding, runtime wiring, config, profiles, prompt contract, depth row and note;
  - 64 new tests plus config tests;
  - 8 mutants (7 killed, 1 equivalent).
- **What the next agent must do:**
  - review (high risk: evidence binding, fail-closed path, heavy-slot lifecycle);
  - PM: resolve the N084 number collision, decide the open questions, refresh the stale route manifests, run CI.
- **What must not be repeated:** the research rows above, the hash-scope probe and the mutant set (replay only if the target lines change).
