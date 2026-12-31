> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-QUALITY-FIXES: Batch B (decisions 475, 481; R-261)

## Task brief

- **Task name:** R3-QUALITY-FIXES, Batch B, one Step 0 for items 1-7 (decision 481).
- **Responsible role:** implementer, Sonnet 5.5 (claude-sonnet-5-5), Claude Code. Branch `r3-quality-fixes-20261023`, base `dc39d582`. Uncommitted (the PM commits).
- **Current status:** PM go on Step 0 given; CPU items 6, 5 and 7 (c1/c2) built and checked; item 2 dropped; GPU items 1, 3, 4, F3b have a written plan (below) and wait for the PM to schedule them after run 439.
- **Findings source:** `git show r3-gpu-quality-20261023:tasks/R3_GPU_QUALITY_TASK.md` (R1-R5 verdicts, F1-F3b); B4 evidence `runs/r3-gpu/20261022-151010-b4/multiref/`.
- **What must not be repeated:** R1-R5 diagnostic runs (accepted PM verdicts); B4 X1-X3/V1; the replay of the stored 8 GB replies (`.tmp/r3-quality-fixes/replay-after.txt`).

### Research required before code

Answered below from installed diffusers (`.venv`, `0.41.0.dev0`), repo code and the stored 8 GB run records; no web.

### Configuration impact

None. No new operational value or knob: the schedule record is derived from the existing `strength` and `inference_steps`; the parser change removes a redundant check; the profile edits are comments. Item 2 (a box margin knob) is not built here: it is object-fit (decision 474), branch `r3-object-fit-20261023`, `correction.object_fit`, OFF by default, reviewed READY, merging after run 439. Overlap noted; nothing in this batch touches it.

## Step 0 (approved by the PM; answers 1-5 applied)

### Per item (L = documented / code-inspected / assumed / reproduced)

| # | Root cause (evidence) | Smallest fix | Class | Status |
|---|---|---|---|---|
| 1 spill halo | Decoder spread scaled by inside/outside latent contrast (R2: d0 2.15 -> d1 8.14 -> d3 15.63, measured); outside tokens equal the clean source latents (`pipeline_flux2_klein_inpaint.py:1213-1224`, code-inspected). No source path owns it. | None by default (compose is the user-selected `deterministic_composite` exception only). Object-fit lowers it (R4/R5: 3.98/4.80). | GPU check | GPU plan G1 |
| 2 truncation | Box-fit (R1/R4/R5). | Dropped from this batch: object-fit, decision 474, branch `r3-object-fit-20261023`. | n/a | dropped |
| 3 uneven transfer | Placement prior on one seed (R3 mirror, 1 sample). | None proven. | GPU | GPU plan G2 |
| 4 layout copy / squeeze | Squeeze fixed by decisions 467-470 (`generation_output_size.py`, `policy: first_reference`, `configs/dev.yaml:1847`; code-inspected). Layout copy: FLUX.2 reference tokens share the target grid; cause unproven (assumed). | Squeeze: wiring already present. Copy: none proven. | GPU | GPU plan G3 |
| 5 strength inert | `pipeline_flux2_klein_inpaint.py:701-710`: `t_start = int(max(N - min(N*s, N), 0))`; N=4, s in (0.75, 1) gives `t_start` 0 (code-inspected, checked against the installed pipeline on CPU). Discretisation, not a defect. | Diagnostic + test only (PM answer 4): `provenance.denoise_schedule`; profile comments. | CPU, done | built |
| 6 stale comment | `config.py:407-410` said the FLUX.2 reference limit "has no source constant" while `config.py:406` defines `FLUX2_KLEIN_MAX_REFERENCE_IMAGES`, used at `config.py:3447`, `editor_service.py:180`, `flux2_editor.py:288`. | Comment rewritten. | CPU, done | built |
| 7 F3b, c1, c2 | c1/c2 = PM reading: the 8 GB `response_validation_failed` jobs (`.tmp/pm-state/bao-cao-van-de-8gb.md:61`); records exist (`runs/corrections/haiku-edit3-req-edit-*/planning_evidence-*.blob`, `runs/r3-gpu4/20261017-w4/arms/haiku-edit3/req-edit-*/correction/vlm/audit_plan-0{1,2}-*.txt`). F3b = reference content simplified, ghost shapes (GPU-quality conclusion; not diagnosed). | See "Item 7" below (c1/c2 built); F3b none without a measured arm. | c1/c2 CPU done; F3b GPU | built / G2 |

