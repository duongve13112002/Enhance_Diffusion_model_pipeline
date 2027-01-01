> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-PLACE-502 task: an automatic placement may pass after independent post-edit verification

Worktree `.tmp/worktrees/r3-place-502`, branch `r3-place-502-20261028`, base `e744c6c8`. R-IDs: R-261 ("fully automatic without per-job review; unverifiable results never pass"), R-073 (count qualification), R-193..R-195 (automatic ADD). Decision 502 (user: "B nha") revises decision 148. High-risk class: authorization and evidence binding (decision 130).

## Brief header (decision 336)

- **Goal:** an automatically chosen ADD placement ends `completed` only when the final image passes a post-edit verification by a verifier independent of the placement model; otherwise it stays `completed_unverified` or `review` as today.
- **Done check:** see "Finish line" below.
- **Scope:** `src/image_correction/` (config, one new gate module, candidate coordinator, production wiring, disposition record), committed profiles, tests, docs of the affected rules. PM-owned files untouched.
- **Run limit:** CPU only, no model load, no network, no paid call, no GPU. Tests through `test_slot.py`.
- **Trivial:** no.

## Step 0

### 0.1 Examples first (input -> result)

Shorthand: "placer" = the planner-role VLM that makes the placement call (the `audit` stage maps to role `planner`, `vlm_selection.py:35-38`); "verifier" = the model whose report is the final visual verification; "gate" = the new 502 check; "G17" = the existing unverified exit `placement_final_count_required`.

| # | Input (automatic ADD job, `review.mode: automatic`, `automatic_add.enabled`) | Result under 502 |
|---|---|---|
| E1 | "add a lamp in the empty corner"; placer Qwen3.5-2B; verifier = Haiku 5.5 (listed in the profile list); report live, bound to the retained candidate; lamp SATISFIED, count 1 attested by a qualified route, location clause SATISFIED, all preservation PASSED | `completed`, reason `candidate_accepted_automatically` plus `placement_independently_verified`; disposition carries placer id, verifier id, relation, matched list entry, candidate sha |
| E2 | Same, but the final image shows two lamps (requested 1) | G17 `completed_unverified` (count not attested); no pass |
| E3 | Same, but the image shows a plant, no lamp (wrong object) | entity requirement VIOLATED -> the result gate does not pass; job `completed_unverified`/`needs_review` as today |
| E4 | Same, but verifier = Qwen3.5-2B, equal to the placer (`relation: same_model`) | G17 + `placement_verifier_not_independent`; no pass even though every check is SATISFIED |
| E5 | Verifier model differs but is NOT in the profile list | G17 + `placement_verifier_not_listed` |
| E6 | The profile list is empty | nobody attests: G17 + `placement_verifier_not_listed` |
| E7 | Verifier unavailable: timeout, HTTP error, cloud forbidden, budget refused, `visual_report is None` | G17 + `placement_verification_missing` (plus the route reason, e.g. `count_route_call_failed`); no pass |
| E8 | Verifier unsure: any mandatory check UNCERTAIN/UNVERIFIABLE, a preservation check not PASSED, or no location check although the prompt has a location clause | G17 + `placement_verification_incomplete`; no pass |
| E9 | The report's self-declared planner ids differ from the planner identity stored in the job's lineage artifact (forged or other-job report) | G17 + `placement_identity_unbound` |
| E10 | Merged Haiku escalation report whose local member is the placer (Qwen) | independence needs both members (`is_independent_from_planner`, `verification_contracts.py:538-549`) -> E4 |
| E11 | Count route `none` (committed profiles today, decision 316(2)) | still G17 `count_route_none`; 502 adds no count attestation (Q1) |
| E12 | Relation envelope (a person-object interaction, C07) | G16 unchanged, `completed_unverified` (Q3) |
| E13 | Human review mode (`always_review` / `policy_selectable`) | unchanged: a human attests; the gate is not read |
| E14 | `placement_approval: approved_scope` under automatic mode, 502 gate on | plans the same frozen proposal as `review_required` and may pass only through the gate (Q2); under human review modes it still spends no placement call (148 stands) |
| E15 | "add a lamp, no plant": the plant is present | negation requirement VIOLATED -> no pass (the gate only adds conditions, it never relaxes the result gate) |

### 0.2 Premise correction (important for the PM)

The brief says the automatic path "always ends `completed_unverified`". At HEAD that holds only while the count route is `none` or `qualify_only` (every committed profile). With a qualified, `attest`-bound count route, an automatic placement job already PASSES today (`candidate_coordinator.py:1097-1105` -> `1306-1333`; pinned by `tests/unit/test_count_attestation.py:221-234`, `placement=True`). The weak spot is different: that pass does not require the verifier to be independent of the placer. Committed profiles use `independence_scope: trust_all` (`configs/dev.yaml:9`), under which `is_trusted_verifier` is true for `same_model`; and nothing in the automatic path binds the placer's identity to the verifier's. So the 502 gate **tightens** the existing pass path (independence, listed verifier, identity binding) and **opens** the paths that are closed today only through Q2 (`approved_scope`). Whether it may also open the `route: none` case is Q1.

### 0.3 Research evidence

