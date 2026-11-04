# T-VLM-GAPS-1A: remaining VLM stages selectable by provider (decision 555, part 1A)

Kind: feature. R-IDs: R-261, R-236, R-262 (provider choice by configuration: decisions 185, 454).

## User words (verbatim)

- 2026-10-31, after the PM asked whether the other provider gaps should become tasks: "1A 2 B 3B nhưng vó thể call gemini nếu cần thiết nha". Option 1A, as the PM put it: every other VLM stage that cannot yet use every provider becomes a task, built without asking the user again; no paid call in the build.
- Earlier the same day, the root complaint: "Ủa tui nhớ là cho chọn vlm mà ta sao chặn haiku /gemini vậy" (decision 454: the VLM is chosen by admin config among Gemini, Claude and any OpenAI-compatible local server).

## Known gaps (PM inventory 2026-10-31, verify each in Step 0)

1. **Count verification via Gemini.** The count route (decision 316) supports `claude`; there is no Gemini count path.
2. **Prompt enhancement via Gemini.** Enhancement supports the local VLM and Claude; there is no Gemini path.
3. **Auto-reference judges stay local.** The auto-reference judge calls (`auto_reference_*` judging and selection) only run on the local OpenAI-compatible VLM; T-AUDIT-NEUTRAL left them local (its gap 3).
4. **(P3, T-AUDIT-NEUTRAL residual)** the audit failure-capture directory is not checked for overlap with `claude.evidence_directory` or a job's `vlm/` directory.

Step 0 must confirm or correct this list against the code and add any other VLM stage that is still pinned to one provider (stage x provider table: local, claude, gemini).

## Constraints

- Configuration: decisions 315, 457 (S23): provider per stage is a validated profile value; every committed profile gets today's value (unchanged behaviour); a missing key is refused; call limits are profile values (explicit null = unlimited where that convention exists).
- Attestation: decision 537: a verdict attests only when `verification.attesting_providers` lists that provider; count never attests alone (309).
- Gemini clients only through `gemini_client_pin`; budgets through the existing Gemini window/ledger (decisions 454, 456, 475, 526).
- Evidence: reuse the T-AUDIT-NEUTRAL receipt pattern where a stage's reply is evidence (`audit_receipt.py`, `audit_provider_clients.py`).
- No paid calls, no GPU, no network: Claude and Gemini are exercised with labelled test doubles only.
- FLUX-hashed or evidence-manifest-listed source files touched must be named in Step 0 (a FLUX requal follows the merge).

## Step 0 (fill below, then STOP for the PM's go)

Use `tasks/AGENT_TASK_TEMPLATE.md`. Written 2026-11-04 by a read-only pass (no test run, no edit of code). Base `3acd1191`.

### 0.1 Gap list checked against the code (stage x provider)

`L` local OpenAI-compatible, `C` claude, `G` gemini. "esc" = Claude only as a ledgered fallback, not a selectable primary.

| Stage | Profile key | L | C | G | Verdict |
|---|---|---|---|---|---|
| audit (observe, edit, placement, count-selection, re-plan) | `requirement_planner.audit_provider_id` | yes | yes | yes | done (T-AUDIT-NEUTRAL) |
| edit verifier | `verification.provider_id` | yes | yes | yes | done |
| edit planner (merged) | `claude.escalation.roles.merged_vlm_primary` / `gemini_vlm.stages: edit_planner` | yes | yes | yes | done |
| route A concept select | `...concept_selection.provider_id` | yes | yes | yes | done (G never attests) |
| **1 count: candidate route reading** | `count_verification.route` (`vlm\|claude\|sam\|agreement\|none`) | yes | yes | **no** | gap 1 confirmed (`CountRouteKind`, `config.py:7456`) |
| **1 count: method-B SOURCE counter** | `count_verification.relative_count.source_counter` | yes | yes | **no** | same gap, second site (`count_source_counter.py`) |
| **2 prompt enhancement** | `vlm.enhancement` / `generation_pipeline.enhancement`; Claude via `claude.escalation.roles.prompt_enhancement` + `claude_ledger_recheck` | yes | esc, text only, no references | **no** | gap 2 confirmed |
| **3 auto-reference audit + identity judge** | none (`qwen_inline_judge(client_context, stage="audit")`, `requirement_runtime.py:662`) | yes | no | no | gap 3 confirmed; placement of the same stage is already neutral |
| **3 auto-reference negation judge** | `correction.references.negation_judgement.mode` (`word_list\|vlm`) | yes | no | no | gap 3 second call kind (`qwen_negation_judge`, `:664`) |
| 4 audit failure-capture directory | `requirement_planner.audit_failure_capture.directory` | n/a | n/a | n/a | only checked against `schema_failure_capture` (`config.py:5229`) |
| **extra: generation reference verifier** | `...reference_verification.provider_id` | yes | yes | **refused by name** (`config.py:11451`) | not in the PM list |
| **extra: model-memory confirmers** | `...model_memory_pass.confirmers[].provider_id` | yes | yes | **refused** (`config.py:10285`, `:11504`) | not in the PM list |
| **extra: SAM English-concept call** | `count_verification.sam` (`SAM_CONCEPT_EN_V01`) | yes | no | no | pinned local by validator (`config.py:12483`) |
| **extra: count route `vlm`** | `count_verification.route: vlm` | yes | n/a | n/a | by design the local verifier (`config.py:12459`); Claude is its own route, so Gemini is gap 1 |

Not stages: OCR VLM reader, diacritics, entailment, `region_replan`, `count_removal` selection (the last two already ride the neutral audit client; grep found no direct Qwen client in the other modules).

### 0.2 Unknowns and failure modes

