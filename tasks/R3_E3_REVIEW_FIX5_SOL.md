# R3-E3 fix 5 independent Sol delta review

**VERDICT: FAIL.** Reviewed 2026-10-08, round 2 of the fix-4 chain. Branch `r3-a2-digest-v2-20261007`; HEAD `8d2fd7f0966b4343c1ab6c47334a205a207c164a`. Reviewed only the ten paths in `a8a000542fba4df2b209113bd26e74b9362312ec..8d2fd7f0966b4343c1ab6c47334a205a207c164a`, their relevant callers, and the accepted F1/F2 classes. No runtime code or tracked tests changed; no commit or push.

F1 is fixed in the inspected consumption closure. F2's reported acquisition leaks are fixed, including the profile sibling, but its replacement-preservation invariant fails: cleanup can delete a foreign replacement after checking the old inode. This is reproduced data loss, not a missing test or a documentation objection. Nested cleanup also loses earlier secondary-error diagnostics; that P3 does not independently block acceptance.

## Scope, plan and research evidence

Read first: `tasks/R3_E3_REVIEW_FIX4_SOL.md` and the complete E3 fix 5 brief/handoff in `tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md:850`. Read applicable parent/worktree rules, README/design/contracts/prompts indexes, lessons digest and task template. Plan: inspect each changed runtime branch and its consumers, verify F1/F2 sibling classes and audit rows, run only focused CPU tests plus independent failure-boundary probes, report all findings together, then attempt policy-compliant owned-scratch cleanup. Central status/plan/snapshot and acceptance documentation remain PM-owned under decision 113.

Configuration impact of this review: none; only this report and ignored CPU probe/evidence files are written. The implementation affects existing input paths, internal byte transport, generated profile/hash evidence, and staged-file ownership. Its research-required section and both research tables are present. No new external model/provider integration or network research was required or performed.

| Question | Primary source/version | Form | Finding / class |
|---|---|---|---|
| Exact consumed buffers | Harness, config.py, cli.py, embedding_comparison.py at 8d2fd7f; eight branch input files | Raw | Initial config buffer must equal selected Git blob. Parent retains verified buffers; both child families reuse a verified effective-profile buffer. Source-verified and CPU contracts. |
| Manifest authority and ordinary configuration | tracked_inputs.py, both artifact readers, model_artifacts.py, host-service/composition callers at 8d2fd7f | Raw | Raw SHA checks remain on the parser buffer; approved semantic identity/closure is unchanged. Ordinary missing/null binding paths and parser validation remain intact. Source-verified and CPU contracts. |
| Failed generator entry and descriptor ownership | Installed Python 3.12.10 Lib/contextlib.py generator __enter__/__exit__, Lib/os.py fdopen implementation/signature; staging code and fault tests | Raw | The new guard surrounds acquisition and publication; ownership is recovered from the descriptor before close. Original acquisition defects no longer reproduce in tracked tests. Source-verified / experiment. |
| Replacement safety | directory_identity/no_links in b3_cluster_smoke.py; staged_input at 8d2fd7f | Raw | Path stat followed by pathname unlink is not one ownership-bound operation. Controlled replacement between them deletes a different real inode. Experiment. |
| Nested error aggregation | ExitStack use, staged_input:302 and failure_reason:157 | Raw | Outer cleanup assigns over existing secondary classes on the same first exception. Experiment. |
| Historical/mutant claims | E3 fix 5 handoff, tracked killing assertions | Summary plus raw tests | Reviewed selectors/targets, but reports/mutants.json is absent in both worktree/.tmp/e3fix5 and canonical .tmp/e3fix5. Historical outcomes and four kills remain author-reported, not independently hash-verified. No redundant historical/mutant replay. |

## Per-finding disposition

