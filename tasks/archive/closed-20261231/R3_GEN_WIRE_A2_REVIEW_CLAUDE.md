> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-GEN-WIRE a2: delta review (Claude)

- **Reviewer:** Claude Code, Opus 5.5 (`opus-qa-high`). This is an agent review under user delegation, not a human review.
- **Brief:** `.tmp/codex-prompts/r3-gen-wire-a2-review-opus.md`.
- **Delta:** `731ce07..ef47ccc` in `.tmp/worktrees/r3-gen-wire`.
- **Requirements:** R-002, R-003, R-219, R-220, R-235 (decision 229).
- **Scope:** delta re-review (decision 112 step 4). A stopped earlier reviewer's report and scratch were ignored; this report replaces it.

## Verdict: PASS

No P0-P2 defect was found. All eight listed findings are fixed as classes:

- F1-F5.
- FIND-WIRE-02 and FIND-WIRE-03.
- FIND-WIRE-01, which was confirmed not to be a defect on `731ce07`.

There are three P3 findings and some notes. None of them blocks.

## Findings

| ID | Sev | file:line | Bug class | Probe | Observed vs expected | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| RV-1 | P3 | `src/image_correction/editor_process.py:448-455` | Test adequacy: wiring of the limits to the parent admission backend is untested | Mutant RM3: `Qwen21ReferenceEditBackend(config.backend)`, so the parent admission gets no limits. Ran `tests/unit/test_reference_generation.py` (`-n 2`). | **Observed:** 130 passed, so the mutant **survived**. No tracked test calls `EditorProcessAdapter.validate_reference_generation` or `_validate_batch` with a `ReferenceGenerationWorkItem` (grep of `tests/unit`). The FLUX sibling at lines 448-450 has the same gap (reasoned). **Expected:** a test kills it. **Impact if regressed:** every managed `canvas=none` request returns 503 `reference_generation_disabled`. This is fail-closed, with no wrong authorization or data loss. | Add an adapter test for each backend. With configured limits, `validate_reference_generation` should admit within the count and pixel budget and refuse above each. Without limits it should return `reference_generation_disabled`. | reproduced (mutant) |
| RV-2 | P3 | `scripts/wp10_vlm_live_requalification.py:54`, `scripts/wp9_gemini_diagnostic.py:63` | Evidence-scope inventory is incomplete | Swept every `IMPLEMENTATION_*`, `*_FILES`, `implementation_*()`, `_files_sha256` and path-form source list in `src/` and `scripts/` | **Observed:** both `IMPLEMENTATION_SOURCES` tuples hash `src/image_correction/config.py`, which this feature changed. The before/after list in the task file names neither. **Expected:** a complete list. **Impact:** both hashes are written into run manifests (wp10 `:548-551`, wp9 `:577-581`), and no consumer checks them for currency. No runtime gate or cited evidence goes stale silently, so this is a completeness gap only. | The PM adds both to the requalification list as "record-only provenance; any `config.py` edit changes them". | reproduced (grep and code read) |
| RV-3 | P3 | `src/image_correction/images_edit_qualification.py:1273` | Unclassified, duplicated literal | Compared it with `image_generation.py:189` `mode: Literal["disabled", "qualification", "qualified"]` | **Observed:** `_INFO_GENERATION_MODES` restates the mode set by hand. It has no category comment of its own and no audit row. **Expected:** a derived value, or a classified `protocol-bound` row. **Impact if the Literal grows:** every listener whose `service-info` carries the block is refused (fail-closed). | Derive it with `frozenset(typing.get_args(GenerationSettings.model_fields["mode"].annotation))`, or add a `protocol-bound` audit row and a test that pins equality. | reasoned |

## Notes (non-blocking)

**N1. Decision 229 binding.** I ran two probes in the copied tree.

What the probes showed:

- **Listener at 4 vs 6.** The projected `service-info.reference_generation.max_reference_images` is 4 and 6, and the two projections differ.
- **Over-limit request.** A listener at 4 refuses six references with 400 `reference_limit_exceeded` and makes no pipeline call. A listener at 6 serves them, with one call.
- **Client result.** It reports `configured_max_reference_images` as configured (4 and 5) and `capability_live_qualified: false`.

Where the configured limit is bound:

- It appears in `service-info` and in the client result.
- It does not appear in the served receipt. The receipt keys are `effective_seeds, identity, image_sha256s, output_format, request_id, request_sha256, size`.
- It is not bound by the text-generation evidence. `generation_listener_digest` and `edit_evidence_projection` give one value across limits 1, 4, 6 and 10, for both FLUX and Qwen. This is by design.

The claim "a run qualified at 4 is never reused at more than 4" therefore holds only because no capability qualification exists yet: `capability_live_qualified` is always false.

When the live capability qualification is added, it must bind both `max_reference_images` and `max_total_pixels`. Also, `reference_generation.generation_mode: "qualified"` in `service-info` names the text policy mode, not capability qualification. Docs at acceptance should say so.

**N2. Total-pixel budget on 8 GB.** The committed totals never bind:

