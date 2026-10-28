# R3 config 499 task: permissive rights default, automatic placement, labelled partial result, resume-fence P3s

## Task brief

- **Task name:** T-CFG (decisions 498, 499; R-261, R-230)
- **Responsible role:** implementer (Sonnet 5.5); high-risk class: authorization / data boundary (decision 130)
- **Worktree / branch:** `.tmp/worktrees/r3-config-499`, `r3-config-499-20261028` from `83495e47`; the PM commits
- **Current status:** Step 0 written; STOPPED for plan approval (decision 336). No source, config or test file changed.
- **What was already done:** read-only inspection of the code, the profiles and `data/knowledge/knowledge.sqlite3`; scratch scripts `count_rights.py`, `peek.py`, `concepts.py` under `.tmp/r3-config-499/` (read-only DB census; removed at handoff). Recall built; no settled point re-asked.
- **Expected output:** Part A (rights default, curator cloud grant, retention, placement, partial result, existing-data plan) and Part B (3 P3s), tests, audit rows.
- **Constraints:** no GPU, network, provider call, install or `.secrets/` access; no rewrite of approved records.
- **What must not be repeated:** scout line 4 (`approved_scope` as the automatic switch) is wrong at HEAD and is not implemented as written (Q1).
- **Ignored evidence paths:** `data/knowledge/knowledge.sqlite3` (read-only, `mode=ro&immutable=1`), `.tmp/pm-state/scout-friction.md`. No `*.local.yaml` consulted.

## Step 0

### 1. Verified at HEAD (`83495e47`) and what differs from the brief

| # | Brief line | Finding at HEAD | Verdict |
|---|---|---|---|
| 1 | `rights_class_uses: {}` | `{}` in `dev`, `linux-h200`, `external-knowledge`, `external-sglang-qwen-image-2-1`, `external-vllm-omni-flux2-klein(-9b)`, `r1-c06`, `r1-gemini-planner`, `r1-private-flux`, `r1-white-mug`, `services/knowledge`. Three evaluation profiles (`evaluation/r3-gen-8gb`, `r3-gen-8gb-correction`, `r3-concept-cards`) already state a restrictive map for `rnd_noncommercial` (decisions 351, 356). | confirmed; see Q2 |
| 2 | `_REFUSED_LICENSE_GRANTS` hard-denies cloud | `knowledge_curator_import.py:122,173-178` (row-level refusal) and `:797-802` (`rights_permissions` always writes `send_to_cloud: DENIED`); `:1324` re-import writes `cloud_retention_allowed=None`; `:1020` and `knowledge_infor_import.py:428` use `rights_permissions`. | confirmed |
| 3 | retention gate | `require_cloud_retention_permission: true` (`config.py:5609`, all profiles). Three cloud gates must all pass: record `SEND_TO_CLOUD` granted, record `cloud_retention_allowed is True` (`may_send_to_cloud`, `knowledge_auto_bundles.py:1112`; `reference_bundles.py:443`; bundle validation `:1482-1487`), class `cloud_editor_reference` use. `evaluate_reference_binding` (`references.py:494-497`) ignores the profile flag: a `None` retention always gives `cloud_retention_unknown` (needs review). | confirmed; see Q3 |
| 4 | `placement_approval: approved_scope` makes the missing-object edit automatic | **Wrong at HEAD.** Decision 148 (user, all PM options; reaffirmed by 180(a)): `approved_scope` spends no placement call and routes every addition to review (`audit_service.py:853-870`; test `test_missing_object_placement.py::test_approved_scope_spends_no_placement_call_and_routes_to_review`; `docs/architecture.md:68`). `placement_authorizes_plan` (`placement_authority.py:377`) and `reviewed_placement.py:301` require `review_required`. The automatic path (decision 264: `review.mode: automatic` plus `review.automatic_add.enabled`, committed in `dev.yaml:2283`) plans a proposal only under `review_required`, self-attests it as automatic and ends `completed_unverified`. Also: the profile value is only a ceiling (`allow_approved_placement`, `correction_runtime.py:2104`); the request field defaults to `review_required` and the generation handoff (`generation_correction.py:216-223`) never sets it. | **conflicts with decision 148; Q1** |
| 5 | `allow_partial_result: true` | The mechanism exists (decision 321(3), `automatic_review.py:84-87,722-800`, `test_partial_result.py`). `PolicySettings` refuses `true` unless `correction.review.mode` is `automatic` (`config.py:10397`). Profiles without a `correction` block (VLM, SAM, embedding, knowledge, editor, qwen-image, flux2 service profiles, `evaluation/sprint4-cases`, `evaluation/wp8.example`) cannot carry `true`. Generation flow has its own ceiling `generation_pipeline.correction.permissions.partial_result` (`dev.yaml:1879`, decision 319(6), all `false`). The request field `allow_partial_result` defaults `false`: a deployment `true` only permits. | partly; see Q4 |
| 6 | existing data | See section 2. | done read-only |
| 7 | `add_artifact` on a terminal job | `generation_jobs.py:1094-1097` fences only `expected_resumes`; a terminal job is not refused. | confirmed |
| 8 | `_write_terminal` | `finalize(expected_version=None)` on an already terminal job returns `(job, False)` (`generation_jobs.py:704-707`); `_write_terminal` maps that to `"written"` (`generation_pipeline.py:5151`), `_finalize` returns True, `_resume_one` (`:2643-2651`) then lists the job as `FAILED` although a successor completed it. `_restore_wait` (`:1899`) ignores the result and always lists `NEEDS_REVIEW`. | confirmed |
| 9 | stale-write leftover file | `add_artifact` publishes the content-named file (`{kind}-{sha256}.bin`, `:1071,1085`) before the fenced row commit (`:1094`); a `job_superseded` refusal leaves it unindexed and `sweep_expired` (`:1252`) only visits indexed rows. The file name is shared by every ordinal of the same bytes. | confirmed |

