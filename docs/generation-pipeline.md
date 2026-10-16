# Generation Pipeline (R3)

Owner of the generation job stage machine, terminals, interruption policy, enhancement deadline, hosted (Gemini) route and Claude verification escalation for text-to-image jobs (R-165, R-219..R-223, R-232, R-233, R-241, R-243, R-244). Setting ranges and examples are in [configs/README.md](../configs/README.md). Per-task evidence, tests and residuals are in the linked `tasks/R3_GEN_*_TASK.md` files. Committed profiles keep `generation_pipeline.enabled: false`; nothing here is GPU-, cloud- or 8 GB-measured (`not_run`).

## Stage machine

`accepted` → `planning` → `retrieving` → `enhancing` → `generating` → `verifying` → [`awaiting_selection`, manual selection only] → [`correcting`, only with `generation_pipeline.correction`] → one terminal. Source: `generation_jobs.py` (`GenerationJobState`, `NON_TERMINAL_ORDER`); orchestrator `generation_pipeline.py`; production stages `generation_pipeline_runtime.py`.

- Only forward edges or an edge to a terminal are legal; a terminal row is immutable in SQLite (trigger).
- `completed` is named by one function (`_terminal_for_verdict`). It needs a full generation pass (verdict bound to job, candidate bytes, ledger, original prompt and references digests, caps equal to the job caps) or a bound correction pass.
- The manual-selection wait is outside the job deadline (`acceptance.selection_deadline_seconds`) and holds no GPU lease.
- Every prompt, tag-style included, goes through the VLM planner (R-244).

## Terminals

| State | Reason (examples) | Meaning |
|---|---|---|
| `completed` | `all_automated_checks_passed`, `corrected_checks_passed` | Full automatic pass; `deliverable` names the generation or the corrected image |
| `completed_unverified` | `candidate_unverified`, `deadline_exceeded`, any cap | A candidate exists, no pass. Never reported as passed |
| `needs_review` | `candidate_needs_review` | Verdict asks for review |
| `not_completed` | `candidate_not_completed` | Known failure of the best candidate |
| `failed` | `interrupted`, `config_changed`, `correction_interrupted`, `max_resumes_exceeded`, `resume_*`, `verdict_binding_mismatch`, `verdict_cap_mismatch`, `selection_missing`, stage codes | Fail-closed; the code is the cause |
| `cancelled` | `cancelled_by_caller` | Caller cancel |
| `timed_out` | `deadline_exceeded` | Job deadline with no candidate |

