> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-AUDIT-EDIT: read-only audit of the editing (correction) pipeline

Agent `opus-audit-edit` (Claude Opus 5.5, effort high). Worktree `r3-audit-edit`, detached at `4965b2a3`. Read-only: no source, config, doc or test edit; this file is the only write. D1-D9 of `R3_DECISION_AUDIT_TASK.md` are not re-reported (they still hold; see "Decision 280/281 impact").

## Findings (new, most severe first)

| ID | Sev | Rule (quote) | Location | Observed vs expected | User-facing example | Evidence | Minimal fix |
|---|---|---|---|---|---|---|---|
| A1 | P2 | CLAUDE.md s5 / gate: "A missing row, **ignored setting**, hidden material default ... fails the task"; `contracts/DATA_MODEL.md:26` "`max_edit_rounds` 1; additional rounds need explicit budget/configuration" | `src/image_correction/contracts.py:87` (request `policy.max_edit_rounds`, default 1); only reader `correction_runtime.py:1846` (`>` deployment check); `candidate_coordinator.py:1516-1525` (`_eligible_routes` uses `self._settings.max_edit_rounds` = deployment `execution.max_edit_rounds`); `configs/dev.yaml:1696` (`generation.correction.max_edit_rounds: 1`) passed via `generation_correction.py:192`; `configs/dev.yaml:1909` (`execution.max_edit_rounds: 3`) | Observed: the request value (and the generate-then-correct profile value) is checked against the deployment and then never used; every job gets the full route window (dev: FLUX.2 → Qwen-Image → SDXL). `ge=0` accepts 0, which also changes nothing. Expected: the job runs at most `min(request, deployment)` editor rounds. | A client sends the default policy (`max_edit_rounds: 1`), or the dev generate-then-correct profile sets 1: an automatic `not_completed` FLUX candidate still advances to Qwen-Image and SDXL (3 editor GPU calls, up to 3 × 1400 s). | reasoned (full-path: grep of all `max_edit_rounds` readers in `src/`) | Window = `route_window(ordered, min(policy.max_edit_rounds, execution.max_edit_rounds))`; refuse or define 0; add a non-default override test. Also blocked by 281c (see below). |
| A2 | P2 | Decision 203a: "switch Qwen-Image-2.1 and FLUX.2 Klein routes to `native_only` ... **SDXL keeps composite**"; R-024, R-172 | `configs/linux-h200.yaml:1099-1109` (`sdxl-images-edit: strategy: native_only`), `:1089` (`outside_support_mode: 'off'`), `:1082-1084` (only ordered route); no config rule ties SDXL to composite (`config.py:5393-5413`, `5315-5338`) | Observed: on H200, SDXL output is kept raw and outside-support drift is not even measured; in automatic mode a `passed_automated_checks` SDXL candidate becomes `completed` "candidate_accepted_automatically" (`candidate_coordinator.py:996-1015`). Expected: SDXL uses `deterministic_composite` (zero decoded mismatch outside support), or at least `report` drift. Latent today: the H200 SDXL route still carries the all-zero evidence digest (STATUS residual), so it cannot serve until qualified. | On H200, "make the cup red": SDXL inpainting re-encodes the whole frame through the VAE; the faces and text elsewhere drift, nothing measures it, and the job can report passed. | reasoned (config + coordinator path) | Set H200 SDXL to `deterministic_composite` like dev (`dev.yaml` preservation) or `outside_support_mode: report`; optionally refuse `native_only` for SDXL routes by config validation. |
| A3 | P3 | CLAUDE.md s5 "ignored setting"; `DATA_MODEL.md:27` | `contracts.py:88` `allow_partial_result: StrictBool = False`; no reader anywhere in `src/` | Observed: `true` is accepted and has no effect. Expected: implemented or refused. | A client sets `allow_partial_result: true` expecting a partial result on failure; behaviour is identical to `false`. | reasoned (grep: no reader) | Make it `Literal[False]` until a behaviour is decided, or implement it. |
| A4 | P3 | CLAUDE.md s9 "no attempt leaves a document that contradicts the code" | `docs/editors.md:294` ("list `flux2-klein` first and SDXL second, set `max_edit_rounds: 2`") vs `configs/dev.yaml:1909` (3) and `:1998` (three routes) | Doc states the old dev order/rounds. | A reader expects 2 rounds on dev; the profile runs 3 routes. | reasoned | Update the sentence at the next docs pass (also after 280/281c). |

