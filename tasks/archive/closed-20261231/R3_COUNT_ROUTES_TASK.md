> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-COUNT-ROUTES: selectable, separately qualified count verifiers (phase 1: design)

## Task brief

- **Task name:** R3-COUNT-ROUTES (decisions 309, 312, 313(b,c), 314; requirements R-073, R-253, new R-256: "the count verifier is a configured route `vlm | claude | sam | agreement | none`; a route attests a count only with its own bound, passing qualification report").
- **Phase:** 1 = DESIGN ONLY (this attempt writes no `src` code). Phase 2 (after a Gemini pre-mortem of your design and PM approval) implements.
- **Responsible role:** designer `opus-count-routes` (Claude Opus 5.5, effort high). High-risk (evidence binding, authorization of automatic passes, architecture): pre-mortem by Gemini, review by Opus + Gemini.
- **Objective (user's words, 2026-10-14):** "cái option validate đếm này cũng config nên tui nghĩ ko nên đặt quá cứng tui thắc mắc sao mình ko cho thêm optional dùng sam để segmentation nhỉ tui nghĩ sam cho result tốt hơn á"; "Ok nha thêm optional là ko đếm cũng ok á"; "190 nha so sánh với sam 3 thử"; "Cách 1 nha" (qualify the Claude route; the PM-script 60-case evaluation is not bindable, so the Claude route is qualified with the official runner on the full 190-trial set).
- **What exists (read first):**
  - Audit: `docs/note/N088-hardcoded-choices-audit.md` (group G1) and `tasks/archive/hardcode-audit-20261014/report-B.md` rows #1-#7 (route fixed to `qwen` + `observation_first_v1` in `count_qualification.py:1012-1055`; escalated readings never attest `:1084-1125`; validators `config.py:7453, 8011`; `candidate_coordinator.py:1478-1700 _count_attested`; SAM only for relative counts `count_source.py:71-73`; no explicit none; generation acceptance counts without a qualification gate).
  - Qualification: `src/image_correction/count_qualification.py`, `scripts/count_verifier_qualification.py`, runbook section 5a, `tasks/R3_COUNT_VERIFIER_QUAL_TASK.md`, notes `docs/verification.md`, `docs/note/N087-count-surplus-deficit-support.md`, `docs/note/R3-method-metrics.md`.
  - Claude escalation (decision 236): `claude_visual_transport.py` (`ClaudeVisualEscalation.verify/_labelled`), `verification_contracts.py` (`VerificationEscalation`: only `failure_rate_window` may skip the local verifier), ledger and USD budget (`claude_call_ledger.py`, `claude_usd_budget.py`).
  - SAM 3 count: `count_source.py`, `sam3_*` (Transformers `Sam3Model`/`Sam3Processor`, CLAUDE.md section 10), method B (decision 304).
  - Live facts (2026-10-14): Qwen 3.5-2B qualification passed formally but typed only 2/190 counts (not bound, decision 312a). A PM probe of Claude Haiku on 60 cases (one claim each, escalation route `failure_rate_window`) answered 60/60, 52 exact, 0 false attestations (evidence only). Results: `runs/count-verifier/count-verifier-r3/haiku-eval-slice-*.json` in the main checkout.
  - The labelled set: `runs/count-verifier/count-verifier-r3/set.json` (60 cases, 190 trials: 65 true, 125 false claims; languages en, vi, fr, es, de, ja, ...; `entity` field per trial).
- **Design questions to answer (write the design into this file, section "Design"):**
  1. Config shape: one shared block (generation acceptance AND correction) naming the route, per-route qualification binding (set digest, min cases, max false attestations, report path + sha), and the `none` route (no count checks run? or run but never attest? say which and what the job outcome is; R-073: no automatic pass without a qualified attesting route).
  2. Route identity per route (what a report binds): `vlm` (today's fields), `claude` (model id, prompt revision, transport/escalation label, max output tokens, budgets?), `sam` (SAM 3 model revision, processor, thresholds `instance_threshold`/`mask_threshold`, dtype/device?, query text form, max candidates cap), `agreement` (both member identities; one combined report vs two reports; independence rule, reuse `independence_scope`).
  3. Claude as a count route vs decision 236 (labelled escalation only, cloud never silent): is `route: claude` a per-request labelled call for count checks only? Which trigger label (`per_request` requires a local run; `failure_rate_window` skips it - neither fits a primary route)? Budgets (per job, per day from R3-DAY-CEILING config, USD). What happens when the budget is exhausted (fail closed to unverified, never to a pass).
  4. SAM count semantics: noun phrase source for SAM (planner entity in English? multilingual claims; what if the entity text is not an English noun), relative claims (source and candidate counts), occlusion/touching instances, cap+1 truncation (`review_required`), an absent entity (0), attribute phrases ("red cups"), what SAM cannot judge (identity, relations) - the count check only.
  5. `agreement`: which pairs (sam+vlm, sam+claude, vlm+claude), disagreement = unverified (never a pass), qualification of the pair.
  6. Qualification runner changes: `--route`, the same set and digest, Claude budget accounting in the runner (190 calls need the configured day ceiling), SAM on the 8 GB laptop GPU (allowed, decision 313d; one heavy model at a time; lifecycle), report schema changes (route identity block), backward compatibility of the existing Qwen report (`report-E.json`).
  7. Generation path (`generation_acceptance.py`): today counts pass on any trusted verifier SATISFIED; should it read the same block (PM proposal: yes, decision 313 "one block")? Impact on already-qualified routes and golden evidence.
  8. Fail-closed allowlist invariant(s) for attestation.
  9. Migration: profiles (dev, H200, examples, ignored local E/B/C), existing `automatic_count_pass` and `relative_count_method` fields (keep, map, or replace), doctor checks.
  10. Test plan (CPU doubles), live plan (Claude 190 paid calls ~ cents; SAM 60 images on the laptop; compare table), and cost.
- **Expected output:** the "Design" section here (decisions with reasons and file:line evidence, config schema sketch, invariants, test list, open questions for the user), at most about 350 lines. No code.
- **Constraints:** read-only except this task file; no tests needed; no GPU, network or paid calls; never `.secrets`; no git writes.

### Research required before code

1. SAM 3 Transformers API at the installed version (`.venv` transformers source: `Sam3Processor` text prompts, score/threshold outputs) - reuse `docs/note/` SAM notes if they exist (search `docs/note/README.md`).
2. Claude escalation label rules (`verification_contracts.py:398-447`) and ledger budget semantics.

### Configuration impact

Design phase: none in code. The design must list every new/changed setting.

## Design (opus-count-routes, phase 1, 2026-10-14)

Paths are `src/image_correction/` in this worktree unless stated. "Fact" = code inspection or installed source; "PM proposal" = needs user or PM approval; "assumption" = unverified.

### 0. Facts this design rests on

| # | Fact | Evidence |
|---|---|---|
| F1 | Only the Qwen observation-first route can be qualified; `_prompt_fingerprint` renders with provider `qwen` | `count_qualification.py:1012-1047, 989-1004` |
| F2 | `QualifiedCountRoute.admits` refuses any escalated reading, and the runner refuses any escalated row (`provenance_mismatch`) | `:1094-1122`, `:1288-1297` |
| F3 | F4 attestation runs only under `automatic_count_pass: count_verified` + verified report; it uses the application-read total (I1/I3), never the reply's | `candidate_coordinator.py:1539-1711` |
| F4 | Two other count-pass paths have no qualification gate: the editor-placed ADD (`_editor_placed_counts`, a plain mandatory SATISFIED inside the result gate) and generation (`judge_candidate` condition 2, plain SATISFIED, no typed match) | `candidate_coordinator.py:948-957, 1460-1476`; `generation_acceptance.py:861-868, 960-966` |
| F5 | Method B: SAM counts the source entity with the recorded ENTITY text as the query, `max_candidates = cap + 1`, `> cap` = `over_limit`; M = 0 is `not_detected` | `count_source.py:158-175, 369-425` |
| F6 | SAM thresholds are server settings (`instance_threshold`, `mask_threshold`, defaults 0.5 in source) passed to `Sam3Processor.post_process_instance_segmentation(threshold=..., mask_threshold=...)`; `SamProvenance` carries backend, repo, revision, transformers version, device, dtype, tf32, but NOT the thresholds | `config.py:1446-1447`; `sam3_adapter.py:323-326`; `sam3_contracts.py:192-201`; transformers 5.17.0 `processing_sam3.py:612-617` (its own default 0.3) |
| F7 | SAM 3 tokenizer is `CLIPTokenizer`, lower-cased, 32 tokens (local snapshot `tokenizer_config.json`); non-English concept quality is unmeasured (assumption: weak) | `models/sam3/facebook-sam3-3c879f39.../tokenizer_config.json` |
| F8 | The set's `entity` is in the claim language (`ly`, `Tassen`, `コップ`); 60 cases, 6 of the 13 grammar languages (en 11, fr 11, vi 10, de 10, es 10, ja 8); true counts 0-8 | main `runs/count-verifier/count-verifier-r3/set.json`; `count_claims.py:383` |
| F9 | `VerificationEscalation` only knows `per_request` (local ran) and `failure_rate_window` (local `not_run`) | `verification_contracts.py:410, 425-426` |
| F10 | Escalation budgets: per job <= 3, per day <= 25 (Literal ceilings, decision 312c/314 make them profile values), API errors, monthly USD guard inside the ledger reservation | `claude_settings.py:26-44, 276-286`; `claude_usd_budget.py:1-31` |
| F11 | The profile digest omits absent optional blocks (`exclude_if`); `_verify_count_qualification` re-checks at load because `model_copy` bypasses validators | `config.py:5545-5552, 9139-9160` |
| F12 | Report-E (Qwen): passed, 1 false attestation, `exact` 0/85 totals; not bound (312a) | main `runs/.../report-E.json` |
| F13 | The escalation model is `Literal["claude-haiku-5-5"]`; the price table `prices_usd_per_mtok` must hold the enabled model; Gemini models are `Literal` too | `claude_settings.py:252, 293, 423`; `config.py:1712, 3978, 4153` |
| F14 | The claim grammar reads 13 languages: en vi id ru de es pt it fr zh ja ko th | `count_claims.py:383` (printed from worktree `src`) |

### 0a. User decisions (quoted)

- **316(1)** "1. ok": the official Claude-route qualification may run in a run-only profile with a per-key day ceiling of 200, then back to 25.
- **316(2)** "2. Ok": route `none` skips count checks; count requirements end `completed_unverified`, never an automatic pass.
- **316(3)** "3. Ok với claude thì cho chỉnh model nha default là haiku tương tự gemini là 3.1 flash lite nha": `claude` is a PRIMARY count verifier (labelled, ledger-budgeted, at most 3 paid calls per job, budget exhaustion = unverified); the Claude and Gemini models are configurable (defaults `claude-haiku-5-5`, Gemini 3.1 Flash Lite), validated against the price table and approved identities.
- **316(4)** "4. OK": after the Haiku vs SAM 3 comparison the PM proposes the default route (agreement first if qualified, else zero false attestations and most attested positives); the user approves.
- **316(5)** "5. Sao ko convert sang tiếng anh dùng vlm nhỉ ?": a non-English entity is converted to English by the configured VLM before SAM; measured end to end; no English phrase = unverified.
- **316(7)**: no November Haiku credit yet; the USD guard keeps Haiku off until the user sets a budget (blocks the Claude live run, not the code).
- **317(1)** "1. optional nha tui nghĩ bắt buộc default nhưng cần thực nghiệm mới biết dc": requiring the qualified route in generation and editor-placed ADD is a config option, default required.
- **317(2)** "2 ok nha": attest only for languages present in the passing report.
- **317(3)** "3. Tương tự câu 1 nha cho optional mà cái này dùng dc cà vlm nữa mà nhỉ": method A stays selectable under every route; method B's independent source counter is selectable (sam, vlm, claude), never the same counter as the verifier route.

### 1. Config shape (Q1, Q9)

One top-level block `count_verification` (sibling of `verification`), read by correction (F4, editor-placed ADD, relative method B) AND generation acceptance. It replaces `correction.review.automatic_count_pass` and `correction.review.count_verifier_qualification` and absorbs `relative_count_method`.

```yaml
count_verification:
  route: sam                    # vlm | claude | sam | agreement | none   (required, no default)
  use: attest                   # attest | qualify_only                    (absent iff route none)
  qualification:                # absent iff route none
    set_sha256: "<registered set digest>"
    min_cases: 60
    max_false_attestations: 1
    confidence: 0.95
    report_path: runs/count-verifier/count-verifier-r3/report-sam.json   # required iff use attest
    report_sha256: "<canonical digest>"                                   # required iff use attest
  enforcement:                  # decision 317(1); correction F4 is always "qualified_route" (R-073)
    generation: qualified_route        # qualified_route | verifier_status
    editor_placed_add: qualified_route # qualified_route | verifier_status (Q-N1)
  relative_count:               # decision 304 + 317(3)
    method: cross_check         # cross_check (B) | unverified (A), under every route
    source_counter: sam         # sam | vlm | claude; never the route kind or an agreement member
  claude:                       # present iff route, a member or source_counter is claude
    model_id: claude-haiku-5-5  # approved list AND price table (section 3)
    max_calls_per_job: 3        # 1..claude.escalation.budget.max_calls_per_job (316(3): <= 3)
    timeout_seconds: 60
  sam:                          # present iff route, a member or source_counter is sam
    max_count: 32               # 1..127: query max_candidates = max_count + 1 (SamQuery le=128)
    query_text: vlm_english_v1  # Literal["vlm_english_v1"] (316(5), section 4a)
    concept_timeout_seconds: 30 # the VLM conversion call
    timeout_seconds: 60
  agreement:                    # present iff route agreement
    members: [sam, claude]      # two distinct of vlm | claude | sam
```

- **`route: none`** (316(2)) = count checks skipped: no route call, no SAM or VLM English conversion, no method-B source count, no qualification block. The VLM request still carries its COUNT rows (prompt revisions V04-V07 unchanged, so other rows' evidence is not perturbed), but their status is ignored. Outcome: a job with any COUNT requirement ends `completed_unverified`, reason `count_route_none` (correction G17 / G38; generation `completed_unverified`), regardless of `enforcement`; jobs without COUNT rows are unaffected.
- **`enforcement`** (317(1)): `qualified_route` (default in every committed profile) = a COUNT row passes only through the route (CR1). `verifier_status` = today's behaviour for that path: the verifier's own SATISFIED passes the row, the evidence records `count_basis: verifier_status_unqualified`, and the method comparison report counts these passes separately (an experiment option). Correction F4 has no such option (R-073). Under `route: none` the option is moot (316(2) wins).
- **`use: qualify_only`** = the route identity is declared for the runner; jobs make no route calls and end like `none` with reason `count_route_unqualified` (doctor warns). No silent fallback: the value is explicit.
- **`use: attest`** = load refuses unless the bound report loads, digests match, set and thresholds equal the profile, route identity equals the current identity field by field, and the recomputed verdict passed (today's `verified_route`, generalised per route). Re-checked in `resolve_runtime_settings` (F11).
- **Absent block**: refused in every profile with `generation_pipeline` or `correction` (explicit-profile rule, decision 314(2)); no hidden default.
- **`relative_count`** (317(3)) replaces `relative_count_method`: every route reads both M (SOURCE) and N (CANDIDATE); `cross_check` (B) passes only when the independent `source_counter` reads the same M >= 1 and N = M + k (T2 removal: N = M - k, at least one left); `unverified` (A) always ends unverified. The source counter can only refuse, so it needs no qualification of its own (as SAM in method B today, `count_source.py:18-23`); its reading is still bound (CR4). A `vlm`/`claude` source counter makes one single-row SOURCE count call (the `total` request shape on the SOURCE image); a Claude source count spends the same per-job budget.
- **Validators**: `members` distinct, no `agreement`/`none` inside; `source_counter` differs from `route` and from every member (317(3)); the needed sub-blocks present and no unused one; `claude` present requires `claude.escalation.enabled`, `roles.count.enabled` (section 3) and the model approved and priced; `sam` present requires `segmentation` configured with `instance_threshold`/`mask_threshold` explicit (G3 gate) and a `vision` profile (the conversion VLM).
- **Removed validators**: `config.py:7453, 8011` pair checks stay for the general verifier (decision 236 for full verifications) but no longer gate counting; the count route has its own checks.

### 2. Route identity per route (Q2) - what a report binds

Report schema `count-verifier-qualification/2`: `route = {"kind": <route>, <kind>: {...}}`; `route_sha256 = identity_digest(route)`.

| Route | Identity fields (all compared field by field at load) | Plumbing, excluded |
|---|---|---|
| `vlm` | today's `route_identity` verbatim (`verification` provider/model/protocol, `ROUTE_VISION_FIELDS`, request parameters, V04/V06 prompt fingerprints) | ports, URLs, timeouts |
| `claude` | provider `claude-api`, configured `count_verification.claude.model_id`, `CLAUDE_RUNTIME_REVISION`, protocol `observation_first_v1`, ClaudeSettings fields that change a reading (`max_output_tokens`, `thinking_mode`, `thinking_budget_tokens`, `thinking_display`, `effort`, `sampling_temperature`, `max_prompt_bytes`, image encoding/downscale settings of the transport), V04/V06 fingerprints rendered for provider `claude-api` (F1 hardcodes `qwen`), structured-output schema digest, label `primary_count_route` | budgets (per job/day/USD), timeouts, key file, base URL |
| `sam` | `SamProvenance` (backend, repo, revision, transformers version, device, dtype, tf32), `instance_threshold`, `mask_threshold`, `attention_backend`, `max_count`, count rule revision `sam_count_v1`, and the English-concept step: `query_text: vlm_english_v1`, prompt revision `SAM_CONCEPT_EN_V01` + prompt fingerprint, the conversion VLM identity (`verification` provider/model + `ROUTE_VISION_FIELDS`) and its request parameters | URLs, batch/queue/worker sizes, deadlines, `concept_timeout_seconds` |
| `agreement` | `{members: [identity_a, identity_b]}` in sorted member-kind order, each a full member identity above, plus `agreement_rule: equal_typed_total_v1` | as members |

- **SAM thresholds at use** (F6): the client cannot see an external server's thresholds. Phase 2 adds `instance_threshold` and `mask_threshold` to `SamProvenance` (wire schema `0.1` -> `0.2`, server-reported); a count record whose response provenance differs from the report's identity is `provenance_mismatch` (never attests). `device`/`dtype` are in the identity: a report on the laptop GPU (cuda, bfloat16) does not carry to CPU or float32 (same rule as F1's compute-path fields).
- **Agreement**: ONE combined report (one binding in config), built from two member runs on the same set digest (no extra calls when member reports exist); it embeds both member report digests and each row holds both readings. Members need not pass alone (a pair can qualify where neither does); a member report does not qualify the pair.
- **Independence**: members must have different kinds and different provider lineage (`provider_lineage_identity`, `verification_contracts.py:444`); `vlm` + `claude` with a Claude-lineage VLM is refused. Safety-bound (agreement exists to be independent), not a deployment choice. The same rule binds `relative_count.source_counter` (317(3)). `independence_scope` (planner-verifier relation, R-077) is NOT reused: it answers a different question; the agreement record still stores each member's relation to the planner. Residual: in `sam+vlm` the VLM also writes SAM's English phrase (section 4a), so the members share one input step; the counts stay separate calls and the combined qualification measures the pair end to end.
- **The relative source counter is not in the route identity** (it can only refuse); its own identity is stored per record and must equal the configured counter at use.

### 3. Claude as the primary count route (Q3; decisions 236, 316(3))

- `route: claude` is a **primary, labelled Claude count reading, per candidate and COUNT row**, never a whole verification and never a fallback: the request is exactly the qualified shape (`trial_request`: one COUNT row, claim = stored requirement text, entity = bound ENTITY text, SOURCE and CANDIDATE images), so production equals what was measured (`measured_request: single_count_row`, `count_qualification.py:656-658`). The local VLM still verifies every other row; no local count run is needed first.
- **Label / trigger**: neither existing trigger fits (F9: `per_request` requires a local run, `failure_rate_window` routes whole jobs). New label, NOT a `VerificationEscalation` (its `local_outcome` rules would be false):
  - `ClaudeEscalationTrigger` gains `primary_count_route` (ledger ticket trigger); new ledger call role `count` and role switch `claude.escalation.roles.count` (`ClaudeEscalationRoles`, `claude_settings.py:152-162`); `ClaudeEscalationController.complete` admits role `count` only with that trigger, and that trigger only for role `count`.
  - Each count record carries `CountRouteProvenance{route: "claude", label: "primary_count_route", decision: "316(3)", provider_id, model_id, runtime_revision, ledger_call_id, request_id ("claude-count.<sha40>"), prompt_revision, prompt_sha256, source_sha256, candidate_sha256, response_sha256}`; the raw evidence is stored under its own request id (as `claude_visual_transport.py:312-322`).
  - The ledger reserves before dispatch (no hidden paid call; zero SDK retries and one attempt stay, `claude_settings.py:340-341`, 314(3)); repairs: none for count calls (a reply that fails validation is `reply_invalid`, unverifiable).
- **Model** (316(3)): `count_verification.claude.model_id`, default `claude-haiku-5-5` in profiles. Valid only when it is in the approved-identity list AND has a row in `claude.escalation.budget.usd.prices_usd_per_mtok` (F13), so the USD guard can price it. The approved list becomes a profile value `claude.approved_model_ids` (pattern `^claude-[a-z0-9.-]{3,64}$`, today `[claude-haiku-5-5]`), replacing the `Literal` at `claude_settings.py:293` for the escalation model as well (314(3) G5). The model is in the route identity, so a new model needs its own qualification report.
- **Gemini model** (316(3)): not on the count path; the `Literal` pins at `config.py:1712, 3978, 4153` move to the same "approved list + validated default (Gemini 3.1 Flash Lite)" pattern, but in the N088 G5 follow-up task, not here (Q-N3).
- **Budgets** (316(3)): the shared escalation ledger applies: per job `min(count_verification.claude.max_calls_per_job, escalation max_calls_per_job)` (<= 3), per day (R3-DAY-CEILING profile value, 312c/313a; 25 per key by default), API-error stop, monthly USD guard. Call order per job: candidates in ranking order, COUNT rows in plan order; a row without budget left is not called. Every refusal (job, day, USD incl. "no credit for month" 316(7), error stop, deadline) gives record status `budget_refused` -> the row is never SATISFIED -> `completed_unverified`, reason `count_route_claude_budget_refused`; never a pass, never a wait (R-072).
- Generation: `_unlabelled_claude` (`generation_acceptance.py:174-177`) stays; a `primary_count_route` record is separate evidence, so a generation verification report still never carries unlabelled Claude.

### 4. SAM count semantics (Q4)

- **Count rule `sam_count_v1`**: one `SamQuery(text=<query>, selection="all", max_candidates=max_count+1)` per (image, entity); `detected` with `n <= max_count` -> clean count n; `not_detected` -> clean count 0; `n > max_count` -> `over_limit`; `review_required` / `resource_limited` / call failure / late / provenance mismatch -> no reading. Only a clean count can attest; the application builds the `CountObservation` (form EXACT, requested = application total, observed = n, typed true, direction/delta by the application) and the same F4 functions decide (`attested_match`, `relative_attested`, `removal_attested`), so a SAM row is judged exactly like a VLM row.
- **Query text**: the English concept of the recorded ENTITY text the COUNT item is bound to (I3 binding unchanged; section 4a). Attribute phrases ("red cups") keep their attribute; a COUNT bound to several entities has no SAM reading (`count_source.py:172`).
- **Relative claims** (317(3)): SAM reads M (SOURCE) and N (CANDIDATE) with the same concept; method B passes only when the independent `source_counter` (`vlm` or `claude`, never `sam` here) reads the same M >= 1 and N = M + k; method A ends unverified. A T2 removal (302c) needs N = M - k with at least one left, M equal to the selection's stored SAM M AND to the source counter's M (the selection M is the same counter as the route, so it alone is not independent). Stored source counts are reused per R-253/305(3).

### 4a. English concept for SAM (316(5))

- **When**: `language(claim)` = the set of grammar languages whose reader reads the stored requirement text (F14). If that set is exactly `{en}`, the ENTITY text is used verbatim (`concept_source: verbatim_en`); otherwise the configured VLM converts it (`concept_source: vlm_english_v1`). A doubtful reading (several grammars incl. `en`) converts; converting English text is harmless. No keyword or script heuristic decides language.
- **Call**: text only, to the configured local VLM (`settings.verification` provider/model on the `vision` profile, the same server as verification), prompt revision `SAM_CONCEPT_EN_V01` (new prompt contract under `prompts/`, registered in `prompts/README.md`), inputs = ENTITY text + `language(claim)`; strict JSON reply `{"english_noun_phrase": string | null}`.
- **Validation (application, fail closed)**: after NFKC + casefold, 1..5 ASCII-letter tokens (hyphen inside a token allowed), at most 64 characters, no digit and no number word the English count reader recognises (a numeral in the query would bias the count), not a function-word-only phrase (architecture.md:71 nominal rule). Plural/singular is not normalised (SAM concept text).
- **Failure modes -> no SAM query, row UNVERIFIABLE** (never a pass, never a retry beyond the client's bounded policy): VLM unavailable / timeout / deadline (`sam_concept_vlm_failed`), invalid JSON or schema (`sam_concept_reply_invalid`), `null` (`sam_concept_unavailable`), phrase fails validation (`sam_concept_phrase_refused`), VLM identity differs from the report's (`sam_concept_provenance_mismatch`). A valid but wrong translation ("ly" -> "glasses" vs "cups") cannot be detected at use: the qualification runs the conversion end to end, so such errors appear as missed or false attestations in the report (316(5)).
- **Record** `sam-concept-v1`: job id, entity text, `language(claim)`, concept source, phrase, VLM identity digest, prompt revision + sha, response sha; bound like CR4. One per (job, entity text, language set), reused by the source count, the candidate count and method B.
- **Lifecycle (8 GB, one heavy model at a time)**: in jobs the conversion runs inside the verification stage while the VLM is resident, before the VLM is released and SAM takes the GPU lease; in the runner all distinct (entity, language) pairs are converted first (about 51 calls on the 60-case set), the VLM is stopped, then SAM runs.
- **Language scope** (317(2), safety rule, not a setting): any route attests a claim only when every language in `language(claim)` has at least one trial in the passing report (6 of 13 today: en vi fr es de ja). Phase 2 research: whether the grammar reader can return its language set (`count_claims.py`), else add that function.
- **Absent entity**: 0; a total claim is 1..999 (grammar), so 0 never attests; it makes the row VIOLATED (clean mismatch), which correctly drives count reseed (generation) or the failure path.
- **Occlusion / touching instances**: no special handling; SAM's instance split decides and the qualification measures it (the user's rule 311b counts every visible instance). A disagreement with truth is a measured false or missed attestation, not a code path.
- **Out of scope for SAM**: identity, relations, attributes as truth, negation, comparatives (the grammar already refuses non-exact forms, `count_observation.py:528-545`). SAM only replaces the COUNT row's reading; every other row still needs the VLM.

### 5. `agreement` (Q5)

- Pairs: `sam+vlm`, `sam+claude`, `vlm+claude` (any two distinct kinds, lineage rule of section 2).
- Attest iff both members produce a clean typed reading, both equal the application total, and each member's per-call provenance equals its identity in the combined report. Both clean and equal to each other but not to the total -> VIOLATED. Anything else (one missing, budget refused, disagreement) -> UNVERIFIABLE, reason `count_route_disagreement` or the member's reason. Never a pass on one member.
- Order: SAM first (local, free), Claude only if SAM's clean count equals the total (saves paid calls; a SAM mismatch cannot lead to a pass anyway). Recorded as an optimisation, not a gate.
- **Default route** (316(4)): after the Haiku vs SAM 3 comparison the PM proposes the default: an `agreement` pair if one qualifies, else the qualified route with zero false attestations and the most attested positives; the user approves before any profile binds it.

### 6. Qualification runner (Q6)

- `scripts/count_verifier_qualification.py --route {vlm,claude,sam}` runs one route; `--route agreement --member-report A --member-report B` combines two member reports (same set digest, each member identity equal to the current config) without calls. The route comes from the profile's `count_verification` (the flag must equal it, so the report cannot be built for a route the profile does not configure).
- Same set and digest (`set_sha256`), same thresholds, same rows (all 190 trials, no exclusions), same `row_flags` via the application-built observation. Rows gain a `reading` union: `vlm|claude` (status, count, prompt digest), `sam` (concept record digest + phrase, candidate status/count, source status/count, response digests), `agreement` (both member readings). For every route, a relative row's independent source count is the registered source count (stand-in for the method-B source counter, as today `count_qualification.py:958-960`); the summary also reports the per-language counts used by 317(2).
- **Claude in the runner**: each trial is one ledger job id (`count-qual.<set12>.<case>.<index>`), so the per-job cap holds; 190 calls run in a run-only profile with the per-key day ceiling at 200 (316(1), R3-DAY-CEILING), restored to 25 afterwards. Before any call the runner checks that the remaining day count and the USD guard cover all 190 trials and refuses otherwise (no partial paid run). Today the USD guard refuses Haiku (no November credit, 316(7)), so this run waits for the user's budget. Paid call failures are failed rows (run cannot pass, decision 309).
- **SAM on the laptop GPU** (313d): allowed; one heavy model at a time: (1) the VLM converts the distinct entities (section 4a), then is stopped; (2) the SAM worker starts on demand and stops when the run drains (`unload_when_idle`); about 60 candidate + 60 source images, one batched request per image (sources counted once per image, not per trial). The runner refuses to start SAM while a VLM or editor service it started is resident.
- **Report /1 compatibility**: `/1` reports stay loadable read-only as `route: vlm` (identity = the `/1` route, digest unchanged), so report-E can still be inspected; binding a `/1` report is allowed only for `route: vlm`. New runs write `/2`.

### 7. Generation path (Q7)

- Generation reads the same block (decision 313 "one block"). Under `enforcement.generation: qualified_route` (default, 317(1)) `judge_candidate` gets the per-COUNT-row route results: a COUNT row is SATISFIED only if the route attests (CR1); a clean mismatch is VIOLATED (keeps `count_shortfall_only` and count reseed working); else UNVERIFIABLE (`mandatory_requirement_unverifiable`). The VLM's own COUNT status no longer decides. Under `verifier_status` today's rule applies and the verdict records `count_basis: verifier_status_unqualified`.
- Same rule and option for the editor-placed ADD (F4, `enforcement.editor_placed_add`): its COUNT rows take the route result inside the result gate.
- **Impact**: with the default and no attesting route bound yet, every generation and editor-placed job with a COUNT requirement ends `completed_unverified` (today it can pass on an unqualified VLM SATISFIED). Golden generation evidence with COUNT rows changes verdict; regenerate with the reason recorded. The `verifier_status` option lets the experiment the user asked for (317(1)) measure the difference on the same prompt set.

### 8. Fail-closed allowlist invariants (Q8)

- **CR1 (single gate)**: the only function that can make a COUNT row count as SATISFIED for a pass, in correction F4 and (under the default `qualified_route`) editor-placed ADD and generation, is `CountRoute.attests(record, requirement)`; the VLM status of a COUNT row is evidence only for every route other than `vlm`. The `verifier_status` option (317(1)) is the only other path, and every pass through it carries `count_basis: verifier_status_unqualified`.
- **CR2 (qualified route)**: `attests` is true only when `use: attest`, the report was verified at load AND its route digest equals the identity recomputed from the running settings, the per-call provenance equals the report identity (model/prompt revision for vlm/claude; `SamProvenance` + thresholds + concept record identity for sam; both for agreement), the kind is qualified at that revision, 1 <= total <= the kind's `max_count`, and every language of `language(claim)` is in the report (317(2)).
- **CR2a (relative independence)**: a relative or T2 reading attests only with method B and a bound source-counter record of a counter other than the route and its members (317(3)), reading the same M >= 1.
- **CR3 (application total)**: the total comes from the stored requirement text by the decision-278 grammar bound to the ENTITY by id (I1/I3); a reading can only refuse.
- **CR4 (binding)**: each count record binds job id, candidate sha (and source sha for relative), requirement id, entity text, route digest and the raw response digest; a record failing any binding, a duplicate record or a missing record is no reading.
- **CR5 (no pass by absence)**: `none`, `qualify_only`, budget refusal, SAM/Claude failure, English-concept failure, over-limit, review-required, disagreement, deadline -> never SATISFIED; the job ends `completed_unverified`, never waits (R-072).
- **CR6 (labelled cloud)**: a Claude count reading exists only with a `primary_count_route` label, role `count`, an approved and priced model, and a ledger reservation made before dispatch; an unlabelled Claude reading raises (as `_unlabelled_claude`).
- **CR7 (agreement)**: both members, distinct kinds and lineages, equal to the total.

### 9. Migration (Q9)

| Item | Change |
|---|---|
| `correction.review.automatic_count_pass` | removed; `count_verified` -> `use: attest` + bound report; `completed_unverified_only` -> `use: qualify_only` or `route: none`; an old key is refused at load with a message naming the new block (no silent mapping) |
| `correction.review.count_verifier_qualification` | moved to `count_verification.qualification` unchanged |
| `correction.review.relative_count_method` | `sam_cross_check` -> `relative_count: {method: cross_check, source_counter: sam}`; `unverified` -> `{method: unverified}` (old key refused by name) |
| `claude.escalation.model_id` `Literal` | -> `claude.approved_model_ids` + price-table check; profiles state `claude-haiku-5-5`; `roles.count` added (off unless a route, member or source counter is `claude`) |
| `SamProvenance` wire `0.1` | `0.2` with `instance_threshold`, `mask_threshold` (server and client together; old servers refused for the `sam` route by name) |
| `CandidateCoordinatorSettings` (`candidate_coordinator.py:312-344, 2500-2530`), `correction_review_operator.py:1813-1814` | read the route object instead of the two fields |
| `dev.yaml`, `linux-h200.yaml`, `configs/services/correction.example.yaml`, `r3-gen-8gb*.example.yaml`, the other `*.example.yaml` with `relative_count_method` (9 files), ignored local E/B/C | `route: vlm`, `use: qualify_only`, `enforcement` both `qualified_route`, `relative_count: {cross_check, sam}`, today's thresholds and set digest; nothing binds before the compare table and the user's approval of the PM's default (316(4)); a run-only Claude qualification profile (day ceiling 200, 316(1)) as an ignored `configs/evaluation/*.local.yaml` (`.gitignore:20`) |
| doctor | reports route, use, report verdict and digest match, per-route readiness (Claude role/budget/day ceiling >= planned calls, SAM provenance reachable), and warns on `qualify_only` |
| docs | `docs/verification.md`, N087, R3-method-metrics, runbook 5a, N088 G1 row, README config tables; new R-256 row (PM) |

### 10. Tests, live plan, cost (Q10)

CPU tests (labelled doubles, attempt 1, from the pre-mortem catalogue):

1. Config: each route/use/enforcement combination accepted or refused by name; old keys refused; member rules (duplicate, nested agreement, same lineage); `source_counter` equal to the route or a member refused (317(3)); Claude role switch, approved list and price row required (unapproved, unpriced, approved-but-unpriced); SAM thresholds explicit; non-default overrides of every new field; digest stable for `none`.
2. Load gate: bound report for each route; refusal on digest, set, thresholds, any single identity field (parametrised over every field of each route, incl. the concept prompt revision and conversion VLM fields and the Claude model id), failed verdict, `/1` report with a non-vlm route; `model_copy` bypass caught at resolve.
3. `CountRoute.attests` (Hypothesis property, CR1-CR7): random records/requirements never attest unless every allowlist condition holds; flipping any one binding field refuses; a claim whose language set has one language outside the report refuses (317(2)).
4. SAM count rule: detected n, `n = max_count + 1` -> over_limit, not_detected -> 0 -> VIOLATED on a total, review_required/resource_limited/late/mismatch -> no reading; provenance threshold mismatch.
5. English concept (316(5)): `{en}` claim verbatim, multi-grammar claim converts; every failure mode of section 4a -> unverifiable with its reason and no SAM call; phrase validation (digits, number words, >5 tokens, non-ASCII, empty, function words only; Hypothesis over Unicode); one record reused by source, candidate and method B.
6. Claude route: label/role/trigger pairing refused otherwise; ledger reserve before dispatch; job/day/USD (incl. no-credit month)/error refusals -> unverifiable with reason, never a pass; per-job cap reached mid-job; no call under `none`/`qualify_only`; configured non-default model id flows to request, ledger and identity.
7. Relative (317(3)): method A under each route; method B with each allowed source counter; source-counter M mismatch; T2 under `sam` needs the source counter.
8. Agreement: all 3x3 outcome pairs; Claude skipped after SAM mismatch.
9. Generation and editor-placed ADD: COUNT row from route (attest/violated/unverifiable), reseed still sees VIOLATED, `none` ends unverified under both enforcement values, `verifier_status` passes with `count_basis` recorded.
10. Runner: `--route` mismatch refused; Claude whole-run budget refusal before any call; concept-then-SAM order; SAM rows; agreement combine (set mismatch, identity mismatch); `/1` read-only; recomputed flags equal stored.
11. Mutants (decision 110): CR2 identity compare, CR2a counter inequality, CR5 status mapping, language-scope subset, concept validation, agreement equality, budget refusal mapping, `max_count + 1`.

Live plan (user's runs, after phase 2 and PM approval):

| Run | Host | Calls | Cost |
|---|---|---|---|
| Claude route, 190 trials, official runner | any (network) | 190 Haiku calls, run-only profile with day ceiling 200 (316(1)); blocked until the user sets a USD budget (316(7)) | USD from the ledger's settled cost of the 60-call probe x 190/60; "cents" per the brief (not computed here, assumption) |
| SAM route, 190 trials | 8 GB laptop GPU (313d) | about 51 local VLM concept calls, then about 120 SAM image requests, one model resident at a time | electricity only |
| Agreement sam+claude, sam+vlm | none (combine reports) | 0 | 0 |
| Compare table | PM | - | per route: passed, false attestations, CP bound, attested positives, exact, unverifiable, per language, p50/p95 latency |

### 11. Questions

Answered:

- **Q-U1** (generation, editor-placed ADD): answered by **317(1)**: a config option, default required (`enforcement`, sections 1, 7).
- **Q-U2** (Claude label): answered by **316(3)**: primary labelled count route, shared escalation budgets, configurable model (section 3).
- **Q-U3** (SAM query language): answered by **316(5)**: English concept by the configured VLM, measured end to end (section 4a).
- **Q-U4** (language scope): answered by **317(2)**: attest only for languages in the passing report (section 4a, CR2).
- **Q-U5** (method A under `sam`): answered by **317(3)**: method A selectable under every route; method B's source counter selectable, never the verifier's counter (sections 1, 4, CR2a).
- **Q-U6** (Claude day ceiling): answered by **316(1)**: run-only profile with ceiling 200 (section 6).

New (PM unless stated):

- **Q-N1 (PM, requirement text)**: R-073 says an ADD without a qualified count verifier ends `completed_unverified`; 317(1) makes that optional for editor-placed ADD (`verifier_status`). The design follows 317(1) (newer, explicit) with `count_basis` recorded; please amend R-073 (and add R-256) to name the option, or tell me to refuse `verifier_status` for editor-placed ADD.
- **Q-N2 (user)**: with Claude's 3 calls per job (316(3)), a generation job with several candidates or COUNT rows reads only the first 3 (ranking order, then plan order); the rest end unverified. Acceptable, or should Claude read only the top-ranked candidate?
- **Q-N3 (PM)**: the configurable Gemini model (316(3)) is outside the count path (`config.py:1712, 3978, 4153`); assign it to the N088 G5 follow-up task, or should this task carry it?
- **Q-N4 (user, residual)**: in `sam+vlm` agreement the VLM also writes SAM's English phrase, so the two counters share one step (section 2). Accept as measured by the pair's qualification, or require the `sam+claude` pair for agreement?

### Research evidence

| Question | Source | Status |
|---|---|---|
| SAM 3 text prompt and thresholds at the installed version | transformers 5.17.0 `models/sam3/processing_sam3.py:87-100, 612-642`; `sam3_adapter.py:323-326, 578-579`; local tokenizer config | code inspection |
| SAM non-English concepts | F7 tokenizer facts only; 316(5) converts to English first | unverified (the SAM run measures conversion + count end to end) |
| Grammar language set of a claim | `count_claims.py:383` (13 languages) | phase 2: confirm the reader can return the languages that read a claim |
| Claude model approval and pricing | `claude_settings.py:252-293, 423` | code inspection |
| Escalation labels and ledger budgets | `verification_contracts.py:398-447`; `claude_settings.py:26-44, 152-320`; `claude_escalation.py:78-145`; `claude_usd_budget.py:1-31` | code inspection |
| Haiku count behaviour | PM probe slices (evidence only, 312b) | experiment, not bindable |

Handoff: design revision 2 (decisions 316, 317); design only; no code, tests or calls; `not_run`: all tests (design phase). Next: answers to Q-N1..Q-N4, Gemini pre-mortem of sections 1-8, PM approval, phase 2.

## PM resolutions of the design's new questions (2026-10-14, user away)

- **USD:** the October 2026 credit (USD 100) exists; 316(7) is only about November. The official 190-trial Claude run may run in October within it.
- **Q-N1:** decision 317(1) is the user's own words and supersedes R-073's unconditional wording for editor-placed ADD and generation; phase 2 amends R-073 ("unless `enforcement` is explicitly relaxed, decision 317(1); default required") and adds R-256. No refusal of the option.
- **Q-N2 (PM default, pending user review):** Claude reads candidates in rank order; rows or candidates beyond the configured per-job cap end unverified (never a pass). The per-job cap is a profile value after R3-DAY-CEILING G2, so the user can raise it.
- **Q-N3:** the configurable Gemini model goes to the N088 G5 task (R3-POLICY-CHOICES), not here. The configurable Claude model stays here (route `claude`).
- **Q-N4 (PM default, pending user review):** both `sam+vlm` and `sam+claude` agreement pairs are allowed as distinct route identities; the shared VLM translation step is part of the `sam+vlm` identity and its report records `independence_scope` = shared translation; each pair qualifies separately (the end-to-end false-attestation gate measures the dependence). For an English entity no translation call is made.

## Phase 2, attempt 1 (opus-count-routes, implementation)

### PM adoptions of the pre-mortem flaws (2026-10-14)

- Flaw 1: superseded by **decision 318** (user: "Tui nghĩ model vlm ko dịch sai dc đâu nên ko phải vấn đề nha mà server dùng qwen cao mà có phải con qwen 3.5 2B đâu nha"): `sam+vlm` agreement MAY attest non-English claims through the VLM English conversion (no English-only restriction). The translating VLM model and prompt revision are part of the `sam+vlm` identity (the 8 GB 2B and the server's larger Qwen are separate identities, each qualified separately); the report records the shared translation step (`independence_scope`); the 317(2) language scope and the end-to-end qualification still gate attestation. 318 also confirms Q-N2: Claude reads candidates in rank order, beyond the per-job cap = unverified.
- Flaw 2: with `enforcement.editor_placed_add: qualified_route`, every COUNT row of an editor-placed ADD goes through route admission; `_editor_placed_counts` no longer short-circuits `_count_attested`.
- Flaw 3: `claim_languages(text, entities)` runs each grammar independently; any reading language outside the passing report = unverified.
- Flaw 4: runner preflights the whole Claude batch budget, concurrency 1 by default for paid routes, stops on any budget refusal and exits 2 with no report.

### Plan (slices)

- Slice 1 (this attempt first): `count_verification` block + old-key refusal + committed profile migration; `claim_languages`; route identity with `kind`, report `/2` with `/1` read compatibility; `verified_route` kind + language scope; `count_route` runtime object; coordinator (route none / qualify_only / enforcement / Flaw 2); generation enforcement; docs; R-073/R-256.
- Slice 2: Claude ledger role `count` + trigger `primary_count_route`; Claude and SAM runner routes (+ concept conversion, SAM provenance 0.2, Flaw 4 preflight); agreement combine; production readers for claude/sam/agreement and vlm/claude source counters.
- Until slice 2 lands, `use: attest` is accepted only for `route: vlm` (others are refused at load by name as not implemented in this build); `qualify_only` and `none` work for every route.

### Progress log (slice 1; working notes, condensed into the handoff)

- Done in src: config block + legacy-key refusal + `count_verification` in the correction standalone sections; `claim_languages`; report `/2` (`/1` read as vlm); `verified_route` kind + language signatures; coordinator `count_route`/`editor_placed_count` (Flaw 2); generation `GenerationCountGate` (+ runtime composition, `count_basis` in summaries); `relative_count_method(block)` in both editor routes and the operator (method B uses `sam.max_count`, `sam.timeout_seconds`); method-comparison labels `count_route`, `relative_count`, `count_enforcement`. `sam.concept_timeout_seconds` removed (slice 2 adds it with the reader).
- Done in configs: 12 committed profiles migrated (11 via script + qwen-image-2-1 with method unverified); all full profiles load; overlays/fragments fail as before (unrelated `policy.preservation_mode`).
- Deviation, PM decision pending user review: Flaw 3 literal "any reading language not covered" would make every spaced-digit claim (reads in 9 grammars) unattestable even for an English report; implemented the fail-closed signature rule instead: the claim's exact language set must equal a set the report's trials read in.
- Findings to report: generation COUNT rows cannot attest until a route is qualified at `GEN_OBSERVATION_VERIFY_V02`. (Withdrawn: the suspected `max_plural_candidates + 1` overflow; both paths clamp to 128 and the SAM parser flags `review_required` at the ceiling.)
- Decision 320(4) (PM, 2026-10-14): the route also gates automatic ADD COUNT rows (boxes and editor_placed). Boxes already reach G17 -> `_count_attested`; editor-placed: a passing result needs the route under `qualified_route`, a non-passing one keeps its G38 unverified exit (never passes); `_editor_placed_counts` became `_is_editor_placed` + caller enforcement.
- Test migration done (doubles, 20 files; 9 golden digests re-pinned with pre-change digests in comments). Probe: main-checkout `runs/count-verifier/count-verifier-r3/report-E.json` loads as /1, kind vlm, passed, digest 54a966f1..., 9 language signatures (scratch probe, not a tracked test: runs/ is untracked).
- Done: `tests/unit/test_count_routes.py` (ATK catalogue), docs, REQUIREMENTS, doctor (`count_verification` route/use/enforcement in its JSON).
- The focused run found two defects in this change, both fixed and rerun:
  - The vlm-counter verifier check refused a `qualify_only` profile with another verifier protocol (`test_generation_pipeline_config`). It now applies only under `use: attest`; `route_identity` already refuses to qualify such a verifier.
  - Both editor routes read request evidence with no correction runtime (`test_openai_images_correction_route`). They pass no method again when `correction` is None, as before.
- Mutants M3 (coordinator route kind) and M6 (generation gate route) survived. Fixed with `test_a_report_of_another_route_kind_never_attests` and the `other_route` row.

### Fail-closed allowlist invariants (slice 1)

- **INV-1 (attest):** a COUNT row passes automatically only if `count_verification.route != none`, `use == attest`, the bound report loads (digest, set, thresholds, route kind == configured route, identity field by field, recomputed pass) at load and again at composition, and `QualifiedCountRoute.admits` holds: `route_kind == vlm` (the one reader of this build), provider, model, no escalation, kind at its qualified prompt revision, typed total in 1..max, and `claim_languages(text, bound entities)` non-empty and equal to a set in `report_language_sets`. Anything else is not attested (G17 / `count_route_not_attested`).
- **INV-2 (enforcement):** `qualified_route` has no short cut: generation demotes an unattested satisfied COUNT row to unverifiable; correction (box ADD and editor-placed ADD, decision 320(4)) reaches `_count_attested` for every passing result; a non-passing editor-placed result keeps its G38 unverified exit. `verifier_status` is the only relaxation and every pass through it records `count_basis` (`verifier_status_unqualified`).
- **INV-3 (config):** the block admits exactly the documented combinations (Hypothesis oracle test); old keys are refused by name; each counter's service is configured; the source counter is never the route or a member; `sam.max_count + 1 <= 128`.
- **INV-4 (method B):** the SOURCE count is read only by the `sam` counter in this build; `use: attest` with another source counter is refused at load; method A never attests.

### Research evidence (phase 2)

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Can a reader return every language that reads a claim? | `src/image_correction/count_claims.py` at `12eb1191` (`read_claim` 856-877, `read_change` 1199-1219) | raw | Both union per-grammar readings; split into `_claims_by_language` / `_changes_by_language` so `claim_languages` returns the keys; `read_claim`/`read_change` behaviour unchanged (grammar suites pass) | source-verified |
| Which language sets do real claims read in? | CPU probe (scratch) over `test_count_claims._CLAIMS` and report-E | raw | Spaced digit claims read in 9 grammars (de en es fr id it pt ru vi); digit + Han noun in all 13; word claims in 1-2 (`en,fr`, `en,pt` cognates in report-E) | experiment |
| Is report-E still loadable? | main checkout `runs/count-verifier/count-verifier-r3/report-E.json` (read only) | raw | `/1`, kind `vlm`, passed, digest `54a966f1...`, 9 signatures | experiment |
| SAM candidate ceiling | `sam3_contracts.SamQuery.max_candidates` (le=128); `count_source.py:392-446`; `support_assembly.py:1558-1564` | raw | Both callers clamp `cap + 1` to 128; at the ceiling the parser flags `review_required`; `sam.max_count <= 127` keeps the sentinel inside the protocol | source-verified |
| Generation prompt revision vs qualified kinds | `observation_verify.py` revisions; `generation_acceptance.py` provenance | raw | Generation calls are `GEN_OBSERVATION_VERIFY_V02`; reports qualify V04 (total) and V06 (relative), so generation never attests until a GEN-revision report exists | source-verified |
| Claude model pin and prices | `claude_settings.py:252, 293, 423` | raw | `ClaudeEscalationSettings.model_id` is still `Literal["claude-haiku-5-5"]` (decision 315 residual, slice 2); the count route requires `model_id == claude.model_id` and a price row | source-verified |

### Configuration audit (slice 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Count route | `count_verification.route` | Literal of 5; required with generation/correction | all 12 profiles: `vlm` | `test_every_route_loads_for_qualification_and_never_attests`; block oracle property | configurable |
| Attest vs qualify-only | `count_verification.use` | Literal; iff report binding; absent for none | `qualify_only` | `test_a_report_binding_requires_use_attest_and_use_attest_requires_one`; `bound_settings` attest tests | configurable |
| Qualification thresholds and binding | `count_verification.qualification.*` | existing R-073 validators | 60 / 1 / 0.95 / zero set | `test_a_non_default_threshold_override_reaches_the_runner_and_the_report` | configurable |
| Generation enforcement | `count_verification.enforcement.generation` | Literal | `qualified_route` | `test_verifier_status_keeps_the_verifiers_status_and_labels_the_basis`, reseed tests | configurable |
| Editor-placed ADD enforcement | `count_verification.enforcement.editor_placed_add` | Literal | `qualified_route` | `test_an_editor_placed_count_needs_the_route_unless_relaxed`, `test_qualified_route_never_passes_an_unattested_editor_placed_count` | configurable |
| Relative method and source counter | `count_verification.relative_count.{method,source_counter}` | Literal; counter iff cross_check; never the route or a member | `cross_check` + `sam` (qwen-image-2-1: `unverified`) | `test_a_method_override_reaches_the_coordinator`, `test_an_unknown_method_is_refused_by_the_config` | configurable |
| SAM count cap | `count_verification.sam.max_count` | 1..127 | 127 | block refusal rows (128, 0) | configurable (bound 127 protocol-bound) |
| SAM count timeout | `count_verification.sam.timeout_seconds` | (0, 600] | dev 300.0, H200 600.0 | block refusal rows (0, 600.5) | configurable (bound 600 protocol-bound) |
| Claude counter | `count_verification.claude.{model_id,max_calls_per_job,timeout_seconds}` | pattern; == `claude.model_id`; price row; <= ledger per-job cap | absent | `test_a_counter_needs_its_configured_service`, `test_a_claude_route_needs_a_price_row` | configurable |
| Agreement members | `count_verification.agreement.members` | two distinct counters; iff route agreement | absent | block refusal rows; `test_an_agreement_route_is_labelled_with_its_members` | configurable |
| Runner route | `scripts/count_verifier_qualification.py run --route` | choices; must equal configured route | runbook 5a | `test_the_script_runs_the_registered_set_and_prints_the_bound_digest` (`--route sam` refused) | configurable |
| Coordinator defaults without the runtime mapping | `CandidateCoordinatorSettings.count_route="none"`, `editor_placed_count="qualified_route"` | `__post_init__` | n/a (mapped from the block) | `test_route_none_and_qualify_only_never_attest_an_add_count` | safety-bound |
| Generation gate without composition | `CLOSED_COUNT_GATE` (qualified_route, none) | dataclass validation | n/a | `test_an_unattested_generation_count_is_unverifiable_never_satisfied[None]` | safety-bound |

Retained literals in the changed path: the route, use, enforcement, method and counter vocabularies and the reason codes (`count_route_not_attested`, `count_route_none`, `count_route_unqualified`, `count_basis_verifier_status_unqualified`) are protocol-bound; `SAM_COUNT_MAX = 127` and `SAM_COUNT_TIMEOUT_MAX = 600.0` protocol-bound (SAM request schema); report schemas `/1`, `/2` protocol-bound; `LEGACY_COUNT_REVIEW_KEYS` protocol-bound (migration refusal); test digests, claims and signatures test-only. No defect-class literal found.

### Handoff (phase 2, attempt 1, slice 1; opus-count-routes, 2026-10-14)

**Result:** slice 1 is implemented and tested. Slice 2 (below) is not started.

- `count_verification` block. Committed profiles are migrated, and old keys are refused by name.
- Report `/2` with the route `kind`; `/1` reads as `vlm`, and the main-checkout report-E still loads.
- `claim_languages` language scope.
- `qualified_route` / `verifier_status` enforcement for generation, box ADD and editor-placed ADD. Decision 320(4): automatic ADD COUNT rows of both flows go through route admission, covered by `test_route_none_and_qualify_only_never_attest_an_add_count` and `test_qualified_route_never_passes_an_unattested_editor_placed_count`.
- Method A/B with a selectable source counter (only `sam` has a reader).
- Runner `--route`.
- Doctor prints the route.
- Docs, the R-073 amendment, R-253 and R-256.

**Checks** (worktree `.venv`, `test_slot.py`, `-n 2`):
- `ruff format --check`: `34 files already formatted`.
- `ruff check`: `All checks passed!`.
- flake8: clean.
- mypy `--platform win32` and `--platform linux`: `Success: no issues found in 13 source files`.
- Focused pytest over 117 files: `9 failed, 7274 passed` (two defects of this change, fixed per the progress log). The failed and changed files were rerun: `574 passed`; after the M3/M6 tests, `test_count_routes` + `test_count_attestation`: `248 passed`.
- `test_cli.py` (doctor) was in the 574 rerun.
- Mutants (scratch copy, focused tests, `-n 2`): M1-M11 on the changed lines. M3 and M6 survived, gained tests and were replayed killed; the result is 11/11 killed.

**not_run:**
- Full suite: worktrees never run it; the Ubuntu CI of the push is canonical.
- Live qualification of any route: no GPU, network or provider calls allowed.
- Windows/Ubuntu dispatch: PM-owned.
- Report-E probe as a tracked test: `runs/` is untracked, so it was a scratch probe only.

**Labels**
- **Current status:** slice 1 is done, awaiting review. `use: attest` is accepted only for `route: vlm`. Every other route loads with `qualify_only` / `none` and never attests.
- **What was already done:** everything in Result; the invariants INV-1..INV-4, the research table and the configuration audit above; 20 test files migrated; 9 golden digests re-pinned, with the pre-change digests in comments; the new `tests/unit/test_count_routes.py`.
- **What the next agent must do:**
  - **PM, before any local E/B/C run:**
    - In each local `.local.yaml`, replace `correction.review.automatic_count_pass`, `count_verifier_qualification` and `relative_count_method` with the top-level `count_verification` block. Copy the `configs/services/correction.example.yaml` block; load refuses the old keys.
    - To bind report-E, set `use: attest` and `qualification.report_path`/`report_sha256` (digest `54a966f15d8a74f10c0eaff801698fb7121791041d90dbb5de39018e16eca462`).
    - Runbook 5a now passes `--route vlm`.
  - **PM, user review:** the language-signature deviation. It is logged as "PM decision pending user review" in the progress log and implementation notes.
  - **Note:** generation COUNT rows stay unverified under `qualified_route` until a report qualifies `GEN_OBSERVATION_VERIFY_V02`.
  - **Slice 2:**
    - Claude ledger role `count` and trigger `primary_count_route`.
    - An approved Claude model list replacing the `ClaudeEscalationSettings.model_id` `Literal` (decision 315 residual), plus the Gemini model.
    - Claude, SAM and agreement readers and runner routes.
    - VLM English concept conversion: `SAM_CONCEPT_EN_V01`, `sam.concept_timeout_seconds`, and the 318 translator identity with `independence_scope`.
    - SAM threshold provenance 0.2.
    - Flaw 4: batch budget preflight, concurrency 1, exit 2.
    - `vlm`/`claude` source-counter readers.
- **What must not be repeated:**
  - Do not re-probe the SAM `max_count + 1` overflow; it was withdrawn (both callers clamp to 128, and the parser flags `review_required`).
  - Do not re-pin the 9 golden digests unless the decision bytes change again.
  - Do not reintroduce `_editor_placed_counts` short-circuiting `_count_attested` (Flaw 2).


## Phase 2, attempt 1, slice 2a: the Claude count route (opus-count-routes, 2026-10-14)

### Fail-closed allowlist invariants (slice 2a)

- **INV-5 (label, CR6):** a Claude call is ledger role `count` exactly when its label is `primary_count_route` (`escalation_label_admitted`). The pairing is refused before reservation in `ClaudeStageClient.complete`, in `ClaudeEscalationController.complete` and in `ClaudeCallLedger.settle`. Neither decision-236 trigger routes the count role (`per_request`, `window_route`).
- **INV-6 (model):** the client, escalation and count models are each in `claude.approved_model_ids` and priced; the count model equals `claude.model_id`; a claude counter needs escalation with `roles.count` (cap: the shared escalation budget); `roles.count` with no claude counter is refused.
- **INV-7 (paid batch, Flaw 4):** the runner prices every trial from its own rendered request and runs only if `escalation_batch_capacity` admits the whole batch (day calls left >= calls, no API-error stop, USD guard at the summed worst case). Each reservation checks again. A refused call raises `ClaudeCountBudgetRefusedError` (a `CountRouteStopError`), and the run ends with no report.
- **INV-8 (attest scope):** `use: attest` loads only for routes in `COUNT_ATTEST_READER_ROUTES = {vlm}`; route `claude` is qualify-only until its production reader lands.

### Research evidence (slice 2a)

| Question | Source (file plus commit) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Can the preflight reuse the reservation rules? | `claude_call_ledger.py` `reserve_escalation` at `a2881068` (lines 380-454) | raw | Day count and error stop are single SQL counts over `_SPEND_STATES` / `_ERROR_HELD_STATES` in the rolling window; `escalation_batch_capacity` runs the same queries in one transaction, plus `_usd_spends` and `evaluate_usd` with the summed worst case | source-verified |
| Where does each call's worst case come from? | `claude_client.py` `prepare` (545-662), `claude_usd_budget.worst_case_cost` (182) | raw | `prepare` renders and bounds the exact request (`input_tokens_upper_bound`) with no credential or I/O; worst case = bound + `max_output_tokens` at the price row | source-verified |
| How does a budget refusal surface? | `claude_client.py` 817-829; `test_the_reader_raises_the_budget_stop_with_its_code` | raw plus experiment | `PlannerProviderError` with `escalation_failure_code` BUDGET_EXHAUSTED / USD_BUDGET_EXHAUSTED, chained under `VisualVerifierError`; `budget_refusal` walks the chain | experiment (CPU double) |
| Claude provenance revision | `verification_contracts.py` 504-510; `claude_runtime.verified_claude_runtime_revision` | raw | Claude provenance must bind `anthropic-1.12.1`; the installed SDK is checked before use | source-verified |
| Decision 321 numbers | PM msg (run-only profile, day cap 270, 75 in window, 190 trials) | summary | 270 - 75 = 195 >= 190; tested at the ledger and through the runner | user/PM decision |

### Configuration audit (slice 2a)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Approved Claude models | `claude.approved_model_ids` | tuple, at least 1, Claude id pattern, unique; client and escalation model members | all 6 Claude profiles: `[claude-haiku-5-5]` | `test_approved_model_ids_override_and_refusals` (sonnet approved) | configurable |
| Escalation model | `claude.escalation.model_id` | pattern; approved; equals `claude.model_id` when enabled | `claude-haiku-5-5` | `test_an_approved_escalation_model_override`; refusal-only rows | configurable |
| Count role | `claude.escalation.roles.count.enabled` | StrictBool; exactly when a claude counter exists | `false` everywhere | switch row; `test_a_claude_counter_needs_the_labelled_count_budget`, `test_the_count_role_without_a_claude_counter_is_refused`, `test_every_claude_counter_spends_the_count_budget`, `test_a_count_only_escalation_needs_no_fallback_trigger` | configurable |
| Count model, per-job cap, timeout | `count_verification.claude.*` | equals `claude.model_id` (so approved and priced); cap <= escalation per-job cap | absent | `test_the_count_model_must_be_the_approved_client_model`, slice-1 rows | configurable |
| Day caps for the official run (321) | `claude.escalation.budget.max_calls_per_day`, `max_calls_per_key_per_day` (merged 321/322 fields, no duplicate) | existing | run-only profile copy (runbook 5a) | `test_a_190_call_batch_fits_a_270_day_cap_with_75_spent_and_is_refused_when_short`, `test_the_runner_refuses_a_short_budget_before_the_first_call` | configurable |
| Rolling window | `claude.ledger.escalation_window_seconds` | existing | 86400 | the 190 test advances the clock past it | configurable |
| Runner concurrency | `run --concurrency` | 1..64; required for `vlm`; default 1 for `claude` | runbook 5a | `test_a_local_route_still_names_its_concurrency`, `test_the_script_runs_claude_one_call_at_a_time_after_its_preflight` | configurable (default 1: safety-bound, Flaw 4) |

Retained literals in the changed path:
- **Protocol-bound:**
  - `CLAUDE_COUNT_ROLE` `count` and `CLAUDE_COUNT_TRIGGER` `primary_count_route` (ledger vocabulary);
  - `CLAUDE_COUNT_PROTOCOL` / the route `protocol` `observation_first_v1` (the only typed-count protocol);
  - `CLAUDE_ROUTE_FIELDS` (identity schema);
  - `_ESCALATION_CALL_PREFIXES`;
  - the Claude model-id pattern;
  - `COUNT_ATTEST_READER_ROUTES` (build capability);
  - the refusal labels `api_error_stop` / `day_calls_short`;
  - the runner job id `count-qual.<set12>.<request_id>` (ledger identifier, one job per trial).
- **Safety-bound:** the role/label pairing; the default concurrency 1 for a paid route.
- **Test-only:** 190/270/75, the tight USD credits and the doubles.
- **Defect:** none.

### Handoff (slice 2a; opus-count-routes, 2026-10-14)

**Result:** sub-slice 2a is done. This covers the Claude count route for qualification:
- the approved model list (316(3), replacing the escalation `model_id` Literal);
- the ledger role `count` and label `primary_count_route` (318(1));
- the Claude route identity and reader;
- the Flaw-4 whole-batch preflight, concurrency 1 by default, and stop/exit 2;
- decision 321 shown at the ledger and runner level;
- `use: attest` limited to `vlm` at load.

Decision 318(1) rank-order reading in production jobs is not done (see below). Two other changes:
- Removed two unreachable checks (the claude counter's `allow_cloud` and price-row checks; general validators already enforce both; found by mutant M7).
- PM test_config conflict: the count validator now runs after `require_configured_qwen_profile`, so `vision profile` names the general check first.

**Checks** (`.venv`, `test_slot.py`, `-n 2`, CPU):
- `ruff format --check`: `18 files already formatted`.
- `ruff check`: `All checks passed!`.
- flake8: clean.
- mypy win32/linux: `Success: no issues found in 11 source files`.
- pytest:
  - Claude + count + config files: `13 failed, 2775 passed` (intended changes; tests migrated).
  - 206 further affected files: `6 failed, 15094 passed, 63 skipped, 4 errors`:
    - 2 golden pins re-pinned, pre-change digests in comments;
    - `test_verifier_select` vision-less profile given route `none`;
    - knowledge hash-seed subprocess timeout under load, passed on rerun;
    - the 4 errors are `tests/fixtures/precision_*_probe.py`, collected only because they were passed explicitly.
  - Reruns: focused 6 files `756 passed`; the failed files `261 passed`; the new `tests/unit/test_claude_count_route.py` is included.
- Mutants (scratch copy, focused tests):
  - M1-M6 and M8-M11 killed (10/10).
  - M7 was equivalent (unreachable check), and the check was removed.
  - A first mutant pass was discarded: with xdist `-x` every mutant exited 2 (not classifiable), and a stray command mutated the scratch ledger during M5-M7. The rerun on a fresh copy is the evidence.

**not_run:**
- Full suite: the Ubuntu CI is canonical.
- Live Claude qualification: no network or paid calls.
- Windows/Ubuntu dispatch: PM.

**Labels**
- **Current status:**
  - Slice 2a awaits review.
  - Route `claude` can be qualified by `scripts/count_verifier_qualification.py run --route claude` from a profile with `roles.count` on.
  - No job attests through it yet.
- **What was already done:** everything in Result and the tables above; 6 profiles migrated (`approved_model_ids`, `roles.count: false`); docs updated:
  - configs/README;
  - verification;
  - generation-pipeline;
  - scripts/README;
  - runbook 5a: the Claude run with the run-only 270 profile;
  - implementation-notes.
- **What the next agent must do:**
  - **PM:**
    - build the decision-321 run-only profile (route `claude`, the `claude` sub-block, `roles.count: true`, both day caps 270);
    - reconcile the CLAUDE.md section 10 wording "Claude Haiku 5.5 escalation" with 316(3);
    - consider the lesson (LESSONS_LEARNED is at its budget): with pytest-xdist `-x`, a first failure exits 2, so classify mutants by the summary line, not the exit code.
  - **Slice 2 remainder:**
    - a2: the production Claude reader in correction F4 and generation acceptance, with rank order and the per-job cap `count_verification.claude.max_calls_per_job` (318(1)); a budget refusal becomes an unverified row; then add `claude` to `COUNT_ATTEST_READER_ROUTES`.
    - b: SAM `SAM_CONCEPT_EN_V01`, `sam.concept_timeout_seconds`, the translator identity (318(2)), provenance thresholds 0.2, and the sam reader and runner.
    - c: the agreement combine with `independence_scope`.
    - d: the `vlm`/`claude` method-B source counters (317(3)).
- **What must not be repeated:**
  - Do not reintroduce the count-specific `allow_cloud` and price-row checks (unreachable, M7).
  - Do not re-pin dev/H200 digests again unless profile bytes change.
  - Do not run mutants with xdist `-x` and exit-code classification.

## Phase 2, attempt 1, slice 2 remainder (PM msg 6; opus-count-routes; working notes)

Sub-slices, in order, each recorded here when done:

- **2b (item 1) Claude reader in correction F4.**
  - Per-role job cap (`count_verification.claude.max_calls_per_job`) checked inside the ledger reservation.
  - `admits` and `verified_route` for `claude`; `COUNT_ATTEST_READER_ROUTES` gains `claude`.
  - The coordinator reads each COUNT row (total, or relative under method B) with one labelled call per row, routes in order, and checks the per-job cap. A budget refusal gives an unverified result with `count_route_claude_budget_refused`.
  - Not measured, so never attested under `claude`: T2 removals, rows bound to several entities, and generation (no SOURCE image).
- **2c (item 2) SAM route.**
  - English concept (`SAM_CONCEPT_EN_V01`, `concept_timeout_seconds`, translator identity).
  - SamProvenance `0.2` thresholds as profile values.
  - The sam reader and runner.
- **2d (item 3) Agreement.**
- **2e (item 4) vlm/claude source counters.**

- **2b: done** (handoff below). 2c-2e not started.

### Fail-closed allowlist invariants (slice 2b)

- **INV-9 (claude attest):** under route `claude`, a passing correction result attests F4 only when every COUNT row of its stored plan is read. Each row is a total or a method-B relative, bound to exactly one ENTITY, read by one labelled call in the `trial_request` shape. The request id is `route_request_id(job, editor route, retained candidate, row)`. The report answers that request's `observation_prompt` for the retained candidate and the verified source, live and trusted, with one SATISFIED `count` check. `attested_match` or `relative_attested` must hold, and the bound `claude` qualification must admit the reading. A refusal reason, a missing, duplicated or extra reading, or any other doubt keeps G17.
- **INV-10 (no wasted call):** no call is made in any of these cases:
  - the result could not attest (`_final_count_plan` is `None`);
  - a T2 removal or a multi-entity row is present (`count_route_row_unmeasured`);
  - the job's stored `policy.allow_cloud` is not true (`count_route_cloud_forbidden`);
  - the job's count calls left cannot read every row (`count_route_claude_budget_refused`).
- **INV-11 (per-job cap):** `count_verification.claude.max_calls_per_job` is checked inside the same ledger transaction as the escalation caps (`role_cap`).
- **INV-12 (scope, 309):** generation rows never attest under `claude`, because no claude qualification admits a generation verifier's reading.

### Research evidence (slice 2b)

| Question | Source (file plus commit) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Is the production request the qualified one? | `count_qualification.trial_request` (1023-1068), `visual_verifier.observation_prompt` (1362) | raw | Production builds the request with `trial_request`; the report's `prompt_sha256` is `observation_prompt(request).prompt_sha256` | source-verified |
| Do planner ids enter the prompt? | `observation_prompt` | raw | No; they only derive the provenance relation (`verification_contracts` 457-555) | source-verified |
| Where do the source and `allow_cloud` come from? | `correction_runtime.load_request_assets` (325-409) | raw | One REQUEST (0.5 or 0.6 schema) and one SOURCE_IMAGE per job; `stored_route_inputs` follows the same rules | source-verified |
| Does load bind the report to the route? | `count_qualification.verified_route` (1338) | experiment | A vlm report under route `claude` is refused at load by name | experiment (CPU) |
| Raw evidence lifetime | `visual_composition.VisualEvidenceStore` (247-265) | raw | In-memory per process; `register` refuses a duplicate request id (so ids bind the editor route) | source-verified |

### Configuration audit (slice 2b)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Claude count calls per job | `count_verification.claude.max_calls_per_job` | slice 2a (int, <= escalation per-job cap); enforced in the ledger `role_cap` and the reader pre-check | run-only profile (PM) | `test_the_reader_binds_the_profiles_count_cap` (1), `test_too_few_job_calls_left_refuse_before_any_call`, `test_the_count_cap_holds_per_job_and_role_inside_the_reservation` (2) | configurable |
| Attest through claude | `count_verification.route: claude`, `use: attest` | the bound report must be of route kind claude (load) | none committed (qualify_only everywhere) | `test_route_claude_attests_only_on_its_own_routes_report`, `test_production_builds_no_reader_unless_claude_attests`, `test_production_composes_the_claude_reader_or_refuses_by_name` | configurable |
| Cloud permission per job | stored request `policy.allow_cloud` | StrictBool in the request contract | per request | `test_a_job_that_forbids_the_cloud_makes_no_call`, `test_stored_inputs_read_the_jobs_source_and_cloud_policy` | configurable |
| Relative rows | `count_verification.relative_count.method` | slice 1 | `sam_cross_check` | `test_a_method_b_relative_row_reads_with_the_stored_sam_count` | configurable |
| Deadline | none: the reading uses the client's own timeout (`count_verification.claude.timeout_seconds`) | slice 2a | absent | not separately tested (residual) | configurable |

Retained literals in the changed path:
- **Protocol-bound:**
  - the four `count_route_*` reasons;
  - the `count-route.` request-id prefix with its 40-hex digest (ledger and evidence identifier);
  - `VERIFIER_CALL_ROUTES` `{vlm, claude}`;
  - `COUNT_ATTEST_READER_ROUTES` `{vlm, claude}` (build capability).
- **Test-only:** the decodable 4x3 PNGs; the `Counter`/`Tampering` doubles; caps 1 and 2.
- **Defect:** none.

### Handoff (slice 2b; opus-count-routes, 2026-10-14)

**Result:** sub-slice 2b (PM item 1) is done.
- The Claude count reader runs in production correction F4:
  - rank order: one call per row, in plan order;
  - the per-job cap from the profile is checked atomically in the ledger;
  - every call is labelled `count`/`primary_count_route`;
  - a refusal gives an unverified result (G17) with a closed reason.
- `claude` joins `COUNT_ATTEST_READER_ROUTES`.
- Never attested under `claude` (309): T2 removals, multi-entity rows, generation.
- Items 2-4 (SAM route, agreement, source counters) are **not started**: stopped at a coherent sub-slice, as the PM allowed, to keep context.

**Changed:**
- Source:
  - `claude_call_ledger` (`role_cap`, `escalation_role_calls`);
  - `claude_client`, `claude_escalation`, `claude_visual_transport` (cap plumbing);
  - `claude_count_route` (`max_calls_per_job`, `verify_for_job`, `claude_count_cap`);
  - `count_qualification` (`VERIFIER_CALL_ROUTES`; `verified_route` reader identity);
  - new `count_route_reading.py`;
  - `candidate_coordinator` (`_final_count_plan`, `_verifier_checks_attest` (vlm logic unchanged), `_route_readings_attest`, `_must_keep_held`, `_read_count_route`, `count_reader`);
  - `correction_production` (`_count_route_reader`);
  - `config` (attest scope).
- Tests:
  - new `test_claude_count_attestation.py` (35 tests);
  - `test_claude_count_route.py` (+4 functions);
  - `test_count_routes.py` (claude refusal row replaced; generation never attests under claude);
  - `test_count_attestation.py` (claude row moved);
  - `test_correction_production.py` (its doubles gain `count_verification=None`).
- Docs: `docs/verification.md`, `configs/README.md`, `implementation-notes.md`.

**Checks** (`.venv`, `test_slot.py`, `-n 2`, CPU; import origin = worktree `src`):
- `ruff format --check`: `15 files already formatted`.
- `ruff check`: `All checks passed!`.
- flake8: exit 0.
- mypy win32/linux: `Success: no issues found in 10 source files`.
- pytest:
  - 10 coordinator/count/claude files: `1 failed, 1052 passed` (the failure was a new test's wrong expectation, fixed);
  - 34 related files: `2615 passed`;
  - `test_correction_production.py`: `80 passed` (after the doubles fix).
- Mutants (scratch copy, focused tests, no `-x`):
- M1 (role cap `>=` to `>`), M2 (request-id binding dropped), M3 (prompt-hash binding dropped), M4 (pre-check `>` to `>=`), M5 (cloud check off), M6 (reader requirement off), M7 (multi-entity rows read), M8 (refusal reason dropped) and M10 (reading coverage unchecked): killed.
  - M9 (stored request's source unchecked) first survived. Added `test_stored_inputs_refuse_a_request_naming_another_source`; on rerun M9 was killed (10/10).

**not_run:**
- Full suite: the Ubuntu CI is canonical.
- Live Claude reading: no network or paid calls.
- Windows/Ubuntu dispatch: PM.
- Concurrency test of the role cap across processes: the cap uses the existing reservation transaction, whose cross-process test is `test_claude_escalation`'s; it was not rerun for the new branch.

**Residual:**
- Raw Claude count evidence is in-memory only, and the readings are not persisted as a job artifact; the disposition keeps only the reason codes.
- No separate per-reading deadline beyond the client timeout.

**Labels**
- **Current status:** 2b awaits review. A job attests through `claude` only with a profile that binds a claude-route report (none committed).
- **What was already done:** the Result, the tables above, the docs listed.
- **What the next agent must do:**
  - 2c: SAM `SAM_CONCEPT_EN_V01`, `concept_timeout_seconds`, translator identity bound in evidence, `SamProvenance` 0.2 thresholds as profile values; the sam reader and runner.
  - 2d: agreement (`equal_typed_total_v1`, sam+vlm may attest non-English, disagreement gives unverified `count_route_disagreement`).
  - 2e: vlm/claude method-B source counters (317).
  - PM: the run-only Haiku profile (day cap 270), the CLAUDE.md/AGENTS.md section 10 wording, the lessons entry.
- **What must not be repeated:**
  - Do not reintroduce a single-call multi-row Claude count request (unmeasured shape).
  - Do not drop the editor route from `route_request_id` (equal candidate bytes from two routes would collide in the ledger and evidence store).

## Phase 2, attempt 1: slice 2a review fixes (PM msg 7; opus-count-routes; working notes)

Reviews: [R3_COUNT_ROUTES_2A_REVIEW_GEMINI.md](R3_COUNT_ROUTES_2A_REVIEW_GEMINI.md) (F-01 P2, F-02 P3) and [R3_COUNT_ROUTES_2A_REVIEW_CLAUDE.md](R3_COUNT_ROUTES_2A_REVIEW_CLAUDE.md) (F1 P2, N1-N2 P3, N3 = 321(2) pin).

Progress (working notes):
- F-01 / N3 (321(2)): `claude.sdk_max_retries` is a StrictInt >= 0 profile value. `ClaudeUsdCall.attempts = 1 + retries`. Every call cap in the ledger (evaluation total and role caps, escalation rolling day, per job, per role) weighs the admitted attempts; the spend table gains the additive `attempts` column (default 1). USD: worst case x attempts; a settled call adds `retry_reserve_cost`. `escalation_batch_capacity.calls` is the sum of attempts. Config refuses an escalation per-job cap or `count_verification.claude.max_calls_per_job` below `attempts_per_call`. The production reader pre-check weighs rows x attempts (sibling).
- F-02: no code change; the budget validator keeps per day <= per key; test added.
- F1: `route_refusal` maps any `ClaudeLedgerError` in the cause chain to `ledger_refused` (a budget-class stop) and a `ClaudeSetupError`/`SecretLoadError` to `ClaudeCountSetupRefusedError` (also a run stop; production: `call_failed`). The runner job id carries a per-run `secrets.token_hex(6)` id, which is printed in the preflight record.
- N1: legacy pre-guard escalation rows are priced at the largest single worst case of the batch. N2: the script returns exit 2 (refused) on `ClaudeLedgerError`.
- Tests: `test_claude_retry_reservation.py` (new); updated `test_claude_client`, `test_claude_config`, `test_claude_usd_all_calls`, `test_claude_count_attestation`. Next: F1/N2 tests in `test_claude_count_route.py`, focused runs, lint, mutants, docs, then part B (2c-2e).

### Fail-closed allowlist invariants (review fixes)

- A logical Claude call is admitted only with `attempts = 1 + claude.sdk_max_retries` fitting every call cap, and `attempts` worst cases fitting the USD guard. Only `ClaudeStageClient.usd_call` (profile value) and the ledger's stored admission row (stored value) build a `ClaudeUsdCall`.
- A Claude count call ends in exactly one of: a reading; a budget-class stop (`ClaudeCountBudgetRefusedError`: a budget code or `ledger_refused`); a setup stop (`ClaudeCountSetupRefusedError`); or a provider failure (`VisualVerifierError`). Only the provider failure becomes a `call_failed` row; both stops end the run with no report.

### Research evidence (review fixes)

| Question | Source | Finding |
|---|---|---|
| Does the SDK retry invisibly? | `anthropic` 1.12.1 `_base_client` (read in R3-CLAUDE-PROVIDER, N069) | `max_retries` retries 408/409/429/5xx and connection errors inside one `create` call. The caller sees one response, whose usage is the last attempt's. |
| Is the per-key cap ever binding below the host cap? | `ClaudeEscalationBudget` validator (`claude_settings.py`) | `max_calls_per_day <= max_calls_per_key_per_day` is enforced at load (F-02). |
| Where is a reused call id refused? | `reserve_escalation` existing-row check; `VisualVerifier` wraps it `from error` | The cause chain keeps the `ClaudeLedgerError`, so `route_refusal` can classify it. |

### Configuration audit (review fixes)

| Setting | Class | Validation | Profiles | Non-default test |
|---|---|---|---|---|
| `claude.sdk_max_retries` | configurable (was a `Literal[0]` pin, decision 315) | StrictInt >= 0, required | 0 in every committed Claude profile | `test_sdk_retries_are_a_profile_value_reserved_per_call[1,3]`; `test_official_client_..._takes_the_profile_retries[1,2]`; `test_one_logical_call_reserves_its_retries_through_the_real_reader` (2) |
| `claude.escalation.budget.max_calls_per_job` coherence | configurable | refused below `attempts_per_call` | 3 | `test_a_per_job_cap_below_one_call_with_its_retries_is_refused` |
| `count_verification.claude.max_calls_per_job` coherence | configurable | refused below `attempts_per_call` | none committed (run-only profile) | `test_a_count_cap_below_one_call_with_its_retries_is_refused` |

Retained literals in the changed path:
- `LEDGER_REFUSED = "ledger_refused"` and the internal `"setup"` label of `route_refusal`: protocol-bound closed labels.
- `_WEIGHT`, `_WEIGHTED_JOIN`: protocol-bound SQL.
- `attempts INTEGER NOT NULL DEFAULT 1`: artifact-bound (rows written before the column were one attempt).
- `ClaudeUsdCall.attempts = 1` default: protocol-bound. A legacy row and test calls use it; no production constructor omits it (inventory: `claude_client.py:552`, `claude_call_ledger.py:605`).
- `secrets.token_hex(6)` run id: protocol-bound. It is ledger identifier entropy (48 bits), well inside `_IDENTIFIER`'s 256 characters.

## Phase 2, attempt 1: slice 2c SAM route reader + runner (PM PRIORITY; opus-count-routes; working notes)

Status (in progress): review-fix code done and tested earlier (M3/M4 replay pending). SAM code written:
`sam_count_route.py` (new), `sam3_contracts.py` (contract 0.2 + `SamThresholds`), `sam3_adapter.py`,
`sam3_client.py` (version check), `count_claims.numeral_free_noun`, `config.py`
(`count_verification.sam.concept_timeout_seconds`, explicit thresholds, qwen translator),
`count_qualification.py` (`run_sam_qualification`, sam rows, sam route identity), script `--route sam`.
Tests: `tests/unit/test_sam_count_route.py`; `_longest_row` gains `sam`.
Next: run focused tests, lint, mutants, docs (prompts/README registry row, configs/README, runbook 5a,
implementation-notes deviation: thresholds in `SamResponse.thresholds` not `SamProvenance`), handoff.
Afterwards: agreement (2d), source counters (2e), SAM production reader (attest).

### Fail-closed allowlist invariants (slice 2c)

- SAM is queried only with a phrase `concept_phrase` accepts: the verbatim ENTITY of a claim read in exactly `{en}`, or the qwen verification VLM's reply. Every other outcome is a refusal (`sam_concept_vlm_failed`, `_reply_invalid`, `_unavailable`, `_phrase_refused`) with no SAM query.
- A SAM count is a reading only for `detected` with <= `max_count` distinct candidates, or `not_detected`, from a contract-0.2 response whose provenance, thresholds and version equal the qualified identity. Anything else gives no reading; a failed, late, mismatched or foreign response is a failed row.
- The observation is the application's own (`observe_count` + `count_check_status`); the report validator recomputes it from the stored compact reading (`_sam_row_consistent`).

### Research evidence (slice 2c)

| Question | Source | Finding | Class |
|---|---|---|---|
| Thresholds the server applied | `sam3_adapter.py` (post-processing config), `sam3_service.py` `/v1/segment` | The service parses `SamRequest` (accepts 0.2); the adapter reports thresholds for a 0.2 request; the client cannot see an external server's config. | code inspection |
| Client call for the concept | `qwen_client.QwenClient.request_validated` (632-706) | `images=()` allowed; `timeout_seconds` caps below the client timeout; a validation failure raises `QwenClientError` with `raw_responses`; `prompt.stage` only labels the raw response. | code inspection |
| Managed VLM lifecycle | `managed_qwen_client_pool_from_settings`, `ManagedQwenClientPool.lease/stop` | The pool starts no process until leased; the script stops it on context exit. | code inspection |
| SAM executor | `correction_production._support_preview_executor`, `_sam_client` | One HTTP client per request to `segmentation.base_url`; needs a running `sam3-serve`. | code inspection |
| Claim language sets | `count_claims.claim_languages` probe | "3 cups" reads in 9 spaced grammars; "three cups", "add one more cups" read in `{en}`; `attested_total("2 cốc")` is None. | experiment (CPU) |

### Configuration audit (slice 2c)

| Item | Value source | Validated | Example/profile | Non-default override test |
|---|---|---|---|---|
| `count_verification.sam.concept_timeout_seconds` | profile, exactly on a reading SAM counter | `StrictFloat` (0, 600]; required/refused by route | runbook 5a run-only copy (30.0 in tests) | `test_the_concept_timeout_belongs_exactly_to_a_reading_sam_route`; `test_count_routes` rows |
| `count_verification.sam.max_count`, `timeout_seconds` | profile | 1..127; (0, 600] | 8 GB profile 127 / 300.0 | 32 / 60.0 in `test_sam_count_route` |
| `segmentation.instance_threshold`, `mask_threshold` | profile, stated explicitly on a reading SAM route | [0, 1]; explicit-field check | 8 GB profile 0.5 / 0.5 | 0.4 / 0.6 identity tests; missing field refused |
| Translator | `verification` provider (qwen only), `vision` route fields, verification request parameters | config validator; route identity | 8 GB profile qwen | provider change refused; `image_min_tokens` 512 changes the route |
| `--concurrency` | CLI, required for route sam | 1..64 | runbook: at most `segmentation.max_concurrent_requests` | script test uses 2 |

Retained literals (slice 2c): `SAM_COUNT_RULE`, `SAM_CONCEPT_REVISION`, `SAM_CONCEPT_SCHEMA`, `"sam-count-v1"`, contract `"0.2"` (protocol-bound); `CONCEPT_MAX_TOKENS` 5 and `CONCEPT_MAX_CHARACTERS` 64 (protocol-bound, design 4a phrase limits); `SAM_COUNT_QUERY_MAX` 127, request query max 64, request timeout 600 (protocol-bound, `SamQuery`/`SamRequest` wire limits); `_CONCEPT_REPLY_MAX` 256 (protocol-bound parser limit); `ROW_FIXED_BYTES` 2048 (artifact-bound report size bound); translator `"qwen"` (protocol-bound: the only client implementing the text call, decisions 316(5), 318); `secrets.token_hex(6)` (protocol-bound id width); test values 0.4, 0.6, 32, 60.0, 30.0 (test-only). No defect.

### Handoff (slice 2a review fixes + slice 2c SAM runner; opus-count-routes, 2026-10-14)

**Current status:** ready for PM commit. The working tree holds both the slice 2a review fixes (Gemini F-01/F-02, Opus F1/N1/N2) and slice 2c (SAM route qualification runner). No git writes were made.

**What was already done**
- Review fixes: retries reserved per call (`attempts = 1 + sdk_max_retries` on every call cap and USD worst case; the settled call keeps the retry reserve); a ledger refusal or setup failure stops the run (never a `call_failed` row); a per-run `run_id` in runner job ids; a legacy pre-guard row priced at the dearest single call; `ClaudeLedgerError` exits 2. F-02 needed no code (the validator keeps per day <= per key; a test proves it).
- Slice 2c: `sam_count_route.py` (English concept, rule `sam_count_v1`, application reading); SAM contract 0.2 (`SamResponse.thresholds`); `run_sam_qualification` (VLM concept phase, then one SAM request per image on a worker pool); `--route sam` in the script; config (`concept_timeout_seconds`, explicit thresholds, qwen translator); route identity with thresholds, `max_count`, attention backend and translator.
- Slice 2b residue fixed: the evidence-scope manifests and `tests/fixtures/r3_depth_inventory.json`.
- Docs: runbook 5a (SAM route run), `configs/README.md` (`.sam` row), `prompts/README.md` (`SAM_CONCEPT_EN_V01`), `implementation-notes.md` (both sections), this task file.

**Checks (actual)**
- Focused pytest via `test_slot.py`, `-n 2`: 27 files `1700 passed, 23 failed` (failures were `test_count_routes` fixtures lacking `concept_timeout_seconds`, `test_support_preview_attempt2` new response field, and the pre-existing scope manifests); after fixes, the 3 files `265 passed`; 31 more dependent files `2960 passed, 15 skipped, 1 failed` (the pre-existing depth inventory), then `test_json_depth.py` `149 passed`; after formatting, 6 core files `494 passed`. `test_sam_count_route.py`: 75 tests.
- `ruff format --check` on the 28 changed Python files: `28 files already formatted`. `ruff check`: `All checks passed!`. flake8: exit 0. mypy `--strict` on win32 and linux (17 changed src files, then the script): `Success: no issues found`.
- Mutants (scratch copy, focused tests, `-n 2`): M3 role cap unweighted and M4 evaluation total unweighted (replays of the review-fix survivors after the strengthened tests): killed. Slice 2c: S1 verbatim for any English reading, S2 over-limit at max_count, S3 thresholds unchecked, S4 asks max_count candidates, S5 invalid reply is a failed call, S6 provenance mismatch is a reading, S7 stored sam reading not recomputed, S8 thresholds may default, S9 numeral phrase admitted, S10 client accepts another contract: all killed. Result 12/12 killed; earlier review-fix set M1-M15 13/15 killed before the replays, 15/15 after.

**What the next agent must do**
- PM: commit; run `--route sam` on the laptop GPU per runbook 5a (start `sam3-serve` first; `--concurrency` at most `segmentation.max_concurrent_requests`).
- Then this agent: 2d agreement, 2e vlm/claude source counters (317), and the production sam reader (`use: attest`).
- PM decision pending user review: thresholds in `SamResponse.thresholds` (contract 0.2) instead of `SamProvenance` (keeps stored support digests and reuse keys unchanged).

**What must not be repeated**
- Do not rerun the focused suites above on the same bytes; the Ubuntu CI of the push is canonical.
- Do not use Vietnamese exact totals as qualification claims ("2 cốc" reads as no total today).

**not_run:** full suite (worktree rule; CI canonical); live GPU SAM/VLM run (CPU-only agent; PM runs it); Hypothesis `explore` profile (reviewer's job); Windows/Ubuntu CI dispatch (PM).

## Phase 2, attempt 1: SAM worker code-origin fix (PM PRIORITY 2; opus-count-routes; working notes)

- Root cause (code inspection + evidence): a parent server importing worktree `src` (PYTHONPATH) spawned `sam3_worker` children with no PYTHONPATH, so they imported the venv's editable install (main checkout `src`, contract `0.1` only). `parse_batch` refused every `0.2` request -> `WorkerProtocolError` -> error frame `runtime_failed`, nothing logged (worker logs 0 bytes). The smoke sent `0.1`, so it passed. Bug class: parent/child code-origin mismatch.
- Fix: `sam3_process.worker_package_root()` -> child `PYTHONPATH` and launch field `package_root`; the worker refuses another origin (`WorkerSetupError`, `setup_required`); the worker prints `sam3_worker_failed code=.. error=Class[:code][<-Cause]` to its owned log and sends `diagnostic` in the error frame (`check_diagnostic`); the server logs `sam3_segment_failed code=.. error=.. worker=..` (class/code names only).
- Sibling (not changed, report to PM): `editor_process` sets child `PYTHONPATH=<root>/src` and `editor_worker` requires its file under `<root>/src`, so a worktree parent with the main root silently runs main code there too.
- Agreement sub-slice (route identity with `independence_scope`, `combine_agreement`, `read_member_report`, script `combine`) is parked untested at `.tmp/count-routes-5/agreement/` (full copies of `src/image_correction/count_qualification.py` and `scripts/count_verifier_qualification.py`); the tree holds the HEAD versions so this fix commits alone.

### Research evidence (code-origin fix)

| Question | Source | Kind | Finding |
|---|---|---|---|
| Which code does the child import? | `.venv/Lib/site-packages/__editable__.image_correction_pipeline-0.1.0.pth` -> main `src`; main `sam3_contracts.py` `schema_version: Literal["0.1"]` | code inspection | without `PYTHONPATH`, the child reads contract 0.1 only |
| Does `PYTHONPATH` win over the editable `.pth`? | Python docs, `sys.path` initialization and `site` (`.pth` lines are appended after `PYTHONPATH` entries) | documented, plus a real child in `test_fixed_production_command...` | yes |
| Where do server warnings go? | Python `logging.lastResort` (WARNING+ to stderr when no handler is set); uvicorn's default config keeps existing loggers | documented | the `sam3_segment_failed` line reaches the server terminal |
| Why empty worker logs? | `sam3_worker._run_generation` `except Exception` wrote only the frame | code inspection | fixed: the named line goes to the owned log |

### Configuration audit (code-origin fix)

| Item | Value / source | Class | Test |
|---|---|---|---|
| Child `PYTHONPATH`, launch `package_root` | the parent's import origin (`worker_package_root()`), not a user choice | safety-bound (code identity) | `test_environment_is_offline...`, `test_fixed_production_command...` (real child import), `test_child_refuses_another_package_origin...` |
| Diagnostic form `Class[:code][<-Cause]`, names <= 64 chars | wire grammar, no payload | protocol-bound | `test_failure_diagnostic_names_only...` |
| `unnamed` fallback | wire constant | protocol-bound | same |
| Log line formats `sam3_worker_failed`, `sam3_segment_failed` | operator log text | protocol-bound | `test_child_refuses...`, `test_worker_failure_is_logged...` |
| Test bounds (`MAX_COUNT` 127, 16 queries, batch 2) | the live profile's values | test-only | chain test |

No new user or deployment setting; `None` configuration impact otherwise (no model, path, device or budget changed).

### Handoff (SAM worker code-origin fix; opus-count-routes, 2026-10-14)

**Current status:** fixed and tested on CPU; live rerun is the PM's.
**What was already done:** root cause, class fix, server/worker diagnostics, tests, docs (`docs/sam3-transformers.md`, runbook 5a, implementation-notes).
**What the next agent must do:** rerun the SAM route live (command in the reply); decide the editor sibling; resume the agreement sub-slice from `.tmp/count-routes-5/agreement/`.
**What must not be repeated:** the request contract path is proven on CPU (`test_sam3_count_request_path.py`); do not re-derive it.

- Checks: focused `test_sam3_worker`, `test_sam3_count_request_path` (new), `test_sam3_process`, `test_sam3_service`, `test_sam3_adapter`, `test_sam3_client`, `test_sam3_smoke`, `test_sam_count_route` with `-n 2`: 232 passed; after formatting, the first three: 70 passed. `ruff format --check`: "9 files already formatted"; `ruff check`: "All checks passed!"; flake8 0; mypy `src/image_correction` win32 and linux: "Success: no issues found in 286 source files".
- Mutants (scratch copy, `test_sam3_worker` + `test_sam3_count_request_path` + `test_sam3_process`, `-n 2`, baseline 70 passed): M1 origin unchecked, M2 child PYTHONPATH not pinned, M3 launch names the project root, M4 frame diagnostic not required, M5 diagnostic drops cause, M6 adapter failure not logged, M7 any diagnostic accepted, M8 worker log line removed: 8/8 killed.
- not_run: full suite (worktree rule); live GPU run (PM); Hypothesis explore (reviewer); CI (PM).

## Phase 2, attempt 1: process-origin sweep + agreement route (PM msg after af2e1a6f; opus-count-routes)

### Fail-closed allowlist invariants

- Process origin: a project-Python child runs only when it imports from the package root its parent named (`IMAGE_CORRECTION_PARENT_PACKAGE_ROOT`); a missing or different root is refused before any work. Only `python -m image_correction` (also run by people directly) skips the check when no root is named.
- Agreement: a row attests only when both members are SATISFIED with clean typed equal readings (equal SOURCE for relative); the report combines exactly one report per configured member, each equal to its configured identity, set, thresholds and digest.

### Sweep record (bug class: parent and child run different code)

| Launcher (env builder) | Child entry | Before | Now |
|---|---|---|---|
| `sam3_process` | `sam3_worker` | fixed in af2e1a6f (launch `package_root`) | + shared env helper |
| `editor_process.project_editor_environment` | `editor_worker` | `PYTHONPATH=<root>/src`; child required `<root>/src` | parent root; `require_parent_origin` (`setup_required`) |
| `editor_smoke`, `flux2_smoke`, `flux2_reference_smoke`, `flux2_private_http`, `qwen21_qualification`, `images_edit_qualification` (all via the editor env) | their `--*child` mains, `owned_service_diagnostics` | `<root>/src` (images_edit: parent root) | parent root; `child_origin_refusal` |
| `wp8_live_process` | `python -m image_correction` (serve CLIs) | `<root>/src` | parent root; CLI checks when named |
| `qwen21_acquisition` | its `--child` | no `PYTHONPATH` (editable install) | parent root; `child_origin_refusal` |
| `linux_process_ownership` | guardian main, then the worker | parent root, unchecked | + variable; guardian `require_parent_origin` |
| `b3_cluster_smoke` | `--serve-child` | parent root + exact `PYTHONPATH` check | shared env helper; check kept |
| `vast_remote` | `vast_host` over SSH | remote checkout | out of class (another machine) |
| VLM `qwen_service`, `llama_build`, DINO/embedding/qwen smokes, `resource_envelope`, `secrets`, `knowledge_curator_pin` | `llama-server`, cmake, `nvidia-smi`, PowerShell | native | out of class (no project Python) |

DINO, embedding and knowledge servers run in-process (no project child).

### Research evidence

| Question | Source | Kind | Finding |
|---|---|---|---|
| Which children run project Python? | `rg '"-m",\s*"image_correction'` and every `subprocess`/`spawn_project_python` site in `src` | code inspection | table above |
| Do the served scopes hash the new module? | `test_evidence_hash_scopes` closure tests | test | yes: 5 scopes needed `process_origin.py` (added) |
| Is the agreement lineage rule reachable? | `vlm_route_identity` (qwen only), design 2/CR7 | code inspection | holds by construction |

### Configuration audit

| Item | Value / source | Class | Test |
|---|---|---|---|
| `IMAGE_CORRECTION_PARENT_PACKAGE_ROOT`, child `PYTHONPATH` | the parent's import root | safety-bound (code identity) | `test_process_origin.py` (unit, real child, sweep guards) |
| `process_origin_refused:` line, exit 2 | child refusal form | protocol-bound | `test_refusal_is_exit_two_with_one_named_line` |
| `AGREEMENT_RULE`, `AGREEMENT_KIND_REVISIONS`, `AGREEMENT_MEMBER_FAILED` | rule and code names | protocol-bound | `test_agreement_count_route.py` |
| `ROW_FIXED_BYTES` 6144 | longest row with two member readings | protocol-bound | `test_the_row_byte_bound_covers_the_longest_row` |
| `count_verification.agreement.members` | existing profile field (R-255) | configurable | identity tests (`sam+vlm`, `sam+claude`) |
| Combined `concurrency` = max of members | report field | artifact-bound | combine test |

Configuration impact: no new user or deployment setting.

### PM lessons (LESSONS_LEARNED is at budget; for the PM to archive and add)

- Symptom: a worktree server failed every SAM request with HTTP 500 while the smoke passed. Root cause: its child processes imported the venv's editable checkout, not the parent's tree, and the contract differed. Prevention: every project-Python child gets `process_origin.child_origin_environment()` and its entry point refuses another origin; a live run states one source tree for every process it starts; `test_process_origin.py` guards new launchers.
- Symptom: a failing child left empty logs. Prevention: every child failure path writes one named line (class and code, no payload) before its error frame.
- Symptom: `--build-set` and `digest` refused every non-English claim after the language tables landed, while every test passed. Root cause: `tests/conftest.py` configures the language root for the whole process, so no test saw an entry point that never configured it. Prevention: every entry point that reads claims without loading a profile calls `configure_language_data_root(<project root>)`, and one test per entry point starts from a cleared root.

### Checks (sweep + agreement)

- Affected-files run (77 files, before the late test fixes): 78 failed, 5163 passed. Rerunning the 32 failing files on the current tree versus a HEAD (af2e1a6f) copy showed 13 failures caused by the sweep. All are fixed: in-process editor-worker tests now set the parent root instead of patching `__file__`; child-entry tests assert the refusal and then set the root; `images_edit_qualification` pins the origin at its spawn site, not only through the editor env. The 9 files rerun: 632 passed, 3 skipped.
- Pre-existing at HEAD, not from this change: `test_json_depth::test_closed_capability_inventory`, `test_language_tables` (2), `test_b3_correction_setup` (2 errors), `test_b3_cluster_smoke` (1), `test_b3_tls_qualifier` (1), `test_flux2_generation_a2` (1), `test_r3_precision_a2_fix1`/`_followup` (35; fixture `ModuleNotFoundError: tests`, segmentation profile).
- Mutants (scratch copy, focused tests, `-n 2`): P1-P4 (origin) and A1-A10 (agreement), 14/14 killed.

## Decision 325: accepted alternative counts (PM msg; opus-count-routes)

### Fail-closed allowlist invariant (325)

- A claim counts as correct only at counts the user registered or accepted for that image. Each row of an ambiguous case records the counts its claim held at, and reload refuses a row whose record, flags or summary differ from the recomputation.
- A set has one form: a `/1` set without alternatives (digest unchanged) or a `/2` set with them.

### Research evidence (325)

| Question | Source | Kind | Finding |
|---|---|---|---|
| Are the ambiguous images shared by two cases? | `runs/.../filled-v3.csv` rows apples-06/07, birds-06/07 (read only) | evidence | yes: CANDIDATE of `-06` = SOURCE of `-07`, so alternatives are keyed per image |
| Does a plain rebuild keep the registered digest? | in-memory `build_set` on `filled-v3.csv` (nothing written) | experiment | yes: `8061c34d…` = `set.json` |
| Effect on existing readings (preview, not evidence) | `row_flags` of each report row against the /2 trials | experiment | false attestations: E 1→1, claude 4→2, sam-2 6→4 (apples-06.0, birds-06.2) |
| Are `expected_total` changes additive? | `count_observation.expected_total` | code inspection | yes (`source + change`) |

### Configuration audit (325)

| Item | Value / source | Class | Test |
|---|---|---|---|
| `source_alternatives`, `candidate_alternatives` | the user's CSV, per image | configurable (user data, digest-bound) | `test_accepted_alternative_counts.py`, `test_count_set_generation.py` |
| `count-verifier-set/2` (`SET_SCHEMA_ALTERNATIVES`) | schema name | protocol-bound | schema-form refusals |
| `MAX_ALTERNATIVE_COUNTS` 16 | list bound per side | protocol-bound (bounded record, report size) | `at most` refusal |
| `ALTERNATIVE_COLUMNS` | two trailing CSV columns | protocol-bound | header test |
| Row `accepted` | report field | artifact-bound | `ROW_FIXED_BYTES` longest-row test (still ≤ 6144) |

Configuration impact: no new profile setting. The set gains optional user data, and its digest is the profile's existing `set_sha256`.

### Also fixed: entry points without the language root

`generate_count_sets.py` (every mode) and `count_verifier_qualification.py digest` read claims without loading a profile, so they never configured the language tables added in 270cffb5. A real `--build-set` refused every non-English case with `language data root is not configured`. Both now call `configure_language_data_root(<project root>)`. Test fixtures that make a tmp project now copy `configs/languages` there, as in a real root. New test: `test_the_entry_points_read_the_project_language_tables` (fresh-process state).

### Handoff (325 + language root; opus-count-routes, 2026-10-14)

- **Current status:** implemented and checked locally; pending PM review. No commit (the PM commits).
- **What was already done:**
  - Format, scoring, row record, builder columns and docs: `docs/verification.md`, `scripts/README.md`, runbook 5a, `implementation-notes.md`.
  - The read-only real-data rebuild check (table above).
- **Checks:**
  - Count test files: 2300 + 337 + 728 passed across runs. The only failures were `test_the_row_byte_bound_covers_the_longest_row` (fixed: `accepted` added to the longest row) and two digest tests (fixed: tmp root gets the language files).
  - Pre-existing at HEAD: `test_relative_count_method::test_the_coordinator_default_is_the_safe_method`.
  - `ruff format --check` on the 35 changed Python files: `35 files already formatted`. `ruff check`: `All checks passed!`. flake8: no findings.
  - mypy `--platform win32` and `linux` over `src/image_correction` and the two scripts: `Success: no issues found in 289 source files` (both).
- **Mutants** (scratch copy, focused tests, `-n 2`): D1-D10 (325 scoring, format, builder) and D11-D12 (language root): 12/12 killed.
- **What the next agent must do:** the PM adds the CSV columns and rebuilds (command in the reply), registers the new digest, and decides whether readings on the /1 set are rescored by a new no-call tool or rerun.
- **What must not be repeated:** the HEAD-baseline comparison of the broad run (above); the real-data rebuild check.
- **not_run:**
  - Full suite (worktree rule; CI canonical).
  - Live runs (CPU-only agent).
  - Hypothesis `explore` profile (reviewer).
  - CI dispatch (PM).
  - Building the real /2 set: it would write under `runs/` (PM step).
- **Process slip:** one test import was patched through a Python heredoc on stdin, against the LESSONS rule. The edit was verified by the test run.

Original plan:
- Add optional, ascending, distinct per-case `candidate_alternatives` and `source_alternatives` fields. They exclude the primary and stay within 0..`COUNT_VALUE_MAX`. A set carrying them is `count-verifier-set/2`; a /2 set without them is refused, and a /1 set with them is refused, so one set has one canonical form. A /1 set keeps its digest.
- Holding and scoring:
  - Every probe whose claim holds is positive. A claim holds when its expected total, read from an accepted SOURCE count (primary first), is an accepted CANDIDATE count.
  - A relative claim is attested when any accepted SOURCE stands in for SAM.
  - A false attestation is an attested claim that holds at no accepted count.
  - A reading is exact when it is any accepted count.
  - A row of an ambiguous case records `accepted` = the accepted SOURCE and CANDIDATE counts the claim held at (null when it holds at none).
  - `max_count` is taken over the matched counts.
- `generate_count_sets.py --build-set` adds two optional CSV columns, `candidate_alternatives` and `source_alternatives`.

## Decision 326: no-call rescoring (PM PRIORITY; opus-count-routes)

- **Invariant:** a rescored row's reading is byte-equal to its source row's. Its judgement is exactly `row_flags`/`accepted_match` of the new trial. A rescore is refused unless `source_set(new) == report set` by digest, and that relation is re-checked on every load.
- **Research evidence:**

  | Question | Source | Finding |
  |---|---|---|
  | Do readings depend on the set? | `count_qualification._row`, `row_flags` | No. Only the flags and `accepted` depend on the trial; the reading is the call's. |
  | Can a report be rebuilt without validators trusting it? | `CountQualificationReport.validate_evidence` | Yes. Rows, flags, summary and verdict are recomputed from the embedded set on every load. |
  | Frozen route on rebuild | `deep_thaw` (count_qualification) | The route must be thawed (pydantic refuses the frozen mapping). Found by a failing test. |

- **Configuration audit:** no profile setting is added. The new literals, all `protocol-bound` as format fields: `rescored_from` and its path pattern (the same as `qualification.report_path`). The `/1 -> /2 only` rule is `safety-bound` (decision 326 scope). Binding a rescored report is a PM decision pending user review (see the implementation notes).
- **Checks:**
  - `test_count_rescoring.py` (16, incl. 2 Hypothesis properties) and `test_agreement_count_route.py` (20) pass.
  - Count suites: 1335 passed, 14 skipped, 2 failed. One failure was mine (a `stored_count_source` call missing `method`, fixed and rerun: passed). The other is the pre-existing `test_the_coordinator_default_is_the_safe_method`.
  - `ruff format --check` (8 files): `8 files already formatted`. `ruff check`: `All checks passed!`. flake8: clean.
  - mypy win32 and linux: `Success: no issues found in 289 source files`.
- **Mutants R1-R8** (scratch copy, focused tests): 8/8 killed.
- **not_run:** writing real rescored reports (under `runs/`, PM step); full suite (CI); Hypothesis `explore` profile (reviewer).

## Slice 2e + production sam reader (PM msg after c680778d; opus-count-routes; working notes)

PM decisions pending user review (logged here; the PM moves them to STATUS):
- **P1 sam reader at F4:** `SamCountRouteReader` (in `count_route_reading`) reads every row after the job's verification: English concepts first (one VLM context, released on exit), then one SAM request on the CANDIDATE (plus one on the SOURCE for relative rows). Admission: `QualifiedCountRoute.admits_sam` (kind at `sam_count_v1`, 1 <= observed <= the kind's qualified maximum, a measured language set); the reader's SAM identity and translator digest must equal the ones bound at load (`QualifiedCountRoute.sam`).
- **P2 vlm/claude source counter:** design section 1 says "the total request shape on the SOURCE image", but `VisualVerificationRequest` refuses a candidate equal to the source and method B needs M before the edit (F1). So the counter makes one new single-image call, `SOURCE_ENTITY_COUNT_V01` (SOURCE image + the one ENTITY text; strict JSON `{"count": int 0..999 | null}`). The call is not qualified: it can only refuse (M must still equal the route's own M). VLM: the verification Qwen client. Claude: role `count`, trigger `primary_count_route`, the same per-job count cap and ledger budget, own call-id prefix `claude-count-source`; needs the job's `allow_cloud`.
- **P3 records:** `CountSourceRecord` gains `counter` (`vlm`/`claude`) and `counter_identity_sha256`. Both are left out of the dump for SAM, so old records keep their bytes. A record attests only when its counter and identity equal the configured counter's (F1 and F4). Method tokens: `vlm_cross_check` and `claude_cross_check` join `sam_cross_check`.

- **P4 concept copy guard (PM msg; rule `entity_copy_v1`):** profile `count_verification.sam.concept_copy_max_distance` (StrictInt >= 0, present exactly with `concept_timeout_seconds`; enters the route identity as `sam.concept.copy_guard`). Words casefolded, NFKD accents stripped; a phrase word (or the joined phrase) within the distance of an ENTITY word (or the joined entity) is a copy; a word of at most distance+1 letters must be equal. With `en` not among `claim_languages`: the concept is refused (`sam_concept_untranslated`, no SAM query). With `en` among them (every digit claim reads in every spaced grammar, so an English digit claim and a French one look alike without a lexicon): the counts stay, but a 0 never attests (`guarded_counts`). Same rule in the runner, the report validator (old reports without the key load guard-absent; a guarded route identity no longer equals an old report's, so attest needs a new or rescored report) and the coordinator (sam route and agreement member). Residual: a wrong translation that is not a copy (`Kerzen` -> `light bulb`).
- Offline preview (no call; scratch script over the production functions): `runs/count-verifier/count-verifier-r3/copy-guard-preview-sam-2.json` (new file). report-sam-2 and report-sam-v2 each: 25 rows VIOLATED -> UNVERIFIABLE (8 refused untranslated: `tazas`, `huevos`, `coche`, `chaise`, `xe`; 17 copy zeros with `en` possible: `bougies`, `chim`, `ly`, one English `books`), attested and false attestations unchanged (40/6 and 41/4).

### Fail-closed allowlist invariants (slice 2e)

- A vlm/claude SOURCE count is a reference only as a `counted` record of this job, source, row and entity from exactly the configured counter kind and identity digest; every other outcome is a closed status.
- A SAM reading attests only from the qualified SAM identity and translator, a concept of this job, row entity and language set that passes the copy guard, and a clean count judged SATISFIED and admitted; an agreement row needs both members, equal totals.

### Research evidence (slice 2e)

| Question | Source | Finding | Status |
|---|---|---|---|
| Can the verification request carry the SOURCE alone? | `visual_verifier.VisualVerificationRequest` validator | Refuses a candidate equal to the source | code inspection |
| VLM call API | `qwen_client.QwenClient.request_validated`, `QwenClientError.raw_responses` | prompt, images, owner_run_id, validator, expected_schema, timeout_seconds; raw replies on a validation error | code inspection |
| Claude call API and refusals | `claude_escalation.ClaudeEscalationController.complete(request, validator, job_id, trigger, deadline, role_cap)`; `claude_count_route.route_refusal` | Budget codes, `ClaudeLedgerError`, `ClaudeSetupError`/`SecretLoadError` are refusals; anything else a provider failure | code inspection, tests |
| Language sets of foreign claims | `count_claims.claim_languages` probe | Digit claims read in all 9 spaced grammars (with `en`); non-English word totals do not read as exact totals; changes read in their own language | experiment (CPU) |
| Guard yield on real data | `docs/note/R3-sam3-counting-analysis.md`; the preview below | 36/42 bad pairs, 0/95 good (note); 25 rows flip on report-sam-2 | note + offline experiment |

### Configuration audit (slice 2e)

| Setting | Source | Validation | Default / value | Non-default test | Class |
|---|---|---|---|---|---|
| `count_verification.sam.concept_copy_max_distance` | profile, exactly with `concept_timeout_seconds` | `StrictInt` >= 0, no ceiling; pair rule | none in tracked profiles; run-only copies 1 (PM) | `test_the_concept_timeout_belongs_exactly_to_a_reading_sam_route`, `test_every_identity_field_changes_the_route[...distance 2]`, `test_count_routes` (-1, 1.0), `test_the_distance_is_the_profiles` (0, 1, 2) | configurable |
| `relative_count.source_counter: vlm \| claude` under `use: attest` | profile | existing literal; now composed (`source_counter_from_settings`) | tracked profiles `sam` | `test_a_vlm_or_claude_source_counter_attests_with_its_identity`, `test_a_vlm_source_counter_stores_its_record...` | configurable |
| `count_verification.claude.max_calls_per_job`, `.timeout_seconds` (source counter) | profile | existing | absent in tracked profiles | `test_the_claude_counter_makes_one_labelled_count_call_per_target` (cap 3), constructor refusals | configurable |
| `count_verification.route: sam \| agreement` with `use: attest` | profile | report kind and identity must match | none bound | `test_every_reading_route_attests_only_on_its_own_routes_report`, `test_sam_count_attestation` | configurable |
| SAM reader timeouts, segmentation service | `sam.timeout_seconds`, `sam.concept_timeout_seconds`, `_support_preview_executor` | existing | profile | `test_sam_count_attestation` (30.0) | configurable |
| VLM lifecycle (concepts, vlm counter) | `verification_client_context`: managed-local pool started on entry, `pool.stop()` on exit | n/a | profile deployment mode | reader/counter context tests (doubles) | configurable |

Retained literals in the changed path: `CONCEPT_COPY_RULE`, `_COPY_KEPT_LETTERS = 2` (part of rule `entity_copy_v1`; a change is a new rule), `SOURCE_COUNT_REVISION`, its system text and schema (0..`COUNT_VALUE_MAX`), `_SOURCE_LABEL`, `CLAUDE_SOURCE_CALL_PREFIX`, the record statuses and `sam_concept_untranslated`, the request-id suffixes `sam-candidate`/`sam-source` and owner prefixes `count-route-concept.`/`count-source.`, the agreement pair size 2: protocol-bound. `CandidateCoordinatorSettings.source_counter = None` and `_relative_count_sources(allow_cloud=False)`: safety-bound (none never admits a vlm/claude method; no cloud call by default). `_run_coroutine` one worker thread: safety-bound (one Claude call at a time, so a refusal refuses every later row). Test values (`FAR`, distances, counts): test-only. No defect left.

Ignored inputs (local, by design): `SamCountRouteReader.read` ignores `planner_provider_id`, `planner_model_id` and `allow_cloud` (a local counter with no planner); `VlmSourceCounter.count` ignores `allow_cloud` (a local call). No profile key is ignored: each new or changed key is used or refused by name.

### Checks (slice 2e)

- Focused suites (`-n 2`): count, sam, agreement, relative, candidate, correction, automatic, claude, gemini/openai correction files: 4541 passed, 1 skipped, 1 failed before the fix (`test_the_coordinator_default_is_the_safe_method`, stale since 347b63ee made the method required; now `test_the_coordinator_method_has_no_default`). New files: `test_sam_concept_guard.py` (33), `test_sam_count_attestation.py` (27), `test_count_source_counter.py` (56), plus 2 new tests in `test_relative_count_method.py`. Final run of the same suites on the finished bytes: 4627 passed, 1 skipped (directory links unavailable on this host), 0 failed.
- `ruff format --check`: "18 files already formatted"; `ruff check`: "All checks passed!"; flake8 exit 0; mypy `src` win32 and linux: "Success: no issues found in 289 source files".
- Mutants (scratch copy, focused tests, `-n 2`): G1-G11, 11/11 killed (guard language rule, kept letters, copy zero, pre-guard report refusal, F4 guard, runner guard, one-member agreement, Claude `allow_cloud`, doubtful reuse, negative distance, counter identity in reuse).
- `not_run`: live SAM run with the guard (GPU, PM); live VLM/Claude source-counter calls (provider calls not authorized); Windows/Ubuntu CI (PM batches Actions); full suite (worktree rule: the push's Ubuntu CI is canonical).

### PM lessons (LESSONS_LEARNED is at budget)

- Symptom: a threshold rule written as "short words must be equal when length <= distance + 1" was non-monotonic in the distance. Root cause: the cut-off moved with the profile value. Prevention: state the monotonic invariant as a Hypothesis property before writing the rule; keep rule-internal cut-offs independent of the profile value.
- Symptom: Git Bash `-c` intermittently failed with "unexpected EOF" on long commands in this worktree. Prevention: run Python and pytest through the PowerShell tool.

### Handoff (slice 2e + production sam reader + copy guard; opus-count-routes, 2026-10-14)

- **Current status:** implemented and tested on CPU; uncommitted in the worktree (the PM commits).
- **What was already done:** the vlm/claude SOURCE counters, the production `sam` and `agreement` readers and F4 attestation, the concept copy guard (runner, report validator, F4), the offline guard preview, the docs listed below, mutants and lint.
- **What the next agent must do:** the PM decides P2 and P4 with the user; a live SAM run (and the agreement `combine`) under a guarded run-only profile before any sam/agreement binding; Windows/Ubuntu CI.
- **What must not be repeated:** the 11 mutants, lint and mypy on these bytes; the guard preview (its file exists and must not be overwritten); rescoring pre-guard sam reports to bind them (the route differs).
- Docs: `docs/verification.md`, `configs/README.md`, `prompts/README.md`, `scripts/README.md`, `tasks/R3_GPU_BATCH_RUNBOOK.md` 5a, `implementation-notes.md`.

## Integration after dc56fc63 (PM msg: merge the batch, bind the default vlm report; opus-count-routes)

- **Merge:** `r3-batch-20261011` (`d9dc30b9`, decisions 325-331, note, STATUS) merged as `d5021e61`, no conflict.
- **Binding report-vlm-v2 (decision 328): stopped, not committed.**
  - Evidence: `report_sha256` `fb54a6e21a32f518f893f127bf477d6f66113d76beb0534e11abb90cde81e017`, set `8bdbd36412337b4cc3426091141f755cacad8aaab02e83098060c577932ed958`, thresholds 60/1/0.95. The route identity equals `configs/dev.yaml`, `r3-gen-8gb.example.yaml` and `r3-gen-8gb-correction.example.yaml` exactly (`route_differences` empty).
  - In-memory binding (`use: attest`, that set digest, path, digest) verifies against the main checkout root. It is refused against any root without the file (`report path is refused: Required project path does not exist`), and `runs/` is gitignored (`.gitignore:28`). `resolve_runtime_settings` checks the report at every load, so a committed binding breaks every load on CI and in worktrees.
  - E/B/C are ignored `*.local.yaml` files (`.gitignore:20`), not committed. Under this code they do not load. Keys they need before the binding:
    - add the top-level `count_verification` block (copy `configs/services/correction.example.yaml`, then `use: attest`, `qualification.set_sha256`/`report_path`/`report_sha256` as above);
    - remove `correction.review.count_verifier_qualification` and `relative_count_method`;
    - add `claude.approved_model_ids` and `claude.escalation.roles.count.enabled`.
  - PM decision needed: bind only in the local E/B/C (the runbook 5a procedure), or commit the report.
- **Decision 333 (default source counter `vlm`): not applied.** With the default route `vlm` (328), `relative_count.source_counter: vlm` is refused: "relative_count source_counter must differ from the route and its agreement members (decision 317(3))". All 13 committed profiles with the block keep `cross_check` + `sam`; `qwen-image-2-1.example.yaml` keeps `unverified`. A missing value is refused: no `relative_count` block (missing); `cross_check` without a counter ("source_counter belongs exactly to method cross_check"). The user decides between 333 and 317(3), for example `claude` (paid), `sam`, `unverified`, or an exception to 317(3).
- **Checks:** AGENTS.md is byte-identical to CLAUDE.md. `repin_golden.py` on the golden test's 9 keys: all digests unchanged, no diff. `ruff format --check` "885 files already formatted"; `ruff check` "All checks passed!"; flake8 exit 0; mypy `src` win32 and linux "Success: no issues found in 288 source files". Focused pytest (`test_slot.py`, `-n 2`, 55 files: count, sam, agreement, relative, coordinator, claude count, config, golden): 4096 passed.
- **Docs:** none changed. Tracked profiles stay `route: vlm`, `use: qualify_only`, consistent with 328 and `docs/verification.md` ("Default off").