- **FLUX:** each reference is already capped at `source_max_pixels` (1,572,864 in dev) by `flux2_image_backend.py:151-155`. Four references can reach at most 6.3 Mpx, against a budget of 67 Mpx.
- **Qwen:** `qwen21_editor.py:634-638` applies the same per-reference cap, `source_max_pixels`, which is 1.57 or 4.19 Mpx. Ten references can reach at most 42 Mpx, against 168 Mpx.
- **Client:** 10 x 4096² equals `max_reference_images` x `max_reference_pixels`, so it cannot bind either.

Diffusers Klein then area-resizes each image to 1024² (`pipeline_flux2_klein.py:768-777`, read raw), so VRAM depends on the count and not on input pixels. The budget is therefore a host-decode bound that is currently inert. This is sane, with no wrong result. To make it bite on 8 GB, set it at or below count x `source_max_pixels`. That is a PM value choice.

**N3. Non-strict pop.** `images_edit_served_evidence.py:814` still uses `recorded_listener.pop("reference_generation", None)`. This is a1 code and it is justified, because legacy snapshots lack the key. The strict-pop class fix applies to digests, not to this legacy normalization.

**N4. Qwen listener test.** `test_qwen_listener_starts_and_serves_canvas_none` uses the real `create_editor_app` with a labelled scheduling double (`ReferenceBackendDouble`, `backend_id == "qwen_image_2_1"`). It serves `canvas=none` with five references, refuses 15, and reports a `service-info` limit of 10. The `managed_service_server` path is covered only by reasoning: line 307 forwards the block for every backend.

## Fix verification

| Finding | Result | How checked |
|---|---|---|
| FIND-WIRE-01 (Qwen listener refused) | **Not a defect on `731ce07`**, confirmed | Base `editor_service.py:173` reads `_WEELLM_SERVICE_BACKENDS = frozenset({FLUX2_BACKEND_ID, QWEN21_BACKEND_ID})`, and `:1514` sets `flux_backend = ... in _WEELLM_SERVICE_BACKENDS`. I ported the a2 Qwen listener test to an extracted base tree, without `max_total_pixels`: **1 passed** (200, five references in one batch). The class fix in a2: `_WEELLM_SETTINGS_BACKENDS is WEELLM_EDITOR_BACKENDS`, the service IDs are derived from it, and the config offload check uses the constant. Author mutant M1 kills a drop of Qwen. |
| F1 and the `global_edit` sibling | Fixed | The typed `_project_reference_generation` uses exact keys, a fixed capability, path and extension, int bounds and the mode set. `_project_global_edit` validates `EditorCapabilities`. Mutant RM2 (drop the `declared_extension` check) was **killed**. The consumer sweep agrees: `served_report_views` and `flux2_private_http._require_service_info` read named keys only. |
| F2 evidence scopes | Fixed, with one P3 inventory gap (RV-2) | Edit and text projections exclude the block (probe N1, `test_client_settings_validation_and_evidence_stability`). The Qwen base digest uses a strict `process_payload.pop("reference_generation")`, which is safe because `asdict` always holds the field. No other `asdict(EditorProcessConfig)` digest exists (grep). |
| F3 seed-omitted evidence | Fixed | `test_qualified_listener_refuses_a_field_its_evidence_does_not_cover` (seed, size, prompt, plus a positive control) |
| F4 total budget | Fixed | Enforced in the builder (`reference_generation.py:324-328`), the service (`editor_service.py:542-544`), both backends (`limits.require`), the parent and worker (via the backends) and the client (`:624-625`). Every layer uses `>`. My boundary probe: listener at total 768 with three 16x16 references gives **200**. At 767 it gives **400** `reference_pixel_budget_exceeded` with no pipeline call. So there is no double count and no off-by-one. Mutant RM1 (Qwen backend skips `limits.require`) was **killed**. |
| F5, FIND-WIRE-03 | Fixed | `REFERENCE_MAX_SIDE`, `IMAGES_EDIT_PATH` and `CANVAS_NONE` are used. Pops in the edited digests are strict. `flux2_smoke` keeps its base non-strict pops, which byte identity requires. |
| Decision 229 | Fixed | `FLUX2_MAX_CONDITION_IMAGES` was removed. The limit is `StrictInt` from 1 to 10 for the listener and the client. Profiles keep FLUX at 4. Override tests: 6 accepted and 11 refused. My probe served six. The citations N018 line 28 and N072 line 14 were verified. The Diffusers absence of a count cap was verified at `pipeline_flux2_klein.py:766-782`. |
| Removed Qwen ceiling guards | No regression | The count is still bounded by `REFERENCE_WIRE_MAX_IMAGES == QWEN21_MAX_CONDITION_IMAGES == 10` in the settings, the limits object, `ReferenceBinding` and the request model. `test_wire_bound_is_the_qwen_artifact_ceiling` pins this. |
| `editor_process.py:1101` pair | P3 residual, accepted | This is unchanged code. Its membership equals the WeeLLM set. |
| Golden pins | Legitimate | I loaded the five profiles with base code on base profiles and with a2 code on a2 profiles. The base digests equal the old pins and the a2 digests equal the new pins. The only resolved-settings differences are the added `max_total_pixels` keys: four in dev, two in h200, one each in r1-c06 and r1-private. r1-white-mug is unchanged. |
| Known failure in `test_json_depth` | Pre-existing, unrelated | An inventory diff against the manifest is identical on base `731ce07` and on a2: 7 extra and 2 missing rows. All are in `automatic_review.py`, `prompt_enhancement.py`, `candidate_coordinator.py` and `correction_review_operator.py`, and none of those files is in the delta. The task file's "five rows" undercounts. |