## Decision 280 / 281 impact (newest decisions; not findings by themselves)

| Decision | What it touches in the editing path |
|---|---|
| 280 (dev GPU runs only FLUX.2) | `configs/dev.yaml:1998` `ordered_service_ids: [flux2-klein, qwen-image, sdxl]`; automatic `not_completed` on a production route advances to the next route (`candidate_coordinator.py:1016-1024`), so a dev automatic job or dev E2E run can execute Qwen-Image and SDXL on the dev GPU. `config.py:7389` forces `execution.max_edit_rounds >= len(ordered)`. The dev Qwen route's capability evidence is from `runs/r2-final/20261006-122105` (`dev.yaml:346-347`), i.e. stale under 280 ("reported as unqualified"). Before 280 the order matched 202e ("FLUX.2 first"). |
| 281a (backend batching for n) | D3: `images_edit_endpoint.py:372-381` refuses `n != 1`. |
| 281b (several kinds in one ADD edit) | D2: `automatic_placement.py:462` (`len(grouped.groups) != 1` → refusal), `observation_audit.py` `MAX_AUTONOMOUS_PLACEMENT_GROUPS = 1`, `config.py:6146` `max_placements_per_audit le=1`. Also needs a sequential option. |
| 281c ("edit rounds" under clarification) | Rounds are implemented only as cross-model route fallback (`route_window`, `config.py:8146-8158`); no same-route re-edit with a fresh observation exists, so "missing kind retried alone next round" has no mechanism; a default of 2 with 3 ordered routes is refused at load (`config.py:7389`). A1 interacts. |
| 281d ("add 3 apples" = 3 more) | `automatic_placement.py:526` and `observation_audit.py` (~3587) `to_add = required_total - visible_count`: total semantics; with 2 apples visible, "add 3 apples" adds 1. |
| 281e (unquantified plural: VLM picks n) | `automatic_placement.py:478-479` `automatic_add_count_unquantified` is terminal. |
| 281f (multilingual automatic ADD) | `automatic_placement.py:410-419` and `observation_audit.py:2356` `ledger_text_closed`: closed ASCII English grammar → `automatic_add_text_unsupported`. |
| 281 "a second mug" | `automatic_placement.py:486`: adds one only when exactly n-1 are visible, else refuses (adds nothing): consistent. |
| 279 | Generation retrieval key/index: no editing-path code touched. |

## Coverage (every checklist row)

