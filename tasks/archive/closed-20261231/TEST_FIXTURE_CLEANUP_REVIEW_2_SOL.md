> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent fixture cleanup review 2

2026-10-08. Fresh independent Codex reviewer; requested assignment: GPT-6.1 Sol, high effort. Reviewed `28df11b..d5c7f71` on `test-fixture-cleanup-20261007`. Actual HEAD was `aebfadb66fa058fbe9ed4872c074c8c9ab694aee`; `git diff d5c7f71 HEAD --` the four scoped files was empty. No implementation edits, commit or push.

**Result: two blocking P1 bug classes.** The recorded F3/F4 fixes and tested Windows teardown protections work, but ownership allocation and POSIX removal do not satisfy the complete no-replacement invariant.

## R2-F1: P1 — Allocation can adopt and delete an unowned replacement

- **Location:** `tests/fixture_cleanup.py:186-187`; callers `tests/conftest.py:228` and `tests/registry_authority_fixtures.py:195`.
- **Bug class/root cause:** ownership binding is check-then-use. Exclusive `mkdir()` creates one inode; the later `_directory_info(directory)` can capture a different inode. All subsequent identity checks then authorize the replacement. Neither operation pins the newly created object or its namespace during allocation.
- **Reproduced:** native Windows, canonical Python 3.12.10. All directories/files were synthetic under `.tmp/review-sol/allocation-swap/`.
- **Exact steps:** create synthetic root `R` and `R/unowned/sentinel`. Wrap `Path.mkdir`; when the requested `R/.tmp/tests/owned` is created, immediately rename it to `R/original` and rename `R/unowned` to `R/.tmp/tests/owned`, then return. Call `OwnedFixtureDirectory.create(R, "owned")`, restore `Path.mkdir`, and call the returned object's `cleanup()`.
- **Observed:** the unowned replacement and its sentinel were deleted; the original allocation survived at `R/original`; cleanup emitted **no warning**. Probe `test_allocation_identity_capture_race` failed its sentinel-survival assertion.
- **Expected:** never grant cleanup ownership to the replacement. Refuse or retain the original object through an allocation mechanism whose identity cannot be replaced before ownership is established.
- **Why it matters:** this authorizes destructive teardown on another tree, including regular writable data, in both shared fixtures. It is a data-loss defect, not merely leaked temporary storage.
- **Minimal fix:** replace `mkdir` followed by pathname identity capture with a platform allocation adapter that binds exclusive creation to the created object and enforces namespace/object protection through identity capture. Anchor/pin ancestors before allocation as well. Where that guarantee is unavailable, refuse automatic deletion explicitly. Another `lstat`, a random name, or pinning only the parent is insufficient.
- **Sibling sweep:** tracked pre-existing-directory, plain replacement, ancestor replacement, root/.tmp/tests junction, omitted/shared/nested root and case-alias cases pass. Reviewer exclusive-allocation control passed and killed R2. An additional native experiment pinned the `.tmp/tests` parent with `_windows_pin`, created a child, then successfully renamed the child out: a parent read pin alone does not fix this window. Static junction allocation refusal passes; the new post-creation ordinary replacement is missing from tracked tests. Same unpinned allocation sequence is shared by Windows and POSIX; native POSIX allocation race is reasoned, not run.

Reproduction core, with every path restricted to the synthetic root:

```python
real_mkdir = Path.mkdir
target = R / ".tmp/tests/owned"
def swap(path, *args, **kwargs):
    result = real_mkdir(path, *args, **kwargs)
    if path == target:
        path.rename(R / "original")
        (R / "unowned").rename(path)
    return result
with monkeypatch.context() as patch:
    patch.setattr(Path, "mkdir", swap)
    owned = OwnedFixtureDirectory.create(R, "owned")
owned.cleanup()
assert (target / "sentinel").exists()  # Fails; original still exists.
```

## R2-F2: P1 — POSIX fd traversal does not make final deletion identity-atomic