## Coverage

| Dimension | Result | How |
|---|---|---|
| Correctness of the listed fixes | clean | Fix table above |
| Edge and failure paths | clean | Exact pixel boundary, over-limit count, the disabled path, worker launch tamper (author tests), limits types |
| Security and secrets | clean | The closed `service-info` projection with the credential check is unchanged. No secrets were touched. |
| Evidence binding | clean, notes N1 and RV-2 | Probes, digest sweep, golden recompute |
| Configuration audit | clean, one P3 (RV-3) | The audit rows match the code. New keys are required, with no hidden default, in every tracked profile (checked count of `reference_generation:` against `max_total_pixels:`). No ignored local profile carries the block. |
| Lifecycle and cleanup | clean | No lifecycle code changed. The listener tests close their services. |
| Tests | P3 (RV-1) | 3 mutants (2 killed, 1 survived); Hypothesis `explore` |
| Docs | deferred by policy | Docs are updated once, at acceptance. The task file's a2 section and Research evidence table are present. |

## Mutants

These ran on a copied allowlist tree (`src`, `tests`, `configs`, `prompts`, `contracts`, `scripts`), through the slot limiter, against `tests/unit/test_reference_generation.py` with `-n 2`.

| ID | Mutation | Result |
|---|---|---|
| RM1 | `qwen21_editor.validate_reference_generation` drops `limits.require` | KILLED (2 tests) |
| RM2 | `_project_reference_generation` drops the `declared_extension` check | KILLED (1 test) |
| RM3 | The parent Qwen admission backend is built without limits | **SURVIVED**, see RV-1 |

## Commands (all through the slot limiter)

- **Environment:** `ANTHROPIC_*` removed; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `-o pythonpath` set to the tree's `src`. The import origin was printed first and was correct in each tree.
- **Delta, on the worktree:** `pytest -n 2 test_reference_generation test_auto_reference_off_golden test_image_generation_fix_round test_images_edit_qualification test_qwen21_qualification test_evidence_hash_scopes test_json_depth` gave **591 passed, 1 failed**. The failure is the known `test_closed_capability_inventory`.
- **`test_editor_process.py` and `test_editor_worker.py`, worktree and base:** each gave **15 failed, 21 passed**, with an identical failing set. These are environmental: the child processes need a `.venv` under the tree root.
- **Probes on the a2 copy:** the 229 binding, the exact budget boundary (three cases) and the client configured limit gave 6 passed. The digest-variant probe printed `{'flux': 1, 'qwen': 1}`.
- **Probe on the base copy:** the Qwen listener serving `canvas=none` passed.
- **Hypothesis:** `--hypothesis-profile=explore -k property` gave 2 passed.
- **Mutants:** as in the table above.

## not_run

- ruff and mypy: the PM ran them and the brief says not to rerun them.
- The full suite: CI is the canonical run.
- Live GPU, FLUX, Qwen, external endpoints and any requalification: out of scope, and no network or GPU was allowed.
- A FLUX parent-admission mutant: I reached the three-mutant cap. The gap is covered by reasoning in RV-1.
- A `managed_service_server` Qwen composition test: it needs a real worker and `.venv`. Covered by reasoning in N4.
- Re-verifying the byte identity of `flux2_editor.py` and `flux2_smoke.py`: the PM already verified it.
- The implementer's digest probe: not rerun. I swept the definitions independently instead.

## Handoff

- **Current status:** REVIEWING complete. Verdict PASS. Nothing is committed and nothing is running. My scratch (`.tmp/gwa2-rev2*`) has been removed.
- **What was already done:**
  - All a1 findings verified fixed.
  - FIND-WIRE-01 confirmed not a defect on base, by running the test there.
  - Decision 229 binding probed.
  - Budget boundary probed.
  - Golden pins proven legitimate.
  - The `test_json_depth` failure proven pre-existing.
- **What the next agent must do:**
  - PM: record RV-1 to RV-3 as P3 residuals, or as one small fix with one fresh reviewer.
  - PM: add the WP9 and WP10 provenance hashes to the requalification list.
  - At acceptance, write docs N1 (the configured limit is not capability qualification) and N2 (the committed totals are inert; choose values at or below count x `source_max_pixels` if the budget should bind on 8 GB).
- **What must not be repeated:**
  - Do not rerun this delta suite or these probes on the same bytes.
  - FIND-WIRE-01 is settled as not reproduced.
- **Lessons learned:** none new. RV-1 is an instance of the known pattern "a wiring line between two tested layers has no direct test". Mutating the wiring line itself, not only the layers, finds it.
