> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-AUTO-GAPS: R-262, R-260 (failure part), R-074, R-028 (Step 0, read-only)

Branch `r3-auto-gaps-20261029`, root `a73fba16`. Batched by decision 481. Approved features land before the GPU round (298d, 489). Evidence class is code inspection only; nothing was run.

## Brief header

- **Goal:** the four requirements are either built and traced, or built and tested, with the register rows corrected.
- **Done check:** see "Finish line".
- **Scope:** files per sub-task below. PM-owned files (`tasks/STATUS.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`) are not touched by the implementer.
- **Run limit:** CPU only, no network or paid calls. Live checks wait for the GPU round.
- **Trivial:** no.

## 1. Trace

### R-074: one row per gate (table `AUTOMATIC_GATES`, `automatic_review.py:134-182`, G01-G39, test `tests/unit/test_automatic_mode.py:190`)

| Gate (R-074 list) | Where it blocks | Automatic outcome | Config key |
|---|---|---|---|
| Placement | ADD parent needs attestation: G02 (`automatic_placement.py:1045`, `correction_production.py:894/1058/1085`); placement child or authority stale: G31 (`correction_review_operator.py:1625-1626, 1794`) | G02 `TERMINAL`; G31 `TERMINAL`; a typed `automatic_add` proposal is accepted instead of a person | `correction.review.automatic_add` (`config.py:7461`; null keeps G02 terminal) |
| Plural approval | `correction_review_operator.py:1638-1642` (`_count_refusal`) | G29 `TERMINAL`; an exact-surplus count region is approved when a selector binds exactly k SAM instances | `correction.review.automatic_count_removal` (`config.py:7465`; null keeps G29 terminal) |
| Route authorization | AWAITING_PLAN_REVIEW or AWAITING_ROUTE_AUTHORIZATION; `register_automatic_plan` (`correction_review_operator.py:1743`) | G03 and G27 `PROCEED` (the grant is minted as `automatic-mode`); G09 `UNVERIFIED_ELSE_TERMINAL`; G35 and G36 `TERMINAL`; G34 `HARD_REFUSAL` | `correction.review.mode: automatic` (`config.py:7434`); per-route `production_eligible` and `evaluation_only` |
| SAM review | `correction_review_operator.py:1669` (frozen SAM response not unique) | G30 `TERMINAL` (`automatic_sam_review_required`, `automatic_sam_selection_ambiguous`, `automatic_sam_no_candidates`) | none (always terminal); the count-removal selector sits under `automatic_count_removal` |
| Protected-evidence attestation | support assembly `protected_evidence_incomplete` (`correction_review_operator.py:1624`) | G28 `TERMINAL`, or accepted when the deployment declares it | `correction.review.automatic_protected_evidence` (`config.py:7442`; `refuse` or `deployment_attests_no_masks`; required in automatic mode, `config.py:7495`) |
| Relation envelope | G16 (`candidate_coordinator.py:1079`, candidate stage); G32 (`correction_review_operator.py:1735-1736`, pre-candidate `relation_*`) | G16 `UNVERIFIED_ELSE_TERMINAL`; G32 `TERMINAL`; never attested | none (always unverified or terminal) |
| Global evidence | G18 and G19 (`candidate_coordinator.py:1139-1171`, `1215-1235`); G20 (`1236-1247`) | G18, G19 and G20 are `UNVERIFIED_ELSE_TERMINAL`; G33 `PROCEED` (regions approved by the registry recipe) | `correction.review.automatic_global_pass` (`config.py:7448`) |

Sweep to do: the `review_mode is AUTOMATIC` branches without `automatic_exits` at `candidate_coordinator.py:1172-1214` and `1215-1235` still transition to NEEDS_REVIEW. That is reachable only when `job.candidate_review_mode is None`, i.e. a job not frozen as automatic. Whether any production path creates such a job is **not verified**.

### R-028

- Built: `StructuralComparison` (VLM object inventory with source and candidate counts, protected identity, layout; `verification_contracts.py:162-205`) and `evaluate_global_structure` (`structural_verification.py:34-92`: `object_lost`, `object_added`, incomplete or empty inventory is UNVERIFIED). It is merged across local and Claude verifiers (`verification_merge.py:178-204`), with the structure prompt at `structural_verification.py:95`. The pass is gated in `candidate_coordinator.py:1236-1247` by `automatic_global_pass == structure_verified`, and the global evidence and trusted verifier requirement is `_has_automatic_global_evidence` (`candidate_coordinator.py:3189`).
- Missing: pixel metrics "edge agreement" and "largest changed component". `rg` for edge_agree / largest_changed / connected_component in `src` found nothing. The only pixel metric, `preservation_metric.py`, scores the exterior of a support mask and has no mask in a global edit.
- Every committed profile sets `automatic_global_pass: completed_unverified_only` (`configs/dev.yaml:2278`, `linux-h200.yaml:1184`, and 5 more), so no global edit auto-passes today. Decision 184: thresholds are uncalibrated, so the result stays `completed_unverified` until calibration.

### R-260 (failure part only)

- Built: a delivered non-pass image carries exactly one label (`passed`, `unverified`, `not_met`, `not_edited`, `awaiting_review`), reason codes and unmet requirement ids (`deliverable_label.py:18-22, 207-274`; decisions 375-382). The best retained candidate ends `completed_unverified` with every reason (`automatic_review.py:1-24`). The generation label state is `deliverable_label.py:277`.
- Decision 499(2), `allow_partial_result: true`: the flag exists (`contracts.py:138`, `config.py:6763`, requires automatic mode at `config.py:10397`). All committed profiles are `false` at the root. The T-CFG branch `r3-config-499-20261028` flips it to `true` in 5 profiles, so it is not a gap of this task. "Never counted as a pass" is already true by label construction (`edit_label_for`).
- Missing: the clarification question "only when truly ambiguous". `rg clarif` in `src` finds only unrelated hits (nothing emits or carries a question). The planner cannot return an ambiguity outcome with a question; G04 "planning outcome ambiguous" is a terminal with a reason code only.
- E1 (`input_image`, `user_references`) is out of scope and not redone.

### R-262

- Nothing found: `rg` for watermark / logo / scene text in `src` and `prompts` has one unrelated hit (`references.py:316`, the reference transfer denylist, not source marks). `prompts/vlm/base.md:12` only says to treat text in images as data.
- Reusable pieces: `FrozenPreservationGoal` and `PreservationCheck` (`verification_contracts.py:65, 115`), built from the plan in `support_assembly.py:2243` and `visual_verifier.py:364`; `verify.md` already returns `preservation_checks` and `new_issues`. The standalone `ocr-v1` service (`ocr_server.py`, reader `vlm`, `docs/note/R3-ocr-readers.md`) is not called from the pipeline.
- Leak interaction: the existing reference-text leak (`merged_reference_leak.py`) is prompt-level against the shown concept description; it never reads the source image, so source marks cannot trip it. The image-level "zero reference text or watermark" gate (R-261 T7) can only be judged by the verifier (`new_issues`). The two interact only there: the verifier must treat text and marks already in the SOURCE as not new. Without that rule a kept source watermark could be reported as a T7 leak. This is a verifier prompt and contract rule, not a keyword rule.

## 2. Gap table

| Req | Clause | Current | Evidence | Gap |
|---|---|---|---|---|
| R-074 | every blocking gate has an automatic outcome | closed 39-gate table, wired, tested | `automatic_review.py:134`, `test_automatic_mode.py:190` | **Stale register label (built).** Residual: no sweep test that no automatic job reaches a human state; legacy unfrozen-mode branch unverified |
| R-074 | placement, plural, protected, global | config keys and outcomes exist | table above | none; T-PLACE (`r3-place-502`) changes G02/G31 behaviour and must be re-checked after it merges |
| R-074 | SAM review, relation envelope | always terminal or unverified, no key | table above | by design; confirm with the user that "terminal" meets "defined outcome" (Q4) |
| R-028 | target confirmed by verifier | trusted-verifier check in `_has_automatic_global_evidence` | `candidate_coordinator.py:3189-3264` | built |
| R-028 | no lost or added object | VLM inventory counts | `structural_verification.py:69-76` | built (VLM, not pixel) |
| R-028 | edge agreement, largest changed component | absent | `rg` empty | **gap**: deterministic pixel metrics and thresholds |
| R-028 | auto-pass actually enabled | all profiles `completed_unverified_only` | `configs/dev.yaml:2278` | by design until calibrated (184); the rule is wired but dark |
| R-260 | best image labelled not passed with reasons | built for edit and generation | `deliverable_label.py:207` | **Stale** for the labelling; residual: audit that every failure exit delivers the best candidate |
| R-260 | `allow_partial_result` true (499(2)) | false in tree, true in T-CFG | `git diff a73fba16...r3-config-499` | covered by T-CFG |
| R-260 | clarification question when truly ambiguous | absent | `rg clarif` | **gap** |
| R-262 | all clauses (1)-(6) | absent | `rg` | **gap**: source-mark inventory, per-case policy, labelling, text-edit verification, source-aware leak rule |

## 3. Unknowns, ranked (at most 5)

1. **R-262: how are marks detected and checked?** Recommend model-based only, reusing existing calls. The planner or merged-VLM call lists the source marks as a structured inventory (kind from a closed vocabulary, short description, region, `covered_by_change` true or false). Each uncovered mark becomes one mandatory `FrozenPreservationGoal`, and the existing verifier call returns a `PreservationCheck` per mark. No keyword rules and no per-language lists. The OCR service stays optional (a later profile route), because it is not wired and adds a service hop. Example: source has a "(c) studio" watermark at the bottom right, prompt "make the car red". The inventory gives mark m1 (watermark, outside the change); the candidate has no watermark, so `preservation_check m1 = failed`, the label is `unverified` with `source_mark_lost`. With the prompt "remove the watermark" m1 is covered, there is no goal and the label can be `passed`.
2. **R-262: does a lost mark block a pass?** Recommend following the row exactly, as three profile policies. Loss outside the permitted change is a preservation failure (not passed, labelled). Loss inside the edited region, with a background change, or in a global edit is an advisory reason (`source_mark_lost_in_change`) that lowers the T4 preservation score and does not block. A prompt that asks to keep the marks makes the goal binding for every case. Example: "replace the background with a beach" and the caption overlay is gone: `passed` plus the advisory reason. Same prompt plus "keep the caption": not passed.
3. **R-028: build the pixel metrics?** Recommend yes: deterministic CPU metrics (edge agreement between source and candidate edge maps; largest connected changed-component fraction), added next to the VLM inventory, so the pass needs both. Thresholds go into a new validated profile block; `structure_verified` stays off in committed profiles until a calibration manifest exists (same pattern as the preservation-metric calibration). Example: relight edit with 5 objects each side, edge agreement 0.91 against a minimum of 0.80, largest changed component 0.20 against a maximum of 0.50: structure passes. A missing dog gives inventory 4 < 5 and `global_structure_object_lost`, so G18 ends `completed_unverified`. Is dark-by-default acceptable before the GPU round? (Alternative: mark R-028 built on the VLM inventory alone, which I do not recommend because the requirement names the metrics.)
4. **R-074 and R-260: is "terminal with a reason" a defined outcome for SAM review and the relation envelope, and what about the clarification question?** Recommend: yes for R-074 (close it with a sweep test and a register correction). For clarification in automatic mode, never stop to ask (R-070). Continue on the best interpretation and return the question as an advisory field next to the labelled image. Only when the planner finds no usable interpretation does the job fail (`request_ambiguous`) with the question as the result. Example: "make it nicer" gives a global enhancement, label `unverified`, question "Lighting, colour or style?". "Put it there" with no reference or placement gives `failed` plus "Where should it go?".
5. **Order against unmerged branches.** Recommend: R-074 close-out starts now (no conflicts). The R-028 and R-262 code starts after `r3-config-499` and `r3-place-502` merge, and R-262 after E1 (`support_assembly.py`, `config.py`). Start earlier only if the PM accepts a rebase.

