> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-ADD-EDITOR-PLACED attempt 1 review (Claude, `opus-edplaced-rev`)

Reviewer: Claude Opus 5.5, effort high, single pass (decision 112). Scope: `e7567783..e1e86e3c` (46 files). Requirements R-193..R-195, R-235, R-050, R-248, R-073, R-218; decisions 289a, 291a, 297a, 148, 282, 185/186/191, 130.

**Verdict: RETURN** (one P2, F1). Everything else is clean or nonblocking.

## Findings

| Id | Sev | Location | Evidence | Observed vs expected | Impact | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P2 | `correction_review_operator.py:2021-2022` vs `candidate_coordinator.py:1282,1379-1392`, `correction_runtime.py:1380-1390` | **reproduced** (function-level probe): chain `(flux2-alpha, qwen-none)`, semantic mode, `editor_placed=True`, `mask_free=lambda s: s=="qwen-none"`. `_first_eligible_service_id` gives `qwen-none`; `deterministic_composite.first_eligible_route_index` over the same facts gives index 0 (`flux2-alpha`). | The mint authorizes route 1. `require_current_route_authorization` expects route 0, so `CorrectionRuntimeError` gives G36 `automatic_authorization_refused` (code path reasoned). Expected: run `qwen-none`, or G34 if no mask-free route remains. A sibling fault (reasoned): chain `(none, alpha, none)`; after route 0 ends NOT_COMPLETED, the coordinator's next ordinal is mask-bound and unminted, so the job ends G09/G36 and route 2 is never tried. | No false pass and no widened permission (support preflight still refuses mask-bound routes), but fallback is inconsistent with the mode. An eligible route never runs, and the end reason is not the documented G34. The coordinator comment at `:1280-1281` ("cannot disagree") is false, and so is the docstring at `test_editor_placed_routes.py:5`. Pre-mortem 3.1/3.3 lacks its planned coordinator test. | Give the coordinator the same mask-free predicate. For example, add a stored editor-placed fact (from `_stored_scope_facts`) plus the route's qualified `mask_transport` to `first_eligible_route_index`, and skip mask-bound routes in both `require_current_route_authorization` and the per-ordinal advance (`:504-560`). Add a two-route coordinator test (`[alpha, none]` runs `none`) and a three-route fallback test. |
| F2 | P3 | Task file "Stale evidence" (`R3_ADD_EDITOR_PLACED_TASK.md:205`) | **reproduced** (grep of path-form scopes): `scripts/wp9_gemini_diagnostic.py:61-79` hashes `config.py`, `observation_audit.py` and `audit_plan.py`; `scripts/wp10_vlm_live_requalification.py:54-60` hashes `config.py`, `requirement_runtime.py`, `audit_service.py` and `visual_composition.py`. All of these changed. | The list omits the WP9 Gemini diagnostic and WP10 VLM live requalification families. | Documentation only; the hash binding itself still detects staleness at use time. | Add both families to the stale list (PM, at integration). |
| F3 | P3 | `correction_pipeline.py:2398` | **reproduced**, reviewer mutant MR2 (`==` exact reason replaced by `in`) **survived** on `test_editor_placed_pipeline.py` + `test_editor_placed_coordinator.py` (15 passed). | Code is correct, but nothing pins it. Under `unverified`, a base NEEDS_REVIEW result (for example a mandatory requirement UNKNOWN) gets reasons `(x, editor_placed_preservation_unverifiable)`. Under the mutant it would settle and exit G38 COMPLETED_UNVERIFIED with an unproven requirement. | Silent-regression risk on the G38 scope. | Add a test: an unverified-policy result with a second reason is not `editor_placed_settled` and does not exit G38. |
| F4 | P3 | `candidate_coordinator.py:1376` | **reproduced**, reviewer mutant MR1 (`not self._is_placement_job(job_id)` replaced by `True`) **survived** (`test_editor_placed_coordinator.py` 6 passed). | Equivalent under current invariants (reasoned): a placement child resolves through its publication (`reviewed_authorizations.py:637-642`), never the editor authority, so support refuses an editor-placed plan there. The guard is defence in depth and untested. | None today. | Optional: one test with a stamped result on a placement child. |
| F5 | P3 | Pre-mortem 6.1 | **reasoned**: no `test_editor_placed_*` test covers rounds. Behaviour is correct by inspection: `_run_edit` verifies against the unretargeted request (`correction_pipeline.py` ~1191-1196), and `edit_rounds` passes empty prior masks. | The planned "rounds test" is absent. | Coverage gap only. | Add a two-round test asserting the exterior and technical `source_sha256` equal the original source. |

## Coverage

