> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Cross-Family Review Report: R3-GEN-CONFIG Attempt 1

- **Review Target:** R3-GEN-CONFIG attempt 1 (`generation_pipeline.generators` registry, per-request generator choice, product `n` default 2 with per-profile limit and chunking, refusal of legacy root `generation` block, RV-1 parent-side admission, RV-3 derived mode literal)
- **Reviewer:** Cross-Family Reviewer (agy / Gemini)
- **Primary References Inspected:**
  - [notes/R3_GEN_CONFIG_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/R3_GEN_CONFIG_TASK.md) (handoff, configuration audit, PM decisions)
  - [notes/GEN_PIPELINE_TASK_SPLIT.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/GEN_PIPELINE_TASK_SPLIT.md) (task 5)
  - [notes/N078-generation-pipeline-design.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/N078-generation-pipeline-design.md) (sections 3.4 and 4)
  - [notes/stat.txt](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/stat.txt) and [notes/src.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/src.diff)
  - Source files: `src/image_correction/generation_registry.py`, `src/image_correction/config.py`, `src/image_correction/image_generation.py`, `src/image_correction/image_generation_client.py`, `src/image_correction/images_edit_qualification.py`, `src/image_correction/external_openai_services.py`
  - Test files: `tests/unit/test_generation_registry.py`, `tests/unit/test_gen_wire_residuals.py`, `tests/unit/test_image_generation.py`, `tests/unit/test_auto_reference_off_golden.py`, `tests/config_factories.py`
  - Config profiles: `configs/dev.yaml`, `configs/linux-h200.yaml`, `configs/qwen-image-2-1.example.yaml`, `configs/external-sglang-qwen-image-2-1.example.yaml`
- **Verdict:** **PASS** (Zero P0–P2 blocking defects; all invariants fail-closed and strictly verified against primary requirements)

---

## 1. Executive Summary & Verdict

- **Verdict:** **PASS**
- **Summary:**
  Attempt 1 of `R3-GEN-CONFIG` cleanly implements the generator registry under `generation_pipeline`, the per-request generator selection without rerouting or fallback, product `n` defaulting to 2 with per-profile limits, chunking into consecutive per-call `max_n` calls with strict seed overflow protection, and a refusal validator for the legacy root `generation` block.
  The acceptance criteria from user statements, task specifications, and architectural requirements (N078) are satisfied. The fold-in fixes RV-1 (parent-side reference admission validation for FLUX and Qwen) and RV-3 (derived generation modes using `typing.get_args`) are verified and covered by dedicated tests.

---

## 2. Findings Table