1. **Job mode of a Gemini stage.** `GEMINI_VLM_STAGE_MODES` binds a stage to ONE manifest mode (`generate` or `edit`); the job must be pre-registered under that mode. Count, enhancement-recheck and judges run in BOTH generation and edit jobs. A single-mode stage would silently refuse the other mode. Needs a design choice (Q2).
2. **Count qualification for a Gemini route.** A non-`none` route needs `use` + `qualification`; `attest` needs a bound passing report of exactly this route (R-073). The runner, the route identity (`count_qualification.py:1565/1685/1749`) and the paid-batch pre-pricing (`escalation_batch_capacity`, Claude ledger only) have no Gemini form. Without them a Gemini route could never be qualified. No paid call in this task, so qualification is double-tested only and a live report stays a later per-run go.
3. **Judges carry no provider in their evidence.** `AutoReferenceEvidence.audit_response_sha256s`, `identity_response_sha256s` and the negation record bind reply digests only, `StoredReply` has a stage name and a digest, nothing says who answered. A cloud reply stored in that shape is indistinguishable from a Qwen reply, so a cloud judge needs a receipt (provider, model, evidence source, hashed ledger call id, request digest, identity flag) that the evidence validator re-checks. Local evidence must stay byte-identical (the off golden, `test_auto_reference_off_golden.py`).
4. **Judges are called from sync worker threads and from `generation_acceptance`** (identity judge after a passed candidate); a cloud adapter must use the `asyncio.run` pattern of `audit_provider_clients.py` and keep `Gemini admission_refusal` and `call_id` in one task (context variable binding, note R3-gemini-vlm-provider).
5. **Enhancement semantics.** The Claude path is an escalation with triggers (`per_request`, `failure_rate_window`) stored in the Claude ledger; those triggers are not reusable for Gemini. It is text-only (`ClaudeEnhancementClient` refuses images, so a request with references stays local). The enhancer also validates the candidate ledger by a second call. Gemini can send images (`send_images`), but the reference-image labels have no qualified Gemini mapping, so images stay out in this task too.
6. **Gap 4 root.** A job's `vlm/` directory is `request.output_dir/vlm` (`audit_service.py:1410`), `output_dir` is chosen per request under the store artifact root, so only the root can be compared at load; per-request equality needs a check at the write site.
7. **Hash / manifest ripple.** `test_evidence_hash_scopes` makes each manifest equal the full import closure. Any new import in `config.py` or the listed modules moves the manifests of `qwen21_qualification` (lists `config.py`, `prompt_enhancement.py`, `audit_*`, `count_*`, `claude_*`, `auto_reference_*`, `vlm_provider_ids.py`, `gemini_client_pin.py`), `gemini_smoke`, `gemini_reference_smoke`, `flux2_private_http`, `images_edit_served_evidence`, `embedding_live_smoke`.
8. Attack classes carried to the pre-mortem (decision 130): provider spoofing in a stored record (a Claude reply stored as local, or the reverse); stage-name confusion (`reference_audit` reply stored as `reference_identity`); cap bypass by a second code path (a judge call that skips the Gemini ledger); mode confusion (a generate-registered job used for an edit stage); attestation by an unlisted provider (decision 537) and a count that attests alone (309); retired spellings (`claude-api`) and case or Unicode variants of a provider id; null-versus-absent limits; a repair counted as a free call; a cancelled or timed-out call whose row stays uncounted; stale evidence read after a profile change; overlap by symlink, case folding, `./`, trailing slash and `..` for gap 4; credential or prompt text in a failure record.

### 0.3 Questions (ranked, each with my proposal; I proceed on the proposal if the PM says go)

1. **Enhancement shape.** Proposal: a required `provider_id` (`local | gemini`) on the enhancement block that makes the rewrite and the ledger-check calls (text only), backed by a Gemini stage `prompt_enhancement` in `gemini_vlm.stages`; `claude` stays the existing escalation (exclusive with `gemini`: the validator refuses a Claude enhancement role beside a Gemini primary). Alternative: a Gemini escalation clone of the Claude triggers (no profile edit but needs a Gemini failure-rate window; I advise against).
2. **Job mode for the new Gemini stages.** Proposal: a stage may declare a SET of modes and the caller states the mode at admission (the ledger already takes `job_mode` and checks `(mode, original_sha256)` against the pinned manifest), so `count`, `prompt_enhancement` and `reference_judge` admit `generate` and `edit`. The manifest digest and `ArmLimits.granted_roles` bind it, so a stage cannot run in a mode the manifest did not register.
3. **Judge provider key.** Proposal: new required `correction.references.judge_provider_id` (`local | claude | gemini`; every committed profile with a `references` block gets `local`), covering the audit, identity and negation calls together; Claude books role `audit`-style calls under a new Claude role `reference_judge`, Gemini stage `reference_judge`. Alternative (no new key): follow `requirement_planner.audit_provider_id`; I advise against, the user asked for per-stage choice.
4. **Count qualification scope.** Proposal: implement the Gemini route identity and the qualification runner with a Gemini batch pre-pricing (read-only ledger query), tested with doubles; committed profiles stay on today's route, no Gemini report exists, so `use: attest` with Gemini stays unreachable until a later per-run go.
5. **Extra gaps** (reference verifier, model-memory confirmers, SAM concept call). Proposal: NOT in 1A; list them as 1B candidates. Say if the PM wants the reference verifier added here (it reuses `GeminiVisualVerifierTransport`-style code and would be a fifth part).

### 0.4 Evidence and receipt design per stage

| Stage | Record | Binding | Verifier |
|---|---|---|---|
| Count reading (route `gemini`) | `VerificationReport` through the existing `VisualVerifier` + `GeminiVisualVerifierTransport` (stage `count`); verifier identity `gemini`, model, runtime revision | request digest, hashed ledger call id, model identity must equal the profile model byte for byte (`identity_verified`) | F4 / `verifier_attestation`: attests only when `gemini` is in `verification.attesting_providers` (537) and only through a bound qualification report (309); unlisted gives `completed_unverified` |
| Count SOURCE counter (`gemini`) | `CountSourceRecord.counter = "gemini"`, identity digest over (prompt revision, prompt sha, model, runtime revision, stage) | reply digest `counter_response_sha256`; reuse key includes the counter kind and identity digest | `count_source.reusable` (kind is an allowlist, an unknown kind never reuses); the record can only refuse |
| Enhancement (gemini) | existing enhancement lineage gets `enhancer_provider_id`, model, runtime revision (fields exist) plus the call-id digest of each call | the enhancer already re-checks index, budget, ledger and composition on any source | unchanged checks; `origin` stays `vlm`; no attestation role |
| Judges (claude, gemini) | new optional `judge_receipt` on `AutoReferenceEvidence` (absent for local, so local bytes are unchanged): provider, evidence source, model, per call (kind, hashed ledger call id, request digest, reply digest, identity flag) in call order | `audit_response_sha256s` / `identity_response_sha256s` / negation digests must equal the receipt's reply digests per kind, in order | `verify_judge_receipt`: shape of `audit_receipt.verify_audit_receipt` (configured identity, artifacts re-read inside the run's namespace, size bound) |
| Failure capture (gap 4) | no new record | n/a | config validator + write-site refusal |

**Fail-closed allowlist invariant.** A reply counts as stage evidence of provider P only if its record names exactly the configured `(provider, evidence source, model)`, its ledger call id hashes to a row of P's own ledger for the same stage and mode, its request digest re-derives, its text re-hashes to the recorded digest inside the size bound, and the model identity was verified. Anything else (unknown or retired provider id, unknown version, missing, extra, duplicate or re-ordered call, wrong stage or mode, unlisted attester) is refused with a closed code; nothing downgrades to local, nothing falls back to another provider, and an absent receipt means local only.

### 0.5 Plan, commits and finish line (one commit per part, PM commits)

| Part | Content | Finish check |
|---|---|---|
| A count | `CountRouteKind` / `CountCounterKind` + `gemini`; `count_verification.gemini` block (timeout, `max_calls_per_job` as `CallLimit`) present exactly when a counter is gemini; `gemini_vlm.stages` + `count`; `gemini_count_route.py` reader, `GeminiSourceCounter`, route identity, qualification runner and batch pre-pricing; cross validators (window holds a count call, cloud policy, `attesting_providers` lists gemini, `gemini_vlm` enabled with images) | a route-gemini profile loads and reads with doubles; every refusal row refuses; Claude and vlm routes byte-identical; no gemini row without admission |
| B enhancement | `provider_id` key; `GeminiEnhancementClient` (`request_inline_completion` shape, text only); stage `prompt_enhancement`; lineage fields | gemini enhancement accepted/refused with doubles; local lineage unchanged; Claude escalation unchanged |
| C judges | neutral cloud judge adapters (`JudgeCallable` and negation callable) over `audit_provider_clients` internals; `judge_provider_id`; `judge_receipt` + verifier; stages/roles; update `test_auto_reference_reader_inventory.py` | cloud judge evidence round-trips; tampered receipt (provider, stage, order, digest, model) refused; off golden unchanged |
| D capture overlap | validator: `audit_failure_capture.directory` and `schema_failure_capture.directory` vs `claude.evidence_directory`, `vlm_diagnostic.evidence_directory`, the store artifact roots and the ledger directories (equal or nested, `./` and case folded); write-site refusal when the resolved capture directory equals or nests with the request's `output_dir` | each overlap refused at load and at write; the existing planner/audit apart check keeps passing |