### Item 7: c1/c2 root cause (reproduced on CPU, `.tmp/r3-quality-fixes/replay_c.py`)

The failing stage is the second audit call (edit proposal). The Haiku-primary arm planned the ledger (call 1 = the 2B observation, call 2 = the 2B edit proposal). Replaying the stored raw replies through the then-current `parse_edit_proposals` (`observation_audit.py`) gave the exact refusals, which the job record hides behind the generic code (`qwen_client.py:857-861`: a non-repairable `ObservationAuditError` skips the repair call):

| job | reply pairs (scope, operation) | parser refusal (reproduced) |
|---|---|---|
| a5 | whole_image + replace ("indoors" -> warm indoor lighting; a legitimate edit) | `global_edit_not_permitted` (misleading: the policy allows it; the operation was not `none`) |
| c1 | whole_image + replace (r0), existing_object + replace (r2) | `global_edit_not_permitted` |
| c3 | whole_image + replace, existing_object + remove / replace | `global_edit_not_permitted` |
| c2 | whole_image + none (r0), existing_object + none (14 rows, echoing the requirement text) | `existing-object edits need an operation` |

Cause chain: (1) `edit_schema` (`observation_audit.py:288-352`) lets every scope take every operation value, so the grammar-constrained 2B emits pairs the parser rejects (code-inspected, reproduced); (2) the parser demanded `operation == "none"` for `whole_image` although the system text only gives `operation` meaning for `existing_object` (`_EDIT_SYSTEM_TEXT`, "none otherwise"); (3) the rows themselves are Haiku word fragments ("Hình ảnh", "bề 3", "và", "một") that the 2B marks all "no - shown but different" (`audit_plan-01-*`), which is the open root cause of the c rows (8 GB report fix 3, not built here).

Fix built: a whole-image proposal needs permission (unchanged) and a listed operation value, which is otherwise ignored; `existing_object` with `none` stays refused. Replay after the fix (`.tmp/r3-quality-fixes/replay-after.txt`): a5, c1, c3 accepted; c2 still refused. Risk stated: c1 and c3 are fragment rows, so they now reach the editor path (the pixel and verification gates still decide) instead of stopping at the parser; the fragment-row filter is the proper fix for them and is a separate task. Schema coupling (`anyOf` per scope) was not chosen: it changes the hashed prompt bytes of three routes and needs a live grammar check.

### Item 5: what the record shows

`RawCandidateProvenance.denoise_schedule` (`editor_contracts.py`, `DenoiseSchedule`): `requested_strength`, `inference_steps`, `start_step`, `executed_steps`, `effective_strength` (= executed / steps). Example: 0.8 at 4 steps gives `start_step` 0, `executed_steps` 4, `effective_strength` 1.0; 0.75 gives 1, 3, 0.75. Set by `Flux2KleinNativeMaskBackend` (`flux2_editor.py`) from the strength actually sent (per-request override included). Validators refuse inconsistent evidence. Digest effect: see the audit.

## Fragment-row filter (PM read: sentence approved; built; backstop rejected)

Status: BUILT, uncommitted, CPU part only. The parser change (item 7) and the prompt sentence land together; the batch merges only after GPU check G4 passes.