### 2. Existing approved data (read-only census, `knowledge.sqlite3`, 624 head records)

| Group | Count | Rights `license_id` | `send_to_cloud` | `cloud_retention_allowed` | Usable under the new default |
|---|---|---|---|---|---|
| Active, approved assets (review reason: "decided via knowledge_curator_cli, PIN-checked terminal") | 70 | 24 ordinary licences (CC BY 2.0/3.0/4.0, CC BY-SA 2.0/3.0/4.0, CC0) and 46 `rights-class:rnd_noncommercial` | all 70 `denied` | all 70 `None` | See below |
| Draft, pending review | 15 | all ordinary licences | `denied` | `None` | not approved, not usable |
| Concepts (approved) | 27 | 16 concepts have only class assets, 11 only ordinary-licence assets, 0 mixed | n/a | n/a | n/a |

- Local uses (text index, editor input, local VLM): the 24 ordinary-licence assets are **already usable** (an unclassed policy is unaffected by the map). The 46 class assets are **skipped silently today** (map `{}`) and become usable the moment the profile declares `rnd_noncommercial` with those uses. Their name is fixed in the records, so the permissive class must be named `rnd_noncommercial` (Q2). No record changes for local use.
- Cloud uses (Gemini editor, cloud verifier): all 70 stay **blocked** by the records themselves (`send_to_cloud: denied`, retention `None`). The profile change cannot unblock them and approved records are never rewritten silently.
- **Plan for the cloud case (needs the PM; STOP, nothing executed):** the only existing route is the re-import path (`curator_reimport`, `knowledge_curator_import.py:1285-1326`), which rebuilds permissions from the profile, discards the agent review and returns the records to `pending_review`. The 70 approvals would then need a new PIN-checked terminal approval by the user. Alternative: a reviewed rights-policy revision per record through the curator CLI. I would not run either. Local use needs neither.
- **Snapshot and digest effects of changing a profile's `rights_class_uses` from `{}` to the permissive map** (to be computed and listed with exact old and new values after approval; none rebuilt, no GPU): `rights_class_uses_sha256` in the knowledge index snapshot manifest (`knowledge_index.py:324,341`) and the production descriptor (`knowledge_production.py:172,2465`; a snapshot built under the old map is refused at load with "another rights_class_uses map"); the bundle threshold-set digest (`knowledge_production.py:1506`) and so every frozen reference bundle built under it; the concept-catalogue file `data/knowledge/concept-catalogue/concept-catalogue-9710a96b633d9b69-*.sqlite` (built through `text_index_permitted`; its binding to be confirmed in code before the claim); concept cards bind the map too (`concept_cards.py:249`) but only the evaluation profile uses them, which stays unchanged. The `data/knowledge/index/` directory is empty in the main checkout (no snapshot exists), so nothing is stale there; the rebuild is the first `knowledge_index` build on the GPU host with the new profile (dense embeddings need the GPU: not run here).

### 3. Questions (ranked by impact; each with my proposed answer)

