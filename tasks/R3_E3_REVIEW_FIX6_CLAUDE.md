# R3-E3 fix 6 independent review (second reviewer, decision 176c)

Reviewer: Claude Sonnet 5.5 (`claude-sonnet-5-5`), fresh agent, did not write the change. Parallel Codex Sol review not coordinated.
Scope: branch `r3-a2-digest-v2-20261007`, delta `20d8288..b882137` (5 files). No tracked file changed, nothing committed or pushed, no live/GPU/model/provider/network call, `.secrets/` never opened.

## Verdict: FAIL

The Windows handle-bound design is sound: G1 (data loss) and G2 (overwritten nested errors) are fixed on Windows, and I found no P0/P1. It fails on two reproduced P2 defects that turn the Ubuntu CI leg red (96 pytest cases and a mypy error set). Both come from the new POSIX/Windows split, not from the Win32 logic.

## Findings

| # | Sev | Class | File:line | Status |
|---|---|---|---|---|
| F1 | P2 | Platform neutrality / test adequacy: Windows-only cleanup contract baked into platform-neutral tests | tests/unit/test_e3_fix5.py, test_e3_tracked_inputs.py, test_embedding_comparison.py (no `skipif`); scripts/r3_e3_compare_embeddings.py:288-309; src/image_correction/e3_file_cleanup.py:170-189 | reproduced (simulated owner) |
| F2 | P2 | Platform neutrality / static gate: unguarded Win32-only attributes in a module mypy checks on Ubuntu | src/image_correction/e3_file_cleanup.py:48,71,77,84,92,96 | reproduced (`mypy --platform linux`) |
| F3 | P3 | Unsupported-platform behaviour: late, mislabeled failure; retained files not gitignored | scripts/r3_e3_compare_embeddings.py:70,243-318,1355-1387; .gitignore:19 | reproduced (simulated owner) |
| F4 | P3 | Test adequacy: two safety-relevant lines have surviving mutants | e3_file_cleanup.py:20,133 | reproduced (mutants) |

### F1 (P2) Ubuntu CI: 96 non-skipped tests fail because `file_owner()` returns `RetainingFileOwner` off Windows

- Steps:
  1. Worktree env: `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<wt>/src`, canonical `.venv/Scripts/python.exe`, `TEMP`/`TMP` under `.tmp/review-e3fix6-claude/`.
  2. Run the E3 tests with the owner that Ubuntu selects. Wrapper `posix_sim.py`: `import image_correction.e3_file_cleanup as c; c.file_owner = lambda: c.RetainingFileOwner(); import pytest; pytest.main(sys.argv[1:])`. It runs `tests/unit/test_e3_fix6.py test_e3_fix5.py test_e3_tracked_inputs.py test_embedding_comparison.py -p no:xdist --tb=no -rf`.
  3. Count failures per file.
- Observed: `183 failed, 211 passed`. 87 of the failures are in `test_e3_fix6.py` cases that carry `skipif(os.name != "nt")`, so they skip on Ubuntu. The other **96 have no platform marker** and would run and fail on Ubuntu: `test_e3_fix5.py` 77 (`test_staging_step_faults_leave_no_owned_files` 72, collision 2, retains_replacement 2, frozen_snapshot_consumers 1), `test_e3_tracked_inputs.py` 9, `test_embedding_comparison.py` 10 (`test_live_variant_request_failure_reaps_and_preserves_evidence` 7, `test_variant_profile_exact_bytes_and_cleanup` 2, `test_variant_profile_evidence_failure_removes_config` 1).
  Typical failure: `RuntimeError: owned evaluation profile identity changed; retained` raised from `staged_input`; or `assert not profile.exists()` / `assert not list(configs/evaluation.glob("*.local.*"))` failing because the files were retained by design.
