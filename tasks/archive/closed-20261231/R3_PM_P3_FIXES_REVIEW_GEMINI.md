> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

PASS

# Static Review of PM Fixes for P3 Findings

## Files Opened and Examined
1. `dino-n1.diff`
2. `prec-p3.diff`
3. `src/dino_settings.py`
4. `src/sam3_parity.py`
5. `tests/precision_followup_probe.py`
6. `R3_DINO_FOLLOWUP_REVIEW_CLAUDE.md` (finding N1)
7. `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md` (findings P1-new, P2-new, and Note N4 / R5 wording)

---

## Per-Fix Summary Table

| Fix ID & Finding | Scope / Files | Fixes Finding as Class (Sibling Forms)? | Changes Refusal to Acceptance or Weakens Assertions? | New/Changed Test Fails on Old Code? | Probe Fixture: Under Root & Removed on Raise? | Removal Follows Links/Junctions (Py 3.12 shutil.rmtree)? |
|---|---|---|---|---|---|---|
| **Fix 1: DINO loader error chaining** (N1 from `R3_DINO_FOLLOWUP_REVIEW_CLAUDE.md:22-32`) | `src/dino_settings.py:175-177` (`dino-n1.diff:11-13`), `tests/unit/test_dino_followup.py:108-112` (`dino-n1.diff:26-29`) | **Yes** (line 175 is the only re-wrapping validation point in `src/dino_settings.py`) | **No** (refusal still raises `ConfigurationError`; no assertions weakened) | **Yes** (old code had `__cause__ is None` due to `from None`; test asserts `isinstance(refused.value.__cause__, ValueError)`) | N/A | N/A |
| **Fix 2: SAM 3 parity precision exit code** (P1-new from `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md:23-30`) | `src/sam3_parity.py:29, 475` (`prec-p3.diff:23, 32`), `tests/unit/test_sam3_parity.py:282-299` (`prec-p3.diff:151-168`) | **Yes** (`main` at line 462 is the sole CLI entrypoint in `src/sam3_parity.py`) | **No** (refusal still returns exit code 2; fail-closed behavior preserved) | **Yes** (on old code, `TorchPrecisionError` escaped unhandled from `sam3_parity.main`, failing the test) | N/A | N/A |
| **Fix 3: Probe fixture scratch containment & cleanup** (P2-new from `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md:32-37`) | `tests/precision_followup_probe.py:88, 94-137` (`prec-p3.diff:93-137`) | **Partially** (cleans `flux2_reference_smoke`, but sibling `sam3_parity` at line 56 retains `os.environ["TEMP"]`; line 88 uses `Path.cwd()` instead of `ROOT`) | **No** (all assertions and exit code checks unchanged) | **No** (no test added verifying cleanup of `scratch` on disk) | **Yes** (under root if cwd is root, cleaned in `finally` even if probe raises; caveat: uses `Path.cwd()`) | **No** (`shutil.rmtree` on Python 3.12 unlinks symlinks/junctions without recursing into target directories) |
| **Documentation Note: R5 wording update** (Note N4 from `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md:44`) | `configs/README.md:367` (`prec-p3.diff:10`) | N/A (Documentation clarification) | **No** (clarifies non-queueing refusal under `allow_tf32: true`) | N/A | N/A | N/A |

---

## Detailed Evaluation per Fix

### 1. Fix 1: DINO Loader Exception Chaining (Finding N1)
- **Source Finding:** `R3_DINO_FOLLOWUP_REVIEW_CLAUDE.md:22-32` (P3: owned DINO loader suppresses precise refusal reason).
- **Code Changes:**
  - `src/dino_settings.py:175-177`: Replaces `raise ConfigurationError(...) from None` with `except ValueError as error: raise ConfigurationError("DINO service configuration did not pass validation") from error`.
  - `tests/unit/test_dino_followup.py:108-112`: Adds `with pytest.raises(...) as refused:` and `assert isinstance(refused.value.__cause__, ValueError)`.