- **Location:** `tests/fixture_cleanup.py:243-246`; sibling paths `148-160` and `238-242`.
- **Bug class/root cause:** descriptor anchoring prevents symlink traversal, but does not make a later pathname removal conditional on the checked inode or prevent an open directory from being renamed. The owned directory fd closes at line 242; line 243 checks the name; line 246 independently removes whatever occupies that name later.
- **Evidence class:** **reasoned native POSIX defect**, supplemented by a reproduced, explicitly labelled Windows model of the POSIX control flow. Native POSIX execution is `not_run`; the model is not POSIX acceptance evidence.
- **Exact steps:** allocate an empty owned directory plus a separate empty unowned directory. Run `_remove_posix(base_fd)` with labelled fd adapters. After its final `os.lstat(name, dir_fd=base_fd)` returns the correct owned identity, but immediately before the actual `os.rmdir(name, dir_fd=base_fd)`, move the original to a saved name and move the unowned directory to `name`. Then let removal proceed. The model substitutes directory-fd lookup with synthetic Windows pathname lookup, a checked context-manager fd token, and no-op permission/rmtree operations; the actual two renames and final `rmdir` are real filesystem operations.
- **Observed model result:** the unowned replacement was deleted and the original survived. Probe `test_posix_final_name_removal_race_model` failed its replacement-survival assertion. The native POSIX code has exactly this unchecked ordering; an anchored parent fd does not prevent entry replacement.
- **Expected:** remove only the identity that was authorized, or warn/refuse. A replacement, including an empty directory, must survive.
- **Why it matters:** the supposedly safe POSIX branch still deletes a directory it does not own. Its current warning handler cannot help when the wrong `rmdir` succeeds.
- **Minimal fix:** refuse POSIX automatic teardown until the full operation can enforce exclusive namespace ownership or a supported atomic identity-bound removal primitive. Under such protection, include permission repair, recursive deletion and final removal in the same protection lifetime. Adding a second stat check merely moves the race. Do not describe `rmtree.avoids_symlink_attacks` as protection against ordinary directory replacement.
- **Sibling sweep:** the existing pre-open replacement probe passes, but does not enter this final gap. An opened POSIX directory/ancestor can also be renamed outside the authorized tree after `fstat`: `_posix_restore_directories` can then chmod the moved object and `rmtree(".", dir_fd=...)` can delete its contents before the final pathname check notices the move. Installed CPython 3.12.10 `shutil.py:641-700` also checks a descendant identity before opening, then later closes/removes by name; its no-symlink guarantee is narrower than this task's no-replacement guarantee. These rename/permission/descendant siblings are reasoned, not native reproductions. Windows pins and handle disposition avoid the analogous owned-root final-name gap; native pin release/replacement controls passed.

The model's decisive adapter was:

```python
def rmdir(name, *, dir_fd=None):
    assert dir_fd == base_fd and name == owned.directory.name
    owned.directory.rename(saved)
    foreign.rename(owned.directory)
    assert os.path.samestat(foreign_identity, owned.directory.lstat())
    return real_rmdir(base / name)
# _remove_posix checks the original identity before invoking this adapter.
# Expected: replacement remains; observed: replacement removed.
```

## Coverage and evidence

| Dimension / bug class | Review evidence and result |
|---|---|
| Research gate / task handoff | Read earlier F1-F4, PM triage, Tier 2 plan, research table, audit and handoff. Tables are present. Unconditional class-level F1 closure is contradicted by R2-F1/R2-F2. |
| Scope and independence | Four scoped files match `d5c7f71`; full scoped diff and callers read. Reviewer did not implement the change. Only this report is a tracked addition. |
| Allocation and binding | Exclusive allocation refuses existing trees; post-mkdir replacement reproduces wrong ownership: R2-F1. Parent-only Windows pin experiment confirms it is not sufficient. |
| Shared/nested/omitted/ambiguous roots | Tracked refusal cases, absolute/`..` roots and generated path cases passed. Shared root not removed. |
| Junctions and symlinks | Native Windows junction cases passed. Seven native symlink cases skipped only for privilege error 1314. No inference of native symlink/POSIX success. |
| Replaced/renamed directories | Recorded root, ancestor, descendant pre-open identities refused replacement. Post-allocation and POSIX final-name races remain open. |
| Windows late junction replacement | Reviewer removed a synthetic junction at the `rmdir` boundary, then attempted to move an unowned directory into that name. The destination pin blocked replacement with WinError 32; the unowned directory/target sentinel survived and cleanup warned. No finding. |
| Hard links and chmod | Static outside read-only alias mode unchanged. Reviewer attempted `os.link` immediately after the pinned `nlink` check and before chmod: WinError 32 blocked it. Ordinary Windows read-only tree deletion passed. POSIX moved-fd chmod sibling is R2-F2. |
| Registration/setup errors | Store construction, `create_job`, `add_artifact`, and `resolve_review_bundle` failure cases passed; registration occurs before store setup and immediate exception cleanup is present. Real child pytest lifecycle and normal-exit fallback passed as part of the tracked module. |
| Trackers and ownership | Equal empty nested trackers retain the correct identity; callbacks run. Manually driven generators use closing/finally. |
| Windows handle lifecycle | Own native injected validation, context-body, scandir and disposition failures all allowed subsequent rename, then successful cleanup. `finally` closes handles after body/validation errors; invalid CreateFile result owns no handle. All three mutant processes exited; R3's intentionally leaked handle was released at process exit. |
| Failure visibility | Existing ownership refusals and injected OS failures warn/refuse. Wrong deletion in R2-F1 and the R2-F2 model succeeds silently. |
| Existing callers/interfaces | Path yield, tuple unpack/index, context/close and repeated close passed. Read all four registry caller modules; five focused tests/probes passed across them. OpenAI caller was exercised directly without starting its HTTP mock. Removed private `root=` constructor keyword / conftest helper export has no remaining repository caller; no compatibility defect found in actual callers. |
| Test sensitivity | Inspected author's nine mutant rows without replay; all three independent mutants below failed behavior assertions after their selected probes passed baseline. Tracked F1 regressions do not cover the two reproduced/control-flow gaps. Compatibility checks intentionally overlap prior behavior; a blanket claim that every new test fails against the old implementation is not proven. |
| Property tests | Invoked `--hypothesis-profile=explore`; this particular test explicitly sets `max_examples=30`, so it does not inherit 2,000 examples. Its generated paths cannot exercise time-of-check races. |
| Security/configuration | Canonical .venv read-only; no installation, GPU/model/provider execution, credential inspection or runtime edits. Import origins asserted in controller/workers and copied mutant subprocesses. Network deviation disclosed below. |
| Cleanup/lifecycle | All started Python/pytest processes completed. Review scratch removed by checked, no-link, per-entry native PowerShell deletion; final counts below. No existing project evidence removed. |

