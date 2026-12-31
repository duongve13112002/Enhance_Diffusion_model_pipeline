> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 review 1 (first review, single pass)

- **Candidate:** branch `r3-a3-20261007`, commit `8cfd721` against brief commit `6eb159b` (`git diff 6eb159b 8cfd721`).
- **Implementer:** Opus 5.5, attempt 1. **Reviewer:** Opus 5.5 (fresh, Claude-only mode), reviewer 1 of 2.
- **Verdict:** **RETURN.** The return rests on two unmet acceptance criteria, AC7 (F1) and AC2 (F2). The attempt records both as named limits L1 and L2 under "PM decision pending user review", but the user-approved design (decision 157) promises both behaviours. I found no wrong authorization, data-loss, secret or binding defect. Every code defect I found is P3 and fails closed.
  - If the PM, with the user, accepts L1 and L2 as scope cuts, the verdict becomes **ACCEPT WITH RESIDUALS** (F3-F7 plus the notes).

## Findings

### F1 (P2, reasoned, and pinned by the author's own table test): AC7 is not met; a mismatch or absence without a covering text edit never becomes a reference edit

- **Bug class:** a scope cut of approved behaviour (no plan synthesis), recorded as limit L1 and decision D13.
- **Root cause:** `decide_keywords` gives a `reference_edit` only when the text plan already holds an edit of the right operation that names the ENTITY id. A matched keyword with a `mismatch` or `absent` verdict and no covering edit becomes `text_only` / `edit_unplanned` and caps the job.
  - Location: `src/image_correction/auto_references.py:321` (always) and `:332` (`on_vlm_mismatch`).
- **Sibling sweep:**
  - mismatch with a NO_OP plan: capped;
  - mismatch with only an ADD edit: capped;
  - absent with only an ATTRIBUTE edit: capped;
  - `always` with no edit and verdict mismatch or absent: capped;
  - mismatch or absent with a covering edit: a reference edit (the only path that edits).
- **Steps:** run `tests/unit/test_auto_references.py::test_on_vlm_mismatch_trigger_table`. The row `("mismatch", ADD, ("text_only", "edit_unplanned", ()))` and a plan with no edits (`plan_double(ENTITIES)`) both give `edit_unplanned`.
- **Observed:** in the design's main case 2, "present-wrong", the text audit accepts the object, so the gate returns NO_OP. The reference audit says `mismatch`, and the job ends NEEDS_REVIEW `auto_reference_edit_unplanned` with no edit.
- **Expected:** per AC7 and `tasks/R3_AUTO_RETRIEVAL_DESIGN.md:103-105`:
  - `mismatch` gives a reference edit ("replace or restyle toward the reference");
  - `absent` gives a reference add through the existing placement logic.
- **Why it matters:** the feature corrects nothing that the text-only path would not already edit. Its only new effect on a present-wrong case is a review cap. The WP8-style comparison in design section 6 (present-wrong and absent cases) cannot show a reference correction.
- **Minimal fix:** for a keyword with no covering edit, synthesize one reviewed edit: REPLACE or ATTRIBUTE on mismatch, ADD through the existing host-region placement on absent. Run it through the same plan validation and reconciliation as planner edits, so it is hash-bound in the review bundle. The alternative is that the user accepts L1 explicitly as a scope cut.
- **Fails closed:** yes, as NEEDS_REVIEW.

### F2 (P2, reasoned): AC2's stated facets are not implemented, so a wrong record that clears the threshold can pass the identity check

- **Bug class:** a scope cut of approved behaviour (no facet extraction), recorded as limit L2 and decision D5.
- **Root cause:** every request keyword carries `facets=()` (`src/image_correction/auto_reference_stage.py:263`). The client refuses any bundle that has stated facets (`src/image_correction/auto_reference_client.py:415`).
  - The identity judgement (D10) compares the candidate with the retrieved reference itself.
  - The `on_vlm_mismatch` audit also compares against that same reference.
  - So neither check can detect that the retrieved record contradicts a facet the prompt stated.
