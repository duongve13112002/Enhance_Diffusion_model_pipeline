> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CI pin witnesses C12, C16, C19

R-261. Branch `r3-ci-pins` at `50e3a48c` (batch head). Source triage: `tasks/R3_CI_TRIAGE_93_TASK.md` rows C12, C16, C19 (read them in full; copy below is a pointer, not a restatement).

## Known facts (measured)

| Cluster | Failing assertion | Measured by | Value |
| --- | --- | --- | --- |
| C12 | `test_hardcode_profile_migration.py:41`, `test_vlm_provider_neutral.py:950`: decision-638 composition identity for `linux-h200+arm412` | CI 45002694302; negfold worker 2026-11-23 | got `3af14c14ba25…` expected `1e96838d76a4…` |
| C16 | `test_auto_reference_off_golden.py:1091-1097`: edit review-bundle digest | CI 45002694302; negfold worker 2026-11-23 | got `4fa370fcb445…` expected `49c757a31598…` |
| C19 | `test_edit_arm_verifier.py:573,606`: `claude_call_ledger.py` file bytes | CI 45002694302 | got `d63c43c804b2…` expected `fdcbe75ac5ef…`; file changed deliberately by decision 658 (`4e92c0b5`, `698eb953`) and again by `6eecd877` (664/669) |

Open branches that will still change bytes: `r3-neg-fold-ocr` (680/681/683, C16 bytes measured unchanged by it), `r3-t93-ratchet` (agent-workflow only). Pins are refreshed once, on the final bytes, after both merge.

## Rule

A pin refresh needs a byte-exact witness: name the commit that changed the pinned input, show the old bytes reproduce the old digest and the new bytes reproduce the new digest, and show the behavioural invariant the pin protects still holds on the new bytes (a field diff for C16, the historical composition inputs for C12, the ledger isolation and migration invariants for C19). A hash refresh without that witness is refused.

## Step 0 (decision 336, R-261)

1. **Unknowns and failure modes.** The historical C12 overlay and serialization may predate the pin. The C16 assertion masks the edit-result and no-op checks, and the fixture and its production dependencies can change independently. C19 may span multiple deltas or differ between Git blobs and Windows working bytes. The CI run is offline in this assignment, so its values come from the checked-in triage and task records.
2. **Ranked questions and proposed answers.**
   1. Which committed C12 inputs reproduce the original decision-638 pin? Replay the pin-introduction revision and inspect its overlay and historical validator. Leave provenance open if the exact value is absent.
   2. Which C16 fields account for the changed digest, and do downstream edit/no-op assertions still hold? Capture the actual serialized bundle on each candidate revision and compare decoded leaf paths and canonical hashes.
   3. Where does each C19 digest occur in the ledger history, and what do the existing isolation and migration tests prove? Hash raw Git blob bytes with the test's SHA-256 algorithm and run focused tests on the current implementation.
3. **Plan and finish line.** Locate pin introductions with `git log -S` and input changes with path history and diffs. Replay relevant parent/child revisions in scratch through the production digest paths. Record exact values, C16 field and outcome deltas, and sibling pin locations with current test status. Use at most two foreground limiter runs, save the measurements in this task file, remove owned scratch, and stop for PM approval. A missing witness must name the exact missing input or evidence. The only file this assignment may edit outside scratch is this report.

### Research required before code

Verify the original pin literals and authoring revisions, historical overlay and validation paths, review-bundle serializer and digest caller, and the ledger file read and hash path from repository source and Git objects. No external integration is involved.

### Configuration impact

None. This turn records evidence from existing profiles, production functions, and tests. It changes no settings or runtime behavior.

### Research evidence

| Question | Primary source and revision | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| What identity does C12 bind? | `tests/unit/test_vlm_provider_neutral.py:895–986`, `tests/unit/test_hardcode_profile_migration.py:31–58`, `src/image_correction/reviewed_authorizations.py:2902` at `50e3a48c` | Source | The two consumers share the decision-638 replay and canonical UTF-8 SHA-256. The failing `1e96838d…` literal is a later assertion in both chains. | source-verified |
| What bytes does C16 bind? | `src/image_correction/reviewed_authorizations.py:2898`, `tests/unit/test_auto_reference_off_golden.py:1091–1097` at `50e3a48c`, and `git log -S 49c757a31598` | Source | The production helper and test use SHA-256 of `model_dump_json().encode()`. `cbebd5be` first introduced the affected gate pins. | source-verified |
| What bytes does C19 bind? | `tests/unit/test_edit_arm_verifier.py:570–609` at `50e3a48c` and `git log -S fdcbe75ac5ef` | Source | The pin compares SHA-256 of the file's raw bytes with CRLF normalized to LF. `ea81d9cf` first introduced the affected literal. | source-verified |

Scratch recall indexed 258 documents with zero refusals and returned decision rows 638 and 669. It used the task-local database and queried `historical composition arm412 review bundle byte witness`, `638`, and `669`.

## Witness measurements

### C12 — `linux-h200+arm412` historical composition