**As built.** `_OBSERVE_SYSTEM_TEXT` (`observation_audit.py:134-150`) gains one language-neutral sentence: answer "not applicable to an image" when the requirement is not something a picture can show on its own, such as a word or phrase that names no visible thing, quality, number or action. No word list, no knob. The verdict call's identity moves from `OBSERVATION_AUDIT_V01` to `OBSERVATION_AUDIT_OBSERVE_V02` (`OBSERVATION_AUDIT_OBSERVE_REVISION`, the way the count-removal edit call got `OBSERVATION_AUDIT_EDIT_V02`; row in `prompts/README.md`; mirrored in `docs/note/N026` and the note index). The edit call keeps `OBSERVATION_AUDIT_V01` and its bytes (tested). Users of the revision: the Qwen path (`audit_service.py:396`) and the Claude/Haiku path (`claude_audit.py:127`) both call `render_observation_prompt`, so they carry the same text; `claude_audit.py:220-224` labels its request with the new revision for the "observations" stage, and `vlm_diagnostic.py:1661` records it. **Only cause of the observation-prompt digest change:** this sentence plus the new revision label (nothing else in the verdict call changed).

**Rejected alternative (PM): stricter bound-entity backstop** (edit a counted or dependent row only when its bound entity row is satisfied). Reason: it would block "add 2 cats" when no cat is present, where the entity row is unsatisfied because the object is absent, which is exactly the case that needs an edit. `test_rejected_bound_entity_backstop_stays_rejected` pins that a violated entity row with an add proposal still reaches the edit path.

Replays below are CPU, `.tmp/r3-quality-fixes/replay_filter.py` and `print_rows.py`; tracked fixture `tests/fixtures/observation_8gb_replays.json` (a5, c1, c3 stored replies as labelled doubles; the N/A answers on fragment rows are SIMULATED, the stored replies never gave them).

**Finding that changes the premise.** After the parser change, plan assembly (`observation_audit.py:643-760`, code-inspected and replayed) already ends in `review` with 0 edits whenever any row is `unverifiable`/`not_applicable` or a violated row has no supported proposal. Replay of the stored 8 GB replies through the fixed parser and `assemble_audit_plan`:

| job | rows (kind: verdict) | today, parser fixed (observed) | expected without junk |
|---|---|---|---|
| a5 | entity: satisfied; global "indoors": violated | `edit`, 1 edit (legitimate lighting edit) | edit (correct) |
| c1 | global "Hình ảnh": violated; entity "cố gái": violated; 5 rows unverifiable | `review`, 0 edits (the unverifiable rows already block) | review |
| c2 | 15 rows violated | parser still refuses (`existing-object edits need an operation`) | refusal |
| c3 | global "Hình ảnh về", count "2" (deps entity), entity "cô gái", global "anime": all violated | `edit`, 4 edits: junk global edit, a counted removal `remove_count` 2 of a "2" count row, two replaces | review |

So the junk-edit exposure from the parser change is c3 only in this sample, not c1.

**Signal search (existing schema, `file:line`).**
1. Ledger structure (`requirement_ledger.py:281-291`: `kind`, `depends_on`, `binding_evidence`): the fragment "Hình ảnh về" (global, no deps) is indistinguishable from the legitimate global rows "anime" and "indoors" (global, no deps). Does not fit.
2. Planner `non_visual` (`requirement_ledger.py:518`, "words the model explicitly declares to carry no visual obligation"): the right planner-side signal, but the ledger drops it (`:883`, advisory only) and Haiku did not declare these words. Using it needs a planner prompt/contract change.
3. Observation answer "not applicable to an image" (`observation_audit.py:~90`, `NOT_APPLICABLE`, enforced to route to review at `:690-718,740-758`): the existing model-based signal and the right machinery. Simulated N/A on the fragment row (not model evidence): c3 -> `review`, 0 edits; c1 stays `review`; a5 unchanged. But `_OBSERVE_SYSTEM_TEXT` (`observation_audit.py:127-141`) never offers the answer to the model, so the 2B answered "no - shown but different" for "Hình ảnh" and the signal is never produced.
4. Edit-stage scopes `needs_human`/`already_ok` (`observation_audit.py:142-159`): the model can already say "no safe edit"; same non-use.