## 4. Plan

Research required before code (in `Research evidence`): the installed Pillow / numpy versions used by `preservation_metric.py` (edge filter and connected-component API); the existing `docs/note` entries for R-261 T4/T7 and R3-ocr-readers; `verify.md` and `audit-plan.md` schema and `schema_version` rules. No external API is new.

| # | Sub-task | Size | Files | Tests | High-risk (130) | Conflicts |
|---|---|---|---|---|---|---|
| A1 | R-074 close-out: sweep test (every state transition to a human-exit state is guarded or in the table), legacy-branch decision, register and doc correction | S | `tests/unit/test_automatic_gate_sweep.py` (new), docs once | the sweep itself; one mutant on the guard | no | T-PLACE (reads `candidate_coordinator.py`, edits none unless the sweep finds a hole, then M) |
| B1 | R-028 pixel structure metrics and merge into `evaluate_global_structure` and the `structure_verified` gate | M | new `global_structure_metrics.py`; `structural_verification.py`; `candidate_coordinator.py` (pass check); `config.py`; profiles | unit tests on synthetic images; Hypothesis invariants (lost or added component always fails; colour-only change passes); override and refusal tests; coordinator test | **yes**: pass authority; pre-mortem; fail-closed allowlist | `config.py` with T-CFG, E1, T-PLACE; `candidate_coordinator.py` with T-PLACE (+151 lines) |
| C1 | R-262 core: source-mark inventory, goals, verifier rule (source text is not new), labels and score, policy per case | L | `prompts/vlm/audit-plan.md`, `merged-vlm.md`, `verify.md`; `verification_contracts.py`; `support_assembly.py`; `deliverable_label.py`; `config.py`; `contracts/`; profiles | contract parse and refusal; fixtures in two scripts (Latin, CJK or Vietnamese) with no keyword rules; cases (1)-(5) as coordinator-level tests with a labelled double; leak-interaction test | **yes**: new pass criteria, prompt contract, multilingual; pre-mortem | `support_assembly.py` and `config.py` with E1; `config.py` with T-CFG |
| C2 | R-262 case (6): text-edit requests verified by the editor output (never programmatic drawing), wrong text is not passed | M | planner prompt and plan field, verifier check, `deliverable_label.py` | double-based tests; refusal test for a request that would need drawn text | yes (verification semantics), shared review with C1 | after C1 |
| D1 | R-260 clarification: planner ambiguity outcome with one question, advisory field on the report and response, `request_ambiguous` terminal | M | planner prompt, `contracts/`, `deliverable_label.py`, service response; `config.py` | contract, wire, refusal tests; automatic-mode no-stop test | no (wire change, one reviewer) | E1 and T-CFG on `generation_pipeline.py`, `config.py` |
| D2 | R-260 failure audit: every failure exit of edit and generation delivers the best candidate labelled not passed | S | tests, a small fix if a hole appears | one test per exit | no | T-CFG (`allow_partial_result` true) |

Review: single-pass review (112) for A1, D1, D2. Two fresh reviewers for B1, C1, C2, with a pre-mortem by an agent from another model family before code.

### Configuration impact (CLAUDE.md section 5; `config-audit` skill rows to be filled at handoff)

New validated values, all required in every committed profile (no hidden default, no source-pinned choice):

- B1: `correction.global_structure` block: `edge_agreement_min`, `largest_changed_component_max_fraction`, edge-map parameters, `min_changed_area`; `structure_verified` requires the block.
- C1: `correction.source_marks` block: policy per case (outside the change: `block|advisory`; inside, background and global: `advisory|ignore`), `max_marks`, inventory on or off.
- D1: `correction.clarification` block: `enabled`, `max_question_characters`.
- A1, D2: none. Reason: tests and register edits only, no operational value.

Each value gets: schema validation, a profile entry (the 7 tracked profiles and examples), a non-default override test and a refusal test (missing and invalid). Retained literals to classify: label and reason tokens and header names (`protocol-bound`); the closed mark-kind vocabulary (`protocol-bound`); metric epsilon (`safety-bound`); no threshold in source (`defect` if found).

### Finish line (checkable)

1. `rg "edge_agreement|largest_changed" src` finds B1; the metrics are covered by tests; committed profiles keep `completed_unverified_only`; a test shows `structure_verified` without a block is refused.
2. The five R-262 cases and case (6) each have a named passing test; Latin and CJK fixtures pass with no per-language keyword table (`rg` of the new module finds none).
3. The leak-interaction test passes: a source watermark kept in the candidate is not reported as a T7 leak, and a copied reference watermark still is.
4. The gate sweep test passes and `tests/unit/test_automatic_mode.py:190` is unchanged.
5. A clarification question appears only in the two cases of Q4; in automatic mode no job state needs a person.
6. The Configuration audit has every row tested; Ruff and mypy once; the register rows R-028, R-074, R-260 and R-262 are corrected with evidence; Ubuntu CI is green on the push.

## PM answers (recorded in STATUS as pending user review)

Q1 yes (VLM inventory, uncovered mark becomes a mandatory preservation goal, no keywords, OCR later). Q2 yes (follow the R-262 row). Q3 build B1 dark by default: required profile field, no source default, `structure_verified` stays off until calibrated on the laptop round 504 edits, PM proposes thresholds before the L40S. Q4 yes ("terminal with a reason" is a defined outcome; automatic mode never stops for clarification). Q5 order accepted. Go for A1 only; B1, C1, C2, D1, D2 wait for the T-CFG, T-PLACE and E1 merges, and B1, C1, C2 for a pre-mortem (130).

## A1: R-074 close-out (done, S size)

### Steps

1. Read every writer of a human-exit state (`NEEDS_REVIEW`, `AWAITING_PLAN_REVIEW`, `AWAITING_ROUTE_AUTHORIZATION`, `AWAITING_CANDIDATE_REVIEW`). All 422 `src/image_correction/*.py` modules were scanned (the store module `correction_jobs.py` only defines the states). There are 30 non-comparison use sites: 22 in `candidate_coordinator.py` and 8 in `correction_runtime.py`; no other module writes one.
2. Wrote `tests/unit/test_automatic_gate_sweep.py` (6 tests, an AST sweep): every site is either behind an early `return`/`raise` guard on the frozen mode (`automatic_exits`, `automatic`, or `candidate_review_mode == "automatic"`, optionally conjoined only with `x is not None`) or in the other branch of such a guard, or it is named in a table with an exact count and a reason. A new site, or a changed count, fails.

### Finding: the legacy branch `candidate_coordinator.py:1172-1235` (`candidate_review_mode` None) is not a hole; no code change

- The coordinator derives `automatic_exits = review_mode is AUTOMATIC and job.candidate_review_mode is not None` (`candidate_coordinator.py:596`); the runtime tests `current.candidate_review_mode == "automatic"` at every exit (`correction_runtime.py:694, 811, 1341, 1786, 1817, 1937, 1961, 2022`).
- The only creator of a correction job in `src` is `CorrectionRuntime.submit` (`correction_runtime.py:544`), and it always passes `candidate_review_mode=self._candidates.review_mode.value` (one of three values, never None). Reviewed-fork children copy the parent's mode (`correction_jobs.py:1267`); the API model has no way to set it. Checked by `rg "create_job("` over `src` and pinned by `test_the_only_job_creator_freezes_the_review_mode`.
- A None mode exists only on a row written before the column existed: the migration leaves it null on purpose ("never fabricate historical policy provenance", `correction_jobs.py:4773-4780`). Such a job is a human-flow job by provenance, and its legacy behaviour under an automatic profile is deliberate and already pinned (`test_out_of_region_labels.py:115`, `test_user_mask_soft_guide.py:96`: "an unfrozen job has no exits ... a person decides").
- So no production path creates the case the PM's fail-closed fix addresses, and A1 stays size S. Not verified: whether an operator can still hold a pre-migration store with in-flight rows; that is a deployment-data question, not code. If the PM wants those rows forced terminal anyway, it is a separate, small store-migration task; it would fabricate provenance, which the store comment rules out today.
- Residual note (not changed): for such a legacy row the unfrozen branch can still complete a result that passed automated checks with `candidate_accepted_automatically` and no disposition record (`candidate_coordinator.py:1307-1331`, guarded by `_never_passes`). It is the same non-automatic path that existed before the freeze and is test-pinned; flagged for the PM only.

### Table entries (the 5 named exceptions; every other site is guard-protected)

| Site | Count | Why safe for an automatic job |
|---|---|---|
| `_run_admitted` AWAITING_ROUTE_AUTHORIZATION | 1 | automatic rest for the 287a re-plan; `authorize_automatically` mints the grant; G09 is the terminal otherwise |
| `_run_admitted` AWAITING_CANDIDATE_REVIEW | 2 | compound guards (G16 relation, G17 final count) return first; each site's own condition implies the guard was not taken |
| `_run_admitted` NEEDS_REVIEW | 1 | chosen after `automatic_exits and status is not CANCELLED` returned on every path |
| `review_candidate` NEEDS_REVIEW | 2 | a person's decision on a job at AWAITING_CANDIDATE_REVIEW, which an automatic job never reaches |
| `_await_plan_review` AWAITING_PLAN_REVIEW | 1 | G03/G27 PROCEED: the plan-review step of an automatic job |

The test also checks: the human-state name set equals the store enum's `is_review_pause` plus `NEEDS_REVIEW`; the guard classifier on seven synthetic functions (it rejects an unguarded site, a guard that can fall through, a different flag and a compound guard, and accepts the early-return, other-branch and `x is not None` forms); the `automatic_exits` definition reads `candidate_review_mode`; every `"Gnn"` literal in `src` is in `AUTOMATIC_GATES`; and each R-074 gate (placement G02/G31, plural G29, route authorization G09/G35/G36, SAM G30, protected evidence G28, relation G16/G32, global evidence G18-G20) is raised by some site and does not `PROCEED`.

### Register correction (task file only; docs once at acceptance, 113)