1. **`placement_approval: approved_scope` contradicts decision 148 and would make the missing-object edit less automatic, not more.** Under `approved_scope` every addition stops at review (`placement_not_permitted`); the automatic path only works under `review_required` plus `automatic_add`. Proposed answer: keep `placement_approval: review_required` in every profile (no change), keep `automatic_add.enabled: true` (already in `dev` and `linux-h200`), and **prove 499(1) by tests**: automatic mode finishes "add a lamp in the empty corner" with an automatic selection, the result is verified afterwards and ends `completed_unverified`, never `passed`. Supplying the exact wording of 499(1) would mean revising decision 148 (autonomous placement without a human count attestation): a new decision with its own design and pre-mortem, outside this task. I stop on this point only; all other work proceeds. Which do you want?
2. **Permissive class name and scope.** Proposed: declare `rnd_noncommercial` with all seven uses (`text_index, editor_reference, local_vlm, cloud_vlm, cloud_editor_reference, publish, training`) in every committed profile that has `knowledge.index.rights_class_uses: {}`, because it is the only class the 70 approved records carry and records cannot be renamed. The three evaluation profiles that already state a restrictive map (decisions 351, 356: Gemini, publish, training deliberately absent; frozen experiment conditions) stay unchanged. Widening them is a one-line change if you want it.
3. **Retention fix (item 3): choose B, not A.** A (`require_cloud_retention_permission: false` in the profile) opens the gate for every record, including a hand-written one with retention unstated, and `evaluate_reference_binding` still returns `cloud_retention_unknown`. B: the curator-import profile gets one required key `cloud_use: denied | granted`; `granted` writes `send_to_cloud: GRANTED` **and** `cloud_retention_allowed: true` on that import's records, `denied` keeps today's output byte for byte (`DENIED`, retention `None`). Every committed curator profile says `granted`; `require_cloud_retention_permission` stays `true`; a record or a licence row that says `false` or omits it stays blocked (the record-level mechanism is kept). Licence rows still cannot grant `send_to_cloud` themselves (NC/ND stay unimportable, R-230).
4. **Partial result scope.** Proposed: set `policy.allow_partial_result: true` in every committed profile whose `correction.review.mode` is `automatic`, and `generation_pipeline.correction.permissions.partial_result: true` where the generation block exists (it is the same user decision; decision 319(6) "starts closed" is superseded by 499(2) for this key only). Profiles without a correction block keep `false` because the validator refuses `true` there and the value is inert; each is listed in the audit as inapplicable with that reason. Requests still default to `allow_partial_result: false` (decision 329).
5. **Cloud-enabled evaluation profiles.** `evaluation/r3-gen-8gb*.example.yaml`, `r1-c06`, `r1-gemini-planner` and `r3-*` overlays already set `allow_cloud: true` / `default_allow_cloud: true` (labelled, budgeted evaluation runs). Proposed: leave them; 499(3) is satisfied for `dev`, `linux-h200`, the service examples and all others, where both stay `false`; a test pins both keys `false` in every non-evaluation committed profile.

### 4. Fail-closed allowlist invariant

> Cloud transfer of a knowledge image happens only when **all** hold: the record's own `RightsPolicy` grants `send_to_cloud` and states `cloud_retention_allowed: true` (while the profile requires retention), the record's licence is on the R-230 allowlist or its rights class is declared in the profile with `cloud_editor_reference`/`cloud_vlm`, the request carries `allow_cloud: true` under a deployment that permits it, and the licence/rights class is the exact string parsed. Any other value, a missing key, an unknown enum string, a non-bool, a wrong type, a stale digest or a record that says `false`/omits it is refused or skipped and counted, never defaulted. A partial result has `passed: false`, a label and reason codes, and no code path maps it to `completed`, `passed` or `unchanged`. A terminal job accepts no artifact and no record write; a superseded or terminal writer leaves no file and no row.

### 5. Plan and checkable finish line

| Step | Change | Finish check |
|---|---|---|
| S1 | Curator import: required profile key `cloud_use` (`denied`/`granted`, StrictStr enum, no default); `rights_permissions` and the re-import `cloud_retention_allowed` take it; `_REFUSED_LICENSE_GRANTS` stays for licence rows and class rows (row cannot grant), the profile value is the only source of the grant | profile without the key refused; `granted` writes GRANTED + retention true on every record kind it writes (folder import `:1020`, infor import `knowledge_infor_import.py:428`, re-import `:1310-1325`); `denied` output identical to today; NC/ND licence still refused |
| S2 | Profiles: permissive map in all non-evaluation profiles (Q2); `cloud_use: granted` in `knowledge-curator-import.example.yaml`; `allow_partial_result` / generation `permissions.partial_result` per Q4; `docs`/`configs/README.md` notes | a test loads every committed profile and asserts the key, the class, the uses, the cloud keys per Q5 |
| S3 | Partial-result tests on the real automatic disposition path (labelled, `passed: false`, never `completed`/`unchanged`, nothing-verified label, absent when the request did not ask, refused when the deployment forbids) | new/extended tests in `test_partial_result.py` |
| S4 | Placement proof per Q1 answer (default: test only, no code change) | automatic mode + `automatic_add`: missing-object edit finishes with automatic selection, is verified, ends `completed_unverified`; `approved_scope` still routes to review (decision 148 test unchanged) |
| S5 | End-to-end cloud-gate test: an imported record under `cloud_use: granted` + permissive class reaches the Gemini reference list; under `denied` it is withheld with the existing reason codes | extends `test_generation_reference_send.py`/`test_gemini_generator.py` doubles (labelled, no network) |
| S6 | Part B: `add_artifact` checks the job inside the same transaction as the fence and raises `job_already_terminal`; the check also runs before any byte is written (cheap read); on a refusal after publish the file this call created is removed when no row references it, inside the same write lock; a valid writer that finds its target missing before its insert re-publishes (closes the race with a refusing writer of identical bytes). `_write_terminal` returns `already_terminal` when `finalize` reports `applied=False`; `_finalize` reports "nothing ended by this writer" for `superseded` and `already_terminal`; `_resume_one` and `_restore_wait` list nothing for either | tests: terminal add refused with no file left; superseded add leaves no file; shared-bytes file kept when another row references it; concurrent identical-bytes valid and stale writers; `start()` does not list a job a successor completed; `_restore_wait` not listed after a successor cancel |
| S7 | Hypothesis property tests (section 7) and 3-8 mutants on the changed lines; Ruff and mypy once; audit table; remove `.tmp/r3-config-499/` | commands and results in the report |