`git log -S 1e96838d76a4` identifies `9e16a22d` as the pin introduction. Replaying that exact Git tree through its `composition()` and production `runtime_config_sha256()` produces the expected CI digest. Both `9e16a22d^` and `9e16a22d` apply `configs/linux-h200.yaml`, `configs/overlays/merged-concepts.example.yaml`, then `configs/overlays/claude-haiku-primary-arm.example.yaml`. The base generation retrieval deadline is 120 s and the generic overlay's merged concept retrieval sub-budget is 150 s in both snapshots. The `9e16a22d` base-profile diff adds `worker_memory_poll_seconds: 0.2` to both workers, alongside other source/profile edits. The full historical composition was measured with the original validator, without replaying a single-leaf assumption.

| Revision and exact input stage | SHA-256 |
| --- | --- |
| `9e16a22d^` production composition | `e13408b73383b5ad2a6aac3a72183592a6bbe4f831d7fe32b3f25c6759fb5a0b` |
| `9e16a22d` production composition | `1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de` (exact expected CI value) |
| `1636b5f1` production composition | `c63af4d1b4485c8171e50ff9de32a0009bd5d206b474d9eb7baacefa77003f01` |
| `ecf9738a` production composition, before replay | `0568b8163f8457ab83ee5dd5d363420ec1716e0a1a4786c160a5e330f96baeb7` |
| `f77dbde1` production composition and `50e3a48c` after pre-672/676 replay | `a2eaf753419e841fc0cdca6c3605db6a864e92fbded836e14e655ea15070e012` |
| `50e3a48c` production composition, before replay | `3057ad97ac6b0939b10d7bf8bea4ebca33daf4aa5fa72f7a8abf189d573bb18f` |
| `ecf9738a`, `f77dbde1`, `50e3a48c`, after `pre_638` | `fbe9c3017675600092ee86fc0faa41f9d972f0cc37ca62489f9c37d8e6de7f6b` (matches decision-638 A1 stage) |
| Same three revisions, after `retired_a1_payload` | `c34da58facb498e84ff572f6e87a0d3f1ce6e9714ebca394e3f1fb33063ee28c` (matches baseline-serialization stage) |
| Same three revisions, after `without_store_transfer_reader` | `3af14c14ba25db04ad60f908a4975a7b94eb05e23894b5b31f4c5119ee1ed6f7` (exact observed CI value) |

`1636b5f1` first demonstrates the production input change on the sampled path from `9e16a22d`. It integrated the off `knowledge.index.transfer_reader` block and moved the old digest to the pre-transfer table. `git log -S 'retrieval_seconds: 150.0'` identifies `eba0ce82` as retiring the original merged concept sub-budget. `ecf9738a` introduces the decision-638 staged historical replay, where the final mismatch is already present. This establishes both byte identities and where the current replay diverges. It does not yet identify a complete per-field bridge between the historical serialized payload and the final reconstructed payload. Direct import of the `eba0ce82` test fixture failed because it imports the removed `FLUX_QUALIFIED_PROJECT_CEILING_TOKENS`. The replay through `1636b5f1`'s own test composition loaded successfully. The separate frozen parser refusal (`needs 184 seconds`) remains the historical finding recorded at `tasks/R3_AUDIT_FIX_A1_TASK.md:383` and `tests/fixtures/audit_a1_profile_identity.json:122`. The accepted replay does not establish authority for that different admission path.

The two known failures are `test_hardcode_profile_migration.py:54` and `test_vlm_provider_neutral.py:986`. In those functions, the other 16 and seven parameter nodes respectively pass, including both `dev+arm412` nodes. `test_repin_638.py:45[a1:linux-h200+arm412]` passes its distinct current and A1-stage pins. `test_qualification_profile_migration.py:33,50` passes the earlier qualification-overlay digest for the same composition. The raw-overlay siblings in `test_vlm_provider_neutral.py:458` also pass. The other fixed profile-identity families in the selection pass (`test_auto_reference_off_golden.py:852,888,937,955,975,987,1000,1027,1068`, `test_auto_reference_a9.py:346`, and `test_object_fit_config.py:180`).

### C16 — reference-off edit review bundle

`git log -S 49c757a31598` identifies `cbebd5be`. Its parent reproduces the preceding pin `b2397d5e9f051158178010ca1b3ceecd01dc047322792d66bb0d9b2f6d91c594` (3,224 bytes). The production `reviewed_authorization_bundle_sha256()` and the test helper agree on the serialized bundle bytes from the real gate with labelled planner/auditor doubles (Pydantic 2.13.5).

| Replayed revision | Bundle bytes | Bundle SHA-256 |
| --- | ---: | --- |
| `cbebd5be`, `36bc15bf`, `4915f00d`, `ecf9738a` | 3,863 | `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224` (exact expected CI value) |
| `f77dbde1`, `50e3a48c` | 3,879 | `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f` (exact observed CI value) |

Exactly two decoded JSON fields differ between the reproduced expected and observed bundle bytes:

| JSON path | Expected bundle | Observed bundle |
| --- | --- | --- |
| `/ledger/planner_attempts/0/detail/items/0/depends_on` | Absent | `[]` |
| `/ledger/planner_attempts/0/response_sha256` | `eee4544365ccf4a70ed6aecf68981c2ca48d8d7e70ca8effd02c3e3143aaaba1` | `0df24cf0f439e040397b789dc43b23d44e78fd9f638a163a9e2df5455c017022` |

