# R3 staging merge — semantic default

## Task brief

- **Task name / responsible role:** R3 staging conflict resolution; delegated merge engineer.
- **Task difficulty and assigned model:** high-risk golden evidence pins; fresh Sol, high as requested (runtime model identity not independently exposed).
- **Reasoning effort and reason:** high requested; exact parent attribution and silent semantic intersections.
- **Preloaded skills:** repository `config-audit`, `handoff-report`.
- **Objective:** resolve five working-tree conflicts, preserve both parents, recompute all golden pins, inspect silent overlaps, run scoped checks.
- **Current status:** READY for PM review/staging; both approved dispositions applied and the exact requested rerun passes.
- **What was already done:** PM started `merge --no-ff`; HEAD `ca68ebdfbfa2e059171fbf7eeae6334f4e67ac7a`, incoming `6c41b1849dc1b283e2305ac295d77f1e93a647b8`, base `1173d30a7f61446e7870881e5a9afa369f92bb78` verified read-only.
- **Scope and affected files:** README, note index, implementation notes, lessons, off-mode golden test; PM-approved current-byte authorization test and one parser-inventory row; this report.
- **Expected output / acceptance:** no working-tree markers; both-parent facts retained; attributed digests and unchanged gate BASE values; directly affected tests/static checks.
- **Constraints and security cautions:** no Git metadata writes, PM-owned files, historical run edits, installations, network/provider/GPU/model calls or source behavior changes. Stop on a semantic design conflict.
- **What must not be repeated:** full suite, delayed faulthandler, arbitrary pin updates or historical evidence rewrites.

### Research required before code

How does the golden derive profile and gate digests? Which profiles and identity leaves changed in each parent? Read exact Git parent diffs and project-owned serialization sources.

### Configuration impact

None new: only document conflicts, test identity pins, the PM-approved current-byte test helper call and one exact parser-inventory row are edited. All auto-merged profile values must preserve both parents: precision/artifact/SQLite selection from integration and explicit preservation/global permission/technical verification policy from semantic default. No runtime settings, limits or source behavior are redesigned.

## Completion report

### Research evidence

| Question | Source/version | Read | Finding | Class |
|---|---|---|---|---|
| Profile digest procedure | merged `tests/unit/test_auto_reference_off_golden.py`, profile test; `reviewed_authorizations.py:2047-2051,2258-2265`; `config.py:6575-6580` | raw | Load validated settings, project correction-store identity, dump JSON mode, sorted compact UTF-8 JSON with nonfinite values refused, SHA-256. Not raw YAML hashing. | source-verified |
| Gate procedure | golden `_sha256` and `test_off_mode_gate_bytes_equal_the_base_bytes` | raw | SHA-256 UTF-8 `model_dump_json()` of edit bundle, edit outcome and no-op outcome from ScriptedAuditor/coordinator fixtures. Three BASE pins equal both parents and pass both authorized golden runs. | source-verified; CPU experiment |
| Parent profile changes | `git diff 1173d30 HEAD -- configs`; `git diff 1173d30 MERGE_HEAD -- configs` | raw | Integration adds precision/artifact and Claude selected-driver leaves; incoming adds explicit policy and route outside-support modes. Full field attribution below. | source-verified |
| Approved inventory row | `candidate_coordinator.py:1071-1100`; `test_json_depth.py:377-408`; base manifest 209 rows | raw | Stored authorization artifact read uses MAX_STORED_JSON_DEPTH and duplicate-key rejecting object_pairs_hook; insertion follows source traversal order. Exact inventory gate verifies all entries/classes. | source-verified; CPU experiment |

### Configuration audit

No runtime source or profile value edited by this task. The nine digest rows below each use the named profile as configuration path and example, schema validation through `load_runtime_settings`, and `test_off_mode_profile_digests_include_explicit_verifier_trust[profile]` as the exact identity assertion; all nine PASS. All profile paths, SHA-256 pins, BASE pins, hash encoding and fixture controls in the edited test are **test-only**. No unclassified runtime literal.