| Question | Source (file:line at `e744c6c8`) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| R1: where is an automatic-add result mapped to a final status? | `audit_service.py:851-870` | raw | `approved_scope` (any non-`review_required`) spends no placement call; every group becomes `PlacementCode.NOT_PERMITTED` -> review. Only `review_required` plans a frozen proposal. | source-verified |
| R1 | `config.py:6764`, `contracts.py:125` | raw | request field `placement_approval` defaults to `review_required`; the profile value is only a ceiling. | source-verified |
| R1 | `correction_runtime.py:2103-2107`, `:2227` | raw | `approved_scope` refused unless `allow_approved_placement`; the flag is derived from the resolved policy. | source-verified |
| R1 | `generation_correction.py:211-233` | raw | the generation handoff builds `CorrectionPolicy` without `placement_approval`, so it is `review_required`. | source-verified |
| R1 | `placement_authority.py:363-386` (`:377`) | raw | `placement_authorizes_plan` requires `review_required`; the `RegistryResolvedPlacement` capability is the only way a plan is authorised. | source-verified |
| R1 | `reviewed_placement.py:301-302` | raw | proposal validation: "F4 never changes initial placement policy" (`review_required` only). | source-verified |
| R1 | `audit_plan.py:775`, `observation_audit.py:3738`, `support_assembly.py:927,1422`, `auto_reference_synthesis.py:748`, `wp8_contracts.py:342` | grep | other readers of the policy value (gating of ADD, proposals, synthesis, evaluation harness). | source-verified (read only the lines, not the surrounding logic) |
| R1 | `automatic_placement.py:1-14,201-238` | raw | `AutomaticPlacementRecord` (actor `automatic-mode`) is "evidence only", not an attestation; it holds service/capability/seed/limits but **no placer provider/model id**. | source-verified |
| R1 | `candidate_coordinator.py:1071-1138` | raw | G16 relation pause; G17 `placement_final_count_required` unless `count_attested` (or the editor-placed in-gate count). | source-verified |
| R1 | `candidate_coordinator.py:1306-1333` | raw | the pass: `completed`, `candidate_accepted_automatically`, `record_automatic_pass`; `FINAL_COUNT_VERIFIER_ATTESTED` added when `count_attested`. | source-verified |
| R1 | `candidate_coordinator.py:1644-1664`, `:2602-2608` | raw | `_requires_final_count`: a placement job (F4 child or `AUTOMATIC_PLACEMENT` artifact) always needs a final count. | source-verified |
| R1 | `candidate_coordinator.py:1745-1830` (`_final_count_plan`) | raw (first 85 lines) | the count attestation requires result `PASSED_AUTOMATED_CHECKS`, `trusted_visual_evidence`, live provenance bound to the retained candidate sha, count prompt revision, qualified route, non-global plan. | source-verified |
| R1 | `candidate_coordinator.py:1980-2169` | raw | `_count_attested`: route `vlm` attests inside the job's own verification; routes `claude`/`sam`/`agreement` through readers; `_must_keep_held` for chains. | source-verified |
| R1 | `automatic_review.py:905-989` | raw | `UNVERIFIED_ELSE_TERMINAL` settles `completed_unverified` with every reason code; this is what each G-exit calls. | source-verified |
| R1 | `automatic_review.py:451-472` (`_verifier_record`) | raw | the disposition already records `independent_from_planner`, verifier and planner ids from the report provenance. | source-verified |
| R1 | `automatic_add_review_page.py:3,158,266` | raw (head) | the review page assumes `completed_unverified`; must stay correct for the pass case (page written only for unverified). | source-verified |
| R1 | `result_gate.py:51-58,203-270` | head only | `FinalResultStatus.PASSED_AUTOMATED_CHECKS` is the only status the pass path accepts; editor-placed shapes have their own `visual` pass policy (`config.py:7028-7041`). | source-verified (function bodies not read in full) |
| R2: which verifiers/routes can attest on an edited image, with which evidence fields? | `verification_contracts.py:454-559` | raw | `VerificationProvenance`: `verifier_provider_id`, `verifier_model_id`, `planner_provider_id`, `planner_model_id`, derived `relation` (`same_model` / `same_provider_different_model` / `different_provider`), `independence_scope`, `evidence_source`, `prompt_revision`, `source_sha256`, `candidate_sha256`, optional `escalation`. `is_independent_from_planner` is derived from identities (never a flag); a merged escalation needs both members independent. | source-verified |
| R2 | `verification_contracts.py:380-400,565-577`; `candidate_coordinator.py:2017-2087` | raw | `VerificationReport.payload.checks[]` (per requirement: status SATISFIED/…, `count.observed`) and `preservation_checks[]` (status PASSED/…): the per-requirement and preservation evidence for object, count, location clause, damage outside. | source-verified |
| R2 | `count_route_reading.py:1-185`; `candidate_coordinator.py:2188-2370` | raw (head) | `claude` route: one labelled Haiku call per COUNT row, evidence = `CountRouteReading(row, request, report)` with the same provenance; attests only through the bound R-073 qualification. | source-verified |
| R2 | `verifier_attestation.py:1-112`; `config.py:9231-9246` | raw | `verification.attesting_providers` (decision 457) = provider-level list of who may attest; read by the generation path (`generation_pipeline_runtime.py:1613-1618`); a COUNT row still needs the qualification. The correction path does not read it (grep). | source-verified |
| R2 | `verification_contracts.py:402-451` (decision 236 escalation) | raw | Haiku 236 report carries `VerificationEscalation` (trigger, local outcome, merged `claude_filled`, `disagreements`, `local_provenance`). | source-verified |
| R3: how do 148, 180(a), 264, 309, 316 bind? | verbatim rows below | raw | see 0.4 | documented |
| R4: which tests pin today's behaviour? | `tests/unit/test_missing_object_placement.py:2185`; `test_automatic_coordinator.py:381`; `test_count_attestation.py:221-285`; `test_editor_placed_coordinator.py:193`; `test_claude_count_attestation.py:267`; `test_automatic_add_config.py`, `test_automatic_config.py`, `test_explicit_config_r255.py` | names only | see 0.5 | source-verified (names; bodies not all read) |

### 0.4 Decision rows (verbatim)

- **148** (`archive/DECISIONS_INDEX-full-to-20261011.md:164`): "R3 design choices for C07 relation envelope (N055) and semantic residuals (N056): all PM-recommended options." Its operative rule is quoted in `docs/architecture.md:68`: "every addition needs a human SOURCE-count and clause attestation in a v2 F4 decision, so `approved_scope` no longer places autonomously; it spends no placement call and stops each bindable addition with `placement_not_permitted`."
- **180** (`archive/DECISIONS_INDEX-full-to-20261011.md:196`): "(a) A3 ADD synthesis is redesigned so it actually runs: synthesized ADDs go through proposal publication and F4 placement attestation under `review_required`, keeping decision 148 (no placement call under `approved_scope`); (b) both embedding families stay selectable by configuration, the default is unchanged, EmbeddingGemma 2 is documented as recommended; (c) approved: A3 off-mode golden pinned at `4d3bee1`, SQLite dispatch residual inside 176a, Qwen embedding fp16 default, QCS one-image A/B folded into the R3 GPU batch; (d) DINO: the user asked how DINOv3 differs from DINOv2 before deciding."
- **264** (`archive/DECISIONS_INDEX-251-280.md:20`): "User: "Tui nên làm cả 4 sau khi update claude code nha": do all four plan step-3 items in R3 after the app restart and Claude Code update (ADD-REVIEW-PAGE, PRES-REPORT, H200-PROFILE CPU part, AUTO-ADD)."
- **309** (`archive/DECISIONS_INDEX-291-310.md:23`): "Count-verifier qualification (R-073) details, user answers "1. Đùng rùi nha 2. Ok 3. Ok 4. Ok 5. Ok 6. Tui nghĩ chả cần j cũng dc 7. Ok nha": (1) the 308b gate is run-wide (>= 60 distinct images, <= 1 false attestation in total); per-kind figures reported, no per-kind minimum; (2) true counts confirmed through a CSV plus a static HTML page; (3) the Claude escalation route never attests a count unless separately qualified; (4) a check mixing total and relative claims never attests a total; (5) qualified maximum = largest true count with a positive test; (6) no HMAC or time-limited report binding (the existing hash binding stays as the config-to-report link); (7) one candidate image per case (duplicate candidate digests refused)."
- **316** (`archive/DECISIONS_INDEX-311-330.md:12`): "Count routes and models … (2) route `none` skips count checks, count requirements end `completed_unverified`, never an automatic pass; (3) route `claude` = Haiku as primary count verifier, at most 3 paid calls per job within day/month budgets, budget exhaustion = unverified; the Claude model and the Gemini model are configurable (defaults `claude-haiku-5-5` and Gemini 3.1 Flash Lite), validated against the price table/approved identities; …" (the full row is in that file; (1), (4)-(7) are not touched by this task).
- **236** (`archive/DECISIONS_INDEX-full-to-20261011.md:252`): "Claude Haiku 5.5 becomes an explicit, configured, labelled escalation VLM when the local Qwen VLM fails: all four roles, per-request and failure-rate triggers, Haiku only, at most 3 calls per job and 20 per day (user may raise with a reason), rate window 50% of the last 10 jobs then back to local after 10 (no-response failures not counted), off in committed profiles, on only in the user's local and Vast/H200 profiles; 8 GB first then Vast; the first live run uses Qwen only. CLAUDE.md/AGENTS.md 0.24 amend the no-cloud-fallback rule for this path only."
- **315** (`archive/DECISIONS_INDEX-311-330.md:11`): every user or deployment choice is a validated profile value; no single-value Literal pins, no source-constant caps, no hard-wired routes or providers; missing fields refused.
- **457** (`archive/DECISIONS_INDEX-applied-20261023.md:39`, 456 at `:38`): which known providers may attest is a profile value (`verification.attesting_providers`); "a wrong model is the admin's wrong choice".
- **499(1)** (`DECISIONS_INDEX.md:93`, pending): "every committed profile sets `placement_approval: approved_scope` (missing-object placement is automatic; the edit is still verified afterward)". Conflicts with 148 at HEAD; 502 resolves it (Q2).
- **502** is not yet a row in `tasks/DECISIONS_INDEX.md` (the PM adds it; I do not edit that file). Its text is taken from the brief.