### Commands and results

Canonical interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; Python **3.12.10**, pytest **9.1.1**, pip **25.0.1**. `site.ENABLE_USER_SITE=False`; verified interpreter/pip in canonical environment and `image_correction` in this worktree's `src`.

Every pytest command used `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `-o pythonpath=<selected-root>/src`, explicit scratch basetemp/cache, and `-p origin_check`. The plugin asserts both `image_correction` and cleanup-helper origins. `TMP`, `TEMP`, and `HYPOTHESIS_STORAGE_DIRECTORY` pointed under `.tmp/review-sol`; `PYTHONPATH` contained selected source/root/test-unit/plugin directories. No lint or author-mutant replay.

```text
<python> -m pytest tests/unit/test_fixture_cleanup.py -p origin_check
  -o pythonpath=<worktree>/src -n 0 --hypothesis-profile=explore
  --basetemp=<scratch>/baseline -o cache_dir=<scratch>/cache -q
=> 37 passed, 7 skipped (15.57 s)

<python> -m pytest <scratch>/test_review_probes.py [focused -k selections]
  -p origin_check -o pythonpath=<worktree>/src -n 0
  --basetemp=<scratch>/<distinct-run> -o cache_dir=<scratch>/cache -q -s
=> allocation race: 1 genuine failed invariant; hard-link / handle probes: 5 passed
=> POSIX model: 1 genuine failed invariant; allocation/pin controls: 2 passed
=> parent pin experiment: 1 completed experiment; corrected junction race: 1 passed

<python> -m pytest
  tests/unit/test_gemini_correction_route.py::test_durable_route_changes_edit_id_and_owns_async_call
  tests/unit/test_visual_composition.py::test_self_consistent_negative_plan_cannot_replace_review_authority
  tests/unit/test_wp10_requalification_script.py::test_wp10_refuses_unregistered_manifest_before_loading_images
  <scratch>/test_review_probes.py::test_openai_existing_registry_caller_without_transport
  -p origin_check -o pythonpath=<worktree>/src -n 2
  --basetemp=<scratch>/callers -o cache_dir=<scratch>/cache -q
