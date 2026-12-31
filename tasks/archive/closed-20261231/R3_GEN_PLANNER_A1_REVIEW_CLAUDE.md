> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-PLANNER a1 review (Claude, opus-qa-high)

- **Reviewer:** Claude Code, Opus 5.5, `opus-qa-high`, effort high (agent review under user delegation; first review, single pass).
- **Candidate:** worktree `.tmp/worktrees/r3-gen-planner`, commit `b7b03e6` against base `7686879` (9 files, +1093/-25).
- **Verdict: PASS.** No P0-P2 defect. Three P3 claim/test-adequacy findings for the PM to fix at integration (wording only, no attempt consumed).

## Findings

| ID | Sev | File:line | Bug class | Exact input or probe | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P3 | `tasks/R3_GEN_PLANNER_TASK.md:132-143` | evidence binding: incomplete requalification list | `probes/scope_probe.py` (imports every `*IMPLEMENTATION_FILES` tuple plus `image_generation.implementation_files()`); read `reviewed_placement.py:455-467` | The list names 9 tuple scopes (all correct) but omits two digest scopes that also change: `image_generation.implementation_digest()` (its closure holds the 5 changed in-scope modules; used by `require_generation_evidence` in qualified mode and `flux2_operations` report `implementation_sha256`), and `reviewed_placement.placement_implementation_sha256()` (whole package, so also `vlm_diagnostic.py` and the new `generation_planning.py`; the claim "in no scope" is false for this digest). Both fail closed on mismatch; no tracked profile sets a generation `evidence_path`, so no tracked profile breaks. | Add the two digests to the requalification list and correct the "in no scope" sentence. | reproduced (probe) + code read |
| F2 | P3 | `tests/unit/test_generation_planner.py:333-335` | test adequacy: tautological assertion | read the test | `consumers = [ledger, ledger, ledger]; len({id(...)}) == 1` is always true; it cannot prove "later stages reuse the ledger". The one-service-call spy (lines 309-332) is real. | Drop the tautology; record "ledger reuse by later stages" as a GEN-PIPELINE acceptance test (no later stage exists in this task). Task file ID-01 row should say "one call proven; reuse deferred". | reasoned |
| F3 | P3 | `tasks/R3_GEN_PLANNER_TASK.md:94` | pre-mortem disposition gap (identity binding) | `probes/bytes_probe.py` key `ledger/True` vs `ledger/False` | ATK-PLAN-ID-03 asks that both the rendered prompt digest and the ledger bind image presence. Rendered digest does (tested). The ledger for the same prompt is byte-identical with and without SOURCE shown. No current consumer caches ledgers (grep: none) and the correction gate always re-plans with its own image, so there is no wrong result today. | Record the ledger half as rejected/deferred with reason, and carry it to GEN-PIPELINE (N078 3.1 passes the generation ledger to correction). | reproduced (probe) |

Sibling sweep for F1: every `*IMPLEMENTATION_FILES`, `implementation_sha256`, `implementation_digest` and `code_sha256` definer in `src/` (17 files). `gemini_smoke`, `editor_smoke` and `flux2_smoke` name fixed file lists without planner modules (unchanged). `embedding_live_smoke`, `editor_concurrency_smoke`, `flux2_service_concurrency_smoke` and `qwen21_qualification.BASE_/SERVICE_` have no changed module (matches the author).

## Notes (non-blocking)