| Retained merged value | Validation / example | Override or refusal evidence | Audit result |
|---|---|---|---|
| `policy.preservation_mode` | PolicySettings explicit-key/Literal validation; 22 overlapping YAML profiles preserve both parents’ leaves | semantic `test_missing_policy_key_is_refused`, `test_profile_overrides_propagate_to_selected_route`, `test_policy_schema_requires_explicit_keys`; full config selection | PASS; configurable values preserved |
| `policy.allow_global_edit` | StrictBool and required explicit key; dev/H200 true, other parent values unchanged | semantic missing-key/schema/permission allowlist tests | PASS; configurable values preserved |
| `correction.technical_verification.<route>.outside_support_mode` and existing ratios | Required mode `off`/`report`/`gate`, uncalibrated gate refusal; exact profile route mappings preserved | missing-route, uncalibrated-gate and selected-route override tests | PASS; configurable values preserved |
| Precision/artifact identity and Claude driver policy | Existing integration validators and explicit profiles; every changed parent YAML leaf preserved, exact leaves in profile-preservation report | config, Claude config/ledger, SQLite driver and four precision YAML nodes from residuals selection | PASS; configurable policy / artifact-bound manifest identities preserved |
| Nine golden profile pins | Validated canonical runtime identity; each profile named in digest table | nine profile parameter cases | PASS; test-only |
| Three gate BASE pins | Both parent AST assignments equal; fixture JSON hash procedure above | `test_off_mode_gate_bytes_equal_the_base_bytes` | PASS; test-only |
| Current-byte authorization helper | Canonical `_stored_review_probe()` identity; both exact fixture bytes retained | `test_v2_authorization_exact_bytes_with_empty_a3_route_attempt_fields` | PASS; test-only; decision 202j supersedes semantic legacy-ID forcing in this test only |
| Closed parser-inventory row | One exact `BOUNDED` entry; all 209 old rows and limits unchanged | `test_closed_capability_inventory` | PASS; test-only inventory metadata; depth guard remains safety-bound in unchanged runtime source |

## Conflicts and resolutions

| Conflict | Working-tree resolution |
|---|---|
| `README.md` | Retain distinct DINO and semantic-preservation introduction paragraphs once each. |
| `docs/note/README.md` | Retain both active note entries. Combine the automatically merged N070 row’s bounded-ledger/delta-review facts with selected-driver/integration-residual facts in one row. |
| `implementation-notes.md` | Keep integration PREC/residual entries, the incoming semantic a1 entry and its 153b continuation. Place the continuation under its semantic owner. Preserve existing historical sections and every parent entry; the conflict’s dated integration entries keep 10-08 before 10-09. |
| `tasks/LESSONS_LEARNED.md` | Retain both 10-09 lesson entries, then existing entries in their newest-date-first order; no entry discarded. |
| `tests/unit/test_auto_reference_off_golden.py` | Recompute all nine profiles from validated merged identities; retain all three original BASE constants and fixture procedure; link attribution here. |

Both-parent nonblank document lines were checked, allowing only equivalent title restructuring and the deduplicated N070 row. No historical evidence or runtime source was edited. Working-tree marker scan covers 442 files changed by either parent; no markers remain. The five index entries intentionally remain `UU` because the PM must stage resolutions.

## Silent overlap review

Read `git diff -U3 1173d30 HEAD -- <intersection>` and the corresponding `MERGE_HEAD` diff, then merged callers/validation boundaries. Intersection: 31 files; the golden conflict above plus the following 30 files without textual conflicts.

