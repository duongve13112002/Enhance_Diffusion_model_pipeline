> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 merge review (Claude Opus 5.5, high-risk second reviewer)

Agent review under user delegation (decision 176c). This review covers the merge resolution `59f5541` (`557667e` into `4d3bee1`, merge base `b224098`) only. It did not re-review either accepted parent. The GPT-6.1 Sol review ran in parallel without coordination.

## Verdict: FAIL (one P2, fail-closed; PM triage)

The textual conflict resolutions are correct. Every security, authorization, deadline, cancellation, parser and cleanup check on both sides of the 13 conflict hunks still runs on the merged path. One automatically merged interaction was missed: A3's absent-object ADD synthesis (user decision 162b) still spends a Qwen placement call under `approved_scope`. Integration (decision 148) forbids that call, and the ADD it produces can never be authorized. The result is fail-closed, so no authorization is wrong. But one parent's accepted invariant is skipped, and the other parent's accepted feature can never succeed.

## Findings

### F1. P2: A3 absent-ADD synthesis bypasses integration's "approved_scope spends no placement call" rule and produces an ADD that cannot be authorized (reproduced)

- **Bug class:** semantic merge conflict (identity and binding / failure paths). A check that exists in one parent is skipped by the merged control flow.
- **Location:**
  - `src/image_correction/auto_reference_synthesis.py:729` (gate is `approved_scope`) and `:815` (`placement.transport(...)` Qwen call).
  - The `src/image_correction/requirement_runtime.py:361-367` resolution composes placement limits even when `placement_semantic_guard` is absent.
  - The integration side refuses at `src/image_correction/placement_authority.py:259` (`policy.placement_approval != "review_required"`), `reviewed_authorizations.py:1106-1113` (registration and every load) and `support_assembly.py:704-711`.
  - The integration invariant is stated at `audit_service.py:461-467`: "No request policy places autonomously, so `approved_scope` spends no placement call". It is tested by `test_missing_object_placement.py::test_approved_scope_spends_no_placement_call_and_routes_to_review`.