| Round-1 finding | Disposition | Evidence |
|---|---|---|
| F1 P2: consumed bytes differ from frozen bytes | **FIXED** within the current parent/both-child input closure | Initial dirty-then-restored comparison buffer refuses; all eight branch inputs are frozen; evidence/overlays/dataset parsing consume returned bytes. Snapshot tampering refuses. Both child profile-mutation controls preserve the verified parser buffer through bootstrap/composition. |
| F2 P2: failed staging entry leaks on close/write/interrupt | **Reported failures FIXED; class NOT ACCEPTED** | 78 step faults cover both manifest/profile kinds and OSError/KeyboardInterrupt/CancelledError. Collision and replacement-before-cleanup controls pass. New G1 shows the stronger replacement-preservation requirement still has a data-loss window. First-error identity passes; G2 concerns only secondary aggregation. |

## Findings

### G1 — P1 — Cleanup deletes a foreign replacement between identity check and unlink

**Location:** `scripts/r3_e3_compare_embeddings.py:285-293`, including the native-stat fallback at 287-288; shared consumer `variant_profile:194`. **Class:** filesystem ownership check/use race leading to deletion of an unowned file. **Evidence:** reproduced on Windows with real files and a labelled scheduling-boundary double; no external process, credential or service.

**Exact steps:** run the independent probe command below. `test_cleanup_check_use_deletes_replacement` is parametrized over manifest/profile, published/private-partial name, and success/KeyboardInterrupt body exit (eight cases). Each case:

1. Create a foreign file containing `foreign bytes must survive`, record its actual device/inode, and enter real staged_input or variant_profile.
2. Select the published path or its UUID partial. Wrap only directory_identity so that, during cleanup, it reads the real owned identity, unlinks that owned name, renames the foreign file into that name, verifies the foreign inode, and returns the already-read owned identity. This schedules replacement after the filesystem observation and before the caller's comparison/unlink.
3. Exit normally or raise the original KeyboardInterrupt object. The production comparison sees the old matching identity and calls owned.unlink on the replacement.

**Observed:** all eight cases delete the foreign inode; neither its former name nor replacement name exists. Successful bodies return without a cleanup refusal. Interrupt bodies preserve the interrupt but still delete the foreign file. The same operations work through both profile and manifest staging. Two positive controls replacing a final name *before* cleanup retain foreign bytes, demonstrating why the existing replacement tests miss this window.

**Expected:** a replacement file remains intact regardless of whether substitution occurs before the check or between the check and deletion. Cleanup acts only on an object it owns; uncertain deletion refuses/retains rather than guessing from a stale pathname observation.

**Why P1:** this violates the assignment's explicit preservation requirement and causes concrete foreign-file data loss. No corrupted manifest or model entry is needed. UUIDs and no-clobber publication do not protect the published path during teardown; the private name is observable while its parent directory is writable.

**Minimal fix:** redesign removal around an ownership-bound operation or an enforced exclusive namespace that excludes replacement throughout cleanup, with explicit platform adapters and refusal/retention when the invariant cannot be provided. Another stat/no_links check before pathname unlink only moves the race. Keep first-error precedence and attempt all other owners. Add tracked boundary regressions for both names and both staging consumers.

**Delta attribution / review miss:** the final-name stat/unlink race also exists at a8a0005 and was missed in round 1; it is explicitly a P1 review miss, permitted to block under decision 112 point 5. Fix 5 adds the private partial and routes the profile sibling through the new two-name cleanup loop, reproducing the same loss there. This is not an unchanged P2 promoted into a delta blocker. PM owns severity/attempt accounting; do not charge a review miss as an implementer-only new failure.

### G2 — P3 — Outer staging cleanup overwrites earlier secondary-error classes

**Location:** `scripts/r3_e3_compare_embeddings.py:302`; persisted through failure_reason:157-159. **Class:** nested cleanup diagnostic loss. **Evidence:** reproduced.

**Exact steps:** `test_nested_cleanup_diagnostics_are_overwritten` enters real outer and inner staged_input contexts through ExitStack, raises one KeyboardInterrupt object, and injects PermissionError on the inner published-name unlink and OSError on the outer published-name unlink. Private-partial removal remains real and succeeds.

**Observed:** both unlink failures occur in order `[PermissionError, OSError]`, both final names remain, and the original KeyboardInterrupt object survives. The final `cleanup_error_classes` contains only `[OSError]`; the inner PermissionError was overwritten.