- **Answers to Questions:**
  1. *Does it fix the finding as a class (sibling forms in the same file)?*
     **Yes.** In `src/dino_settings.py:1-189`, lines 173-177 contain the only `try...except` block re-wrapping validation exceptions. Other validation checks in the file (such as `validate_contract` at lines 28-131, `if kind != "dino"` at line 167, `if raw is None` at line 171, and `require_dino_service_settings` at lines 183-188) raise directly without wrapping.
  2. *Can it change any refusal into acceptance or weaken any assertion?*
     **No.** Any invalid profile still raises `ConfigurationError("DINO service configuration did not pass validation")`. The change only binds `__cause__ = error`. The test assertion is strengthened, not weakened.
  3. *Does the new or changed test fail on the old code?*
     **Yes.** On the old code (`from None`), `refused.value.__cause__` was `None` because Python explicitly clears `__cause__` and sets `__suppress_context__ = True`. `assert isinstance(None, ValueError)` would raise `AssertionError`.

---

### 2. Fix 2: SAM 3 Parity Precision Startup Refusal Error Exit (Finding P1-new)
- **Source Finding:** `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md:23-30` (P3: `sam3_parity.main` lets precision refusal escape as uncaught exception).
- **Code Changes:**
  - `src/sam3_parity.py:29`: Imports `TorchPrecisionError`.
  - `src/sam3_parity.py:475-477`: Adds `TorchPrecisionError` to the caught exception tuple: `except (OSError, ValueError, Sam3ParityError, TorchPrecisionError) as error: print(f"SAM 3 parity failed: {type(error).__name__}", file=sys.stderr); return 2`.
  - `tests/unit/test_sam3_parity.py:282-299`: Adds `test_main_reports_precision_startup_refusal_as_error_exit`.
- **Answers to Questions:**
  1. *Does it fix the finding as a class (sibling forms in the same file)?*
     **Yes.** In `src/sam3_parity.py`, `initialize_owned_torch_precision` at line 103 is called outside the inner execution try-block (line 134). `main()` (lines 462-490) is the sole CLI entrypoint in `src/sam3_parity.py`. Catching `TorchPrecisionError` at line 475 ensures any startup precision refusal maps to exit code 2 and outputs the diagnostic message to `sys.stderr`.
  2. *Can it change any refusal into acceptance or weaken any assertion?*
     **No.** Refusal remains refusal (fail-closed). Rather than escaping as an unhandled crash or traceback, it returns exit code 2. It does not return 0 (pass) or write success evidence.
  3. *Does the new or changed test fail on the old code?*
     **Yes.** In `test_main_reports_precision_startup_refusal_as_error_exit`, `run_sam3_parity` is monkeypatched to raise `TorchPrecisionError("baseline differs")`. On old code, `sam3_parity.main` did not catch `TorchPrecisionError`, causing the exception to escape unhandled and fail the test.

---

### 3. Fix 3: Probe Fixture Scratch Tree Containment and Cleanup (Finding P2-new)
- **Source Finding:** `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md:32-37` (P3: FLUX reference-child probe leaks project tree into `TEMP`).
- **Code Changes:**
  - `tests/precision_followup_probe.py:88`: Defines `scratch = Path.cwd() / ".tmp" / "precision-probe" / ("reference-" + str(os.getpid()))`.
  - `tests/precision_followup_probe.py:94-137`: Encloses probe execution in `try: ... finally: shutil.rmtree(scratch, ignore_errors=True)`.
