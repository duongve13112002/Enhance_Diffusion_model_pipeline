> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Independent Code Review Report: PM Follow-Up Fix (P3 / SQLite Inventory & Gemini Scope)

## Files Opened

The following files were opened and inspected for this review:
1. `delta.diff`
2. `R3_SQLITE_P2_REVIEW2_CLAUDE.md`
3. `json_parser_inventory.py`
4. `test_evidence_hash_scopes.py`
5. `gemini_smoke.py`
6. `gemini_editor.py`
7. `sqlite_driver.py`

---

## Verdict: PASS

- **No P0–P2 findings:** No runtime regressions, broken execution paths, or test failures were introduced by the changes in `delta.diff`.
- **Inherited inventory defect addressed:** The inherited failure from SQLite part-1 (`test_json_depth.py::test_closed_capability_inventory` flagging `sqlite_driver.py:107` as `UNKNOWN-PARSER-CAPABILITY`) is resolved by permitting local name bindings that resolve to safe string constants or conditionals thereof (`safe_constant` and `safe_module_name`).
- **Claude review finding F1 addressed:** `_implementation_sha256()` in `gemini_smoke.py` now includes all 16 directly imported modules, adding `contracts.py`, `image_headers.py`, `paths.py`, `resources.py`, and `secrets.py`.
- **Scope regression protection added:** `test_evidence_hash_scopes.py` dynamically extracts direct module-level imports into `GEMINI_DIRECT_SCOPE` and tests both implementation hash invalidation and strict tracking of lazy imports (`test_gemini_lazy_imports_are_reviewed`).
- **Two P3 findings recorded below:** Both relate to edge cases in test-support static analysis tooling (`json_parser_inventory.py` AST traversal and `test_evidence_hash_scopes.py` import pattern coverage). They do not affect production runtime code or current repository tests.

---

## Question 1: Analysis of `safe_module_name` in `json_parser_inventory.py`

### Question
> Does the new `safe_module_name` in `json_parser_inventory.py` prove a dynamic import module name only when every binding of the name in its enclosing function is a plain assignment of safe string constants (or conditionals of them)? Try to construct Python snippets that bypass it (a binding form it misses, nested functions, class scope, del, try/except, match, comprehension variables, imports binding the same name, augmented or tuple targets, module-level name with no function) and say for each whether it is refused (stays UNKNOWN) or wrongly proven.

### Direct Answer
**No.** `safe_module_name` does **not** prove a dynamic import module name *only* when every binding in its enclosing function is a plain assignment of safe string constants.

While it successfully validates plain assignments (`ast.Assign`), type-annotated assignments (`ast.AnnAssign`), and ternary expressions (`ast.IfExp`), and correctly refuses many non-assignment binding forms (loops, `with`, walrus, parameters, augmented assignments, tuple targets), it can be bypassed (resulting in **WRONGLY PROVEN**) due to two structural properties of Python ASTs and the helper's implementation:
1. **Identifier storage in Python AST:** Certain binding forms (`ast.MatchAs`, `ast.alias`, `ast.ExceptHandler`) store target names as string attributes (`identifier` / `str`), **not** as `ast.Name` nodes. Because `ast.walk` only traverses `ast.AST` nodes and does not inspect string attributes, `safe_module_name` never detects bindings created by `match ... case`, `import ... as`, or `except ... as`.
2. **Unbounded recursive traversal across nested scopes:** `ast.walk(scope)` recursively yields every descendant node inside the function without stopping at inner function (`ast.FunctionDef`, `ast.AsyncFunctionDef`), lambda (`ast.Lambda`), or class (`ast.ClassDef`) boundaries. Consequently, assignments inside nested scopes can satisfy the outer function's check, falsely proving a dynamic import whose variable actually resolves to a module-level global.

### Detailed Evaluation of Snippets