- The facade builds the envelope with `evidence=None`, so `classify_legacy_prompt_format` routes the prompt. A generation prompt such as `entity:fox, attribute:red` takes the structured shortcut (one service call, zero VLM calls). Correction's legacy path behaves the same way. GEN-CONFIG or GEN-PIPELINE should confirm that this is the intended generation format router.
- The `plan_generation_prompt` docstring omits `PlannerBusyError` propagation (nit).
- `RequirementPlanningInvocation.model_json_schema()` changes (`source_image` is now nullable). Grep finds no persisted, hashed or deserialized use of this model (only 3 constructors in `src/`), so the change has no evidence impact.
- NEG-01 and NEG-02 tests check that scripted kinds pass through. The pre-mortem's `target_count == 3` and protect-disposition checks belong to downstream tasks.
- Hypothesis exploration: the author's 3 properties and my 3 probe properties each ran 2000 examples under `explore`, with no failures. Arbitrary Unicode inputs included Cc/Cf, BOM, zero-width, NUL, CRLF, NFC/NFD and JSON- or typed-looking prompts. For each input, the facade either refuses with `ValueError` before any provider call, or returns a ledger bound to `sha256(raw.encode("utf-8"))`, `gen-1-original` and no enhanced id. Every trusted ledger's requirement texts are slices of the raw prompt. A service with `include_source_image=true` refuses every input with zero admission, rejection, active or completed counts.

## Coverage

| Dimension | Result | How checked |
|---|---|---|
| Invariant: include=true without image refused before admission/render/provider | clean | Code read of `plan()` pre-check (`requirement_planner.py:453`), render check (`:923`), guard (`:226-240`), Qwen (`:87`, before client context), Gemini (`_validate_request`, before loader), Claude (`:60`, after the existing consent check), `planner_stage` (render refuses first), and the gate (`__post_init__` → `_validate_planning_identity`). Grep of every `source_image` and `RequirementPlanningInvocation` use in `src/` and `scripts/`, which surfaced no missed consumer: `gemini_requirement_provider` is a wrapper with no image access, `sprint4_evaluation` and `audit_service` use `AuditInvocation`, and scripts always pass images. Probe properties and concurrency probe (refusals consume no capacity). |
| include=false never sends an image | clean | Byte probe: Qwen `images=[]`, Gemini no inline bytes, Claude a single text block, diagnostic `images=[]` |
| No silent text-only fallback | clean | Mutant R1 (Claude silent degrade) killed |
| Correction byte-identical | clean | `probes/bytes_probe.py` run on a `git archive 7686879` export and on the candidate, with a real 64x64 PNG, include true and false. Rendered prompts (normal and fallback), Qwen kwargs, Gemini `generate_content` call, Claude `messages.create` kwargs, diagnostic `VlmStageRequest`, invocation dump, and service results (COMPLETE and deadline-review ledgers) are all identical. Only the invocation JSON schema differs (expected). |
| `generation_planning`: one call, original-only, binding, trust predicate | clean (F2 on reuse claim) | Code read; `is_trusted_generation_ledger` matches `observation_audit._require_complete`, with the other two conjuncts implied by `RequirementLedger` validators (`requirement_ledger.py:307-312,372-374`, verified); requirement sources are bound to the original by `:325-327`. Mutant R2 killed. Explore properties. |
| Unicode/whitespace/CRLF/identity attacks | clean | Explore properties above; `request_id` probes (`"g"*200`, empty, space, Arabic-Indic digit) are refused before any provider call |
| Evidence hash scopes | F1 | Scope probe; read of `images_edit_served_evidence._require_current_files` (stale evidence fails closed, never silently passes); `test_evidence_hash_scopes.py` passes; tracked profiles have no generation `evidence_path`; `runs/` is not in the worktree |
| Concurrency/lifecycle | clean | Author's CON tests; probe: 20 concurrent refusals take no slot; mutant R3 (check moved after admission) killed |
| Configuration audit | clean | No new setting; `include_source_image` refusal tested (service, render, providers, facade); literal classes correct (`planner_source_image_missing` protocol-bound, messages protocol-bound, facade role/None safety-bound); no numeric, path or model literal added |
| Security/secrets | clean | No secret handling changed; Claude consent check still runs before image handling; tests use dummy keys; `ANTHROPIC_*` stripped in my runs |
| Research evidence table | clean | Present; installed versions match (openai 3.13.0, google-genai 2.23.0, anthropic 1.12.1) |
| Pre-mortem table | F3 | Every GEN-PLANNER attack (12) is mapped; PROT-03 rejection is justified by byte binding |
| Tests real | F2 | Read all 35 tests; assertions are real apart from F2 |
| Docs | clean | Docs-once rule: only the task file is edited; code comments match behaviour |
| Cleanup | clean | My scratch reduced to `.tmp/r3gp-review-opus/probes/` (≈225 KB); worktree `git status` clean |