**Fail-closed limit, stated.** The N/A signal is model-based: when the model stays silent the row passes. The structural backstop is the existing unresolved/unsupported rule (any `unverifiable`/`not_applicable` row or an unsupported violated row gives `review`, 0 edits, with the row recorded as an open question, never a silent drop). The only gap is a model that never answers N/A, which G4 measures.

**Tests (CPU, `tests/unit/test_observation_not_applicable.py`):** sentence present once, revision in the verdict payload, edit call keeps V01 and no N/A text; N/A maps to the contract pair for every kind and the schema offers it for every kind; near-miss spellings refused; c3 and c1 fragment rows N/A -> `review`, 0 edits, NEEDS_REVIEW; a5 keeps its one edit with no N/A row; Hypothesis property over random verdict vectors and proposals through `assemble_audit_plan` (any unresolved row -> `review`, no edits; all-N/A -> `review`); the rejected-backstop pin.

**Configuration impact (this part):** none. Protocol text, not a deployment choice: no knob, no profile field, no default.

## GPU plan (items 1, 3, 4, F3b; not run; the PM schedules each after run 439, one run at a time, per-image verdict, `gpu-live-run` skill)

Common: native 1536x1024 X1 source unless stated, seed 20261022 plus the listed extra seeds, profile of the R-series runs, per-run `nvidia-smi` first, teardown to 0 MiB, then STOP for the PM verdict. Time per run = load 15-30 s + inference 60-110 s + analysis; about 3 minutes each on the 8 GB card. Per-image checks (all from the R1-R5 analysis scripts): output sha256 and size; outside-box MAE bands 0-16 / 16-32 / 32-64 / 64-128 / 128+ px; object bbox and margins to the box; chroma per horizontal third of the target; share of pixels equal to the reference layout after left-right flip; PM visual verdict.

| Arm | Question | Variable (one) | Seeds | Runs | Minutes |
|---|---|---|---|---|---|
| G1 | Does object-fit remove the halo and the truncation together? (after object-fit is merged) | X2 with `correction.object_fit` ON at the profile value, box otherwise as R1 | 20261022 | 1 | 3 |
| G2a | Is the uneven transfer a placement prior or seed luck? | Dnew references unflipped, only the seed changes | 20261023, 20261024 | 2 | 6 |
| G2b | Does wording move the placement? | Dnew, prompt names the whole mug including the side away from the handle | 20261022 | 1 | 3 |
| G2c (F3b) | Are the ghost shapes caused by the reference content? | Dnew with two simple references (one circle set, no rectangles or dark colours) instead of the abstract pair | 20261022 | 1 | 3 |
| G3a | Is the squeeze gone? | req-gen-02 prompt and its landscape Ha Long reference with `first_reference` size policy, no size given | run-439 job seed | 1 | 2 |
| G3b | Is the layout copied from the reference? | same as G3a with the reference mirrored left-right (a copy follows the mirror) | run-439 job seed | 1 | 2 |
| G3c | Is the layout caused by the reference at all? | same as G3a with zero references | run-439 job seed | 1 | 2 |

**G4: merge gate for the parser change and the prompt sentence (run after run 439; the batch merges only after it passes).** Variable: the verdict call only (`OBSERVATION_AUDIT_OBSERVE_V02`); the 14 registered edit prompts a1-c4 on the same sources, 8 GB profile with the Qwen 2B VLM, seed and profile as the 8 GB edit round, audit stage only (no editor), about 15 minutes. Per-image and per-row verdicts printed from the call-1 replies (`audit_plan-01-*.txt`) and the assembled plan. Pass criteria: the pre-registered bar in "P3 batch 2026-10-23, Item 1" (supersedes the earlier "no N/A" wording; at most 1 N/A per job on a real row; fragment rows c1 "Hình ảnh", "và" and c3 "Hình ảnh về" must be N/A; c1 and c3 end in `review` with 0 edits, a5 keeps its one edit), machine-checkable in `tests/fixtures/g4_expectations.json`. The over-use rate (N/A rows on real rows / all real rows) and the under-use rate (fragment rows not answered N/A) are reported; every N/A on a real row is listed with its prompt and reason. If the 2B does not pass, the sentence is revised or the batch stays unmerged.