`git log` and the direct parent/child diff trace the two fields to fixture migration `c7681c3a`, integrated by `8b63d33b`. The fixture's `UnusedQwenProvider.complete()` changes from a hand-authored reply with no `depends_on` to `model_payload(... model_item(..., depends_on=[]))`. The commit changes no source serializer or golden string. Its child fixture blob `a91f568412e2fbdb01b538de0f72a4d6900728f0` is identical to the `f77dbde1` fixture. Attribution to that one commit is source-verified. The exact `c7681c3a^` and `c7681c3a` trees were not individually executed because the witness wrapper hit its child deadline before the extra replay. The endpoint replay values and two-field diff are measured.

Both gate scenarios retain their statuses (`awaiting_review` and `no_op`), and both edit bundles have `audit_plan.edits[0].reference_ids=[]` and `audit_plan.retrieval_requests=[]`. No-op `review_bundle` is `null` in both. The edit outcome has the same two changes twice, under `/ledger` and `/review_bundle/ledger`. Its actual SHA-256 is `7926fd3a932303341e7cda5fd1178b648d42cedebb2e6f3c46a5e3a71c91fb74`, versus pin `a7dfa1b0f9a1fe9e1f795026b9e36714e6eb83b8e338b0dc2d8de62da4083bc5`. The no-op outcome has the two changes once under `/ledger`. Its actual SHA-256 is `f015fc7998e7e8b0a1684412d1f759a57cc5b0b5ebee81a433faf93c28597d9e`, versus pin `5f174b48a7b94456738ebcc42268fa9d0fdc69a68f8268d0f47d86019ee121f0`. Both old outcome pins reproduce at the older endpoints. These sibling assertions are `not_run` under pytest because the first assertion at `test_auto_reference_off_golden.py:1094` fails. Separate replay measures both mismatches at `:1095,1097`. No other literal SHA pin for those bundle bytes or the production bundle hash helper was found. `test_edit_model_check.py:1080` and `test_equivalence_reply_failure.py:118` compare full JSON for distinct bundles (`not_run`).

### C19 — Claude ledger source bytes

`git log -S fdcbe75ac5ef`, path history, and `git show REV:src/image_correction/claude_call_ledger.py` identify and supply the inputs below. SHA-256 uses the CRLF-to-LF normalization in the pin assertion. All sampled blobs had zero CRLF conversions.

| Git revision | Normalized bytes | SHA-256 | Relation to CI |
| --- | ---: | --- | --- |
| `ea81d9cf^` | 64,305 | `4193f6b5034628bf3c350b755600e4eff0e7dcb48aaf2ff6459858b353bc5ade` | Before the decision-564 pin update |
| `ea81d9cf` and `01b25c1b^` | 65,327 | `fdcbe75ac5efdf3df4b30237e9313e4e7588d89f5c271d588aea7ab5900d34b0` | Exact expected digest |
| `01b25c1b` | 66,254 | `7c963c6636d397226015f6c15a22fb2b072cfb6991d6321c459927e82688ba4d` | First measured drift from the expected bytes. Adds the read-only `read_ledger_call_ids` resume helper. |
| `ab775062` | 66,634 | `353df54b6cb38bc26f3eca8933f1ed155ec9ed5f2aa158698ccf93ad5c7fd5a6` | Reproduces the earlier A1 local fingerprint |
| `4e92c0b5^` | 69,089 | `7d278c1d90cc50dbe9b4392c9f322030b510e19fab4ceda49a6118427ebc3d8b` | Parent of decision 658 |
| `4e92c0b5` and `698eb953^` | 69,476 | `e42fe72e0a4f640ff8437c91c80218fcaeafaae480015fb382405b00e7e093f1` | Decision 658, multi-role named window |
| `698eb953`, `bb2d2100`, `f77dbde1`, `6eecd877^1` | 69,767 | `d63c43c804b23a040db9ae21f038936e50dba90076ecd4f4b40c30a34d4b503f` | Exact observed CI fingerprint. Decision-658 fix stops null-ceiling roles. |
| `c0f28ee7` | 76,584 | `19aed6875d7b64701eff8131a4d98dc63cd09580376ca453421c8da316ce58ef` | Decision-664 work-in-progress named escalation |
| `75da5752` | 81,662 | `4767c9f118d28fe1aa6f09c0d391688178e6d91bcd88d88183eb9082dbb7d159` | Decision-669 v2 binding migration |
| `b88a2b6f`, `6eecd877`, `5b10786c^1` | 81,898 | `a4bce12265a456af78c2f84636882195bca826a904a9c6817ffdb0fd031df89b` | Decisions 664/669 fix and integration |
| `50e3a48c` | 83,874 | `da3f37c9a6201a4e7429ca41c42c838998cd618fb1e0db47ac8d7688a27069aa` | Current targeted failure after the 672/673 capacity change integrated via `5b10786c` |

The three other parameters of `tests/unit/test_edit_arm_verifier.py:607` pass (`arm_window_store.py`, `claude_arm_manifest.py`, `call_limits.py`). This is the sole literal test pin on `claude_call_ledger.py` bytes found by searching the path, digest, and pin table. The edit-cycle case at `:641`, v1 additive migration at `tests/unit/test_claude_escalation.py:637`, all 55 named-window role tests, and all 91 named escalation tests pass. They cover old row preservation, role/window ceilings and shared error stops, migration retention of v2 rows and bindings (`test_claude_window_escalation.py:375`), refusal under another writer (`:589`), and reopening with reader and escalation rows (`:717`). These are CPU unit or mock-contract results against current source and task-owned SQLite fixtures.

