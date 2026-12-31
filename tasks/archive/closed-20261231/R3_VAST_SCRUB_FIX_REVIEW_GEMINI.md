> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review: Vast Scrub Delete-Path Fix (`b602535e`)

- **Reviewer:** Independent Second Reviewer (`gemini-3.8-flash`)
- **Target Commit:** `b602535ec453208652c6d63f94212f9c453afff0`
- **Component:** `src/image_correction/vast_host.py` (`scrub_paths`, `_cmd_scrub`, `resolve_in_root`, `SCRUB_ROOTS`)
- **Test Suite:** `tests/unit/test_vast_host_remote.py`
- **Methodology:** Static full-path semantic reasoning across Windows and Linux path contracts (no runtime tool execution per review constraints)
- **Verdict:** **RETURN** (P0 Blocking Finding: Data Loss Vulnerability)

---

## 1. Executive Summary

Commit `b602535e` addresses parent segment escapes (`..`) and symlink escapes in middle components of relative scrub paths by adding `".." in parts` checking and validating that `parent = resolve_in_root(root, "/".join(parts[:-1]))` stays within `scrub_root = resolve_in_root(root, parts[0])`.

While this successfully closes parent traversal and middle-component symlink escapes into external directories, **it introduces a critical P0 vulnerability when the scrub root itself (`runs` or `.tmp`) is an in-tree symlink or Windows directory junction pointing to a protected project directory** (e.g. `models/`, `.secrets/`, `.venv/`, `src/`). Because `resolve_in_root(root, parts[0])` resolves the symlink target inside the project root, it adopts the protected directory as the `scrub_root`. Consequently, nested scrub targets (e.g. `runs/w.bin` or `runs/sub`) validate successfully against `scrub_root` and are unlinked or recursively wiped via `os.walk`.

Per AGENTS.md section 13: a wrong deletion always blocks. The change must be **RETURNED** for remediation.

---

## 2. Findings

### Finding 1: P0 (BLOCKING) — Data Loss via In-Tree Symlink/Junction Scrub Root