- Expected: tests that run on Ubuntu either assert the Ubuntu contract (retain and report) or are skipped with a reason; the Ubuntu leg of `.github/workflows/cpu-ci.yml` (full `pytest`, no deselect) stays green. At 20d8288 `staged_input` used generic `Path.unlink`, so these cases were platform-neutral.
- Why it matters: CLAUDE.md section 4 runs Ubuntu on every code push; the R3 batch push would fail CI. The handoff lists "Linux live/CI" as `not_run` but never says that existing tests now fail there, so the PM could not triage it. The "unbound" tests (`test_unbound_*`) pass on every OS, but they cover only the adapter and two transaction calls, not the shared E3 tests above.
- Minimal fix: add one autouse fixture in the three affected test modules (or a shared helper) that parametrizes the owner: on `os.name == "nt"` keep current assertions; otherwise assert `retained_files` + file survival and skip the "no leftovers" assertions. Alternatively mark them `skipif(os.name != "nt")` and keep at least one Ubuntu-run end-to-end case asserting the refusal.

### F2 (P2) Ubuntu CI mypy gate: 11 errors in the new module

- Steps: from the worktree, `python -m mypy --platform linux --cache-dir .tmp/review-e3fix6-claude/mypy-l src/image_correction/e3_file_cleanup.py` (CI runs `python -m mypy` on both OS legs, `files = ["src/image_correction"]`, host platform).
- Observed (`--platform linux`): `Found 11 errors`: `Module has no attribute "WinDLL"` (:48), `"WinError"`/`"get_last_error"` (:71, :84, :92, :96), `"get_osfhandle"` (:77) plus `no-any-return` (:77). `--platform win32`: `Success: no issues found` (the author's only mypy run).
- Expected: mypy clean on both legs (typeshed guards these names under `sys.platform == "win32"`).
- Why it matters: "Run mypy" is a CI step on Ubuntu; it fails the leg before pytest. Author ran static checks on Windows only.
- Minimal fix: reach the Windows-only names through an `Any` alias, for example `win: Any = ctypes` for `WinDLL`/`WinError`/`get_last_error`, and `msvcrt: Any = importlib.import_module("msvcrt")` inside `descriptor_handle` (or `# type: ignore[attr-defined]` with a reason). Re-run mypy for both `--platform` values.

### F3 (P3, non-blocking) A Linux E3 live run fails after the first full GPU variant, with a false headline reason

- Steps: simulation `probe2.py`: set `runner.file_owner = RetainingFileOwner`, enter `variant_profile` and a manifest `staged_input` as `run_variant`/`tracked_inputs` do, run a body, exit, print `failure_reason`.
- Observed: the body (stands for a whole variant) completes; exit raises `RuntimeError`; `failure_reason` headline `reason` is "owned evaluation profile identity changed; retained" (SAFE_FAILURE_MESSAGES line 70) although no identity changed; the true cause appears only in `retained_files[].reason = shared_namespace_binding_unavailable`. Four files stay in `configs/evaluation/` (`*.local.yaml`, `*.local.json`, two `*.partial`); `git check-ignore` shows `.gitignore:19` covers only `*.local.yaml`, so three are untracked and unignored. In `run_variant` the profile stack exits after the GPU phase, so the first variant runs fully, then `run()` writes `result.json` status failed and the remaining variants are `not_run`. Nothing in `run()` refuses a non-Windows host before the heavy phase; `tracked_inputs` stages manifests first but only discovers the refusal at teardown.
- Expected: an unsupported platform is a precise setup refusal before any GPU or file creation (CLAUDE.md section 10 style); retained helper files should not be able to enter a commit by `git add -A`.
- Truthfulness: evidence is not forged (failure.json lists the retained paths with the right reason), so this is P3. Fix with F1: a one-line preflight in `run()` (`file_owner().supports_removal` or `os.name` check) before `run_dir.mkdir`, a distinct message for `ownership_binding_unavailable`/`shared_namespace_binding_unavailable`, and `.gitignore` entries for `configs/evaluation/*.local.json` and `*.partial`.

### F4 (P3, non-blocking) Surviving mutants

Mutants run on a scratch copy of `src/image_correction` and the script with `tests/unit/test_e3_fix6.py` only, `-n 2`:

| Mutant | Result |
|---|---|
| M1 remove keeper-vs-descriptor identity comparison in `WindowsFileOwner.capture` (:133) | survived (114 passed) |
| M2 leak the delete handle on identity mismatch (skip `close`) | killed (8 failed, the real "before" replacement cases) |
| M3 `OPEN_REPARSE_POINT = 0` | survived (114 passed) |

M1 is defence in depth (the original descriptor has no `FILE_SHARE_DELETE`, probe 1 below, so the name cannot be swapped before the keeper opens); M3: with a symlink/junction at the name the handle would follow it, but identity then differs unless the target is the created object, so no foreign deletion. Both lack a test. Fix: add a FakeApi capture-mismatch test and, where the privilege exists, a symlink case.

## Win32 and TOCTOU analysis (no defect found)

Probes on this host (Windows 11 10.0.26200, Python 3.12.10 x64, NTFS) with the real `NativeWindowsApi`; script `.tmp/review-e3fix6-claude/probe1.py`:

| Question | Observation |
|---|---|
| Original `os.open` descriptor lacks `FILE_SHARE_DELETE` | `unlink` and `rename` while open: PermissionError 32, so nobody can swap the name between create and keeper open |
| Deleting handle needs DELETE and the keeper must share it | `remove(path)` then `remove(partial)` both `deleted`; after `owner.close()` both names gone; during teardown `partial` is delete-pending (open gives ERROR_ACCESS_DENIED 5) |
| Disposition removes only the opened link | with an extra hard link: only `path` and `partial` removed, `e-extra` survives |
| Foreign file at the name before cleanup | `retained/identity_mismatch`, foreign bytes intact; case aliases handled |
| Attacker handle opened earlier with DELETE and `SHARE_ALL` | our DELETE open raises PermissionError 32; nothing deleted; fail closed |
| External `SHARE_ALL` reader on the name | `deleted` returned, name disappears when the reader closes (deferred, benign) |
| ABI | `FILE_ID_INFO` 24 bytes (8 + 16), `FILE_DISPOSITION_INFO` 1 byte BOOLEAN, class numbers 18 and 4 correct, `HANDLE` as `c_void_p`, `INVALID_HANDLE_VALUE` compared against `c_void_p(-1).value`, `BOOL` results checked, `use_last_error=True` with `get_last_error()` |
| Symlink at the name | not probed: `os.symlink` needs a privilege (WinError 1314); reasoned only (opened with `OPEN_REPARSE_POINT`, identity differs, retained) |

Identity is recorded from the original descriptor (`created_identity`); the keeper opens by name first but is compared against it and is held until both aliases are attempted, which prevents file-ID reuse. After the identity check the disposition goes through the same handle, so a later name swap cannot redirect the delete.

## Sibling sweep

Probed: manifest and profile consumers; published and partial names; collision (`FileExistsError`); `os.link` before/after; failed entry (fstat, fdopen, descriptor/raw close); nested owners with and without a primary; same exception object reappearing as a cleanup error (test documents the self-append); hard link, case alias, delete-pending name, pre-held DELETE handle; no remaining `unlink/rmtree/rename/replace/rmdir` in `scripts/r3_e3_*.py` (grep); B3 `OwnedScratch.remove` no longer reached. Not swept: `src/image_correction` embedding service temp cleanup (outside delta).

## Coverage table

| Dimension | Checked how | Result |
|---|---|---|
| Correctness of Win32 calls | read module, ABI probes, real tests | no defect |
| TOCTOU / identity | probes 1-7, code path trace | no defect |
| First-error precedence, ordered nested errors, all owners attempted | read `staged_input`/`remove`/`append_cleanup_errors`; fix-6 fault tables (353 passed) | no defect |
| Handle closure incl. BaseException | read; M2 killed; fault tests | no defect (async-interrupt window between `CreateFileW` return and assignment is inherent, note only) |
| POSIX end-to-end | simulated `RetainingFileOwner` over four test files + `probe2.py` | F1, F3 |
| Static gates on Ubuntu | `mypy --platform linux` | F2 |
| Test adequacy | mutants M1-M3 | F4 |
| Configuration audit | no new setting; literals checked: `DELETE=0x10000`, share flags 3/7, `OPEN_EXISTING=3`, `OPEN_REPARSE_POINT=0x200000`, info classes 18/4, errors 2/3 all correct and `protocol-bound`; retained reasons `safety-bound` | no defect |
| Secrets, path containment | profile overlay holds paths only; no secret in retained files; `no_links` check replaced by handle identity | no defect |
| Evidence binding | `cleanup.json` reports `scratch_removed_bytes=0` and `scratch_retained`; `failure.json` carries `retained_files` | truthful on Windows; see F3 label on POSIX |
| Docs / handoff truthfulness | read task section | gap: Ubuntu test/mypy regression not disclosed (F1, F2) |
| Repo-wide scans touching the new module | `test_images_edit_mock_isolation`, `test_powershell_path_transport`, `test_weellm_runtime_pin`, `test_wp12_outbound_tls`: pass; `test_evidence_hash_scopes`: 16 failed, identical 16 at base 20d8288 (pre-existing) | no regression |

## Non-blocking notes

1. Every Windows live E3 variant now leaves `.tmp/b3-*` (generated loopback TLS key and dummy tokens), `.cache/<run>` and the temp tree (B3 remover no longer called). This is disclosed and fail-closed, but it widens the fix beyond G1 and conflicts with the delete-temp-files rule (CLAUDE.md section 6); the PM should decide whether `OwnedScratch.remove` is acceptable for these random-named 0700 trees or whether an operator cleanup procedure is required.
2. The keeper shares `DELETE`, so between `stream.close()` and `os.link` the partial name can be replaced and the published name may alias a foreign object. Pre-existing; the downstream hash bindings catch it and cleanup retains it.
3. Collision now opens the pre-existing foreign file with DELETE access briefly and reports it as `retained`; accurate but noisy.
4. `owned.relative_to(root)` inside the `except` of the cleanup loop would raise `ValueError` for an unresolved `root`; `run()` always resolves it.
5. I reproduced 353 + 41 passes on Windows for four of the author's five modules; `test_embedding_comparison_child.py` and the author's 415 total were not rerun.

## Checks run

| Check | Command (abbreviated) | Result |
|---|---|---|
| Delta tests, Windows | pytest `test_e3_fix6.py test_e3_fix5.py test_embedding_comparison.py -n 2` | 353 passed |
| Tracked inputs | pytest `test_e3_tracked_inputs.py -n 2` | 41 passed |
| Ubuntu simulation | `posix_sim.py` over four test files, `-p no:xdist` | 183 failed (96 unskipped on Ubuntu), 211 passed |
| mypy | `--platform linux` / `--platform win32` on the new module | 11 errors / clean |
| Native probes | `probe1.py`, `probe2.py` | see tables |
| Mutants | M1-M3 on a scratch copy | survived, killed, survived |
| Import origin | `image_correction.__file__` under `<worktree>/src` (and scratch copy for mutants) | confirmed |

Labels: unit and CPU filesystem (Windows only) and static analysis; no live, GPU, cloud, quality or performance evidence.

## not_run

Real Linux/Ubuntu execution (simulated with the retaining owner and `mypy --platform linux` only), live E3 run, GPU/model/provider/network, symlink case (privilege), ReFS/FAT/SMB behaviour, ruff/flake8 (author ran them), full repository suite, old probe suites and the author's mutants (not replayed).

## Handoff

- **Current status:** REVIEWING complete; verdict FAIL (two P2 on the Ubuntu leg, two P3). Windows G1/G2 behaviour is accepted by this reviewer.
- **What was already done:** every dimension checked; Win32 ABI and TOCTOU probes on this host; POSIX path simulated; three mutants; scratch removed. Findings are classes: platform-split contract leaking into shared tests (F1), Win32-only names in a type-checked module (F2).
- **What the next agent must do:** fix F1 and F2 in one pass (platform-aware test fixture or skips plus an Ubuntu-run refusal test; `Any`-typed Win32 access, then mypy on both `--platform` values); preferably also add the early non-Windows preflight, a distinct unsupported message and the `.gitignore` entries (F3), and the two small tests for F4. Re-review only those lines plus the Windows suite once. PM to decide note 1 (B3 scratch retention).
- **What must not be repeated:** do not re-probe the Win32 sharing/identity/disposition logic or rerun the 78+60+12 fault tables; do not claim Linux acceptance from Windows runs; do not replay `test_evidence_hash_scopes` (16 failures are pre-existing at 20d8288).