- **R-074** status `in-progress: ... other gates not traced` is **stale**: `done` with evidence = the closed table `automatic_review.py:134-182` (G01-G39), the per-gate trace in section 1, `test_automatic_mode.py:189` (table) and `test_automatic_gate_sweep.py` (no site outside the table). Config keys are the ones in the section 1 table. The remaining "R3-AUTO-MODE (must add)" entry is satisfied by this evidence; T-PLACE (`r3-place-502`) must re-run the sweep after it merges because it adds 151 lines to `candidate_coordinator.py`.

### Checks

| Check | Result |
|---|---|
| `tests/unit/test_automatic_gate_sweep.py` through the slot limiter | 6 passed |
| together with `tests/unit/test_automatic_mode.py` (`-n 2`) | 72 passed |
| `ruff format --check tests/unit/test_automatic_gate_sweep.py` | `1 file already formatted` |
| `ruff check` | `All checks passed!` |
| `mypy` (`MYPYPATH=src`, `--follow-imports=silent`) | `Success: no issues found in 1 source file` |
| Mutant M1: coordinator guard `if automatic_exits:` before the G14 exit replaced by `if False:` (scratch copy) | killed: sweep reports `_run_admitted NEEDS_REVIEW (2, 1)` |
| Mutant M2: runtime guard `== "automatic"` mistyped in `_transition_planning_ambiguous` (scratch copy) | killed: sweep reports that site unguarded |

### Configuration audit

Configuration impact: **None** for A1. Concrete reason: a test file only; no runtime file, model, path, device, timeout or threshold changed. Retained literals in the new file are `test-only` (the state names and the exception table); the G-id regexp is `test-only`.

### not_run

- Full suite (worktrees never run it, the Ubuntu CI of the push is canonical).
- Hypothesis property test: the sweep is an exhaustive source scan, not a generator-driven invariant.
- Windows and Linux differ only in path separators; the test uses `pathlib` and `ast`, so no platform-specific run was made.
- Second reviewer and CI: PM.

## D1+D2 build (decision 512; PM go for D1 and D2 only)

### Design (D1, R-260 clarification, R-070)

"The planner" is the requirement planner (`requirement_planner.py`, payload v3, wire v5), the stage that reads the prompt; the observation audit never sees the prompt's intent as a plan (`observation_audit.py` assembles the plan). Precedent for the bump: T-R259 (wire v4 to v5).