Docs once at acceptance (decision 113): `configs/README.md`, `docs/knowledge-platform.md`, `docs/retrieval.md`, `docs/architecture.md` (placement sentence stays), `implementation-notes.md` (the Q1 finding and the Q3 choice); the PM owns STATUS/PLAN/DECISIONS_INDEX.

### 6. Unknowns and failure modes

- Tests that load committed profiles may pin values or digests (207 test files mention `dev.yaml`/`linux-h200.yaml`; two fixtures pin `config_sha256`): changing a profile can move a digest, so I will run the affected-file set, not the full suite, and regenerate only pins that are digests of the changed profile text.
- A caller may today write an artifact to an already terminal generation job; the new refusal would break it. I will grep every `GenerationJobStore.add_artifact` caller (`candidate_coordinator`, `auto_reference_artifacts`, `automatic_*`) and test the terminal/late-failure flows before claiming safe; if a caller needs it, I report instead of loosening.
- `knowledge_infor_import` uses `rights_permissions` for class rows; the new key must reach it without another source default.
- The concept-catalogue digest binding is unconfirmed (named above).
- Windows: removing a published file while another handle is open may fail; the removal is best-effort-with-report, never silent loss of an indexed file.

### 7. Bug-class catalogue (attempt-1 tests) and Hypothesis

| Class | Cases | Test |
|---|---|---|
| Authorization / data boundary | `cloud_use` missing, `null`, `"Granted"`, `"granted "`, `true`, `1`, `[]`, unknown string; `denied` leaves `send_to_cloud: denied` and retention `None`; a licence row listing `send_to_cloud` still refused; NC/ND/`PDM` ids still refused with `granted`; a rights-class row cannot grant cloud itself; class map: unknown use string, duplicate use, non-list, name with uppercase/Unicode confusable/`rights-class:` prefix, 65 classes, `None` map; class id absent from the map permits nothing; a record `cloud_retention_allowed: false` stays blocked under `granted`; `expires_at` past still rejects; permissive map does not add `send_to_cloud` to a record that lacks it; `allow_cloud` false still withholds; `default_allow_cloud` and `allow_cloud` false in every non-evaluation profile; `persist_reasoning_text` false unchanged | `tests/unit/test_r3_config_499.py` plus the existing rights/curator test files |
| Identity / binding | permissive map changes `rights_class_uses_sha256`, the production descriptor and the threshold digest; a snapshot built under `{}` is refused under the new map; an imported record's retention flag is part of its payload hash; `partial_result` record binds job/candidate digests and `passed: false`; re-import of an approved record yields a new draft, never edits the head | existing digest tests extended; new digest test |
| Partial result | label present; `passed` is exactly `False`; reason codes non-empty; status never `completed`/`passed`/`unchanged`; nothing-verified label; request false = no partial; deployment false = request refused; corrupt stored partial record read as absent (fail closed); partial and pass proof together refused | extends `test_partial_result.py` |
| Concurrency / lifecycle (Part B) | add to terminal job; add after `job_superseded`; stale and valid writer with identical bytes (file must survive for the valid row); two ordinals sharing bytes; crash-like leftover file from a previous run is not removed unless this call created it; `start()` with a successor that completed, cancelled or timed out; `_restore_wait` finalize race; cleanup on Windows | new tests in the generation job/pipeline test files |
| Failures | store locked during removal; unlink raises `OSError` (logged, refusal still raised); config key absent (`ValidationError`, not default) | in the same files |

