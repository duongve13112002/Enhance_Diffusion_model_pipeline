# R3-E3 fix 4 independent Sol review

Reviewed on 2026-10-08. Branch: `r3-a2-digest-v2-20261007`; HEAD: `3c70601334c741ea06d365db596ebd3dcbf66027`. Scope: all 18 paths in `6a79df8..3c70601`. This reviewer did not implement the delta. No runtime implementation, main tracked file, approved manifest content, dependency or environment was changed. No commit or push.

The missing branch-manifest problem is addressed, and raw/semantic artifact verification remains mandatory. Acceptance fails on two reproduced classes: consumed bytes can differ from the frozen input, and failed context entry can leak an owned staged manifest. These are wrong results, not style findings.

## Research and review scope

The E3 fix 4 brief, research table, configuration impact, implementation plan, input sweep, audit and completion claims were read first. README, docs/README, contracts/README, prompts/README, task template, lessons and applicable parent/worktree rules were inspected. No new external integration claim requires browsing; network work was excluded by the assignment.

| Question | Primary evidence/version | Form | Result / evidence class |
|---|---|---|---|
| Frozen bytes and consumers | Full harness delta and current run, run_variant, _child; tracked_inputs.py at 3c70601 | raw | Git binds initial file reads, but several consumers use different reads. Source-verified; F1 reproduced. |
| Manifest approval | Both family artifact modules; model_artifacts.py; approved manifest constants at 6a79df8 and 3c70601 | raw | Staged raw hash and approved semantic identity/file closure are both enforced. No relaxation found. Source-verified and CPU contracts. |
| Profile wiring and ordinary startup | config.py, knowledge_runtime.py, managed_embeddings.py, embedding_server.py, CLI, both backend modules and host_service_set.py at 3c70601 | raw | Binding propagates to managed settings; null/absence preserves ordinary family path; external use refuses. Host-service inventory is nulled by E3 overlay. Source-verified and CPU contracts. |
| Ownership and failure entry | staged_input, variant_profile, ExitStack, owned_process, directory_identity/no_links at 3c70601 | raw | Body exits clean; acquisition/close failures are outside the cleanup guard. Source-verified and labelled failing-stream/interrupt experiments. |
| Author mutant evidence | Task handoff historical/M1/M2/M3 table | summary | Selectors and claimed outcomes were sampled against regression source. Cited reports/mutants-verified.json was absent in both this worktree and the canonical .tmp/e3fix4 location. Historical execution and author kills are author-reported, not independently verified. |

## Findings

### F1 — P2 — Consumed config/profile/dataset bytes are not the bytes bound to the frozen commit

**Location:** `scripts/r3_e3_compare_embeddings.py:1219`, `:1251`, `:975`, `:979`, `:1267`, `:1085`, `:1103`; binding reader at `src/image_correction/tracked_inputs.py:52` returns verified bytes, but the consumers discard or bypass them.

**Bug class:** check/use mismatch in immutable evidence binding. **Root cause:** `run` parses comparison YAML and derives settings/paths before the commit binding is established. `tracked_inputs` then reads and validates the current file, without comparing those bytes with the earlier parsed buffer. Profiles are copied/read separately before a later check; dataset evidence copies and inference-time dataset parsing also reread mutable branch paths. A later hash check does not certify an earlier or subsequent parser buffer.

**Reproduction (CPU, labelled Git and variant-entry boundaries):** `.tmp/review-e3fix4/test_review_probes.py::test_parsed_config_can_differ_from_frozen_config` builds a branch-shaped fixture with committed-surrogate `query_limit: 296`, writes `297` to the selected YAML, and calls real `run`. The Git rev-parse double restores the committed bytes after YAML parsing and before `tracked_inputs`. Git show returns the committed-surrogate bytes for every required input. The real closure checks and manifest staging succeed. A variant-entry sentinel records the settings and stops before compute.

**Observed:** variant entry receives `query_limit == 297`; `tracked-inputs.json` binds the config bytes declaring `296`. No setup refusal occurs. The staged manifests are cleaned after the sentinel abort. The test explicitly asserts this wrong outcome, so its passing result proves the finding, not acceptance.

**Expected:** consume the exact committed buffer declaring `296`, or fail before variant/model entry with `configs/evaluation/r3-e3.example.yaml` as the mismatched input. Restoring the file must not make already-parsed dirty settings valid.