### 0.5 Tests that pin the current behaviour

| Test | Pins | Must change? |
|---|---|---|
| `test_missing_object_placement.py:2185` `test_approved_scope_spends_no_placement_call_and_routes_to_review` | 148 for the request policy | only if Q2 = yes, and then only for the automatic-mode variant; the human-path assertion stays |
| `test_automatic_coordinator.py:381` `test_add_plan_candidate_ends_unverified_never_passed` | ADD without a count route ends G17 | no (route none stays unverified); add a sibling with a 502 pass |
| `test_count_attestation.py:221-234` `test_a_typed_match_on_a_count_verified_route_passes[placement=True]` | placement job passes on a qualified route | **yes**: its fixture verifier must be independent and listed, else it now ends G17 |
| `test_count_attestation.py:253-285` | route none / qualify_only never attest | no |
| `test_editor_placed_coordinator.py:193` | a placement job keeps G17 for a stamped editor-placed result | to be confirmed (editor-placed mode: the placer is the editor, Q4) |
| `test_claude_count_attestation.py:267` | Claude reader attests the total | probably no (reader tests), the placement variants may need the new fields |
| `test_automatic_add_config.py`, `test_automatic_config.py`, `test_explicit_config_r255.py`, `test_config.py` | every `automatic_add` key is explicit; committed profiles load | **yes**: a new required key; profile-loading and digest pins change |
| `test_reviewed_placement_authority.py`, `test_support_assembly.py`, `test_audit_plan.py` | `approved_scope` readers | only with Q2 = yes, to be confirmed by running them after approval |

### 0.6 Unknowns and failure modes

1. The correction path's final visual verifier is configured where, and can it be a different model than the planner today? (`verification.provider_id/model_id` exists at `config.py:9215-9240`; the composition in `correction_production.py` is not yet read.) If the verifier can only be the planner's client, E1 needs a wiring step, not just a gate.
2. The planner identity stored per job: `decode_lineage(...)` -> `planner_provider_id`, `planner_model_id` (`correction_review_operator.py:437-444`). The lineage artifact exists for jobs planned through this path; the automatic job's lineage is not yet confirmed to be written before the candidate stage. If absent the gate fails closed (E9), which would block every pass.
3. The placement call runs in the `audit` stage (role `planner`) per `_place_missing_objects`; confirmed for the boxes mode. For `editor_placed` mode the editor chooses the position; the "placer" there is the editor service, which is never a verifier model; to be fixed in Q4.
4. Whether the ledger always yields a mandatory location requirement. A prompt without a location clause ("add a lamp") has none; then "right place" can only mean "inside the chosen box/host region and outside protected regions", which the technical verifier checks for boxes. A prompt with a location clause that the ledger drops must not pass silently (E8 covers the missing check).
5. Alias risk: one set of weights under two ids reads `same_provider_different_model` or `different_provider`. The profile list is the control (457: the admin owns the model choice).
6. Adding a required key to `AutomaticAddSettings` changes `limits` inside every stored `AutomaticPlacementRecord` (`automatic_placement.py:238`), and the registry compares stored limits with live ones: records minted before the change no longer match. The store is rebuilt on restart (interrupted jobs settle fail-closed), so the effect is on the committed fixtures and digest pins only; to be confirmed.
7. `trust_all` in committed profiles: the gate must not depend on `independence_scope`; it uses `relation != same_model` plus the listed identity, both derived.
8. Hooks/CI: `doc_budgets.json` (live-doc size), the AGENTS.md/CLAUDE.md byte-identity check, and the profile digest pins read the files I change.

### 0.7 Questions (at most 5, ranked by impact)

1. **Count.** May the independent verifier's own count reading attest "right count" with no R-073 qualification? **Proposed: no.** 309(3) and 316(2) are user decisions that 502 does not name; the count stays on the qualified route (existing G17 logic, unchanged). Consequence: with route `none` (all committed profiles) the job still ends `completed_unverified` (E11) until a route is qualified (a GPU/paid task outside this one). If the user wants "yes" (e.g. a total of 1 attested by the independent verifier alone), that revises 309/316 and needs their words.
2. **`approved_scope`.** Does 502 make `approved_scope` the request-level opt-in to the automatic path (the config batch 499(1) sets it in every profile)? **Proposed: yes, for `review.mode: automatic` with `automatic_add.enabled` only**: it plans the same frozen proposal as `review_required` and may pass only through the 502 gate; with a human review mode it still spends no placement call (148 stands). The alternative is to leave `approved_scope` alone and let 499 drop its edit; then 502 changes only the pass condition of the existing automatic path.
3. **Relation envelopes (G16).** Keep person-object interaction results `completed_unverified` (outside 502)? **Proposed: yes.** "Location or relation" in 502 is the ADD's own placement clause as a mandatory requirement in the independent verification, not the C07 envelope.
4. **Which identity is "the placement model".** **Proposed:** boxes mode = the planner identity stored in the job's lineage artifact (provider and model id); editor-placed mode = out of scope of this gate (it has its own `visual` exterior pass policy, decision 291a, and a VLM verifier that is never the editor). The gate requires: verifier model id differs from the planner model id, the pair is in a new profile list, and the report's own planner ids equal the stored ones.
5. **Which verifiers may attest.** Reuse `verification.attesting_providers` (provider level, generation path, 457) or add a model-level list? **Proposed:** a new `automatic_add.post_edit_verification.verifiers` list of `{provider_id, model_id}` pairs (independence is a model fact), and the provider must also be known to `verifier_attestation` (`verifier_may_attest` semantics: unknown, unlisted or malformed is no). Empty list = nobody.

### 0.8 Fail-closed invariant

An automatic placement job settles `completed` only if ALL of the following hold, each read from stored or re-derived evidence (never from a self-declared flag), and any missing, unreadable, duplicated, malformed, unknown or unequal input makes the answer "unverified" with one named reason (an exception never maps to pass):

- P1: the existing result-gate pass: `PASSED_AUTOMATED_CHECKS`, trusted live visual evidence, report bound to the retained candidate sha (unchanged).
- P2: the final count is attested by the qualified route (existing `_count_attested`, unchanged; Q1).
- P3: the job's stored lineage planner identity is readable and equals the report's `planner_provider_id`/`planner_model_id`.
- P4: the report's `(verifier_provider_id, verifier_model_id)` is exactly (string equality, no folding) an entry of the profile list; its `relation != same_model`; `is_independent_from_planner` is true (for a merged escalation, for both members); `evidence_source` is live, not replay.
- P5: every mandatory requirement bound to the ADD (entity, count, placement clause when the ledger has one) is SATISFIED in that report and every preservation check is PASSED.
- P6: the settings gate is on (`pass_policy: independent`); otherwise today's behaviour.