- **Sibling sweep:**
  - organisation, season, rank and colour facets in a prompt ("summer uniform" against a winter-uniform record, or a "traffic police" record for a different unit): none reaches the request;
  - only the score threshold and curator approval remain as defences.
- **Steps:** trace prompt `entity:summer police uniform`.
  1. `extract_reference_keywords` yields the query `summer police uniform` with `facets=()`.
  2. `AutoReferenceKnowledgeClient` posts the keyword with `"facets": []` (`auto_reference_client.py:149`).
  3. The A2 service treats unstated facets as unconstrained, so a winter-uniform record above `min_dense_cosine` is selected.
  4. The audit judges against that record: if the source shows a summer uniform it says `mismatch`, and with a covering edit that becomes a reference edit toward the winter record.
  5. The identity judgement then compares the candidate with the same winter record and says `match`, so the result is PASSED.
- **Observed:** the stated facet is never applied.
- **Expected:** AC2: "Stated facets go into the applicability context." The design (`R3_AUTO_RETRIEVAL_DESIGN.md:201`) names facets as the first mitigation against "a wrong but above-threshold match".
- **Why it matters:** a semantically wrong reference can drive an edit and pass automated checks. Without facets, no check in the chain compares against the prompt's stated constraint.
- **Minimal fix:** extract stated facets from the ledger's ATTRIBUTE spans (or planner output) into `NormalizedKeyword.facets`, and let the client accept and verify `stated_facets` equal to what it sent. The alternative is that the user accepts L2 explicitly.

### F3 (P3, reproduced): negations in other Latin-script languages yield keywords; I2 is a denylist, and D7's stated mitigation does not hold for structured ledgers

- **Bug class:** a closed negation lexicon used as an allowlist. Pre-existing in `reviewed_ledger` (the root cause shared with N054), and inherited by A3.
- **Root cause:** `extract_reference_keywords` treats an ENTITY as affirmative unless `reviewed_negative_scope` (`src/image_correction/reviewed_ledger.py:116`, `_NEGATION_MARKERS`; `:130`, `_UNSUPPORTED_DENIAL`) finds an English, Vietnamese or CJK cue. A structured TAGS ledger carries no NEGATIVE requirement for such a tag, so D7's "other languages rely on the ledger's NEGATIVE requirements" does not apply.
- **Steps:**
  - Probe `.tmp/a3-review1/test_probe_r1_text.py::test_probe_negated_entity_yields_keyword`.
  - It builds a TAGS ledger `entity:cat, <tag>` (`build_structured_requirement_ledger`) and calls `extract_reference_keywords(..., plan_double({}), planner_settings=dev, max_keywords=8)`.
- **Observed:** 8 of 8 tags yield a `request` keyword, with `failure=None`:
  - `ohne hut`, `kein hut` (German);
  - `sin sombrero` (Spanish);
  - `senza cappello` (Italian);
  - `tanpa topi` (Indonesian);
  - `pas de chapeau` (French);
  - `sem chapéu` (Portuguese);
  - `zonder hoed` (Dutch).
- **Control:** `entity:no hat`, `entity:without hat`, `entity:không mũ` and `entity:没有帽子` yield no keyword. `entity:hat` yields `hat`.
- **Expected:** AC2: "Negated ... requirements never produce a keyword."
- **Why it matters:**
  - A query for a negated object is sent to the knowledge service, and the audit runs on it.
  - On a correct job the keyword ends `edit_unplanned` or `audit_unsupported`, so a correct NO_OP becomes NEEDS_REVIEW.
  - It reaches the editor only if the planner already planned a non-REMOVE edit on that ENTITY, which is a planner error in its own right.