## Mutants (copied allowlist tree: src, tests, configs, prompts, contracts + pyproject.toml; focused `test_generation_planner.py`, `-n 2`)

| ID | Mutation | Result |
|---|---|---|
| R1 | `claude_requirement_provider.py:60` → `invocation.source_image if prompt.include_source_image else None` (silent text-only degrade) | KILLED (`test_providers_refuse_include_without_image`) |
| R2 | `generation_planning.py` drops `or ledger.enhanced_prompt_id is not None` | KILLED (`test_plan_generation_prompt_rejects_unbound_ledger`) |
| R3 | `requirement_planner.py:453` refusal moved after the admission counters (leaks `_inflight`) | KILLED (`test_service_refuses_include_source_image_without_image[...-True-False]`) |

Author mutants M01-M10 sampled by reading; they are consistent with the tests named.

## Commands (project `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH`/`-o pythonpath` = tree `src`, TEMP/TMP and basetemp under `.tmp/r3gp-review-opus/`, `ANTHROPIC_*` removed, pytest via `.tmp/pm-scripts/test_slot.py`)

| Command | Result | Class |
|---|---|---|
| import origin check | `...r3-gen-planner\src\image_correction\__init__.py` (copy tree for mutants/probes) | static |
| `pytest -n 2 --hypothesis-profile=explore tests/unit/test_generation_planner.py tests/unit/test_review_gen_planner_probe.py` (copy tree) | 43 passed in 22.09 s; statistics confirm 2000 examples per probe property | unit / mock_contract |
| `pytest -n 2` test_requirement_planner, test_qwen_requirement_provider, test_gemini_flash_lite_planner, test_claude_roles, test_claude_fix_round, test_correction_gate, test_vlm_diagnostic, test_correction_runtime, test_wp8_grounding, test_evidence_hash_scopes (candidate worktree) | 623 passed in 98.26 s | unit |
| `python -B probes/bytes_probe.py` on base export and candidate | all request/ledger keys SAME; `invocation_schema` DIFF (expected) | mock_contract |
| `python -B probes/scope_probe.py` | see F1 | static |
| 3 mutants | 3 killed | unit |

## not_run

- ruff and mypy: no concrete suspicion (decision 111).
- Full delta suite and the author's 3 pre-existing base failures: not my scope; the author's replay was not repeated.
- Live Qwen, Gemini and Claude text-only acceptance: no provider calls allowed.
- GEN-PIPELINE ledger reuse: no later stage exists yet (F2).
- The probe test file `test_review_gen_planner_probe.py` lived in the deleted copy tree. Its properties and inputs are described in Notes; the kept scripts are `probes/bytes_probe.py`, `probes/scope_probe.py`, `probes/mutate.py` and the two `bytes-*.json` outputs.

## Handoff

- **Current status:** REVIEWING → Claude review PASS; awaiting Gemini review and PM triage.
- **What was already done:** single-pass review of all dimensions, byte-identity probe against the base, scope probe, explore-profile Hypothesis hunt, 3 killed mutants, focused delta tests (623 + 43 passed).
- **What the next agent must do:** PM applies the F1-F3 wording fixes at integration. GEN-PIPELINE adds the real ledger-reuse spy and decides the generation-ledger-into-correction binding (F3). The PM decides requalification of the listed scopes plus the two in F1.
- **What must not be repeated:** do not rerun the byte probe or the explore hunt on unchanged bytes. Do not treat F1-F3 as code defects.
- **Lessons learned:** whole-package digests (`placement_implementation_sha256`) and dynamic-closure digests (`image_generation.implementation_files`) are easy to miss when a requalification list is built only from `*IMPLEMENTATION_FILES` constants. Sweep every `implementation_*` digest definer.