Property: pass implies P1..P6, and flipping any single predicate to false never yields a pass (monotone). The gate only adds conditions to the pass path; it never turns a result-gate non-pass into a pass.

### 0.9 Bug-class catalogue (pre-mortem input for the PM's Gemini round; each class -> attempt-1 tracked tests)

| Class | Attack / sibling forms | Test |
|---|---|---|
| Identity / binding | verifier id differs only by case, trailing space, zero-width or NFKC variant of the placer id; retired provider spelling (`qwen`, `claude-api`); same weights under two model ids (admin-owned, documented); report from another job or candidate (sha mismatch); stored lineage of another job; lineage missing, duplicated or corrupt; forged report planner ids; `relation` supplied explicitly but wrong; replan route k reusing route 0's verification; merged escalation with the placer as local member; replay / simulated evidence source | Hypothesis: arbitrary unicode strings for the four ids, pass iff exact list match and model ids differ and stored ids equal; example tests for each listed form |
| Negation / quantity | "no lamp", "not two lamps", "at least two", "one more lamp" (relative, method unverified), "a lamp and a plant" (several kinds), requested 1 but 2 present, correct count of another noun, location clause that negates ("not on the table") | reuse the count grammar properties (`attested_match`); new rows: a placement job with each text never passes through the gate unless P1-P5 hold |
| Failures | verifier timeout / error / `None` report; budget refused; cloud forbidden; allowlist empty; lineage unreadable; unsure / uncertain / unverifiable statuses; partial-result request (`allow_partial_result`, 499(2): never a pass); store refusal on the `COMPLETED` transition; ETag conflict | example tests; Hypothesis over status tuples: pass iff all SATISFIED/PASSED |
| Concurrency | two candidates / routes of one job racing to `completed` (the first settled state wins, a stale ETag re-reads); replan route k >= 1 gets its own verification bound to its candidate sha; the profile list is frozen in the job's digest, not read live per call | coordinator test with two routes; digest-change test |
| Protocol / platform | profile digest and stored-record bytes change with the new key; no OS-specific code is added; Windows and Linux behave alike (pure Python, no paths) | digest pin tests; config load on all committed profiles |
| Lifecycle | no new process, thread, model or client; Claude calls (when the listed verifier is Haiku) stay inside the existing ledger and caps | existing ledger tests stay green; no-new-call test |

## Plan

What exists: the independence math (`VerificationProvenance`), the provider-level attest list (`verifier_attestation`), the count attestation, the planner lineage artifact, the pass path and its disposition record. What is missing: a placement-job gate that binds placer to verifier, the model-level profile list, the `approved_scope` routing (Q2), the pass reason and evidence, tests, docs.

Steps (after approval; two task-file lines per step under `## Steps`):

1. Read the unread pieces named in 0.6 (production verifier composition, lineage write time, `result_gate` ADD requirements, the 0.5 test bodies). Update this plan if unknown 1 or 2 turns out blocking; stop and report then.
2. `config.py`: add `AutomaticAddSettings.post_edit_verification` (required, explicit): `pass_policy: unverified | independent`, `verifiers: tuple[{provider_id, model_id}]` (validated grammar; provider known to `verifier_attestation`; no duplicates; no entry equal to the configured planner model id; `independent` with an empty list is refused as a profile that can never pass). Load-time cross-check with the verification block. Update every committed profile and example (`dev.yaml`, `linux-h200.yaml`, overlays/examples) with today's value.
3. New module `placement_verification.py`: pure `judge_placement_verification(...)` implementing P3-P5 with closed reason codes, a frozen evidence record (placer ids, verifier ids, relation, matched entry, checked requirement and preservation ids, candidate sha).
4. `candidate_coordinator.py`: for placement jobs, `gate_counted = count_attested and placement_verified`; otherwise G17 with the named reasons; `record_automatic_pass` carries the evidence record; the review page stays for unverified results only. Wire the lineage read through the store (stored artifact), never the in-memory result alone.
5. Q2 (if yes): `audit_service._place_missing_objects`, `placement_authority`, `reviewed_placement` accept `approved_scope` only when the request carries automatic mode and the gate is on; the human path is unchanged.
6. Tests: update the two pinned tests; add the E1-E15 matrix; Hypothesis properties (identity binding, monotone conjunction, status tuples) in a new `tests/unit/test_placement_verification.py`; refusal and non-default override tests for every new key.
7. Mutants (about 3-10) on the changed lines, focused tests only. Ruff and mypy once. Docs once: `docs/architecture.md:68`, `REQUIREMENTS` R-261 note, `implementation-notes.md`, config docs, profile README. AGENTS.md/CLAUDE.md only if a rule text changes, then both byte-identical (the PM owns the decision row).

**Finish line (checkable):** (a) `pytest` of `test_placement_verification.py` and the touched tests green through `test_slot.py` with `-n 2` at most; (b) E1 passes, E2-E10 and E13 do not, in tests; (c) every committed profile loads with the new block and a profile without it, or with an invalid list, is refused (tests); (d) Hypothesis `ci` profile green, and one `--hypothesis-profile=explore` run recorded; (e) `ruff format --check`, `ruff check`, `mypy` outputs quoted; (f) mutant table with killed/survived; (g) the Configuration audit below filled with test names; (h) scratch under `.tmp/place-502/` removed.

### Configuration impact

| Setting | Schema / profile source | Note |
|---|---|---|
| `correction.review.automatic_add.post_edit_verification.pass_policy` (`unverified` / `independent`) | new field in `AutomaticAddSettings` (`config.py:7044`); every committed profile | `unverified` = today's behaviour; the user's choice 502 = `independent`; never a source default (315) |
| `...post_edit_verification.verifiers[]` (`provider_id`, `model_id`) | same block; validated against `verifier_attestation` vocabulary and the model-id grammar of `VerificationSettings.model_id` | who may attest; empty = nobody; the list is part of the profile digest (R-255) |
| `placement_approval` ceiling (`allow_approved_placement`) and the request default | `config.py:6764`, `correction_runtime.py:2103,2227` | touched only with Q2 = yes; 499 owns the profile value |
| Count route, qualification, call caps, budgets, timeouts, cloud permission | existing `count_verification`, `claude`, `verification` blocks | **unchanged**; the gate adds no call, no timeout, no model, no path, no device, no concurrency, no cache |
| Retained literals in the changed path | reason codes (protocol-bound), schema literal of the evidence record (protocol-bound), the closed set of `relation` values (protocol-bound) | classified in the audit at handoff; no deployment choice stays in source |

## PM answers (accepted) and assumption checks (build phase)

PM answers: Q1 no (count stays on the qualified route; route `none` stays unverified); Q2 **no** (`approved_scope` keeps 148; the automatic path stays `review_required` + `automatic_add`; **plan step 5 is dropped**); Q3 yes (G16 outside); Q4 confirmed; Q5 confirmed (model-level `verifiers` list under `automatic_add.post_edit_verification`, required in every committed profile, missing refused, non-default override test).