Caps (`CAP_*` in `generation_pipeline.py`): `deadline_exceeded`, `n_incomplete`, `retrieval_unavailable`, `reference_not_assignable`, `references_not_verified`, `enhancement_timeout`, `verification_timeout`, `identity_unreferenced` (a bound correction cannot rescue it; [retrieval](retrieval.md#numeral-names-and-unreferenced-identity)); the hosted route adds `cloud_references_forbidden`, a frozen expired bundle adds `bundle_expired`. A capped job cannot end `completed` by its own verdict. With `correction.mode: after_generation` a capped generation can still end `completed` when the bound correction passes with no cap (recorded residual, [GEN-ENHANCE-DEADLINE](../tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md)).

## Interruption policy (R-241, decisions 245, 246, 253, 255)

`generation_pipeline.store.interruption_policy`: `fail` (default) or `resume`. Task: [GEN-RESUME](../tasks/R3_GEN_RESUME_TASK.md).

| Situation after a restart | `fail` | `resume` |
|---|---|---|
| Running stage | `failed` / `interrupted` | continued (below) |
| `awaiting_selection` | keeps waiting; deadline applies | same |
| `correcting` | `failed` / `correction_interrupted` | same (a correction is never continued) |
| Deadline passed in the downtime | `timed_out` | `timed_out` (a waiting job applies the configured deadline action) |
| Configuration digest changed | `failed` / `config_changed` | same |
| Restarts used up (`max_resumes_per_job`, 0-10) | n/a | `failed` / `max_resumes_exceeded` |

- Resumable stages (allowlist `RESUMABLE_STATES`): `accepted`, `planning`, `retrieving`, `enhancing`, `generating`, `verifying`.
- One compare-and-set claim per restart; writes of a superseded run are fenced by the resume count. Two live processes on one store are unsupported.
- Durable inputs: request, plan and prompt documents, a `progress` record written before each candidate artifact, the hosted dispatch marker. Every binding is re-checked (candidate bytes, bundle, references, ledger, generator identity, prompt digest, bundle expiry). A binding that does not re-verify ends the job `failed` with `resume_*` (`resume_request_unavailable`, `_plan_`, `_prompt_`, `_retrieval_unavailable|partial|expired`, `_candidate_unavailable|tampered`, `_progress_unreadable`, `_generator_identity_changed|unavailable`, `_cloud_rights_unavailable`, `_state_not_resumable`, `_failed`).
- Verified candidates are kept; only missing seeds are generated, continuing the seed sequence. A stored enhanced prompt is reused (the enhancer is not called again). A job in `verifying` is verified again; no earlier verdict is carried.
- A hosted (Gemini) call is never sent again: uncovered seeds become failed seeds (`cloud_dispatch_interrupted`, `cloud_resume_not_redispatched`), so a resumed hosted job may end with fewer candidates.
- Claude: a call in flight at the crash is exempt from the per-job cap (`claude_escalation_resumed` table) but still counts in the rolling day share.
- Every record a stage writes under `fail` is also durable under `resume` and appended across attempts, never overwritten.
- Residuals: no liveness lease; terminal writes are not epoch-fenced; no revocation channel for a stored bundle's rights.

## Enhancement deadline and scheduling (decision 250b, ruling decision 254)

Task: [GEN-ENHANCE-DEADLINE](../tasks/R3_GEN_ENHANCE_DEADLINE_TASK.md). Root cause of the observed timeout (code reading and CPU doubles; no 8 GB measurement yet):

- The enhancer's own window (`vlm.enhancement.timeout_seconds`, was 60) covered GPU-lease wait, cold model load and both VLM calls, and cut `vision.startup_timeout_seconds` short.
- `unload_when_idle` with `idle_grace_seconds: 0` makes each enhancement a cold start.
- The heavy slot was FIFO, so a queued enhancement waited behind a generation.

Behaviour now:

- **Static budget**, validated at load (`RuntimeSettings.validate_generation_enhancement_budget`): `vlm.enhancement.timeout_seconds` ≥ managed startup + (calls + verification calls) × `call_timeout_seconds` + `deadline_margin_seconds`; that window + `requirement_planner.cleanup_timeout_seconds` (+ one window when Claude escalation covers prompt enhancement) ≤ `generation_pipeline.deadlines.enhancement_seconds`. Nothing grows at run time.
- **Overrun path**: the job generates from the original prompt through the enhancement-off path (same prompt-budget check, references kept), is capped `enhancement_timeout` and never ends `completed` by its own verdict. A fallback refusal stands; a fallback that itself overruns fails as `enhancement_fallback_timeout`.
- **Reasons**: `timeout` and `refused_deadline_exceeded` (model) are counted and may escalate to Claude; `enhancer_startup_timeout` (GPU lease, readiness, lease pre-check) and `enhancer_shutdown_timeout` (cleanup past its reserve) are infrastructure: capped, original-prompt fallback, never a model failure and never a paid escalation. A work-deadline `timeout` keeps its label when the teardown also overruns.
- **Telemetry**: `lineage["timing"]` (GPU-lease wait, VLM load, per-call seconds, timer that fired, configured values); non-finite or negative durations are written as null.
- **Scheduling**: `_PriorityGate` replaces the heavy semaphore: the enhancement stage is admitted before queued generation stages, then by arrival; no pre-emption; cancel-safe. It orders only this process; the cross-process host GPU lease is not ordered by it.

## Hosted Gemini generator (R-223, R-232, decisions 247, 250a, 253)

Task: [GEN-GEMINI-WIRING](../tasks/R3_GEN_GEMINI_WIRING_TASK.md). Enabled by a `kind: gemini` entry under `generation_pipeline.generators` ([overlay example](../configs/overlays/gemini-generator.example.yaml)); no live call has been made.

- A Gemini job is `completed` only with `policy.allow_cloud`, an atomically reserved budget, rights-checked or withheld references and a bound provider/model/kind identity; a request without `allow_cloud` is refused at admission (403 `cloud_not_allowed`).
- No fallback between Gemini and local generators; a failed hosted call ends the job with its precise reason (for example `gemini_provider_blocked`, `gemini_rate_limited`, `cloud_budget_exhausted`).
- References: `cloud_references: forbidden` (default) retrieves with all references dropped and caps `cloud_references_forbidden`; `rights_checked` sends only references whose frozen rights grant cloud transfer, none if any is withheld by a mismatch.
- The generation stage skips the local heavy slot (the generator's `max_concurrent_requests` bounds in-flight calls); plan, prepare and accept stages still use it.
- Admission order: request validation, replay lookup, then the advisory budget read (400 `cloud_budget_exhausted` when remaining < n; the reservation stays authoritative). A replay never runs new-job admission.
- Partial results: the pipeline keeps the paid candidates of a partly failed call and caps `n_incomplete`; an overrun or job deadline salvages finished slots; cancel and shutdown do not.
- Evidence: `generator_route`, `generator_identity`, `cloud_generation` (reserved calls, response ids, entry outcome `dispatching|interrupted|failed|partial|completed`), written durably for every exit that may have reached the provider. The provider has no seed: `generation.seed_kind` is `slot_index`.
- A reference over the generator's pixel bound fails the stage `gemini_reference_pixels_exceeded` before any paid call.
- Prompt gate is characters × `max_tokens_per_character` (an upper bound under an assumed tokenizer, not a count). Before any paid call, admission adds sent references × `max_tokens_per_reference_image` (an assumption, at least the documented 1120; committed profiles 2240, decision 369) and fails `gemini_input_tokens_exceeded` over `max_input_tokens`; references are never trimmed. Enhancement uses the dedicated Gemini template (`enhancement.prompt_ids.gemini`).

## Claude verification escalation for generation (R-243, R-240, decisions 236, 245, 248, 254)

Task: [GEN-VERIFY-ESC](../tasks/R3_GEN_VERIFY_ESC_TASK.md). The approved escalation model (`claude.approved_model_ids`; Haiku 5.5 in the committed profiles), composed only when the job allows the cloud and the profile enables `claude.escalation.roles.verification`; it needs `verification.protocol: observation_first_v1`. Committed profiles keep it off ([overlay](../configs/overlays/claude-escalation.example.yaml)).

- All n candidates are verified locally first. Then at most one Claude call, for the top-ranked candidate whose local verification failed or left a check unverifiable. A locally passed job, a locally violated (`NOT_COMPLETED`) candidate, a capped candidate, an unconfirmed identity or an automatic reference without cloud release is not escalated.
- Per check the stricter verdict wins; Claude fills only checks the local verifier could not verify. SATISFIED against VIOLATED merges to VIOLATED and writes a `claude-generation-verification-disagreement-v1` record (job, trigger, candidate index, candidate, ledger and references digests; no source digest). A disagreement never passes.
- `resolve_review` (generation only) lifts REVIEW to ACCEPT only when every check is SATISFIED, every preservation check passed and no uncertainty or issue remains; REJECT is never lifted.
- A trusted verdict needs both verifiers trusted and a label; Claude evidence without a label is refused.
- Cap and day share are shared with correction, planner and enhancer: 3 calls per job (`escalation_job_id` = job id), one rolling day share.
- The failure-rate window routes once per job (a window-routed job records no local outcome); every other job records one local outcome.

## Automatic Haiku planner escalation on the 8 GB profiles (R-236, R-246, decisions 293, 294, 296)

Task: [R3-HAIKU-ESCALATION](../tasks/R3_HAIKU_ESCALATION_TASK.md). The 8 GB generation and correction examples enable `claude.escalation` with the planner role and the per-request trigger, so an untrusted local ledger escalates without a per-job flag. Request `allow_cloud` is `bool | None`; absent means `generation_pipeline.admission.default_allow_cloud` (true in the 8 GB examples, false elsewhere). A Gemini generator still needs an explicit `allow_cloud: true`.

- Sequence: local Qwen, optional local repair and retry, one Claude fallback, then one strict Claude repair when `claude.escalation.triggers.per_request.repair_attempts: 1` and the fallback reply carries a ledger that is not trusted. The repair is held to the first reply (a dropped or retyped negative, count or other obligation never passes: `planner_repair_dropped_requirement`, NEEDS_REVIEW). The repair has its own call id and counts toward the per-job cap of 3 and the day budget. A resumed job that re-plans retries an attempt its dead process left in flight under the deterministic id `<id>.rN` (the interrupted call is exempt from the job cap but still counts toward the day budget); an attempt that already settled is never paid twice and ends `escalation_provider_failure` (untrusted).
- Day ceiling 25 per API key (required config `claude.escalation.budget.max_calls_per_key_per_day`, R-254), split 15 (8 GB host) and 10 (H200): `claude.escalation.budget.max_calls_per_day`. `claude.max_output_tokens: 8192` in every committed profile (thinking counts toward it; a `max_tokens` stop is labelled `output_truncated` and never repaired).
- Failure is closed: exhausted budget, API error, timeout, refusal, truncation or an unreadable reply ends `completed_unverified` / `ledger_untrusted` with `escalation_budget_exhausted` or the matching code. No ledger at all still fails with `planner_identity_missing`.
- Monthly USD guard (decision 297c): before every Claude reservation of any purpose (R3-USD-ALL-CALLS, decision 301b: evaluation planner, audit, verification and prompt enhancement as well as escalation, the strict repair included), the same ledger transaction sums the month's spend (settled calls at tokens times price, unsettled calls at their worst case) and refuses with `usd_budget_exhausted` when the call's worst case would pass the month's credit (`usd_hard_cap`) or, with `pacing: even_daily`, today's allowance (`usd_daily_pacing`); a month without a credit row refuses (`usd_no_credit_for_month`). At the Haiku 5.5 prices the 25 calls a day stay well under the roughly USD 3.3 daily share of USD 100, so the guard is a backstop. The e2e summary reports `usd` (month to date, today's allowance, remaining credit); settings in [configs/README.md](../configs/README.md).
- H200 is unchanged: Claude off, escalation off, `max_calls_per_day: 10`, `repair_attempts: 0`, `default_allow_cloud: false`.

Cause attribution: each job record carries `planner_attribution` (`planner_provider`, ordered `attempt_sequence`, `untrusted_reason`, `untrusted_cause`). `LEDGER_CAUSE_TABLE` in `planner_attribution.py` is the single code to class table: `model` (ledger diagnostics such as an uncovered, non-atomic or unbound segment, a dropped repair obligation, local schema/domain failures, Claude domain or incomplete-coverage failures), `prompt_or_system` (budget, deadline, rate limit, refusal, truncation, transport, local response-shape limits, Claude schema/response failures), `unclassified` (explicit entries and every unknown code, never `model`). Reason precedence, most specific first: a terminal Claude attempt that returned no ledger; the diagnostics of the planner reply (an unlisted code makes it `unclassified`); a complete ledger with untrusted coverage; the latest recorded attempt, with or without a ledger (a succeeded attempt names no failure, so the reason stays open); the `planner_deadline_exceeded` wrapper (`prompt_or_system`), the cause only when no attempt recorded an outcome; the structured parser's context (only when no planner attempt ran). The deadline wrapper is the cause only when no attempt recorded an outcome. Otherwise the latest recorded attempt outcome wins, whether that attempt was ledger-bearing or not, and whatever attempt was in flight at the deadline. Wrapper and fallback-ledger diagnostics (`trusted_ledger_incomplete`, `planner_deadline_exceeded`, `prompt_has_no_content`, `source_not_losslessly_parsed`, `unstructured_prompt_requires_planner`, `structured_semantics_unresolved`) never override an attempt outcome: two local schema failures are `local_schema_failure` / `model`, a deadline after a local incomplete-coverage reply is `local_incomplete_coverage` / `model`, and a planner timeout with no attempt is `prompt_or_system`. The e2e summary reports totals per class and reconciles them with the records ([r3_e2e README](../scripts/r3_e2e/README.md)).

## Generate then correct (R-233, decision 253)

`generation_pipeline.correction.mode: after_generation` runs correction on the selected candidate's exact bytes with the job's trusted ledger and frozen bundle (no second planner or retrieval call). A bound, uncapped automatic pass completes the job; the generation verdict is kept beside it. See [N077](note/N077-generate-then-correct-flow.md) and [configs/README.md](../configs/README.md). Task: [GEN-CORRECT](../tasks/R3_GEN_CORRECT_TASK.md). Orchestrator, store and routes: [GEN-PIPELINE](../tasks/R3_GEN_PIPELINE_TASK.md).

Over HTTP (R3-CORRECT-HTTP, [note](note/R3-correct-http.md)): `GET /v1/generation/jobs/{id}/deliverable` serves the image the record's `deliverable` names (the corrected image or the selected candidate), re-hashed against the record's digest (`job_has_no_result` / `job_has_no_deliverable` 409, `deliverable_unavailable` 410, `deliverable_digest_mismatch` 500); the receipt carries `request_sha256` and `config_sha256`; the authenticated `GET /v1/generation/service-info` reports the contract (`generation-jobs/2`), `service_id`, runtime digest and correction route. `generation_http_client.HttpGenerationService` is the client (settings in a client config such as `configs/evaluation/r3-gen-8gb-correction-client.example.yaml`; every setting required; non-loopback needs HTTPS and a key, decision 265) and `scripts/r3_e2e/run_generation_e2e.py --service-client` drives a running `correction-serve` with it.

## Request contract `generation-jobs/2` (R-260, F-13, decision 355 Phase A)

- **Version.** `POST /v1/generation/jobs` requires `schema_version: "generation-jobs/2"`; a missing or other value is 400 `generation_contract_unsupported`. v1 is retired: a stored `generation_request_v1` resume document ends the job `resume_request_schema_retired`.
- **Output geometry.** Optional `aspect_ratio` (`W:H`, a key of the generator's `output_geometry.aspect_sizes`; Gemini: a member of `allowed_aspect_ratios`) or `size` (`WxH` inside the generator's side, multiple and pixel bounds; refused for Gemini), never both (`output_geometry_conflict`). Neither takes `output_geometry.default_aspect_ratio` (committed `1:1`). A `measured` batch refuses more pixels than it measured (`size_exceeds_measured_capacity`), so `seconds_per_call` stays an upper bound. The table is a PM decision pending user review.
- **Declared but not consumed yet.** `input_image`, `user_references` (sha256, media type, label) and `text_check` (`lenient | strict | off`) are validated, transported, digest-bound and stored for resume; admission refuses a non-null value by name (`input_image_unsupported`, `user_references_unsupported`, `text_check_unsupported`) until the edit-canvas, reference and text-check consumers land. Service-info lists them in `unsupported_fields`.
- **Transport.** Image-less requests stay JSON. With images the body is `multipart/form-data`: a `metadata` JSON part, then `input_image` and `user_reference-<i>` parts that must equal the declarations (`request_image_parts_mismatch`). Each part's type and decoded header must equal the declared `image/png`, `image/jpeg` or `image/webp` (`request_image_media_type_mismatch`), be a single frame (`request_image_not_single_frame`, a multi-frame MPO JPEG included) and stay inside the listener `multipart` bounds (413 `request_image_too_large`, `generation_request_too_large`). A part header with a repeated or extended `name`/`filename` parameter is refused on the generation and correction routes. Raw bytes are never converted; they are stored as purged `request_image` artifacts and re-verified on resume (`resume_request_image_unavailable`).
- **Digest.** `request_sha256` binds the requested and resolved values and every image digest. `HttpGenerationService.submit(images=...)` sends the same form and refuses an unlisted media type before any request.

## Concurrency

Jobs overlap up to `admission.max_concurrent_jobs`; local GPU stages share `admission.max_concurrent_heavy_stages` (1 on dev and the 8 GB example, 4 elsewhere) behind the host GPU lease; the hosted generation stage uses its own limit. See [gpu-execution.md](gpu-execution.md).

## Image count n (R-221, decisions 278, 281a, 282a)

- **Splitting and dispatch.** A job's `n` (default `generation_pipeline.n.default`) has no profile maximum. It is split into calls of at most the generator's per-call `request.max_n` with consecutive seeds. Up to `generators.<id>.batch.parallel_calls` calls run at once inside the job's single heavy hold, and the rest queue. Results are stored in plan order.
- **Refusals.** n above 10,000 (the job request parser bound, `MAX_CANDIDATES_PER_JOB`) is refused `n_exceeds_request_parser_bound`. A measured `batch.seconds_per_call` that cannot fit `deadlines.generation_seconds` is refused `generation_deadline_infeasible` (400 at job admission). A provisional batch never refuses.
- **Cancellation and shortfalls.** Cancel, overrun and deadline cancel every started call. Fewer images than requested cap `n_incomplete`.
- **Measurement.** `scripts/generation_batch_measure.py` measures the batch values. A measured batch also carries the record's `measured_binding_sha256` (runtime, endpoint, identity and request); a profile whose generator changed since is refused until it is measured again ([scripts/README.md](../scripts/README.md)).
- **Service routes.** The Images Generations route and `canvas=none` Images Edit accept n up to 999,999 (route parser bound). n above the backend's per-call limit is split into consecutive-seed calls, deadline-bounded and all-or-nothing; a deadline that cannot fit the remaining calls returns 504 `generation_deadline_infeasible`. Images Edit with a canvas accepts `n > 1` as the same bounded per-seed loop (504 `edit_deadline_infeasible`).

Details: [N083](note/N083-generation-n-batching-negation-scripts.md).

## Keywords: negation and scripts (R-239, R-050, decision 282g)

- **Negation.** The planner ledger decides negation, not word suffixes. A closed whole-word cue inside a NEGATIVE span with a dependency is accounted. A liftable cue (drop, remove, free, less, ...) inside an affirmative planner ENTITY/ATTRIBUTE span is lifted, so "drop earrings" and "sugar free" are requested; no suffix or stem rule exists, so "sleeveless", "exceptional" and "absentee" are no cues. Core negators, privative and exceptive words and contractions (`NEVER_LIFTED_REASONS`), zero quantities and CJK cues are never lifted; their rare content homographs ("sans serif", "minus sign") over-refuse (residual R-F4). A marked Vietnamese syllable of the English cues `ban` and `non` ("bàn", "bán", "nón") is no cue (R3-GATE-ACCENT): Vietnamese letters only, at most one tone mark, on a vowel. The unmarked spelling, a tone mark on a consonant or a second tone mark ("bañ", "baṇ", "bà́n"), a look-alike letter of another script and any other non-Vietnamese mark still refuse. For the core negators `no`/`not` only a closed list of seven real words is no cue (R3-GATE-NOFAMILY, decision 385): "nô", "nốt", "nơ", "nó", "nở", "nổ", "nợ", matched on the raw token after NFC and case folding (never NFKC) and only when no zero-width or other default-ignorable character sits inside it, so "NÓ" and "Nơ" are the word while a fullwidth, math-alphanumeric or circled `n` before it and `n<ZWSP>ốt` still refuse; "nỗ", "nò", "nõ", "nö" and every other spelling still refuse, and "nó hat", "nơ hat" and "nô hat" are left to the planner ledger. A run of single letters that spells an English cue ("n o", "n-o-t", "w.i.t.h.o.u.t", also inside "a n o hat") is a cue too, never lifted, and a token with an empty skeleton or made only of combining marks between the letters (`n <U+0300> o`) does not break the run; a zero-width character between the letters of "nô" is such a run (over-refusal). Seven Vietnamese compounds that hold a cue word are no cue (R3-GATE-COMPOUNDS, decision 385, closed table `_COMPOUND_ENTRIES`): "không gian", "không khí", "thiếu nữ" (cue word first) and "chân không", "trên không", "chân dung", "chan dung" (cue word last, so only clause-final: the end of the text or `, . ; ! ? ) ] }` right after it; "chân không có giày" and "chan dung cô gái" still refuse). A phrase is the exact NFC, case-folded spelling of each word (never a skeleton, so "chân đừng" refuses), consecutive words separated by ASCII spaces only on the raw text (no comma, hyphen, slash, no-break space or invisible character), read the same in every token view; one occurrence frees only its own cue word ("không không gian" and "không gian không có cây" keep the other "không"). The unmarked "khong gian" is no entry, a missing or malformed table frees nothing, and the roster, query and requirement paths share the one function. U+0345 (combining Greek ypogegrammeni) fused to a Latin letter no longer changes the skeleton of the word ("noͅ hat" refuses); a token without a Latin letter keeps its skeleton.
- **Scripts.** `retrieval.keyword_scripts` selects from a 22-family allowlist (Latin, Han with kana and Hangul, Cyrillic, Greek, Arabic, Hebrew, Indic and Southeast Asian scripts, ...). Other families are `script_unsupported`, and mixed families are `script_mixed`. The `han` family admits the Unicode Han-family ranges of `knowledge_unicode` (CJK Unified Ideographs and their extensions up to U+323AF, Hiragana, Katakana, Hangul syllables and jamo, Bopomofo), wider than the earlier U+4E00-U+9FFF range.
- **Numerals in names.** A number that is part of a proper name ("Landmark 81", "Henry VIII") is lifted only when the knowledge service echoes its `name-key-v1` key for an approved label or alias (`retrieval.name_numerals`); format, protocol, the `refuse` mode and the unreferenced-identity cap are in [retrieval](retrieval.md#numeral-names-and-unreferenced-identity).
- **Residuals.** Only Latin and CJK have lexical cue lists, and the CJK list holds Han ideographs only: kana and Hangul negations (ない, 없는) and the other scripts rely on the ledger alone (residual R-F2). Joiner spellings (ZWNJ/ZWJ) are refused, and so are CJK compounds holding a cue character (R-F1-CJK). Compound phrases (R3-GATE-COMPOUNDS): "thiếu nữ trang" (lacking jewellery) and "không gian bếp" (no kitchen bay) read as the phrase and are admitted; "trống không" (empty), "chân không " with a trailing space, "chan dung cô gái" (a portrait of a girl, the liftable cue stays for the planner ledger) and any unmarked spelling refuse (over-refusals). `skeleton_text`, the retrieval comparison view, still reads U+0345 as the letter iota (the gate's denial path does not).

## Count reseed (F3, decision 295, R-050; off by default)

Task: [R3-COUNT-FIX](../tasks/R3_COUNT_FIX_TASK.md). Optional block `generation_pipeline.count_reseed` (`enabled`, `max_rounds`, `candidates_per_round`, `max_seed_draws` (random start draws of a `new_seed` round), each at least 1 and required, `deadline_share` (0,1], `seed_policy` `next_candidate | new_seed`); absent or disabled keeps today's behaviour. Example: [r3-gen-8gb.example.yaml](../configs/evaluation/r3-gen-8gb.example.yaml).

- Runs after the first acceptance, only when every candidate miss is a typed count surplus or deficit and nothing else fails. Self-hosted generators only (a cloud generator is charged and stops the reseed); jobs with caps or an automatic pass do not reseed.
- Each round reserves a worst-case generation plus verification time inside `deadline_share` of the job and the remaining job time; a round that cannot fit is not started. A job deadline inside a round ends the job normally, never as a pass.
- No resume: `interruption_policy: resume` with reseed is refused at load (extra seeds break the planned-seed check, decision 246).
- Reseed rounds never escalate: one Claude call per generation check is spent or declined by the first acceptance (decision 248.1); reseeded candidates pass on local verdicts only.
- The new candidates are verified and merged by the normal ranking; the stop reason and seeds are recorded in `count_reseed`, never as a cap.