| Files | Consistency from source reading |
|---|---|
| `src/image_correction/config.py` | Integration’s safe YAML composition/alias-depth and precision/DINO validators coexist with incoming explicit policy/route verification validation. Bounded decode precedes required-key checks. Runtime identity includes both parents’ settings. |
| `src/image_correction/correction_jobs.py` | Incoming schema-9 policy/review-mode persistence, ETag and COMPLETED_UNVERIFIED proof paths preserve integration’s owner-bound use lease and post-error child-cancellation ordering. No competing change to that owner guard; scoped checks pass after the approved test/inventory reconciliation. |
| `src/image_correction/qwen21_qualification.py` | Integration retains owned precision initialization and resources/editor-contracts scopes; incoming adds global/structural closure members to HTTP scope. No duplicate/substituted identity or live qualification claim. |
| `tests/unit/test_config.py` | Required external SAM `allow_tf32=False` fixture and semantic preservation expectation retained; distinct tests. |
| `tests/unit/test_reviewed_authorizations.py` | **Resolved by PM:** decision 202j supersedes incoming legacy-ID forcing in the current-byte test only; canonical helper restored. Historical refusal test and both fixture bytes unchanged. |
| `tests/unit/test_sprint4_failure_contracts.py` | Explicit technical-verifier mode additions coexist with precision/SDXL manifest worker fields at distinct fixture sites. |
| `tests/unit/test_support_assembly.py` | Global requirement kind/technical mode and integration TF32 provenance additions coexist at distinct helper sites. |
| `configs/README.md` | Precision/driver/DINO documentation and semantic/global permission/diagnostic documentation retained in distinct owning sections. |

The other **22** overlaps are YAML profiles; every leaf changed relative to base by either parent exactly equals its merged value. No profile semantic conflict found: `claude-vlm.example.yaml`, `dev.yaml`, `external-editor.example.yaml`, `external-embeddings.example.yaml`, `external-knowledge.example.yaml`, `external-openai-images.example.yaml`, `external-qwen.example.yaml`, `external-sam3.example.yaml`, `external-sglang-qwen-image-2-1.example.yaml`, `external-vllm-omni-flux2-klein-9b.example.yaml`, `external-vllm-omni-flux2-klein.example.yaml`, `flux2-klein-native-mask.example.yaml`, `linux-h200.yaml`, `qwen-image-2-1.example.yaml`, `r1-c06-three-route-evaluation.example.yaml`, `r1-gemini-planner-e2e.example.yaml`, `r1-private-flux-evaluation.example.yaml`, `r1-white-mug-e2e.example.yaml`, `services/correction.example.yaml`, `vlm-llamacpp.example.yaml`, `vlm-sglang.example.yaml`, `vlm-vllm.example.yaml` (all under `configs/`).

Exact comparisons: [profile-preservation.json](reports/r3-stage-merge/profile-preservation.json); [overlap-files.json](reports/r3-stage-merge/overlap-files.json); [docs-preservation.json](reports/r3-stage-merge/docs-preservation.json).

### Resolved silent authorization conflict

- **Class / location:** test-fixture evidence identity conflict; `tests/unit/test_reviewed_authorizations.py:212-220`. Incoming historical-helper workaround forces `qwen-local`; the approved current fixture binds `qwen-requirement-planner` at `support_request.reviewed_plan.provenance.planner_provider_id` and `visual_context.planner_provider_id`.
- **Expected:** exact current encoded authorization bytes equal integration’s approved re-pin while the separately retained historical fixture refuses admission.
- **Observed / reproduced:** exact test fails at `test_reviewed_authorizations.py:228`; first mismatching byte **5058**, actual `b'l'`, expected `b'r'`. The code path emits the legacy IDs for this test. Changing the fixture or historical record would overwrite decision-202j evidence attribution. Full trace: affected log; all failed nodes in failure-summary report.
- **PM disposition / applied:** restore integration’s `_stored_review_probe()` call in this current-byte pin test. The semantic branch’s legacy-ID forcing is superseded by decision 202j **in this test only**. Dedicated historical-record refusal test and both fixture bytes are unchanged; preservation hashes and the passing exact-node rerun are in the disposition reports.

### Resolved closed-inventory mismatch