Assumption checks (source-verified, file:line at `e744c6c8`):
- **Unknown 1 (verifier separately configurable): holds.** `visual_composition.py:826-862` builds the verifier from `verification.provider_id/model_id` (`VerificationSettings`, `config.py:9215-9246`), independent of the planner role; committed profiles set `verification: local / qwen35-2b / trust_all` (`configs/dev.yaml:3-9`), so today's verifier equals the planner (`same_model`). Independence is reachable only by a different `verification` (e.g. the Haiku arm overlay) or the decision-236 escalation.
- **Unknown 2 (planner lineage artifact) was wrong.** `ReviewedPlanLineage` exists only for reviewed forks (human). For an automatic job the placer identity is the `placement_receipt.model_id` inside the stored PLANNING_EVIDENCE (`correction_review_operator.py:3174-3232` verifies it equals the configured planner; `reviewed_placement.py:943`), provider `LOCAL_PLANNER_PROVIDER_ID` (= `local`, `requirement_ledger.py:47`). The `AutomaticPlacementRecord.planning_evidence_sha256` binds those bytes; route k >= 1 reads `replan_artifacts` (`automatic_placement.py:892-937`). The gate therefore reads the placer identity from the stored planning evidence (hash-bound to the stored record), not from a lineage, and compares it with the report's `planner_*` fields.
- Boxes-mode automatic jobs hold an AUTOMATIC_PLACEMENT artifact (`_is_placement_job`, `candidate_coordinator.py:2602`); editor-placed automatic jobs hold none and bypass G17 (`test_editor_placed_coordinator.py:193` comment), so they are outside the gate (Q4).
- `FinalResultDecision` allows only the full or the advisory pass (`result_gate.py:154-200`); an advisory pass lacks `all_automated_checks_passed`; the gate requires the full pass.
- `pass_policy` semantics fixed: `unverified` = an automatic placement never passes (even with an attested count; safest); `independent` = pass allowed through the gate. Today's pass with a qualified route and no independence check becomes `independent`-only: a tightening the PM accepted in 0.2.

## Design (build)

- New `src/image_correction/placement_verification.py`: pure `judge_placement_verification(policy, placer, verifier, checks, decision)` (P3-P6), `stored_placer_identity(store, ...)` (hash-bound read), closed reason codes, frozen evidence record.
- `config.py`: `PostEditVerifier`, `PostEditVerificationSettings`, required `AutomaticAddSettings.post_edit_verification`; load-time cross-check against the planner model.
- `candidate_coordinator.py`: `CandidateCoordinatorSettings.placement_verification` (default None = never passes), `_placement_verification`, G17 reasons, pass evidence.
- `automatic_review.py`: optional `placement_verification` key on the disposition (omitted otherwise).
- Profiles: `dev.yaml`, `linux-h200.yaml`, `services/correction.example.yaml`, `evaluation/r3-gen-8gb*.example.yaml`.

## PM pre-mortem answers (PL-1..PL-20) and the build changes they caused

PM answers binding: (1) placer = set of models that answered each placement call, frozen in stored evidence, never from config; (2) compare to the frozen set; (3) load-time ASCII + case/space/NFKC refusal of planner-id variants, aliases stay admin residual (457); (4) required ids from ledger + stored plan, each exactly once and SATISFIED; (5) clause presence from the ledger kinds, never a prompt regex (Vietnamese test); (6) partial + failing gate stays `completed_unverified`/`passed:false`, F4 child unchanged, scope from stored placement artifact; (7) merge after T-CFG, regenerate golden digests once.

Evidence found (file:line at this worktree): the placement audit runs only on `QwenAuditService` (`correction_gate.py` `type(self._auditor) is not QwenAuditService`), so no Claude escalation answers a correction-path placement call today; but `QwenAuditExecutionReceipt` names only the LAST response (`audit_service._finish`), so earlier calls of a multi-call placement were not recorded. Fix in scope: `AuditExecution.answerers` (all responses, `model_identity or model`, first-seen order) -> `PreEditorOutcome.placement_answerers` (omitted when empty, so old bytes unchanged; validator: unique, no control chars, holds the receipt model) at `correction_gate.py` (initial plan) and `correction_production.py` (re-plan route k). The A3 auto-reference placement is a human F4 path (no AUTOMATIC_PLACEMENT record) and stays outside the gate.

Code changes after the first build: `placement_verification.py` now takes `placers: frozenset[Identity]` (`stored_placer_identities` -> `StoredPlacement(placers, ledger_kinds)`; legacy evidence without the set = unbound); independence = no verifier member's `normalized_model_id` (NFKC+casefold, spaces and format chars stripped) equals any placing model; report planner must be a member of the set; `check_facts(..., stored_edits, ledger_kinds)` adds `plan_bound` (plan ids == ledger ids, ledger count/relation never `not_applicable`, >=1 ADD edit, ADD edits name applicable requirements only); empty preservation list = incomplete; `config._validate_post_edit_verifiers` compares normalized ids.

Refused PM rows (evidence): PL-6/PL-18 load-time "verification block must equal a list entry": refused. The committed profiles list the Haiku arm (`claude/claude-haiku-5-5`) while `verification` is `local/qwen35-2b`; the Haiku verifier arrives through the labelled overlay or the decision-236 merged escalation, so a cross-check would refuse every committed profile. The runtime judge already refuses a verifier not listed (reason `placement_verifier_not_listed`) and a profile that never reaches a listed verifier just ends `completed_unverified`; stated as an accepted residual in the audit.

Test status: superseded by the Completion report below (the `placement=True` row of `test_count_attestation.py` moved to the coordinator E1; the judge now reports `placement_identity_unbound` before `placement_verification_missing` when the answerer set is absent).

## Steps

1. Read the unread pieces (verifier composition, placement audit, stored placement record, result gate, pinned tests) and corrected unknown 2 (no lineage for automatic jobs; the stored planning evidence is the placer source).
   Result: written under "PM answers (accepted) and assumption checks"; no blocker.
2. `config.py` + five committed profiles: required `automatic_add.post_edit_verification {pass_policy, verifiers[]}` with load-time ASCII grammar, normalised planner-id refusal, no duplicates, `independent` needs a non-empty list.
   Result: `test_automatic_add_config.py` (missing, invalid, padded, planner-equal, variants, non-default override, committed-profile sweep) green.
3. `placement_verification.py`: pure judge (P3-P6), `check_facts` (plan binding, ledger clauses), `stored_placer_identities` (hash-bound reader), closed reasons, frozen evidence record.
   Result: `test_placement_verification.py` 78 tests (REFUSALS table, iff-oracle and spelling properties, check_facts, verifier_facts) green, also under `--hypothesis-profile=explore`.
4. Freeze the answerer set: `AuditExecution.answerers`, `PreEditorOutcome.placement_answerers` (initial plan and re-plan route), validator; coordinator `_placement_verification`, G17 reasons, pass evidence, `automatic_review` disposition key.
   Result: `test_placement_verification_coordinator.py` 22 tests (E1 pass; policy, unlisted, own-model, legacy/empty set, two-call set, forged planner, `{}` record, not-applicable plan, omitted requirement, partial + failing gate, F4 child, scope flag, stored reader, outcome validator, disposition key) green.
5. Pinned-test fallout: `test_count_attestation.py` row `placement=True` moved to the coordinator E1 (a bare `{}` record is unbound by design); fixtures of three suites gained the new required field; `test_missing_object_placement.py` asserts `answerers`.
   Result: 14-file affected run 4506 passed.
6. Quality: ruff format/check on 15 changed Python files, mypy on 7 source files, 8 mutants on changed lines, one explore hunt.
   Result: all clean, 8/8 mutants killed (below).
