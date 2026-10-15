# R3-REQUEST-V2 (decision 355 Phase A; F-13; 369(3), 349; R-258, R-260, R-261)

Versioned `generation-jobs/2` request contract (size, aspect, input image, user references, text-check mode) bound into digests, durable inputs and resume. Brief: `.tmp/pm-state/briefs/request-v2.full.md` (PM main checkout). Pre-mortem: `.tmp/pm-state/reqv2-pm-g.md` (not present at Step 0, 2026-10-15; its catalogue becomes attempt-1 tests when it arrives).

## Task brief

- **Task name:** R3-REQUEST-V2. **Role:** implementer, Opus 5.5 (`claude-opus-5-5`), high risk (contract break, evidence binding). **Effort:** set by the PM; not stated to me.
- **Current status:** Step 0 written; STOPPED for PM approval (decision 336). No code, config or test changed.
- **Expected output:** `generation-jobs/2` request, validated, bound into `request_sha256`, the durable request document and resume; every v1 caller migrated or refused by name; then the 369(3) auto-reference refusal and removal of its `DEFERRALS` row.
- **Constraints:** no git writes, no GPU, network, installs or paid calls; PM-owned files untouched; `.secrets/` never touched.
- **Ignored evidence paths:** ignored `configs/**/*.local.yaml` in the main checkout (each needs the new required profile block; listed for the PM, not edited by me).

## Step 0

### 1. What exists (code inspection, HEAD `081f339b`)

| Piece | Where | Today |
|---|---|---|
| Wire model | `generation_jobs_api.py:49-58` `GenerationJobRequest` | prompt, enhanced_prompt, n, generator_id, seed, allow_cloud; JSON only, `extra="forbid"`, body bound by `multipart.max_metadata_bytes` (`:233`); no version field in the body |
| Contract identity | `generation_entry.py:40` `GENERATION_CONTRACT`, `generation_http_client.py:61,145` (`Literal["generation-jobs/1"]`), service-info check `:496-497` | `generation-jobs/1`; client refuses a mismatch (`service_contract_mismatch`) |
| Resolution + digest | `generation_pipeline.py:337-399` (`GenerationSubmission`, `ResolvedSubmission.document/record_document/sha256`), `_resolve` `:1375-1428` | digest = canonical JSON of the 6 resolved fields; record keeps prompt digests only |
| Admission / replay | `generation_pipeline.py:1450-1507`; store `generation_jobs.py:507-588` | replay keyed by actor + idempotency key + `request_sha256`; a different digest is `idempotency_key_reused` |
| Durable request | `generation_resume.py:27,111-136` (`generation_request_v1`, exact 6-field allowlist), `_store_request` `generation_pipeline.py:1737-1753`, `_restore_submission` `:1969-1987` | resume re-resolves and requires digest + document equality |
| Artifacts | `generation_jobs.py:142-155` `ARTIFACT_KINDS`, `PURGED_KINDS`; `add_artifact` `:982` | `request` kind exists; no request-image kind |
| Output size | generator profile `request.size` (`image_generation.py:219`; bounds `min_side/max_side/max_pixels/geometry_multiple` `:227-297`, checked in `normalize_generation` `:467-480`); runtime sends `binding.request.size` (`generation_pipeline_runtime.py:786`) | one size per generator; the image service already accepts a per-request `size` within its bounds |
| Measured call time | `generation_registry.py:192-208` binds `request.evidence_values()` (incl. size) into the batch measurement | `seconds_per_call` is valid only for the measured size |
| Gemini sizes | `generation_registry.py:107-125` wire literals (`image_size`, `aspect_ratio`, google-genai 2.23.0) | profile-level only |
| Multipart reader | `correction_api.py:498` `_read_multipart`, limits `CorrectionApiLimits` `:58-84` (`max_image_bytes`, `max_total_body_bytes`, `max_image_pixels`, `max_parts`) | reused by correction jobs; same listener limits object as the generation routes |
| Image header check | `image_headers.py:161` `read_encoded_image_header(max_image_pixels=)`, `:133` single frame | bounded header read without decode |
| 369(3) site | `auto_references.py:407,525-526` (`cap = min(policy.reference_budget(route_max), total_reference_limit)`, `dropped_by_cap`); `DEFERRALS` row `tests/support/config_effect_allowlist.py:1870-1882`; B5 review `tasks/R3_CONFIG_EFFECT_FOLLOWUP_B5_REVIEW.md:147` | trims; R-225 trim of the total limit is approved user behaviour and stays |

**v1 callers (all in-repo, grep `generation-jobs/1|GenerationJobRequest|GenerationSubmission(`):** `generation_http_client.py` (`CONTRACT`, `_encode_submission` `:668-681`), `generation_entry.py:40` (service-info), `scripts/r3_e2e/run_generation_e2e.py:960-970` (in-process submission) and its plan cases, `configs/evaluation/r3-gen-8gb-correction-client.example.yaml:7`, tests (`test_generation_jobs_api.py`, `test_generation_http_client.py`, `test_generation_resume_*`, `test_r3_e2e_generation_*`, 20+ pipeline tests through `GenerationSubmission`). Main checkout: no ignored local profile names `generation-jobs/1` (grep of `configs/`). Durable `generation_request_v1` documents may exist in job stores of the 8 GB host (open jobs at upgrade).