Hypothesis properties (derandomized `ci` profile): (a) for any dict of class names and use lists, `parse_rights_class_uses` either returns a map whose every key matches the name grammar and whose every use is a `RightsClassUse`, or raises `RightsClassError` (never another exception, never a partial map); (b) for any `license_id`, `license_class_permits` is true only for an unclassed id or a class present in the map with that use (the allowlist invariant); (c) for any string/value in the `cloud_use` position, the profile accepts exactly `denied` and `granted`; (d) for any job state and any `add_artifact` call on a terminal job, the call raises `job_already_terminal` and the artifact count and directory listing do not change; (e) for any partial-result input, the stored record has `passed is False` and the job state is never `COMPLETED`.

### 8. Configuration impact

| Value | Schema and profile source | Change |
|---|---|---|
| `knowledge.index.rights_class_uses` | `KnowledgeIndexSettings` (`config.py:5575`), every knowledge profile | declare `rnd_noncommercial` with all uses (non-evaluation profiles) |
| `cloud_use` (new, required) | `CuratorImportProfile` (`knowledge_curator_import.py:325`), `configs/knowledge-curator-import.example.yaml` | new validated key; replaces the source constant for the grant; missing refused |
| `knowledge.bundle.require_cloud_retention_permission` | `KnowledgeBundleSettings` | **unchanged `true`** (Q3 B) |
| `policy.allow_partial_result`, `generation_pipeline.correction.permissions.partial_result` | `PolicySettings`, `GenerationCorrectionPermissions` | `true` where the review mode is automatic (Q4) |
| `policy.placement_approval` | `PolicySettings` | **unchanged `review_required`** unless Q1 is answered otherwise |
| `policy.allow_cloud`, `admission.default_allow_cloud` | existing | unchanged `false` (499(3)) |
| artifact write refusal on a terminal job | `GenerationJobStore` | fixed behaviour, no key (protocol-bound: a terminal state is final) |

### 9. Research required before code

| Question | Answer from | Status |
|---|---|---|
| SQLite WAL/locking semantics for the in-transaction file removal and `BEGIN IMMEDIATE` ordering | `generation_jobs._write` source at HEAD and the Python 3.x `sqlite3` docs for the installed version | to read before S6 (source-verified, project-owned code) |
| Pydantic v2 `Literal`/`StrEnum` strict parsing for `cloud_use` (rejects `"Granted"`, `True`) | installed pydantic source in `.venv` | to verify with a probe before S1 |
| Windows `os.unlink` of a file just created by `publish_no_clobber` | `safe_artifact_io.publish_no_clobber` source | to read before S6 |
| Hypothesis `ci`/`explore` profile names | `tests/conftest.py` and `requirements-dev.txt` | to confirm before S7 |
| Decisions 148, 180(a), 264, 319(6), 321(3), 329, 351, 356 | `tasks/archive/DECISIONS_INDEX-*.md`, `docs/architecture.md:68`, `docs/note/N056` | read (148, 180a, 264); the others are cited as given in the code comments |

External library claims in this change: none beyond Pydantic and Hypothesis behaviour above.

## PM answers (accepted plan)

Q1 keep `review_required` everywhere, S4 = tests only (do not start a 148 revision). Q2 `rnd_noncommercial` + 7 uses in every `{}` profile; 3 evaluation profiles keep their restrictive maps. Q3 B (`cloud_use`), `require_cloud_retention_permission` stays true, the 70 records are NOT re-imported; write which cloud routes they stay blocked for (PM reading: only Gemini paths `gemini_generator.py`, `knowledge_auto_bundles.py`, `knowledge_production.py` consult the rights gate; confirm or correct). Q4 partial result incl. generation `permissions.partial_result` where the block exists. Q5 evaluation profiles untouched; test pins both cloud keys false elsewhere. Part B as designed.

## Examples (input -> result)

| Input | Result |
|---|---|
| curator profile without `cloud_use` | refused (ValidationError) |
| `cloud_use: granted` / `denied` / `"Granted"` / `true` / `null` | accepted / accepted / refused / refused / refused |
| import with `granted` | rights policy `send_to_cloud: granted`, `cloud_retention_allowed: true` |
| import with `denied` | `send_to_cloud: denied`, retention `None` (byte-identical to before) |
| licence or class row listing `send_to_cloud` | refused (row cannot grant) |
| `rights_class_uses` has `rnd_noncommercial` with 7 uses | class record usable for every use that the record itself also grants |
| class absent from the map | record skipped and counted (unchanged) |
| `add_artifact` on a terminal job | `GenerationJobConflictError("job_already_terminal")`, no file, no row |
| stale writer (superseded) | `job_superseded`, file removed when this call created it and no row uses it |
| `finalize` of an already-terminal job by a stale claimant | `_write_terminal` -> `already_terminal`; `start()` lists nothing for it |

## Steps