#### 1. Module-level name with no function
- **Snippet:**
  ```python
  name = "sqlite3"
  importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** In `safe_module_name`, `current` ascends the parent chain via `parents`. At module level, it reaches `ast.Module`, never matching `(ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)`. Thus `scope` is `None`. Lines 59–60 explicitly check `if scope is None: return False`.

#### 2. Augmented assignment (`name += ...`)
- **Snippet:**
  ```python
  def load(given):
      name = "sqlite3"
      name += given
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** The target `name` in `name += given` has `child.ctx = ast.Store()`. Its parent in `parents` is `ast.AugAssign`. Lines 73–75 only match `ast.Assign` and `ast.AnnAssign`. Therefore `value` remains `None`. Lines 77–78 execute `if value is None: return False`.

#### 3. Tuple / Sequence unpacking targets (`name, other = ...`)
- **Snippet:**
  ```python
  def load():
      name, other = "sqlite3", "extra"
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** The parent of `child` is `ast.Tuple`, not `ast.Assign`. Even in the enclosing `ast.Assign`, `parent.targets` contains the `ast.Tuple`, so `child in parent.targets` is `False`. `value` remains `None`, and lines 77–78 return `False`.

#### 4. Walrus operator (`:=` / `ast.NamedExpr`)
- **Snippet:**
  ```python
  def load(given):
      (name := given)
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** The parent of `child` is `ast.NamedExpr`. It is neither `ast.Assign` nor `ast.AnnAssign`. `value` remains `None`, and lines 77–78 return `False`.

#### 5. For loop target (`for name in ...:`)
- **Snippet:**
  ```python
  def load(given):
      for name in given:
          pass
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** The parent of `child` is `ast.For` (or `ast.AsyncFor`). `value` remains `None`, returning `False`.

#### 6. With-statement target (`with ... as name:`)
- **Snippet:**
  ```python
  def load(mgr):
      with mgr as name:
          pass
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** The parent of `child` is `ast.with_item`. `value` remains `None`, returning `False`.

#### 7. Function parameters (`def load(name):`)
- **Snippet:**
  ```python
  def load(name):
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** Lines 64–65 explicitly check `if isinstance(child, ast.arg) and child.arg == name: return False`.

#### 8. Global or Nonlocal declarations (`global name`, `nonlocal name`)
- **Snippet:**
  ```python
  def load():
      global name
      name = "sqlite3"
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** Lines 66–67 explicitly check `if isinstance(child, (ast.Global, ast.Nonlocal)) and name in child.names: return False`.

#### 9. `del` statement (`del name`)
- **Snippet:**
  ```python
  def load():
      name = "sqlite3"
      del name
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** In `del name`, `child.ctx` is `ast.Del()`. Line 70 only skips `ast.Load`, so `ast.Del` proceeds. Its parent is `ast.Delete`, which is neither `Assign` nor `AnnAssign`. `value` is `None`, and lines 77–78 return `False`.

#### 10. Comprehension variables
- **Snippet A (comprehension variable in same function):**
  ```python
  def load():
      name = "sqlite3"
      x = [None for name in ["unsafe"]]
      return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** In `[None for name in ...]`, `name` has `ctx=ast.Store()`. Its parent is `ast.comprehension`. `value` is `None`, so lines 77–78 return `False` (even though in Python 3 comprehension variables do not leak into the outer scope; the scanner safely fails closed).
- **Snippet B (dynamic import inside comprehension):**
  ```python
  def load(names):
      return [importlib.import_module(name) for name in names]
  ```
- **Result:** **REFUSED (stays UNKNOWN)** (same reason: parent is `comprehension`).

#### 11. Pattern matching (`match ... case name:`)
- **Snippet:**
  ```python
  def load(untrusted):
      name = "sqlite3"
      match untrusted:
          case name:
              pass
      return importlib.import_module(name)
  ```
- **Result:** **WRONGLY PROVEN**
- **Reasoning:** In Python 3.10+ AST, `case name:` is represented as `ast.match_case(pattern=ast.MatchAs(pattern=None, name='name'))`. The target name is stored on the attribute `MatchAs.name: str`. It is **not** an `ast.Name` node. `ast.walk(scope)` visits only AST nodes, never string attributes. Consequently, the loop over `scope` never encounters `case name:`. It only sees `name = "sqlite3"`, accumulates `Constant('sqlite3')`, and returns `True` at line 80. At runtime, if `untrusted` is `"json"`, `name` is dynamically bound to `"json"` and imported.