- **Class / location:** incomplete parser-capability inventory; `tests/unit/test_json_depth.py:377-391`, manifest `tests/fixtures/r3_depth_inventory.json:169`; incoming reader `candidate_coordinator.py:1071-1100`.
- **Reproduction / observed:** `test_closed_capability_inventory` fails equality at index 16: actual begins the new `_requires_global_structure` entry where manifest expects `_has_durable_composite_integrity`; actual inventory contains one additional row.
- **Expected:** every parser capability has one exact classified manifest record; no broad unknown-parser exemption.
- **Root cause / sibling sweep:** the incoming coordinator introduces `loads_bounded(self._store.read_artifact(record.payload_artifact_id), object_pairs_hook=unique, max_depth=MAX_STORED_JSON_DEPTH)`, but its branch did not add that entry to the manifest. Existing integration YAML/DINO inventory rows remain. The complete closed-capability test identifies exactly one added row; indirection and other parser/depth tests pass.
- **PM disposition / applied:** add only this exact bounded call, classified `BOUNDED` with its depth, duplicate-key and stored-artifact boundary reason, at the source-inventory sorted position before `_has_durable_composite_integrity`. All 209 old rows retain their content/order and every limit is unchanged; manifest now has 210 rows. Exact gate rerun PASS.

## Commands and checks

Canonical Python verified: `.venv/Scripts/python.exe`, CPython 3.12.10, pip 25.0.1. `image_correction.__file__` asserted under this worktree’s `src`; isolated parent subprocesses asserted their own exported `src`. Every command uses `-s -B`, disabled user site/bytecode, exact source-only `PYTHONPATH`, worktree scratch TEMP/TMP. Tests run serial commands under the Codex sandbox exception to the shared slot lock; affected selection uses two workers, golden zero. No delayed faulthandler timer armed.

Exact commands/environment/exit/closure receipts and logs are linked in `tasks/reports/r3-stage-merge/`; the scripts are preserved there for review after scratch deletion.

| Check | Result / evidence class |
|---|---|
| Parent `git show`, diffs/merge-base, parent source/config exports; digest computation and leaf preservation | PASS; source inspection and CPU serialization experiment; every old parent pin reproduced |
| Golden pytest | **11 passed in 1.77s**; unit/mock_contract; [command](reports/r3-stage-merge/golden-command.json), [output](reports/r3-stage-merge/golden.txt) |
| Initial affected pytest: incoming changed test modules plus residuals core/affected-focused/safety selections, Claude smoke, evidence closure, global/semantic modules | **2103 passed, 143 failed, 1 skipped, 1 warning in 547.98s**; unit/mock_contract; [command](reports/r3-stage-merge/affected-command.json), [output](reports/r3-stage-merge/affected.txt). Historical failed result retained; 141 environmental refusals and the two integration findings subsequently resolved by their focused reruns. |
| Environment-only recheck of exactly the 141 failed Claude nodes | **141 passed in 8.94s**; only child `ANTHROPIC_*` overrides removed, values never read/logged, process-global environment unchanged. Guard at `claude_client.py:89-91` refuses any such name before test-owned client construction. [command](reports/r3-stage-merge/environment-recheck-command.json), [output](reports/r3-stage-merge/environment-recheck.txt). No already-passing test replayed. |
| `python -m ruff format --check tests/unit/test_auto_reference_off_golden.py` | exact stdout: `1 file already formatted`; PASS |
| `python -m ruff check tests/unit/test_auto_reference_off_golden.py --no-cache` | `All checks passed!`; PASS |
| Scoped strict mypy on edited golden file | `Success: no issues found in 1 source file`; canonical pytest typing followed, unchanged `image_correction.*` and `test_correction_gate` imports skipped; explicit temporary configuration/command preserved |
| Initial ordinary mypy, then skip-all mypy | FAIL (3 unresolved/untyped imports, then 2 untyped pytest decorators); non-acceptance environment attempts preserved. Fixed search paths and skipped only project helper imports for the file-scoped check; no source changes. |
| `git diff --check -- <five conflict files>`; scoped Git status | PASS whitespace; five `UU` index entries and untracked report as expected; no staging/commit/push performed |
| PM disposition rerun: only the two failed nodes plus golden file | **13 passed in 18.37s**; unit/mock_contract; [command](reports/r3-stage-merge/disposition/tests-command.json), [output](reports/r3-stage-merge/disposition/tests.txt). No unrelated test or full suite rerun. |
| Approved authorization test Ruff format/check | Exact stdout `1 file already formatted`; `All checks passed!`; PASS |
| Strict mypy of the exact edited current-byte function | `Success: no issues found in 1 source file`; static-only AST-extracted function, typed stdlib imports, unchanged helper/runtime imports skipped; excerpt and configuration preserved. No claim of whole legacy-module typing. |
| Fixture/test/manifest/golden preservation | PASS; both fixture SHA-256 values, historical test source hash and golden file hash unchanged; old 209 inventory rows preserved exactly, one addition only. [receipt](reports/r3-stage-merge/disposition/preservation.json) |

