> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-STORE-1: content-addressed artifact publish race

## Task brief

- **Task name:** R3-STORE-1, the content-addressed artifact publish race in `CorrectionJobStore.add_artifact`.
- **Responsible role:** Developer (implementer).
- **Task difficulty and assigned model:** hard and high-risk (evidence-store integrity and concurrency in evidence-hashed shared code). Claude Code, Opus 5.5 (`claude-opus-5-5`), `.claude/agents/opus-implementer-xhigh.md`. Claude-only ladder, tier 3, attempt 1 of 4.
- **Reasoning effort and reason:** xhigh, set by the agent definition; a mistake can silently break qualified routes or their bound evidence.
- **Preloaded skills:** `config-audit`, `gpu-live-run` (loaded by the definition; no live GPU work in this task), `handoff-report`.
- **Objective:** publishing a content-addressed blob is a no-clobber operation. A writer that loses the race to an identical-digest winner treats the target as existing: it verifies the containment and the content digest, and never accepts different bytes.
- **Current status:** CI run 37556172005 (push `4dda173`) failed `tests/unit/test_support_preview_operator.py::test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton` on Ubuntu with `CorrectionJobStoreError("correction artifact integrity validation failed")` raised at `correction_jobs.py:1263` (post-publish `_read_stable_artifact` with `expected_identity=staging_identity`).
- **What was already done:** PM diagnosis (reasoned, `tasks/STATUS.md` entry "CI run 37556172005"): `add_artifact` checks `target.exists()` and then calls `os.replace(staging, target)`; the pair is not atomic.
- **Scope and affected files:** `src/image_correction/correction_jobs.py` (`add_artifact`), plus every sibling publish site with the same race: `flux2_private_http.py:2213`, `knowledge_production.py:1647`, `llama_build.py:273,409`, `model_artifacts.py:764,930,1294-1299,1579,1638`, `reference_retrieval.py:256`, and the other publish primitives found by the sweep (`os.link` and `os.rename` sites). Tests under `tests/unit/`.
- **Expected output:** a no-clobber publish with fail-closed handling of filesystems without the needed primitive; deterministic race tests that fail on the base code; a concurrent property test; 3-10 targeted mutants; a sibling sweep table; the hash-scope impact list. One commit on branch `r3-store-publish-race-20261007` in worktree `.tmp/worktrees/r3-store-race` (base `4dda173`). No push.
- **Acceptance criteria:**
  1. The deterministic interleaving (both writers decide to publish before either publishes) fails on the base code and passes after the fix, on both platform publish adapters available on the test host.
  2. N concurrent identical writers produce exactly one record, exactly one `created=True`, one blob, no staging leftovers and no error.
  3. Every current integrity check stays: containment, no links, `samestat` on the writer's own inode when it created the target, the digest match, staging cleanup, and the `target_created` semantics of the SUPPORT_PREVIEW conflict cleanup.
  4. A filesystem that cannot publish without replacement fails closed with a clear `CorrectionJobStoreError`; it never falls back to a replace.
  5. `test_support_preview_operator.py`, `test_correction_jobs.py` and `test_evidence_hash_scopes.py` pass.