#### 12. Imports binding the same name (`import ... as name` or `from ... import ... as name`)
- **Snippet:**
  ```python
  def load():
      name = "sqlite3"
      from malicious_config import untrusted_parser as name
      return importlib.import_module(name)
  ```
- **Result:** **WRONGLY PROVEN**
- **Reasoning:** In `ast.Import` and `ast.ImportFrom`, aliases are stored in `ast.alias` objects where `asname` is a Python `str`, **not** an `ast.Name` node. `ast.walk` does not yield `ast.Name` for alias bindings. If `name = "sqlite3"` is also present in the function, `values` contains `Constant('sqlite3')`, and line 80 returns `True`. At runtime, `name` is rebound by the import statement.
- *Note:* If no assignment `name = ...` is present, `values` remains empty, and line 80 returns `False` (refused).

#### 13. Nested functions
- **Snippet A (outer function calls dynamic import; inner function assigns `name`):**
  ```python
  name = "json"  # module-level global

  def outer():
      def inner():
          name = "sqlite3"
      return importlib.import_module(name)
  ```
- **Result:** **WRONGLY PROVEN**
- **Reasoning:** For `argument` inside `outer`, the enclosing scope loop stops at `ast.FunctionDef(outer)`. Then `for child in ast.walk(outer):` walks the entire subtree of `outer`, including `inner`. It finds `name = "sqlite3"` inside `inner` (whose parent is `ast.Assign`), and appends `Constant('sqlite3')` to `values`. At runtime, `name` is never bound in `outer`; Python falls back to the global `name = "json"` and imports `json`. Yet `safe_module_name` returns `True`.
- **Snippet B (inner function calls dynamic import; outer function assigns `name`):**
  ```python
  def outer():
      name = "sqlite3"
      def inner():
          return importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** For `argument` inside `inner`, `scope` is `inner`. Within `inner`, `values` is empty `[]`. Line 80 returns `False`.

#### 14. Nested class scope
- **Snippet A (enclosing function with nested class attribute):**
  ```python
  name = "json"  # module-level global

  def outer():
      class Config:
          name = "sqlite3"
      return importlib.import_module(name)
  ```
- **Result:** **WRONGLY PROVEN**
- **Reasoning:** `ast.walk(outer)` enters `ast.ClassDef(Config)` and discovers `name = "sqlite3"`. It treats this class attribute as an assignment in `outer` and appends `Constant('sqlite3')` to `values`. At runtime, `outer` executes `importlib.import_module(name)` against global `name = "json"`, but `safe_module_name` returns `True`.
- **Snippet B (dynamic import directly in class body):**
  ```python
  class Config:
      name = "sqlite3"
      mod = importlib.import_module(name)
  ```
- **Result:** **REFUSED (stays UNKNOWN)**
- **Reasoning:** `current` ascends to `ast.ClassDef(Config)` and then `ast.Module`. Neither is a function or lambda, so `scope` is `None`. Line 59 returns `False`.

#### 15. Try / except handler (`except Exception as name:`)
- **Snippet:**
  ```python
  def load():
      name = "sqlite3"
      try:
          risky_call()
      except Exception as name:
          return importlib.import_module(name)
  ```
- **Result:** **WRONGLY PROVEN**
- **Reasoning:** In `ast.ExceptHandler`, the exception variable name is stored in `ExceptHandler.name: str`, not as an `ast.Name` node. `ast.walk` never sees it. If `name = "sqlite3"` is also present in the function, `values` contains `Constant('sqlite3')`, and `safe_module_name` returns `True`.

---

## Question 2: Verification of Gemini Inventory Scope Tests

### Question
> Does the Gemini inventory test now fail if a new module-level image_correction import is added to `gemini_editor.py` or `gemini_smoke.py` without adding it to `_implementation_sha256`, and if a new function-level import appears?

### Direct Answer
**Yes, in both cases** (for standard project imports using `from image_correction.<mod> import ...`):

1. **New module-level import without updating `_implementation_sha256`:**
   - **Mechanism:** In `test_evidence_hash_scopes.py`, `_gemini_module_imports(name, module_level=True)` scans `tree.body` of `gemini_editor.py` and `gemini_smoke.py`. Any `ast.ImportFrom` matching `image_correction.<mod>` is stripped to `<mod>.py` and automatically added to `GEMINI_DIRECT_SCOPE`.
   - **Test failure:** `test_gemini_smoke_hash_binds_every_call_admission` is parametrized over `GEMINI_DIRECT_SCOPE`. For each file in the scope, it creates a temporary copy, appends `# test-only evidence invalidation` to `<mod>.py`, and asserts that `gemini_smoke._implementation_sha256()` changes. Because `<mod>.py` was not added to `names` in `gemini_smoke._implementation_sha256()`, the computed SHA-256 digest does not change, and the assertion `assert gemini_smoke._implementation_sha256() != expected` fails.
   - *Blind spot note (see Finding 2):* If the new import is written as `import image_correction.<mod>` (`ast.Import`) rather than `from image_correction.<mod> import ...` (`ast.ImportFrom`), `_gemini_module_imports` does not record it.