- S1 done: `cloud_use` (CloudUse Literal, required) in `CuratorImportProfile`; `rights_permissions(rule, cloud_use)`, `cloud_retention_for`, `RightsGrant.cloud_retention_allowed`; folder import, infor import and re-import use it. Example profile `cloud_use: granted`. Existing tests updated (curator import/infor/review).
- S2 partly done: permissive map in 11 profiles; `allow_partial_result: true` (+ generation `permissions.partial_result: true` where the block exists) in dev, linux-h200, services/correction.example, r1-gemini-planner-e2e, r1-white-mug-e2e (the only committed profiles with `correction.review.mode: automatic` apart from the r3-gen-8gb evaluation pair, left unchanged as evaluation profiles). Others have no correction block or a non-automatic mode (validator refuses true).
- Run 1 (15 test files) 17 failures to fix (all consequences of the profile edits): test_config (3: yaml.safe_dump of frozenset uses; correction-block-removal test now trips the partial-result validator), test_generation_correction_config (3: closed-flow pins), test_auto_reference_off_golden (9 golden profile digests to regenerate), test_r3_gen_8gb_profile (documented-diff list).
- Part B findings to implement (S6): `_put_artifact` (generation_pipeline.py ~2470) should map `job_already_terminal` to `StageFailureError("job_already_terminal")` like `_transition` (line ~2381). Design in section 5 S6 unchanged.
- S6 done (Part B): `generation_jobs.add_artifact` split into pre-check (`_refuse_stale_writer`: terminal -> `job_already_terminal`, then `job_superseded`), `_publish_bytes`, `_commit_artifact` (re-check in the txn, restore a removed file, tampered name refused), `_discard_unindexed` (under the write lock, only when no row uses the path; failures swallowed). `generation_pipeline`: `_put_artifact` maps `job_already_terminal` to `StageFailureError`; `_write_terminal` returns `already_terminal` when `finalize` reports `applied=False`; `_finalize` returns True only for `written`/`failed`; `_restore_wait` lists nothing when it is False. Tests: `tests/unit/test_generation_artifact_refusal.py` (93 passed with the store tests; 550 passed over the generation pipeline/resume files, run 3).
- Part A tests: `tests/unit/test_r3_config_499.py` (cloud_use, profile sweep, digest seed independence, bundle gate), `tests/support/partial_off.py` (fallout helper). Run 4 (23 files) left 6 failures in `test_semantic_default_a2` (review-mode helpers), fixed with `without_partial_results` in 4 helper files; reruns pending after the machine restart (run 6 was killed).
- S3 (partial result) needs no new test: `tests/unit/test_partial_result.py` already pins labelled partial, never a pass, refusal when not permitted, Hypothesis property. S4: existing `test_approved_scope_spends_no_placement_call_and_routes_to_review` (decision 148) and `test_automatic_add_runtime.py::test_an_automatic_placement_job_runs_one_route_and_ends_unverified` (route-none case) plus the profile pin `placement_approval == review_required`.
- Digests (computed): `rights_class_uses_sha256` old `{}` = `44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a`, new `rnd_noncommercial`/7 uses = `f3238da85494a34f93fe2653e8ef37120089b8332af17500a2966b164dc5d7b5`; no committed file pins the old value. Golden profile digests re-pinned in `test_auto_reference_off_golden.py`.
- Cloud routes the 70 existing records stay blocked for (grep of `SEND_TO_CLOUD`/`may_send_to_cloud`/`cloud_retention_allowed`): the PM reading is incomplete. The record gate guards (a) `gemini_generator.py:348-362` (generator references), (b) `reference_bundles.py:288,299,441,541` (cloud editor projection and cloud VERIFIER projection, i.e. every cloud VLM/verifier use incl. Claude and Gemini VLM), (c) `knowledge_auto_bundles.py:944,1484-1487` (destination `cloud`), (d) `knowledge_production.py:1351`. All 70 records have `send_to_cloud: denied` and retention `None`, so they stay blocked for all four; local uses are unaffected.
- Scratch: `.tmp/r3-config-499/` (t.sh runner, census scripts, logs); remove at handoff.

## Pre-mortem rows CF-1..CF-13 (PM list `.tmp/pm-state/premortem-cfg-place.md`, section T-CFG)