- **Minimal fix (class):** make I2 a real allowlist. Emit keywords only when the original prompt's language is in the supported set: a declared language, or a script and word check that refuses Latin words outside an English or Vietnamese lexicon, with `negation_scope_unproven`. The instance fix would add these words to `_UNSUPPORTED_DENIAL`.
- **Not run:** a planner (reviewed) ledger with a German NEGATIVE requirement. My hand-built `_build` proposals failed the coverage rule (`ledger_coverage_not_trusted`, including the English control), so planner-path behaviour is unproven.

### F4 (P3, reproduced): image-naming detection misses positional and other-language forms; the AC11 display-name allowlist is not what was built

- **Bug class:** denylist image-naming detection (the A1 F1 class).
- **Root cause:**
  - `text_names_image` (`src/image_correction/auto_reference_safety.py:273`) flags an image noun only next to a number, an index marker or a closed relative-word list.
  - `subject_is_safe` (`:291`) blocks only English image nouns and reference words.
  - AC11 asked that reference clauses be built only from compiler templates and curator-approved record display names. The subject is the plan ENTITY text instead (`reference_subject`), and no task-file decision records that deviation.
- **Steps:** probe `.tmp/a3-review1/test_probe_r1_text.py::test_probe_text_names_image` and `::test_probe_subject_rule`.
- **Observed (`text_names_image` returns False):**
  - "take the hat from the picture on the right";
  - "use the left image for the hat";
  - "copy the hat in the top photo";
  - "match the source image hat";
  - "the hat from the example";
  - "as in the sample photo";
  - "lấy mũ từ ảnh 2", "dùng hình 2", "图2中的帽子";
  - "image№2": NFKD gives "imageno2", a single token.
- **Observed (`subject_is_safe` returns True):** "ảnh hai", "hình", "图片", "Bild zwei", "imagen dos", "foto tre". L4's statement that other languages "rely on the letters-only subject rule" is therefore false: the rule blocks digits, not number words or non-English image nouns.
- **Expected:** I3 and AC11: any text that reaches the editor prompt and names an image refuses the reference edit.
- **Why it matters:** a planner `change_instruction` such as "use the left image" can reach an editor beside compiler-assigned indices, which risks binding to the wrong image. The identity judgement after a PASSED result bounds the damage, so this is P3.
- **Minimal fix (class):** in auto mode, refuse a reference edit when any plan text contains an image noun (English, plus Vietnamese ảnh/hình/hình ảnh and CJK 图/圖/画像) in any context. This is the conservative over-approximation L4 already accepts. Alternatively, build the subject from the curator record's display name, as AC11 states. Record the deviation either way.

### F5 (P3, reproduced by mutant M3): the D17 gate wiring has no test; a V06 curator bundle is not seen as an explicit reference

- **Bug class:** an untested gate seam for an invariant, plus an incomplete condition.
- **Location:** `src/image_correction/correction_gate.py:470-472`, `explicit_references=bool(request.explicit_reference_ids or invocation.audit.reference_images)`.
- **Steps:**
  1. Copy `src` to `.tmp/a3-review1/m3/src` and replace `explicit_references=bool(` with `explicit_references=False and bool(`.
  2. Run the 9 A3 test files, `tests/unit/test_correction_gate.py` and the origin guard with `-n 2`.
- **Observed:** 362 passed. The mutant survives; the unchanged control also passes 362. The only D17 test calls the stage directly (`test_auto_reference_stage.py:227`).
- **Sibling (reasoned):** a schema 0.6 request whose curator `reference_bundle` has no `explicit_reference_ids` is valid (`reference_pipeline.py:105-125` with a bundle). `_planning_request` pops `reference_bundle` (`correction_runtime.py:1579`), and the production audit invocation has no `reference_images`. D17 therefore does not fire, and auto retrieval runs beside a curator bundle.
  - At execution, `prepare_auto_reference_support` refuses only a repeated asset id, and the auto cap does not subtract reviewed references.
  - The gate path probably cannot reach this today, because `_validate_reference_requirement_scope` binds plan references to the destination. That is unproven.