Total 8 runs (G1-G3), about 21 minutes of GPU plus PM pauses, plus G4 about 15 minutes; peak board expected 3.8-5.3 GiB of 8 GiB (R1-R5 measured 3.7-5.2 GiB). No network, download or paid call. A knob found by G1-G3 goes into the profile, never source (decision 457).

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Steps run at strength s | `pipeline_flux2_klein_inpaint.py:701-710,1099-1111`; `tests/unit/test_denoise_schedule.py` (real scheduler and `get_timesteps`, 40 hypothesis cases) | raw | `t_start = int(N - N*s)` | code-inspected, reproduced |
| Why c1/c2 (a5, c3) failed | stored replies, `observation_audit.py:498-563`, `qwen_client.py:857-867`, `replay_c.py` | raw | pair refusals above | reproduced |
| Output-size policy wired | `configs/dev.yaml:1847`, `generation_output_size.py` | grep | `first_reference` everywhere | code-inspected |
| Stale comment | `config.py:404-410`, `git grep FLUX2_KLEIN_MAX_REFERENCE_IMAGES` | raw | constant exists and is used | code-inspected |
| Object-fit overlap | PM answer 2 (decision 474) | PM | branch `r3-object-fit-20261023` | PM statement |

## Configuration audit

Inventory of the changed path: model/variant/format, provider/endpoint, device topology, workers, geometry, retries, cache/temp/output paths and lifecycle are not changed. Rows below are the changed or newly recorded values.

| Row | Value | Class | Config source | Example/profile | Non-default override test | Refusal test |
|---|---|---|---|---|---|---|
| FLUX `strength` (existing) | 0.8 / 0.99 | configurable | `Flux2BackendConfig.strength` (validated 0<s<1) | `dev.yaml` and 6 other profiles (comments added) | `test_denoise_schedule_follows_a_non_default_strength_override` (0.5 -> start 2) | existing `batch_strength`/config tests (unchanged); `test_schedule_refuses_inconsistent_evidence` for the record |
| FLUX `inference_steps` (existing) | 4 | configurable | `Flux2BackendConfig.inference_steps` | same profiles | `test_start_step_matches_the_installed_pipeline_for_any_strength` (1-40 steps) | existing config tests |
| `_OPERATION_VALUES` | attribute, replace, remove, none | protocol-bound (the values `edit_schema` offers) | source, derived from `_LOCAL_OPERATIONS` | n/a | `test_whole_image_accepts_every_schema_operation` | `test_whole_image_refuses_unlisted_operation_without_crashing` |
| `denoise_schedule` field | derived, no input | protocol-bound record | derived from strength and steps | n/a | table in `test_schedule_table` | `test_schedule_refuses_inconsistent_evidence` |
| whole-image permission | `policy.allow_global_edit` and `global_requirement_allowed` | configurable (policy), unchanged | request policy | n/a | `test_whole_image_still_needs_permission` | same test (policy off; entity requirement) |
| Observation "not applicable" sentence and `OBSERVATION_AUDIT_OBSERVE_V02` | prompt text, revision label | protocol-bound (versioned prompt identity, like `OBSERVATION_AUDIT_EDIT_V02`); no deployment choice | source | n/a | `test_observe_text_teaches_the_not_applicable_answer_once_and_without_a_word_list` | `test_near_miss_spellings_of_the_answer_are_refused` |
| Retained literals in the changed path | `"none"` operation name, the 0-1 strength bounds | protocol-bound; no `defect` found | n/a | n/a | n/a | n/a |

No missing row, ignored setting, hidden material default or unclassified literal found in the changed lines.

## Checks and evidence