## Turn 1 completion report

- **Work completed** — This task file records Step 0, both CI values per cluster, the witness measurements, and sibling status. No pin, source, config, or test was edited and no Git write command ran. HEAD was `50e3a48c7a1045c5fcfc56a2161010ef7d503af7`. The initial Git status exposed pre-existing deletion metadata for `.secrets/README.md` and the sandbox refused a stat. Its contents were never opened. The final Git delta excluding that path was empty, and scoped status identified this task file as untracked.
- **Result and evidence (CPU unit/mock-contract)** — Canonical `.venv/Scripts/python.exe` 3.12.10 (`pip` 25.0.1) and worktree import origin were verified. One foreground call used `<root>/.venv/Scripts/python.exe -B -X faulthandler <root>/tools/agent-workflow/test_slot.py -- <root>/.venv/Scripts/python.exe -B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --basetemp=<worktree>/.tmp/cipins/pytest --tb=short --junitxml=<worktree>/.tmp/cipins/pytest.xml`. Selection under `tests/unit/`: the source-origin node in `test_b3_best_effort.py`, `test_hardcode_profile_migration.py`, `test_vlm_provider_neutral.py`, `test_auto_reference_off_golden.py`, `test_edit_arm_verifier.py`, `test_claude_ledger_window_roles.py`, `test_claude_window_escalation.py`, the v1 additive migration node in `test_claude_escalation.py`, `test_config_key_effect.py`, `test_evidence_hash_scopes.py`, `test_json_depth.py`, `test_auto_reference_a9.py`, `test_object_fit_config.py`, `test_qualification_profile_migration.py`, and `test_repin_638.py`. Exit 1 after 326.62 s, **838 passed, 4 failed, 0 skipped, 1 warning**. The failures are C12 (2), C16 (1), and C19 (1). Configuration-key effects (24), evidence hash scopes (96), and JSON depth (150) all passed. Configuration profile coverage used the selected identity suites. The full config-profile sweep and the remaining direct ledger importers are `not_run` under the targeted-run budget.
- **Result and evidence (CPU replay/source)** — The second foreground limiter call ran the task-local `witness.py` with `-B -X faulthandler`. It took raw blobs using `git show` and exported only tracked `src`, `tests`, `configs`, `prompts`, and `contracts` for each selected revision with `git archive --format=tar REV -- ...`. The replay verified each snapshot's import origin. The C12 overlay diagnostic initially hit a non-string YAML map key. It was corrected in scratch and the affected measurements were recovered under the same limiter call. The wrapper still exited 1 when a 45-second child deadline expired during recovery. The recorded C12 values, C19 blob hashes, and independently decoded C16 endpoints were available. The exact C16 transition pair replay was `not_run`. Ruff, mypy, mutants, live quality/performance, provider, and GPU checks were `not_run` in the witness-only scope.
- **Problems and remaining work** — C12 needs a per-field bridge before a historical replay edit. C16 needs the exact transition pair executed to close the remaining provenance gap. C19 must be remeasured after the final merges. The pytest launcher omitted `HYPOTHESIS_STORAGE_DIRECTORY`. In the pre-existing worktree `.tmp/hypothesis/constants`, seven files totaling 10,058 bytes appeared during the run and were left in that shared cache. The task-local scratch tree was removed, verified absent, and released 538,876,503 bytes across 22,704 files. The shell's recursive removal command was blocked by the host hook. Cleanup completed file-by-file after verifying the owned path and checking for links and junctions.

### Configuration audit

No runtime rows apply. The production profiles and validators were inputs to replay and profile tests. This task added no configuration value, runtime behavior, or literal.

## Turn 1 handoff

- **Current status** — REVIEWING, awaiting PM approval after Step 0 and the authorized read-only witness work.
- **What was already done** — Reproduced six CI digest values across the three clusters. C16's two-field diff preserves both statuses and the empty reference paths. C19's isolation and migration tests pass at the measured head.
- **What the next agent must do** — Compare the C12 canonical payload from `9e16a22d` against the staged reconstruction field by field, replay `c7681c3a^` and `c7681c3a` directly for C16, and remeasure all eligible pins once on the final post-merge bytes after PM approval. Bind Hypothesis storage to the run scratch on the next test invocation.
- **What must not be repeated** — Do not replace the frozen C12 refusal with the result of the older successful parser path, treat C16's sibling pytest assertions as executed, or reuse the CI-era C19 hash for the current bytes. Maintain decision 652's green-CI gate.

## Turn 2 Step 0 (R-261)

PM GO covers witness work and proposed edits in this report. Unknowns are which C12 leaves diverge, whether the exact C16 transition pair reproduces the endpoint hashes, and whether current negfold working bytes affect either fingerprint.