- **Minimal fix:**
  - Pass `explicit_references=True` when the request is V06 with a `reference_bundle` (keep the original request on the invocation).
  - Add a gate-level test that an explicit-reference job makes no knowledge call.

### F6 (P3, reproduced by mutant M2): no test of the operation check on a forged automatic edit binding

- **Location:** `src/image_correction/correction_gate.py:681` (`or edit.operation not in ALWAYS_REFERENCE_OPERATIONS`).
- **Steps:** mutant M2 deletes that line, using the same test set as F5.
- **Observed:** 362 passed; the mutant survives. `test_forged_automatic_evidence_cannot_reach_the_composer` forges an unknown edit id, but never a keyword bound to an existing REMOVE edit.
- **Why it matters:** this is the single durable rebinding check (D19). The review-bundle hash also binds the evidence, so this is defence in depth, but a regression would go unnoticed.
- **Minimal fix:** add a forged row that binds a keyword to an existing REMOVE edit naming its ENTITY, and expect "edit binding".

### F7 (P3, reproduced): the AC1 tests are not anchored to base bytes

- **Observation:** `test_off_mode_keeps_the_configuration_dump_unchanged` and `test_off_mode_outcome_and_bundle_bytes_omit_the_field` compare head dumps with other head dumps. `model_dump_json() == model_dump_json(exclude={"auto_references"})` is tautological once the field is omitted. AC1 asks for a test "over the existing golden or fixture paths".
- **Reviewer evidence that the property holds:**
  - Probe `.tmp/a3-review1/digest_probe.py` ran `runtime_config_sha256(load_runtime_settings(profile, root))` with base `6eb159b` src and configs (via `git archive`), then with head.
  - All 8 loadable changed profiles have identical digests. Examples: dev `7014ea22…b8f3`, linux-h200 `334ecc1d…4039`.
  - The sglang example fails in both, a known pre-existing failure.
- **Minimal fix:** pin the base digests, or a recorded base review-bundle or summary fixture, in a tracked test.

## Non-blocking notes

- **D2 (execution-time allocation).**
  - It does not bypass review for content: every sendable byte, binding and edit id is fixed by the review-bundle-bound evidence and rechecked at reload (I5).
  - It bypasses the pre-authorization FLUX/Qwen budget (L5 returns UNSUPPORTED at edit time) and `validate_destination_now` for automatic references. A3 replaces the latter with its own expiry-horizon, binding-accepted and cloud-drop checks. Both fail closed.
  - The operator review module (`correction_review_operator.py`) has no automatic-reference rendering. The evidence is hash-bound in the bundle, but an operator sees it only in the raw bundle.
- **Audit deadline:** `auto_reference_stage.py:197` passes `remaining_seconds=lambda: 0.0 if cancelled() else 1.0`. Only the Qwen client timeouts bound the audit; no correction deadline applies.
- **The `always` trigger** attaches a reference to a covering edit. The AC text ("unless an equal or stricter text edit already covers it") reads the other way. D13 records the reading; the PM should confirm it with the user.
- **`max_extra_vlm_calls`** is spent per stage (audit, then identity), not per job.
- **The allocation property** uses `@settings(max_examples=60)`, which overrides `explore`, and generates no shared assets or mixed identities. My hunt (below) covered both and found nothing.
- **The ordering claim** "keep the first `cap` keywords": a top that is a shared, already-sent asset does not consume a cap slot. This is correct (sent once), but the tracked property does not state it.

## D1-D20 safety

- **Unsafe as stated:**
  - D7 (F3: its mitigation is false for TAGS ledgers);
  - D8 and L4 (F4: the letters-only claim is false);
  - D13 and L1 (F1: scope cut of approved behaviour);
  - D5 and L2 (F2: same);
  - D17 (F5: incomplete condition, untested wiring).
