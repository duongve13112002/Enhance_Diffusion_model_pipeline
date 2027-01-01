> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ADD-OPTIONS attempt 1 review (Claude, `opus-addopts-rev`)

Reviewer: `opus-qa-high` (Claude Opus 5.5, effort high). Single pass (decision 112), first of two reviewers. Scope: `7bbbdc12..1e8bff52` (35 files, +4772/-126). R-193..R-195, R-235, R-050, R-248, R-073.

**Verdict: ACCEPT.** There are no P0-P2 findings. All findings below are P3 or nonblocking notes.

## Findings

| # | Sev | Location | Finding | Evidence | Minimal fix |
|---|---|---|---|---|---|
| 1 | P3 | `correction_review_operator.py:1460` | No test isolates the first mint guard (`eligible = eligible[:1]`). Mutant M1 removed it and `test_placement_replan_mint.py` still passed (5 passed). At cursor 0 both routes are eligible (probe: `eligible (0, 1)`). Route 1 is refused only by the second guard: `register_human_reviewed_plan` at `:1095` raises `OperatorReviewError`, and the mint loop at `:1643-1646` breaks. There is no wrong result: the guards are redundant (defence in depth). | reproduced (mutant + probe print) | Assert in a test that the cursor-0 mint never calls `register_human_reviewed_plan` with `_route_index=1`, or keep this as accepted redundancy. |
| 2 | P3 | `auto_reference_stage.py` `judge_negation` | `assert negation_judge is not None and ...timeout_seconds` is the only runtime check inside the closure, and `python -O` strips it. It is unreachable today: the constructor requires a judge exactly in `vlm` mode, and the config requires a timeout exactly in `vlm` mode. | reasoned | Optional: an explicit `if ...: raise ValueError`. |
| 3 | P3 | `correction_jobs.py:533-540` | The store-level allowlist exception is keyed on state, reason string and index only, with no config or "placement job" context. Only the coordinator emits `placement_replan_required`, and only under `_replans_placement`. Human mode never forbids that target anyway. | reasoned | None needed. Optional: a comment naming the coordinator as the only emitter. |
| 4 | P3 (suspicion, not proven) | `correction_runtime.py` `_run_placement_replans` | A re-plan VLM call on recovery or loop runs from `run_candidates`/`authorize_automatically`, not under the planning admission slots that bound first-plan calls. The VLM endpoint's own backpressure still applies. I found no concrete over-admission result. | reasoned | Confirm in the concurrency task whether re-plan calls should take a planning slot. |
| 5 | P3 | `config.py` option 3 | `flux_reference_ceiling: 4` with `reference_hard_limit: 3` changes `runtime_config_sha256` without changing behaviour, so it forces a conservative requalification. | reasoned | None (conservative). |

## Coverage