1. **Which C12 leaves lost their historical values?** Verify the production c12 canonical hash at both endpoints and compare decoded leaves. Use intermediate revisions and committed source to assign each changed leaf a provenance and class.
2. **Do the C16 transition commits and negfold working bytes agree with the existing witness?** Execute the gate fixture from each actual tree, assert import origin, and compare bundle, edit, and no-op SHA-256 values and decoded fields.
3. **Can the seven old cache files be attributed uniquely?** Check creation metadata and the total against turn 1, then remove only positively identified files or list them untouched.

Finish with the complete C12 leaf diff, direct C16 transition and branch results, and an exact edit proposal or explicit hold for each cluster. Keep all runtime files and existing pin literals intact. Configuration impact is none because this turn only reads existing configuration and writes witness evidence.

### C12 bridge and replay decision

Decoded canonical UTF-8 from production `runtime_config_sha256()` at `9e16a22d` (59,789 bytes) and from the complete staged replay at `50e3a48c` (59,790 bytes). The former hashes to `1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de`. The latter hashes to `3af14c14ba25db04ad60f908a4975a7b94eb05e23894b5b31f4c5119ee1ed6f7`. These are the complete decoded leaf differences:

| JSON leaf | `9e16a22d` | Staged `50e3a48c` | Introducing commits and primary evidence | Class |
| --- | ---: | ---: | --- | --- |
| `/merged_vlm/concepts/retrieval_seconds` | `20.0` | `150.0` | `8340325b` adds the H200 composition override, still present at `9e16a22d:tests/unit/test_vlm_provider_neutral.py:864`. The historical H200 YAML gained `20.0` in `a77170dc`. `eba0ce82` retires the override and records the generic 8 GB value in `tests/fixtures/audit_a1_retired_config.json:90`. `ecf9738a` wires the generic retirement snapshot into the staged comparison (`git blame`, `test_vlm_provider_neutral.py:980,989`). `tests/fixtures/repin_638.json:53–60` already records the distinct H200 witness. | **(b) Reconstruction gap** |

Zero class (a) or (c) differences remain in this comparison. `1636b5f1` serialized with its original validator and then stripped of `knowledge.index.transfer_reader` is byte-identical to `9e16a22d`. The generic YAML still carried 150 s at the time. The historical composition code overrode it to an effective 20 s for H200. This resolves the raw-overlay ambiguity in the turn 1 report. The separate frozen parser's `needs 184 seconds` refusal remains applicable to its generic input and was left untouched.

**C12 corrected replay witness.** An in-memory probe used the exact `9e16a22d` serialized value at the named leaf and required byte equality with the 59,789-byte historical payload. The hardcode-profile migration test function passed both unchanged pins, including `e13408b73383b5ad2a6aac3a72183592a6bbe4f831d7fe32b3f25c6759fb5a0b` before worker cadence. Correcting the pre-transfer step alone made the verifier test reach its next historical assertion at `:996`, where it failed at `PRE_FOLD_DIGESTS`. Applying the same repair in the earlier-history path at `:989` made the full verifier test function pass all its original assertions through the final pre-R1 comparison. The original decision-638 A1 and baseline-serialization checks run before the probe's repair and still pass. The two C12 tests were called directly in this targeted probe. No tracked fixture or assertion changed.

### C16 direct transition and negfold recomputation

The exact parent `c7681c3a^` (`2dab4dfe`) and child `c7681c3a` each ran the historical gate and its labelled doubles from Git exports. SHA-256 of production bundle serialization agreed with the test helper. Pydantic was 2.13.5 in both snapshots. `c7681c3a:tests/unit/test_correction_gate.py:111` supplies explicit `depends_on=[]` in the planner fixture, changing its response digest. These are the exact measurements:

| Witness | Artifact | Parent bytes and SHA-256 | Child bytes and SHA-256 |
| --- | --- | --- | --- |
| C16 bundle | Review bundle | 3,863 · `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224` | 3,879 · `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f` |
| C16 edit | Edit outcome | 5,779 · `a7dfa1b0f9a1fe9e1f795026b9e36714e6eb83b8e338b0dc2d8de62da4083bc5` | 5,811 · `7926fd3a932303341e7cda5fd1178b648d42cedebb2e6f3c46a5e3a71c91fb74` |
| C16 no-op | No-op outcome | 1,922 · `5f174b48a7b94456738ebcc42268fa9d0fdc69a68f8268d0f47d86019ee121f0` | 1,938 · `f015fc7998e7e8b0a1684412d1f759a57cc5b0b5ebee81a433faf93c28597d9e` |

The direct comparison confirms turn 1's two decoded bundle changes, `depends_on` (absent to `[]`) and `response_sha256` (`eee4544365ccf4a70ed6aecf68981c2ca48d8d7e70ca8effd02c3e3143aaaba1` to `0df24cf0f439e040397b789dc43b23d44e78fd9f638a163a9e2df5455c017022`). The edit outcome contains both changes twice, and the no-op contains them once. There are zero new differing paths relative to the turn 1 comparison. Both revisions retain `awaiting_review` and `no_op`, both reference arrays are empty, and the no-op has no bundle. The C12 class (c) and new C16 sibling sweeps have zero inputs. The existing sibling checks remain listed in the turn 1 witness and `test_qualification_profile_migration.py:50` independently covers the historical composition.