- **Safe with residuals:** D2 (see notes), D19 (F6 test gap).
- **Safe as reviewed:** D1, D3, D4, D6, D9-D12, D14-D16, D18, D20.

## Coverage table

| Dimension | Result | How checked |
|---|---|---|
| Research evidence table | Present (Q1-Q7). Code and library-source classes, with file:line and the httpx 0.28.1 version | read in the task file |
| Configuration audit | All rows present. 10 profiles declare `mode: "off"`. Off is omitted from dumps; auto values, client example and validators have tests | config-audit skill pass over the task table, `config.py` diff, profiles; digest probe (F7) |
| AC1 off inertness | Holds (config digests are byte-equal to base). The test is not base-anchored (F7). Off mode makes no registry read (execution test) | digest probe; code read of gate, runtime and execution |
| AC2 keywords and negation | F2 (facets), F3 (multilingual negation) | probes; code read |
| AC3 client (HTTPS, streaming limit, digests, retries, 410) | No defect | code read of `auto_reference_client.py`; author tests passed |
| AC4-6 resolutions and audit | No defect. An omitted or invalid response becomes unsupported; the split respects `max_extra_calls` | code read of `auto_reference_audit.py` |
| AC7 trigger | F1 | code read and author table test |
| AC8 allocation (determinism, cap, at least 1 per kept keyword, ties, k>1 same identity, cap 0, drops, no index for unsent) | No defect | 1500-example random hunt with shared assets and joint edits; author property under explore |
| AC9 cloud and expiry | No defect (whole-set drop) | code read |
| AC10 identity gating | No defect. Unsent, undecodable, unknown or missing judge caps the job. M1 killed | mutant M1 |
| AC11 prompt safety | F4 | probes |
| AC12 evidence and hash scopes | Bundle, blobs, evidence and overlay are bound. The summary key is added only when present | code read (runtime, authorizations, coordinator) |
| AC13 tests | Gaps F5, F6, F7 | 3 mutants |
| AC14 lifecycle | Stage runs in a thread with shield and cancel flag; stream contexts close; no partial blob on disk (bytes in memory, then job artifacts) | code read |
| Security and secrets | Key loaded lazily by project Python, no logging; `trust_env=False`; no redirects | code read; `.secrets/` not touched |
| Result gating (every gap caps the job) | Holds for retrieval, audit, allocation drop and identity; NO_OP plus caps becomes NEEDS_REVIEW | code read and M1 |
| Docs | Docs-once rule followed. L4 and D7 wording are inaccurate (F3, F4) | read |

## Tests and probes run (CPU, at most 2 workers, canonical `.venv` read-only, origin asserted in parent and child)

- **A3 test files plus my origin guard:** 333 passed (ci profile). `--hypothesis-profile=explore` on the keywords, safety and references files: 155 passed.
- **Control (unchanged copied src):** the 9 A3 files plus `test_correction_gate.py` plus the origin guard: 362 passed.
- **Mutants:**

  | Mutant | Change | Result | Outcome |
  |---|---|---|---|
  | M1 | `auto_references.py:647`, the unsent-keyword cap clause, removed | 1 failed | killed |
  | M2 | `correction_gate.py:681`, the operation check, removed | 362 passed | survived (F6) |
  | M3 | `correction_gate.py:470`, the D17 flag, forced False | 362 passed | survived (F5) |

- **Probes:**
  - multilingual negation (F3);
  - negation controls;
  - image naming and subject (F4);
  - allocation hunt with shared assets, 1500 examples, about 4.7% shared sends, 0 failures;
  - base/head config digests (F7);
  - planner-ledger negation: not conclusive (see F3).
- **Not run:**
  - the full suite (per the rules);
  - ruff and mypy (no concrete suspicion);
  - live VLM, knowledge, editor or GPU;
  - planner-path multilingual negation (fixture construction failed).
- **Cleanup:** `.tmp/a3-review1` was deleted after this report.