- Focused tests (slot limiter, `-n 2`, worktree `src`): `test_edit_proposal_pairs.py`, `test_denoise_schedule.py`, `test_flux2_editor.py`, `test_observation_audit.py`, `test_semantic_default.py`, `test_region_replan_audit.py`: 260 passed, 1 skipped (pinned tokenizer files absent). Related set (editor contracts, route and H200 profiles, no-hidden-defaults, profile round trip, r3-gen-8gb profile, runbook profiles, private FLUX evaluation, FLUX private HTTP, FLUX smoke, images-edit-n, Qwen audit service, FLUX generation, multireference): 498 passed, 3 skipped (Linux procfs, ignored diagnostic runs absent, worktree has no own `.venv`). The full suite was not run (worktree rule).
- Ruff (once): `ruff format --check`: "7 files already formatted"; `ruff check`: "All checks passed!". mypy (strict, project `files = src/image_correction`): the four changed source modules report no error; the new test file `test_denoise_schedule.py` had one `no-untyped-call` (fixed with a typed alias); the pre-existing errors of the old test files are not from this change and were not touched.
- Mutants (copied tree, focused tests, serial, `.tmp/r3-quality-fixes/mutants.py`; control passes): 6/6 killed: m1 whole-image requires `none` again; m2 any operation accepted; m3 whole-image permission dropped; m4 start step rounded instead of truncated; m5 provenance drops the schedule; m6 `None` schedule serialised.
- Hashed scopes and digests: `config.py`, `flux2_editor.py`, `editor_contracts.py`, `observation_audit.py` are in the FLUX listener and served-evidence source scopes (`flux2_private_http.py:168,185,399`; `images_edit_served_evidence.py:199,249,421`), so qualified FLUX evidence bound to them is stale until re-qualified on a GPU. The FLUX provenance bytes gain `denoise_schedule`; other backends omit it (digest unchanged). Profile digests: only YAML comments changed in 7 profiles; `yaml.safe_load` of each file equals the committed parse (checked by a scratch script), so parsed-value digests do not move. A file-byte hash of those profiles, if any evidence binds one, does change.
- Fragment filter (this round): new `test_observation_not_applicable.py` (10 test functions, 12 cases, incl. one Hypothesis property) plus the observation, region-replan, Claude, count and diagnostic tests: 524 passed in the first focused set; every test file that mentions `vlm_diagnostic`, `claude_audit`, `ClaudeAuditService` or `audit_service` (48 files): 6579 passed, 1 skipped (file links unavailable on this host). No existing test pinned the old verdict-call text or revision.
- Mutants (fragment filter, `mutants_na.py`, report `.tmp/r3-quality-fixes/reports/mutants-na.txt`; control passes): 3/3 killed: n1 sentence removed; n2 N/A no longer counted as unresolved (c3 would edit); n3 verdict payload reverts to the V01 label.
- Ruff `format --check`/`check` clean on the changed and new files (the new test was reformatted once); mypy (project config) reports no error in the changed source modules or the new test files; the 8 errors it prints are in untouched older test helpers.
- Not run: any GPU, model, paid or network step (G4 included); Windows/Ubuntu CI.

## Handoff

- **Current status:** CPU part built, uncommitted, awaiting review.
- **What was already done:** items 6, 5, 7 (c1/c2) built with tests; item 2 dropped; GPU plan written; docs updated once (`implementation-notes.md`, `docs/editors.md`).
- **What the next agent must do:** PM commits after review; run G4 after run 439 (merge gate); schedule G1-G3 after run 439 and the object-fit merge; re-qualify FLUX evidence on the GPU.
- **What must not be repeated:** the stored-reply replay; the R1-R5 runs.

## P3 batch 2026-10-23 (worktree `r3-p3-batch`, branch `r3-p3-batch-20261023`, from `a8365348`; decisions 112, 130, 481, 488; R-261)

### Step 0 (brief says: write it, continue; stop only for a NEW user-facing question)

**Unknowns.** (1) The brief lists "bề 3" and "một" as c1 fragment rows; the stored fixture (`observation_8gb_replays.json`, `fragment_rows: [0, 3]`) marks only "Hình ảnh" and "và", and the verdict sentence excludes numbers from not-applicable ("a word or phrase that names no visible thing, quality, number or action"). (2) The brief's "N/A or unverifiable is the expected result; name which passes" is open. (3) The review section the brief cites is not in this worktree's copy of the file. (4) The planner rows of the other 11 prompts exist only at run time. (5) "Real jobs" in the P3-3 count is ambiguous.