| Dimension | Result |
|---|---|
| Edit-permission widening (GLOBAL, non-ADD, mixed, permission) | Clean. `_validate_editor_placed` enforces 0.6-only, context permission, `type(plan) is AuditPlan`, all regions editor-placed, all edits ADD without references, region/edit target equality, NOT_OBSERVED targets and single ownership. Assembler gives REVIEW on any non-ADD violation. Reviewer mutant MR3 (NOT_OBSERVED refusal disabled) was **killed**. |
| `visual` false pass (unknown, missing, stale, unbound, count, exterior) | Clean. `result_gate.py:364-416`: PASS only with mandatory checks non-empty and all SATISFIED, a typed record, template/source/candidate digests bound and NO_CHANGE; CHANGED gives NOT_COMPLETED. The parser is an exact allowlist with a request-digest echo. A count or negative VIOLATED result never reaches the exterior check. |
| `unverified` always ends (291a) | Clean. PASS is impossible (validator). A settled result exits G38 UNVERIFIED_ELSE_TERMINAL; any other reason takes an existing terminal exit. |
| G17 bypass scope | Clean. `gate_counted` requires automatic exits, the policy stamp, the technical flag and a non-placement job. The stamp exists only via `ResultGateInput.editor_placed`, whose validator ties it to the technical flag, which ties it to EDITOR_PLACED regions. Manual mode keeps the count (tested). |
| Routes: mask-bound refusal, forged NONE | Refusal is clean (`support_assembly._preflight` gives G34 by name). Fix 3.1 is clean: NONE selected on a non-NONE capability gives `mask_transport_unavailable`, with no regression (transport selected = capability transport; the qualification binds transport to `mask_encoding`). **Fallback consistency: F1.** |
| `replan` / `sequential` / composite / audit role | Refused at config (`config.py` model checks, `RuntimeSettings._validate_editor_placed`). |
| I1 authority | Clean. `_resolve_editor_placement` checks the automatic deployment mode, exactly one 0.6 bundle, job state, actor and deadline, request/prompt/policy digests, re-validation with permission and the canonical hash. `editor_placement_authorizes_plan` checks the sentinel key, expiry, policy, ids and hash. Support also binds job, config and approved region ids. |
| Defaults / goldens / dumps | Clean. Mode, block and policy are excluded at default; the model JSON schema stays 0.5 with its digest pinned at base. |
| Plan 0.6 vs stored 0.5 | Clean. The 0.5 path is unchanged; 0.6 requires permission, which only the configured audit or the editor authority grants. |
| Docs / contract / depth inventory | Clean. `AUDIT_PLAN.md` 0.6 row, `prompts/README.md`, `configs/README.md`, example YAML and the depth rows (`parse_exterior_reply` added, `_review_bundle_payload` moved) are all updated. The stale list is incomplete (F2). |
| Lifecycle / timeouts / failures | Clean (reasoned plus tests). The judge deadline is min(timeout, job deadline); an expired deadline means no call; any exception is UNVERIFIABLE; one call, no repair; multipass is refused with `editor_placed_multipass_unsupported`; a missing policy fails `editor_placed_policy_unavailable`. |
| Tests | 171 passed (7 focused files incl. gate/plan Hypothesis, `--hypothesis-profile=explore`, `-n 2`). Reviewer mutants: MR3 killed; MR1 equivalent (F4); MR2 survived (F3). |
| Secrets / network / GPU | None touched; no provider calls. |

## PM decisions (view)

- **Mixed plans give REVIEW:** agree. This is the only fail-closed choice without box evidence for non-ADD edits.
- **No `placement_approval` coupling:** agree. The deployment's automatic mode is the grant, re-checked at resolution. Surface this to the user, because a request policy cannot opt out in editor mode.
- **Box keys inert in editor mode:** agree. They are still required, which is config friction only.
- **G28 stays:** no objection. I did not re-derive G28; no change was observed in its path.
- **No editor seed binding:** agree. The seed is not a permission, and the authority binds job, config, policy and plan; reproducibility is weaker.
- **Shadows count as part of the addition:** acceptable, but risky. A "shadow" lets the judge excuse subtle exterior changes. Only a live VLM evaluation can bound this (`not_run`).
- **Manual mode keeps the hand count:** agree (tested).

**FLUX.2 on 8 GB (reasoned, config and code inspection):** there is no truthful mask-free FLUX.2 route today. The dev route `flux2-klein-images-edit` is `openai_alpha` (`configs/dev.yaml:235-250`), so it ends G34 (or G36 in a mixed chain, F1). The local Klein no-mask capability exists only as the GLOBAL-suffixed capability with global-edit policy (`flux2_image_backend.py:253-275`), so it cannot serve EDITOR_PLACED regions. A truthful route needs one of two things:
- a separately qualified FLUX.2 Images Edit capability with `mask_encoding: none`, a non-GLOBAL capability id and its own qualification evidence;
- a Qwen-Image `none` route (`dev.yaml:290,355,412`), which is not in the dev chain and is unproven on 8 GB.

Until one is qualified, the mode is unusable on the 8 GB dev chain.

## not_run

- Live VLM exterior reading, live editor, GPU, qualification of a mask-free route: no hardware or credentials authorized.
- Full coordinator-level reproduction of F1: the function-level probe plus the code path are cited instead.
- Full suite and CI: worktree rule.
- Ruff/mypy rerun: decision 111, no concrete suspicion.

Scratch `.tmp/rev` (probe, mutant copy) and the test-run `.tmp/hypothesis` and `.tmp/tests` were deleted after a no-link check; no process is left running.