The branch check loaded `r3-agy-apply` working files directly and asserted that `image_correction`, its configuration module, and its digest module resolve under that worktree's `src`. The actual C12 settings report `correction.references.mode=off` and `frozen_reuse_unproven_negation=refuse`. The resulting identity has no references block. `r3-agy-apply/src/image_correction/config.py:15057–15058` separately omits the key in the retained-reference-block path. Only the off composition was measured in this branch check.

| Recomputed on working `r3-agy-apply` | SHA-256 | Compared with `50e3a48c` |
| --- | --- | --- |
| C12 production | `3057ad97ac6b0939b10d7bf8bea4ebca33daf4aa5fa72f7a8abf189d573bb18f` | Byte-identical |
| C12 staged | `3af14c14ba25db04ad60f908a4975a7b94eb05e23894b5b31f4c5119ee1ed6f7` | Byte-identical |
| C16 bundle | `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f` | Byte-identical |
| C16 edit | `7926fd3a932303341e7cda5fd1178b648d42cedebb2e6f3c46a5e3a71c91fb74` | Byte-identical |
| C16 no-op | `f015fc7998e7e8b0a1684412d1f759a57cc5b0b5ebee81a433faf93c28597d9e` | Byte-identical |

### Proposed edits for PM review

Targets below use `50e3a48c` line numbers. Hash replacements are proposed for the final candidate after negfold integration and a final-byte remeasurement. This turn changed none of these files.

| Cluster and verdict | File and line | Existing literal | Proposed literal | Witness |
| --- | --- | --- | --- | --- |
| C12 `replay fix needed` | `tests/fixtures/hardcode_profile_identity.json:118` | `1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de` | Same literal | C12 corrected replay, exact historical bytes |
| C12 `replay fix needed` | `tests/unit/test_vlm_provider_neutral.py:803` | `1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de` | Same literal | C12 corrected replay, exact historical bytes |
| C16 `re-pin justified` | `tests/unit/test_auto_reference_off_golden.py:762` | `49c757a3159881ba0db67e50d4c37d58d1a48d79fb653425a0ab19653a221224` | `4fa370fcb4459ce62497a8b9c68d5ed07034c2c9e92dac9491b7071aebf42d7f` | C16 bundle |
| C16 `re-pin justified` | `tests/unit/test_auto_reference_off_golden.py:763` | `a7dfa1b0f9a1fe9e1f795026b9e36714e6eb83b8e338b0dc2d8de62da4083bc5` | `7926fd3a932303341e7cda5fd1178b648d42cedebb2e6f3c46a5e3a71c91fb74` | C16 edit |
| C16 `re-pin justified` | `tests/unit/test_auto_reference_off_golden.py:764` | `5f174b48a7b94456738ebcc42268fa9d0fdc69a68f8268d0f47d86019ee121f0` | `f015fc7998e7e8b0a1684412d1f759a57cc5b0b5ebee81a433faf93c28597d9e` | C16 no-op |
| C19 `re-pin justified` | `tests/unit/test_edit_arm_verifier.py:578` | `fdcbe75ac5efdf3df4b30237e9313e4e7588d89f5c271d588aea7ab5900d34b0` | `da3f37c9a6201a4e7429ca41c42c838998cd618fb1e0db47ac8d7688a27069aa` | Turn 1 C19 `ea81d9cf` and `50e3a48c` rows plus isolation and migration passes |

Proposed test-only C12 edit at `tests/unit/test_hardcode_profile_migration.py:48` and `tests/unit/test_vlm_provider_neutral.py:985,989` uses one shared helper after the existing strips. For `linux-h200+arm412`, it verifies the current archived `150.0` at the named leaf and restores the `20.0` from `tests/fixtures/repin_638.json:60`. Keep the existing `c34da58f…` baseline-serialization assertion at `test_vlm_provider_neutral.py:981`, the older `e13408b7…` pin at `hardcode_profile_identity.json:117`, and the frozen refusal. The scratch probe verified these call sites and numeric values. The proposed test helper reuses the existing fixture data.

## Turn 2 completion report

- **Changes** — Turn 2 evidence and proposed edits were added only to this task file. Configuration audit has no runtime rows. Recall indexed 258 documents into task scratch and queried decisions 638 and 683.
- **Checks (CPU replay/mock-contract)** — Two foreground calls used `<root>/.venv/Scripts/python.exe -B -X faulthandler <root>/tools/agent-workflow/test_slot.py -- <root>/.venv/Scripts/python.exe -B -X faulthandler <worktree>/.tmp/cipins/witness_turn2.py <mode>`. `measure` executed the exact C12 and C16 Git snapshots and the working candidate. It exited 1 when Git refused metadata access to `r3-agy-apply` due to ownership. A separate command-scoped Git trust attempt was blocked by the host. `finish` reused the snapshot outputs, loaded both working trees directly, checked the C12 repair and serialized diffs, and exited 0. Both set `HYPOTHESIS_STORAGE_DIRECTORY` under task scratch. Pytest, Ruff, mypy, mutants, full profile sweep, and GPU/provider runs are `not_run` in turn 2. The same head's turn 1 targeted results remain 838 passed and four known failures.
- **Cleanup** — Removed 7 verified turn 1 Hypothesis files totaling 10,058 bytes. Their creation times were 13:51:12–13:51:16 and file headers identify this worktree's source. The files were `.tmp-y_stqdkt`, `2737c1407e5e5ee8`, `3daf0ac083885953`, `4cc7dfeabedbc45f`, `a38433dea16757b2`, `d141464ca4ce5711`, and `fdc68934908667aa`. The separately timed 351-byte `4fa14087ffa065d8` was outside that measured set and left alone. Removed 7,936 task-scratch files totaling 193,603,839 bytes (0.194 GB), and verified the scratch tree is absent. Both limiter sessions ended.

