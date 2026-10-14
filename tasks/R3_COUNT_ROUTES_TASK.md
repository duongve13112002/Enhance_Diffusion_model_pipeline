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