### 2. Unknowns and failure modes

1. **Unconsumed fields.** No consumer exists for an input image (generation pipeline is text-to-image; edits run through the correction jobs API, `run_generation_e2e.py:1717`), user references (no request-scoped path, F-05/gap-audit #5) or a text check (no reader, F-03). Accepting them and running anyway is a silent ignore (section 5); see Q1.
2. **Digest drift.** v2 must bind the resolved geometry and image digests; an upgrade changes every digest, so an idempotent replay of a v1 key after upgrade is `idempotency_key_reused`, and an open v1 job cannot resume under v2 rules.
3. **Measured time vs size.** `seconds_per_call` was measured at `request.size`; a larger per-request size makes `check_deadline_feasible` optimistic (deadline overrun, not a false pass, but a wasted GPU slot).
4. **Downstream geometry.** A non-square candidate may be refused by after-generation correction geometry (multiple, `source_max_pixels`), the verifier or the FLUX reference path; must refuse at admission or be proven to fit.
5. **Multipart attack surface** (if images are transported): duplicate or unknown part names, part count, total body, decompression bombs, media-type vs magic mismatch, animated images, EXIF orientation (digest raw bytes, never re-encode), record growth (digests only, no bytes or text).
6. **Hosted Gemini:** sizes are wire labels (`1K`, aspect literals), not `WxH`; explicit `WxH` cannot be honoured.
7. **Profiles:** a new required block refuses every profile without it, including 146+ ignored local profiles (PM patch list); the config-effect ratchet (`test_config_key_effect.py`) refuses an unread key.
8. **369(3) semantics vs R-225:** "refuse, never trim" (correction `max_reference_images`) must not undo the approved R-225 trim of the total limit; the count basis and the job outcome on refusal are unstated (Q5).
9. **Pre-mortem not yet available;** tests from it land in attempt 1 of each batch it touches.

### 3. Questions (ranked; [PM] = technical, PM may decide; [USER] = product semantics)

1. **[PM] Scope of consumption in this task.** Proposed: output geometry (aspect/size) is wired end to end now; `input_image`, `user_references` and `text_check` are defined, validated, transported, digest-bound, stored durably and resume-checked, but admission refuses a non-null value by name (`input_image_unsupported`, `user_references_unsupported`, `text_check_unsupported`, 400) until their consumers land (P1 edit canvas, P5 references, P8 readers); service-info lists them under `unsupported_fields`. The storage/resume path is exercised by labelled tests that open the admission gate (a module constant patched only in tests). Alternative B: define the fields and refuse, leaving byte storage to the consumer tasks (less code now, a second change to the durable schema later).
2. **[PM] v1: refuse by name (proposed), not keep.** v2 body requires `schema_version: "generation-jobs/2"` (project idiom, `correction_jobs_api.py:73`); a body without it or with another value is 400 `generation_contract_unsupported` (checked before field validation); service-info reports `generation-jobs/2`, so the existing client check already refuses a v1 client by name; a stored `generation_request_v1` document ends the job `failed` / `resume_request_schema_retired`. Evidence: every caller is in this repository and migrates in the same change; keeping v1 would give its requests silent profile defaults for size and aspect with a different digest shape.
3. **[USER] Output geometry per request.** Proposed: optional `aspect_ratio` (`"W:H"`, must be a key of the generator's profile table `output_geometry.aspect_sizes`, which maps it to `WxH`) or optional `size` (`"WxH"` within the generator's existing side, multiple and pixel bounds), never both (`output_geometry_conflict`); both absent take the profile `output_geometry.default_aspect_ratio` (committed `1:1` → today's `1024x1024`, 342(7)). A size with more pixels than the measured size is refused (`size_exceeds_measured_capacity`) while `batch.status: measured`. Gemini maps `aspect_ratio` to its wire literal and refuses `size`. With an input image (later), explicit geometry is refused because edits keep the source aspect (342(7)); outpaint/aspect-change edits (R-262(3)) wait for a route.
4. **[USER] User references and text-check override (needed before P5/P8, and for the wire shape now).** Proposed: each user reference is image bytes plus an optional short label; request-scoped, purged with the job, never stored in the knowledge base; counted with the input image against a required profile cap (refuse above, never trim, 342(5)); a user reference is sent before automatic ones and still passes REF-VERIFY. `text_check` is `lenient | strict | off` or null (profile mode, 346-348); a request may tighten (lenient → strict) but never switch checking off when the profile has it on.
5. **[USER/PM] 369(3) count basis and outcome.** Proposed: refuse only when `max_reference_images` (correction route budget) is the binding limit, per the B5 review; count = distinct automatic assets the allocator would send after the R-225 total-limit trim, plus user references and the input image when those exist; the correction is refused `reference_limit_exceeded` before any editor call, and the generation job ends non-pass with that reason (never trimmed, never a pass). The R-225 trim of `total_reference_limit` is unchanged.

Until answered: Q1/Q2 take the proposed answer if the PM approves; Q3 implements the proposal (reversible, logged "PM decision pending user review"); Q4 affects only refused fields' wire shape in this task; Batch 6 (Q5) waits for the answer.

### 4. Plan (batches, each with its finish line)

Pre-mortem catalogue → tracked tests in the first batch each class touches; bug-class rule (decision 130): fail-closed allowlist invariant "a v2 request is admitted only if every field is known, typed, within its named bound and consumed (or refused by name); the digest covers every resolved field and every image byte".

| Batch | Work | Finish line (checkable) |
|---|---|---|
| B1 contract + resolution | `GenerationJobRequest` v2 (`schema_version` required, `aspect_ratio`, `size`, `text_check`, image metadata); `GenerationSubmission`/`ResolvedSubmission` v2 document (resolved size, image digests, text mode); `_resolve` refusals (Q1, Q2, Q3); v1 refusal codes; record keeps digests and counts only | unit tests: v1 body → `generation_contract_unsupported`; each new field override + refusal; digest changes when any resolved field or byte changes and is stable under key order (Hypothesis property, derandomized `ci` profile) |
| B2 geometry profile + wiring | per-generator `output_geometry` (`default_aspect_ratio`, `aspect_sizes` / Gemini aspect list) in the loader and every committed profile with a generator (dev, linux-h200, r3-gen-8gb, r3-gen-8gb-correction, qwen-image-2-1, external-sglang-qwen-image-2-1, gemini overlay); load-time checks (entries inside generator bounds, default present, measured-pixel rule); `generate_call` sends the resolved size; Gemini mapping; deadline check uses the resolved size | non-default aspect reaches generator fields (labelled double); missing block and out-of-bounds entry refused at load; `test_config_key_effect.py` green with no new exemption |
| B3 transport | `multipart/form-data` submit (`request` JSON part + `input_image` + `user_reference_<i>` parts) through `_read_multipart` and `read_encoded_image_header`; JSON body stays for image-less requests; client encodes both | route tests: duplicate/unknown/extra parts, part and body limits, bomb, media mismatch, animated, digest of raw bytes |
| B4 durable + resume | `generation_request_v2` document; image artifacts of a new purged kind bound by digest; `_restore_submission` re-verifies bytes; `generation_request_v1` → `resume_request_schema_retired` | store/resume tests: tampered or missing image refused, v1 document refused by name, purge removes request images |
| B5 callers + docs | client `CONTRACT`, service-info, client example profile, e2e driver plan fields (`aspect_ratio`, `size`), tests migrated; docs once at acceptance (`contracts/README.md`, `docs/generation-pipeline.md`, `configs/README.md`, `scripts/r3_e2e/README.md`, `docs/note/R3-correct-http.md`, `implementation-notes.md`) | driver + HTTP client tests; list of ignored local profiles needing the block handed to the PM |
| B6 369(3) | after Q5: correction admission refuses an automatic plan above `max_reference_images` (binding limit only); `DEFERRALS` row and the findings-note line removed | behavioural test: 5 automatic assets vs committed 4 → `reference_limit_exceeded`, no editor call; R-225 total-limit trim test unchanged; `test_deferrals_are_effective_recorded_and_still_pending` passes with the row gone |

Checks per batch: focused pytest through `test_slot.py` (`-n` ≤ 2), Ruff/mypy once at the end, 3-10 targeted mutants on a scratch copy; no full suite in the worktree (Ubuntu CI is canonical).

### Research required before code

| Question | Source to read |
|---|---|
| `python-multipart` 0.0.32 parser callbacks and limits as used by `_read_multipart` (several file parts, per-part headers) | installed source `.venv/Lib/site-packages/python_multipart/multipart.py` + project `correction_api.py:498` |
| Pillow 12.3.0 header-only size read, decompression-bomb behaviour, animated WebP | installed Pillow source + `image_headers.py` |
| Image service per-request `size` semantics for FLUX.2 Klein and Qwen-Image routes (bounds, multiple) | `image_generation.py:423-535`, FLUX/Qwen service settings, notes N078/N083 |
| Gemini `aspect_ratio` / `image_size` wire values | `generation_registry.py:107-125` (google-genai 2.23.0, already cited); re-verify in installed `google/genai/types.py` |
| Starlette 1.6.0 / FastAPI 0.141.1 request streaming for multipart | installed source; existing `_json_body` pattern |
| Hypothesis 6.168.3 profiles in this repo | `tests/conftest.py` profile registration |

### Configuration impact

| Setting | Schema / profile source | Change |
|---|---|---|
| `generation_pipeline.generators.<id>.output_geometry.default_aspect_ratio`, `.aspect_sizes` (local) / aspect list (Gemini) | `config.py` / `generation_registry.py` generator models; all 7 committed profiles above | new, required, no source default; committed default `1:1` = existing `request.size` |
| generator `request.size`, `min_side`, `max_side`, `max_pixels`, `geometry_multiple`; `batch.status`, `seconds_per_call` | `image_generation.py`, `generation_registry.py` | read at admission for per-request size and the measured-pixel rule |
| listener `max_metadata_bytes`, `max_image_bytes`, `max_total_body_bytes`, `max_image_pixels`, `max_parts` | `correction.service` → `CorrectionJobsApiLimits.multipart` | now also bound generation multipart submits |
| store retention / purge of request images | `generation_pipeline.store` | new purged artifact kind |
| request image cap (input + user references) | new profile value, added with its consumer (P5), not in this task (an unread key fails the ratchet) | none now |
| `generation_pipeline.correction.max_reference_images` | existing | B6: trim → refuse when binding |
| client `contract` | `generation_http_client.py` client profile | `generation-jobs/2` (protocol-bound) |

Retained literals expected: `generation-jobs/2`, `generation_request_v2`, part names, error codes (protocol-bound); aspect/size regex bounds (protocol-bound parser limits).

## PM approval (2026-10-15)

Q1 option A, with an explicit internal capability set passed into admission (tests construct it with a capability on) rather than a patched constant; Q2 refuse v1 by name; Q3, Q4 as proposed (PM logs "pending user review"); Q5 as proposed, B6 may proceed. Run B1 then B2, then stop and report. Keep changes in `generation_jobs.py` / `correction_jobs.py` minimal (parallel task `r3-service-resources`).

## Design (B1/B2)

- Wire: `schema_version: "generation-jobs/2"` required; `aspect_ratio`, `size`, `text_check` (`lenient|strict|off`), `input_image` (`{sha256, media_type}`), `user_references` (`[{sha256, media_type, label}]`) are declarations; bytes arrive as multipart parts in B3. A body without `schema_version`, or with another value, is 400 `generation_contract_unsupported`, checked before field validation.
- Capability gate: `GenerationPipelineService(request_capabilities=...)`; production set `SUPPORTED_REQUEST_FIELDS` (B1: none; B2: `aspect_ratio`, `size`). A non-null field outside the set is 400 `<field>_unsupported`; service-info lists `unsupported_fields`.
- Digest document v2: `contract`, `prompt`, `enhanced_prompt`, `seed`, `requested` (raw caller values of `n`, `generator_id`, `allow_cloud`, `aspect_ratio`, `size`, `text_check`; None stays None, AC-07), `resolved` (same keys after profile resolution), `input_image` / `user_references` (sha256, media type, label; order kept, duplicates refused). Resume rebuilds the submission from `requested`, re-resolves and requires document and digest equality.

## Design (B3/B4; PM go 2026-10-15 after commit `cb5a9d86`)

- B3 route: `POST /v1/generation/jobs` accepts `application/json` (unchanged) or `multipart/form-data` read by `correction_api._read_multipart` with a generation part-name pattern (`metadata` JSON part, content type `application/json`; `input_image`; `user_reference-<i>`, i canonical from 0). Order: body parsed + contract check → `service.validate_submission` (gate and field refusals before any image header is read) → part set must equal the declarations (`request_image_parts_mismatch` 400) → per part: part content type = declared media type, `read_encoded_image_header` media = declared (`request_image_media_type_mismatch` 400), listener `max_image_pixels` (`request_image_too_large` 413, also Pillow bomb errors via new `ImagePixelBoundError`), `require_single_frame_image` (`request_image_not_single_frame` 422), undecodable (`request_image_invalid` 422); multipart bound violations → new `MultipartLimitError(ValueError)` → 413 `generation_request_too_large`, structure → 422 `generation_multipart_invalid`. Then `service.submit(images=ordered bytes)`.
- Service: `submit(..., images=())` binds bytes to declarations after `_resolve` (count → `request_image_parts_mismatch`, sha256 → `request_image_digest_mismatch`), keeps them on `_Run.request_images`; raw bytes never converted (EXIF, alpha, colour mode stay for the consumer, AC-14/15/16).
- B4: new purged artifact kind `request_image` (ordinal = position: input image first, then references), stored under policy `resume` with the request document; `_restore_submission` reads each, requires artifact sha256 and media type = declaration, else `resume_request_image_unavailable`; purge covers the kind.
- Additions made while implementing: `ImageFrameError` (an animation versus an undecodable image, so the route can name each); `validate_submission` also refuses a disabled or closing service first, as `submit` does; the client `submit(images=...)` sends the same multipart form (the boundary is redrawn while it occurs in any part); image part checks run in `asyncio.to_thread`. A JSON body that declares images is refused by the service as `request_image_parts_mismatch`.

## Pre-mortem mapping (`.tmp/pm-state/reqv2-pm-g.md`)

| Classes | Batch | Note |
|---|---|---|
| AC-01, 02, 03, 05, 06, 07, 08, 09, 24, 25, 26, 28, 29, 30, 31 | B1 | AC-01/02: a missing or unknown `schema_version` is 400 `generation_contract_unsupported` (v1 is retired, Q2), not 422 |
| AC-19, 20, 21, 22, 23, 32 | B2 | AC-21: there are no aspect bounds, because only profile-table keys are accepted and explicit sizes go through the generator side, multiple and pixel bounds |
| AC-13, 14, 15, 16, 18 | B3 | header-only check at transport; colour mode and alpha belong to the consumer (P1), so they are recorded and not converted |
| AC-10, 05 (store round trip) | B4 | config change on resume is already `config_changed` (`generation_pipeline.py:1297`); a v2 regression test is added |
| AC-11, 12 | B1 (wire), B5 (driver) | the wire carries bytes, never paths; a path string fails the schema. The driver's file paths go through project containment |
| AC-27 | B6 | refused `reference_limit_exceeded` (Q5), not `references_exceed_cap` |
| AC-17 | consumer (P1) | the input image is refused in this task; the transport is bounded by the listener's `max_image_pixels` |
| AC-04 | not applicable | an edit-like prompt with no image is a valid text-to-image request; no detector can tell the difference |

## Steps

(two lines per step)

- B1 source (in progress): `generation_pipeline.py` `REQUEST_CONTRACT`, `OPTIONAL_REQUEST_FIELDS`, `SUPPORTED_REQUEST_FIELDS` (empty), `RequestImage`, v2 `document()` (`contract`/`requested`/`resolved`/images), `record_document` (digests, counts), `submission_from_document`, `_request_images` (duplicate → `user_reference_duplicate`), `_resolve_geometry` (local size via `normalize_generation`; local aspect `aspect_ratio_unsupported_by_generator` until B2; Gemini aspect literal, size refused), `request_capabilities` ctor arg + `unsupported_request_fields`; `generation_resume.py` `generation_request_v2`, `decode_request` (v1 → `resume_request_schema_retired`), typed `parse_request`; API `schema_version` pre-check (400 `generation_contract_unsupported`), v2 model + `submission()`; entry contract v2 + `unsupported_fields`; client contract/identity/encoder; client example config.
  Design change: image declarations carry sha256 + media type (+ label); byte length dropped (the sha256 of the bytes binds content; B3 checks it). Tests: helper `resolved_submission` in `generation_pipeline_doubles.py`, 4 positional call sites migrated. Next: run focused tests, migrate `generation-jobs/1` tests and v1 resume-document tests, add B1 pre-mortem tests.
- B1 tests: migrated `test_generation_http_client.py` (v2 contract, identity `unsupported_fields` + malformed cases + property), `test_r3_e2e_generation_http.py`, `test_generation_resume_documents.py`, `test_generation_jobs_api.py`; `crash()` in `test_generation_resume_pipeline.py` takes `submission`. New `tests/unit/test_generation_request_v2.py` (108 tests): AC-01/02/03/11/24/25/26/31 route refusals, capability gate + service-info, value refusals, AC-06/07/08/09 digest distinctness, AC-05 Hypothesis round trip (key order), AC-28 409, AC-29 concurrent submits, stored v2 resume, capability downgrade on restart → `resume_request_unavailable`, v1 document → `resume_request_schema_retired`.
  Focused runs green: 789 + 321 (existing generation/config-effect sets) + 108 new. AC-30: existing `cloud_not_allowed` tests plus new `test_v2_geometry_of_a_hosted_generator_is_an_aspect_wire_value_and_never_buys_it` (Gemini file).
- B1 mutants (scratch copy, `.tmp/reqv2/mutants.py b1`, unmutated control exit 0): 10/10 killed — M1 `schema_version` type check, M2 input image in duplicate set, M3 `requested` dropped from digest, M4 capability gate off, M5 retired-schema job-id check, M6 media type unchecked, M7 duplicate `unsupported_fields`, M8 geometry conflict, M9 reference order, M10 `resolved` shape.

- B2 source (in progress): `generation_registry.py` `ASPECT_RATIO_PATTERN`/`SIZE_PATTERN` (pipeline reuses them), `GeneratorOutputGeometrySettings` (`default_aspect_ratio` key of `aspect_sizes`; keys `W:H` in lowest terms; each size exactly its ratio, no tolerance), `size_exceeds_measured_capacity` (measured batch only), `GeneratorSettings.output_geometry` required exactly with a client + validator (each entry through `normalize_generation`, measured-pixel rule); Gemini `allowed_aspect_ratios` (unique; non-null default must be in it). `_resolve_geometry`: local aspect → table entry, absent → `(default, default_size())`, explicit size → bounds + `size_exceeds_measured_capacity`; Gemini aspect must be allowed. `SUPPORTED_REQUEST_FIELDS = {aspect_ratio, size}`. Runtime `generate_call` sends `context.submission.size`; hosted passes `aspect_ratio=` to `GeminiGenerator.generate` (new kwarg, `_ProfileAspect.DEFAULT` sentinel = profile value; other values `gemini_aspect_ratio_unsupported`; sent in `response_format` and recorded). Deadline check unchanged: the measured-capacity refusal keeps `seconds_per_call` an upper bound.
  Profiles: `output_geometry` in dev (2), linux-h200 (2), r3-gen-8gb (2), r3-gen-8gb-correction (2), qwen-image-2-1, external-sglang (FLUX table 1:1 1024x1024, 4:3 1152x864, 3:4, 3:2 1152x768, 2:3, 16:9 1280x720, 9:16; Qwen table multiple 32, sides <= 1024: 1024x768, 960x640, 1024x576 ...); Gemini overlay `allowed_aspect_ratios` = all 14 SDK values. Tests so far: `config_factories` (`generator_output_geometry_payload`, gemini payload), registry fixtures, v2 digest/default tests, Gemini VALUE_ROWS + allowlist tests.
- B2 tests: registry (committed defaults = `request.size`, `output_geometry` required exactly with a client, AC-19/20/23 load refusals incl. pattern/extra/strict, entry may differ from `request.size` inside bounds, measured-pixel rule at load); Gemini generator (`allowed_aspect_ratios` value rows, default must be allowed, request aspect reaches the call only when allowed); request-v2 (AC-21 table served exactly per aspect, AC-23 measured capacity incl. equal pixels admitted and provisional unrestricted, AC-32 replaced table drives admission, local unknown aspects refused); runtime (admitted table size reaches the text and reference clients' `size` field); pipeline Gemini (requested aspect reaches `response_format` only from the allowlist).
  Config-effect ratchet: `GeneratorBatchSettings.status` is now read at admission, so its stale `validation-gate` exemption is removed from `tests/support/config_effect_allowlist.py` (`docs/note/R3-config-effect-findings.md` row 89 is updated at acceptance). Focused run: 2011 passed, 25 skipped (existing skips), then the ratchet set 112 passed.
- B2 mutants (scratch copy, `mutants.py b2`, unmutated control exit 0): 10/10 killed: M1 admission measured check, M2 default entry = `request.size`, M3 runtime sends the profile size, M4 pipeline Gemini allowlist, M5 exact ratio, M6 measured rule at load, M7 generator aspect check, M8 interaction drops the aspect, M9 `>` → `>=`, M10 lowest terms.
  Ruff/format/mypy once on the 21 changed Python files: fixed 3 RUF036, 6 E501/format, 5 mypy `index` errors in `parse_request` (`_exactly_typed` is now a `TypeGuard`; the trailing `assert isinstance` is removed). Re-ran: clean; the affected 7 test files passed 711.

- B3 source: `correction_api.py` `MultipartLimitError` and a `part_names` parameter on `_read_multipart` (the correction route's behaviour is unchanged: still `ValueError`, same default pattern); `image_headers.py` `ImagePixelBoundError`, `ImageFrameError`; `generation_jobs_api.py` multipart branch (`_multipart_body`, `request_image_part_names`, `request_image_parts`, `_parse_json` split out of `_json_body`); `generation_pipeline.py` `validate_submission`, `bind_request_images`, `ResolvedSubmission.request_images()`, `submit(images=)`, `_Run.request_images`; `generation_http_client.py` `submit(images=)`, `_encode_multipart`.
  Tests: new `tests/unit/test_generation_request_images.py` (multipart admission, refusal table, part names, listener bounds, gate before header read, 409, Hypothesis part binding, client round trip, boundary redraw); 5 B2 tests in `test_generation_request_v2.py` now send real parts.
- B4 source: `generation_jobs.py` kind `request_image` in `ARTIFACT_KINDS` and `PURGED_KINDS` (no other store edit); `generation_resume.py` `REQUEST_IMAGE_UNAVAILABLE`; pipeline `_store_request` stores the images (best effort, before the request document), `_restore_request_images` re-reads them in `_restore_run`. Tests: stored + restored round trip (AC-05), tampered/missing/rebound/media-type refusals, AC-10 `config_changed` with images, fail policy stores nothing, retention purges `request_image` (`test_generation_jobs.py`); `crash()` takes `images`.
- B3/B4 checks: Ruff, `ruff format --check` ("11 files already formatted") and mypy (7 source files) clean once; focused run of 7 files (request images, request v2, jobs, json depth, resume pipeline, jobs API, HTTP client): 613 passed.
- B3/B4 mutants (scratch copy of `src`, import from the copy verified, `-x -n 2`, unmutated control 63 passed): 12/12 killed (each a test failure): B3-1 extra parts admitted, B3-2 part media type unchecked, B3-3 header media type unchecked, B3-4 pixel bound as 422, B3-5 single frame unchecked, B3-6 headers read before the gate, B3-7 part-name index widened to `[0-9]+`, B3-8 client boundary not redrawn; B4-1 digest not bound, B4-2 restored media type unchecked, B4-3 `request_image` not purged, B4-4 request images not stored.
- Pre-mortem tests: AC-13 `bomb`/`above-listener-pixels` rows; AC-14/15/16 `test_ac14_ac15_ac16_images_are_admitted_unconverted_under_their_raw_digest`; AC-18 four animation rows of `test_ac09_ac13_ac18_a_part_outside_its_declaration_is_refused_by_name`; AC-05 `test_ac05_request_images_are_stored_and_restored_on_resume`; AC-10 `test_ac10_a_v2_job_with_images_under_another_configuration_ends_config_changed`.
- B2 miss found by the B3 focused run: `tests/unit/test_json_depth.py::test_closed_capability_inventory` failed at `cb5a9d86` (Gemini `_interaction_arguments(blocks, aspect_ratio)` call text; new `generation_resume.decode_request` parser row). Fixed in `tests/fixtures/r3_depth_inventory.json` together with the B3 `_json_body` → `_parse_json` move.

## Configuration audit (B1)

| Item | Source / profile | Validation | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `request_capabilities` (which optional fields this build consumes) | ctor arg; production `SUPPORTED_REQUEST_FIELDS` (B1 empty) | frozenset ⊆ `OPTIONAL_REQUEST_FIELDS` else `ValueError` | `test_a_field_outside_the_capability_set_is_refused_by_name_even_when_valid` | `test_an_invalid_capability_set_is_refused_at_construction`, `test_the_production_service_refuses_exactly_the_fields_it_does_not_consume` | protocol-bound (build capability, not a deployment choice; a field without a consumer is refused by name) |
| client `contract` | client profile (`r3-gen-8gb-correction-client.example.yaml`) | `Literal["generation-jobs/2"]` | client tests use the profile value | `generation-jobs/1`, `/3` refused (settings and service-info mismatch) | configurable field, protocol-bound literal |
| `generation-jobs/2`, `generation_request_v2`, `generation_request_v1` (retired), error codes | `generation_pipeline.py`, `generation_entry.py`, `generation_resume.py` | exact match | — | AC-01/02, Q2 tests | protocol-bound |
| `TEXT_CHECK_MODES`, `REQUEST_IMAGE_MEDIA_TYPES`, `_ASPECT_RATIO`/`_SIZE` grammars, `_FIELD_NAME` | pipeline, client | exact / fullmatch ASCII | admitted-value tests | value-refusal and 422 tests | protocol-bound (wire grammar; served values come from generator bounds) |
| Gemini aspect values | `GeminiAspectRatio` (google-genai 2.23.0) | membership | `9:16` admitted | `5:7` refused | artifact-bound |
| local explicit `size` | generator `client.request` bounds (`min_side`, `max_side`, `max_pixels`, `geometry_multiple`) | `normalize_generation` | `768x1024` admitted | `1000x1000`, `2048x512`, `1536x1536` refused | configurable (existing) |
| absent geometry | generator `request.size` / Gemini `aspect_ratio` | existing | default test | — | configurable (existing); B2 replaces with `output_geometry` |

## Configuration audit (B2)

| Item | Source / profile | Validation | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `output_geometry.default_aspect_ratio`, `aspect_sizes` (Q3 table, PM decision pending user review) | every committed local generator profile (8 blocks); missing block refused | pattern-anchored keys/values, `min_length=1`, lowest terms, exact ratio, default is a key, each entry through `normalize_generation`, measured-pixel rule; required exactly with `client` | `test_ac32_a_replaced_profile_table_alone_drives_admission`, `test_an_output_geometry_entry_may_differ_from_the_profile_size_inside_the_bounds` | `test_an_output_geometry_outside_its_rules_is_refused_at_load`, `test_output_geometry_is_required_exactly_with_a_defined_client` | configurable |
| Gemini `allowed_aspect_ratios` | `configs/overlays/gemini-generator.example.yaml` (all 14 SDK values); required field | `GeminiAspectRatio` members, no duplicate, non-null `aspect_ratio` must be in it; empty refuses every requested aspect | `test_v2_a_requested_aspect_ratio_reaches_the_call_only_from_the_profile_allowlist`, `test_a_request_aspect_ratio_reaches_the_call_only_when_allowed` | VALUE_ROWS refusals, `test_the_default_aspect_ratio_must_be_an_allowed_one_and_the_list_may_be_empty` | configurable (values artifact-bound to google-genai) |
| `ASPECT_RATIO_PATTERN`, `SIZE_PATTERN` (1-4 digit terms) | `generation_registry.py`, reused by the pipeline | fullmatch ASCII | admitted-value tests | value refusals (`10000:1`, fullwidth, whitespace) | protocol-bound (wire grammar; served values come from the profile and generator bounds) |
| `_ProfileAspect.DEFAULT` | `gemini_generator.py` | sentinel identity | omitted aspect sends the profile value | — | protocol-bound (distinguishes "omitted" from an explicit `None`) |
| measured-capacity rule (`size_exceeds_measured_capacity`) | derived from the profile `batch.status`/`client.request.size` | load and admission | provisional admits `1040x1040` | `test_ac23_a_measured_batch_refuses_a_size_above_the_measured_pixels`, `test_a_measured_batch_refuses_a_served_size_above_the_measured_pixels` | safety-bound (keeps the measured `seconds_per_call` an upper bound for the deadline check) |
| `"geometry-check"` prompt in `_resolve_geometry` | pipeline | only feeds `normalize_generation`'s size check | — | — | protocol-bound (placeholder text never sent) |

Ignored local profiles that need `output_geometry` (local generators) or `allowed_aspect_ratios` (Gemini) before they load (grep heuristic; PM-owned, not edited): `configs/evaluation/r3-gen-8gb*.local.yaml` (6), `r3-count-*-run.local.yaml` (4), `r3-e2e-knowledge-profile.local.yaml`, `zz-2bdec-v*.local.yaml` (4).

## Configuration audit (B3)

| Item | Source / profile | Validation | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| listener `multipart.max_parts`, `max_metadata_bytes`, `max_image_bytes`, `max_total_body_bytes` (now bound generation submits too) | existing `CorrectionJobsApiLimits.multipart` (`CorrectionApiLimits`) in every listener profile | existing (`max_total_body_bytes >= max_metadata_bytes + max_image_bytes`) | `test_a_body_over_a_listener_multipart_bound_is_413` (4 cases, values from the factory) | same (413 `generation_request_too_large`) | configurable (existing) |
| listener `multipart.max_image_pixels` (header read, bomb bound) | same | existing | `test_the_listener_pixel_bound_is_the_configured_value` (63 refused, profile default admitted) | `bomb`, `above-listener-pixels` rows | configurable (existing) |
| production capability gate before any header read | `SUPPORTED_REQUEST_FIELDS` (B1/B2) | `validate_submission` | — | `test_the_production_gate_refuses_images_before_any_header_is_read` | protocol-bound (existing B1 row) |
| `_REQUEST_PART_NAMES` (`metadata`, `input_image`, `user_reference-<canonical i>`), `metadata` part type `application/json` | `generation_jobs_api.py` | fullmatch ASCII | admitted tests | `test_a_part_name_outside_the_protocol_is_refused` (12 names), `metadata-not-json` | protocol-bound (wire grammar; the index has at most 9 digits, a parser bound; counts are bounded by `max_parts`) |
| error codes `request_image_*`, `generation_multipart_invalid`, `generation_request_too_large` | API, pipeline | exact | — | refusal table | protocol-bound |
| `MultipartLimitError`, `ImagePixelBoundError`, `ImageFrameError` | `correction_api.py`, `image_headers.py` | exception type | — | 413 / 422 rows | protocol-bound (names a refusal; the correction route keeps `ValueError` behaviour) |
| client boundary `secrets.token_hex(24)`, redrawn on collision; part filenames = part names | `generation_http_client.py` | — | `test_the_http_client_submits_images_the_route_admits` | `test_the_client_boundary_never_occurs_in_a_part` | protocol-bound (RFC 7578 framing; 48 hex chars < the 70-char RFC 2046 limit) |
| accepted image media types | `REQUEST_IMAGE_MEDIA_TYPES` (B1) | part type and decoded header both equal the declaration | AC-14/15/16 | media-type and `gif` rows | protocol-bound (existing B1 row) |

## Configuration audit (B4)

| Item | Source / profile | Validation | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| storing request images | existing `interruption_policy` (`resume` stores, `fail` stores nothing) | existing | `test_ac05_request_images_are_stored_and_restored_on_resume` | `test_request_images_are_not_stored_under_the_fail_policy` | configurable (existing) |
| artifact kind `request_image` (ordinal = position, purged with the other inputs) | `generation_jobs.py` `ARTIFACT_KINDS`, `PURGED_KINDS` | store kind check | retention test sweeps it | — | protocol-bound (store schema) |
| retention of request images | existing purge / retention settings | existing | `test_generation_jobs.py` retention test (`sweep_expired == 3`) | — | configurable (existing) |
| `resume_request_image_unavailable` | `generation_resume.py` | exact | — | `test_a_request_image_that_no_longer_matches_refuses_the_resume` (4 cases) | protocol-bound |
| config change on resume with images | existing `config_sha256` check | existing | — | `test_ac10_a_v2_job_with_images_under_another_configuration_ends_config_changed` | configurable (existing) |

Open (Q5 / B6): the resolver has no reference-count cap yet; transport admits at most `max_parts - 1` images (listener value).