**Expected:** preserve the first exception and append the ordered secondary classes across nested owners, yielding `[PermissionError, OSError]` rather than discarding the earlier cleanup refusal. **Minimal fix:** retain existing e3_cleanup_errors when attaching this context's classes, including the no-primary branch when its selected cleanup exception already carries nested metadata. Track one nested-owner regression. This is non-blocking diagnostic incompleteness; it does not replace the primary exception or itself authorize deletion.

## Coverage and sibling sweep

| Dimension / consumer | Inspected / executed evidence | Result |
|---|---|---|
| Comparison YAML -> settings/paths/effective configuration | Initial buffer vs commit; dirty/restored regression; parent freeze sentinel | F1 fixed; no dirty settings reach a variant |
| Qwen and Gemma base profiles | Branch SHA acquisition, run snapshots, byte overlay and base evidence | Same verified buffers; no mutable branch reread |
| Synthetic dataset | Parent manifest checks, evidence copy, every variant inference-time byte parser | Same verified bytes; semantic/count gates retained |
| Synthetic manifest | Byte JSON parser and SHA/count binding to the retained dataset bytes | Same verified buffer |
| Sanity dataset | Evidence copy and baseline inference-time byte parser | Same verified buffer |
| Both artifact manifests | Snapshot/staging hashes, both-family bootstrap raw/semantic/read-race tests; backend reader inspection | Approval/raw SHA gates unchanged; no model access |
| Both child families / effective profiles | Effective profile SHA, shared parser buffer, bootstrap, composition and environment controls | Passed, including path mutation after verified read |
| Doctor/bootstrap and ordinary callers | Optional config_bytes, size/YAML/schema/path gates, unsupported command refusal, lightweight child dependency tests | No new ignored argument or fallback found |
| Host-service-set/contracts/prompts | E3 host-service-set null overlay; generic admitted snapshots; Qwen code-owned/Gemma artifact-owned prompts | No additional tracked filesystem parser found; artifact prompt loading unchanged |
| Staging acquisition/publication | 13 stages x 3 error classes x 2 kinds; open/identity/fdopen/write/short-write/flush/close/link-before/link-after/body | Original F2 failures fixed; no-clobber publication and first-error controls pass |
| Pre-existing and replaced names | Existing collision tests; both-kind replacement-before-cleanup controls; eight replacement-after-check probes | Ordinary controls pass; G1 data loss blocks class acceptance |
| All-owner unwind / nested errors | Child/parent failure paths and stream/raw-close controls; direct two-owner unlink fault | Primary preserved; G2 drops earlier diagnostic |
| Paths/platform/secrets | Existing unsafe-path properties, real eight-input Git check, real Windows junction control, containment code | Focused controls pass; no real secrets opened; no Linux inference implied |
| Configuration/docs/tests/literals | Entire ten-path diff and handoff audit; targeted regression helpers | No hidden deployment default, dependency change or unclassified operational choice found; replacement/diagnostic claims need correction |
| Git/evidence/provenance | Exact commit diff; source-origin assertions in collection and child helpers; diff --check | Scope clean; author execution reports unavailable; no historical evidence rebound |

## Row-by-row configuration audit

The handoff's full audit is present at tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md:928. Each affected row was checked against implementation and its named tests. No new YAML option, model, provider, resource/default choice or approved artifact content is introduced. Literal classes below classify the individual retained values, not an entire service as one category.