- **Planner wire v6** (`requirement-planner-wire-v6`): the root gets an optional `clarification` object `{interpretation: "usable" | "none", question}`; absent means the prompt is clear. The planner prompt (`REQUIREMENT_LEDGER_V16`) says when to use it: `usable` = the prompt can be carried out on a best reading and one short question would still help; `none` = no reading can be carried out. The merged-VLM `plan` field carries the same object. `contract_version` stays `"3"` (additive, optional); the ledger contract stays `"3"` (the field is omitted from dumps while absent, so every stored ledger digest is unchanged).
- **Ledger:** `RequirementLedger.clarification` (omitted while absent), set only from the accepted payload. The gate honours it only on a COMPLETE, TRUSTED ledger (an untrusted ledger keeps the existing `planner_incomplete` path, so a model claim never ends a job by itself).
- **Gate:** `correction.clarification.enabled` false: the field is ignored (today's behaviour). A question longer than `max_question_characters` is ignored as well (no cut question is shown). `none`: `PreEditorOutcome` NEEDS_REVIEW with reason `request_ambiguous` before the audit call, carrying the question. `usable`: the job continues; the question rides on the outcome.
- **Runtime:** a stored `CLARIFICATION` artifact (`correction-clarification-v1`, written once at planning persist). Automatic `none`: `settle_automatic_exit` gate G04 (table unchanged, G04 already means "planning outcome ambiguous"), terminal FAILED with reason `request_ambiguous`; the best-effort plan-less edit never runs for it (the reason is not in `PLANNING_TRIGGERS`). Automatic `usable`: a pass is turned into G22 `interpretation_unconfirmed` (delivered `unverified`, never `passed`). No new human state; the A1 sweep stays green.
- **Wire:** the correction job receipt gets `clarification` (`schema_version`, `interpretation`, `question`), omitted while absent; the status route reads the artifact.
- **Labels:** `deliverable_label.py` names `request_ambiguous` and `interpretation_unconfirmed` (protocol-bound tokens).

### Configuration impact (before the first runtime edit)

| Value | Kind | Where | Tests |
|---|---|---|---|
| `correction.clarification.enabled` | boolean, required, no source default | `config.py` (`CorrectionClarificationSettings`), all tracked profiles | override (true/false), missing refused, non-boolean refused |
| `correction.clarification.max_question_characters` | integer >= 1, no source ceiling, required | same | override, missing refused, 0/negative/bool/str refused |

Today's values: `enabled: true`, `max_question_characters: 200`. Literals to classify at handoff: the two interpretation values and the artifact schema name (`protocol-bound`), the two reason tokens (`protocol-bound`), the wire revision string (`protocol-bound`), the planner prompt text (`configurable` prompt template, revision-pinned). Nothing deployment-specific is hard-coded.

### Progress log (implementer; update as steps finish)

- **D1 source: DONE** (ledger, wire v6, prompt V16, merged plan, Gemini projection, schema diagnostics, `config.py` block + 12 YAMLs, gate, runtime G04 and artifact write, coordinator G22 demotion, `automatic_review.write_clarification/read_clarification`, `CLARIFICATION` artifact kind, receipt `clarification` + `_clarification_document`, label tokens).
- **D1 tests: DONE and green** (`test_clarification_config.py`, `test_clarification_contract.py`, `test_clarification_flow.py`: 81 tests incl. HTTP receipt, dispatcher no-stop, G04/G22). Stale-string tests updated (V16, wire-v6, merged plan properties). `r3_depth_inventory.json` got the `read_clarification` row; `config_effect_allowlist._RECORD_CLASSES` got `CorrectionClarificationDocument`.
- **D1 docs: DONE** (`prompts/vlm/requirement-planner.md`, `prompts/vlm/merged-vlm.md`, `prompts/README.md`, `contracts/REQUIREMENT_PLANNER.md`, `contracts/README.md`, `configs/README.md`). Still to do at the end: `implementation-notes.md` entry.
- **Digest pins:** recomputed with each test's own procedure by `.tmp/d1d2/digests.py`; for all 9 + 8 + 7 pins deleting `correction.clarification` from the resolved payload reproduces the OLD pin (move = the block alone). New pins to write: golden (9), object_fit PRE_BLOCK (9, equal to golden), provider_neutral MERGED_DIGESTS (8; the test must `del payload["correction"]["clarification"]` before the POST_R1 compare), call_limit_null (7). Tracked-test edit status: see "Pins written" below.
- **Env lesson:** the shell must export PYTHONPATH with Windows paths (`D:\...;D:\...`); `$PWD` (`/d/...`) breaks `source_root()` and the config-key-effect and hash-scope tests. Use `.tmp/d1d2/run_tests.sh` (pytest through the slot limiter) and `.tmp/d1d2/run_py.sh` (scripts).
- **Progress 2 (after pin tables):** 4 pin tables written; D2 done (section below, `test_failure_exit_audit.py` 55 tests green, hole fixed in `candidate_coordinator.py` G14); ruff check, ruff format, flake8, mypy win32 and linux all clean; `implementation-notes.md` entry written. REMAINING: (1) full targeted set `bash .tmp/d1d2/run_all.sh > .tmp/d1d2/run_all.log` (568 files, ~2 h at -n 2; needs a 2 h background timeout; delete `.tmp/d1d2/bt` first, a killed run leaves worker processes holding it: stop by literal PID only); (2) mutants M1-M7 via `.tmp/d1d2/run_mut.sh <id> <tests>` on the scratch copy `.tmp/d1d2/mut` (`mutate.py list`); (3) Handoff section; (4) delete `.tmp/d1d2/`; (5) 10-line report. Ignored local profiles lacking the block (PM to update by hand): `configs/claude-vlm.local.yaml`, `configs/evaluation/*.local.yaml` (r1-private-flux-multiref, r3-concept-*, r3-e2e-*, ...) where they carry a `correction` block.
- **Next (in order, old):** write the 4 pin tables; D2 enumeration + one test per exit; flake8/ruff/format/mypy (win32+linux); full targeted test sets; 3-6 mutants on a scratch copy; config audit rows + literal classification; `implementation-notes.md`; handoff; delete `.tmp/d1d2/`.
- Decisions to show the PM: (1) an over-limit question is ignored (never cut); (2) the gate honours the field only on a COMPLETE and TRUSTED ledger; (3) generation-side passthrough (`CorrectionOutcome` into the generation record) is NOT built unless cheap, listed under not_run; (4) wire v6 makes `clarification` optional in the grammar (absent = clear prompt).
- Pitfalls found: stdin/heredoc python is blocked by `tool_guard` (use Write + `python -B -I file`); the audit is observation-first, so the audit-plan prompt is not the planner.

### D2 failure audit (R-260 failure part; `tests/unit/test_failure_exit_audit.py`)

Method: the exits come from three code scans, not from memory. (1) Every non-PROCEED row of `AUTOMATIC_GATES` (the file is the table: a gate without a class here fails `test_every_gate_has_exactly_one_exit_class_here`). (2) An AST scan of `candidate_coordinator.py`, `correction_runtime.py` and `correction_jobs.py` for direct `transition(..., FAILED|TIMED_OUT)` writes (`test_every_direct_failure_write_is_classified_with_an_exact_count`: one more write fails it). (3) The `FAILED` decisions of `_verdict_gate` and `_incident_terminal` in `generation_pipeline.py`.

**Edit, gate exits (one parametrised test case each).**

| Class | Gates | Result with a retained candidate and `allow_partial_result: true` |
|---|---|---|
| Delivers the ranked best candidate | G05-G14, G16-G20, G22-G26, G37, G38 (22 gates) | `completed_unverified`, `passed_automated_checks: false`, `partial_result` (`passed: false`, `partial` label, unmet ids listed), the served label is `unverified` |
| Delivers the named attempt | G15, G21 (raw composite candidate), G39 (best-effort candidate) | same disposition; raw delivery in `test_composite_raw_delivery.py`, G39 in the new G39 test; unnamed they are a refusal (tested) |
| Ends `failed` by design, no delivery | G01, G02, G04, G28-G32, G35, G36 (TERMINAL, before any candidate exists, decision D-A2) and G34 (permission, capability, rights refusal) | `failed`, no `partial_result`, no deliverable (tested for all, with a candidate planted to prove nothing is leaked) |

**Edit, direct writes (classified with exact counts).** Safety-bound: `auto_reference_authority_revoked` (5 sites; revoked authority purges the attempt, delivering it would undo the revocation). Non-automatic branches that sit after an `automatic_exits` return (identity mismatch, exhausted chain, ineligible-route chain, three deadline writes, background failure). Pre-candidate: begin-planning timeout, planning bundle missing, three reviewed-fork writes, recovery of a SUBMITTED or placement-fork job. Store default `restart_after_ambiguous_work` when no settler is passed (the service always passes the G08 settler).

**Hole found and fixed.** `candidate_coordinator.py` (`_run_admitted`, the result-bound-to-another-job check): an automatic job wrote `FAILED candidate_job_identity_mismatch` directly, so an earlier route's retained candidate was dropped. It now returns through `_automatic_exit(G14, ...)` (`UNVERIFIED_ELSE_TERMINAL`; with nothing retained it still ends `failed` with the same reason). Tests: retained attempt is delivered with a partial result, and the empty case fails with its reason. Mutant M6 reverts it.

**Generation (one test per exit, pure decision functions plus the label writer).** `_verdict_gate`: stage failure, selection missing (no verdict; unknown selection status), binding mismatch (other job; other bytes), cap mismatch (verdict differs; a pass that carries a cap). `_incident_terminal`: shutdown (`interrupted`), stage failure, unverifiable end with candidates, unknown end (`internal_error`), unverifiable end and deadline end with no candidate (imageless by design, tested). `correction_interrupted`. Each exit with a held candidate delivers it as `unverified` with the failure reason and never a pass, an unmet list or a correction image. The generation flow delivers regardless of `allow_partial_result` (that flag only reaches the correction handoff, `generation_correction.py:241`). Covered by existing tests and cited, not duplicated: the persist-failed fallback (`test_generation_pipeline_attempt2.py:387,409`) and the restored-wait paths (`test_generation_deliverable.py`, restored tests).

### D1+D2 Configuration audit (rows; tests in `tests/unit/test_clarification_config.py` unless named)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Whether the planner's clarification outcome is honoured | `correction.clarification.enabled` | `StrictBool`, required, no source default | all 12 correction-capable tracked YAMLs (`true`), `configs/README.md` row | override: `test_dev_profile_declares_today_s_values_and_accepts_other_ones` (false); effect: `test_the_values_reach_the_gate_limit` and `test_clarification_flow.py` (switched off keeps today's path); refusal: `test_a_non_boolean_switch_is_refused`, `test_a_profile_without_the_block_is_refused`, `test_a_missing_key_in_the_block_is_refused` | configurable |
| Longest question that is shown | `correction.clarification.max_question_characters` | `StrictInt`, `>= 1`, required, no source ceiling | same 12 YAMLs (`200`) | override: same test (37, 5, 1); boundary: `test_clarification_flow.py` over-limit test (ignored, never cut); refusal: `test_an_invalid_question_limit_is_refused` (0, negative, bool, str, float) | configurable |
| Gate switch and limit reach the planner outcome | `requirement_runtime._clarification_limit` (derives the gate argument from the two values) | `None` when off; a non-positive int refused in the gate | n/a | `test_the_values_reach_the_gate_limit`; invalid limit: `test_clarification_flow.py` gate test | configurable (derived) |
| Planner may ask a question (prompt text) | `REQUIREMENT_LEDGER_V16` prompt, wire `requirement-planner-wire-v6` | revision-pinned prompt and schema; the wire grammar refuses a malformed object | `prompts/vlm/requirement-planner.md` | `test_clarification_contract.py` (18 malformed forms refused, accepted forms, v2 refusal) | protocol-bound |
| Best-candidate delivery on a failure exit (D2) | `policy.allow_partial_result` request flag under the existing deployment permission (not new) | unchanged | unchanged | `test_failure_exit_audit.py` (request flag true; the false and absent case is `test_partial_result.py`) | n/a, no new value |

**Literal classification (changed path).** `protocol-bound`: interpretation values `usable` / `none` (`requirement_ledger.py`), reason tokens `request_ambiguous` and `interpretation_unconfirmed` (`deliverable_label.py`), artifact schema `correction-clarification-v1`, media type, wire version `"1"`, wire revision `requirement-planner-wire-v6`, prompt revision `REQUIREMENT_LEDGER_V16`, receipt `schema_version` `"1"`, the parity copy `_CLARIFICATION_INTERPRETATIONS` in `wp8_live_io.py`. `safety-bound`: `_MAX_CLARIFICATION_BYTES = 32 KiB` (stored record read bound), the refused character ranges of `question_text_is_safe` (control, bidi, tag-block, surrogate, line separators), `MAX_LEDGER_TEXT` as the receipt's outer length bound, gate ids `G04` / `G14` / `G22` (existing allowlist rows reused). `test-only`: fixtures, questions and limits in the new tests. `configurable`: the two values above. `artifact-bound`: none. `defect`: none found.

**Held for the PM (not changed).** (a) G34 route refusal (`route_refusal` in `_run_admitted`) ends `failed` even when an earlier route kept a candidate; the A1 table makes G34 a hard refusal by decision, so I left it. (b) G15/G21 raw delivery exists only where the composite names the attempt.

## Handoff (D1+D2)

- **Current status (D1+D2, attempt 1, uncommitted, pending PM review):** D1 and D2 built; B1, C1, C2 not started.
- **D1+D2 checks (each run once).** Targeted set 568 test files (importers of every changed module, every test reading `configs/`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, the four digest-pin suites, the planner and wire contract tests, `test_automatic_mode`, `test_automatic_gate_sweep`, the 4 new files) via `test_slot.py` at `-n 2`: 39,221 passed, 105 skipped (Linux-only/symlink/missing-artifact skips), 2 failed. Both failures fixed and rerun green: (1) `test_automatic_dispatch.py::test_add_parent_fails_with_the_placement_reason` used an outcome double without `reason_codes` (double extended); (2) `test_wp8_live_io.py::test_parity_constants_equal_the_server_code` caught a real hole: the WP8 live receipt parser (`wp8_live_io.py`) refused any receipt that carried `clarification`; fixed (key allowed and validated: schema `"1"`, interpretation vocabulary, non-empty question) with a new accept/refuse test. Rerun after the fixes: `test_wp8_live*`, `test_wp8_review_classes`, `test_json_depth`, `test_support_preview_wp8`, `test_deliverable_label`, `test_config_key_effect`, `test_automatic_dispatch`, `test_failure_exit_audit`, `test_clarification_flow`: all green. flake8 `src tests`, `ruff check`, `ruff format --check`, mypy `--platform win32` and `--platform linux`: clean (440 files each).
- **Digest pins (reason).** The required `correction.clarification` block moved every config digest; recomputed with each test's own procedure in `test_auto_reference_off_golden` (9), `test_object_fit_config` (9), `test_vlm_provider_neutral` (8, plus `del payload["correction"]["clarification"]` before the POST_R1 compare), `test_call_limit_null` (7). Proof: deleting the block from each resolved payload reproduces the old pin. Run-439 overlays and the 412/429/439/451 manifests are byte-identical (no overlay or manifest path in `git status`).
- **Mutants (scratch copy `.tmp/d1d2/mut`, never in place; all killed):** M1 gate `none` check inverted (2 tests fail); M2 length limit dropped (2); M3 trusted-ledger condition dropped (1); M4 G22 demotion never fires (2); M5 receipt shows no `usable` question (2); M6 D2 fix reverted, identity mismatch drops the retained candidate (1, `test_an_identity_mismatch_after_a_retained_attempt_still_returns_that_attempt`); M7 `request_ambiguous` G04 branch removed (2).
- **`not_run`:** full suite (CI canonical); live planner behaviour of `usable`/`none` on a real 2B model (no model call); generation-side passthrough of the question (decision 3 in the progress log); Hypothesis property for the question grammar (a 18-form table plus the character-range table cover it; none added); Windows+Ubuntu dispatch.
- **Questions for the PM.** (1) G34 `route_refusal` after an earlier route kept a candidate ends `failed` (hard-refusal rule); should that deliver the earlier candidate? (2) Ignored `*.local.yaml` profiles (`configs/claude-vlm.local.yaml`, `configs/evaluation/*.local.yaml`) were not touched; any that carry a `correction` block need `clarification` or they are refused at load. (3) Wire v6 / prompt V16 change the planner prompt hash: the next live round re-baselines.
- **What was already done (A1):** the sweep test `tests/unit/test_automatic_gate_sweep.py` (new, untracked until the PM commits), the legacy-branch finding (no production path creates a None-mode job; no code change), two mutants killed, the R-074 register correction text above. No runtime file changed. Scratch under `.tmp/t-auto-gaps-a1/` removed.

## B1 build (R-028 pixel structure metrics; high-risk, decision 130; dark by default, decision 512)

Rulings applied: R9, R10, R12 (metric parts), R13 (gap 3.5) of `t-auto-gaps-rulings.md`; pre-mortem Class 1, 7.4, 8.1, 8.4, 8.5, 9.3, 9.4, gap 3.5.

### Fail-closed allowlist invariant (stated before code)

A global edit is `UNCHANGED` (structure may auto-pass) **only if all of these hold**, each evidenced affirmatively; every other state is `CHANGED` or `UNVERIFIED`, never a pass:

1. the VLM `StructuralComparison` is complete, non-empty, no object lost or added, identity and layout `passed` (existing rule, unchanged);
2. AND a `GlobalStructureReport` is present, `measured`, bound to the technical report's source and candidate sha256, computed by the implementation version and the parameter digest of the **configured** `correction.global_structure` block (thresholds are never read from the record);
3. AND the source has at least the texture floor of edge pixels (else `UNVERIFIED`), the candidate has at least the floor (else `CHANGED`), edge agreement (`min` of edge precision and recall) is at least `edge_agreement_min`, and the largest changed component fraction is at most `largest_changed_component_max_fraction`, both compared in exact rational arithmetic on integer counts.

Anything else maps as: no report, invalid or mis-typed report, unmeasurable image (undecodable, canvas mismatch, too small, computation error), digest or version mismatch, mis-bound hashes, untrusted verifier: `UNVERIFIED`; a threshold breach or a lost texture: `CHANGED`. `CHANGED` beats `UNVERIFIED` beats `UNCHANGED` when the VLM and pixel parts disagree. No resize on a size mismatch; EXIF transposed and alpha composited on one matte for both images; no module state; deterministic integer maths; tie-break by scan order. `structure_verified` additionally needs `correction.global_structure` (a required block of every profile, no source default), the existing calibration record, and a coordinator whose configured parameters equal the recorded digest. Committed profiles keep `completed_unverified_only`.

### Configuration impact

New required block `correction.global_structure` (class `GlobalStructureParameters`, `src/image_correction/global_structure_metrics.py`), in every committed profile and example, no source default, no source ceiling: `edge_agreement_min`, `largest_changed_component_max_fraction`, `edge_min_gradient`, `edge_density_fraction`, `edge_match_tolerance_px`, `changed_dilation_px`, `min_changed_area_fraction`, `min_edge_pixel_fraction` (texture floor), `min_dimension_px`, `analysis_max_side_px`, `max_image_pixels`. Consumers: the pipeline (`CorrectionPipeline(global_structure=...)` via both routes and the composer) and the coordinator (`CandidateCoordinatorSettings.global_structure`). Digest pins of every profile move (a required block is in the identity payload); recomputed with each test's own procedure.

### Research evidence

| Question | Primary source | Result |
|---|---|---|
| Decode, EXIF transpose, alpha composite, RGB to luma APIs | Pillow 12.3.0 `Image.open`, `ImageOps.exif_transpose`, `convert("RGBA")`; the matte composite and luma are integer numpy (installed source; same decode calls as `preservation_metric.py` and `technical_verifier._decode_full_image`) | exists; used unchanged |
| Array maths, run-length union-find, no scipy | numpy 2.5.3 (installed); `scipy` absent from `.venv` and `requirements*.txt` | integer-only numpy; no new dependency |
| Luma weights | ITU-R BT.709 (0.2126 / 0.7152 / 0.0722) as integers 2126 / 7152 / 722 over 10000 | `protocol-bound` |
| Hypothesis profile | hypothesis 6.168.3, `ci` profile derandomized | three properties in `test_global_structure_metrics.py` |

Note: `docs/note/R3-global-structure.md` (indexed in `docs/note/README.md`) holds the method; code inspection and CPU unit tests only, no live inference.

### Configuration audit (B1)

Consumers: `CorrectionPipeline(global_structure=)` via `ReviewedCorrectionComposer`, `gemini_correction_route`, `openai_images_correction_route`; `CandidateCoordinatorSettings.global_structure` (replay). All rows: validated config `GlobalStructureParameters` (frozen, `extra=forbid`, no default); profile entry in all 12 committed profiles/examples with the same placeholder number; override test `test_each_value_can_be_overridden_and_changes_the_profile_and_the_pipeline_input`; refusal tests `test_a_missing_value_is_refused`, `test_an_invalid_value_is_refused`, `test_a_profile_without_the_block_is_refused` (all in `test_global_structure_config.py`); no-ceiling proof `test_the_block_has_no_source_default_and_no_source_ceiling`.

| Key | Class | Committed value | Note |
|---|---|---|---|
| `edge_agreement_min` | configurable | 0.8 | float in (0,1]; exact-rational compare |
| `largest_changed_component_max_fraction` | configurable | 0.1 | float in (0,1] |
| `min_changed_area_fraction` | configurable | 0.005 | noise floor; float in (0,1] |
| `min_edge_pixel_fraction` | configurable | 0.01 | texture floor; float in (0,1) |
| `edge_min_gradient` | configurable | 48 | int >= 1 |
| `edge_density_fraction` | configurable | 0.15 | float in (0,1) |
| `edge_match_tolerance_px` | configurable | 2 | int >= 0 |
| `changed_dilation_px` | configurable | 3 | int >= 0 |
| `min_dimension_px` | configurable | 64 | int >= 3 |
| `analysis_max_side_px` | configurable | 512 | int >= 3 |
| `max_image_pixels` | configurable | 67108864 | int >= 1 |

All eleven committed numbers are uncalibrated placeholders (decision 512); `structure_verified` stays off in every profile (`completed_unverified_only`) and also needs the existing `structure_calibration` record.

Retained literals in the changed path: `GLOBAL_STRUCTURE_IMPLEMENTATION_VERSION = "1"` artifact-bound; `_ALPHA_MATTE = 128`, `_LUMA_WEIGHTS` / `_LUMA_SCALE` protocol-bound (fixed decode contract, bound into the report by the version); `SOBEL_MINIMUM_SIDE = 3` safety-bound (the 3x3 kernel needs it); the open/closed range bounds of the parameters safety-bound (a fraction outside them is meaningless); `GlobalStructureParameters | None = None` of the pipeline and coordinator safety-bound (no parameters means no pixel evidence, the gate returns unverified and the replay refuses `structure_verified`); reason-code strings protocol-bound; fixtures `test-only`. Defects: none.

Moved pins (a required block is in every identity payload), each recomputed with the test's own procedure; deleting `correction.global_structure` from the resolved payload reproduces every previous pin: `test_auto_reference_off_golden` (9), `test_object_fit_config.PRE_BLOCK_DIGESTS` (9), `test_vlm_provider_neutral.MERGED_DIGESTS` (8, test also deletes the block before the POST_R1 comparison), `test_call_limit_null.RESOLVED_STACK_SHA256` (7, base profile only; the 412/429/439/451 overlays and manifests are byte-identical). Evidence-hash manifests of `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence` and `qwen21_qualification` list `global_structure_metrics.py` (closure test). `tests/support/config_effect_allowlist.py` lists `GlobalStructurePixelInput` as an injected pairing, not a profile root.

### B1 build log

Done (all under `<worktree>`; scratch in `.tmp/b1/`, remove before handoff):
- `src/image_correction/global_structure_metrics.py` (new): `GlobalStructureParameters`, `GlobalStructureMeasurement` (integer counts, derived properties, exact `Fraction(repr(float))` threshold tests), `GlobalStructureReport`, `measure_global_structure` (EXIF transpose, alpha on matte 128, BT.709 integer luma, integer block mean, Sobel L1, top-density edge map with gradient floor, Chebyshev tolerance match, run-length union-find component, scan-order tie-break), `parameters_digest`. Versions: Pillow 12.3.0, numpy 2.5.3, Python 3.12.10, no scipy.
- `structural_verification.py`: `StructuralDecision.pixel` (omitted when None), `GlobalStructurePixelInput`, `evaluate_global_structure(evidence, pixels=None, *, source_sha256, candidate_sha256)`; verdict severity changed > unverified > unchanged.
- `result_gate.py`: `ResultGateInput.global_structure_pixels`; `correction_pipeline.py`: ctor `global_structure`, `_global_structure_pixels` at both gate sites; `correction_composition.py` (`global_structure_parameters_from`, composer arg) and both routes pass it; `config.py`: required `CorrectionSettings.global_structure`; 12 profiles/examples carry the block (`completed_unverified_only` unchanged); `candidate_coordinator.py`: `CandidateCoordinatorSettings.global_structure`, replay re-measures from the stored source and raw candidate and re-gates with this deployment's parameters.
- Tests written and green: `test_global_structure_metrics.py` (112), `test_global_structure_pixel_gate.py` (37), `test_global_structure_replay.py` (11).

Also done: `tests/unit/test_global_structure_config.py` (63), docs note `docs/note/R3-global-structure.md` + index line + `configs/README.md` row (`implementation-notes.md` left to the PM at acceptance, 113).

### Checks (each run once on the final bytes, through `test_slot.py` at `-n 2`)

| Check | Result |
|---|---|
| 418 files: importers of `structural_verification`, `result_gate`, `candidate_coordinator`, every test reading `configs/`, replay validators | 30620 passed, 93 skipped, 29 failed; all 29 were route tests (fake composers without the new `global_structure` keyword, settings stubs for the strict accessor); fixed in the tests, the three files plus `test_config_key_effect` rerun: 129 passed |
| `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`, `test_evidence_hash_scopes`, `test_json_depth`, `test_config_key_effect` | 1015 passed after the re-pins; the single `test_config_key_effect` failure (`GlobalStructurePixelInput` unlisted) fixed and passed in the rerun above |
| `flake8 src tests`, `ruff check`, `ruff format --check src tests` | clean |
| `mypy --platform win32` and `--platform linux` (441 files) | no issues |
| `test_global_structure_metrics.py` after the M5 test | 113 passed |

### Targeted mutants (decision 110; scratch copy, three new test files, `-x`)

| Mutant | Result |
|---|---|
| M1 edge agreement `>=` to `>` | killed |
| M2 noise floor ignored | killed |
| M3 candidate hash binding dropped | killed |
| M4 weaker verdict loses (`min` for `max`) | killed |
| M5 right-hand diagonal touch `<=` to `<` | **survived** at first (only the down-right diagonal was tested); added `test_components_join_along_both_diagonals`; killed on replay |
| M6 replay trusts the recorded report | killed |
| M7 EXIF transpose removed | killed |
| M8 source texture floor ignored | killed |

### not_run

- Live effect: no real round 504 edit was measured; the committed thresholds are placeholders and the feature stays dark (`completed_unverified_only`).
- Full suite (the Ubuntu CI of the push is canonical), Windows/Linux CI.
- Chained multipass whole verification pairs a different source sha and ends `global_structure_pixel_misbound` (fail closed); binding that pairing is a follow-up.
- Second reviewer (high-risk, decision 130) and the pre-mortem sibling sweep by another agent: PM.

## B1 fix 1 (review rev-b1-sonnet PASS, five P3; PM rulings below; scratch `.tmp/b1fix1/`)

Source: `.tmp/reviews/rev-b1-sonnet.md` (F1-F5). Base `81a0d89f`. Targeted tests only, no wide run (the Ubuntu CI is canonical).

**PM decision pending user review (F1):** decision 512 says B1 is dark by default, so under `completed_unverified_only` a CHANGED pixel verdict must not change delivery (no `NOT_COMPLETED`, no route fallback, no reject); it is recorded in the receipt only. Pixel verdicts change outcomes only when a profile selects `structure_verified`.
- Design: `GlobalStructurePixelInput.decides` (required bool, no default). `evaluate_global_structure` joins the pixel verdict only when `decides`; otherwise the verdict is the inventory's alone. `StructuralDecision` gains `pixel_verdict` and `pixel_reason_code` (omitted when None, so old dumps and digests stay valid) so the finding is always in the receipt. An unreadable or forged pixel input always decides (fail closed). `CorrectionPipeline(global_structure_decides=)` and `ReviewedCorrectionComposer(global_structure_decides=)` take `global_structure_decides_from(settings)` (true only for `structure_verified`) from both routes; the coordinator replay builds its pixel input with the same mode, so a decision recorded in one mode never replays as a structure-mode pass.
- Pre-B1 behaviour kept: a VLM-inventory CHANGED still ends `NOT_COMPLETED` in every mode (it did before B1); only the pixel part is dark.
- Profile comment in the 12 profiles rewritten (it said "bind nothing"; now says: measured and recorded only unless `structure_verified`).

**F3 fixed:** `_decode_rgb` no longer uses `warnings.catch_warnings` (process-wide, not thread-safe). It applies Pillow's own ceiling (`Image.MAX_IMAGE_PIXELS`, the warn threshold) and `max_image_pixels` to the header size after `Image.open`; Pillow's hard error band is still caught. Tests: 8 threads x 200 decodes leave `warnings.filters` untouched; AST guard against `catch_warnings`/`simplefilter`/`MAX_IMAGE_PIXELS` assignment; the warn band (between the ceiling and twice it) is refused `image_too_large`.

**F4 fixed:** `GlobalStructureParameters` refuses `min_changed_area_fraction` > `largest_changed_component_max_fraction` (exact decimals). Effect, for the PM: with the refusal the component test reduces to `area > max` (the floor can no longer exceed the maximum), so `min_changed_area_fraction` is now a validated lower bound with no separate effect on the verdict. Question for the PM: keep the key (no profile change, no pin change) or remove it in the calibration round (touches all 12 profiles and the pins).

**F2 (no code change):** the 11 committed values must be calibrated on real edits (textured scenes) before any profile selects the structure mode. New `tests/unit/test_global_structure_textured.py` documents the current separation on one synthetic textured scene (smooth colour field plus four discs, committed dev values): a lost disc, an added disc and a pure hue shift (+30, +90, +180) all fail the edge test alike, a darkening passes it, brightening 1.6 fails, and the component bound never fires. Documenting, not a target; the reviewer's scene saw small losses pass, so the result is scene-dependent.

**F5:** no change (16-bit and chained multipass stay fail closed, already tracked).

Changed: `structural_verification.py`, `result_gate.py`, `correction_pipeline.py`, `correction_composition.py` (+ `global_structure_decides_from`), both routes, `candidate_coordinator.py` (replay mode), `global_structure_metrics.py` (F3, F4); the 12 profile comments; `docs/note/R3-global-structure.md`; the `configs/README.md` row. Tests: new `test_global_structure_pipeline.py` (8) and `test_global_structure_textured.py` (10); additions to `_pixel_gate`, `_replay`, `_metrics`, `_config`; route-test fakes take the new keyword.

### Checks (each run once on the final bytes, via `test_slot.py`, `-n 2`; no wide or full-suite run)

| Check | Result |
|---|---|
| 34 files: the 32 tests that name `global_structure`, `structural_verification` or `apply_result_gate` (incl. all pin suites `test_auto_reference_off_golden`, `test_object_fit_config`, `test_vlm_provider_neutral`, `test_call_limit_null`, the route tests, `test_candidate_coordinator`, `test_correction_pipeline`, `test_result_gate`), `test_composite_pipeline`, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` | 2605 passed. No pin moved (a new field is omitted when None, comments do not parse), so no re-pin and no manifest change |
| `test_global_structure_pipeline.py` (gained the composer test after the run above) | 8 passed |
| `ruff format --check`, `ruff check`, `flake8 src tests` | clean (`1413 files already formatted`, `All checks passed!`, flake8 exit 0) |
| `mypy --platform win32` and `--platform linux` | `Success: no issues found in 441 source files` each |
| configs sweep (`rg -l "configs/" tests`, 355 files) and every test importing a changed module (143 files) | `not applicable`: a wide run is barred in a worktree; the YAML change is comments only (parsed values and digests unchanged, proven by the four pin suites and `test_config_key_effect`). Left to the Ubuntu CI |

### Targeted mutants (decision 110; scratch copy; the five global-structure test files, `-x`)

X1 pixel verdict always decides: killed. X2 pixel verdict never decides: killed. X3 replay mode forced to deciding: killed. X4 floor equal to maximum refused (`>` to `>=`): killed. X5 Pillow ceiling not applied: killed. X6 composer drops the mode: killed. X7 mode read from the wrong selection: killed. 7 of 7.

### Configuration audit delta (no new profile key)

- `GlobalStructurePixelInput.decides`: `configurable`-derived (true only when `correction.review.automatic_global_pass` is `structure_verified`, via `global_structure_decides_from`); required, no default; non-bool refused (`test_the_deciding_flag_has_no_default_and_must_be_a_real_bool`); override and selection test `test_the_deciding_mode_is_the_structure_verified_selection_and_nothing_else`; no committed profile selects it (`test_no_committed_profile_lets_the_pixel_verdict_decide`).
- `global_structure_decides=False` default of `CorrectionPipeline` and `ReviewedCorrectionComposer`: `safety-bound` (no mode means record only, never a pass); a deciding pipeline without parameters is refused (`ValueError`, tested).
- F4 cross-field rule: refusal tests `test_a_floor_above_the_component_maximum_is_refused` (config, 4 cases) and `test_a_floor_above_the_maximum_is_refused_not_a_silent_off_switch`; equal values accepted.
- F3 literals: none added; the Pillow ceiling is read from `Image.MAX_IMAGE_PIXELS` (library-bound), never written.
- Retained literals unchanged from the B1 audit; `defect`: none.

### not_run

Live effect and calibration on real edits (F2); the configs sweep and the 143 importer files (wide, CI); second reviewer of this delta (PM); Gemini review findings that may follow.

## Handoff (B1)

- **Current status:** A1 done; Step 0 answers recorded above. B1 built (`81a0d89f`), reviewed PASS (rev-b1-sonnet), and B1 fix 1 applied in the worktree (F1-F4, section "B1 fix 1"), awaiting the PM's commit and any Gemini findings; dark by default, now also recorded-only outside `structure_verified`. C1, C2, D1, D2 not started.
- **What was already done:** the sweep test `tests/unit/test_automatic_gate_sweep.py` (new, untracked until the PM commits), the legacy-branch finding (no production path creates a None-mode job; no code change), two mutants killed, the R-074 register correction text above. No runtime file changed. Scratch under `.tmp/t-auto-gaps-a1/` removed.
- **What the next agent must do:** the PM updates the register rows once at acceptance (R-074 `done`, plus R-028/R-260/R-262 corrections from section 2). After the T-CFG, T-PLACE and E1 merges and a pre-mortem, B1, then C1, C2, D1, D2 in the Q5 order. After T-PLACE merges, rerun `test_automatic_gate_sweep.py`; a new site there must be guarded or added to `_EXCEPTIONS` with a reason.
- **B1 for the next agent:** calibrate the eleven `correction.global_structure` numbers on the round 504 edits before any profile selects `structure_verified`; bind the chained-multipass source pairing; do not repeat the pin recomputation (done, proof in the audit).
- **What must not be repeated:** the sweep and legacy-branch trace; the E1 work (`input_image`, `user_references`); the T-CFG flip of `allow_partial_result`; per-language keyword rules for marks.

## Integration merge 2026-10-29c (MERGE-1029c; R-260, R-070, R-028, R-259)

### Step 0 (decision 336; written before any edit; waits for PM approval)

**Unknowns and failure modes.**
- Seven textual conflicts (one hunk each): `planner_wire_schema.py:25`, `requirement_ledger.py:8` (imports: `Iterable` vs `unicodedata`), `requirement_planner.py:1670` (prompt text), `contracts/REQUIREMENT_PLANNER.md`, `prompts/vlm/requirement-planner.md`, `prompts/README.md`, `implementation-notes.md:3958`. Auto-merged files may still hold semantic clashes: `merged_vlm_contract.py` is changed on both sides and names wire-v6 at lines 165, 447, 625; `requirement_ledger.py` and the planner gate outside the hunks.
- Revision strings `V16` / `wire-v6` also live in tests, `tests/fixtures/removal_flag_probe_v1.json`, `scripts/removal_flag_probe.py`, `docs/note/R3-R259-change-kind-plan.md`, `contracts/README.md`, `prompts/vlm/merged-vlm.md` and both earlier task files. A missed literal leaves a wire/prompt mismatch that only some tests catch.
- Pins: the prompt text, the wire schema and (likely) the merged-VLM prompt change, so prompt/schema digests move. Config digests were already moved by D1+D2 (`correction.clarification`) and may move again. Each pin test has its own procedure; a moved key not explained by the two declared changes is a defect to report, not to re-pin.
- Run-439 overlays and the 412/429/439/451 manifests must stay byte-identical. I do not yet know whether any of them hash the planner prompt or schema (a grep of `configs/` finds no revision literal, so they are probably untouched); I will verify by hash before and after.
- Interaction risk: a clarification reply on a repair must not set or keep `requested_edit` (F-REMOVAL repair hold), and a flagged negative must not bypass `request_ambiguous`. Each lives in code written by a different side.
- No Git write command is allowed, so conflict markers are removed by editing only; `git diff` and `git status` stay read-only. `ANTHROPIC_BASE_URL` is already unset.

**Questions (ranked; each with the answer I will use unless told otherwise).**
1. The brief names B1 as a second step after the PM commits. Proposed: this task covers the merge only. I stop after the merge report and wait for a new message for B1, which needs its own Step 0, research gate and Configuration impact.
2. Where do `requested_edit` and `clarification` sit in wire-v7? Proposed: both optional members stay as written on their sides (`requested_edit` on the dependent negative branch, `clarification` at the root). The literals become `requirement-planner-wire-v7` and `REQUIREMENT_LEDGER_V17`; payload contract version stays "3".
3. Decision numbers: the combined record cites 512, 515 (D1+D2) and 516, 522 (F-REMOVAL) and adds no new number. Proposed: yes.
4. Prompt text order in `requirement_planner.py`: the F-REMOVAL `change_kind`/`requested_edit` sentences first, then the clarification sentences, as one passage. Proposed: yes.

**Plan.**
1. Hash the run-439 overlays and the 412/429/439/451 manifests (before-state). Record each pin's parent values (digests at `964b23b8` and at `456c5abc`) with a script under `.tmp/merge-1029c/`.
2. Resolve the seven conflicts keeping both sides. Renumber to V17 / wire-v7 in source, tests, fixtures, scripts, docs, contracts and prompts (grep by literal, then by meaning).
3. Run the digest-pin suites. Re-pin only keys whose change the two declared changes explain; produce a key-by-key table against both parents; report any other moved key.
4. Read the interaction paths (repair hold, `request_ambiguous` gate); add one test per untested interaction.
5. Focused tests through `test_slot.py` at `-n 2` (the listed sets), then flake8, Ruff check and format, mypy win32 and linux once; 3-6 mutants on the resolutions and re-pins in a scratch copy.
6. Re-hash the overlays and manifests, write the full record here, delete `.tmp/merge-1029c/`, reply in at most 12 lines.

**Finish line (checkable).** No conflict marker in the seven files (`rg "^(<<<<<<<|=======|>>>>>>>)"` empty). `rg "REQUIREMENT_LEDGER_V16|requirement-planner-wire-v6"` finds only historical notes. The listed test sets pass. Overlay and manifest hashes equal the before-state. Both interaction tests pass. Lint and mypy are clean. Every mutant is killed or reported.

**Configuration impact.** None new: the merge adds no operational value (`correction.clarification.*` and `requested_edit` come from the parents and were audited there). The revision literals are `protocol-bound`. The parents' audit rows stay valid and are re-checked by the pin and config suites in step 3.

### Steps (PM go received: plan approved as written, answers 1-4 as proposed)

1. Hashed the 64 files of `configs/overlays/*` and `configs/evaluation/*.json` (this includes the run-439 overlays and the 412/429/439/451 jobs manifests) before any edit.
2. Resolved the seven conflicts (below), renumbered to V17 / wire-v7, swept every literal.
3. Pin proof (below); interaction tests; focused run; lint; mutants; re-hash.

### Conflicts and resolutions (nothing of either side dropped)

| File | Resolution |
|---|---|
| `src/image_correction/planner_wire_schema.py` | One comment naming both parallel drafts (F-REMOVAL `requested_edit` on the dependent branch, R-260 root `clarification`); `PLANNER_WIRE_SCHEMA_REVISION = "requirement-planner-wire-v7"`. The grammar for both was already auto-merged (`requested_edit` at the dependent branch, `clarification` at the root). |
| `src/image_correction/requirement_ledger.py` | Imports: `unicodedata` (clarification question check) and `Iterable` (flag hold). |
| `src/image_correction/requirement_planner.py` | Prompt text: the F-REMOVAL `change_kind` / `requested_edit` sentences first, then the clarification sentences, one passage; the clarification side's older "a negative item's change_kind is ignored" line is superseded by the F-REMOVAL wording (default negative ignores the tag; flagged negative keeps it). `PLANNER_PROMPT_REVISION = "REQUIREMENT_LEDGER_V17"`. |
| `contracts/REQUIREMENT_PLANNER.md` | Title and intro say payload v3 / wire v7 (prompt V17); the F-REMOVAL paragraph is kept whole; the clarification paragraph is kept whole; the clarification side's repeat of the v2/v5 sentences (an older form without the flag) is kept once, in the F-REMOVAL form. One new sentence states the interaction rule. |
| `prompts/vlm/requirement-planner.md` | Revision history: one V17 entry naming both changes and keeping the probe reference; title and "rendered with wire v7". |
| `prompts/README.md` | One `REQUIREMENT_LEDGER_V17` row naming both changes. |
| `implementation-notes.md` | Both entries side by side; a new MERGE-1029c entry after them. |

Literal sweep (V16 / wire-v6 to V17 / wire-v7): `requirement_planner.py`, `planner_wire_schema.py`, `merged_vlm_contract.py` (3), `requirement_ledger.py` (4 comments), `gemini_flash_lite_planner.py` (comment), `scripts/removal_flag_probe.py`, `tests/fixtures/removal_flag_probe_v1.json` (purpose text only; cases unchanged, no test hashes the fixture), tests `test_clarification_contract`, `test_merged_vlm_contract`, `test_planner_wire_schema`, `test_planner_contract_v3`, `test_requirement_planner`, `test_removal_requested_edit` (one test renamed `..._wire_v7_...`), `prompts/README.md`, `prompts/vlm/merged-vlm.md` (3), `prompts/vlm/requirement-planner.md`, `contracts/README.md`, `docs/note/README.md`, `docs/note/R3-R259-change-kind-plan.md`. Left as history: `tasks/R3_R259_TASK.md`, the D1+D2 sections of this file, the two older `implementation-notes.md` entries (the new entry says so). Final check: `rg "REQUIREMENT_LEDGER_V16|requirement-planner-wire-v6" src tests scripts prompts contracts docs configs` finds nothing. The application wire "0.5/0.6" is a different identity and is unchanged.

### Pins moved, key by key

No pin needed re-pinning: the four digest-pin suites passed unchanged on the merged tree. Reason: the wire/prompt revision strings are in no committed digest pin (no test pins a planner prompt or schema hash), and F-REMOVAL changed no config key, so the merged digests equal D1+D2's.

- Literal comparison (`pins.py`, `git show` of each parent): in `test_auto_reference_off_golden` (12 literals), `test_object_fit_config` (9), `test_vlm_provider_neutral` (30), `test_call_limit_null` (16) the merged literals equal parent B (`456c5abc`, D1+D2) exactly, and parent A (`964b23b8`, F-REMOVAL) equals the common base `2b2c4e90` exactly. So F-REMOVAL moved no pin and the merge moved none beyond D1+D2.
- Procedure proof (`pinproof.py`, each test's own procedure): `test_call_limit_null` seven stacks (412, 429, 439, 451, claude-escalation, dev, linux-h200) and `test_auto_reference_off_golden` nine profiles: the computed digest equals the merged pin, the merged pin equals parent B, and the digest with the one declared key `correction.clarification` removed equals parent A's pin; all 16 rows `True True True True`. `test_object_fit_config` (its `exclude`) and `test_vlm_provider_neutral` (`del payload["correction"]["clarification"]` before the POST_R1 comparison) encode the same proof and pass. No other moved key exists; none to report as a defect.
- Run-439 pinned overlays, the 412/429/451 manifests and every other file of `configs/overlays` and `configs/evaluation/*.json`: sha256 of all 64 files identical before and after (`diff` empty), and `git diff HEAD` on them is empty.

### Interaction invariants

Read: `_hold_repair_to_first_reply` / `repair_raises_edit_flag` look only at requirements, never at `clarification`; the merged-VLM `_accept(hold=True)` uses the same helper; the gate's `request_ambiguous` check (`correction_gate.py:548`) runs on the ledger before the audit, whatever the items are. Both held; three of the four combinations were untested, so `tests/unit/test_planner_v7_interactions.py` (new, 45 tests) adds:

1. A repair cannot turn the flag on whatever either reply asked (clear, `none`, `usable`; both planner providers): not trusted, `planner_repair_dropped_requirement`, NEEDS_REVIEW (18 cases). Note: the untrusted ledger still lists the repaired flag, as before; it cannot reach an edit because only trusted ledgers do.
2. A clarifying repair after an unreadable first reply cannot flag (6 cases).
3. A flag the first reply set survives a repair that carries its own question; a repair that drops the flag is not rescued by a question (4 cases).
4. The same on the merged-VLM Claude route, both triggers (`per_request`, `arm`): refusal `REPAIR_RAISED_EDIT_FLAG` for 12 combinations, plus the keep case.
5. Gate: a ledger of flagged removal negatives with an honoured `none` question ends `request_ambiguous`, no audit call (`auditor.calls == 0`); with `usable` the audit runs, the flag is untouched, no `request_ambiguous`.
6. Prompt: the one V17 system text holds the `requested_edit` instruction before the clarification instruction, both schema members are offered.

Wording note for the PM: "a clarification reply can never set or keep `requested_edit` on a repair" is implemented as the existing F-REMOVAL hold, which still lets a repair keep a flag the first reply set inside the same span; the question changes nothing about that. If "never keep" was meant literally, that is a new rule, not a merge.

### Checks (each run once on the final bytes)

- Focused set: 433 test files (every file under `tests/` that reads `configs/` or imports a planner wire schema, requirement ledger, requirement planner or merged VLM contract module, plus the named suites and the new file): **34608 passed, 97 skipped (Windows or missing local artifacts, same reasons as in parent runs), 0 failed**, 56 min at `-n 2` through `test_slot.py`. Four ratchet and gate suites that were not in that set (`test_bound_scope_ratchet`, `test_bound_scope_ties`, `test_le_cap_ratchet`, `test_le_cap_scan`) plus `test_r3_audit_nonhook` ran with the new file after the docs edits: 156 passed. The new test file was reformatted after the big run (lint only) and rerun: 45 passed.
- flake8 `src tests`: clean. Ruff check `src tests scripts`: all checks passed. `ruff format --check`: "1498 files already formatted". mypy `--platform win32` and `--platform linux`: "Success: no issues found in 440 source files" each.
- Mutants on the scratch copy `.tmp/merge-1029c/mut` (8, all killed): M1 drop the `requested_edit` sentence from the prompt and M2 drop the clarification sentence (both survived the existing suites; killed by the new prompt-order test), M3 wire revision back to v6, M4 prompt revision back to V16, M5 gate skips `request_ambiguous` when a flagged negative exists, M6 planner hold stops checking the flag, M7 merged plan validator refuses `clarification`, M8 `unicodedata` import broken. Baseline of that selection before mutating: 406 passed, 1 skipped.
- Mishap: a second ad-hoc pytest run shared the long run's basetemp and its cleanup failed with a PermissionError on some of the long run's temp files; the long run still ended with 0 failures. Ad-hoc runs then used their own basetemp.

### Configuration audit

No operational value added or changed (merge). Retained literals in the changed path: the revision strings `requirement-planner-wire-v7` and `REQUIREMENT_LEDGER_V17` are `protocol-bound`; `usable` / `none`, `request_ambiguous`, `interpretation_unconfirmed` are `protocol-bound` (D1+D2 rows); `ALLOWED_NEGATIVE_CHANGE_KINDS` and `NEGATIVE_LIFT_OPERATIONS` are `safety-bound` (F-REMOVAL rows); the new test file's literals are `test-only`. The parents' rows are re-verified by the config suites above (override and refusal tests for `correction.clarification.*` pass in `test_clarification_config.py`).

### not_run

Full suite (CI is canonical); live behaviour of the combined V17 prompt on the local 2B planner and the pre-registered 30-prompt probe (no model call); Windows plus Ubuntu dispatch; B1 (waits for the PM commit and its own Step 0).

### Handoff

- **Current status:** conflicts resolved in the working tree, nothing staged or committed by me; `git status` still shows the seven files as unmerged (UU) until the PM stages them.
- **What was already done:** everything above.
- **What the next agent must do:** the PM stages the seven resolved files plus `tests/unit/test_planner_v7_interactions.py` and commits; then B1 gets its own Step 0.
- **What must not be repeated:** the 34k-test focused run, the pin proof, the literal sweep.

## Integration merge 2026-10-29d (MERGE-1029d; R-028, R-260, R-070)

### Step 0 (decision 336; written before any edit; waits for PM approval)

**Unknowns and failure modes.**
- Seven conflicted files: `docs/note/README.md` (1 hunk), `src/image_correction/config.py:8891` (two required `CorrectionSettings` fields, `clarification` and `global_structure`: both are simply kept), `tasks/R3_AUTO_GAPS_TASK.md:165` (D1+D2 sections vs B1 sections, with the common Handoff tail interleaved at lines 380-387: the same bullets belong to two handoffs), and the four digest-pin suites: `test_auto_reference_off_golden` (9 hunks), `test_vlm_provider_neutral` (3), `test_call_limit_null` (2), `test_object_fit_config` (1).
- The 12 tracked profiles auto-merged with both blocks (`rg "^  clarification:"` and `rg "^  global_structure:"` each find 12); a mistake there (a duplicate key, a lost block) would fail at load and is caught by the config sweep.
- Pins: every digest of every profile/stack now carries both required blocks, so none equals either parent. Each pin test has its own procedure (the golden suite hashes `runtime_config_sha256`, `test_call_limit_null` and `test_object_fit_config` dump with an `exclude`, `test_vlm_provider_neutral` deletes keys before the POST_R1 comparison). Their comments each explain the parent's move by one block; the merged comment must explain two. Digest-affecting side effects beyond the two blocks (e.g. B1's `config.py` default handling or the `config_effect_allowlist` entries both sides edited) would show as a digest that is not reproduced by deleting exactly the two blocks: that is a defect to report, not to re-pin.
- Overlays and manifests: the run-439 overlays and the 412/429/439/451 manifests must stay byte-identical (hashed before and after, as in MERGE-1029c). B1 changes only profile YAMLs, no overlay, per its diff.
- B1 touches `candidate_coordinator.py`, `correction_pipeline.py`, `correction_composition.py`, `structural_verification.py`, `result_gate.py`, several route modules and `tests/support/config_effect_allowlist.py`; D1+D2 changed `candidate_coordinator.py`, `config.py`, `automatic_review.py`, `correction_gate.py`. Git merged `candidate_coordinator.py` and the allowlist without a conflict, but a semantic clash (two new terminal paths, an allowlist row for `clarification` and `global_structure`) is possible and needs a read, not only a test run.
- Runtime budget: the MERGE-1029c focused set took 56 minutes at `-n 2` (34.6k tests). The same set is needed, plus B1's new `test_global_structure_*` files; I will run it once in the background with a private basetemp and no ad-hoc run sharing it (the lesson from the last mishap).

**Questions (ranked; each with the answer I will use unless told otherwise).**
1. Task-file resolution. Proposed: keep every section of both sides in the order D1+D2 build, D1+D2 Handoff, B1 build, B1 fix 1, B1 Handoff, each Handoff renamed with its task ("Handoff (D1+D2)", "Handoff (B1)"); the interleaved common tail bullets stay once, under the B1 Handoff, with the D1+D2 pair kept as its own bullets. Nothing dropped; no PM-owned file touched.
2. Pin values. Proposed: the merged pin is whatever the test's own procedure computes on the merged tree, accepted only if (a) deleting exactly `correction.clarification` and `correction.global_structure` reproduces the common base pin, (b) deleting only `global_structure` reproduces parent A's (D1+D2, `92565f23` side) pin, and (c) deleting only `clarification` reproduces parent B's (B1) pin. Any other mismatch is reported, not re-pinned.
3. Interaction tests. Proposed: add one test only if the read finds an untested interaction. My expectation: a `clarification: none` outcome ends the job before the audit call and so never reaches B1's structure gate, and a `usable` question must not turn a `structure_verified` global pass into `passed`. Both are checked by reading the gate order; a test is added for whichever is unpinned.
4. Mutants. Proposed: 4-6 on the scratch copy: drop `global_structure` from one resolved pin file's exclude, drop `clarification` from another, the `config.py` field order/duplicate (a field removed), the task-file-independent literal in the docs index is not mutable; plus one on the structure gate / question order if a new test is added.
5. Scope boundary. Proposed: no calibration, no profile switching to `structure_verified`, no register edits; PM-owned files untouched.

**Plan.**
1. Hash the 64 overlay/manifest files (before-state); read both sides' pin comments and the three parents' pin literals (`git show` of `964b23b8`-lineage parent A = current `HEAD`, parent B = `669ec428`, base `2b2c4e90`).
2. Resolve `config.py`, `docs/note/README.md` and the task file (Q1); resolve the four pin suites by merging both sides' comments and recomputing every pin with the test's own procedure.
3. Prove key by key (script like `pinproof.py`): merged digest, merged minus both blocks = base, minus one block = each parent.
4. Read the gate order and the allowlist for semantic clashes; add the interaction test if one is untested.
5. Focused tests through `test_slot.py` at `-n 2` (the listed sets plus B1's `test_global_structure_*` and the new test), flake8, Ruff check and format, mypy win32 and linux once; 4-6 mutants.
6. Re-hash overlays/manifests; write the full record here; clean scratch (keep small cited scripts); reply in at most 8 lines.

**Finish line (checkable).** No conflict marker in the seven files; the 16+ pins of the four suites pass with the proof table all `True`; overlay and manifest hashes identical; listed sets pass; lint and mypy clean; mutants killed or reported; the task file holds all sections of both sides.

**Configuration impact.** None new: the merge adds no operational value (`correction.clarification.*` and `correction.global_structure.*` come from the parents and were audited there). Their override and refusal tests (`test_clarification_config.py`, `test_global_structure_config.py`) run in the focused set and must pass together.

### Steps (PM go received: plan approved, answers 1-5 as proposed; progress log)

1. Hashed the 64 overlay/manifest files (`.tmp/merge-1029d/hash_before.txt`); resolved `docs/note/README.md` (B1 entry plus HEAD's richer R-259/F-REMOVAL entry; B1's older R-259 line is superseded), `config.py` (both required fields kept), the task file (both sections kept, Handoffs renamed).
2. Resolved the four pin suites with parent A's literals and both sides' comments, then `repin.py` computed every merged pin with each test's own procedure: 24 rows, all `True` in the three-way proof; applied 22 distinct pins; comments updated to say both blocks.
3. Read the gate order (G18-G20 global structure before the G22 `usable` question) and added `tests/unit/test_global_structure_clarification.py` (4 tests, passing). Next: focused run (private basetemp, background), lint, mypy, mutants, re-hash, record.
4. Focused run, lint, mypy, mutants, re-hash done (below); the run found a B1 ratchet defect, fixed by classification rows (below).

### Conflicts and resolutions (nothing of either side dropped)

| File | Resolution |
|---|---|
| `src/image_correction/config.py` | `CorrectionSettings` keeps both required fields, `clarification` (D1+D2) and `global_structure` (B1), each with its own comment; no default for either. |
| `docs/note/README.md` | B1's `R3 global structure` entry plus HEAD's R-259 entry (which already carries the F-REMOVAL addition); B1's older R-259 line is superseded by HEAD's, nothing else differed. |
| `tasks/R3_AUTO_GAPS_TASK.md` | All sections of both sides in order: D1+D2 build, `Handoff (D1+D2)`, B1 build, B1 fix 1, `Handoff (B1)` (the common tail bullets once, under the B1 handoff), then the two merge records. |
| `test_auto_reference_off_golden.py` (9 hunks), `test_object_fit_config.py`, `test_call_limit_null.py` (2), `test_vlm_provider_neutral.py` (3) | Both sides' comments kept; every pin is the digest the test's own procedure computes on the merged tree (table below); comments say both blocks are in every pin; the VLM-neutral POST_R1 walk deletes both `correction.clarification` and `correction.global_structure`. |

### Pins moved, key by key (`repin.py`, output `repin_out.txt`)

Every pin of all four suites moves, because the merged profiles carry both required blocks and no pin equals either parent. Per key, with each suite's own procedure (golden: `runtime_config_sha256` and the identity payload; call-limit: `model_dump_json(exclude=...)`; VLM-neutral: `runtime_config_sha256` of the composition), the proof requires all four of: (a) the digest minus both blocks equals the common-base pin (`2b2c4e90`), (b) minus `global_structure` equals parent A's pin (D1+D2, HEAD `499259da`), (c) minus `clarification` equals parent B's pin (B1, `669ec428`), (d) the merged pin differs from A and B. Result: **24 rows, 24 pass all four** (9 golden profiles, 7 call-limit stacks 412/429/439/451/claude-escalation/dev/linux-h200, 8 VLM-neutral compositions). `test_object_fit_config` pins equal the golden ones (its test also asserts them against the disabled-block payload). 22 distinct digests were written (the `dev+bare` and `linux-h200+bare` VLM rows reuse the golden digests). No other key moved: no defect to report in the pins. `--apply` refuses to write unless all rows pass.

Overlays and manifests: sha256 of the 64 files in `configs/overlays/*` and `configs/evaluation/*.json` (run-439 overlays, 412/429/439/451 manifests) identical before and after (`diff` empty), and `git diff` against both parents is empty for them.

### Interaction read and test

Gate order in `candidate_coordinator.py`: the global-structure exits (G18 failed/unqualified evidence, G19 unbound, G20 `global_structure_check_unqualified`) precede the G22 `interpretation_unconfirmed` branch, so a stored `usable` question downgrades even a structure-verified pass, and an earlier unverified gate keeps its own reason. A `none` question never reaches the coordinator (the gate ends the job before the audit, D1). Untested before, so `tests/unit/test_global_structure_clarification.py` (4 tests) pins: structure_verified without a question passes; with `usable` it ends `completed_unverified` at G22 with the unverified label; with `completed_unverified_only` it still ends at G20; with unbound evidence it stays `failed`. `config_effect_allowlist.py` merged without conflict and holds B1's row.

### Defect found by the ratchets (B1 side; fixed here, review it)

The focused run failed three ratchet tests (`test_le_cap_ratchet::test_every_cap_is_classified`, `::test_counts_match`, `test_bound_scope_ratchet::test_every_bound_is_classified`): B1's new `global_structure_metrics.py` declares `UnitFraction` (`gt=0.0, le=1.0`) and `OpenUnitFraction` (`gt=0.0, lt=1.0`) with no inventory row. It is a B1 defect, not a merge effect (the B1 branch lacks the rows too; B1's own test list did not include the ratchets). Fix: two rows classified `protocol-bound` with the existing wording for the unit-interval domain (`le_cap_inventory.json`: total 302, protocol-bound 238; `bound_scope_inventory.json`: `unit-domain`), and the two generated tables `tasks/R3_CONFIG_CLEANUP_LE_INVENTORY.md` and `tasks/R3_CONFIG_CLEANUP_BOUND_SCOPE.md` regenerated with `render_markdown` (row numbers shift, hence the long diff). The values are fractions of an image: the thresholds themselves stay required profile values (`correction.global_structure.*`, no source default). Reclassify them if you disagree. Rerun after the fix: the five ratchet and scan suites, 164 passed.

### Checks (each run once on the final bytes, except as noted)

- Focused set: 516 test files (every file reading `configs/`, every importer of the changed modules `global_structure_metrics`, `structural_verification`, `candidate_coordinator`, `correction_pipeline`, `correction_composition`, `config`, `result_gate`, the route modules B1 touched, the named suites, `test_planner_v7_interactions`, the `le`-cap and bound-scope ratchets, B1's `test_global_structure_*`, the D1+D2 `test_clarification_*`/`test_failure_exit_audit`) at `-n 2` through `test_slot.py`, private basetemp: **36617 passed, 115 skipped, 3 failed** in 1 h 15 min. The 3 failures are the ratchet defect above, fixed afterwards and rerun (164 passed); the rest of the set was not repeated. After the run only comments in two pin suites were re-wrapped (line length), and the two JSON inventories and two generated tables changed.
- flake8 `src tests`: clean (after the comment re-wrap). Ruff check `src tests scripts`: "All checks passed!". `ruff format --check`: "1506 files already formatted". mypy `--platform win32` and `--platform linux`: "Success: no issues found in 441 source files" each (run before the comment re-wrap; no source file changed after).
- Mutants on the scratch copy `.tmp/merge-1029d/mut` (7, all killed; baseline of the selection passed except two scratch-only artefacts: tests that list profiles with `git ls-files` find none in a copy without `.git`): M1 drop the `clarification` field from `config.py` (golden and VLM-neutral fail), M2 drop `global_structure` (same), M3 keep parent B's pin for one profile (golden fails), M4 flip one linux-h200 call-limit pin, M5 remove the `global_structure` delete from the POST_R1 walk (VLM-neutral fails), M6 exempt `structure_verified` from the G22 question downgrade (new interaction test fails), M7 flip one object-fit pin.

### Configuration audit

No operational value added or changed: both blocks and their override and refusal tests come from the parents and pass together (`test_clarification_config.py`, `test_global_structure_config.py` in the focused set). Retained literals in the changed path: the two unit-fraction types are `protocol-bound` (unit-interval domain, newly classified), reason tokens as in the parents' rows, new test literals `test-only`.

### not_run

Full suite (CI canonical); live effect of `structure_verified` on real edits and the calibration of the eleven numbers (B1's open item, round 504); Windows plus Ubuntu dispatch; a second full pass of the focused set after the ratchet fix (only the affected suites were rerun).

### Handoff (MERGE-1029d)

- **Current status:** conflicts resolved in the working tree; nothing staged or committed by me; `git status` still shows seven unmerged files until the PM stages them (plus the new test file, two inventories and two regenerated tables).
- **What was already done:** everything above.
- **What the next agent must do:** the PM stages and commits; review the ratchet classification of `UnitFraction` / `OpenUnitFraction`; calibrate the B1 numbers before any profile selects `structure_verified`.
- **What must not be repeated:** the pin proof (`repin.py`), the focused run.