| Row | Disposition | Evidence |
|---|---|---|
| CF-1 look-alike marker | fixed (PM yes): `rights_classes._class_name` treats an id that reads as `rights-class:` after NFKC, casefold, dropping format/space characters and folding `Pd` dashes, but is not the exact prefix, as a class with the invalid name `?spoofed-marker` (permits nothing). `Rights-Class:x` was an ordinary licence before; `test_rights_classes.py` pin changed to `False`. Literal `_SPOOFED_CLASS`: safety-bound | `test_cf1_a_look_alike_class_marker_permits_nothing`, `test_cf1_the_exact_marker_and_real_licences_are_unchanged`, Hypothesis `test_property_cf1_*` (2); mutant M7 killed |
| CF-2 grant import-wide | pinned by test; stated in docs/audit/notes: `cloud_use: granted` grants every record of that import, the only opt-out is a `denied` import, no per-row field | `test_cf2_the_cloud_grant_is_import_wide_and_a_row_has_no_cloud_field`, `test_a_licence_row_still_cannot_grant_the_cloud` |
| CF-3 narrowed map vs stored job | covered: the map is in the config digest, so a narrower map changes `runtime_config_sha256` and resume refuses `config_changed` | `test_cf3_a_narrowed_class_map_changes_the_runtime_config_digest`, `test_the_config_digest_does_not_depend_on_the_hash_seed` |
| CF-4 duplicate keys / YAML booleans | already refused by `UniqueKeySafeLoader`/`load_strict_yaml`; now pinned for the class map and `cloud_use` | `test_cf4_duplicate_class_keys_and_yaml_booleans_are_refused` |
| CF-5 CC jurisdiction ports | **refused, accepted residual**: no offline primary source for the Creative Commons port list, and the licence allowlist is exact-id (an unknown id is not on the list, so fail closed); a closed port list would be an invented source. PM to confirm or give a source | licence-row tests `test_non_commercial_and_no_derivative_licences_are_still_refused` |
| CF-6 second import under another `cloud_use` | covered: heads of existing records are unchanged (no silent upgrade or downgrade); a changed grant needs an explicit curator action | `test_cf6_a_second_import_under_another_cloud_use_never_rewrites_a_record` |
| CF-7 file removed between publish and verify | fixed: `_publish_bytes` publishes again on `FileNotFoundError` | `test_cf7_a_file_removed_between_the_publish_and_the_verify_is_published_again`; mutant M8 killed |
| CF-8 error after the commit | fixed: `_write_terminal` counts an `already_terminal` answer after an earlier unknown error as this writer's row (`maybe_committed`) | `test_cf8_an_error_after_the_commit_still_counts_as_this_writers_row`; mutant M6 killed |
| CF-9 partial record | intended; `passed: False`, label, `corrected` stays False, state never `COMPLETED`; documented in notes | existing adapter/stage tests, `test_partial_result.py`, CF-10 property |
| CF-10 verifier cannot turn a partial into a pass | pinned by property test with `FakeVerifierRanking`; the verifier record API is closed to a pass for a partial record (no new port) | `test_property_cf10_a_partial_record_is_never_a_pass_whatever_the_verifier` |
| CF-11 cleanup failure / corrupt read | covered: unlink failure still raises the refusal; corrupt/tampered name refused | `test_a_failing_cleanup_still_raises_the_refusal`, `test_a_tampered_name_is_refused_not_overwritten` |
| CF-12 | no change needed (no Windows-specific path added) | n/a |
| CF-13 order | T-CFG merges first; T-PLACE rebases and re-pins the golden profile digests; S4 assertion limited to the route-`none`/no-independent-verifier case | `test_an_automatic_placement_job_runs_one_route_and_ends_unverified` |

## Research evidence

| Question | Primary source | Result |
|---|---|---|
| In-transaction file removal, `BEGIN IMMEDIATE` order | `generation_jobs._write` and `_connection` source at HEAD; Python `sqlite3` docs of the venv version | `_discard_unindexed` and the commit re-check run under `_write()`, so a concurrent same-bytes writer either commits its row first (file stays) or republishes in its own txn; test `test_identical_bytes_race_between_a_refused_and_a_valid_writer` |
| Pydantic v2 `Literal` strictness for `cloud_use` | installed pydantic source; probe through `test_each_cloud_use_value_is_accepted`, `test_property_cloud_use_accepts_exactly_the_two_values` | `"Granted"`, `True`, `None`, missing all refused |
| `publish_no_clobber` on Windows | `safe_artifact_io.publish_no_clobber` source | returns False when the name exists; unlink of the created file works on Windows in the tests |
| Hypothesis profiles | `tests/conftest.py`, `requirements-dev.txt` | `ci` derandomized; properties use `settings` of the file |
| Decisions 148, 180(a), 264, 321(3), 498, 499 | `tasks/archive/DECISIONS_INDEX-*.md`, code comments | applied as in the Steps section |

External library claims beyond the above: none. Unicode folding rests on the standard-library `unicodedata` (NFKC, categories `Cf`, `Pd`), checked by the CF-1 tests.

## Configuration audit