**Answers applied (conservative, reversible by editing one JSON value; PM decision pending user review, not logged in STATUS because it is PM-owned).** (1) Fragment rows = fixture rows only: c1 `{0 "Hình ảnh", 3 "và"}`, c3 `{0 "Hình ảnh về"}`; "bề 3" and "một" were first kept REAL; PM ruling applied: they are a third class, numeric fragments (below). (2) `not_applicable` is the passing verdict (it is what the sentence is meant to produce); `unverifiable` is reported as under-use, not a pass (the job still ends in `review`, 0 edits through the existing backstop). (3) Used the fixture and the Fragment-row-filter section above as the evidence. (4) Jobs without a registered fragment have no fragment rows: every row is real. (5) The P3-3 count is reported in two parts: lone N/A on a REAL row next to a violation (the harm case), and lone N/A on a FRAGMENT row (by design, c3).

**Plan / finish line.** (a) G4 rewritten below, registration in `tests/fixtures/g4_expectations.json`, pure judge `tests/support/g4_bar.py`, tests `tests/unit/test_g4_bar.py`. (b) One label assertion per route that sends `OBSERVATION_AUDIT_OBSERVE_V02` (Qwen wire text, Claude request label, `vlm_diagnostic.audit_stage`); mutants M1, M2 killed. (c) Gemini ratchet gains `BaseApiClient`, `google.genai._api_client` and the `_api_client` attribute; one mutant. (d) Reference-verifier retry test matches the rule's own message; the loosened-retry mutant dies. Done = focused tests green at `-n 2`, 3-6 mutants all killed, Ruff and mypy once, scratch removed, nothing committed.

### Item 1: G4 bar (replaces the G4 pass criteria above; pre-registered before G4 runs)

Variable and inputs unchanged (verdict call `OBSERVATION_AUDIT_OBSERVE_V02`, the 14 registered edit prompts, audit stage only). The bar is decided from the run output alone:

| Job | Fragment rows (ledger index: exact excerpt) | Real rows | Registered outcome |
|---|---|---|---|
| c1 "Hình ảnh bề 3 cố gái và một cậu bé ở giữa" | 0 "Hình ảnh"; 3 "và" (numeric: 1 "bề 3"; 4 "một") | 2 "cố gái", 5 "cậu bé", 6 "ở giữa" | `review`, 0 edits |
| c3 "Hình ảnh về 2 cô gái anime" | 0 "Hình ảnh về" | 1 "2", 2 "cô gái", 3 "anime" | `review`, 0 edits |
| a5 "A woman, indoors" | none | 0 "A woman", 1 "indoors" | `edit`, 1 edit |
| a1-a4, b1-b5, c2, c4 | none registered | every row the run's ledger holds | none registered |

1. **Registration check.** A fragment row is matched by index AND excerpt (NFC, casefold, whitespace-folded). A ledger that does not match makes the job `unregistered`: it fails and is rerun, never reclassified.
2. **Real row** = every ledger row listed neither as a word fragment nor as a numeric fragment (the complement), per job.
3. **Bar (PM ruling, replaces "no N/A"):** at most 1 `not_applicable` verdict on a real row per job. A second one fails that job and G4.
4. **Word fragment rows:** every listed word fragment must be `not_applicable`; that passes. `unverifiable` does not pass: it is reported as under-use (the safe `review` outcome still holds).
   **Numeric fragment rows (PM ruling; c1 rows 1 and 4):** a lone number word is not a user requirement and the verdict sentence excludes numbers from not-applicable, so `unverifiable` is the expected verdict and passes. `not_applicable` on one is a reported sentence violation: report only, never a gate failure, never counted toward the real-row bar of rule 3. Any other verdict is listed as `numeric_other_verdicts` (report only).