7. Docs once: `docs/architecture.md`, `docs/note/R3-auto-add.md`, `docs/note/R3-config-effect-findings.md`, `configs/README.md`, `implementation-notes.md`.
   Result: AGENTS.md/CLAUDE.md untouched (no rule text changed); `tasks/REQUIREMENTS.md` untouched (PM-owned wording of R-261).

## Completion report

**Work done:** a boxes-mode automatic placement now settles `completed` only if `judge_placement_verification` says verified (P3-P6, see 0.8 and `docs/note/R3-auto-add.md`); every other case ends G17 `completed_unverified` with one closed reason. The pass record carries `placement_verification` (placers, verifier, listed entry, relation, candidate hash, checked ids) and the reason `placement_independently_verified`. The count stays on the qualified route (Q1); `approved_scope` keeps 148 (Q2); G16 and editor-placed jobs are unchanged (Q3, Q4).

**Checks (all through `test_slot.py`, `-n 2`, forward-slash `PYTHONPATH`, scratch under `.tmp/place-502/`):**
- New and edited suites plus neighbours (placement verification x2, add config, count attestation, missing-object placement, add selection, fix282 count reading, placement mode by route, best-effort flow, editor-placed coordinator, placement re-plan, correction gate, automatic mode, reviewed placement planning): 4506 passed.
- Hypothesis `explore` on `test_placement_verification.py`: 78 passed.
- `ruff format --check` on the 15 changed Python files: `15 files already formatted`; `ruff check`: `All checks passed!`; `mypy` (7 source files): `Success: no issues found in 7 source files`.
- Mutants (scratch copy, focused tests, `-x`): M1 placing-model check dropped, M2 `plan_bound` dropped, M3 planner-membership dropped, M4 route index forced to 0, M5 scope ignores F4 child, M6 outcome validator off, M7 unique required ids off, M8 disposition key without pass: all KILLED. Not mutated: the `dict.fromkeys` first-seen dedupe in `audit_service._finish` (the Qwen client refuses a foreign response model, so no test can produce two answering models at the service level; the unit tests cover the set semantics) - `not_run`, reason stated.
- `not_run`: full suite (CI does it), Windows/Ubuntu CI, any live verifier, editor or paid call.

**Golden digests (PM answer 7): stale on purpose, `not_run`.** The new required profile key changes the resolved-settings digests, so these fail until regenerated once after the T-CFG rebase: `test_auto_reference_off_golden.py::test_off_mode_profile_digests_include_explicit_verifier_trust[dev|linux-h200|correction.example]` and `test_vlm_provider_neutral.py::test_the_resolved_settings_digest_of_each_pinned_composition_is_unchanged_but_for_the_rename[...]` (8 compositions): 11 failures in the last run, all digest pins. This worktree cannot rebase (no git writes), so the rebase and the single regeneration are for the PM/next step.

**Problems and risks:** (1) the committed profiles keep `verification: local/qwen35-2b`, so a job passes only when the Haiku arm (overlay) or the merged escalation supplies the verifier and the count route is qualified; today every committed profile ends G17 as before (route `none`). (2) A quantisation or family alias of the planner stays an admin residual (457). (3) Planning evidence written before this change has no answerer set: such jobs are `placement_identity_unbound` (fail closed). (4) No live evidence.

## PM pre-mortem rows (PL-1..PL-20): tracked test or written refusal

| Row | Resolution | Test or evidence |
|---|---|---|
| PL-1, PL-2 | placer = frozen set of answering models; missing set -> `placement_identity_unbound` | `test_placement_verification.py` answerer-set tests; coordinator `test_evidence_without_a_frozen_answerer_set_is_unbound`, `test_a_later_call_answered_by_the_verifier_model_blocks_the_pass`; `PreEditorOutcome` validator tests |
| PL-3 | compared with the frozen set, never live config | `test_a_report_built_for_another_planner_is_unbound`; mutant M3 |
| PL-4 | ASCII grammar and normalised planner-id refusal at load; judge normalises; aliases documented | `test_an_invalid_post_edit_verification_value_is_refused`, `test_case_and_spacing_variants_of_the_planner_id_are_the_planner`, spelling property, homoglyph and alias tests; mutant M1 |
| PL-5 | verifier not listed / list empty | `REFUSALS` table, `test_an_unlisted_verifier_does_not_attest` |
| PL-6, PL-18 | **refused** (load-time cross-check of the verification block against the list): evidence in "Refused PM rows" above | runtime judge test `test_an_unlisted_verifier_does_not_attest` |
| PL-7, PL-8, PL-9 | required ids from ledger + stored plan; unique; each SATISFIED once; empty/missing/duplicate = incomplete | `check_facts` tests, `REFUSALS` rows, `test_a_requirement_the_placer_calls_not_applicable_passes_once_the_verifier_confirms_it`, `test_a_report_that_omits_a_requirement_does_not_pass`; mutants M2, M7 |
| PL-10 | clause presence from the ledger kinds, not a prompt regex | Vietnamese ledger case in `test_placement_verification.py` |
| PL-11, PL-12 | preservation non-empty and all passed; candidate sha equal | `REFUSALS` rows |
| PL-13 | requested partial + failing gate stays `completed_unverified`, `passed: false` | `test_a_requested_partial_with_a_failing_gate_stays_unverified_and_not_passed` |
| PL-14 | F4 child keeps current behaviour | `test_an_f4_child_keeps_its_present_behaviour`; mutant M5 |
| PL-15 | scope from the stored artifact, not a result flag | `test_the_scope_is_the_stored_placement_record_not_a_result_flag` |
| PL-16, PL-17 | reader refuses unbound/duplicate/tampered evidence; replan route index | stored-reader tests, `test_an_unknown_route_index_is_unbound`; mutant M4 |
| PL-19 | disposition key only on a pass | `test_a_placement_verification_record_belongs_to_a_pass_only`; mutant M8; `test_count_attestation` asserts the key is absent |
| PL-20 | golden digests regenerate once after the T-CFG rebase | see "Golden digests" above (`not_run`) |

## Research evidence

Primary sources are the repository files cited in 0.3 and "PM answers (accepted) and assumption checks" (source-verified at `e744c6c8` and in this worktree), plus the Pydantic `exclude_if`/validator behaviour exercised by the tests; no external library API was added, no model, network or provider call was made.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Whether a box placement may pass | `correction.review.automatic_add.post_edit_verification.pass_policy` | required; `unverified` or `independent`; `independent` needs a non-empty list | all five committed profiles (`independent`) | `test_non_default_post_edit_verification_reaches_the_coordinator_policy`; `test_a_missing_post_edit_verification_field_is_refused`, `test_an_invalid_post_edit_verification_value_is_refused` | Configurable |
| Which verifier models may attest | `...post_edit_verification.verifiers[{provider_id, model_id}]` | provider via the attestation vocabulary (unknown / gemini without adapter refused), ASCII model-id grammar, no duplicates, none equal to the normalised planner model | same profiles (`claude` / `claude-haiku-5-5`) | same override test; `test_a_listed_verifier_equal_to_the_planner_model_is_refused_at_load`, `test_case_and_spacing_variants_of_the_planner_id_are_the_planner`, committed-profile sweep | Configurable |
| Placer identity | stored planning evidence (`placement_answerers`), not configuration | hash-bound reader, unique, holds the receipt model | n/a (evidence) | stored-reader tests and `PreEditorOutcome` validator refusals | Artifact-bound |
| Closed reason codes (`placement_*`, incl. `placement_verification_unconfirmed_not_applicable`), `placement-verification-v1`, `all_automated_checks_passed` | source | n/a | n/a | asserted in `REFUSALS` and the coordinator tests | Protocol-bound |
| `_PLAN_STATUSES = {satisfied, violated, unverifiable, not_applicable}` (replaces `_CLAUSE_KINDS`, QA F1/F4) | source | the `audit_plan.RequirementStatus` values; a `not_applicable` id stays required and must be reported `satisfied`; unknown/non-string statuses unbind the plan | n/a | F1/F4 tests (8 kinds, cozy mood, status allowlist, property, real gate, coordinator e2e) | Protocol-bound |
| `placement_answerers` bounds (64 entries, 256 characters, no control characters) | source (`correction_gate.py`) | pydantic limits + validator | n/a | `test_a_planning_outcome_refuses_an_inconsistent_answerer_set` | Safety-bound |
| `anthropic-1.12.1` runtime revision in the verifier-facts tests | tests only | n/a | n/a | n/a | Test-only |
| Count route, qualification, call caps, budgets, timeouts, cloud permission, models, devices, workers, paths | existing blocks | unchanged | unchanged | existing tests (no new call, timeout, model, path, device or concurrency added) | Configurable (unchanged) |