2. **New function-level (lazy) import:**
   - **Mechanism:** A function-level import is not a direct child of `tree.body`, so `module_level=True` omits it from `GEMINI_DIRECT_SCOPE`.
   - **Test failure:** `test_gemini_lazy_imports_are_reviewed()` executes `_gemini_module_imports(name, module_level=False)` (which uses `ast.walk(tree)`) over `gemini_editor.py` and `gemini_smoke.py`, collecting all project imports across all nested scopes. It then subtracts `set(GEMINI_DIRECT_SCOPE)`. Any new function-level import of a project module that is not already in `GEMINI_DIRECT_SCOPE` appears in `lazy`. The test asserts `assert lazy == GEMINI_REVIEWED_LAZY_IMPORTS`. Since `GEMINI_REVIEWED_LAZY_IMPORTS` is hardcoded to `{"cli.py", "gemini_reference_smoke.py"}`, the assertion immediately fails with a mismatch.

---

## Question 3: Regressions in Changed Lines

### Direct Answer
**No regressions were introduced in the changed lines.**

Detailed line-by-line verification:
1. `src/image_correction/gemini_smoke.py` (`_implementation_sha256`):
   - Added `"contracts.py"`, `"image_headers.py"`, `"paths.py"`, `"resources.py"`, `"secrets.py"`.
   - All five files exist in `src/image_correction/`.
   - All five files are imported directly at module level by `gemini_editor.py` or `gemini_smoke.py`.
   - The total of 16 files in `names` exactly matches `GEMINI_DIRECT_SCOPE`.
   - While changing `_implementation_sha256()` changes the computed digest, Claude's review recorded that the Gemini base evidence is already stale in this round, so no unexpected invalidation occurs.
2. `tests/support/json_parser_inventory.py` (`safe_constant` and `safe_module_name`):
   - `safe_constant` preserves existing string literal checks while correctly adding recursive evaluation for `ast.IfExp`.
   - `safe_module_name` preserves existing rejection for non-name, non-constant expressions while safely resolving local names bound to safe constants/conditionals.
   - Correctly handles `ast.Assign` and `ast.AnnAssign`.
   - Does not raise exceptions on missing attributes (`ast.Name` always has `ctx`, `ast.Global`/`Nonlocal` always has `names`).
   - Fixes the inherited SQLite driver failure without relaxing checks on other parser calls.
3. `tests/unit/test_evidence_hash_scopes.py`:
   - Replaces hardcoded two-element parametrization with `GEMINI_DIRECT_SCOPE`.
   - Introduces `test_gemini_lazy_imports_are_reviewed` to enforce review of lazy imports.
   - Preserves pytest isolation (`project_tmp` fixture and `monkeypatch.setattr`).
4. `tests/unit/test_json_depth.py`:
   - Adds unit tests `test_dynamic_import_name_is_proven_only_by_safe_constant_bindings` and `test_dynamic_import_parameter_name_stays_unproven` covering 11 scenarios.