- **Root cause:** A3 was built on `b224098`, where an `approved_scope` ADD executed without registry authority. Integration's R3 I1 (decision 148) makes every content-introducing edit require a registry-resolved, attested F4 placement authority. That authority accepts only a `review_required` policy, an exactly one-ADD plan and an exact plan hash. A3's `_synthesize_absent` refuses every policy except `approved_scope`. No policy value therefore yields an executable synthesized ADD. The merge kept both rules without reconciling them. The resolver recorded only the fixture symptom, in "Observed semantic incompatibility", not this production path.
- **Steps (reviewer probe, CPU, labelled A3 doubles):**
  1. Use the canonical `.venv` Python with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH=<wt>/src`; the import origin was asserted.
  2. Using `tests/unit/test_auto_reference_synthesis.py` helpers, call `_decide([_keyword("K1", CAT_ID, "absent", query="cat")], settings=ADD_ONLY, placement=_placement(ScriptedPlacement(reply=cat_reply()), max_extra_calls=0))`. `POLICY` is `approved_scope`.
  3. Build a `RegistryResolvedPlacement` that exactly matches the synthesized plan. This is the best case: plan hash, edit ids, placement region ids and policy hash all match, as if attested. Call `placement_authorizes_plan(authority, result.plan, POLICY)`.
  4. Repeat step 2 with `placement_approval="review_required"`.
- **Observed:**
  - Step 2 returns `('reference_edit', 'synthesized_edit', None)`, with 1 placement Qwen call spent and edit `edit_autoref_k1` (`add`); `plan_content` is `introduces`.
  - Step 3 returns `False` even with the exactly matching authority.
  - Step 4 returns `('text_only', 'placement_not_permitted', ...)` with 0 calls.
- **Expected:** after the merge, one coherent rule. Either:
  - an absent-keyword ADD is refused before any placement call, with an honest code, as integration does for the auditor path; or
  - synthesized ADDs go through proposal publication and F4 attestation, so they can execute.
- **Concrete wrong outcome:** with `correction.references.mode: auto`, `synthesize_absent_add: true` and a deployment that permits `approved_scope` (a non-default `policy.placement_approval`; all tracked profiles use `review_required`):
  - each absent keyword spends a Qwen placement call that integration's accepted invariant forbids;
  - the job reaches human review with a "synthesized_edit" ADD plan;
  - every registration then fails with `addition requires attested placement authority`.

  Decision 162b's feature can never execute. The "A3 synthesis on/off measurement" listed next in `tasks/STATUS.md` would measure only refusals. The same skip applies to integration's S8 rule (no guard means no placement call). With `placement_semantic_guard` absent, A3 still composes `EMPTY_SEMANTIC_VETOES` limits and spends the call.
- **Minimal fix (needs a PM/user decision, because decisions 148 and 162b conflict):**
  - **Conservative option:** in `_synthesize_absent`, refuse with `placement_not_permitted` / `PlacementCode.NOT_PERMITTED` before the call. Add a regression asserting zero transport calls for `approved_scope`, and record 162b as blocked by 148.
  - **Alternative:** a redesign that publishes the synthesized placement as a proposal for F4 attestation.
  - Either way, compose A3 placement limits only when the semantic guard is configured, matching S8.
- **Sibling sweep:**
  - Mismatch REPLACE/ATTRIBUTE synthesis is unaffected: `test_automatic_material_never_bypasses_the_attested_addition_gate[replace]` resolves.
  - The Gemini route has the same registry gate, so it shares the refusal and is equally fail-closed.
  - No other A3 site constructs `PlacementLimits`. The only factory is `requirement_runtime.placement_limits_from_settings`, and the auditor path keeps S8.
  - No path executes an unattested ADD, so there is no authorization weakening.

## Non-blocking notes

1. **`correction_production._candidate_flux_budget_fits` (`:744-774`):** the merge added first-input-refusal propagation, which neither parent has. The function has no production caller in either parent or in the merge; only tests call it. The live pre-review path (`:374-424`) already implements R3-RESID precedence. The change is harmless, but it is new semantics in a test-only helper. Consider deleting the helper rather than extending it.
2. **Reviewer mutant M2 survived (test gap, not a merge regression).** Deleting `support.pop("auto_references", None)` at `reviewed_authorizations.py:1925` passes 145 focused tests. Stored authorization bytes would then silently gain `"auto_references": null`. No exact-bytes test pins the v2 payload with the A3 route-attempt fields present. The line is A3's unchanged intent; the gap is likely inherited from the A3 parent. Suggested follow-up: an exact-bytes v2 authorization pin.
3. **`support_assembly._expired_support_input` (`:421-432`, integration side):** it rebuilds the work without the private `_auto_reference_use` but keeps `auto_reference_assignments`. This is harmless today because `CorrectionPipeline.run` returns at the support status (`correction_pipeline.py:703-717`) before `_use`. A future change that calls `_use` earlier would report `auto_reference_authority_revoked` instead of `support_deadline_expired`.
4. **`prepare_auto_reference_support`:** it is bounded by the candidate deadline, not the support deadline, which is A3's unchanged choice. The merged route then correctly runs the work under the candidate deadline (`openai_images_correction_route.py:585-599`). The Gemini route also merged consistently (`gemini_correction_route.py:428-448`).

## Coverage table

| Dimension | What was checked and how | Result |
|---|---|---|
| Conflict hunks (13 files) | `git show --remerge-diff 59f5541`; read each resolution against both parents (`git show <parent>:<file>`) | All unions correct; no parent check dropped |
| `openai_embeddings._embed` | Compared the base, both parents and the merge. A3 removed `asyncio.shield` deliberately (admitted work revokes on cancel); the integration `acknowledged` tuple is retained | Correct; `test_r3_a3_merge` cancel/ack matrix passes |
| Images and Gemini route deadline union | Read the merged route; candidate deadline copied into work and then finalized; Gemini auto-merge consistent | Correct; mutant M1 (`binding.runner(binding.work)`) killed |
| `reviewed_authorizations` binding/encoder | `ledger`/`audit_plan`/`auto_references` all returned; relation v2/v3 projection and route-field pops both applied | Correct; mutant M3 (keep `relation_envelopes`) killed; M2 survived (note 2) |
| `requirement_runtime` semantic guard | Configured guard passed into A3 placement limits; S8 auditor rule kept | Correct for vetoes; S8/148 skipped on the A3 synthesis path (F1) |
| Mandatory attested ADD authority (invariant 1/2) | Traced I1 gate in registry, support assembly and `placement_authorizes_plan`; probe with exact-match authority | Gate intact and never bypassed; F1 is the fail-closed incompatibility |
| ADD fixture changes (invariant 2) | Scanned `auto_reference_placement_fixture.py`, `reviewed_placement_fixtures.py` and the merge diff of `test_auto_reference_execution.py` for monkeypatching, private key use or resolver mocks | None: authorizations use real `registry.resolve_placement`; no production authorization file changed by reconciliation |
| R3-RESID precedence | Live `pre_review_check` unchanged from integration; `_candidate_flux_budget_fits` extension reviewed | Intact (note 1) |
| DV2 bounded parsing on new A3 sites | Read the six new `loads_bounded` sites (wire 32, stored 64, purge marker) and the purge marker error mapping | Correct; `test_a3_parser_union_refuses_depth_before_recursive_decode` passes |
| SQL / state machine / protocol versions (invariant 4) | Compared schema constants across base, parents and merge: A3's v8 bump retained, integration unchanged; `editor-worker-1` unchanged; `add_artifact` merges no-clobber publication with A3 purge/terminal checks (`target_created` semantics preserved) | No silent change |
| `test_correction_jobs.py` union | Compared test names (34 = union of both parents), 18 `closing(...)` contexts kept, A3 schema-8 assertions kept | Correct |
| Off-mode golden (invariant 3) | Independent `git archive 4d3bee1 src configs prompts` export; computed `runtime_config_sha256` for dev, linux-h200, correction.example and r1-white-mug in the export and in the merge | All 4 equal the pins and each other; attribution spot-checked with `git log -S` (`b557f49`, `c5ba2c6`, `d48185e`, `c44532d`, `339e4a7`): consistent |
| Config audit (merge delta) | The resolver's merge-delta table rows were reviewed. No new setting or default. The one non-default override test exists (semantic veto) | Adequate; F1 needs one new regression (zero-call refusal) |
| Lifecycle / cleanup | Reviewer scratch (`.tmp/review-a3merge-opus`, 39.2 MB, 0 reparse points) deleted; mutated files restored and hash-verified | Clean |
| Secrets | `.secrets/` not touched; no provider, network, model or GPU calls | Clean |

## Commands and results (CPU unit / mock_contract only)

- `pytest -n 2` on `test_r3_a3_merge.py`, `test_auto_reference_off_golden.py`, `test_auto_reference_a9.py`, `test_auto_reference_synthesis.py`, `test_correction_jobs.py` and `test_auto_reference_execution.py`: **201 passed, 1 skipped** (directory links unavailable), 121 s.
- `pytest -n 2` on `test_openai_images_correction_route.py`, `test_gemini_correction_route.py`, `test_reviewed_authorizations.py`, `test_openai_embeddings.py`, `test_auto_reference_config.py`, `test_flux_correction_prompt_budget.py` and `test_auto_reference_authority.py`: **373 passed, 2 skipped** (FLUX tokenizer absent), 606 s.
- Profile digest probe (4d3bee1 export versus merge): 4/4 equal to the pins.
- F1 probe: output as quoted above.
- Mutants (3, focused tests only, `-x -n 2`):
  - M1: killed (2 failed).
  - M2: survived (145 passed).
  - M3: killed (2 failed).
- `not_run`:
  - ruff, mypy, full suite and CI (PM: clean / code freeze);
  - the 16 known missing-`.venv` residual nodes;
  - live GPU, model and provider runs;
  - exploratory Hypothesis profile (no new grammar in the merge delta).
- Environment: canonical `.venv` Python; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `-o pythonpath` set to `<wt>/src`; import origin asserted; basetemp and TEMP under `<wt>/.tmp/review-a3merge-opus/` (deleted).
- Final `git status --short`: only this file and the parallel Sol review file.

## Handoff

- **Current status:** REVIEWING. Second high-risk review: FAIL on F1 (P2, fail-closed), pending PM triage.
- **What was already done:** all conflict hunks verified; focused tests (574 passed); golden pins independently reproduced at `4d3bee1`; three mutants; F1 reproduced by probe.
- **What the next agent must do:** the PM decides F1 (148 versus 162b): either the conservative zero-call refusal plus regression, or a redesign of synthesized ADD through F4. Consider an exact-bytes v2 authorization pin (note 2). Do not run the "A3 synthesis on/off" measurement until F1 is decided.
- **What must not be repeated:** re-review of the conflict hunks and the golden derivation (verified above); M1/M3 (killed).