| Dimension | Result | Basis |
|---|---|---|
| Option 1 route-k binding (record by `route_chain[k]`, evidence `placement_route` == (k, service, record capability), bundle by plan sha) | clean | Code read of `automatic_placement.py` (`planning_route`, `replan_artifacts`, `accept_replanned_placement`) and registry `_verified_automatic`. Tests pass. Hypothesis `planning_route` explore passes. |
| Grant minting for the cursor route only | clean (two guards, finding 1) | `:1458-1460` plus `:1095`. Mutant M1 and probe. |
| Resume (stored re-plan evidence reused, no second VLM call) | clean | `stored_replan_evidence`; production test 6.1 passes. |
| Store `AWAITING_ROUTE_AUTHORIZATION` exception: minimal, unreachable by other reasons or states | clean | Predicate requires `CANDIDATE_QUEUED` → `AWAITING_ROUTE_AUTHORIZATION`, the exact reason, and `type(candidate_index) is int and >= 1`. Mutant M3 (reason clause dropped) was killed. The 6 refused forms are tested. |
| G25/G34/G37 settlements; cancellation precedence | clean | `_settle_mint_exit` maps only TERMINAL to G25 and keeps HARD G34. `_settle_stopped_mint` gives G37 when re-planning, and `settle_automatic_exit` lets cancellation win. Tests cover cancel before and during a re-plan. |
| Extra-call budget (decision j) | clean, conservative | `_repairs_spent` counts by file name and over-counts observation repairs. `extra_call_budget=max(0, max - spent)`. |
| Recovery path | clean | `settle_resting_automatic` → `authorize_automatically` → `run_candidates` → `_run_placement_replans`. A non-advancing cursor ends G09. `automatic_resting_jobs` includes the rest state. |
| Human-review isolation | clean | `register_human_reviewed_plan` refuses non-automatic callers on automatic placement jobs (`:1053-1058`). |
| Option 3 ceiling validation, artifact-bound 4, capability truthfulness | clean | A non-default ceiling is refused off `flux2_klein_native_mask`, and `hard_limit > ceiling` is refused. The Images Edit binding refuses `max_reference_images` above the served hard limit. The private HTTP report requires `exercised_reference_count == hard_limit` (`flux2_private_http.py:794`). Only a live report can advertise 4. |
| Option 4 parser (unknown, malformed, duplicate or missing ids, wrong digest, non-finite, depth, size) | clean | `parse_negation_verdicts` is a strict allowlist through `loads_bounded`, and any failure returns None. Hypothesis explore passes (2 properties). Mutant M2 (`unknown` kept) was killed. |
| Option 4 request binding | clean | The request sha must equal `ledger.original_prompt_sha256` before any call. The reply must echo the digest. The reply sha must equal the sha of its content (`_bound`). The stored reply is verified at the registry (stage `negation_judgement`). |
| VLM never overrides the reviewed-ledger negative scope | clean | `_exclusion` (ledger negative scope, REMOVE, counts) runs first. Only rows with `reason is None and query.spans` are asked. Evidence binds `negated` and `unknown` to exclusions and `affirmed` to keywords. |
| Multilingual cases | clean | `test_correction_negation_judgement.py` covers vi/ru/ar/th/ja (stopped by the ledger scope, 0 calls), zh (judged), and German "ohne" (judged). |
| Defaults byte-identical | clean | Every new key uses `exclude_if` at its default. Golden, hash-scope and depth suites pass. The default route-0 record carries no policy key (implementer test). |
| Evidence binding and hash scopes | clean | The new module is listed in the 4 main manifests, and capacity-one derives from them. Stale families are listed below. |
| Option 2 deferral truthful, nothing reachable | clean | No `placement_mode`, `editor_placed` or `pass_policy` appears in the `src`/`configs` diff. The deferral reasons in the task file match the code (`audit_plan.py` PLACEMENT region requirement; the GLOBAL permission risk). |
| Secrets, security | clean | No credential handling changed. The prompt treats payload text as data. Reasons are not stored. |
| Configuration audit rows | clean | Rows for options 1, 3 and 4 have config, validation, `dev.yaml` profile and override/refusal tests. Literals are classified (`_MAX_RESPONSE_CHARACTERS` safety-bound, template artifact-bound, `FLUX2_KLEIN_MAX_REFERENCE_IMAGES` artifact-bound). |
| Lifecycle and cleanup | clean | The judge leases and releases the audit client per call. No new process or worker. |
| Docs | deferred by rule | Docs are written once, at acceptance (decision 113). The task file lists the docs to update. |

## Stale qualification families (implementation digest changed)

- FLUX private HTTP.
- Gemini reference smoke.
- Images Edit served evidence, and the capacity-one qualification derived from it.
- Qwen21 qualification.
- Embedding live smoke (`config.py`).
- Gemini smoke (`config.py`).
- Editor concurrency smoke (`editor_service.py`).
- FLUX service concurrency smoke (`editor_service.py`, `flux2_editor.py`).
- FLUX reference smoke and FLUX smoke (`flux2_editor.py`).

## Pending decisions