**Why it matters:** run configuration and evidence can claim different budgets, instructions, interpreter paths or other operational settings. Later dataset changes can yield scores from data other than the recorded frozen dataset. The user required the class to fail before model loading; checking the branch at isolated checkpoints is insufficient.

**Minimal fix:** retain and bind the exact initial config bytes used for parsing, and refuse if their hash differs from the selected commit; alternatively reparse a verified immutable buffer and recompute its paths. Read each profile through its frozen binding and stage precisely the returned bytes. Freeze dataset/manifest/sanity buffers before any model entry; parse and evaluate those immutable buffers or validated run-owned snapshots. Do not reopen mutable branch paths for evidence copies or evaluation. Preserve semantic dataset checks and manifest approval.

**Sibling sweep:**

| Consumer | Result | Proof class |
|---|---|---|
| Comparison YAML -> cfg/paths/configuration.json | Dirty parsed value admitted when file is restored before freeze | Reproduced |
| Both service profiles -> base profile -> overlay | Read at 975/978; independent source check at 979 can observe restored bytes while overlay retains dirty bytes | Reasoned, full code path |
| Synthetic dataset and its manifest | Initial check at 1265, independent copy at 1267; dataset reread at 1085 after the first embedding/model request | Reasoned, full code path |
| Sanity dataset | Initially bound/copied, later reread at 1103 after model entry, with no hash check on that parser buffer | Reasoned, full code path |
| Both artifact manifests | Initial stage uses binding.read's returned bytes; parser checks expected raw SHA on the same raw_bytes at model_artifacts.py:381 | Covered, no equivalent parser-buffer defect found |
| Future contract/prompt inputs | Generic closure validates files, but does not itself supply immutable parser buffers to future consumers | Must adopt the same fix, no current tracked contract/prompt consumer found |

### F2 — P2 — Staged-input acquisition/close failures escape cleanup

**Location:** `scripts/r3_e3_compare_embeddings.py:246-255`, especially cleanup beginning only at `:255` and the unguarded `stream.close()` at `:251`.

**Bug class:** ownership registered after fallible acquisition. **Root cause:** cleanup for the normal lifetime begins after exiting the buffered-file context. Exceptions in identity acquisition or buffered flush/close prevent the generator from yielding, so ExitStack cannot register its exit handler. The write-error handler also attempts close before unlink; a second close error prevents cleanup and replaces the original failure.

**Reproduction:** `test_close_failure_leaves_staged_input` wraps only the real exclusively-created file stream. write succeeds; __exit__ closes the real stream and raises an OSError simulating buffered flush/close failure. `staged_input` entry raises, but `configs/evaluation/close-failure.local.json` still exists with the manifest bytes. `test_staged_entry_failure_siblings` separately reproduces a write error followed by a close error, and KeyboardInterrupt from the identity operation after exclusive creation. Both leave their owned file behind. All filesystem effects stay in this review's basetemp.

**Observed:** three supported failure/interrupt paths leak the newly created manifest. **Expected:** no owned staged file remains after any of these exits; teardown should preserve the original failure while reporting cleanup problems deterministically.

**Why it matters:** both actual manifests are only 2,400/2,990 bytes, so normal buffered writes can defer I/O failure until close. Disk/quota/I/O failures and interrupts are real acquisition paths. In `tracked_inputs`, first-stage failure leaks that file; second-stage failure unwinds the first manifest but leaks the second. The five body-exit tests cannot exercise a context that never successfully entered.

**Minimal fix:** cover identity acquisition, write, flush and close with one ownership-aware cleanup guard established during exclusive acquisition, before these operations can fail. Obtain ownership from the opened handle where possible; do not delete replacements or pre-existing files. A failed close must not prevent attempting owned-file removal, and must not mask the first error.

**Sibling sweep:** normal success, body exception, timeout, KeyboardInterrupt, cancellation and child-crash unwind are covered by existing tests; new entry-close/write-close/identity-interrupt probes reproduce the missing class. Existing variant_profile has the analogous pre-yield write/close pattern at 195-204; that code predates this delta and is a sibling to fix with the class, not a separately introduced regression. Existing-file collision is independently reproduced as safe: xb refuses and leaves the existing bytes intact. Identity replacement is intentionally retained rather than deleted, per the ownership invariant; that is not a leak of a still-owned file.

## Coverage and input inventory