### Exact child-environment filtering form for code freeze

The 141 inherited refusals were environmental, not merge defects. Historical command (from the worktree with the documented environment already set):

```powershell
& D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -s -B .tmp/r3-stage-merge/checks.py environment-recheck
```

Exact Python statements used before launching that command’s pytest subprocess:

```python
env = os.environ.copy()
# Required project source/temp/bytecode environment is set here by the runner.
for name in list(env):
    if name.startswith('ANTHROPIC_'):
        del env[name]
proc = subprocess.Popen(command, cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT)
```

Filtering examines variable **names only**; override values are never inspected/printed, and the parent/global environment is unchanged. For code freeze, use this filter before launching the PM’s chosen pytest argv through its existing slot limiter. Full original runner and exact 141-node argv remain in [checks.py.txt](reports/r3-stage-merge/checks.py.txt) and [environment-recheck-command.json](reports/r3-stage-merge/environment-recheck-command.json). This disposition’s [verify.py.txt](reports/r3-stage-merge/disposition/verify.py.txt) uses the same unconditional child filter; its tests command is recorded above.

### not_run

- Full suite / CI / canonical-root freeze: prohibited in this worktree and PM-owned.
- Native deferred precision/editor-process nodes (24 exact nodes from residuals `not-run.json`): PM canonical-root freeze; not selected here.
- Residuals’ eight and semantic task’s ten unchanged mutants: no runtime fix/changed mutation target; no redundant replay.
- Linux-native, GPU/model inference, provider/network, quality/performance and source/profile-bound evidence requalification: outside this brief; CPU fixtures/doubles do not qualify them.
- Runtime/helper mypy import graph: no runtime/API edited; this task checks the changed test file only with the documented import boundary.
- `test_correction_jobs.py:172` directory-link case: runtime skip because directory links are unavailable on this host; no Linux/other-host claim.
- Disposition follow-up: historical-refusal node and all other passing nodes/mutants not rerun as instructed; the historical test’s exact source and both fixtures were hash-verified unchanged. Whole legacy authorization-test module mypy not_run; strict verification covers the exact edited function only.

### Self-review coverage

| Dimension | Result |
|---|---|
| Textual completeness, ownership and historical entries | PASS; four docs retain parent entries/facts, continuation under semantic owner; no marker or whitespace issue |
| Digest identity and frozen BASE gates | PASS; all old parent pins independently reproduced; merged leaves attributed; 11 golden cases PASS |
| Silent source/config/test consistency | PASS in scoped integration checks after the two PM-approved test/inventory fixes; no runtime redesign applied |
| Configuration / retained literals | PASS in task scope; 22 profiles’ changed leaves preserved and configuration tests pass; no new runtime literals |
| Failure/edge paths, authorization, security, concurrency | scoped unit/contract selection completed; current authorization pin and closed inventory now pass; existing legacy refusal, cancellation, owner lease, structural verification and evidence-scope evidence retained |
| Environment validity | initial Claude evidence non-acceptance; exactly 141 nodes PASS with forbidden child SDK environment overrides removed |
| Lifecycle | all owned runner receipts report `descendants_remaining == 0`; no server/model/provider started by the agent; test-owned doubles/CPU fixtures only |
| Historical evidence / Git / PM scope | PASS; no `runs/`, authorization fixture, runtime source, profile, PM-owned task or Git metadata edits; only approved parser-inventory fixture row added |
| Live qualification / performance | not_run; unit/mock_contract evidence only |