| Decision | View |
|---|---|
| (a) Mint only the cursor route | Keep. It is enforced twice (finding 1). |
| (b) A re-plan or k≥1 mint refusal ends G25, and HARD keeps its gate | Keep. It matches the exhausted-chain behaviour under `primary_only`. |
| (c) Route-0 consumers keep reading route-0 kinds | Keep. Settlement ranks stored candidates and never re-resolves. |
| (d) Cursor k≥1 with no route-k record makes the registry raise | Keep. It is fail-closed (never "not placement"). |
| (e) The placement prompt is route-agnostic; binding is by identity plus fresh replies | Keep. The Vast A/B should measure how often greedy decoding repeats route-0 boxes. |
| (f) Base re-plan calls are not charged to `max_extra_vlm_calls`; time bound is min(planning budget, deadline) | Keep. The count is bounded by chain length. Record this in the docs at acceptance. |
| (g) Raw responses go to `vlm/replan-<k>/` with ids `vlm-r<k>-` | Keep. |
| (h) `eligible[0] != cursor` gives G34 | Keep. |
| (i) Bundle selected by `audit_plan_sha256` (dedupe) | Keep. Binding is record + evidence + grant. |
| (j) Repairs spent counted from file names | Keep. It over-counts, which is conservative. |
| (k) One `placement_editor_seed` for every route | Keep. A per-route seed would be a new key. |
| (l) A resumed re-plan reuses stored evidence | Keep. |
| (m) A reviewable route-0 candidate still ends G17 | Keep. It avoids discarding a delivered candidate for one that cannot be verified. |
| Option 2 deferred, with the route predicate proposed | Keep the deferral. It is truthful, and nothing is reachable. It needs its own high-risk task with a contract change. |
| No `vlm_stage` key (judge on the audit-stage client) | Keep. There is no ignored setting. A second stage would need a new lease path. |
| Option-4 call not charged to the extra-call budget; `calls <= 1` | Keep. |
| Ledger negative scope first | Keep. Note for the user: in `vlm` mode the VLM `affirmed` also replaces the word-list proof in supported languages (as designed in the task). If false passes must be minimised further, consider requiring both proofs in supported languages. This is a product choice, not a defect. |
| `REPLAN_*` artifact kinds | Keep. Route-0 consumers are unchanged and defaults are byte-identical. |
| Store allowlist exception | Keep (finding 3, P3). |
| `vlm_reply_invalid` replacing `negation_binding_invalid` | Keep. One code for every invalid reply; the job reason is `negation_scope_unproven`. |

## Commands run (once each, through `test_slot.py`, `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src`, basetemp and TEMP under `.tmp/rev/`)

- Import origin: `image_correction` loaded from `<worktree>/src/image_correction/__init__.py`.
- Focused suites, with `-n 2`:
  - Files: `test_placement_replan.py`, `test_placement_replan_mint.py`, `test_placement_replan_production.py`, `test_correction_negation_judgement.py`, `test_flux_reference_ceiling.py`, `test_automatic_add_config.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_auto_reference_off_golden.py`.
  - Result: **520 passed**, 1 warning (starlette deprecation).
- `--hypothesis-profile=explore` on `test_planning_route_accepts_only_a_well_formed_route` and the 2 negation properties: **3 passed**.
- Mutants, on a scratch copy of `src/tests/prompts/configs/contracts/scripts/tasks` plus `pyproject.toml`, focused tests, `-n 2 -x`:

| Mutant | Change | Result |
|---|---|---|
| M1 | `correction_review_operator.py:1460`: drop `eligible = eligible[:1]` | **survived**. Equivalent: the second guard at `:1095` refuses it (probe confirmed). See finding 1. |
| M2 | `auto_reference_keywords.py:74`: map `"unknown"` to `None` (kept) | killed (1 failed) |
| M3 | `correction_jobs.py:538`: drop the `reason_code == PLACEMENT_REPLAN_REQUIRED` clause | killed (1 failed) |

## not_run

- Ruff and mypy: per decision 120, the author and the PM run these once, and I had no concrete suspicion.
- Full suite: Ubuntu CI is canonical, and worktrees never run the full suite.
- Live VLM, FLUX and Images Edit: the brief forbids GPU, provider and network calls. Doubles are not live evidence.
- Windows and Ubuntu CI dispatch: PM-owned.