Profiles changed (all keys required, today's value, behaviour unchanged): Part B adds `provider_id: local` to the 28 profiles that carry an enhancement block (list from `git grep -l "enhancement:" configs`, incl. `dev.yaml`, `linux-h200.yaml`, the `services/*.example.yaml`, `evaluation/r3-gen-8gb*.yaml`, `overlays/vast-generation.yaml`); Part C adds `judge_provider_id: local` to every profile with `correction.references` (at least the 11 listed by `git grep -l "mode: auto" configs`, plus any `mode: off` references block); Part A adds no key to a profile that does not use the route (`count_verification.gemini` is present exactly when used, like `claude`). New/changed digest pins and refusal tests are listed per part in the final audit; the digest-pin suites (`test_object_fit_config`, `test_call_limit_null`, `test_auto_reference_off_golden`) are re-run, never re-pinned silently: a moved digest is named with its reason. Docs once at acceptance: `configs/README.md`, `docs/note/R3-gemini-vlm-provider.md`, a new note `docs/note/R3-vlm-gaps-1a.md` (+ index), `implementation-notes.md` row (PM owns STATUS).

Tests: Hypothesis properties for the receipt/binding grammar (provider id, stage vocabulary, call order), the overlap predicate (`./`, case, trailing slash, nested) and the closed refusal-code set; mutants 3-10 on changed lines of the receipt verifier, the overlap predicate, the mode-set admission and the attester check.

### 0.6 Files touched, FLUX-hashed or manifest-listed

Hashed or manifest-listed (their implementation digests move; FLUX requal re-binds): `config.py`, `vlm_provider_ids.py`, `prompt_enhancement.py`, `claude_escalation.py`, `claude_settings.py`, `count_source_counter.py`, `count_qualification.py`, `count_route_reading.py`, `claude_count_route.py` (only if shared helpers move), `auto_reference_audit.py`, `auto_reference_negation_judge.py`, `auto_reference_stage.py`, `auto_reference_evidence.py`, `auto_reference_artifacts.py`, `requirement_runtime.py`, `audit_provider_clients.py`, `gemini_vlm_settings.py`, `gemini_vlm_provider.py`, `gemini_vlm_ledger.py`, `gemini_vlm_manifest.py`. Every new module imported from these (`gemini_count_route.py`, `judge_provider_clients.py`, `judge_receipt.py`, `gemini_enhancement_client.py`) enters the closure and must be added to the manifests of `qwen21_qualification`, `gemini_smoke`, `gemini_reference_smoke`, `flux2_private_http`, `images_edit_served_evidence` and `embedding_live_smoke` as `test_evidence_hash_scopes` demands. Not touched: `.secrets/`, `*.local.yaml`, `STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`, the byte-frozen run overlays (412/429/439/451).

### 0.7 Research evidence

| Question | Source | Raw / summary | Finding | Class |
|---|---|---|---|---|
| How does Claude do the count route today? | `src/image_correction/claude_count_route.py` (base `3acd1191`) | raw | `ClaudeCountReader` = `ClaudeEscalationController` + `ClaudeVisualVerifierTransport`, ledger reservation before dispatch, role `count`, trigger `primary_count_route`, budget refusal vs setup refusal split by `route_refusal` | source-verified |
| How is a SOURCE count made? | `count_source_counter.py` | raw | `VlmSourceCounter` / `ClaudeSourceCounter`, closed `CountSourceStatus`, reuse by identity digest, a refusal stops later targets | source-verified |
| How does enhancement call Claude? | `prompt_enhancement.py:1331`, `claude_escalation.py:262` | raw | text-only `ClaudeEnhancementClient.request_inline_completion`, triggers `per_request` / `failure_rate_window` in the Claude ledger, recheck under decision 547 | source-verified |
| How does Gemini send structured output and images under the pin? | `docs/note/R3-gemini-vlm-provider.md`; `gemini_vlm_provider.py:409-509`, `:896` | raw | `ProviderRequest` (system, user, schema, images fitted by `image_transfer`, only with `send_images`), key read per call, client from `gemini_client_pin`, reserve then dispatch then network, `identity_verified` = `model_version` equals profile model, 20,000,000-byte inline cap | source-verified (no live call) |
| What do the T-AUDIT-NEUTRAL clients give me? | `audit_provider_clients.py`, `audit_receipt.py` | raw | `_CloudAuditClient` shared flow, `GeminiAuditClient` / `ClaudeAuditClient`, `AuditExecutionReceiptV2`, `verify_audit_receipt`; one counted call, no repair, `asyncio.run` per call | source-verified |
| Which auto-reference judge calls exist and what do consumers verify? | `auto_reference_audit.py:131-312`, `auto_reference_negation_judge.py`, `auto_reference_stage.py:275-520`, `auto_reference_evidence.py:385-470, 644-667`, `auto_reference_artifacts.py:56-62` | raw | three call kinds: `reference_audit`, `reference_identity` (via `JudgeCallable`), `negation_judgement`; evidence binds reply digests and counts only, no provider; placement already neutral (`_cloud_placement_receipt`) | source-verified |
| Which validators pin a provider today? | `config.py:11431-11540, 12097-12160, 12431-12524` | raw | reference verifier and confirmer refuse gemini by name; count vlm/sam counters pinned to local | source-verified |
| Gap 4 sites | `config.py:5089-5240`, `claude_settings.py:883`, `audit_service.py:1406-1412` | raw | only planner vs audit capture compared; `claude.evidence_directory` is a `runs/` child; job `vlm/` = `output_dir/vlm` | source-verified |
| Evidence manifests | `tests/unit/test_evidence_hash_scopes.py` docstring; `qwen21_qualification.py:296-639` | partial | manifest = full import closure of each root | source-verified (list read partly) |
| Does Gemini accept reference images with free labels? | none read | n/a | not established; images stay out of enhancement | assumption (stated) |

Not run in this pass: any test, ruff, mypy, mutant (FLUX requal in progress, read-only).

## PM answers (2026-11-04) and batch 1B

GO on parts A-D. Q1-Q4: my proposals accepted unchanged. Q5: the extras are NOT in 1A; they are **batch 1B** (decision 555, 1A follow-up): (1) generation reference verifier on Gemini (`config.py` refusal in `validate_reference_verification_provider`), (2) model-memory confirmers on Gemini (`ModelMemoryConfirmerSettings`, `validate_model_memory_confirmers`), (3) SAM English-concept call on Claude/Gemini (`validate_count_verification` pins it to the local verification VLM). Run NO test, Ruff or mypy until the PM notifies "requal done"; code edits only.

## Steps

Progress note (written at ~228K context; nothing edited in `src/` yet, no tests run):

- Read for part A: `gemini_visual_transport.py` (admission needs `original_prompt_sha256` and a fixed stage mode; pattern to copy), `count_route_reading.py` (`ClaudeCountRouteReader.read` has NO original-prompt digest: a Gemini reader needs it, so `CountRouteReader.read` gets an optional `original_prompt_sha256` argument), `correction_production.py:662-735` (`_count_route_reader` / `_member_reader`, `kind == "claude"` branch to mirror; `_source_counter`), `candidate_coordinator.py:2177-2344` (`_route_readings_attest`: `counter == "claude"` branch calls `_claude_observations`, which checks `qualification.reader_admits("claude", ...)`; gemini needs the same branch + `reader_admits("gemini", ...)`), `count_source_counter.py` (`source_counter_identity`, `source_counter_from_settings`), `config.py:7456-7651` (`CountRouteKind`, `CountCounterKind`, `COUNT_COUNTER_KINDS`, `CountVerificationSettings.validate_route`, `ClaudeCountRouteSettings`) and `config.py:12431-12524` (`validate_count_verification`).
- Part A edit order: (1) `gemini_vlm_settings.py` stage set + mode sets, (2) `gemini_vlm_provider.py` mode at admission, (3) `config.py` kinds + `GeminiCountRouteSettings` + validators, (4) `gemini_count_route.py` (reader, identity), (5) `count_route_reading.py` / `count_source_counter.py` / `count_qualification.py` / `correction_production.py` / `candidate_coordinator.py` branches, (6) tests.

### Part A progress (second note, ~220K context; still no test/ruff/mypy run)

Done in `src/` (all untested):
- `gemini_vlm_settings.py`: stages `count`, `prompt_enhancement`, `reference_judge`; `GEMINI_VLM_STAGE_MODE_SETS` (count `{edit}`, enhancement `{generate}`, judge `{generate, edit}`); `GEMINI_VLM_STAGE_MODES` keeps single-mode stages only.
- `gemini_vlm_provider.py`: `_JOB_BINDING` = `(mode, digest)`; `admission_refusal(..., mode=None)` (L1/L2/L3); `reservations()` counts this stage's rows only (L5, `ledger.job_calls(job_id, stage=...)`).
- `gemini_vlm_ledger.py`: `job_calls(job_id, *, stage=None)`.
- `config.py`: `CountRouteKind`/`CountCounterKind`/`COUNT_COUNTER_KINDS`/`COUNT_ATTEST_READER_ROUTES` gain `gemini`; `AgreementMemberKind` (vlm/claude/sam only: gemini is NOT an agreement member in 1A); `GeminiCountRouteSettings` (`timeout_seconds`, `max_calls_per_job: CallLimit`; model/key/window = `gemini_vlm`); `CountVerificationSettings.gemini` presence loop; `RuntimeSettings._validate_gemini_count` (stage `count` listed exactly when a counter is gemini; images, cloud, correction profile, `gemini` in `attesting_providers`, limits hold one call); `_validate_gemini_edit_stages` treats `count` as an edit stage.
- `count_source.py`: `GEMINI_CROSS_CHECK`, `SOURCE_COUNTER_KINDS`, `SourceCounterKind` has `gemini`, record `counter` uses it.
- `count_route_reading.py`: `CountRouteReader.read` and all four readers take `original_prompt_sha256: str | None = None`; `candidate_coordinator._read_count_route` passes `provenance.prompt_sha256` (the verified report's prompt digest = the job's original prompt digest, see `correction_gate.py:1355`).

Still to do for A (in this order): (a) `gemini_vlm_ledger.GeminiVlmCallLedger.batch_capacity` (read-only, advisory) ; (b) new `gemini_count_route.py` (`GeminiCountReader` with `verify_for_job(request, job_id, original_prompt_sha256, deadline)`, `verify_live` for the qualification runner, `usd_calls`, `batch_capacity`; settings from `gemini_vlm`; transport = `GeminiVisualVerifierTransport` built on a provider for stage `count`, prefix `gemini-count`, `role_cap` = `count_verification.gemini.max_calls_per_job`, so the transport gets a `role_cap` ctor arg; lazy import of the SDK module from config/count_source_counter, A15); (c) `count_route_reading.GeminiCountRouteReader` + `COUNT_ROUTE_GEMINI_BUDGET_REFUSED`; (d) `count_qualification.py`: `REPORT_ROUTE_KINDS`, `VERIFIER_CALL_ROUTES`, `route_identity`, `gemini_route_identity`, `reader_identity`, `run_qualification` `allow_cloud` for gemini, `QualifiedCountRoute` docs; (e) `candidate_coordinator.py` `_route_readings_attest` (counter `gemini`, mirror `_claude_observations`, `reader_admits("gemini", ...)`, constructor check route list at line ~427); (f) `correction_production._count_route_reader/_member_reader/_source_counter`; (g) `count_source_counter.py`: `GeminiSourceCounter` + `source_counter_identity` + `source_counter_from_settings` + `original_prompt_sha256` through `SourceCounter.count`/`run_counter_sources`, with `correction_review_operator._relative_count_sources` passing `bundle.original_prompt_sha256`; `CROSS_CHECK_COUNTERS` already has gemini; (h) `scripts/count_verifier_qualification.py` gemini branch (`_ROUTE_GROUPS["gemini"] = ()`, default concurrency 1, preflight = reader.batch_capacity); (i) `method_comparison.py` / `docs/verification.md` mention; (j) tests per `tasks/R3_VLM_GAPS_1A_PREMORTEM.md` (A1-A16, L1-L8) in `tests/unit/test_vlm_gaps_1a_*.py`; (k) configs: no committed profile uses gemini count, so the sweep is unchanged.

Pre-mortem (landed 2026-11-04): `tasks/R3_VLM_GAPS_1A_PREMORTEM.md`; the test names and Hypothesis H1-H7 there are the attempt-1 test plan (`tests/unit/test_vlm_gaps_1a_{ledger_modes,count,enhancement,judges,capture_overlap,properties}.py`). Decisions taken from it: L5 fixed in code (stage-scoped `job_calls`); each new stage gets its own call prefix (`gemini-count`, `gemini-count-source`, `gemini-prompt-enhancement`, `gemini-reference-judge`); stage `role_cap` comes from the stage's own profile block (never `None`); Gemini is not an agreement member (A3/A16).

### Part A progress (third note: production code for A is written, still no test/ruff/mypy run)

Done since the second note (all untested):
- (a) ledger `batch_capacity`/`GeminiBatchCapacity`; provider `usd_call`, `batch_capacity`, pure `job_registered`; transport `role_cap`, `visual_provider_request`, `reservation_refused`.
- (b) `gemini_count_route.py`: `GeminiCountReader` (`verify_for_job`, `verify_live`, `calls_spent`, `unregistered`, `batch_capacity`), `GeminiCountBudgetRefusedError`/`GeminiCountSetupRefusedError`, `gemini_count_refusal` (only the `gemini_request_refused` code counts), `gemini_source_refusal`, `gemini_count_provider`, `gemini_count_reader_from_settings`. Imported lazily by every caller (A15).
- (c) `count_route_reading.GeminiCountRouteReader` + `COUNT_ROUTE_GEMINI_BUDGET_REFUSED` (a missing original digest, an unreadable ledger or a short per-job allowance refuse before any call).
- (d) `count_qualification.py`: `REPORT_ROUTE_KINDS`, `VERIFIER_CALL_ROUTES`, new `CLOUD_CALL_ROUTES`, `gemini_route_identity` (model, `GEMINI_VLM_RUNTIME_REVISION`, protocol, stage label, client fields, prompt fingerprints), `route_identity`, `reader_identity`, `allow_cloud` in `run_qualification`.
- (e) `candidate_coordinator`: route list accepts `gemini`; `_claude_observations` became `_cloud_call_observations(counter, ...)` and checks `reader_admits(counter, ...)` (so a Claude reading never serves a Gemini route and the reverse).
- (f) `correction_production._member_reader` gemini branch. (g) `GeminiSourceCounter` (one task for admission and send, no repair, refusal stops later targets, `original_prompt_sha256` required), identity/factory branches, `original_prompt_sha256` through `SourceCounter.count`, `run_counter_sources` and `correction_review_operator._relative_count_sources`. (h) `scripts/count_verifier_qualification.py` gemini branch (manifest and capacity preflight, default concurrency 1).
- `config.py`: `_validate_gemini_count` also needs `send_images` and room for two images (`COUNT_CALL_MIN_IMAGES`).
- Left alone on purpose: the `method_comparison.py` METHOD_SETTINGS text (may be digest-pinned; a docs-only edit at acceptance after the pin check).

### Part A progress (fourth note: part A tests are written, unrun)

- `tests/unit/test_vlm_gaps_1a_ledger_modes.py` (layer L) and `tests/unit/test_vlm_gaps_1a_count.py` (layer A: spellings, block refusals, cross validators, `GeminiSourceCounter` over a real ledger and an SDK double, refusal classifier property, route reader over a reader double, lazy SDK import) are written; nothing has been run.
- Also changed: `generation_acceptance.GenerationCountGate` accepts route `gemini` (otherwise a gemini route in a profile with a generation pipeline failed late with `count_gate_invalid`); no Gemini report exists, so the generation COUNT row stays unattested. `test_count_routes.py` rows that used `route: gemini` as the unknown route now use `openai`.
- Not covered yet (needs a run to learn the real behaviour): a cancelled SDK call inside `GeminiSourceCounter` (`asyncio.run` re-raises `CancelledError`, which the `except Exception` does not catch), the bound-report 309 case and the identity digest pins (claude/vlm digests unchanged is left to the existing digest-pin suites).

Next: run L and A tests as soon as "requal done" arrives; meanwhile parts B, C, D code.

### Part B progress (fifth note, ~221K context; still nothing run)

Design (mirrors the audit pattern in `audit_provider_clients.py` + `config.validate_audit_provider`):
- The key is `vlm.enhancement.provider_id` (`PromptEnhancementSettings` in `vlm_selection.py`; 28 committed profiles carry it, all `local`). Validator `profile_provider_id` (exact spelling, retired aliases named) then `local|gemini` only (`claude` refused by name).
- DONE: field + validator in `vlm_selection.py`; `provider_id: local` added to all 28 profiles under `configs/` (dev.yaml has the comment); `tests/unit/test_prompt_enhancement_modes.py::enhancement_settings` carries it; `test_call_limit_null.py` excludes `vlm.enhancement.provider_id` from the stack pins (`_CAPTURE_LEAF`) and pins it per stack. STILL TO DO for pins (run-time proof needed): `test_auto_reference_off_golden.py`, `test_object_fit_config.py`, `test_vlm_provider_neutral.py` (same exclusion), `tests/support/le_cap_inventory.json` (no change expected: no int bound added).
- TODO code: (1) `config.py` `validate_enhancement_provider` (stage `prompt_enhancement` listed in `gemini_vlm.stages` exactly when `provider_id` is gemini; allow_cloud; enabled window; `mode` of `generation_pipeline.enhancement` not off; refused beside `claude.escalation.roles.prompt_enhancement` and `claude_ledger_recheck` (B2); stage limit holds the two enhancer calls; text only so `send_images` not required); (2) `GeminiEnhancementClient` (request_inline_completion, images refused, admission + complete in one task bound to the ORIGINAL prompt digest and mode `generate`, `identity_verified` required, prefix `gemini-prompt-enhancement`); (3) `PromptEnhancer`: `provider_id` gemini path = `_calls` with that client, NO local lease, NO Claude, failure = plain prompt with the refusal code in lineage (B3), lineage provider/model/runtime revision = Gemini's (B7), references keep the plain prompt (B8); (4) `from_resolved` composition; (5) tests B1-B12 in `tests/unit/test_vlm_gaps_1a_enhancement.py`.

### Part B progress (sixth note: code written, B tests written, B tests not yet run)

- Pins DONE and green (805 passed: golden, object_fit, vlm_provider_neutral, call_limit_null). New digests (dev 9ce1b288..., linux-h200 153a7e4e...); the old values are `ENHANCEMENT_PROVIDER_PREVIOUS` in the golden test, whose alone-moved test deletes `vlm.enhancement.provider_id` and reproduces them; the older "previous" tests delete it too; `test_vlm_provider_neutral` deletes it before the older comparisons.
- Code DONE: `config.validate_enhancement_provider` (after `validate_audit_provider`); `prompt_enhancement.py`: `GeminiEnhancerRoute`, `GeminiEnhancementClient` (admission per call, mode from `GEMINI_VLM_STAGE_MODES`, ORIGINAL digest, `identity_verified` required, images refused, records hashed call ids), `GeminiEnhancementRefusedError`, `PromptEnhancer(gemini=...)` constructor consistency check, `_gemini_attempt` (closed `gemini_*` reasons, lineage names Gemini, `gemini_call_ids`), `from_resolved(gemini_client_factory=, gemini_secret_loader=)`, `ExtractionMethod(provider_id)` for the candidate ledger (claude unchanged). A Gemini profile also requires `generation_pipeline.enhancement.max_reference_images == 0` (text only); a hand-built enhancer with references returns `gemini_references_unsupported`.
- Tests: `tests/unit/test_vlm_gaps_1a_enhancement.py` (B1-B12 names from the pre-mortem). NEXT: run it, fix, then Part C.

### Parts A and B: tests green (seventh note)

- `test_vlm_gaps_1a_enhancement.py` 71 passed (the NFD row now uses a TAGS-format trusted ledger). Together with the neighbour suites (prompt_enhancement_modes, generation_enhancement, claude_ledger_recheck, gemini_vlm_settings, evidence_hash_scopes, the four pin suites, call_limit_null, the A files): 1.5K tests passed, no failure. Ruff, mypy, mutants, Hypothesis H1-H7, audit and docs are still pending (run once at the end).
- Next: Part C.

### Part C progress (eighth note, ~222K context)

Done (untested beyond the pin/config suites, which pass: 280 tests):
- `config.CorrectionReferenceSettings.judge_provider_id: StrictStr` (required in every block, `off` too; validator `profile_provider_id`; `off` accepts `local` only). It is ALWAYS dumped (an exclude-on-local would make a dump unloadable); committed `references` blocks are `off` and omitted from dumps, so no digest moved. `judge_provider_id: local` added to the 12 committed profiles with a `references` block; the 3 test builders carry it.
- `config.RuntimeSettings.validate_judge_provider`: Gemini stage `reference_judge` listed exactly when the key is `gemini`; `claude` is refused ("not available yet", see below); gemini needs references mode auto, enabled `gemini_vlm` with images, `policy.allow_cloud`, limits holding audit + identity (+ negation `vlm`) calls, and no `generation_pipeline.retrieval` (generation bundles are frozen for a local destination only).

Findings that shape the rest (verified by reading, not yet by a run):
1. The judge callables are narrow protocols: `JudgeCallable` (audit + identity; `auto_reference_audit.py`) and `NegationJudgeCallable` (`auto_reference_negation_judge.py`, text only). The correction identity judge after a passed candidate is NOT `qwen_inline_judge`; it is the route's `visual.complete_inline` (verification provider), which refuses guarded auto-reference bytes for Claude (`claude_visual_transport.py:250`). Generation uses `qwen_inline_judge(audit_context)` (`generation_pipeline_runtime.py:1661`), the correction stage uses `requirement_runtime.py:662`.
2. Reference bytes in judge calls are guarded `AutomaticReferenceImage` objects (`.data` refuses). They reach a transport only through `release_to_transport[_async]` (`auto_reference_access.py`), whose call sites are pinned in `test_auto_reference_reader_inventory.py` (`GATE_EXPECTED`). The only cloud precedent is `gemini_editor._admitted_edit` (`ReferenceWireValue(image, "base64")` in `_image_block`). A cloud judge therefore needs a NEW gate-consumer row, plus bundle rights for a third party: a bundle of destination `cloud` (knowledge `AutoDestination`, rights `SEND_TO_CLOUD` / `CLOUD_VLM`); today `auto_reference_client.retrieve` refuses non-local, the stage and `generation_retrieval` request `local`, and `AutoReferenceEvidence.destination` is `Literal["local"]`.
3. Claude would need a new role `reference_judge`. An evaluation role (`claude.roles`/`ledger.role_limits`) changes `ClaudeCallLedger._budget_hash` (it dumps the whole ledger settings) and so refuses every existing on-disk ledger; an escalation role (like `count`) needs a trigger label, `role_inference` row (decision 540) and a profile key in every Claude block. Not started.

Plan for the rest of C, in this order (each step tested before the next): (a) receipt model + verifier `judge-execution-v1` (`auto_reference_judge_receipt.py`), (b) Gemini negation judge adapter (text only, no rights issue), (c) evidence: `destination` `local|cloud` and optional `judge_receipt` (omitted for local so local bytes are unchanged; present exactly when the destination is cloud), (d) knowledge client + stage retrieval destination follows the judge, (e) Gemini audit/identity adapter over `release_to_transport` with the new inventory row, (f) composition (`requirement_runtime`) and pre-mortem tests C1-C20, (g) Claude role last, only if (a)-(f) are green; otherwise `claude` stays refused and the PM is told why.

### Part C progress (ninth note, ~225K context) - scope narrowed, receipt + evidence tested

PM decisions pending user review (conservative, reversible, logged here):
1. **Identity judge is out of C's judge.** The acceptance-time identity judgement is the route's `visual.complete_inline` (its own provider selection and receipts; the Gemini verifier refuses it: "identity judgments stay local"). `correction.references.judge_provider_id` therefore governs the PLANNING judges only (negation + reference audit). The receipt has no identity scope; `AutoReferenceRecord` is unchanged. Reason: re-routing the verifier is a different stage (Batch 1B), and a second judge provider inside one record would need its own binding.
2. **`claude` stays refused at load** ("not available yet"): a new Claude role is either an evaluation role (changes `_budget_hash`, refuses every on-disk ledger) or an escalation role (trigger label + decision-540 `role_inference` row + a key in every Claude block). Not done in 1A.
3. **A cloud judge is refused beside `generation_pipeline.retrieval.mode != off`** (generation bundles are frozen for a local destination only), and the generation runtime passes `judge=None` for a cloud `judge_provider_id` (no silent local judge).
4. Cloud judge => the stage requests a bundle of destination `cloud` (rights `SEND_TO_CLOUD`/`CLOUD_VLM`); a cloud bundle also needs `cloud_editor_reference` for editor use, so it can only shrink, never widen, what reaches the editor.

Done and tested (59 passed, `test_vlm_gaps_1a_judge_receipt.py` + `test_vlm_gaps_1a_judge_evidence.py`; neighbours `test_auto_reference_*`, `test_auto_references` green):
- `auto_reference_judge_receipt.py` (leaf): `judge-execution-v1` model (calls: `reference_audit` | `negation_judgement`, planning grammar: optional leading negation then audits), `verify_judge_receipt` (exact type, configured provider/source/model, request/ledger/prompt binding, per-kind reply digests in order, optional ledger-row hashes), `configured_judge_identity`, `parse_judge_receipt`.
- `auto_reference_evidence.py`: `AutoReferenceEvidence.destination: local|cloud`, `judge_receipt` (omitted when None; required exactly for `cloud`), `_validate_judge_receipt` (digest lists equal, negation calls <= judgement calls, audit calls >= recorded, verdicts need an answered call, negation model = receipt model).
- `gemini_vlm_ledger.job_call_ids(job, stage=)` and `GeminiVlmProvider.booked_call_ids(job)` (read-only).

Written, NOT yet run: `reference_judge_providers.py` (`JudgeSession` + `JUDGE_SESSION` contextvar, `GeminiReferenceJudge.audit_judge/negation_judge/finish`, `gemini_reference_judge_from_settings`; guarded bytes only inside `release_to_transport`; closed codes; no repair; `asyncio.run` per call).

NEXT: (1) tests for the adapters with a labelled Gemini double (admission, cloud-not-allowed no call, in-loop refusal, budget refusal leaves no entry, rejected/unverified reply, receipt/ledger-row binding, guarded image path), (2) stage: `judge_identity`/session around `run`, `destination="cloud"` + receipt via `verify_judge_receipt`, knowledge request destination, client accepts `cloud`, `_use_frozen` destination, `auto_references.py:133` already compares to evidence destination, (3) composition in `requirement_runtime.auto_reference_stage_from_settings` (mode `edit`) and `generation_pipeline_runtime` (`judge=None` for cloud), (4) new gate-consumer row in `test_auto_reference_reader_inventory.py`, (5) config validator `needed` now only has to hold audit + negation calls (identity is the verifier's), (6) Part D.

### Part C code + tests green, Part D code written (tenth note, ~225K context)

Part C (all green: judge receipt/evidence/adapter/stage/config tests, reader inventory, auto_reference config/stage/references suites):
- `auto_reference_stage.py`: `judge` optional, new `cloud_judge: GeminiReferenceJudge | None`; exactly one judge, and the one `references.judge_provider_id` names (else `ValueError`); `run` wraps `_run` with a `JudgeSession` (request id, ledger sha, original-prompt sha, `policy.allow_cloud`), `cloud.finish(session)`, `verify_judge_receipt`, then rebuilds the evidence with `destination="cloud"` + `judge_receipt`; the knowledge request/frozen-bundle checks use the stage destination. `auto_reference_client.py` accepts `cloud` (response is still compared with the request).
- `requirement_runtime.auto_reference_stage_from_settings`: composes `gemini_reference_judge_from_settings(mode="edit")` for `gemini` (new kwargs `gemini_vlm_client_factory`, `secret_loader`); `generation_pipeline_runtime` is unchanged (a cloud judge is refused beside generation retrieval at load, so the generation judge is never a cloud one).
- `config.py`: `needed` limit is now 1 audit (+1 negation in mode vlm) because the identity call is not a planning judge; note: the Gemini edit profile requires `merged_vlm` on, which refuses negation mode vlm, so the negation call is unreachable there today.
- Reader inventory: two new pinned gate rows + `reference_judge_providers.py` in `GATE_CONSUMER_MODULES` (new rows, nothing loosened).
- Test doubles: `auto_reference_doubles.build_bundle/request_sha256` take `destination` (default `local`, bytes unchanged).
- New tests: `test_vlm_gaps_1a_judge_config.py` (29), `test_vlm_gaps_1a_judge_stage.py` (4), adapter (23), receipt (50), evidence (9).
- Residual (logged): the Claude judge role is refused at load; negation vlm is refused beside the Gemini merged edit planner and reachable only in a judge-only window (since tested: `test_the_stage_limit_also_holds_the_negation_call_in_mode_vlm`).

Part D (code written, tests NEXT): new leaf `capture_directory_guard.py` (`directory_parts` NFC + casefold + trailing dot/space strip, `parts_overlap`, `CaptureNeighbours.lexical_overlap/resolved_overlap`, `write_site_refusal`); `config.py` `RuntimeSettings.validate_failure_capture_directories_are_apart` + public `capture_neighbours()` (claude evidence/disagreement dirs, claude/gemini_vlm/planner/diagnostic/generator ledgers, correction + generation store artifact roots and databases, vision reasoning evidence), `_directory_parts` now delegates; `AuditReplyCapture` / `PlannerFailureCapture` take `neighbours` and `save(..., output_directory=)` and refuse (label `failed`, nothing written, checked before mkdir and again after the post-mkdir resolve); `audit_service._save_capture` passes `request.output_dir`; the planner/claude/merged save sites cannot (planning requests carry no run directory; logged residual: planner captures are guarded by the neighbour set only). Factories and the 4 runtime call sites pass `resolved.settings.capture_neighbours()`.
NEXT: Part D tests D1-D11 + H4 in `tests/unit/test_vlm_gaps_1a_capture_overlap.py`; run capture/audit/claude_runtime/requirement_runtime suites; then Hypothesis H1-H7 (H1-H3, H5-H7 for A/B/C), Ruff + mypy once, 3-10 mutants, config audit, docs once, delete `.tmp/vlm-gaps-1a/`, tell the PM parts are ready.

## Configuration impact and audit (attempt 1; Ruff and mypy `src` clean, targeted suites green)

### Configuration impact

Five new or widened validated profile values and no new source default. Schema classes are in `config.py` (stage lists in `gemini_vlm_settings.py`). Every committed profile (`configs/dev.yaml`, `configs/linux-h200.yaml`, all `configs/**/*.example.yaml`) names today's value: counter and route unchanged, `vlm.enhancement.provider_id: local`, `correction.references.judge_provider_id: local`. A missing key is refused (no silent `local`). No device, dtype, VRAM, worker, geometry, step, seed, model path or endpoint is touched; the Gemini model and endpoint stay in `gemini_vlm`.

### Configuration audit

| Operational value or behaviour | Validated path | Validation | Profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Count route `gemini` | `count_verification.route` | exact spelling; needs `gemini_vlm` enabled, stage, window, per-job cap | edit profile; others keep `vlm` | `test_a_gemini_route_and_a_gemini_source_counter_load_from_the_profile` / `test_the_cross_validators_refuse_each_inconsistent_profile`, `test_only_the_exact_gemini_spelling_names_the_route` | configurable |
| Method-B source counter `gemini` | counter kind of `count_verification` method B | exact spelling; not an agreement member; `attest` use unreachable | edit profile | `test_a_non_default_count_value_is_taken_from_the_profile` / `test_only_the_exact_gemini_spelling_names_the_source_counter`, `test_gemini_is_not_an_agreement_member_in_this_slice` | configurable |
| Count cap per job (explicit null = unlimited) | `count_verification.gemini.max_calls_per_job` | strict int or null; window must hold it | edit profile | `test_an_explicit_null_count_cap_is_parsed_as_no_cap_by_the_block_itself`, `test_an_unlimited_cap_admits_any_number_of_rows` / `test_the_source_counter_refuses_an_invalid_cap`, `test_the_gemini_block_refuses_every_inconsistent_choice` | configurable |
| Count call timeout | `count_verification.gemini.timeout_seconds` | positive int | edit profile | `test_a_passed_deadline_makes_no_call` / `test_the_source_counter_refuses_an_invalid_timeout` | configurable |
| Enhancement provider | `vlm.enhancement.provider_id` (`local`/`gemini`) | exact spelling; retired spellings named; Claude primary refused; key required | every tracked profile (`local`) | `test_a_gemini_enhancer_loads_from_the_profile` / `test_enhancement_provider_id_refusals`, `test_a_missing_provider_id_is_refused`, `test_every_committed_enhancement_block_names_its_provider` | configurable |
| Gemini stage `prompt_enhancement`: stage limit, window | `gemini_vlm.stages`, `stage_limits`, `window` | listed exactly when provider is gemini; limit >= 1 | edit profile | `test_enhancement_stage_cap_and_zero`, `test_a_failed_call_is_still_counted_and_the_stage_cap_is_held` / `test_the_window_must_hold_one_enhancement`, `test_the_stage_is_listed_exactly_when_the_provider_is_gemini` | configurable |
| Reference judge provider | `correction.references.judge_provider_id` (`local`/`gemini`; `claude` refused: not available yet) | exact spelling; required key; `off` accepts only `local` | every tracked profile (`local`) | `test_a_gemini_judge_loads_from_the_profile` / `test_judge_provider_id_refusals`, `test_a_missing_judge_provider_id_is_refused`, `test_every_references_block_names_its_judge_provider`, `test_the_off_mode_block_accepts_only_the_local_judge` | configurable |
| Gemini stage `reference_judge`: stage limit, per-job cap, window, image transport | `gemini_vlm.stages`, `stage_limits`, `window`, `image_transfer` | stage listed exactly when gemini; limit holds 1 audit (+1 negation in mode vlm) | edit profile | `test_the_stage_limit_holds_one_audit_call` (stage test rig sets `max_images_per_call`/`min_edge_px`) / `test_the_per_job_cap_and_the_window_must_hold_one_audit_call`, `test_the_gemini_judge_needs_image_transport`, `test_the_gemini_judge_refuses_each_inconsistent_choice` | configurable |
| Judge receipt of a cloud judge | derived from the rows above, no value of its own | `verify_judge_receipt` binds ledger digest, reply digests, call kinds | n/a | `test_vlm_gaps_1a_judge_receipt.py` incl. Hypothesis laws (valid and refused receipts) | protocol-bound |
| Failure-capture directories (audit, planner) | `requirement_planner.audit_failure_capture.directory` and the planner capture directory | component-wise overlap against the owned directories/files (`capture_neighbours()`) and the request `output_dir`; refused at load and at write | edit profile | `test_an_apart_capture_directory_loads_and_enabling_it_changes_nothing_else` / `test_capture_vs_each_other_directory`, `test_a_disabled_capture_is_still_checked`, `test_capture_write_refused_inside_or_around_output_dir` | configurable (the overlap rule is safety-bound) |

### Retained literals in the changed path

| Literal | Where | Class | Reason |
|---|---|---|---|
| `local`, `claude`, `gemini` spellings; `CountRouteKind`/`CountCounterKind` members | `config.py`, `vlm_selection.py`, `count_*` | protocol-bound | closed provider vocabulary of the profile schema; the chosen value is a profile value |
| Stage names `reference_judge`, `prompt_enhancement`, `count`; `GEMINI_VLM_STAGE_MODE_SETS` | `gemini_vlm_settings.py` | protocol-bound | ledger and manifest schema names; the mode table is a capability, not a deployment choice |
| `COUNT_CALL_MIN_IMAGES = 2` | `count_*` | protocol-bound | a count call needs the source and one comparison image |
| Call-id prefixes (enhancement, judge, count) | ledger rows | protocol-bound | distinct, grammar-checked labels (`test_call_prefixes_are_distinct_and_in_grammar`, `test_the_call_prefix_is_a_protocol_label`) |
| Closed refusal codes (`count_route_gemini_budget_refused`, `judge_setup_refused`, `response_validation_failed`, `judge_model_mismatch`) | `gemini_count_route.py`, `reference_judge_providers.py` | protocol-bound | evidence vocabulary read by verifiers |
| `JUDGE_RECEIPT_MAX_CALLS = 160`, `judge-execution-v1` | `auto_reference_judge_receipt.py` | protocol-bound | parser bound and version tag of a receipt; a larger receipt is refused, not truncated |
| `destination` in {`local`, `cloud`}; verdicts {`matches`, `mismatch`, `absent`} | `auto_reference_evidence.py` | protocol-bound | evidence schema fields; `cloud` iff a judge receipt exists |
| Overlap normalisation (NFC, fold, trailing dot/space, backslash) | `capture_directory_guard.py` | safety-bound | file-system aliasing invariants; over-matching is the safe side |
| 4 px fixtures, `max_images_per_call: 3` | stage tests | test-only | tiny synthetic images |

Mutants (9, applied in place and restored because the conftest pins the package to `src/`, byte-compared to a snapshot afterwards; focused tests, 2 workers): 6 killed outright (case fold, one-way overlap, output_dir refusal, destination `cloud`, receipt ledger binding, adapter identity check), 2 survived and then were killed by a new test each: the negation `+1` stage-limit branch (killed after adding `test_the_stage_limit_also_holds_the_negation_call_in_mode_vlm`) and the evidence `negation_calls` bound (killed after adding `test_a_failed_negation_call_the_judgement_never_recorded_is_refused`); 1 equivalent (`fits_within(1, stage_limits[count])` in `_validate_gemini_count`; the stage-limit field validator already refuses a zero limit). Property tests: H1 provider vocabulary, H3 judge sequence, H4 overlap laws, H5 call limits, H6 stage-mode matrix (exhaustive, incl. spoofed modes), H7 receipt round trip and single-binding edit; H2 refusal-code chains in the count test.

Open defects: none. Residuals (logged): planner capture has no run directory, so only the neighbour guard applies; a cancelled SDK call inside `GeminiSourceCounter` is untested; a cancel before reservation leaves a failed receipt entry without a ledger row (finish refuses, fail-closed); the Claude judge stays refused at load.

## Attempt 1 finished (2026-11-05): parts A-D ready for the PM to commit

- Checks (each once, same bytes): Ruff check and format clean on the 52 changed files; mypy (`src/image_correction`, CI scope) clean for every changed source file; part A-D suites (`test_vlm_gaps_1a_*`, reader inventory, audit/planner capture) green; neighbouring suites green: hash scopes, pins, auto_reference*, cloud_audit*, requirement_runtime, prompt_enhancement*, gemini_*, `test_config.py`, `test_count_routes.py`, `test_call_limit_null.py`, `test_object_fit_config.py`, `test_vlm_provider_neutral.py`, `test_auto_reference_off_golden.py`. Full suite not run (worktree rule); Ubuntu CI is canonical.
- Found and fixed by the neighbouring runs: the three new modules (`auto_reference_judge_receipt.py`, `capture_directory_guard.py`, `reference_judge_providers.py`) had to join the `IMPLEMENTATION_FILES` of the four manifests that already list `gemini_count_route.py`; `test_only_local_valid_requests_are_sent` now states the new truth (a `cloud` destination is a valid request, its reply stays bound to it, `remote` and mixed-language requests never leave the client).
- Pins moved (PM requalifies after merge): the FLUX, Gemini reference smoke, Images Edit served evidence and Qwen-Image 2.1 manifests (their implementation digests move; the resolved profile digests of every tracked profile moved with the new required keys).
- Logged, not changed: `method_comparison.py` `count_route` label text still lists `vlm, claude, sam, agreement, none`; editing it moves the hash scope of those manifests again (text only).
- Not run: any live Gemini call, GPU step, network, paid call; no Git write.

## AUTO PROGRESS 2026-11-04T23:19:44+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\Enhance_Diffusion_model_pipeline\.tmp\worktrees\r3-vlm-gaps-1a):
  - `## r3-vlm-gaps-1a`
  - `M configs/dev.yaml`
  - `M configs/evaluation/r3-gen-8gb-correction.example.yaml`
  - `M configs/evaluation/r3-gen-8gb.example.yaml`
  - `M configs/external-editor.example.yaml`
  - `M configs/external-qwen.example.yaml`
  - `M configs/external-sam3.example.yaml`
  - `M configs/external-sglang-qwen-image-2-1.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein-9b.example.yaml`
  - `M configs/external-vllm-omni-flux2-klein.example.yaml`
  - `M configs/flux2-klein-native-mask.example.yaml`
  - `M configs/linux-h200.yaml`
  - `M configs/qwen-image-2-1.example.yaml`
  - `M configs/r1-c06-three-route-evaluation.example.yaml`
  - `M configs/r1-gemini-planner-e2e.example.yaml`
  - `... 68 more lines`
- last changed files: `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/reference_judge_providers.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/prompt_enhancement.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/gemini_vlm_ledger.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/gemini_count_route.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/correction_production.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/config.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/auto_reference_judge_receipt.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/.tmp/vlm-gaps-1a/lint.sh`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/tests/unit/test_vlm_gaps_1a_capture_overlap.py`; `D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-vlm-gaps-1a/src/image_correction/planner_failure_capture.py`
- last assistant text: Finishing the over-long comment/docstring lines Ruff still flags (Part C/D cleanup), then re-checking.