## Handoff

- **Current status:** READY for PM review/staging. Both dispositions applied; exact requested rerun **13 PASS**, no remaining scoped failure. Live/release qualification is not claimed.
- **What was already done:** five conflicts resolved; all nine profile pins attributed and three BASE pins unchanged; 30 silent overlaps read; all 22 YAML profiles preserve parent leaves. Initial failed run and environmental rerun retained as historical evidence. Current-byte test restored and one inventory row added; two repaired nodes plus golden now pass. Both authorization fixtures, historical refusal test and golden file verified unchanged; Ruff and strict edited-function mypy PASS.
- **What the next agent must do:** PM independently reviews/stages/commits the resolved working tree and schedules the next branch merge; use the documented child filter for code freeze. This agent did not stage, commit or push.
- **What must not be repeated:** full suite, passing selections/unchanged mutants, unsafe timers, historical bytes or approved fixture rewritten, global credential environment exported, Git metadata/PM-file writes, CPU evidence promoted to live acceptance. Any Claude test subprocess must remove forbidden inherited SDK override names without inspecting their values.
- **Lessons learned:** no runtime repair attempted. Initial mypy discovery failures and inherited SDK override failures are preserved as failed evidence; their bounded, isolated corrections do not turn the initial runs green.

## Digest attribution

Both parent pins were independently reproduced using each parent’s exported `src/` and `configs/`; each child asserted its exact import origin. The merged identities use the same loader and `runtime_config_sha256`.