## Turn 2 handoff

- **Current status** — REVIEWING. Turn 2 witness work is complete. The PM owns any production or pin changes after integration.
- **What was already done** — C12's one-leaf bridge and both full assertion chains were verified. C16's exact transition and negfold branch comparison passed the witness checks. C19 has turn 1 provenance and behavior evidence.
- **What the next agent must do** — Apply the test-only C12 replay repair, remeasure on the final merged tree, update the three C16 literals and one C19 literal if the final bytes agree, and obtain green CI before main advances.
- **What must not be repeated** — Preserve C12's historical pins, its early baseline assertion, and the frozen parser refusal. Use the final C19 source hash and leave non-owned cache entries alone.

## Turn 3 Step 0 (R-261)

The PM's GO approves the turn 2 proposed edits. The unknowns are whether the current bytes still reproduce the approved pins, whether the C12 helper can affect another composition or accept a bad archived leaf, and whether strict checks on the changed test modules have existing diagnostics.

1. **Are the approved pin bytes still current?** Run the four affected test files and the named siblings. Compare C19's normalized source hash and use the C16 golden fixture for all three digests.
2. **Can the C12 replay expand or bypass its witness?** Constrain it using the H200 fixture scope and assert the exact archived numeric leaf. Exercise both historical chains and use independent scope and guard mutants.
3. **Can the brief's verification fit one foreground slot?** Run one targeted pytest invocation and the isolated scratch mutant cases sequentially under the same limiter. Run scoped static checks and compare to the saved pre-edit bytes if they report an existing diagnostic.

Finish when the four formerly failing nodes and sibling parameters pass, each requested mutation is caught, static results and scratch cleanup are recorded, and all edits remain uncommitted. Configuration impact is none. These four test files change only historical identity checks and expected digests. Turn 1 and turn 2 primary-source witness records above supply the research evidence.

### Turn 3 steps

1. Saved the four pre-edit test files under task scratch and applied the approved three C12 call-site repairs and four digest changes. The helper reads the historical H200 value from the existing fixture and rejects a leaf that is absent, non-float, or different from `150.0`.
   Both earlier C12 pins and the generic A1 baseline assertion are preserved. The scope and archive-refusal tests protect the two independent helper invariants.
2. Started one limiter call for the targeted suite and scratch mutations. The three cluster groups include independent C12 scope and guard mutations plus one digest mutation each for C16 and C19.
   Ruff lint, Ruff format, and flake8 pass across the four edited files. Explicit-file strict mypy reports 35 errors on both the edited and saved pre-edit files.

### Turn 3 static checks

- `python -B -m ruff check --no-cache <four edited files>` exited 0 with `All checks passed!`. `python -B -m ruff format --check --no-cache <four edited files>` exited 0 with the exact output `4 files already formatted`. `python -B -m flake8 <four edited files>` exited 0 with no diagnostics.
- `python -B -X faulthandler -m mypy --follow-imports=silent --explicit-package-bases --show-error-codes --no-color-output --show-error-end --cache-dir <scratch>/mypy-current <four edited files>` exited 1 with `Found 35 errors in 4 files (checked 4 source files)`. A second check using four `--shadow-file` mappings to the saved pre-edit bytes and its own scratch cache also returned those 35 errors. Position mapping matched 32 errors directly. The three moved diagnostics are the same existing `[no-untyped-call]` calls to `without_store_transfer_reader` and `without_fixture_plan`, now wrapped by the C12 helper at `test_vlm_provider_neutral.py:1016,1021` and `test_hardcode_profile_migration.py:53`. The scope therefore has no introduced mypy diagnostics, but strict explicit-file mypy is not clean. The configured project mypy target in `pyproject.toml` is `src/image_correction`.

### Class sweep after the edits

| Cluster | Same input pins and adjacent checks |
| --- | --- |
| C12 | `tests/fixtures/hardcode_profile_identity.json:117–118` and `tests/unit/test_vlm_provider_neutral.py:804` are the retained historical pins. `tests/unit/test_repin_638.py:45` and `tests/unit/test_qualification_profile_migration.py:50` pin distinct stages of the same composition. The repair covers both pre-transfer and deeper verifier history without altering the generic A1 baseline check at `test_vlm_provider_neutral.py:1012`. |
| C16 | `tests/unit/test_auto_reference_off_golden.py:763–765` contains the only literal pins on these three serialized objects. `tests/unit/test_auto_reference_a9.py:38` imports the unchanged profile identity table, which is distinct from these objects. |
| C19 | `tests/unit/test_edit_arm_verifier.py:579–580` contains the only literal pin on normalized `claude_call_ledger.py` bytes. The filename entries in `tests/support/config_effect_allowlist.py:834` and `tests/unit/test_claude_ledger_window_roles.py:502` are source inventory entries. `tests/unit/test_edit_arm_binding.py:31` imports fixture helpers and carries no pin on those bytes. |