| Operational value or behaviour | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| import cloud grant | `CuratorImportProfile.cloud_use` | required `Literal["denied","granted"]`, no default | `configs/knowledge-curator-import.example.yaml` (`granted`) | override: `test_the_profile_cloud_use_decides_the_imported_cloud_permission`; refusal: `test_the_cloud_use_key_is_required`, Hypothesis `..._accepts_exactly_the_two_values` | `CLOUD_USE_VALUES`: protocol-bound |
| class permissions | `knowledge.index.rights_class_uses` | `parse_rights_class_uses` (name grammar, `RightsClassUse` members, no duplicates) | 11 permissive profiles, 3 restrictive evaluation profiles | override: `test_every_other_committed_profile_declares_the_permissive_class`; refusal: `test_a_malformed_class_map_is_refused`, `test_cf4_*` | `_SPOOFED_CLASS`: safety-bound; seven use names: protocol-bound |
| digest of the class map | `KnowledgeIndexSettings` serializer | sorted dump | all knowledge profiles | `test_the_class_map_is_dumped_sorted`, `test_the_config_digest_does_not_depend_on_the_hash_seed`, `test_cf3_*` | n/a |
| deployment partial result | `policy.allow_partial_result` | validator: needs automatic review mode | `dev`, `linux-h200`, `services/correction.example`, `r1-gemini-planner-e2e`, `r1-white-mug-e2e` | `test_partial_results_are_on_exactly_where_a_decision_499_profile_allows_them`; refusal: validator error, exercised by `without_partial_results` tests | n/a |
| generation partial result | `generation_pipeline.correction.permissions.partial_result` | ceiling `<= policy.allow_partial_result` | `dev`, `linux-h200` | `test_a_profile_with_partial_results_loads_in_automatic_review`; refusal: `test_the_generation_partial_ceiling_may_not_exceed_the_deployment_switch` | n/a |
| placement approval | `policy.placement_approval` | unchanged `review_required` | all | `test_no_committed_profile_approves_placement_edits` | n/a |
| cloud opt-in | `policy.allow_cloud`, `admission.default_allow_cloud` | unchanged `false` outside labelled profiles | all | `test_the_permissive_class_does_not_lift_the_cloud_opt_in` | n/a |
| cloud retention requirement | `knowledge.bundle.require_cloud_retention_permission` | unchanged `true` | all | `test_the_cloud_retention_requirement_is_never_relaxed`, `test_property_the_cloud_gate_needs_the_grant_and_the_retention_flag` | n/a |
| artifact write on a terminal job | store behaviour, no key | `job_already_terminal` | n/a | `test_a_terminal_job_takes_no_artifact_and_no_file`, Hypothesis property | protocol-bound (a terminal state is final) |

Retained literals in the changed path: `CLOUD_USE_VALUES` protocol-bound; `_SPOOFED_CLASS` safety-bound; `RIGHTS_CLASS_PREFIX` protocol-bound (existing); the `job_already_terminal`/`job_superseded` codes protocol-bound; no `defect`.

## Completion report

- **Behaviour:** Part A (498, 499) and Part B as in Steps; all CF rows handled (CF-5 refused, others tested).
- **Checks:** run 7 (broad list, about 60 files) 117 failures, all one cause (partial result needs automatic review mode in tests that derive a human-review profile): fixed with `without_partial_results` in `test_wp8_evaluation.py`, `test_automatic_config.py`, `test_generation_enhancement.py`, `test_flux2_generation_a2.py`; run 8 on those files and run 9 (`test_config_effect_gates`, `test_config_key_effect`, `test_reviewed_authorizations`) pass. Earlier: runs 2-4 (generation store/pipeline 550, resume+jobs 93, config files), the five-file run 7b (`artifact_refusal`, `r3_config_499`, `rights_classes`, `reference_bundles`, `knowledge_index`) pass; one pin changed (`Rights-Class:` is now a look-alike).
- **Mutants (scratch copy, focused tests):** M1 grant inverted, M2 retention always true, M3 terminal check dropped, M4 file never discarded, M5 used file discarded, M6 terminal outcome always `written`, M7 look-alike marker ignored, M8 republish dropped: 8 of 8 killed.
- **Ruff/mypy:** `ruff format --check` 25 files already formatted; `ruff check` All checks passed; `mypy` (project config, `src/image_correction`): `Success: no issues found in 423 source files`.
- **Not run:** Windows/Ubuntu CI, any live cloud call, GPU, full suite (worktree rule).
- **Docs updated:** `configs/README.md`, `docs/retrieval.md`, `docs/knowledge-platform.md`, `implementation-notes.md`.

## Handoff

- **Current status:** implemented and self-checked in worktree `r3-config-499`, branch `r3-config-499-20261028`; nothing committed (PM commits).
- **What was already done:** S1-S6, Part A profile edits, test fallout fixes, CF-1..CF-13, docs, mutants, Ruff, mypy.
- **What the next agent must do:** review the delta (cloud grant, rights marker fold, artifact refusal, `_write_terminal`), run the Ubuntu CI once; confirm CF-5 residual; T-PLACE rebases after this merges and re-pins golden profile digests (`test_auto_reference_off_golden.py`); stale served evidence listed in `implementation-notes.md`.
- **What must not be repeated:** the broad run list (run 7) and the mutants; re-importing the 70 records; reading `.secrets/`.