No retained literal in the changed path is classified `defect`.

## Handoff

- **Current status:** build and checks done; golden-digest regeneration waits for the T-CFG rebase.
- **What was already done:** steps 1-7 above, mutants, explore hunt, docs once.
- **What the next agent must do:** rebase on T-CFG, regenerate the golden digests once (11 pins named above), rerun the affected suites, review the diff (two reviewers, high-risk class).
- **What must not be repeated:** the mutants and the explore hunt on unchanged bytes; the load-time verification-block cross-check (refused, see PL-6/PL-18).

## Fix round 1 (QA FEEDBACK F1-F3) - progress checkpoint

- **F1 code done:** `placement_verification.check_facts` now takes the required set = every stored-plan id (no exclusion), and `plan_bound` also demands every stored status be in the allowlist `_PLAN_STATUSES = {satisfied, violated, unverifiable}` (so `not_applicable`, unknown or non-string statuses = unbound). `_CLAUSE_KINDS` removed (subsumed). Sweep of other exemption sites on the 502 path: `result_gate.py:519` only checks report vs frozen applicability; `correction_pipeline.py:302` derives `applicable` from the plan status; `dropped_requirement_ids`/`_pending_requirement_ids` (pipeline narrowing, `:2540-2553`) turn a requirement into a missing/`not_applicable` report check; `visual_composition.py:783` derives from the plan. The judge compares the stored-plan ids (not the report's) with the report statuses, so all of those end `placement_verification_incomplete`; `RequirementStatus` has no skipped/unsupported/waived value. Only the plan-level `not_applicable` was a hole.
- **F1 tests (done):** `test_a_requirement_of_any_kind_the_placer_marks_not_applicable_is_never_exempt` (8 kinds: entity, attribute, count, identity, relation, event, global, negative; also with the check dropped from the report), `test_a_stored_plan_status_outside_the_allowlist_is_unbound` (waived, skipped, unsupported, empty, upper-case, int, None), `test_the_real_result_gate_passes_a_dismissed_requirement_but_the_placement_gate_does_not` (real `apply_result_gate` gives the full pass, then `check_facts`/judge refuse), Hypothesis `test_property_verified_means_every_ledger_id_is_satisfied_in_the_independent_report` (any ledger, any placer status map incl. invented statuses, any report with omissions/duplicates), and coordinator `test_a_requirement_the_placer_dismissed_is_refused_from_gate_to_settlement` (real gate recomputed on the dismissed registry, job ends G17 `completed_unverified` with `placement_verification_incomplete`).
- **F2 (done):** `test_a_record_naming_another_planning_evidence_digest_is_unbound`.
- **F3 (done):** no load-time relation; `test_a_verification_block_outside_the_verifier_list_fails_closed_with_a_named_reason` (per committed profile: `verification` equal to the planner -> `placement_verifier_not_independent`, else `placement_verifier_not_listed`), one line in `configs/README.md`.
- **Checks:** new/edited suites 246 passed; 14-file neighbour run 4529 passed; `--hypothesis-profile=explore` on `test_placement_verification.py` 95 passed; `ruff format --check`: `4 files already formatted` (the files changed this round), `ruff check`: `All checks passed!`; mypy on `placement_verification.py`: `Success: no issues found in 1 source file`. Mutants (scratch copy, `-x`, focused tests): F1a status allowlist off, F1b `not_applicable` allowed, F1c required set excludes `not_applicable`, F2 record digest binding dropped, F1d ADD ids unchecked: all KILLED. Docs: `R3-auto-add.md`, `configs/README.md`, `implementation-notes.md` (one line each); the audit literal `_CLAUSE_KINDS` is replaced by `_PLAN_STATUSES` (protocol-bound: the plan statuses of `audit_plan.RequirementStatus` that the gate tolerates). Golden digests still stale by design (rebase pending, PM tells).

## Review 1

Reviewer 1 of 2 (Sonnet 5.5), single pass, `e744c6c8..c2286c13`. Verdict: **one blocking P1 (false pass); the rest is clean.**

**Findings**

| # | Sev | file:line | Probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P1 | `placement_verification.py:336-342` (`plan_bound`), `:313-355` | `.tmp/review1/probe1.py` (3 cases through `check_facts` + `judge`): ledger `{lamp: entity, noplant: negative}` with the plan marking `noplant` `not_applicable`; `{lamp, plant: entity}` with only the lamp ADD edit and `plant` `not_applicable`; `{lamp, red: attribute}` with `red` `not_applicable` | `plan_bound=True`, `required=('lamp',)`, `verified=True` in all three. Expected: refused (`placement_verification_incomplete`). Only `count`/`relation` ledger ids are protected from `not_applicable`. The plan status is the placing model's own audit answer ("not applicable to an image", `observation_audit.py:103-119`), and `result_gate.py:519` then makes the final report mark that id `not_applicable` too, so the independent verifier never checks it | A prompt constraint (a negation such as "no plant", a second object kind, an attribute) that the placer dismisses is never verified, yet the job ends `completed` with `placement_independently_verified`. This is the placer certifying its own scope; PM answer 4 said "covering every kind" and the "dropped second kind" class is the pre-mortem's own | In `check_facts`, `plan_bound` also requires that no stored plan requirement is `not_applicable` (fail closed), or at least that none of a ledger kind outside the set the gate demonstrably tolerates is; add one test per kind (negative, entity, attribute, identity, event, global) | reproduced (function level); reachability through the result gate reasoned from `result_gate.py:519` and `correction_pipeline.py:305` |
| F2 | P3 | `placement_verification.py:434-438` | mutant E (drop `record.planning_evidence_sha256 != sha256(planning_bytes)`) | 113 tests still pass, so the record-to-evidence digest binding on route 0 is unpinned. Expected: a test with a record naming another digest. Impact: low, because exactly one record and one planning artifact must exist and the artifact digests are checked above it | Add a stored-reader test whose record carries a different `planning_evidence_sha256` | reproduced (mutant survived) |
| F3 | P3 | `config.py` `_validate_post_edit_verifiers` | none | Residual only: nothing relates the `verification` block to the list at load (PL-6/PL-18). A profile whose verifier is unlisted or equals the planner ends `completed_unverified` with a named reason; no false pass | none required | reasoned |

**Refusal of PL-6/PL-18: accepted.** Every committed profile has `verification: local/qwen35-2b` and lists the Haiku arm, so the cross-check would refuse them all; the runtime judge fails closed on an unlisted or same-model verifier (`REFUSALS` rows, `test_an_unlisted_verifier_does_not_attest`). The residual is availability, not a false pass.

**Coverage**

| Dimension | Result |
|---|---|
| Identity (escalated planner, several calls, look-alike/retired ids) | clean: placer set from every response (`audit_service._finish`), receipt model must be a member, NFKC/casefold/format-char normalisation, provider spelling via `stored_provider_id`, merged escalation counts both members; a non-Qwen auditor blocks placement (`correction_gate.py:596`) |
| Stale lineage, route races, cached report across jobs | clean: route 0 needs exactly one record and one planning artifact; route k needs index and service to match (`replan_artifacts`); a stale route fails closed; ETag checks on the transitions; no report cache exists; report binds candidate sha and the report planner must be in this job's set |
| Required-id set (empty, missing, duplicated) | empty/duplicate/missing clean (mutant B killed); the dropped kinds are F1 |
| Vietnamese clauses | clean by design (ledger kinds, no prompt regex; test present); the kind label is the ledger planner's, covered by F1 |
| Scope (F4 child, editor-placed, unreadable artifact) | clean: scope from the stored AUTOMATIC_PLACEMENT artifact; every store/JSON failure maps to a refusal; the unfrozen job is routed to review before the pass block |
| Partial plus failing gate | clean (only `PASSED_AUTOMATED_CHECKS` reaches the pass block; the test is present) |
| Configuration audit | clean: required key, missing/invalid/duplicate/planner-equal refusals, non-default override, committed-profile sweep; five profiles carry the block |
| Docs | clean: architecture, note, configs README and implementation notes match the code; F1 will need one line |
| Tests | 504 passed in the new/changed suites (`test_slot.py`, `-n 2`); Hypothesis `explore` 78 passed; mutants A (`live` dropped) and B (duplicate ids) killed, E survived (F2); scratch removed |
| Golden digests | not reported (known) |

## Review 2 (delta)

Reviewer 1 (Sonnet 5.5), delta `c2286c13..f65a043f`. Verdict: **PASS**, no P0-P2; one P3 over-refusal residual.

| Check | Result |
|---|---|
| F1 | fixed (reproduced). The review-1 probe (negative, second kind, attribute marked `not_applicable`, plus the same with the check dropped from the report) now gives `plan_bound=False`, `placement_verification_incomplete`; the control with every status `satisfied` still verifies. `check_facts` requires every stored-plan id (`required_ids=plan_ids`) and a status in `_PLAN_STATUSES = {satisfied, violated, unverifiable}` (strict `str`) |
| F2 | fixed: `test_a_record_naming_another_planning_evidence_digest_is_unbound` |
| F3 | accepted residual, now pinned per committed profile (`test_a_verification_block_outside_the_verifier_list_fails_closed_with_a_named_reason`) |
| Regression in changed lines | none found: `add_ids <= set(plan_ids)` and `bool(add_ids)` are kept; the diff touches `check_facts` only. 246 passed (`test_placement_verification.py`, `..._coordinator.py`, `test_automatic_add_config.py`; `test_slot.py`, `-n 2`) |
| Mutants on the new guard | M1 `not_applicable` added to the allowlist: killed. M2 `add_ids <= set(plan_ids)` dropped: killed |

**F4 (P3, over-refusal, reasoned):** `placement_verification.py:337-345`. A ledger requirement the placer answers "not applicable to an image" (`observation_audit.py:103-119`), for example an abstract or non-visual clause such as "cozy mood" or a style word beside "add a lamp", is now never verified, so the job can never end `completed`. It ends `completed_unverified` with `placement_verification_incomplete`. This costs R-261 intent for such prompts but is not a false pass. The reason code does not distinguish it from a failed check, so an operator cannot tell it apart. Optional: a separate closed reason (`placement_plan_requirement_dismissed`). Acceptable as is; state it in `R3-auto-add.md` if it is not already.

Clean: no other dimension changed; golden digests not reported (known). Scratch removed.

## Fix round 2 (QA FEEDBACK F4) - done

- **Change:** `check_facts` keeps a placer-written `not_applicable` in the allowlist (the plan stays bound) and in the required set; `CheckFacts.placer_not_applicable` lists those ids. The judge refuses a missing or duplicate entry, a failed ordinary requirement or a failed preservation check with `placement_verification_incomplete`, and an NA id the independent report did not give `satisfied` with the new `placement_verification_unconfirmed_not_applicable`. Invariant unchanged: verified implies every stored-plan id reported once and `satisfied` by a verifier outside the placer set.
- **Tests:** per-kind test rewritten (pass on `satisfied`; `not_applicable`/`violated`/`unverifiable` give the new reason; dropped or duplicated gives incomplete); `test_add_a_lamp_cozy_mood_passes_only_when_the_verifier_confirms_the_mood`; two `REFUSALS` rows; the oracle property draws `placer_not_applicable`; the status property also asserts the allowlist; coordinator pass for an entity and a count marked NA (frozen registry keeps the id applicable, report `satisfied`) and the dismissed-requirement e2e now expects the new reason.
- **Finding (needs a PM decision, not changed here):** in the real pipeline a placer `not_applicable` id is frozen inapplicable (`support_assembly.py:549`), and `verification_contracts.py:297-299` forces the verifier to report `not_applicable` for an inapplicable requirement (`correction_pipeline.py:302`, `result_gate.py:519` enforce the same). So the cozy-mood job still ends G17 `completed_unverified`, now with the distinct reason, until the freezing of placer-NA ids upstream changes.
- **Checks:** `test_placement_verification.py`, `..._coordinator.py`, `test_automatic_add_config.py` 250 passed (`test_slot.py`, `-n 2`); `--hypothesis-profile=explore` on the property/iff tests 7 passed; mutants (scratch copy, `-x`): judge unconfirmed check dropped, NA ids not tracked, NA uses the incomplete reason: all KILLED; `ruff check` clean; mypy on the module clean. Docs: `R3-auto-add.md`, `architecture.md`, `implementation-notes.md` (one line each).

## Integration with R3-CONFIG-499 (merge of r3-merge-20261023 at a99597a7)

- **Conflict:** only `implementation-notes.md` (two adjacent 2026-10-28 entries): both kept, T-CFG first, then T-PLACE; no markers left.
- **Pins recomputed with each test's own procedure (digest lines only):** `test_auto_reference_off_golden` 3 (dev, linux-h200, correction.example), `test_call_limit_null` 7 stacks, `test_vlm_provider_neutral` 8 compositions (its chain now also restores the three T-CFG values and deletes `post_edit_verification`), `test_object_fit_config` 9. The last three tables were already stale at the T-CFG tip (T-CFG re-pinned only the golden test). Each table carries a comment with the cause, the before pins and the reduction that reproduces them. No non-digest change was needed.
- **Checks:** 18 pin failures before the re-pin (9 more in `test_object_fit_config` found by the config group); after it the four pin files 747 passed, the T-PLACE and T-CFG focus run 4315 passed, the config/profile/digest group 3274 passed bar those 9; sweep `test_automatic_gate_sweep.py` 6 passed against the merged tree (copy deleted).