- **Constraints and security cautions:** canonical `.venv` read-only with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src`; assert the import origin in the parent and in child processes; TEMP and TMP under the worktree `.tmp/store-race/`; at most 2 pytest workers; no full suite; no GPU, installs, live services or `.secrets/`. Research-only reads of public documentation and CPython source are allowed for the research gate; nothing is downloaded into the project. Do not regenerate or rebind evidence; the PM requalifies at the R3 merge. Do not edit `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` or repository docs (lean delivery: docs once, at acceptance).
- **What must not be repeated:** do not weaken `test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton`; do not rerun the CI job as a fix.

### Research required before code

1. Linux ext4 and POSIX: does `link(2)` fail atomically with `EEXIST` when `newpath` exists, and never overwrite it? Which errno values report a filesystem without hard links (`EPERM`) or a cross-mount link (`EXDEV`)? Does `link()` dereference a symbolic `oldpath`?
2. Linux: does `rename(2)` (Python `os.replace`, and `os.rename` on POSIX) silently and atomically replace an existing `newpath`? Is a no-replace rename reachable from the Python 3.12 standard library?
3. Linux: does `open(2)` with `O_CREAT | O_EXCL` fail with `EEXIST` atomically, and does it refuse a symbolic link?
4. Windows NTFS: what does Python 3.12 `os.link` call, does it fail with `FileExistsError` when the destination exists, and is it available on every Windows filesystem (ReFS, FAT)? Does `follow_symlinks` apply on Windows?
5. Windows: what do Python 3.12 `os.rename` and `os.replace` call (`MoveFileExW` flags)? Does `os.rename` fail with `FileExistsError` instead of replacing? What happens when `os.replace` targets a file another descriptor holds open?
6. Windows: with a hard link, can the second name be removed while the published name is held open (`CreateHardLinkW` remarks: sharing is per file)?
7. Python 3.12 `os.path.samestat`: does it compare only `st_ino` and `st_dev`, so a hard link (with `st_nlink == 2`) compares equal to its staging name?

### Configuration impact

None. The change replaces an internal file-publication primitive (`os.replace` after an existence check) with an atomic no-clobber publish. It adds no model, provider, path, endpoint, device, dtype, memory, worker, concurrency, batch, geometry, inference, retry, deadline, cache, temporary-directory or lifecycle setting, and it changes no existing setting or profile (`configs/*.yaml`, `src/image_correction/config.py`). The artifact root, the database path and the store limits are read exactly as before. The only new literals are the platform-adapter choice (`os.name == "nt"`, a platform adapter, not a deployment choice) and the errno values that `link(2)` documents for filesystems without hard links (protocol-bound). Both are classified in the Configuration audit below.

## Completion report

Host for every run below: Windows 11 10.0.26200, NTFS, canonical `.venv` (CPython 3.12.10) read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` set to the worktree `src`, TEMP and TMP under `.tmp/store-race/ostemp`. The runner `.tmp/store-race/run.ps1` asserts the `image_correction` import origin (the worktree `src`) in the parent and in a child process before each command; the mutant driver asserts it inside each pytest process.

### Result

Publishing a content-addressed correction artifact no longer replaces an existing name. `CorrectionJobStore.add_artifact` publishes through the new `safe_artifact_io.publish_no_clobber`:
- **POSIX:** `os.link(staging, target, follow_symlinks=False)`. `link(2)` fails with `EEXIST` for the loser and never overwrites. The staging name is removed afterwards.
- **Windows:** `os.rename(staging, target)`. `MoveFileExW` without `MOVEFILE_REPLACE_EXISTING` fails with `ERROR_ALREADY_EXISTS` for the loser and works on NTFS and ReFS.

The writer that created the name still binds it to its own staging inode. A writer that finds the name already present:
- treats it as existing;
- verifies containment, that the name is no link or junction, the size and the SHA-256 digest;
- never accepts different bytes.

A platform or filesystem without the primitive fails closed with `CorrectionJobStoreError`; there is no fallback to a replacing rename.

The same bug class sat in `QwenAuditService._write_private_file_once`: a concurrent writer of identical bytes was refused with `raw-response-path-conflict` (reproduced on the base). It is fixed with the same primitive, and only different bytes conflict.

### Changed files

- `src/image_correction/safe_artifact_io.py`: `publish_no_clobber`, `NoClobberPublishUnsupportedError`, the two platform adapters, and the errno and `NotImplementedError` classification.
- `src/image_correction/correction_jobs.py`:
  - the `add_artifact` publish step;
  - the new `_validate_artifact_destination`, applied to both a created and an existing name. It refuses a name that resolves anywhere but itself. Before, the existing-name path had no destination check, and on Windows a file link at the name was followed.
- `src/image_correction/audit_service.py`: `_write_private_file_once` publishes with `publish_no_clobber`, and a loser accepts identical bytes only.
- `tests/unit/test_artifact_publish_race.py`: new, 24 collected test items.
- This task file.

### Acceptance criteria

1. **Met.** The forced interleaving fails on base `4dda173` in 5 of 5 runs and passes after the fix with both adapters. The `posix-link` adapter also runs on this Windows host, because NTFS has hard links. The Linux base replay is `not_run` (see below).
2. **Met.** `test_property_n_concurrent_identical_writers_bind_one_record` covers 2-5 writers, REQUEST and SUPPORT_PREVIEW, and both adapters, with 25 examples per adapter under the `ci` profile. The result is exactly one record, one `created=True`, one blob, no staging leftovers and no error.
3. **Met.** These checks are kept:
   - the artifact root and job directory validation before and after publication;
   - pre-publish staging identity and size;
   - `samestat` on the creator's own inode (`expected_identity=staging_identity if target_created`);
   - the stable bounded read;
   - the digest match for both creator and loser;
   - staging cleanup only when the inode is still owned;
   - the SUPPORT_PREVIEW conflict cleanup, which removes the target only when `target_created`. A loser never removes the winner's name; this is tested.
4. **Met.** EPERM, EOPNOTSUPP, ENOTSUP and ENOSYS from `link(2)`, a missing `linkat` (`NotImplementedError`) and an unknown `os.name` all give "correction artifact filesystem cannot publish without replacing a name". Any other `OSError` gives "correction artifact could not be published". No blob, staging file or record is left.
5. **Met.** `test_support_preview_operator.py`, `test_correction_jobs.py` and `test_evidence_hash_scopes.py` pass.

### Checks

Each command ran through `.tmp/store-race/run.ps1` (pytest mode adds `-p no:cacheprovider --basetemp=.tmp/store-race/pytest -o pythonpath=<worktree>/src`).

| Check | Command (worktree cwd) | Result |
|---|---|---|
| New module, three repeats (flakiness) | `pytest -q tests/unit/test_artifact_publish_race.py` x3 | 23 passed, 1 skipped each (10.5-12.6 s). The skip is the real file-link case: no symlink privilege on this host. |
| Delta set, final bytes | `pytest -n 2 -q tests/unit/test_artifact_publish_race.py tests/unit/test_support_preview_operator.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_safe_artifact_io.py tests/integration/test_qwen_audit_service.py` | 107 passed, 2 skipped (file-link privilege) |
| Store, operator and scope set | `pytest -n 2 -q tests/unit/test_artifact_publish_race.py tests/unit/test_support_preview_operator.py tests/unit/test_evidence_hash_scopes.py tests/unit/test_correction_jobs.py` | 131 passed, 2 skipped. Ran before the last delta, the `NotImplementedError` branch in `_link_without_replace`, which the Windows production adapter does not reach. |
| First core set | `pytest -n 2 -q` on `test_correction_jobs`, `test_support_preview_operator`, `test_support_preview_attempt2_operator`, `test_evidence_hash_scopes`, `test_safe_artifact_io` and `tests/integration/test_qwen_audit_service.py` | 131 passed, 2 skipped. Ran before the formatting-only edits and the last two test and adapter deltas. |
| Importers of the changed modules | `pytest -n 2 -q` on `test_correction_jobs_api`, `test_correction_runtime`, `test_candidate_coordinator`, `test_reviewed_fork`, `test_reviewed_authorizations`, `test_reviewed_authorization_bindings`, `test_correction_review_operator`, `test_composite_transforms`, `test_correction_gate`, `test_observation_audit` and `test_wp12_carried_p3` | 602 passed (44.5 s). Ran before the formatting-only edits and the `NotImplementedError` branch. |
| flake8 | `python -m flake8 src tests` | exit 0 |
| Ruff | `python -m ruff check src tests scripts`; `python -m ruff format --check src tests scripts` | exit 0; 446 files already formatted |
| mypy | `python -m mypy` (project configuration) | Success: no issues found in 172 source files |
| Line endings | byte scan of every changed file | 0 CRLF |

The first static run on an earlier diff found two E501 lines, one SIM300 and two format changes. They were fixed, and the run above is on the final bytes.

### Base-code reproduction

The forced-interleaving tests were written first and ran against the unmodified worktree source at base `4dda173`, before any source edit (`pytest tests/unit/test_artifact_publish_race.py -k "both_decide or audit_raw_response"`, five runs). The report is `.tmp/store-race/base-code-race-runs.txt`. All 5 of 5 runs failed all three race tests:
- `add_artifact[request]` and `add_artifact[support-preview-seal]` raised either the CI error `CorrectionJobStoreError('correction artifact integrity validation failed')` or a raw `PermissionError(13)` from two concurrent `MoveFileExW` replaces;
- the audit test refused identical bytes with `raw-response-path-conflict`.

The Linux interleaving is the CI 37556172005 one by construction: both `rename(2)` calls complete before either writer verifies.

### Targeted mutants

The driver is `.tmp/store-race/mutants.py`; the results are `mutants-report.json` and `mutants-report-m11.json`. Each mutant:
- applied one replacement in a private copy of the package (match count asserted to be 1);
- ran only its focused tests on one worker with `-x`;
- asserted the import origin inside the pytest process;
- deleted the copy afterwards.

All 11 were killed.

| ID | Mutation (changed line) | Killing test |
|---|---|---|
| M1 | creator-only identity binding → always bind `staging_identity` (the base bug class) | `test_identical_writers_..._all_succeed[request]` |
| M2 | `publish_no_clobber` reports an existing name as created | `test_identical_writers_..._all_succeed[request]` |
| M3 | Windows adapter `os.rename` → `os.replace` | `test_publish_no_clobber_never_replaces_an_existing_name[windows-rename]` |
| M4 | POSIX adapter `os.link` → `os.replace` | `test_publish_no_clobber_never_replaces_an_existing_name[posix-link]` |
| M5 | no-hard-link errno classification inverted | `test_link_adapter_classifies_a_filesystem_without_hard_links[1-True]` |
| M6 | `"posix"` mapped to the replacing rename adapter | `test_platform_adapters_never_select_a_replacing_rename` |
| M7 | destination check keeps only the parent comparison (drops `resolved_target != target`) | `test_existing_name_that_resolves_elsewhere_is_refused` |
| M8 | pre-publish staging validation dropped | `test_correction_jobs.py::test_artifact_write_rejects_same_size_staging_replacement_after_close` |
| M9 | audit loser always conflicts (the base behaviour) | `test_audit_raw_response_loser_accepts_identical_bytes_only` |
| M10 | audit existing-name verification dropped | `test_audit_raw_response_existing_name_is_verified_before_any_write` |
| M11 | `except NotImplementedError` → `except LookupError` | `test_link_adapter_refuses_a_platform_that_cannot_link_without_following` |

Mutants M7 and M10 first showed coverage gaps. Two tests and two assertions were added before the run:
- `test_existing_name_that_resolves_elsewhere_is_refused`, a labelled double for hosts without symlink privilege;
- the `match=` on the real-link test;
- `test_audit_raw_response_existing_name_is_verified_before_any_write`;
- `test_platform_adapters_never_select_a_replacing_rename`.

The formatting-only edits after the run (two `raise` statements re-wrapped in `correction_jobs.py`) did not touch any mutated line, so no mutant was replayed.

### Sibling sweep (bug class: check-then-replace or non-verifying publication of a write-once name)

Swept: every `os.replace`, `os.rename` and `os.link` call in `src/image_correction`. The `Path.replace` and `Path.rename` hits were all `str.replace`. Direct `write_text` and `write_bytes` sites are in-place operator writes, not publish primitives, and are out of class.

| Site | Primitive | Has this race? | Action and reason |
|---|---|---|---|
| `correction_jobs.py` `add_artifact` (base 1245-1270) | `exists()` then `os.replace` | yes (CI 37556172005) | Fixed: `publish_no_clobber` plus loser verification. |
| `audit_service.py` `_write_private_file_once` | `os.link`; `FileExistsError` became a conflict | yes (identical-bytes loser refused, reproduced) | Fixed: loser accepts identical bytes only. Windows uses rename, so there is no ReFS hard-link dependency. |
| `flux2_private_http.py:2213` `_publish_report` | `exists()` then `os.replace` | no | The fixed staging name `<report>.staging` is created with `O_EXCL`, so it serializes publishers of one path. A second writer cannot create staging until the first has renamed it away, and its `target.exists()` check (2210) then refuses. The report is write-once: a duplicate is refused, never clobbered. Unchanged. |
| `knowledge_production.py:1647` `_atomic_json_write` | `os.replace` | no (replacement intended) | Mutable service state, bundle and snapshot-manifest records, so last-write replacement is the intended semantics. State and bundle writes run under the service's `_lock` or `_bundle_lock`, or during construction (lines 479, 522-564, 815-819, 1012, 1089, 1196). Snapshot manifests use per-build candidate paths, one admitted build at a time, with the build identity rechecked under `_lock` (994-998). The post-replace read verifies the SHA-256, so an interleaved foreign write fails closed. Unchanged. |
| `llama_build.py:273` source checkout | `os.replace` of a directory | no | Runs only when `source` does not exist (`_ensure_source`), in one operator build process. `rename(2)` and `MoveFileExW` refuse to replace a non-empty directory, so a racing second checkout fails closed. Unchanged. |
| `llama_build.py:409` runtime install | `exists()` then `os.replace` of a directory | no | An existing destination is reused only with identical provenance (`_reuse_existing`). The destination is a non-empty directory, which neither OS replaces, so a racing installer fails closed. Single operator build. Unchanged. |
| `model_artifacts.py:764, 930, 1579` downloads and extraction | `os.replace(partial, file)` | no | Every destination is inside the private `<manifest-sha>-<uuid>.part` staging tree, created under the inter-process `InterProcessArtifactLock` (`O_EXCL` lock file keyed by the manifest SHA-256). Each file has one writer. Unchanged. |
| `model_artifacts.py:1294-1299` promotion | backup, `os.replace`, rollback | no | Promotion runs under `lock.ensure_held()`, with replacement and rollback intended. Unchanged. |
| `model_artifacts.py:1638` `_write_manifest_marker` | `os.replace` | no for the CI class; see residual R1 | In the staging tree (1285) it has one writer under the lock. Through `_adopt_exact_local_files` (1359) it runs outside the lock, but the marker bytes are a deterministic canonical JSON of one manifest, with no post-publish identity binding and replacement intended (an invalid stale marker must be overwritten). Worst case: a transient Windows `PermissionError` that fails closed. Unchanged; residual R1. |
| `reference_retrieval.py:256` `build_retrieval_snapshot` | `os.replace` | no (replacement intended) | An operator-triggered full snapshot rebuild whose descriptor binds the SHA-256 of the bytes it built. Consumers verify against that hash, so an interleaved rebuild fails closed. Unchanged. |
| `knowledge_store.py:1247` blob store | `os.link` plus verification on `FileExistsError` | no | Already the no-clobber pattern this task adopts. Unchanged. |
| `sprint4_evaluation.py:966` | `os.link` plus identical-bytes check on `FileExistsError` | no | Already no-clobber with loser verification. Unchanged. |
| `embedding_live_smoke.py:602` | `os.link` | no | Write-once single-run evidence; an existing name raises `FileExistsError`, which fails closed. Unchanged. |
| `gemini_reference_smoke.py:1386` | `os.rename` of a new provisioning directory | no | First provisioning only (refused once the role is spent). A non-empty existing directory is never replaced on either OS. Unchanged. |

### Hash-scope impact (not rebound; the PM requalifies at the R3 merge)

The script `.tmp/store-race/scope_digests.py` computed each digest from the base `4dda173` bytes (`git show`) and from the final worktree bytes. Formulas:
- `gemini_reference_smoke._implementation_hash` for gemini-reference;
- `flux2_private_http.implementation_sha256` for flux-http;
- `images_edit_served_evidence.implementation_sha256` for served and capacity-one;
- `qwen21_qualification._files_sha256` for the Qwen scopes, and as a byte-equality proxy for the FLUX and SDXL base and service scopes.

The report is `.tmp/store-race/scope-digests.txt`. It asserts that a scope digest changed exactly when the scope lists a changed file. Changed scoped files: `audit_service.py`, `correction_jobs.py` and `safe_artifact_io.py`.

| Scope | Changed | Before (`4dda173`) | After (final bytes) |
|---|---|---|---|
| gemini-reference | yes | `42565fc0f167d3c1c405a727565be0c3c2b7274e76e52aa9dfaf80a90daa6383` | `2c12138ae811e8be4d5f4486fcee345dbcd063722a914850a08467ab35a98205` |
| flux-http | yes | `453ae4b360871d0de9a5ceb96589c832a7b29b31c0403fd8fe4fb99bc8a1832b` | `ca3b9ce2af5544d10c1751e41fdad3df1cbc0b1856d208a79673cebb447dcdc6` |
| qwen-http | yes | `96b44854287bd1ffd1beb6be7ee634238a885e74764ec1acd19e1a5c99646262` | `502cc389e4e250cfe80baa48ae41e6f29fa809bfeb480e44293cd9297e27528e` |
| served | yes | `3e1dc3554053d6b066546298a6f76652d61e452eacb5037493e0fea4d7ee048e` | `a9944b5999361141bc591fc9413e24388bcd5cc194e7ff38fcab10ae8cd0d2c2` |
| capacity-one | yes | `3d871188edbd0afcf86d75e5168b677687425f035a46baadde235f07601dfa87` | `158122b213fd76716e9a00abdb2e318b283bc46a070b2f0974cd52df5eeef4c7` |
| qwen-base | no | `000f416a…a6fdb0` | unchanged |
| qwen-service | no | `70de9f0f…6d31` | unchanged |
| flux-base, flux-service, sdxl-base, sdxl-service | no | no member file changed | unchanged |

The `safe_artifact_io` import added to `audit_service.py` was already inside every top-scope import closure: `test_top_scope_equals_full_project_import_closure` passes. No tracked file pins a base top-scope digest (`git grep` of the five base prefixes: no match). The bound evidence lives under `runs/` and is requalified by the PM.

### not_run

- **Linux replay of the base-code race and of the fixed tests:** no Linux host here. Ubuntu CI is the canonical run. Expected on Linux: the `windows-rename` parameters skip (2 tests), and the real file-link test runs.
- **Real file-link refusal** (`test_existing_name_that_is_a_link_is_refused`): skipped here because the host lacks symlink privilege. It is covered by the labelled double `test_existing_name_that_resolves_elsewhere_is_refused`.
- **The full suite:** not allowed in a worktree. The Ubuntu CI run is the gate.
- **The importer set and the store, operator and scope set on the final bytes:** not rerun. The deltas since were whitespace-only re-wraps and the `NotImplementedError` branch of the POSIX adapter, which the Windows production adapter does not reach. The final delta set covers it.
- **`test_flux2_private_http.py`:** a `serial_lifecycle` module that imports only unchanged `safe_artifact_io` functions; its publish site is unchanged.
- **Other R3 worktrees:** not merged or tested here.
- **Live GPU, network or provider runs:** none are in scope.

### Residuals and risks

- **R1, `model_artifacts._adopt_exact_local_files`:** the marker write (1359 → 1638) runs outside the acquisition lock. Two simultaneous first-time adopters on Windows can get a transient `PermissionError` → `ArtifactBootstrapError`. This fails closed with identical deterministic bytes and no wrong data. Suggested follow-up: adopt under the existing `InterProcessArtifactLock`. Not changed here: replacement is intentional at that site, and `model_artifacts.py` is outside this change set.
- **R2, a creator whose post-publish verification fails:** this happens only if a local actor with write access to the artifact root swaps or rewrites the staging inode between the pre-publish check and the publish call. The created name then stays in place, and later writers of that digest fail closed with "existing correction artifact content does not match its identity" until an operator removes it. The base code also left its replaced name, so this is not a regression.
- **R3, Windows publish failures:** a publish onto a name in delete-pending state, or while antivirus holds the staging file, can fail with `PermissionError` → "could not be published". It fails closed with no retry. This is the same exposure as the base `os.replace`.
- **R4, merge overlap for the PM.** Expect textual conflicts in the import block and around `_read_stable_artifact`, `_validated_artifact_directory` and the new `_validate_artifact_destination`. Overlapping branches:
  - `r3-a3-20261007`: the `correction_jobs.py` enum hunk near line 118;
  - `r3-depth-20261006`: the `correction_jobs.py` imports near line 32 and hunks near 2200-2254;
  - `r3-semantic-20261005`: `correction_jobs.py` near 1176, and `audit_service.py`.
- **R5, fixed property-test example counts:** the decorators fix `max_examples` at 25 and 50, so `--hypothesis-profile=explore` does not raise them. A reviewer who wants more examples raises them locally.

### Proposed lesson (for `tasks/LESSONS_LEARNED.md` at acceptance; not written by this attempt)

- **Symptom:** CI-only intermittent "integrity validation failed" when two writers stored the same content-addressed artifact.
- **Root cause:** a check-then-replace (`exists()` then `os.replace`) on a write-once name. A replace is never no-clobber, and timing hid the window locally.
- **Prevention:** publish write-once names with `safe_artifact_io.publish_no_clobber`, make the loser verify instead of replace, and force the interleaving in tests with barriers around the OS publish call instead of relying on timing.

### Research evidence

Recorded before the first code change. No existing `docs/note/` note covers these primitives (searched for `os.link`, hard link, `O_EXCL`, `MoveFileEx`, `os.replace`).

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Q1 `link(2)` on an existing `newpath` | https://man7.org/linux/man-pages/man2/link.2.html (Linux man-pages 6.19, 2026-02-11) | summary (WebFetch quoted lines) | "If newpath exists, it will not be overwritten"; `EEXIST`: newpath already exists. | documented |
| Q1 errno for no hard links, cross-mount | same page | summary (quoted) | `EPERM`: "The filesystem containing oldpath and newpath does not support the creation of hard links" (also: oldpath is a directory, immutable or append-only). `EXDEV`: not on the same mounted filesystem. | documented |
| Q1 symbolic `oldpath` | same page; CPython `Modules/posixmodule.c` v3.12.10 lines 4152-4179 (`os_link_impl`) | raw (lines read in memory from raw.githubusercontent.com, not saved) | Linux `link()` does not dereference a symbolic oldpath. CPython calls `link(src, dst)` by default and `linkat(..., follow_symlinks ? AT_SYMLINK_FOLLOW : 0)` when `follow_symlinks=False`, so `follow_symlinks=False` links the name itself. | documented + source-verified |
| Q2 `rename(2)` and `os.replace` | https://man7.org/linux/man-pages/man2/rename.2.html (man-pages 6.19); https://raw.githubusercontent.com/python/cpython/v3.12.10/Doc/library/os.rst (`rename`, `replace`) | summary (quoted) | "If newpath already exists, it will be atomically replaced". Python docs: on Unix `os.rename` and `os.replace` replace an existing file silently. `RENAME_NOREPLACE` exists only for `renameat2`, which the Python 3.12 `os` module does not expose (`internal_rename` calls `rename`/`renameat`, lines 5571-5581). | documented + source-verified |
| Q3 `O_CREAT | O_EXCL` | https://man7.org/linux/man-pages/man2/open.2.html (man-pages 6.19) | summary (quoted) | Fails with `EEXIST` if the path exists; with `O_CREAT` symbolic links are not followed; on NFS it is reliable only on NFSv3+ and kernel 2.6+. The staging file keeps using it unchanged. | documented |
| Q4 Python 3.12 `os.link` on Windows | CPython `Modules/posixmodule.c` v3.12.10 lines 4145-4151; https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-createhardlinkw (updated 2025-07-01) | raw (source) + summary (docs) | Windows calls `CreateHardLinkW(dst, src, NULL)`; `follow_symlinks` is ignored there (`os.link in os.supports_follow_symlinks` is False on this host). CreateHardLink "is only supported on the NTFS file system, and only for files"; the technology table lists ReFS: No. | source-verified + documented |
| Q4 `os.link` onto an existing name on Windows | `.tmp/store-race/probe_windows_semantics.py` on this host (Windows 11 10.0.26200, NTFS, Python 3.12.10) | experiment | `FileExistsError errno=17 winerror=183`; the target bytes were unchanged. 200 of 200 concurrent two-thread trials: exactly one link created, the other `FileExistsError`. | experiment |
| Q5 `os.rename` / `os.replace` on Windows | CPython `posixmodule.c` v3.12.10 lines 5534-5562 (`internal_rename`); `Doc/library/os.rst` v3.12.10; https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-movefileexw (updated 2025-07-01) | raw (source) + summary (docs) | Both call `MoveFileExW(src, dst, flags)` with `flags = is_replace ? MOVEFILE_REPLACE_EXISTING : 0`. Docs: "On Windows, if dst exists a FileExistsError is always raised" for `os.rename`. MoveFileEx is supported on NTFS, ReFS and SMB 3.0. | source-verified + documented |
| Q5 experiments | probe above | experiment | `os.rename` onto an existing file: `FileExistsError errno=17 winerror=183`, target unchanged. `os.replace` onto a target that another descriptor holds open: `PermissionError errno=13 winerror=5`. | experiment |
| Q6 removing the second hard-link name while the published name is open | CreateHardLinkW remarks (above): "Flags, attributes, access, and sharing ... operate on a per-file basis"; probe above | summary + experiment | Docs say sharing is per file, so a delete through the staging name could conflict with a reader of the target. On this host the unlink succeeded. The result is host-specific, so the Windows adapter avoids a second name altogether (rename without replace). | documented + experiment |
| Q7 `os.path.samestat` | `C:\Users\ADMIN\AppData\Local\Programs\Python\Python312\Lib\genericpath.py` lines 99-102 (3.12.10, used by `ntpath` and `posixpath`) | raw | Compares only `st_ino` and `st_dev`, so a hard link (`st_nlink == 2`) compares equal to its staging inode; probe: `samestat_link: True`, `nlink_after_link: 2`. | source-verified + experiment |
| Python error mapping | CPython `posixmodule.c` v3.12.10 lines 1734-1742 (`path_object_error2`) | raw | Windows failures go through `PyErr_SetExcFromWindowsErrWithFilenameObjects`, so `ERROR_ALREADY_EXISTS` (183) surfaces as `FileExistsError` (confirmed by the probe). | source-verified + experiment |
| `follow_symlinks` unavailable (added during self-review) | `os.link.__doc__` of the canonical `.venv` interpreter (CPython 3.12.10, this host), read locally | raw | The docstring says `follow_symlinks` "may not be implemented on your platform" and that using it then raises `NotImplementedError`. The POSIX adapter maps that to `NoClobberPublishUnsupportedError(ENOSYS)` and never retries with link-following. On Windows `os.link in os.supports_follow_symlinks` is False and the argument is ignored (the `posix-link` adapter tests pass on this host). | source-verified + experiment |

Design consequence: Linux uses `os.link(staging, target, follow_symlinks=False)` (atomic, never overwrites, `EEXIST` for the loser) and removes the staging name afterwards. Windows uses `os.rename(staging, target)` (`MoveFileExW` without `MOVEFILE_REPLACE_EXISTING`: atomic, never overwrites, works on NTFS and ReFS, leaves no second name). Neither falls back to a replace. Rejected: `os.link` on Windows (fails on ReFS and FAT, and leaves a second name whose removal the docs tie to per-file sharing); a `renameat2(RENAME_NOREPLACE)` call through `ctypes` (not in the standard library, glibc and filesystem dependent); `O_EXCL` on the final name with an in-place write (readers could see a partial blob).

### Configuration audit

**Configuration impact: None** (as briefed). No setting, schema field, example profile or source default is added or changed:
- the artifact root, the database path and `CorrectionStoreLimits` are read exactly as before;
- no new retry, timeout, worker, cache or temporary-directory value exists.

The rows below classify every literal the change introduces or retains on the changed path.

| Value (file) | Configuration path | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| `_NO_HARD_LINK_ERRNOS` = {EPERM, EOPNOTSUPP, ENOTSUP, ENOSYS} (`safe_artifact_io.py`) | none | set membership in `_link_without_replace` | n/a | `test_link_adapter_classifies_a_filesystem_without_hard_links` (4 unsupported, plus EXDEV and EACCES not unsupported); `test_add_artifact_fails_closed_when_no_clobber_publication_is_unavailable[no-hard-links, cross-device]`; mutant M5 | protocol-bound (`link(2)` errno contract, man-pages 6.19) |
| `_NO_CLOBBER_PUBLISHERS` keys `"nt"` and `"posix"` (`safe_artifact_io.py`) | none | `os.name` lookup; an unknown platform raises | n/a | `test_platform_adapters_never_select_a_replacing_rename`; `test_unknown_platform_has_no_publisher`; mutant M6 | safety-bound (explicit platform adapter; the replacing POSIX rename is never selectable) |
| `errno.ENOSYS` for an unknown platform or a missing `linkat` (`safe_artifact_io.py`) | none | raised as `NoClobberPublishUnsupportedError` | n/a | `test_unknown_platform_has_no_publisher`; `test_link_adapter_refuses_a_platform_that_cannot_link_without_following`; `...fails_closed...[no-linkat]`; mutant M11 | protocol-bound |
| `follow_symlinks=False` in the POSIX adapter (`safe_artifact_io.py`) | none | `linkat(..., 0)` links the staging name itself | n/a | `test_publish_no_clobber_never_replaces_an_existing_name[posix-link]` (the published inode equals the staging inode) | safety-bound (never publish a link target) |
| Error texts: "correction artifact filesystem cannot publish without replacing a name", "correction artifact could not be published", "correction artifact destination changed during its write", and "published/existing correction artifact content does not match its identity" (`correction_jobs.py`) | none | n/a | n/a | `...fails_closed...` (3 cases); `test_existing_name_that_resolves_elsewhere_is_refused`; `test_existing_name_that_is_a_link_is_refused`; `test_property_an_existing_name_is_accepted_only_with_identical_bytes` | protocol-bound (stable diagnostic text that tests match; carries no secret or path) |
| `"raw-response-path-conflict"` (`audit_service.py`, unchanged code value) | none | n/a | n/a | `test_audit_raw_response_loser_accepts_identical_bytes_only`; `test_audit_raw_response_existing_name_is_verified_before_any_write`; mutants M9 and M10 | protocol-bound (existing audit error code) |
| `_BARRIER_TIMEOUT_SECONDS = 30.0`, `_JOIN_TIMEOUT_SECONDS = 120.0`, `busy_timeout_ms=10_000`, the store limits in `_store`, Hypothesis `max_examples` 25 and 50, writers 2-5, payload sizes (`test_artifact_publish_race.py`) | none | n/a | n/a | n/a | test-only |

No literal is classified as `defect` or `configurable`.

## Handoff

- **Current status:** implementation, tests, targeted mutants, static checks and self-review are done for attempt 1 (tier 3, Opus 5.5). The work is committed on branch `r3-store-publish-race-20261007` in `.tmp/worktrees/r3-store-race` as the single commit on top of `4dda173`. It is not pushed. It is ready for the high-risk review: a fresh Sol 6.1 plus a fresh Opus 5.5 under "With Codex", or a fresh Claude agent at least as strong as Opus 5.5 under "Claude only".
- **What was already done:**
  - research gate (table above);
  - deterministic reproduction on the base code (5 of 5);
  - the no-clobber fix in `correction_jobs.py` and `audit_service.py` through the new `safe_artifact_io.publish_no_clobber`;
  - 24 new collected test items, including two Hypothesis properties;
  - 11 targeted mutants, all killed;
  - sibling sweep of every `os.replace`, `os.rename` and `os.link` site (2 fixed; 12 left unchanged with reasons, one of which, the `model_artifacts` marker, carries residual R1);
  - scope-digest impact computed (5 top scopes change; the base and service scopes do not);
  - flake8, Ruff and mypy clean.
- **What the next agent must do:**
  - **Reviewer:** run `tests/unit/test_artifact_publish_race.py` on Ubuntu (or read the CI run), where the real file-link test and the `posix-link` adapter run natively. Optionally hunt with higher `max_examples` (R5) and add at most 3 mutants of its own.
  - **PM at the R3 merge:**
    - resolve the overlaps in R4;
    - requalify the five changed top scopes listed above;
    - decide R1;
    - add the proposed lesson and any doc note at acceptance.
- **What must not be repeated:**
  - the research questions Q1-Q7 (the table is complete);
  - the base-code reproduction;
  - the importer test set (602 passed) and the 11 mutants, unless their target lines change;
  - the sibling-sweep classification of the unchanged sites;
  - the scope-digest computation, unless the bytes change (rerun `.tmp/store-race/scope_digests.py` while that report is kept);
  - weakening `test_failure_publishes_no_manifest_and_concurrent_seal_is_singleton`, or rerunning CI as a fix.

## PM triage of attempt 1 (2026-10-07)

- Reviews: GPT-6.1 Sol READY (tasks/R3_STORE_1_REVIEW_1_SOL.md); Gemini 3.8 Flash high READY (tasks/R3_STORE_1_REVIEW_2_GEMINI.md). No P0-P2.
- **Accepted for the R3 batch** (decision 120 high-risk rule: two fresh reviewers; Claude-scarce mode, decision 135).
- Residual STORE-P3-1: staging files leak when a write fails or the process dies (reproduced by Sol; no partial content accepted, no data loss). Follow-up task: record ownership before writing and add guarded orphan recovery.
- Residual STORE-P3-2: the five "after" scope hashes in this file are stale. The PM recomputes them at R3 integration, where the scopes are requalified anyway; Sol's values are in its review.
- R1 (model_artifacts marker written outside the acquisition lock) confirmed by Sol; stays a separate follow-up. R4 textual conflicts refuted at heads 2896e4b, 58f4c01 and d48185e; semantic overlap remains for the merge.