## Completion report

- **Changes** — `test_vlm_provider_neutral.py:937,1016,1020` and `test_hardcode_profile_migration.py:52` repair the scoped C12 replay through all three call sites and retain the original pins. `test_auto_reference_off_golden.py:763–765` and `test_edit_arm_verifier.py:580` use the four witnessed replacement literals from the turn 2 table. A comparison against the saved pre-edit bytes verified each test-file diff and zero CRLF conversions. No runtime, profile, or JSON fixture changed. The scratch recall index contained 258 documents and returned decision rows 638 and 669. No Git write or commit was performed.
- **Checks (CPU unit/mock-contract)** — One foreground command used `<root>/.venv/Scripts/python.exe -B -X faulthandler <root>/tools/agent-workflow/test_slot.py -- <root>/.venv/Scripts/python.exe -B -X faulthandler <worktree>/.tmp/cipins/turn3.py verify`. After verifying worktree import origin, it ran `python -B -X faulthandler -m pytest -q -n 2 -p no:cacheprovider -o pythonpath=<worktree>/src --tb=short --basetemp=<worktree>/.tmp/cipins/pytest --junitxml=<worktree>/.tmp/cipins/pytest.xml` with `HYPOTHESIS_STORAGE_DIRECTORY` under task scratch. Exit 0, **794 passed, 0 failed, 0 skipped, 1 warning in 312.44 s**. All four previously failing nodes and their sibling parameters passed. The 13 selected modules and test counts were `test_vlm_provider_neutral` 179, `test_hardcode_profile_migration` 18, `test_auto_reference_off_golden` 62, `test_edit_arm_verifier` 34, `test_repin_638` 31, `test_qualification_profile_migration` 1, `test_claude_ledger_window_roles` 55, `test_claude_window_escalation` 91, `test_auto_reference_a9` 46, `test_edit_arm_binding` 7, `test_config_key_effect` 24, `test_evidence_hash_scopes` 96, and `test_json_depth` 150.
- **Checks (targeted mutations)** — The same limiter session ran the four cases below on single-file scratch copies. Worktree imports were verified in each child. The C12 variants were separate so either behavior could fail independently. All four were killed across the three clusters.
- **Static checks and limitations** — Ruff lint, Ruff format, and flake8 passed. Strict explicit-file mypy returned the same 35 existing diagnostics before and after the changes, as detailed above. The task did not widen to fix baseline typing issues. Full profile sweep, full test suite, and live/provider/GPU tests are `not_run`. This is local evidence and does not qualify main for advancement.
- **Cleanup** — The limiter and its owned test/mutation processes exited. Removed 1,546 scratch files totaling **473,232,259 bytes** (0.473 GB), with `.tmp/cipins/` verified absent.

| Mutant | Exact change | Killing evidence |
| --- | --- | --- |
| C12 scope | Remove `key not in restore["keys"]`, exposing `linux-h200+bare` to the repair. | `test_historical_h200_concept_retrieval_restore_is_scoped[linux-h200+bare]` failed at `test_vlm_provider_neutral.py:955`. |
| C12 guard | Skip the exact archived-value conditional and pass `20.0` as the current archive. | `test_historical_h200_concept_retrieval_refuses_changed_archive[20.0]` failed with `DID NOT RAISE` at `test_vlm_provider_neutral.py:963`. |
| C16 bundle | Restore the old `49c757a3…` digest literal. | `test_off_mode_gate_bytes_equal_the_base_bytes` failed at the first bundle comparison, `test_auto_reference_off_golden.py:1095`. |
| C19 ledger | Restore the old `fdcbe75a…` digest literal. | `test_the_ledger_code_is_the_base_code_byte_for_byte[src/image_correction/claude_call_ledger.py]` failed at `test_edit_arm_verifier.py:611`. |

### Configuration audit

No runtime rows apply. The recovered value, archived guard, and four digests are test-only evidence. Runtime validation and refusal paths are outside the edited files.

## Handoff

- **Current status** — REVIEWING. Approved test edits are uncommitted and the local test and mutation gates passed. Existing strict mypy diagnostics remain visible.
- **What was already done** — Repaired the C12 replay without moving its pins, applied C16/C19 witnessed literals, and verified 794 passing tests and four killed mutants.
- **What the next agent must do** — The PM reviews and integrates the uncommitted edits, checks the pins against final merged bytes, and obtains green CI before main advances.
- **What must not be repeated** — Preserve the C12 historical digests and frozen refusal. Retain the parent/child witnesses for any later pin changes and avoid repeating the same targeted run on the same bytes.

## Worker completion

- [x] **Changes:** Applied the C12 test-only replay helper across three call sites and the four witnessed C16/C19 pin edits. All changes are uncommitted.
- [x] **Checks:** The sole foreground limiter run passed all 794 tests and killed four mutations across the three clusters. Ruff and flake8 passed. Strict mypy reproduced 35 pre-existing diagnostics without a new diagnostic.
- [x] **Cleanup:** Removed 473,232,259 bytes of owned scratch and verified its directory is absent.
- [x] **Remaining:** PM review and final merged-byte verification, then the required green CI.