| ID | Severity | File:Line | Bug Class | Concrete Input | Observed vs Expected | Minimal Fix |
|---|---|---|---|---|---|---|
| F-01 | P3 | [`src/image_correction/generation_registry.py:127-140`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L127-L140) | Design Refinement | `select_generator("unknown")` -> 400 `generator_unknown`; `select_generator("disabled")` -> 503 `generator_disabled` | **Observed:** Differentiates client error (400 `generator_unknown`) vs service state (503 `generator_disabled`).<br>**Expected per N078 Table 5:** Draft failure table wrote single code `generator_unavailable`. Task Split task 5 specifically requested distinct refusal for unknown and disabled. Refinement is strictly superior and aligns with Task 5 acceptance. | None needed. Documented in handoff (line 50). |
| F-02 | P3 | [`configs/external-sglang-qwen-image-2-1.example.yaml:665-730`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/configs/external-sglang-qwen-image-2-1.example.yaml#L665-L730) | Profile Test Precondition | `load_runtime_settings("configs/external-sglang-qwen-image-2-1.example.yaml")` | **Observed:** Full profile loading fails in edit section due to deliberately unverified prompt contract in this example (`test_image_generation.py:685-687`).<br>**Expected:** Pre-existing behavior; `generation_pipeline` payload validates cleanly when loaded into `GenerationClientSettings`. | No fix needed in R3-GEN-CONFIG (profile was correctly migrated to `generation_pipeline`). |

*Note: Only P0–P2 issues block release. There are no P0, P1, or P2 findings.*

---

## 3. Coverage & Verification Matrix

| Verification Dimension | Tested Component / Rule | Primary Source / Citation | Status | Concrete Input Traced |
|---|---|---|---|---|
| **Unknown generator ID** | `GenerationPipelineSettings.select_generator` | [`generation_registry.py:127-135`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L127-L135), [`test_generation_registry.py:1818`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L1818) | Verified | Input `"unknown"`, `""`, `"a"*65`, `5`, `True` -> raises `GenerationError("generator_unknown", 400)`. Never rerouted. |
| **Disabled generator ID** | `GenerationPipelineSettings.select_generator` | [`generation_registry.py:131-133`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L131-L133), [`test_generation_registry.py:1826`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L1826) | Verified | Input `"qwen-image-2.1"` (mode disabled) or `"qwen-image-2.1-turbo"` (client null) -> raises `GenerationError("generator_disabled", 503)`. Never rerouted. |
| **Case & Unicode lookalikes** | `_valid_generator_id` (ASCII regex) | [`generation_registry.py:24, 40-43`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L24-L43), [`test_generation_registry.py:1803-1808`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L1803-L1808) | Verified | Inputs `"Flux2-Klein"`, `"flux2\u2011klein"` (U+2011 hyphen), `"\uff46lux2-klein"` (U+FF46 full-width f) -> `re.ASCII` fails fullmatch -> raises 400 `generator_unknown`. |
| **`n` equal to `n.max`** | `GenerationPipelineSettings.resolve_count` | [`generation_registry.py:142-151`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L142-L151), [`test_generation_registry.py:2017`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L2017) | Verified | Input `n = 4` on dev (`n.max = 4`) -> accepted, returns `4`. |
| **`n` above `n.max`** | `ProductCountError` | [`generation_registry.py:46-52, 149-150`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L46-L52), [`test_generation_registry.py:2020`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L2020) | Verified | Input `n = 5` on dev (`n.max = 4`) -> raises `ProductCountError(5, 4)` with code `"n_exceeds_profile_limit"` and status `400`. |
| **`n` zero, negative, bool, float** | `GenerationPipelineSettings.resolve_count` | [`generation_registry.py:147-148`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L147-L148), [`test_generation_registry.py:2026`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L2026) | Verified | Inputs `0`, `-1`, `True`, `False`, `2.0`, `"2"` -> `type(n) is not int or n < 1` -> raises `GenerationError("inference_setting_out_of_bounds", 400)`. |
| **`n=5` chunking with `max_n=2`** | `plan_generation_calls` | [`generation_registry.py:162-187`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L162-L187), [`test_generation_registry.py:2059`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L2059) | Verified | Input `n=5, max_n=2, seed=100` -> produces 3 calls: `Call(100, 2)`, `Call(102, 2)`, `Call(104, 1)` with consecutive seeds `100, 102, 104`. |
| **Chunking seed overflow** | `plan_generation_calls` | [`generation_registry.py:171, 178`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L171-L178), [`test_generation_registry.py:2080`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L2080) | Verified | Input `max_seed=99, n=3, seed=98` -> `98 + 3 - 1 = 100 > 99` -> raises `GenerationError("inference_setting_out_of_bounds", 400)`. `seed=97` accepted. |
| **`default_generator` missing** | `GenerationPipelineSettings.registry_is_consistent` | [`generation_registry.py:108-110`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L108-L110), [`test_generation_registry.py:1937`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L1937) | Verified | Input `default_generator: "missing"` -> raises `ValueError("...not a registered generator")` during model validation. |
| **`default_generator` disabled** | `registry_is_consistent` / `select_generator` | [`generation_registry.py:111-112, 131`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L111-L131), [`test_generation_registry.py:1836, 1928`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L1836-L1928) | Verified | If `enabled: true`: validation raises `ValueError`. If `enabled: false`: selection raises 503 `generator_disabled`, never reroutes to another enabled generator. |
| **Legacy root `generation` block** | `load_runtime_settings` / `RuntimeSettings` validator | [`config.py:832-837, 943-944`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/config.py#L832-L944), [`test_generation_registry.py:2121-2153`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L2121-L2153) | Verified | Input YAML containing `"generation"` (or `generation: null`) -> raises `ConfigurationError(LEGACY_GENERATION_MESSAGE)` with migration instructions. |
| **Loading all configs** | Committed profiles and examples | [`configs/`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/configs/), [`test_auto_reference_off_golden.py:56-80`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_auto_reference_off_golden.py#L56-L80), [`test_generation_registry.py:1776, 2154`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_generation_registry.py#L1776-L2154) | Verified | `configs/dev.yaml`, `configs/linux-h200.yaml`, and `configs/qwen-image-2-1.example.yaml` load with `generation_pipeline`. 7 pinned profiles load with identical SHA256 hashes (`generation_pipeline` omitted from dumps when `None`). Zero committed files declare `generation:`. |
| **Caller paths for old client** | `RuntimeSettings.generation` deprecation | [`config.py:824`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/config.py#L824), [`image_generation_client.py:236-241`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/image_generation_client.py#L236-L241), [`scripts/qwen21_generation_smoke.py:61`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/scripts/qwen21_generation_smoke.py#L61) | Verified | `RuntimeSettings.generation` attribute removed; all callers updated to `generation_pipeline`, `enabled_generation_clients()`, or `from_resolved(generator_id=...)`. |
| **User Words Check: Q-3** | *"Không có tối đa nha chỉ có mặc định là 2 nha"* | [`N078:183`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/N078-generation-pipeline-design.md#L183), [`generation_registry.py:145-151`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L145-L151) | Verified | No global product maximum hardcoded in source; `PRODUCT_N_SANITY_BOUND = 64` is purely parser sanity for Pydantic. Default `n.default = 2` across all profiles. |
| **User Words Check: Q-5** | *"Mặc định 2, giới hạn theo máy trong config"* | [`N078:183-184`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/N078-generation-pipeline-design.md#L183-L184), [`dev.yaml:1887-1889`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/configs/dev.yaml#L1887-L1889), [`linux-h200.yaml:1090-1092`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/configs/linux-h200.yaml#L1090-L1092) | Verified | `n.default: 2` in all profiles. `n.max` is configured per machine profile: 4 on `dev.yaml` (8 GB), 8 on `linux-h200.yaml`. `resolve_count` enforces `n <= self.n.max`. |
| **User Words Check: Q-5** | *"FLUX.2 Klein trên 8 GB"* | [`N078:179`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/notes/N078-generation-pipeline-design.md#L179), [`dev.yaml:1886`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/configs/dev.yaml#L1886) | Verified | `configs/dev.yaml` explicitly sets `default_generator: flux2-klein` with its managed WeeLLM client bound to port 8101. |
| **RV-1 Fold-in** | Parent-side reference admission | [`test_gen_wire_residuals.py:60-112`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_gen_wire_residuals.py#L60-L112) | Verified | `EditorProcessAdapter.validate_reference_generation` admits within limit, refuses above limit (`reference_limit_exceeded`), refuses over pixel budget (`reference_pixel_budget_exceeded`), and refuses missing limits as disabled (`reference_generation_disabled`, 503) for FLUX and Qwen without starting child process (`generation == 0`). |
| **RV-3 Fold-in** | Derived generation modes Literal | [`images_edit_qualification.py:1264`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/images_edit_qualification.py#L1264), [`test_gen_wire_residuals.py:114-121`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/tests/unit/test_gen_wire_residuals.py#L114-L121) | Verified | `_INFO_GENERATION_MODES` derived using `frozenset(get_args(GenerationSettings.model_fields["mode"].annotation))`. Matches `{"disabled", "qualification", "qualified"}`. |

---

## 4. Deep-Dive Trace Analysis

### 4.1 Generator Registry & Selection Semantics
In [`src/image_correction/generation_registry.py:127-141`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L127-L141):
```python
def select_generator(self, generator_id: object = None) -> tuple[str, GeneratorSettings]:
    name = self.default_generator if generator_id is None else generator_id
    if not _valid_generator_id(name) or name not in self.generators:
        raise GenerationError("generator_unknown", 400)
    assert isinstance(name, str)
    generator = self.generators[name]
    if not generator.enabled:
        raise GenerationError("generator_disabled", 503)
    return name, generator
```
- **Allowlist ID Grammar:** `GENERATOR_ID_PATTERN = r"[a-z0-9][a-z0-9.-]{0,63}"` with `re.ASCII`. Any uppercase letter, whitespace, punctuation, full-width character, or Unicode confusable immediately fails validation and returns 400 `generator_unknown`.
- **No Fallback / Never Rerouted:** If `generator_id` is specified but disabled, it raises 503 `generator_disabled`. There is no `except` block, no fallback to `default_generator`, and no search for alternative enabled generators.
- **Client Factory:** [`AsyncImageGenerationClient.from_resolved`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/image_generation_client.py#L216-L243) invokes `pipeline.select_generator(generator_id)`. If the pipeline is absent, it raises 503 `generation_not_configured`. If the requested generator is disabled or unknown, the exact error from `select_generator` is propagated.

### 4.2 Product Count (`n`) & Seed Planning
In [`src/image_correction/generation_registry.py:142-187`](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/gen-config-review-g/src/image_correction/generation_registry.py#L142-L187):
- **Type Strictness:** `resolve_count` enforces `type(n) is int`. Because `type(True) is bool` and `type(2.0) is float`, booleans and floats are rejected with 400 `inference_setting_out_of_bounds`.
- **Profile Machine Limits:** `resolve_count` checks `n > self.n.max`. If exceeded, `ProductCountError(n, self.n.max)` is raised, exposing `code = "n_exceeds_profile_limit"`, `requested`, and `limit`.
- **Chunking Algorithm:**
  `plan_generation_calls` enforces:
  `first = settings.seed if seed is None else seed`
  `first + n - 1 > settings.max_seed` -> 400 `inference_setting_out_of_bounds`.
  `while offset < n:`
  `size = min(settings.max_n, n - offset)`
  `calls.append(GenerationCall(first + offset, size))`
  `offset += size`
  - For `n=5, max_n=2, seed=s`: yields `Call(s, 2)`, `Call(s+2, 2)`, `Call(s+4, 1)`.
  - Image index seeds across workers expand to: `[s, s+1]`, `[s+2, s+3]`, `[s+4]`.
  - The sequence is strictly monotonic, non-repeating, and identical to single-call `effective_seeds = seed + i`.

### 4.3 Legacy Root Block Migration
- In `config.py:943-944` (`load_runtime_settings`), any top-level key `"generation"` in the loaded YAML triggers `ConfigurationError(LEGACY_GENERATION_MESSAGE)`.
- In `config.py:832-837` (`RuntimeSettings.refuse_legacy_generation_block`), a `@model_validator(mode="before")` intercepts direct Pydantic instantiation and rejects any mapping containing `"generation"`.
- `LEGACY_GENERATION_MESSAGE` specifies the exact replacement structure: `generation_pipeline.generators.<id>`, `default_generator`, `enabled`, `host_class`, `n.default`, and `n.max`.

### 4.4 Configuration Audit & Literal Classification
All retained literals in `generation_registry.py` and changed paths were audited:
- `GENERATOR_ID_PATTERN`: Protocol-bound parser grammar.
- `PRODUCT_N_SANITY_BOUND = 64`: Protocol-bound parser limit.
- `MAX_GENERATORS = 16`: Protocol-bound registry container limit.
- `1 << 20`: Protocol-bound maximum evidence file read limit.
- Scope-list file names: Artifact-bound file identities.
- Error codes (`n_exceeds_profile_limit`, `generator_unknown`, `generator_disabled`, `inference_setting_out_of_bounds`): Protocol-bound wire error identifiers.
- **Hidden Defaults Check:** None. No source constants substituted for profile values. `default_generator`, `n.default`, `n.max`, and `host_class` are loaded directly from validated configurations.

---

## 5. Unverified Items & Limitations

Per reviewer instructions, all items requiring unavailable environments are transparently listed:
1. **Live GPU Execution:** No GPU or live container runs were executed by this review session (CPU-only review boundary). GPU smoke execution on the 8 GB GPU remains scheduled for R-216 (wave 6).
2. **Pre-existing Sandbox Failures:** The 85 pre-existing failures on the broader batch (e.g. `test_editor_process`, `test_loopback_composition_security`, missing sandboxed paths) were confirmed identical at base commit `63b8040` by the implementer's experiment; they are outside R3-GEN-CONFIG scope.
3. **External Secrets Path Invariance:** No secret files or credentials were accessed or inspected during this review.