- **Severity:** P0 (Wrong deletion / data loss of protected trees)
- **File:Line:** [`src/image_correction/vast_host.py:3771-3775`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/scrubrev-g/src/image_correction/vast_host.py#L3771-L3775)
- **Concrete Input:**
  ```python
  # Setup: root contains models/keep/w.bin, and runs is a symlink or directory junction to models
  os.symlink(tmp_path / "models", tmp_path / "runs", target_is_directory=True)
  vh.scrub_paths(tmp_path, ["runs/keep/w.bin"], [])
  # Or recursive directory target:
  vh.scrub_paths(tmp_path, ["runs/keep"], [])
  ```
- **Observed vs Expected:**
  - **Observed:**
    1. `parts` is `('runs', 'keep', 'w.bin')`. `parts[0]` is `'runs'`, which is in `SCRUB_ROOTS`.
    2. `len(parts) > 1` triggers line 3772: `scrub_root = resolve_in_root(root, parts[0])`.
    3. `resolve_in_root(root, "runs")` calls `(resolved_root / "runs").resolve()`. Because `runs` is a symlink pointing to `models`, `candidate` resolves to `<root>/models`. Since `<root>/models` is inside `resolved_root`, `resolve_in_root` succeeds and returns `<root>/models`.
    4. `scrub_root` is now `<root>/models`.
    5. Line 3773: `parent = resolve_in_root(root, "runs/keep")` resolves to `<root>/models/keep`.
    6. Line 3774: `parent.is_relative_to(scrub_root)` evaluates `(<root>/models/keep).is_relative_to(<root>/models)`, which is `True`.
    7. Line 3778: `target = parent / "w.bin"` resolves to `<root>/models/keep/w.bin`.
    8. Line 3782: `target.unlink()` unlinks `<root>/models/keep/w.bin`.
    9. In the directory case (`runs/keep`), lines 3787–3800 recursively walk `<root>/models/keep` and delete all model files and subdirectories.
  - **Expected:**
    The operation must fail closed with `VastHostError`. A scrub root (`.tmp`, `runs`) must never follow a symlink to re-anchor the scrub scope to an arbitrary project directory (`models/`, `.venv/`, `.secrets/`, `src/`).
- **Impact:**
  Catastrophic silent deletion of model weights, virtual environment runtimes, secret tokens (`.secrets/`), or source code. Directly violates CLAUDE.md / AGENTS.md section 6 and requirements R-198, R-212.
- **Minimal Fix:**
  Do not resolve `parts[0]` through symlinks to determine `scrub_root`. Define `scrub_root` as `base / parts[0]` directly. For nested targets (`len(parts) > 1`), disallow the root from being a symlink:
  ```python
  scrub_root = base / parts[0]
  if scrub_root.is_symlink():
      raise VastHostError(f"scrub root {parts[0]} cannot be a symlink")
  if len(parts) > 1:
      parent = resolve_in_root(root, "/".join(parts[:-1]))
      if parent != scrub_root and not parent.is_relative_to(scrub_root):
          raise VastHostError("scrub target resolves outside its scrub root")
  else:
      parent = base
  ```
  *(Note: When `len(parts) == 1`, e.g. `relatives = ["runs"]`, line 3781 already safely unlinks the symlink `runs` without following it).*
- **Bug Class:** Symlink / junction resolution bypass (confused deputy root re-anchoring).
- **Siblings Probed:**
  - Scrub root pointing out-of-tree (e.g. `runs -> /opt/other`): correctly rejected by `resolve_in_root` (`candidate.is_relative_to(resolved_root)` fails).
  - Scrub root pointing in-tree to protected trees (`runs -> models`, `.tmp -> .secrets`, `.tmp -> .venv`): **VULNERABLE (P0)**.
  - Scrub root as Windows directory junction pointing in-tree: **VULNERABLE (P0)**.
  - Top-level scrub root removal (`relatives = ["runs"]`): safe (unlinks symlink itself).

---

## 3. Comprehensive Target Form Probe & Analysis

Analysis covers both Windows (NTFS / Win32 path normalization) and Linux (POSIX) semantics:

| Probe Form | Concrete Input | Analysis & Execution Path | Status |
| :--- | :--- | :--- | :--- |
| **`.`** | `"."` | `PurePosixPath(".").parts == ()`. Caught by `if not parts`: raises `VastHostError`. | **CLEAN** (Fail-closed) |
| **Empty parts** | `""` | `parts == ()`. Caught by `if not parts`: raises `VastHostError`. | **CLEAN** (Fail-closed) |
| **Empty segments** | `"runs//sub"` | `PurePosixPath` collapses consecutive slashes to `('runs', 'sub')`. Valid path under `runs`. | **CLEAN** |
| **Trailing slash (root)** | `"runs/"`, `".tmp/"` | `parts == ('runs',)`. `len(parts) == 1`. Empties and rmdirs `runs`. | **CLEAN** |
| **Trailing slash (sub)** | `"runs/sub/"` | `parts == ('runs', 'sub')`. Empties and rmdirs `runs/sub`. | **CLEAN** |
| **Trailing slash (link)**| `"runs/link_dir/"` | `parts == ('runs', 'link_dir')`. `target = parent / "link_dir"`. `target.is_symlink()` is True; unlinked without traversal. | **CLEAN** |
| **`runs/./x`** | `"runs/./x"` | `PurePosixPath` normalizes `.` away -> `('runs', 'x')`. Valid nested target under `runs`. | **CLEAN** |
| **`runs/./../models`** | `"runs/./../models"` | `parts == ('runs', '..', 'models')`. `".." in parts` triggers `VastHostError`. | **CLEAN** (Fail-closed) |
| **Mixed separators** | `"runs\\sub/file"` | `relative.replace("\\", "/")` standardizes all separators before parsing and in `resolve_in_root`. | **CLEAN** |
| **Windows drive letter** | `"C:/x"`, `"C:x"`, `"C:\\x"` | `parts[0]` is `'C:'` or `'C:x'`. `parts[0] not in SCRUB_ROOTS` triggers `VastHostError`. | **CLEAN** (Fail-closed) |
| **Windows UNC** | `"//server/share"`, `"\\\\srv\\sh"` | `parts[0]` is `'//server'` or `'//'`. `parts[0] not in SCRUB_ROOTS` triggers `VastHostError`. | **CLEAN** (Fail-closed) |
| **Windows NT prefix** | `"\\\\?\\C:\\runs"` | `parts[0]` is `'//?'` or `'/'`. `parts[0] not in SCRUB_ROOTS` triggers `VastHostError`. | **CLEAN** (Fail-closed) |
| **POSIX Root** | `"/runs"`, `"/etc"` | `parts[0]` is `'/'`. `parts[0] not in SCRUB_ROOTS` triggers `VastHostError`. | **CLEAN** (Fail-closed) |
| **Case variant root** | `"RUNS"`, `".TMP"`, `"Runs/x"` | Tuple membership check `parts[0] in (".tmp", "runs")` is exact match. Raises `VastHostError`. | **CLEAN** (Fail-closed) |
| **Case variant child** | `"runs/FILE.BIN"` | On Windows NTFS, case resolves within `runs/`. Cannot escape scrub root. | **CLEAN** |
| **Root is link (out-of-tree)** | `runs -> /opt/models` | `len(parts) > 1`: `resolve_in_root(root, "runs")` fails `is_relative_to(resolved_root)`. Raises `VastHostError`. | **CLEAN** (Fail-closed) |
| **Root is link (in-tree)** | `runs -> models` | `resolve_in_root` resolves to `models`. Nested target `runs/w.bin` deletes `models/w.bin`. | **DEFECT (P0)** |
| **Root is junction** | `runs -> D:\models` | Windows junction in-tree resolves to `models`, deleting `models/w.bin`. | **DEFECT (P0)** |
| **Middle segment link** | `runs/link/file` (`link -> models`) | `parent = resolve_in_root(root, "runs/link")` resolves to `models`. `parent.is_relative_to(scrub_root)` is False. Raises `VastHostError`. | **CLEAN** (Fail-closed) |
| **Leaf link to file** | `runs/l -> models/w.bin` | `target = parent / "l"`. `target.is_symlink()` is True -> `target.unlink()` removes link only. Target intact. | **CLEAN** |
| **Leaf link to dir** | `runs/l -> models/dir` | `target = parent / "l"`. `target.is_symlink()` is True -> `target.unlink()` removes link only. Directory untouched. | **CLEAN** |
| **Dangling leaf link** | `runs/broken -> missing` | `target.is_symlink()` is True -> `target.unlink()` cleans up broken symlink. | **CLEAN** |
| **`os.walk` with links** | `runs/dir` containing links | `topdown=False, followlinks=False`. Dir links appear in `directories` and are unlinked without traversal; file links unlinked in `files`. | **CLEAN** |
| **Secret-name branch** | `secret_names=["../k"]` | `_SECRET_NAME_PATTERN` (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`) rejects `..`, slashes, backslashes, leading dots. | **CLEAN** (Fail-closed) |
| **Secret-name leaf link** | `.secrets/k -> /etc/passwd` | `path.is_symlink()` is True -> `path.unlink()` unlinks symlink only. Target file untouched. | **CLEAN** |
| **TOCTOU race** | Pre-unlink link swap | Ephemeral single-tenant Vast instance destroyed after run. No unprivileged concurrent access. `is_symlink()` pre-check mitigates. | **CLEAN** (Negligible) |

---

## 4. Targeted Mutation Analysis

Three mutants were reasoned through against the new lines in `b602535e`:

1. **Mutant 1 (Line 3766: Remove `".." in parts"` check):**
   ```python
   - if not parts or parts[0] not in SCRUB_ROOTS or ".." in parts:
   + if not parts or parts[0] not in SCRUB_ROOTS:
   ```
   *Analysis & Test Kill:*
   Target `"runs/../models/w.bin"` falls through to line 3773 where `resolve_in_root` raises `VastHostError("path must be relative to the project root without parent segments")`.
   However, `test_scr_scrub_refuses_parent_segments_without_touching_the_target` asserts `pytest.raises(vh.VastHostError, match="scrub is limited")`. The mismatched regex kills Mutant 1.

2. **Mutant 2 (Line 3774: Remove containment check):**
   ```python
   - if parent != scrub_root and not parent.is_relative_to(scrub_root):
   -     raise VastHostError("scrub target resolves outside its scrub root")
   + if False:
   +     raise VastHostError("scrub target resolves outside its scrub root")
   ```
   *Analysis & Test Kill:*
   For input `["runs/link/w.bin"]` where `runs/link -> models/keep`, `parent` resolves to `models/keep` and `target.unlink()` unlinks `models/keep/w.bin`.
   Killed by `test_scr_scrub_refuses_a_file_behind_a_link_out_of_the_root` which asserts `pytest.raises(vh.VastHostError, match="outside its scrub root")` and `assert (outside / "w.bin").is_file()`.

3. **Mutant 3 (Line 3771: Change `len(parts) > 1` to `len(parts) > 2`):**
   ```python
   - if len(parts) > 1:
   + if len(parts) > 2:
   ```
   *Analysis & Test Kill:*
   For two-component targets like `["runs/link"]`, `len(parts) == 2` falls into `else: parent = base`, setting `target = <root> / "link"` instead of `<root>/runs/link`.
   Killed by `test_scr_scrub_refuses_a_file_behind_a_link_out_of_the_root` line 97: `vh.scrub_paths(tmp_path, ["runs/link"], []); assert not (tmp_path / "runs/link").exists()` fails because `<root>/runs/link` is not unlinked.

---

## 5. Review Verdict & Recommendations

### Verdict: **RETURN**

Per project working rules (AGENTS.md section 13):
- Only P0–P2 defects block review.
- A wrong deletion or data loss defect **always blocks**.
- Finding 1 is a verified P0 data loss defect.

### Action Items for Implementer:
1. Fix Finding 1 in `scrub_paths`:
   - Bind `scrub_root = base / parts[0]` directly without resolving `parts[0]` via `resolve_in_root`.
   - Reject any target where `len(parts) > 1` and `scrub_root.is_symlink()` is true (`raise VastHostError(f"scrub root {parts[0]} cannot be a symlink")`).
2. Add a targeted regression test in `tests/unit/test_vast_host_remote.py`:
   - Set up `runs` as a symlink pointing to `models`.
   - Call `vh.scrub_paths(tmp_path, ["runs/w.bin"], [])`.
   - Assert `VastHostError` is raised and `models/w.bin` remains intact.
   - Also assert on Windows with directory junction where symlink creation is not permitted.