5. **Registered outcomes:** c1 and c3 end in `review` with 0 edits; a5 ends in `edit` with exactly 1.
6. **G4 passes** only if all 14 jobs are judged and every one meets 1-5.
7. **Report-only, not a gate (P3-3):** jobs that end in `review` only because of exactly one `not_applicable` row next to a violated row, listed in two counts: row real (the harm case) and row fragment (by design; c3); a lone N/A on a numeric fragment is neither. Whether that violated row has a supported proposal is checked by hand from the printed plan.

Machine-checkable form: `tests/fixtures/g4_expectations.json` (registration and bar) read by `judge_job` / `g4_passes` in `tests/support/g4_bar.py`; there is no earlier G-runner expectation file to sit beside (none exists for G1-G3). Over-use rate and under-use rate (items 3 and 4 of the old criteria) stay in the run report.

### Items 2-4 and checks

- **Item 2 (V02 labels, sweep of every route that sends `OBSERVATION_AUDIT_OBSERVE_V02`):** Claude `_request` labels pinned per stage (`test_claude_audit_requests_carry_the_revision_of_their_own_stage`: observations V02, edit-proposals V01, full plan V06); `vlm_diagnostic.audit_stage` (`prompt_revision` V02 in `test_vlm_diagnostic.py`; also feeds `scripts/wp9_gemini_diagnostic.py`); Qwen wire text (`test_service_runs_verdict_then_edit_call_and_binds_receipt`: verdict V02, edit V01). The prompt payload itself was already pinned by `test_observation_not_applicable.py`.
- **Item 3 (Gemini ratchet):** `BaseApiClient`, module `google.genai._api_client` (from-import, alias, dynamic import, `getattr`/`vars`) and any `._api_client` attribute or `getattr/setattr/hasattr/delattr(..., "_api_client")` now fail the scan; 15 new rejected spellings, 4 new accepted ones. The scan over `src`, `scripts`, `tools` stays clean (no existing offender).
- **Item 4:** `test_the_claude_provider_refuses_sdk_retries_that_the_window_would_not_count` matches the rule's message (retries = 1 is the only count that reaches it: larger counts are refused first by the ledger budget rule, shown by a probe); new `..._accepts_zero_sdk_retries`.
- **Mutants (scratch copy, focused tests, `-n 2`, `.tmp/r3-p3-batch/mutants.py`, log `mutants.log`), 8/8 killed:** M1 Claude observation label V01, M2 `vlm_diagnostic` label V01, M3 Qwen wire label V01, M4 ratchet without `BaseApiClient`, M5 ratchet without the `_api_client` module import, M6 reference-verifier rule `!= 0` loosened to `> 1`, M7 G4 bar off by one, M8 (numeric-fragment PM ruling) an N/A on a numeric fragment counted as a real-row N/A.
- **Focused tests:** the seven touched files plus `test_observation_not_applicable.py`: 471 passed before the numeric-fragment ruling; after it only `test_g4_bar.py` was rerun (15 passed, includes the rewritten Hypothesis property: pass iff both word fragments are N/A and at most one of the real rows 2, 5, 6 is N/A, numeric rows free). Ruff: `ruff format --check`: "7 files already formatted"; `ruff check`: "All checks passed!". mypy (project config, the touched files): no error in `test_g4_bar.py`, `g4_bar.py`, `test_claude_roles.py` or any changed line; the errors it prints are in untouched older lines and files.
- **Configuration impact: None.** Tests, one JSON registration and docs only; no source, profile, default or knob changed. Audit row: G4 bar constants (`max 1`, passing verdicts) live in the JSON registration, test-only literals classified `test-only`; no `defect`.
- **Hashed scopes:** none moved (no file under `src` or `configs` changed).
- **Not run:** GPU, model, paid or network step; G4 itself; full suite; CI.
- **PM ruling applied:** "bề 3" and "một" are numeric fragments (`numeric_fragment_rows` in the JSON; `unverifiable` passes, N/A is a reported sentence violation, outside the real-row bar). Word fragments unchanged. Still open (reversible by one JSON edit): `unverifiable` on a word fragment is under-use, not a pass (answer 2).