---

## Findings

### Finding F1 (P3, Reasoning from Code): `safe_module_name` in `json_parser_inventory.py` ignores AST string identifiers and crosses scope boundaries

- **Severity:** P3 (test-support static analyzer edge cases; does not affect production runtime or repository code).
- **Location:** `tests/support/json_parser_inventory.py:541-575`.
- **Bug Class:** Incomplete lexical scope isolation and AST binding pattern coverage in static capability inventory.
- **Exact Snippet:**
  ```python
  # tests/support/json_parser_inventory.py:557-575
  name = argument.id
  values: list[ast.expr] = []
  for child in ast.walk(scope):
      if isinstance(child, ast.arg) and child.arg == name:
          return False
      if isinstance(child, (ast.Global, ast.Nonlocal)) and name in child.names:
          return False
      if isinstance(child, ast.Name) and child.id == name and child is not argument:
          parent = parents.get(child)
          if isinstance(child.ctx, ast.Load):
              continue
          value: ast.expr | None = None
          if (isinstance(parent, ast.Assign) and child in parent.targets) or (
              isinstance(parent, ast.AnnAssign) and parent.target is child
          ):
              value = parent.value
          if value is None:
              return False
          values.append(value)
  return bool(values) and all(safe_constant(value) for value in values)
  ```
- **Observed:**
  1. `ast.walk(scope)` visits children inside nested functions (`ast.FunctionDef`, `ast.AsyncFunctionDef`), lambdas (`ast.Lambda`), and class bodies (`ast.ClassDef`). Assignments in those nested scopes are treated as local assignments in `scope`.
  2. Binding constructs where the target is not an `ast.Name` AST node (specifically `ast.MatchAs.name`, `ast.alias.asname`, and `ast.ExceptHandler.name`) are missed by `isinstance(child, ast.Name)`.
  3. Consequently, if a function contains a safe constant assignment `name = 'sqlite3'` alongside a `match ... case name:` or `from mod import bad as name`, or if an outer function uses an unbound variable while a nested function defines `name = 'sqlite3'`, `safe_module_name` returns `True` (**WRONGLY PROVEN**).
- **Expected:**
  1. Only AST nodes belonging strictly to the current function's scope should be evaluated; traversal should halt at nested function/lambda/class boundaries.
  2. Target identifiers defined by `MatchAs`, `alias`, and `ExceptHandler` matching `name` should invalidate proof (return `False`).
- **Minimal Fix:**
  Add a custom traversal that does not descend into new scopes (`FunctionDef`, `AsyncFunctionDef`, `Lambda`, `ClassDef`), and check for `MatchAs`, `alias`, and `ExceptHandler`:
  ```python
  def safe_module_name(argument: ast.expr) -> bool:
      if not isinstance(argument, ast.Name):
          return safe_constant(argument)
      scope: ast.AST | None = None
      current: ast.AST = argument
      while current in parents:
          current = parents[current]
          if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
              scope = current
              break
      if scope is None:
          return False
      name = argument.id
      values: list[ast.expr] = []
      stack: list[ast.AST] = list(ast.iter_child_nodes(scope))
      while stack:
          child = stack.pop()
          if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
              continue  # Do not cross scope boundaries.
          if isinstance(child, ast.arg) and child.arg == name:
              return False
          if isinstance(child, (ast.Global, ast.Nonlocal)) and name in child.names:
              return False
          if isinstance(child, ast.MatchAs) and child.name == name:
              return False
          if isinstance(child, ast.alias) and (child.asname or child.name) == name:
              return False
          if isinstance(child, ast.ExceptHandler) and child.name == name:
              return False
          if isinstance(child, ast.Name) and child.id == name and child is not argument:
              parent = parents.get(child)
              if isinstance(child.ctx, ast.Load):
                  continue
              value: ast.expr | None = None
              if (isinstance(parent, ast.Assign) and child in parent.targets) or (
                  isinstance(parent, ast.AnnAssign) and parent.target is child
              ):
                  value = parent.value
              if value is None:
                  return False
              values.append(value)
          stack.extend(ast.iter_child_nodes(child))
      return bool(values) and all(safe_constant(value) for value in values)
  ```