- **Answers to Questions:**
  1. *Does it fix the finding as a class (sibling forms in the same file)?*
     **Partially.**
     - In `case == "flux2_reference_smoke"` (lines 82-137), the leak is resolved: the directory is created under `.tmp` and removed in `finally`.
     - However, in `case == "sam3_parity"` (line 56), the sibling form `output = Path(os.environ["TEMP"]) / ("parity-" + str(os.getpid()))` remains. While `sam3_parity` stops early at line 59 before `output` is created, `os.environ["TEMP"]` remains in the file.
     - Additionally, line 88 uses `Path.cwd()` instead of `ROOT` (line 20 defines `ROOT = Path(__file__).resolve().parents[2]`). If the probe is invoked with a working directory other than the project root, `scratch` would be created outside the repository.
  2. *Can it change any refusal into acceptance or weaken any assertion?*
     **No.** All probe assertions (`assert reference._child(launch, os.getppid()) == 1` and `assert failure["error_type"] == "StopBeforeModelsError"`) are identical.
  3. *Does the new or changed test fail on the old code?*
     **No.** `prec-p3.diff` modifies the probe fixture script directly (`tests/fixtures/precision_followup_probe.py`). It does not add an automated regression test checking directory removal on disk. The probe test passed on old code and passes on new code (the defect on old code was a silent disk leak).
  4. *Is the scratch tree now under the project root and removed even when the probe body raises?*
     **Yes.** When running pytest from the project root (the standard workflow), `Path.cwd() / ".tmp" / "precision-probe"` is located under `<project_root>/.tmp/precision-probe/`. The `finally` block (line 137) executes `shutil.rmtree(scratch, ignore_errors=True)` unconditionally, ensuring deletion even if an exception or assertion error is raised.
  5. *Can the removal follow a link or junction (Python 3.12 shutil.rmtree)?*
     **No.** In Python 3.12, `shutil.rmtree` utilizes `os.scandir` with `follow_symlinks=False`. Directory symlinks and NTFS junctions are detected as symbolic links (`DirEntry.is_symlink() == True`). `shutil.rmtree` unlinks / removes the reparse point itself and does not recurse into target directories. Furthermore, if the top-level path itself is a link/junction, `shutil.rmtree` treats it as a non-directory link rather than traversing its contents.

---

### 4. Documentation Update: R5 Wording Note
- **Source Note:** `R3_PREC_A2_FOLLOWUP_REVIEW_CLAUDE.md:44` (Note N4).
- **Code Changes:**
  - `configs/README.md:367`: Updated from `"Under true, each process runs one scope at a time..."` to `"Under true, a process refuses an overlapping scope (it does not queue it)..."`.
- **Evaluation:** Accurately aligns documentation with system behavior (no silent serialization / queueing).

---

## Findings

No P0, P1, or P2 findings were observed. No blocking wrong results exist.
Three minor P3 findings are recorded below:

### Finding 1: `tests/precision_followup_probe.py:88`
- **Severity:** P3 (non-blocking)
- **File:Line:** `tests/precision_followup_probe.py:88`
- **Observed:** `scratch = Path.cwd() / ".tmp" / "precision-probe" / ("reference-" + str(os.getpid()))` relies on the process cwd being the project root.
- **Expected:** Robust containment using the module's resolved `ROOT` constant (`ROOT = Path(__file__).resolve().parents[2]`, line 20).
- **Minimal Fix:** Change `Path.cwd()` to `ROOT`.

### Finding 2: `tests/precision_followup_probe.py:56`
- **Severity:** P3 (non-blocking)
- **File:Line:** `tests/precision_followup_probe.py:56`
- **Observed:** Sibling case `sam3_parity` still specifies `output = Path(os.environ["TEMP"]) / ("parity-" + str(os.getpid()))`. Although `sam3_parity` stops before `mkdir` due to mocked `resolve_project_path`, reference to the host OS `TEMP` remains.
- **Expected:** Point to project-local `.tmp` directory: `output = ROOT / ".tmp" / "precision-probe" / ("parity-" + str(os.getpid()))`.
- **Minimal Fix:** Replace `Path(os.environ["TEMP"])` with `ROOT / ".tmp" / "precision-probe"`.

### Finding 3: `tests/fixtures/precision_followup_probe.py` / `prec-p3.diff`
- **Severity:** P3 (non-blocking)
- **File:Line:** `tests/precision_followup_probe.py:136-137`
- **Observed:** No test asserts that `scratch` was cleaned up after the probe executes.
- **Expected:** A test or test step asserting `assert not scratch.exists()` post-execution.
- **Minimal Fix:** Add a post-condition assertion in the test calling `precision_followup_probe.py`.

---

## Limitations and Unchecked Items
- **Static review only:** No commands were run (`pytest`, `python`, etc.) per instructions ("no code edits, run no commands").
- **Dynamic execution:** Dynamic Python 3.12 NTFS junction / symlink deletion was analyzed from standard library specifications rather than run live on the host filesystem.
- **External modules & environment:** No subagents, network tools, or external repositories were accessed.