| Profile | Integration old | Semantic old | Merged new | Exact added/changed identity leaves |
|---|---|---|---|---|
| `configs/dev.yaml` | `f205260bc239b44dd7542cb7742b4a0d8e38121bd0c75494999f0eea7736a232` | `0bbde077bb9f1f9b4322ab2f30a64c3185ee0143510af53586dd615b4ecd93fc` | `2a78a4351dd76d4a2c2c6c948c8bf1ace52ab1d795750f91d7aa7fdeceac8fc6` | from integration: `correction.technical_verification.flux2-klein-images-edit.outside_support_mode` → `"off"`, `correction.technical_verification.qwen-image-images-edit.outside_support_mode` → `"off"`, `correction.technical_verification.sdxl-images-edit.outside_support_mode` → `"off"`, `policy.allow_global_edit` → `true`, `policy.preservation_mode` → `"semantic"`; from semantic: `claude.ledger.sqlite_accepted_risk` → `null`, `claude.ledger.sqlite_driver` → `"pysqlite3"`, `claude.ledger.sqlite_minimum_version` → `"3.51.3"`, `editor.local.allow_tf32` → `false`, `editor.local.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local.weights_variant` → `"fp16"`, `editor.local_services.flux2-klein.allow_tf32` → `false`, `editor.local_services.flux2-klein.artifact_manifest_sha256` → `null`, `editor.local_services.flux2-klein.weights_variant` → `null`, `editor.local_services.qwen-image-2048.allow_tf32` → `false`, `editor.local_services.qwen-image-2048.artifact_manifest_sha256` → `null`, `editor.local_services.qwen-image-2048.weights_variant` → `null`, `editor.local_services.qwen-image.allow_tf32` → `false`, `editor.local_services.qwen-image.artifact_manifest_sha256` → `null`, `editor.local_services.qwen-image.weights_variant` → `null`, `editor.local_services.sdxl.allow_tf32` → `false`, `editor.local_services.sdxl.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local_services.sdxl.weights_variant` → `"fp16"`, `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/linux-h200.yaml` | `6e111fe0f0d3d7f75c523730cea7a31f04734b6b60f8bf10d335a9cf50d6edf6` | `49678ab2a1335ca5945ebdb36e6b6f3d7cd000a2d42af7c44d4c657c298fc1c5` | `3355f42450706756d2a3437d03d4478935f99ec284879cd16b0efb038fec7c5f` | from integration: `correction.technical_verification.sdxl-images-edit.outside_support_mode` → `"off"`, `policy.allow_global_edit` → `true`, `policy.preservation_mode` → `"semantic"`; from semantic: `claude.ledger.sqlite_accepted_risk` → `null`, `claude.ledger.sqlite_driver` → `"pysqlite3"`, `claude.ledger.sqlite_minimum_version` → `"3.51.3"`, `editor.local.allow_tf32` → `false`, `editor.local.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local.weights_variant` → `"fp16"`, `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/services/correction.example.yaml` | `0d187d9bfe26c2a6465f3b2cb24d1ecb5af6e53eeb7e0557fd100c5facdd2ed0` | `0a681d3e9ea05bdbebcf668d208003b606ba28948e28d8f6b26b5029c0635add` | `310f25ed63bf25df339da1bea94c85a21b61286245c02a7dc225bc263dbd5c27` | from integration: `correction.technical_verification.editor-images-edit.outside_support_mode` → `"off"`, `policy.preservation_mode` → `"semantic"`; from semantic: `segmentation.allow_tf32` → `false` |
| `configs/external-vllm-omni-flux2-klein-9b.example.yaml` | `6c3708d9d6bf92ceaf2874ef39a9a71a86d6e56f67990616bc35435442618497` | `711b5842654c71f65ce56c2782c153edd82727a7d4ceee474dbe8e05ad4fdacb` | `25233b1d9bf4564bba4d6b621f25834c0594a181ae37a7a3ab47b7e8ae631dd3` | from integration: `correction.technical_verification.vllm-omni-flux2-klein-9b.outside_support_mode` → `"off"`; from semantic: `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/external-vllm-omni-flux2-klein.example.yaml` | `3e8a091833e10bb328f035c6ff4d51f412ec229be387b5c2e514523089a7c853` | `7063bc8d2bb7ce2a11b3ee9715cc3acca3f082b493df06515e24f22df3e06269` | `3d46a3de9d94da5f4f878bc296ae2972bfaea324098766018e8a24c5576262fe` | from integration: `correction.technical_verification.vllm-omni-flux2-klein.outside_support_mode` → `"off"`; from semantic: `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/r1-c06-three-route-evaluation.example.yaml` | `801cb931f0c817557cf438f9b2e12117401b504e06e5a36c9488ad22b21f3240` | `b3515dc543e53afca8bc0bad129619fd7606820bc632846579e95acc66de3e5a` | `6357c1ccbcf16ec936ab27e8d12a33915f4e3ea601f147f8b84341ab0d5aa6a7` | from integration: `correction.technical_verification.flux2-klein.outside_support_mode` → `"off"`, `correction.technical_verification.gemini-c06.outside_support_mode` → `"off"`, `correction.technical_verification.sdxl.outside_support_mode` → `"off"`; from semantic: `editor.local.allow_tf32` → `false`, `editor.local.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local.weights_variant` → `"fp16"`, `editor.local_services.flux2-klein.allow_tf32` → `false`, `editor.local_services.flux2-klein.artifact_manifest_sha256` → `null`, `editor.local_services.flux2-klein.weights_variant` → `null`, `editor.local_services.sdxl.allow_tf32` → `false`, `editor.local_services.sdxl.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local_services.sdxl.weights_variant` → `"fp16"`, `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/r1-gemini-planner-e2e.example.yaml` | `cb8998f6e35dd79c2a9249b01621ede0f0a8913012478a5e9a2788b3ca191df2` | `730494d3533d41003b8ab8dff6f5a983b9c71b6295ad2dc44236cc7aa6bef29c` | `27002a0536bb22e0697b2ccafa853a4f4efd7fbff4500d8153a327729bd2a2e3` | from integration: `correction.technical_verification.sdxl.outside_support_mode` → `"off"`; from semantic: `editor.local.allow_tf32` → `false`, `editor.local.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local.weights_variant` → `"fp16"`, `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/r1-private-flux-evaluation.example.yaml` | `4ff4f3640f15962a0335b5ac79417c6ded287117b0c75a809a07a248173d8cba` | `36bf8b2ba53ee405cfa5d5081eee371a6eee2df09a171cdca6c26c092eb99324` | `2749f51bb5e440b300358031fb61a458b3b714ab8238d8904174e77b64ab0943` | from integration: `correction.technical_verification.flux2-klein-images-edit.outside_support_mode` → `"off"`; from semantic: `editor.local.allow_tf32` → `false`, `editor.local.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local.weights_variant` → `"fp16"`, `editor.local_services.flux2-klein.allow_tf32` → `false`, `editor.local_services.flux2-klein.artifact_manifest_sha256` → `null`, `editor.local_services.flux2-klein.weights_variant` → `null`, `editor.local_services.sdxl.allow_tf32` → `false`, `editor.local_services.sdxl.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local_services.sdxl.weights_variant` → `"fp16"`, `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |
| `configs/r1-white-mug-e2e.example.yaml` | `1270d5f690d94ec0cbb922dd95661bb810853090d1dacd69cec4ca289e4db1ad` | `c4266882b601c21987eab7d43494ac0493263f57aa92ff192c36de3c09850a77` | `c681b18d656f051a067af26ecb48fd834d5a62be48e6c1f9c93341319820ba03` | from integration: `correction.technical_verification.sdxl.outside_support_mode` → `"off"`; from semantic: `editor.local.allow_tf32` → `false`, `editor.local.artifact_manifest_sha256` → `"df80762f069c13d6e6bab23f72f77934e4ac3554b98d2dc1d02495d3234017dd"`, `editor.local.weights_variant` → `"fp16"`, `knowledge.embedding.allow_tf32` → `false`, `segmentation.allow_tf32` → `false` |

Full old/new leaves: [digest-attribution.json](reports/r3-stage-merge/digest-attribution.json). “from integration” means the merged result compared with integration, adding semantic leaves; “from semantic” means compared with semantic, adding integration leaves. No unrelated identity leaf changed. The approved decision 202j authorization re-pin is a separate fixture identity; it is never silently rewritten by profile pin recomputation.

| Gate fixture | Both parents and merged SHA-256 | Result |
|---|---|---|
| `BASE_EDIT_BUNDLE` | `e4bdfdcb036e5655ee13e00ba231bda5d59714cd6ac529e91013e94910535820` | unchanged; golden execution PASS |
| `BASE_EDIT_OUTCOME` | `d7eaaf40ea66f8c2d3a6b70fd20dc0228fed9c4e2044440c2d52a61ed5e07812` | unchanged; golden execution PASS |
| `BASE_NO_OP_OUTCOME` | `b4984302cfcf74433c79f069776544a56ae7b457b4a2201ba3e45838a36e8dd0` | unchanged; golden execution PASS |

## Cleanup

Owned scratch deleted after all commands exited and each receipt proved zero descendants. Reclaimed **53,568,924 bytes**; retained **504,344 bytes** of cited reports/source-procedure transcripts under `tasks/reports/r3-stage-merge/`. No links/junctions traversed; no service, worker or runner left running. [Cleanup receipt](reports/r3-stage-merge/cleanup.json).

Disposition cleanup: removed owned scratch after all four commands exited with zero descendants; reclaimed **2,335,691 bytes**, retained **15,758 bytes** of small cited reports. [Receipt](reports/r3-stage-merge/disposition/cleanup.json). No running process, runtime/profile/authorization fixture edit or Git write.