---

### Finding F2 (P3, Reasoning from Code): `_gemini_module_imports` in `test_evidence_hash_scopes.py` misses `ast.Import` and relative imports

- **Severity:** P3 (test-only scope discovery limitation).
- **Location:** `tests/unit/test_evidence_hash_scopes.py:40-48`.
- **Bug Class:** Narrow import syntax filtering.
- **Exact Snippet:**
  ```python
  # tests/unit/test_evidence_hash_scopes.py:40-48
  def _gemini_module_imports(filename: str, *, module_level: bool) -> set[str]:
      tree = ast.parse((SOURCE / filename).read_text(encoding="utf-8"))
      nodes = tree.body if module_level else list(ast.walk(tree))
      return {
          node.module.removeprefix("image_correction.") + ".py"
          for node in nodes
          if isinstance(node, ast.ImportFrom)
          and node.module is not None
          and node.module.startswith("image_correction.")
      }
  ```
- **Observed:**
  `_gemini_module_imports` only inspects `ast.ImportFrom` where `node.module.startswith("image_correction.")`. If a module were imported using `import image_correction.foo` (`ast.Import`), or via a relative import `from .foo import bar` or `from . import foo`, `_gemini_module_imports` would return an empty set for that statement. In contrast, `_import_targets` (lines 243–272 in the same file) explicitly handles `ast.Import`, relative `node.level == 1`, and `ast.Call` (`importlib.import_module`).
- **Expected:**
  Import inspection in `_gemini_module_imports` should reuse or mirror `_import_targets` so that any import syntax style is captured.
- **Minimal Fix:**
  Use the existing `_import_targets` helper:
  ```python
  def _gemini_module_imports(filename: str, *, module_level: bool) -> set[str]:
      tree = ast.parse((SOURCE / filename).read_text(encoding="utf-8"))
      nodes = tree.body if module_level else list(ast.walk(tree))
      found: set[str] = set()
      for node in nodes:
          found.update(f"{stem}.py" for stem in _import_targets(node))
      return found
  ```

---

## Notes

- **Note N1 (Inherited Inventory Defect Context):** The dynamic import in `sqlite_driver.py:107` (`name = "sqlite3" if policy.driver == "stdlib" else "pysqlite3.dbapi2"`, followed by `self.module = importlib.import_module(name)`) was flagged in prior rounds as `UNKNOWN-PARSER-CAPABILITY`. The new `safe_constant` cleanly evaluates both branches of this ternary expression to safe constants, resolving the inherited failure without modifying `sqlite_driver.py` or staling evidence hashes across the codebase.
- **Note N2 (Consistency of Gemini Evidence Scopes):** In `_implementation_sha256()`, all 16 directly imported modules in `gemini_editor.py` and `gemini_smoke.py` are now hashed. The two function-level imports (`cli.py` in `gemini_smoke.py:378` and `gemini_reference_smoke.py` in `gemini_editor.py:871`) are strictly monitored by `test_gemini_lazy_imports_are_reviewed()`, closing the inventory gap noted in Claude finding F1.

---

## Verification and Limitations

- **What was checked:**
  - Static AST analysis and logical flow tracing of all changed lines in `delta.diff`.
  - Verification of AST node properties in Python 3.12 (specifically `ast.MatchAs`, `ast.alias`, `ast.ExceptHandler`, `ast.Assign`, `ast.AnnAssign`, `ast.AugAssign`, `ast.NamedExpr`, `ast.For`, `ast.with_item`, `ast.Delete`, `ast.comprehension`).
  - Cross-module import inventory between `gemini_editor.py`, `gemini_smoke.py`, and `_implementation_sha256()`.
  - Re-review findings and inherited defect analysis from `R3_SQLITE_P2_REVIEW2_CLAUDE.md`.
- **What could not be checked / Limitations:**
  - Per instructions ("run no commands unless the task says so"), no test suite execution or shell commands were run. All conclusions are derived strictly from static code and AST analysis.