| Row | Source | Verdict | Evidence |
|---|---|---|---|
| Model per machine (dev) | 202e, 280, R-023, R-164 | 280 impact (see above); otherwise FLUX first as decided | `dev.yaml:1998` |
| Model per machine (H200) | R-023, R-169, R-201, 202h/i | in-progress as already recorded (SDXL-only order, VLM `qwen35-2b`, routes unqualified); A2 | `linux-h200.yaml:1-12, 1082-1084` |
| No silent substitution | s10, 156 | clean: route fallback is configured, ordered and per-candidate labelled; no model swap | `candidate_coordinator.py:1016-1024` |
| No cloud fallback except Haiku 236 | s10, 236 | clean: Claude escalation needs deployment `allow_cloud`, enabled profile and role switch; planner uses the request's own `allow_cloud`; verification gets `request.policy.allow_cloud`; Gemini route checks deployment and request; dev `allow_cloud: false` | `claude_escalation.py:49-54, 140-159`, `requirement_planner.py:636-637`, `correction_production.py:1042`, `gemini_correction_route.py:190, 243` |
| Fail-closed / no false pass | 192, R-070-076, R-189-195 | clean on traced paths: global edits end `completed_unverified` unless `structure_verified`; ADD candidates end unverified; restart never re-dispatches (automatic → ranked unverified or failed) | `candidate_coordinator.py:860-968`, `correction_jobs.py:2939-3071` |
| Configurability, no ignored settings | s5 | A1 (P2), A3 (P3) | above |
| Hidden material defaults | s5, 278 | D7 (known); nothing new | `contracts.py:89` |
| Concurrency / batching | s8, R-131 | code-level only: per-route `max_concurrent_requests: 2`, dynamic queue; measured overlap still `not_run` (R-131) | `dev.yaml:277, 334` |
| Lifecycle / unload | s8 | clean by config: `unload_when_idle`, `idle_grace_seconds` fixed 0, warm pool forbidden | `config.py:5025-5040` |
| Storage under root | s6 | clean: `output_dir` must be relative under `runs/` with safe segments; store at `./data/correction`, `./runs/corrections` | `contracts.py:217-234`, `linux-h200.yaml:1054-1055` |
| Secrets | s6 | clean on traced code: credentials are passed to clients only, `repr` redacted; no `.secrets/` access by this audit | `claude_escalation.py:65` |
| Evidence binding | R-038, 242 | clean: composite binds source/mask/raw/final hashes; request digest binds request, source and bundle | `deterministic_composite.py:1143-1159`, `correction_runtime.py` `_request_digest` |
| Semantics (objects ... negation, no keyword core) | s10, R-050 | VLM planner core; automatic ADD grammar English-only (281f impact, UQ7 known) | `observation_audit.py:2356` |
| Pixel integrity / composite | s10, R-026, R-038 | clean: zero outside/core mismatch and colour/mode equality enforced, raw retained; A2 for H200 SDXL | `deterministic_composite.py:1132-1139` |
| SAM 3 via Transformers | s10 | clean: `transformers.Sam3Model` / `Sam3Processor` | `sam3_adapter.py:137-140` |
| Verification merge (stricter wins) | 240, 242 | clean: pass < unverifiable < fail, disagreements merge as failed and are recorded | `verification_merge.py:1-60` |
| Quality-gate honesty | 186, 191, 192, 202a/c | automatic `completed` on Qwen self-verification (`independence_scope: trust_all`) runs before the 5 % false-pass target is measured; this is user-decided by 202a/202c, not a finding | `dev.yaml` verification, `candidate_coordinator.py:996-1015` |
| No-op path | R-070 | clean: reconciliation `NO_OP` ends `planning_no_op` before any editor call | `correction_gate.py:361-387`, `correction_runtime.py:1217-1222` |
| Generate-then-correct entry | 202f, R-008, R-165 | A1 (profile `max_edit_rounds: 1` ignored); permissions closed | `generation_correction.py:180-195` |
| Images Edit endpoint | 188a, 278 | D3 known (281a) | `images_edit_endpoint.py:372-381` |

## User questions (one line each)

1. Should a job's "edit rounds" setting (request, or the generate-then-correct profile value 1) limit how many editor models are tried, e.g. 1 = FLUX only?
2. On H200, should SDXL keep `deterministic_composite` as on dev (decision 203a), or did you want `native_only` there?
3. With 280, should a dev job that fails on FLUX stop there (unverified best candidate) instead of falling back to Qwen-Image and SDXL?
4. `allow_partial_result: true` does nothing today: remove it or define what it should return?

## not_run

- No pytest, probe, mutant, Hypothesis run, GPU, model load, network or provider call: findings are `reasoned` from full-path code and config reads.
- Live concurrency overlap, H200 behaviour and the Qwen-route evidence freshness check at load were not executed.
- Disclosure: decisions 279-281 and `STATUS.md` were read from the canonical root (read-only `grep`/`sed`, beyond the one untracked file the brief named); nothing there was written.

## Handoff

- **Current status:** audit complete; 2 new P2, 2 new P3; 280/281 impact mapped to code.
- **What was already done:** traced `correction-serve` → `POST /v1/correction/jobs` → runtime policy checks → planner/escalation → observation audit and automatic ADD → support/SAM 3 → ordered editor routes → technical/visual verification and merge → automatic exits → restart recovery → generate-then-correct handoff; checked `configs/dev.yaml` and `configs/linux-h200.yaml`.
- **What the next agent must do:** get the user's answers to the 4 questions and 281c; then fix A1 (route window from the request/profile value with an override test), A2 (H200 SDXL strategy), A3, A4, together with the D1-D8 / 280 / 281 work.
- **What must not be repeated:** the full trace and the D1-D9 checks; the allow_cloud, composite, verification-merge, recovery, SAM 3 and no-op rows are clean at `4965b2a3`.
