# Cross-Family Delta Review: R3-E3 Fix 3 (10bdd98..ea713d8)

**Reviewer Model:** Gemini 3.8 Flash (High)  
**Task Under Review:** R3-E3 Fix 3 (E2 deployment import isolation for EmbeddingGemma 2 service in `.venv-embedding-gemma2`)  
**Author:** Codex GPT-6.1 Sol (`gpt-6.1-sol`)  
**Scope of Review:** Delta commit range `10bdd98..ea713d8` across 16 files, evaluating runtime import decoupling, CLI command contract preservation, Gemini provider selection integrity, the dynamic dependency profile blocker, test suite adaptation, and the E3 harness child entrypoint.

---

## 1. Executive Summary & Adversarial Audit

The defect on commit `10bdd98` was that `image_correction/cli.py` imported `correction_production` at module level, which transitively chained through `requirement_runtime` to `gemini_flash_lite_planner` and executed `from google import genai`. Because `.venv-embedding-gemma2` intentionally excludes `google-genai` (which belongs solely to the editor/hosted Gemini profile), invoking any command via `image_correction.cli`—including the documented `embedding-serve` and `embedding-bootstrap`—failed during module import with `ModuleNotFoundError: No module named 'google'`.

GPT-6.1 Sol resolved this by:
1. Moving heavy and provider-specific runtime imports into the specific command handler functions in [`cli.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__cli.py).
2. Deferring optional Gemini planner and editor imports in [`requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__requirement_runtime.py) and [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__correction_production.py) to execute only when the Gemini fallback or `gemini_interactions` route protocol is explicitly enabled and configured.
3. Adding a dynamic profile admission blocker in [`cli_profile_probe.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__helpers__cli_profile_probe.py) and tests in [`test_cli_dependency_profiles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_cli_dependency_profiles.py).
4. Updating existing unit tests across 8 test suites to patch target modules directly instead of obsolete module-level aliases on `cli`.
5. Pointing the E3 harness child in [`r3_e3_compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/scripts__r3_e3_compare_embeddings.py) to the corrected public `cli.main` bootstrap entrypoint.

All seven review gates were checked adversarially against potential failure modes and bug classes.

---

## 2. Bug Class & Adversarial Verification

### 2.1 CLI Command Behavioral & Contract Invariance
- **Argument Parsing:** `_build_parser()` in [`cli.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__cli.py#L59-L422) was verified. Only `from .qwen21_artifacts import Qwen21Component` was moved inside the function (to supply choices for `--component`). No subcommand, option name, default, flag, help string, or parser structure was altered.
- **Exception Scope & Local Bindings:** Adversarially checked whether moving imports into handler functions could lead to unhandled `NameError` or missed exception types in `except (...)` blocks. All exception classes caught across all 33 commands (such as `ArtifactBootstrapError`, `KnowledgeRuntimeConfigurationError`, `EmbeddingGemma2ArtifactError`, `CorrectionProductionError`, `OperatorReviewError`, `SupportPreviewError`, etc.) are imported at the top of each handler before the `try:` block.
- **Exit Codes & JSON Envelopes:** Every exit code (`0` for success, `2` for configuration/setup/artifact failure, `3` for failed live assertion in smoke commands) and machine-readable JSON structure (`{"status": "failed", "reason": ...}`, `{"status": "ok", ...}`, `{"status": "passed", ...}`) remains strictly identical.
- **Module-Level Exports:** Common settings and configuration errors (`ConfigurationError`, `ModelSetupSettings`, `ResolvedRuntimeSettings`, `load_runtime_settings`, `load_service_settings`, `resolve_runtime_settings`) remain imported at module level from `.config`, keeping public contract access intact.

### 2.2 Provider Selection & Lazy Route Integrity
- **Route Selection Determinism:** In [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__correction_production.py#L335-L346) and [`_load_route_capabilities`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__correction_production.py#L877-L925), route selection evaluates `getattr(selected, "protocol", "project_editor_v1") == "gemini_interactions"` before importing `gemini_correction_route` or `gemini_editor`. Non-Gemini routes (`openai_images_edit`, SDXL, FLUX) never trigger Gemini imports.
- **Fail-Fast on Missing SDK:** If a `gemini_interactions` route is configured in an environment lacking `google-genai`, the import inside the route handler raises `ModuleNotFoundError` immediately. There is no catch-and-fallback mechanism, preventing silent substitution or degradation.
- **Static Typing Cleanliness:** In [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__correction_production.py#L118-L120), `GeminiCorrectionRouteExecutor` is placed under `if TYPE_CHECKING:` and imported at runtime as `from image_correction import gemini_correction_route`, avoiding variable shadowing that previously triggered Flake8 `F401`/`F811`.

### 2.3 Requirement Runtime & Gemini Planner Fallback
- **Conditional Import Execution:** In [`requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__requirement_runtime.py#L231-L260), `from image_correction.gemini_flash_lite_planner import ...` executes strictly when `planner_settings.gemini_fallback.enabled` is `True`.
- **No Provider Substitution:** When `planner_settings.gemini_fallback.enabled` is `False`, `fallback` is set to `None`. When `True`, the Gemini provider is constructed directly. If `google-genai` is not installed, it fails immediately with an import error. It never catches the error or falls back to another planner provider.
- **Type-Checking Isolation:** `GeminiClientFactory` is imported under `if TYPE_CHECKING:` in [`requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__requirement_runtime.py#L59-L60), preventing runtime import evaluation under PEP 563 (`from __future__ import annotations`).

### 2.4 Dependency Profile Probe & Import Blocker Verification
- **Dynamic Derivation from Requirements:** [`cli_profile_probe.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__helpers__cli_profile_probe.py#L41-L94) inspects `requirements-embedding-gemma2.txt` (for Gemma), respective `deploy/docker/{profile}.Dockerfile` files, and `pyproject.toml` dynamic foundation requirements. It recursively expands `-r` directives and uses `packaging.requirements.Requirement` to evaluate environment markers and transitive dependencies via `importlib.metadata.Distribution.requires`. No hardcoded blacklist or hand-maintained package list is used.
- **Hierarchical Namespace Ownership:** Packages and namespace roots are registered across all file depths (e.g. `google` and `google.genai`). The custom `ProfileFinder(importlib.abc.MetaPathFinder)` installed at `sys.meta_path[0]` intercepts candidate imports and raises `ModuleNotFoundError` if the owning distribution is not in the derived `allowed` set.
- **Historical Regression & Mutant Killing:**
  - On historical HEAD `10bdd98`, eager import of `google.genai` triggered `ProfileFinder` failure in Gemma profile.
  - Three targeted mutants (M1: reintroducing eager provider import in `cli.py`; M2: eager Gemini planner import in `requirement_runtime.py`; M3: eager Gemini route import in `correction_production.py`) were reproduced and killed.
- **Sibling Service Entries:** Parametrized test [`test_declared_profile_entry`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_cli_dependency_profiles.py#L24-L61) exercises all claimed profiles and modes:
  - `gemma`: `embedding`, `child`, `child-titled`
  - `embedding`: `embedding`, `child`
  - `knowledge`: `knowledge-serve`
  - `correction`: `correction-serve`
  - `editor`: `editor-serve`
  - `sam3`: `sam3-serve`
  - `vlm`: `vlm-serve`

### 2.5 Test Suite Adaptation (No Weakened Assertions)
All modified test suites were audited for assertion parity:
- [`test_cli.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_cli.py): Introduced `_dependency_module()` mapping to target defining modules (`knowledge_server`, `embedding_server`, `qwen_embedding_artifacts`, `embedding_live_smoke`, `model_artifacts`, `secrets`, `llama_build`, `qwen_smoke`, `sam3_smoke`). All return code and stdout JSON payload assertions are identical.
- [`test_embedding_gemma2_config.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_embedding_gemma2_config.py): Patched `embedding_server` and artifact modules directly; typed `NeverFactory`; assertions on rejection and manifest dispatch preserved.
- [`test_loopback_composition_security.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_loopback_composition_security.py): Replaced `hasattr(cli, name)` dynamic loop with explicit `(module, name)` pairs across defining modules, ensuring bootstrapping prevention is rigorously enforced.
- [`test_qwen21_routes.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_qwen21_routes.py), [`test_reviewed_fork.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_reviewed_fork.py), [`test_sprint4_cli.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_sprint4_cli.py), [`test_correction_review_operator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_correction_review_operator.py), [`test_support_preview_operator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_support_preview_operator.py), [`test_support_preview_attempt2_operator.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_support_preview_attempt2_operator.py): Updated patch targets from `cli` to `correction_production`, `qwen21_qualification`, `editor_service`, `editor_smoke`, etc. No assertion was relaxed, commented out, or removed.

### 2.6 E3 Child Entrypoint
In [`r3_e3_compare_embeddings.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/scripts__r3_e3_compare_embeddings.py#L626-L648), `_child` imports `project_main` and `_require_embedding_environment` from `image_correction.cli`. Because `cli.py` is now import-isolated, `project_main(["embedding-bootstrap", ...])` runs cleanly in `.venv-embedding-gemma2` without loading `google-genai`.

### 2.7 Configuration Audit & Retained Literals
- No new operational configuration options, environment variables, or CLI flags were introduced.
- Existing profiles and configuration schemas remain unchanged.
- Retained literals in modified paths are exhaustively classified: CLI command names and exit codes are `protocol-bound`; environment directories (`.venv`, `.venv-embedding-gemma2`) and MetaPathFinder constraints are `safety-bound`; test paths and probe double names are `test-only`.

---

## 3. Findings

### Finding 1 (Non-blocking Note / Style)
- **Severity:** P3
- **File & Line:** [`src/image_correction/cli.py:1954`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__cli.py#L1954)
- **Steps:** Inspect handler-local imports across commands in `src/image_correction/cli.py`.
- **Observed:** `_correction_placement_show` uses absolute package imports `from image_correction.correction_jobs import CorrectionArtifactKind` and `from image_correction.correction_runtime import correction_store_from_runtime`, whereas all other handlers use package-relative imports (e.g. `from .correction_production import ...`, `from .knowledge_runtime import ...`).
- **Expected:** Consistent package-relative imports across all handlers within `image_correction/cli.py`.
- **Why It Matters:** Harmless at runtime because `image_correction` is installed and on `PYTHONPATH`, but inconsistent with the rest of `cli.py`. Preexisting line preserved during surrounding edits.
- **Minimal Fix:** Change to `from .correction_jobs import CorrectionArtifactKind` and `from .correction_runtime import correction_store_from_runtime`.
- **Bug Class:** Style / Import Consistency.
- **Sibling Sweep:** All other handler imports in `cli.py` use package-relative `.module` syntax.

### Finding 2 (Non-blocking Note / Test Portability)
- **Severity:** P3
- **File & Line:** [`tests/helpers/cli_profile_probe.py:926-927`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__helpers__cli_profile_probe.py#L926-L927)
- **Steps:** Inspect `install_blocker()` in `tests/helpers/cli_profile_probe.py`.
- **Observed:** `assert Path(file).resolve().is_relative_to(root / ".tmp/e3fix3")` hardcodes the current fix's scratch directory name `.tmp/e3fix3` when validating `E3_PROFILE_OVERRIDE`.
- **Expected:** Allow arbitrary scratch directory names under `root / ".tmp"`.
- **Why It Matters:** If a future agent reuses `cli_profile_probe.py` for mutation testing under a different temporary path (e.g. `.tmp/e3fix4`), the assertion will fail unless that scratch directory is named `.tmp/e3fix3`. In normal test runs without `E3_PROFILE_OVERRIDE`, this check is skipped.
- **Minimal Fix:** `assert Path(file).resolve().is_relative_to(root / ".tmp")`.
- **Bug Class:** Test Tooling Hardcoding.
- **Sibling Sweep:** Sibling test suites use `tmp_path` without hardcoded subdirectories.

---

## 4. Coverage Matrix

| Component / Subcommand | Profile Tested | Blocker Test Verified | Exception Handling Verified | Monkeypatch Targets Adapted | Status |
|---|---|---|---|---|---|
| `embedding-bootstrap` | `gemma`, `embedding` | Yes (`test_declared_profile_entry`) | Yes (7 exception types imported) | Yes (`test_embedding_gemma2_config.py`, `test_cli.py`) | Pass |
| `embedding-serve` | `gemma`, `embedding` | Yes (`test_declared_profile_entry`) | Yes (4 exception types imported) | Yes (`test_embedding_gemma2_config.py`, `test_cli.py`) | Pass |
| `E3 child harness` | `gemma` (baseline & titled) | Yes (`embedding_probe` child mode) | Yes (via `failure_scope`) | N/A (Harness execution) | Pass |
| `knowledge-serve` | `knowledge` (foundation) | Yes (`test_declared_profile_entry`) | Yes (4 exception types imported) | Yes (`test_cli.py`) | Pass |
| `correction-serve` | `correction` (foundation) | Yes (`test_declared_profile_entry`) | Yes (4 exception types imported) | Yes (`test_sprint4_cli.py`) | Pass |
| `editor-serve` | `editor` (foundation + editor) | Yes (`test_declared_profile_entry`) | Yes (4 exception types imported) | Yes (`test_sprint4_cli.py`) | Pass |
| `sam3-serve` | `sam3` (foundation + sam3) | Yes (`test_declared_profile_entry`) | Yes (4 exception types imported) | Yes (`test_sprint4_cli.py`) | Pass |
| `vlm-serve` | `vlm` (foundation) | Yes (`test_declared_profile_entry`) | Yes (4 exception types imported) | N/A (Gateway verified) | Pass |
| `sdxl-service-qualification` | `editor` | Verified via handler imports | Yes (7 exception types imported) | Yes (`test_sprint4_cli.py`) | Pass |
| `flux2-live-qualification` | `editor` | Verified via handler imports | Yes (4 exception types imported) | Yes (`test_sprint4_cli.py`) | Pass |
| `qwen21-live-qualification` | `editor` | Verified via handler imports | Yes (4 exception types imported) | Yes (`test_qwen21_routes.py`) | Pass |
| `correction-support-preview` | `correction` | Verified via handler imports | Yes (5 exception types imported) | Yes (`test_support_preview_operator.py`) | Pass |
| `correction-review-register` | `correction` | Verified via handler imports | Yes (5 exception types imported) | Yes (`test_correction_review_operator.py`) | Pass |
| `correction-review-fork` | `correction` | Verified via handler imports | Yes (5 exception types imported) | Yes (`test_reviewed_fork.py`) | Pass |
| `doctor` | Foundation | Verified | Yes (`ConfigurationError` module-level) | Yes (`test_cli.py` worktree prefix) | Pass |
| `gemini_fallback` in planner | Hosted Gemini | Verified (M2 killed) | Yes (`ModuleNotFoundError` on missing SDK) | N/A (Tested in unit suite) | Pass |
| `gemini_interactions` route | Hosted Gemini | Verified (M3 killed) | Yes (`ModuleNotFoundError` on missing SDK) | N/A (Tested in unit suite) | Pass |

---

## 5. Review Conclusion & Handoff

### Current status
READY. The fix cleanly resolves the eager import failure on `.venv-embedding-gemma2`, preserves all CLI command contracts, exit codes, and output formats, derives dependency profile bounds dynamically from requirements without a blacklist, keeps the Gemini planner and editor routes available without silent fallbacks, updates test monkeypatching without weakening assertions, and enables the E3 child harness to run without editor dependencies.

### What was already done
1. Audited all 2,001 lines of [`diff.patch`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/diff.patch) and all 16 post-change files under `files/`.
2. Verified all 33 CLI subcommands in [`cli.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__cli.py) for exception binding, argument parsing, return codes, and output shapes.
3. Verified conditional import paths in [`requirement_runtime.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__requirement_runtime.py) and [`correction_production.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/src__image_correction__correction_production.py).
4. Verified [`cli_profile_probe.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__helpers__cli_profile_probe.py) and [`test_cli_dependency_profiles.py`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/review-e3-fix3-g/files/tests__unit__test_cli_dependency_profiles.py) against historical `10bdd98` failure and mutant kills.
5. Audited all 8 test files with adapted patch targets to ensure no assertions were compromised.

### What the next agent must do
1. Stage and commit the 16 intended files in the worktree under the user's Git identity (without agent co-author trailers):
   ```text
   scripts/r3_e3_compare_embeddings.py
   src/image_correction/cli.py
   src/image_correction/correction_production.py
   src/image_correction/requirement_runtime.py
   tasks/R3_E3_EMBEDDING_COMPARISON_TASK.md
   tests/helpers/cli_profile_probe.py
   tests/unit/test_cli_dependency_profiles.py
   tests/unit/test_cli.py
   tests/unit/test_correction_review_operator.py
   tests/unit/test_embedding_gemma2_config.py
   tests/unit/test_loopback_composition_security.py
   tests/unit/test_qwen21_routes.py
   tests/unit/test_reviewed_fork.py
   tests/unit/test_sprint4_cli.py
   tests/unit/test_support_preview_attempt2_operator.py
   tests/unit/test_support_preview_operator.py
   ```
2. Run the canonical E3 live comparison with canonical write authority under `.venv`:
   ```powershell
   & D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/worktrees/r3-a2-digest-v2/scripts/r3_e3_compare_embeddings.py --root D:/Project_github/Enhance_Diffusion_model_pipeline --config .tmp/worktrees/r3-a2-digest-v2/configs/evaluation/r3-e3.example.yaml
   ```
3. Observe live GPU execution, resource sampling, cooldowns, child teardown, and metric outputs.

### What must not be repeated
- Do not widen `.venv-embedding-gemma2` requirements to include `google-genai` or editor dependencies.
- Do not introduce module-level imports of provider-specific transports or heavy runtime engines into shared modules like `cli.py`.
- Do not patch removed module-level aliases on `cli` in tests.
- Do not suppress or bypass the dynamic profile import blocker.

VERDICT: READY
