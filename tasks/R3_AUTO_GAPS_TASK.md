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

## Handoff

- **Current status:** A1 done; Step 0 answers recorded above. B1, C1, C2, D1, D2 not started.
- **What was already done:** the sweep test `tests/unit/test_automatic_gate_sweep.py` (new, untracked until the PM commits), the legacy-branch finding (no production path creates a None-mode job; no code change), two mutants killed, the R-074 register correction text above. No runtime file changed. Scratch under `.tmp/t-auto-gaps-a1/` removed.
- **What the next agent must do:** the PM updates the register rows once at acceptance (R-074 `done`, plus R-028/R-260/R-262 corrections from section 2). After the T-CFG, T-PLACE and E1 merges and a pre-mortem, B1, then C1, C2, D1, D2 in the Q5 order. After T-PLACE merges, rerun `test_automatic_gate_sweep.py`; a new site there must be guarded or added to `_EXCEPTIONS` with a reason.
- **What must not be repeated:** the sweep and legacy-branch trace; the E1 work (`input_image`, `user_references`); the T-CFG flip of `allow_partial_result`; per-language keyword rules for marks.