| Changed value / behavior | Configuration source / validation | Profile/example | Override/failure coverage | Literal class / assessment |
|---|---|---|---|---|
| Comparison YAML, source_root | --config, ComparisonConfig.source_root; root/path checks and initial SHA equality | r3-e3.example.yaml | parsed_config_restored; branch_changes_after_freeze | Paths configurable; equality safety-bound. Pass |
| dataset bytes | ComparisonConfig.dataset; snapshot SHA plus Record/Query/id/target/split validation | E3 profile | frozen_snapshot_consumers; successful byte-loader variant | Path configurable; N059 counts artifact-bound. Pass |
| dataset_manifest | ComparisonConfig.dataset_manifest; retained-buffer JSON/SHA/count checks | E3 profile | snapshot tampering; real dataset/manifest buffer check | Path configurable; hash artifact-bound. Pass |
| sanity_dataset | ComparisonConfig.sanity_dataset; retained-buffer JSONL validation | E3 profile | frozen_snapshot_consumers; baseline byte-loader variant | Configurable. Pass |
| Both base profiles | ComparisonConfig.backends[].profile; branch containment/SHA before overlay | Two service examples | missing/canonical-profile refusal; eight-input freeze | Paths configurable; equality safety-bound. Pass |
| Both effective child profiles | Generated config_path / profile-sha256.json; path match, SHA and same-buffer parser | Generated configs/evaluation/*.local.yaml | Both-family path-mutation and binding refusal | Path configurable; evidence keys protocol-bound; equality safety-bound. Pass |
| Internal config_bytes/frozen_inputs transport | config.py, CLI doctor/bootstrap, harness; all existing size/YAML/schema/path gates; unsupported CLI commands refuse | Existing loader calls | Both profiles, both commands, size/YAML/schema/refusal tests | Byte-authority invariant safety-bound; None API sentinel protocol-bound. Pass |
| Approved manifest path/SHA/identity | knowledge.embedding.manifest_binding; existing managed-only grammar/raw SHA/approved closure | Both service examples and E3 overlay | Both-family no-fallback/raw/semantic/read-race tests | Path configurable; SHA/approved identity artifact-bound. Pass |
| Snapshot path/hash metadata | Configured output_parent; run/inputs safe relative paths, no-links, verify-return same bytes | E3 profile | frozen_snapshot_consumers; snapshot_tampering; Git control | Keys/filenames protocol-bound; hashes artifact-bound; checks safety-bound. Pass |
| Staged profile/manifest publication | Existing configs/evaluation names; private partial, exclusive descriptor, 0o600, os.link no-clobber | Generated files | 78 fault cases; both collisions and profile evidence failure | Names/suffix protocol-bound; permissions/exclusivity/UUID ownership safety-bound. Original entry failure fixed |
| Cleanup ownership / diagnostics | Parent/child evidence; two-name identity/unlink and e3_cleanup_errors | Existing failure.json | First-error, replacement and nested probes | Ownership safety-bound: FAIL G1. cleanup_error_classes key protocol-bound: P3 G2 |
| Family/variant/task/format/provider/endpoints | Existing knowledge.embedding/model_setup/backend schema unchanged | Both service examples | Selected configuration/bootstrap/profile controls plus source inspection | Configurable; approved identities artifact-bound. No changed deployment value |
| Topology/dtype/RAM/VRAM/workers/concurrency/batch | Existing ComparisonConfig/embedding validators and overlay unchanged | E3 and service profiles | Overlay/child/profile controls | Configurable. No changed deployment value |
| Geometry/steps/guidance/strength/token budget/seed/retry/deadline | Editing geometry not applicable; existing embedding/comparison settings unchanged | Same profiles | Comparison/overlay controls | Configurable. No new literal/default |
| Cache/temp/output/interpreters | Existing configurable paths and containment/environment rules | E3 and service profiles | Parent/variant/environment controls | Paths configurable; containment safety-bound. No hidden platform path |
| Fault/Git/stream/backend/fixture literals | Labelled tests only | Synthetic CPU fixtures | Focused tests and independent probes | Test-only. No live inference claim |

## Commands, outcomes and not_run

Canonical read-only interpreter: Python 3.12.10, `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; pip 25.0.1 from that environment. Source origin passed in focused collection, the standalone probe and fresh child helpers. All pytest basetemps and TEMP/TMP were below this worktree/.tmp/review-e3fix5, at most two workers. No installation, lint/mypy replay or network/model/provider operation.

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$scratch = Join-Path $PWD.Path '.tmp/review-e3fix5'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = ($PWD.Path + '/src') -replace '\\','/'
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:TEMP = "$scratch/temp"
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = "$scratch/hypothesis"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_DATASETS_OFFLINE = '1'
& $python -m pip --version
& $python -m pytest tests/unit/test_e3_fix5.py tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py tests/unit/test_cli_dependency_profiles.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix5/pytest-cache -n 2 --basetemp=.tmp/review-e3fix5/selection -q
& $python -m pytest .tmp/review-e3fix5/test_review_probes.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix5/pytest-cache -n 0 --basetemp=.tmp/review-e3fix5/probes -q -s
git diff --check a8a0005..8d2fd7f
```

| Check | Actual outcome / retained evidence |
|---|---|
| Focused five-module selection | **312 passed**, no skips, 21.76 s; .tmp/review-e3fix5/reports/selection.txt |
| Independent probe selection | **12 passed**, 2.12 s; reports/probes.txt and test_review_probes.py. Eight assert G1's wrong deletion; one asserts G2's lost diagnostic; three are origin/retention controls. Passing defect probes are not acceptance evidence. |
| Delta hygiene | git diff --check passed; branch/HEAD unchanged |
| Own mutants | 0. Direct boundary probes were sufficient; no runtime/test mutation |
| Author historical/mutant evidence | Reports absent at both explicit locations checked; claims not independently verified |

**not_run:** full suite, broad unrelated embedding suites, old reviewer probes superseded by tracked tests, historical replay, unchanged author mutants, Ruff/mypy/Flake8 (no concrete suspicion), Linux/Ubuntu/CI, live listeners, actual CPU/GPU inference, model/artifact loads/downloads, provider/network calls, real credentials, quality/performance/VRAM acceptance, default adoption, commit/push. Source-verified Linux semantics are not a Linux live result. A separate unchanged project_tmp fixture writes into shared worktree/.tmp/tests; those unregistered shared paths were not deleted or assigned ownership by timestamp.

## Cleanup and repository state

An initial read-only inventory refused a protected child before any deletion. The subsequent no-follow inventory skipped protected names/reparse entries before traversal and recorded 400 visible files / 1,323,636 visible bytes across the five registered scratch targets, excluding 183 protected-name or linked entries. These are lower-bound metadata totals, not a complete scratch-size claim; no protected contents were opened. Fixture basetemps selection and probes were retained conservatively because they contain protected names. The three eligible targets were pytest-cache, hypothesis and temp. Exact targets and exclusions are recorded in .tmp/review-e3fix5/reports/cleanup-inventory.json.

Automatic approval review rejected the single native PowerShell Remove-Item -LiteralPath -Recurse attempt for those eligible targets as **blocked by policy**, before process creation. No deletion ran; no retry, alternate method or escalation: **0 bytes reclaimed**. All review scratch remains under .tmp/review-e3fix5, including the small cited logs, inventory and probe source. Shared .tmp/tests, prior scratch, canonical models/environments/runs/ledgers and real .secrets were not inspected or deleted by cleanup.

Final Git status: only ?? tasks/R3_E3_REVIEW_FIX5_SOL.md; index empty; branch and HEAD unchanged. Runtime code and tracked tests remain at 8d2fd7f. All owned pytest sessions completed; no server was started. No commit or push.

## Handoff

- **Current status:** REVIEWING; FAIL. F1 fixed, original F2 entry failures fixed, but reproduced P1 replacement data loss blocks acceptance. G2 P3 is non-blocking.
- **What was already done:** One ten-path delta review and full F1/F2 sibling/audit pass; 312 focused CPU passes; 12 independent probe cases, including eight data-loss reproductions and one nested-diagnostic reproduction. No runtime/test edits or publication.
- **What the next agent must do:** PM triages G1 and its round-1 review-miss attribution, records G2, and decides the round-2 redesign under decision 130. State an ownership-bound deletion invariant and require both staging kinds/names/boundaries as tracked tests. Do not accept a repeated stat check as an atomic deletion guarantee. Integration/live acceptance stays PM-owned.
- **What must not be repeated:** No third routine review round in this chain, broad checks, historical/mutant replay, source/credential/network widening, main-file workaround, evidence rebinding, cleanup-policy bypass, shared-tree time-based deletion, or reviewer commit/push. Preserve protected runs and pre-existing files.

VERDICT: FAIL