| Dimension / input class | Reviewed coverage | Outcome |
|---|---|---|
| Selected comparison YAML | Parsing, root/path validation, Git freeze, config evidence, diagnostics | F1 |
| Qwen and Gemma base/effective profiles | Branch ownership, copy/overlay, doctor, child loading and manifest equality | F1 check/use gap; binding field otherwise propagated |
| Synthetic dataset, manifest, sanity dataset | All parent reads, evidence copies, count/semantic checks and evaluation reads | F1 sibling gaps |
| Two approved artifact manifests | Fixed original identity; staged path; exact raw SHA; semantic hash/roles/coverage; bootstrap and backend reuse | Pass within tested scope |
| Snapshot internal prompts, pooling, modules, tokenizer/config/weights and installed marker | Both verifiers/backend call paths; source-verified snapshot approval and bounded Gemma JSON reads | Untracked runtime artifacts remain separately artifact-bound; no model files inspected or loaded |
| contracts/** and prompts/** | Embedding-only parent/child/config/composition/host-service closure | No current tracked filesystem read found; code-owned Qwen instruction and snapshot-owned Gemma prompts are correctly distinguished |
| Other service profiles/manifests and host-service-set files | Selected embedding profiles; E3 overlay sets host_service_set null | Not consumed in this closure; no extra missing inventory row found |
| Python source and harness | Import-origin checks, source.json raw hash freeze and child recheck | Existing mechanism unchanged; fingerprints working-tree source, not clean Git blobs. No new clean-source/commit equivalence is claimed here; retain the PM's source-cleanliness gate. |
| Git authority, untracked/missing/dirty files | Production passes recorded commit; tracked regressions; independent real git show + binding.read for all eight actual non-code branch inputs | Pass for ordinary Git/working-tree inputs; no subprocess output is treated as proof without byte equality. Hostile Git executable/environment/object replacement is not independently qualified. |
| Pre-existing run-root/main file collision | Exclusive xb, no-links/containment, identity retention; independent existing-file surrogate | No overwrite/delete defect reproduced |
| Paths | Property exploration plus explicit absolute/drive/backslash/../case/ADS/repeated-slash/credential forms; real Windows junction rejection | Pass for static paths; three symlink-dependent suite cases skipped for host privilege. Concurrent adversarial namespace replacement is not live-qualified. |
| Success/failure/timeout/interrupt/cancel/child crash and teardown | Parent ExitStack ordering after child ownership; seven labelled run_variant cases and five closure-body exits | Normal body exits pass; F2 acquisition gaps |
| Ordinary service startup | Both artifact families, config/runtime assembly, managed backends, CLI/dependency profiles; absent/null and managed-only override | No additional startup regression found; no live qualification claimed |
| Secret-free diagnostics / stable CLI contract | Both families, missing/mismatch/semantic/read-race cases, payload suppression and typed relative-path grammar | stdout status/reason keys and exit 2 preserved; no arbitrary exception text or absolute user path in new bootstrap stderr detail found. Existing E3 traceback frames remain outside that new stderr contract. |
| Tests/research/config/docs/literals | All changed tests and brief tables; no dependencies added, no eager optional SDK regression | Tests miss F1/F2; audit claims need correction as below |

The non-code input sweep names all eight current files: the comparison YAML, two service YAMLs, synthetic JSONL, its manifest JSON, sanity JSONL, and the two approved artifact JSONs. Inventory completeness does not establish exact consumed-byte binding: F1 falsifies that part of the table.

## Configuration impact and row-by-row audit

This is a read-only runtime review plus a report; it introduces no operational setting. The delta's configuration impact is the optional `knowledge.embedding.manifest_binding` in KnowledgeEmbeddingSettings/ManagedEmbeddingSettings, selected E3/service examples and both family readers. Existing model/resource/timeout choices remain unchanged.

| Changed value / behavior | Validation and profile evidence | Override / failure coverage | Literal class | Assessment |
|---|---|---|---|---|
| manifest_binding.path | Closed project-relative grammar, managed-only configs root; both examples explicitly null; generated profiles override | profile_binding_schema_and_runtime_assembly; both-family custom-manifest/missing/no-fallback | configurable | Pass |
| manifest_binding.sha256 | Lowercase 64-hex; settings assembly; raw parser SHA equality | missing_hash, mismatch and both-family read_race | artifact-bound; grammar protocol-bound | Pass |
| Missing/null compatibility | Only ordinary approved family path; E3 child requires frozen binding | ordinary_missing, child profile_binding, artifact suites | artifact-bound | Pass |
| Approved family/model/revision/file closure | Existing immutable semantic hashes and validators unchanged | semantic mismatch and both artifact suites | artifact-bound | Pass |
| Comparison config and profile path binding | Existing configured paths plus Git-selected closure | parent missing/changed/canonical-profile; independent dirty parsed config | configurable; invariant safety-bound | FAIL F1 |
| Dataset/manifest/sanity exact bytes | Configured paths and frozen hashes, but mutable-path parser/copy reads remain | initial missing dataset covered; later consumer path reviewed | configurable; hashes artifact-bound | FAIL F1 |
| Frozen commit/provenance | rev-parse once; git show explicitly uses that commit; source.json/tracked-inputs keys | immutable argument assertion; independent eight-input real Git check | artifact-bound; keys protocol-bound | Initial binding passes; does not certify discarded parser buffers |
| Staged manifest name/location and lifetime | configs/evaluation admission, exclusive creation, no links, inode/device ownership, ExitStack | collision, body exits, child lifecycle; three independent failed-entry probes | protocol-bound name; ownership safety-bound | FAIL F2 |
| Setup status/exit/stdout/stderr | Existing failed/embedding_artifact_setup/2; only class/path detail; class bound 128 and chain bound 16 | both-family failures; arbitrary payload; initial config diagnostic tests | protocol-bound keys/status; disclosure bounds safety-bound | Pass |
| Devices/dtype/RAM/VRAM/workers/concurrency/batching | Existing validators and profiles | full embedding/Gemma/managed/runtime selection | configurable, unchanged | No delta regression found |
| Geometry/steps/guidance/strength; token/image limits, seeds/retries/deadlines | Editing-only values not applicable; existing embedding/calibration profile choices unchanged | comparison/embedding suites | configurable, unchanged | No new hidden material default found |
| Model/cache/temp/output roots and lifecycle | Existing containment and overlays; no weights moved | runtime, artifact and labelled cleanup suites | configurable, unchanged; containment safety-bound | F2 affects new staged-file lifecycle |
| Fixture/CPU sentinel/Git/stream/server/HTTP values | Labelled tests, never runtime defaults | reviewed changed test/helper files and independent probes | test-only | Pass |

All new literal categories were accounted for. No ignored binding setting or unclassified deployment/resource literal was found. The task's blanket claims that consumed branch inputs and every staged-file exit are covered must be revised; this is implementation failure in F1/F2, not merely missing audit prose.

## Commands and results

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; pip `25.0.1`. Worktree import origin was asserted during E3 collection, dependency-profile children and a standalone file probe. An initial inline PowerShell -c origin command failed because nested quotes were stripped (NameError); it is not counted as evidence. The file probe subsequently passed. Runtime source and tracked files were not edited.

Every pytest invocation used PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1, forward-slash PYTHONPATH and matching `-o pythonpath`, CUDA_VISIBLE_DEVICES=-1, TEMP/TMP and Hypothesis storage under `.tmp/review-e3fix4`, at most two workers, and a separate basetemp below that root.

```powershell
$python = 'D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = ($PWD.Path + '/src') -replace '\\','/'
$env:TEMP = $PWD.Path + '/.tmp/review-e3fix4/temp'
$env:TMP = $env:TEMP
$env:HYPOTHESIS_STORAGE_DIRECTORY = $PWD.Path + '/.tmp/review-e3fix4/hypothesis'
$env:CUDA_VISIBLE_DEVICES = '-1'
& $python .tmp/review-e3fix4/origin_probe.py
& $python -m pytest tests/unit/test_e3_tracked_inputs.py tests/unit/test_embedding_comparison.py tests/unit/test_embedding_comparison_child.py tests/unit/test_cli_dependency_profiles.py tests/unit/test_embedding_gemma2_artifacts.py tests/unit/test_qwen_embedding_artifacts.py tests/unit/test_embedding_gemma2_config.py tests/unit/test_embedding_gemma2_backend.py tests/unit/test_embedding_gemma2_runtime.py tests/unit/test_managed_embeddings.py tests/unit/test_knowledge_runtime.py tests/unit/test_model_artifacts.py tests/unit/test_cli.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix4/pytest-cache -n 2 --basetemp=.tmp/review-e3fix4/basetemp --hypothesis-profile=explore -q
$moreTests = @(rg --files tests/unit | Where-Object { $_ -match 'embedding|gemma' -and $_ -notmatch 'test_embedding_comparison|test_embedding_gemma2_artifacts|test_qwen_embedding_artifacts|test_embedding_gemma2_config|test_embedding_gemma2_backend|test_embedding_gemma2_runtime|test_managed_embeddings' })
& $python -m pytest @moreTests -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix4/pytest-cache -n 2 --basetemp=.tmp/review-e3fix4/additional --hypothesis-profile=explore -q
& $python -m pytest .tmp/review-e3fix4/test_review_probes.py -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix4/pytest-cache -n 0 --basetemp=.tmp/review-e3fix4/probes -q
& $python -m pytest .tmp/review-e3fix4/test_review_probes.py -k 'siblings or unsafe or junction' -o pythonpath=$env:PYTHONPATH -o cache_dir=.tmp/review-e3fix4/pytest-cache -n 0 --basetemp=.tmp/review-e3fix4/sibling-probes -q
# Read-only delta hygiene, no lint/mypy replay:
git diff --check 6a79df8..3c70601
```

| Check / retained evidence | Actual result |
|---|---|
| First 13-module selection; `.tmp/review-e3fix4/tests.log` | 538 passed, 4 skipped, 43.21 s |
| Remaining embedding/Gemma selection; `additional-tests.log` | 318 passed, 26.25 s; two Starlette deprecation warnings |
| Initial independent probes; `probes.log` | 5 passed, 2.68 s: origin, eight real Git bindings, collision protection and two wrong-result reproductions |
| Added sibling/path/junction probes; `sibling-probes.log` | 12 passed, 5 deselected, 1.98 s; initial five were not replayed |
| git diff --check delta | Pass |

Total: **856 suite tests passed, four skipped; 17 independent probe cases passed**. The passing finding probes assert that the defect occurs. Skips: one Gemma Transformers 5.19.0 parity test unavailable in canonical environment; three symlink privilege cases. Real junction rejection was exercised independently without elevation. No actual inference/service/network/GPU claim follows from these results.

**not_run:** live E3 run, model loading/inference, GPU/VRAM/ports/provider/network/download/install/real credentials, isolated Gemma live parity, Linux/Ubuntu and CI/full repository suite, lint/mypy (no concrete suspicion), historical base replay and author mutant executions (reports unavailable; no redundant replay), performance/quality/default adoption, commit/push. **Own source mutants: 0**; direct failure/input probes expose the missing cases without modifying runtime source or replaying the author's three targets.

## Cleanup and repository state

Automatic approval review rejected the one native PowerShell cleanup command for this review's owned `.tmp/review-e3fix4` as **blocked by policy**. The command included path-containment checks, link refusal and intended report retention, but was rejected before execution; no files were copied or deleted by it. No retry, alternate deletion method or escalation was attempted. **0 bytes reclaimed; 2,044,759 visible bytes in 605 files remain**, measured read-only while excluding credential directories and reparse points before traversal (zero excluded entries found). The retained probe source and logs above are present in that owned scratch root.

A separate existing `project_tmp` fixture at tests/conftest.py:192 writes per-test directories under shared `.tmp/tests` despite the requested basetemp. Those paths were not recorded individually at creation; they are not included in the measured review-root total and were not deleted by a time-based or broad shared-tree cleanup. This is a test-output isolation limitation, not proof that shared scratch belongs to this reviewer. Real `.secrets`, models, environments, main tracked inputs, prior E3 evidence and other reviewers' scratch were not inspected or altered. Tests used only labelled test-owned dummy credentials. Both owned pytest sessions completed; no live child/service was started by the reviewer.

Git initially clean at 3c70601. The sole intended tracked-workspace change is this review report; review scratch is ignored. No commit/push.

## Handoff

- **Current status:** REVIEWING; fix 4 is not ready for acceptance. Two reproduced P2 classes block the stated PM gate.
- **What was already done:** Complete 18-path delta review; code/caller/input/ordinary-startup/security/lifecycle/configuration sweep; 856 passing CPU suite cases plus four honest skips; 17 direct probes; no runtime patch or live operation.
- **What the next agent must do:** PM triages F1/F2 together, assigns one class-wide repair with immutable consumed buffers and acquisition cleanup, adds tracked regressions for the missing cases and updates the audit/claims. Review the resulting delta before any canonical live attempt. Resolve or retain policy-blocked owned scratch explicitly.
- **What must not be repeated:** No live retry, main-file manifest copy, permissive verification, run-root fallback, source/credential/dependency widening, historical evidence rebinding, broad lint/mypy/full-suite/mutant replay, cleanup-policy bypass or deletion of shared .tmp/tests by timestamp. Do not count the finding probes as passing acceptance tests.

VERDICT: FAIL