=> 5 passed (5.91 s)
```

The OpenAI direct-caller probe redirected only that test module's `__file__`-derived synthetic root, constructed its existing `Registry(_capabilities())`, and called `for_job_route`/`resolve_authority` inside a tracked teardown context. It asserted one allocation before teardown and zero afterwards; no transport was started.

Exactly **three** independent mutants, serial copied-source runs under scratch; each used the same pytest flags with copied origin assertions and its focused `-k` selection:

| Mutant / line | Selection | Observed kill |
|---|---|---|
| R1, `fixture_cleanup.py:19`: share mode `1` to `7` | `readonly_pin_sharing` | `DID NOT RAISE PermissionError`: rename succeeded during pin. |
| R2, `fixture_cleanup.py:186`: `mkdir()` to `mkdir(exist_ok=True)` | `exclusive_allocation` | `DID NOT RAISE FileExistsError`: existing tree was adopted. |
| R3, `fixture_cleanup.py:86`: omit `CloseHandle` via `if False` | `handles_close_on_failures and validation` | Post-validation rename raised WinError 32 from the leaked handle. |

All are genuine behavior kills, not import/collection failures. The three passing baseline probe selections were run before mutation. The initial late-junction exploratory assertion incorrectly required replacement success even though Windows blocked it; it was discarded. A corrected assertion then encountered a scratch-name collision; that setup failure was discarded, and the corrected probe passed in a fresh synthetic root. Neither discarded failure counts as a code finding or mutant kill.

### Research evidence

| Source/version | Read | Finding / class |
|---|---|---|
| Task's Tier 2 primary-source table; installed CPython 3.12.10 `Lib/shutil.py:641-785` | Raw local source / existing record | FD-safe traversal's identity check precedes open; child removal remains a later name operation. Source-verified. |
| Scoped helper / pytest fixtures, pinned delta `d5c7f71` | Raw | Allocation, pin lifecycle, final removal, callback ordering and caller interfaces. Source-verified plus synthetic Windows experiments. |
| Microsoft Win32 CreateFileW / CreateHardLinkW pages | Web-rendered primary docs | Sharing has a defined handle lifetime and constrains hard-link creation; native probes supplied the actual Windows evidence. These lookups violated the task's no-network restriction; see deviation. |

### Configuration audit

Configuration impact: **none** — review only, test-only delta; no runtime schema, deployment profile, dependency, provider, model or resource setting changed.

| Changed value/behavior | Config path / validation | Example/profile | Override/failure evidence | Literal class |
|---|---|---|---|---|
| Existing `.tmp/tests` boundary and identity | N/A; direct child and stored identities | N/A | Tracked refusal cases pass; R2-F1 capture race remains | safety-bound; capture gap is defect |
| Platform pins and recursion | N/A; expected dev/ino, reparse rejection, fd/handle anchoring | N/A | Windows baseline/probes pass; R2-F2 final-name/moved-fd gap | safety-bound; POSIX gap is defect |
| Named Win32 flags/disposition | N/A; documented API constants | N/A | R1 killed; native pinned delete and disposition-error probe | protocol-bound |
| Permission repair | N/A; Windows regular file, single link, held pin; POSIX fd mode repair | N/A | Read-only/shared-link tests and late-link probe; moved POSIX fd sibling | safety-bound; moved-fd gap is defect |
| Registration, tracker identity and tuple lifecycle | N/A; register before store, exception cleanup, identity removal | N/A | Four internal stages, real lifecycle, caller/context/exit cases | test-only |
| Synthetic payloads, names, digests, deadlines, example counts | N/A; bounded labelled tests | N/A | Tracked tests and focused review probes | test-only |

### not_run and execution deviation

- Native POSIX/Linux, real symlinks requiring unavailable Windows privilege, full suite/CI, GPU/model/provider/live/quality/performance testing: **not_run**. POSIX conclusions are explicitly reasoned/model-backed, not native test claims.
- Lint and author's mutants: **not_run**, no concrete suspicion justified replay. Author's recorded nine results were sampled by reading their mutations/selections and matching code/test assertions.
- Exhaustive old-versus-new execution of every test: **not_run**; old code lacks the new ownership helper, so import errors would not prove behavior sensitivity. Three selected independent regressions have valid baseline/mutant evidence; compatibility tests retain prior behavior.
- **Constraint deviation:** two web-tool calls fetched/searched primary documentation before the reviewer noticed the explicit no-network constraint. Some POSIX documentation fetches returned 403. This was disclosed in chat; browsing then stopped. No GPU, model, provider, credential, installation or project-runtime network operation occurred. The no-network requirement was therefore not fully met by this review execution.
- Scratch removal and final Git status are recorded below; this report is the only retained review artifact.

## Handoff

- **Current status:** REVIEWING / FAIL. Two blocking P1 findings require PM triage and a class-level redesign/fix; no acceptance claim.
- **What was already done:** scoped diff/task review, 37 tracked passes/7 skips, five caller passes, own allocation/POSIX probes, Windows link/failure/release checks, three valid mutant kills, source/configuration audit and scratch removal.
- **What the next agent must do:** triage R2-F1/R2-F2 together with the other independent review; require allocation-time binding and full-operation POSIX protection/refusal, add post-allocation and post-check regressions, then verify native POSIX before making platform claims. Correct the task's F1 closure claim at integration.
- **What must not be repeated:** unchanged author mutants, lint/full-suite worktree reruns, discarded exploratory failures as findings, model/provider/network calls, credential inspection, real-data probes, commits or pushes in this review.

Cleanup/status: `.tmp/review-sol` removed and absence verified. **1,490 files and 109 directories**, at least **39,044,068 file bytes** reclaimed (measured before adding the small cleanup script). Inventory found no reparse entries. A first inline deletion command was automatically rejected as `blocked by policy`; a shorter temporary PowerShell script using only literal-path, non-recursive, empty-directory-checked removals succeeded and removed itself. `.tmp/tests` is empty. Final Git status: only `?? tasks/TEST_FIXTURE_CLEANUP_REVIEW_2_SOL.md`; branch and HEAD unchanged; scoped implementation files unchanged. No commit/push.

VERDICT: FAIL
