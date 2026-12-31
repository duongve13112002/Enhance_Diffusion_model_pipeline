> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review Report: R3-READY-8GB (Attempt 1 and PM Rebuild)

## 1. Verdict

**PASS**

The committed example profile [r3-gen-8gb.example.yaml](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml), accompanying test suite [test_r3_gen_8gb_profile.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py), task notes [R3_READY_8GB_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/R3_READY_8GB_TASK.md), and smoke harness [qwen21_generation_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/scripts/qwen21_generation_smoke.py) satisfy all required criteria. Generation remains disabled in the committed profile, differences against [dev.yaml](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml) are strictly confined to documented fields and proven by unit tests, boundary constraints ($n \le n.\text{max}$) hold, smoke commands match script arguments, no machine paths or hidden defaults are introduced, and configuration audit rows are properly classified.

---

## 2. User Requirements Verification

| User Requirement | Primary Source Evidence | Verification Assessment |
|---|---|---|
| **FLUX.2 Klein tren 8 GB** | [r3-gen-8gb.example.yaml:625-789](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L625-L789), [r3-gen-8gb.example.yaml:1662-1733](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1662-L1733) | **VERIFIED**: Local service `flux2-klein` configures FLUX.2 Klein 4B distilled GGUF with WeeLLM budgets tuned for 8 GB VRAM (`weellm_vram_budget_gb: 6.0`, `weellm_vram_reserve_gb: 1.0`, `weellm_ram_budget_gb: 16.0`, geometry $1024 \times 1024$, 4 steps, distilled CFG 1.0, precision bfloat16). Default generator in `generation_pipeline` is `flux2-klein`. |
| **Mac dinh 2, gioi han theo may trong config** | [r3-gen-8gb.example.yaml:1659-1661](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1659-L1661), [r3-gen-8gb.example.yaml:653](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L653), [r3-gen-8gb.example.yaml:1694](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1694) | **VERIFIED**: `generation_pipeline.n.default` is 2; machine limit `generation_pipeline.n.max` is 4. Request batch `n` in both listener and client request is configured to 2, with worker batch limit `max_n: 2`. |

---

## 3. Detailed Audit Checks

### Check 1: Example Differs from dev.yaml Only in Documented Fields
- **Documented Fields:**
  1. `profile`: `r3_gen_8gb_example` (vs `dev_gemini_8gb` in [dev.yaml:2](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L2)).
  2. `editor.local_services.flux2-klein.images_generations.seed`: `182` (vs `42` in [dev.yaml:636](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L636)).
  3. `editor.local_services.flux2-klein.images_generations.n`: `2` (vs `1` in [dev.yaml:637](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L637)).
  4. `editor.local_services.flux2-klein.service.capability_evidence_path`: `./runs/r3-ready-8gb/flux-base/flux2-qualification.json` (vs `./runs/r2-final/20261003-191432/flux-base/flux2-qualification.json` in [dev.yaml:796](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L796)).
  5. `editor.local_services.flux2-klein.service.capability_evidence_sha256`: `'0000000000000000000000000000000000000000000000000000000000000000'` (vs `c05afe3d54db1190189c615b63deb831db34dc69ee4a2631c0c7d456cc4acb12` in [dev.yaml:797](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L797)).
  6. `editor.local_services.flux2-klein.service.concurrency_evidence_path`: `./runs/r3-ready-8gb/flux-service/flux2-service-concurrency.json` (vs `./runs/r2-final/20261003-191432/flux-service/flux2-service-concurrency.json` in [dev.yaml:798](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L798)).
  7. `editor.local_services.flux2-klein.service.concurrency_evidence_sha256`: `'0000000000000000000000000000000000000000000000000000000000000000'` (vs `b6c7e82b19975dc454670a6ad73e9ef11702e2824ef47e4d101be6595b49b04d` in [dev.yaml:799](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L799)).
  8. `generation_pipeline.generators.flux2-klein.client.request.seed`: `182` (vs `42` in [dev.yaml:1677](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L1677)).
  9. `generation_pipeline.generators.flux2-klein.client.request.n`: `2` (vs `1` in [dev.yaml:1678](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml#L1678)).
- **Assessment:** **PASS**. Confirmed by code comparison and [test_r3_gen_8gb_profile.py:121-140](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py#L121-L140) (`assert example == expected`), which validates that no undocumented differences exist.

### Check 2: Generation Stays Disabled in Committed Example
- `editor.local_services.flux2-klein.images_generations.mode`: `disabled` ([r3-gen-8gb.example.yaml:644](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L644))
- `editor.local_services.qwen-image.images_generations.mode`: `disabled` ([r3-gen-8gb.example.yaml:957](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L957))
- `editor.local_services.qwen-image-2048.images_generations.mode`: `disabled` ([r3-gen-8gb.example.yaml:1148](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1148))
- `generation_pipeline.enabled`: `false` ([r3-gen-8gb.example.yaml:1656](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1656))
- `generation_pipeline.generators.flux2-klein.client.request.mode`: `disabled` ([r3-gen-8gb.example.yaml:1685](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1685))
- `generation_pipeline.generators.qwen-image-2.1.client.request.mode`: `disabled` ([r3-gen-8gb.example.yaml:1755](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1755))
- **Assessment:** **PASS**. All generation flags remain `disabled` or `false` in the committed example profile.

### Check 3: Test Rigour (Documented-Diff Claim & Local-Switch Claim)
- **Documented-diff verification:** `test_example_differs_from_dev_only_in_the_documented_fields()` ([test_r3_gen_8gb_profile.py:121-140](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py#L121-L140)) parses both files, deepcopies `dev.yaml`, replaces only the documented keys, and asserts equality against `r3-gen-8gb.example.yaml`.
- **Local-switch verification:** `test_local_switches_enable_the_flux_generator_with_the_run_values()` ([test_r3_gen_8gb_profile.py:75-93](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py#L75-L93)) applies exactly three switches (`listener.images_generations.mode = qualification`, `generation_pipeline.enabled = True`, `client.request.mode = qualification`), passes the configuration through `RuntimeSettings.model_validate` and `resolve_runtime_settings`, and confirms that `flux2-klein` is enabled and selected with `(qualification, 1024x1024, 182, 2)`. It also verifies that disabled generators (`qwen-image-2.1`) reject calls without silent fallback.
- **Inconsistent switch rejection:** `test_inconsistent_switches_are_refused()` ([test_r3_gen_8gb_profile.py:108-119](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py#L108-L119)) tests that enabling the pipeline with a disabled generator raises `ValidationError`, and client/listener seed divergence raises `ValueError`.
- **Assessment:** **PASS**.

### Check 4: Boundary Validation ($n \le n.\text{max}$)
- Machine upper bound: `generation_pipeline.n.max: 4` ([r3-gen-8gb.example.yaml:1661](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1661)).
- Configured default and run value: `n = 2`.
- Worker batch capacity: `max_n: 2` in both listener ([line 664](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L664)) and client ([line 1705](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml#L1705)).
- Relation: $n = 2 \le \text{max\_n} = 2 \le n.\text{max} = 4$.
- **Assessment:** **PASS**.

### Check 5: Smoke Commands Alignment with Smoke Script
- Task command:
  `& $py -B scripts/qwen21_generation_smoke.py --project-root . --config $cfg --generator flux2-klein --output "$run/gen-$stamp-e2e-006" --count 1 --prompt '...'` ([R3_READY_8GB_TASK.md:95](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/R3_READY_8GB_TASK.md#L95))
- Script parser options ([qwen21_generation_smoke.py:104-116](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/scripts/qwen21_generation_smoke.py#L104-L116)):
  - `--project-root`: required, takes `.`
  - `--config`: required, `action="append"`, takes `$cfg`
  - `--generator`: optional, takes `flux2-klein`
  - `--output`: required, approved root `runs/`, takes `"$run/gen-$stamp-e2e-006"`
  - `--count`: required int, constrained to $1 \le \text{count} \le 8$, takes `1`
  - `--prompt`: required string, takes edit prompt string
- Expected output artifacts: `runtime-0-sample-0-image-0.png`, `runtime-0-sample-0-image-1.png`, and `environment-and-results.json` match [qwen21_generation_smoke.py:85-100](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/scripts/qwen21_generation_smoke.py#L85-L100).
- **Assessment:** **PASS**.

### Check 6: No Machine Paths, Secrets, or Hidden Defaults
- **Machine paths:** All paths in [r3-gen-8gb.example.yaml](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml) and [test_r3_gen_8gb_profile.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py) are relative project paths (`./models`, `./runs`, etc.) or dynamically anchored via `Path(__file__)`. No absolute host filesystem paths appear in committed configuration or test files.
- **Secrets:** No plaintext secrets or live API keys exist in committed code or configuration; authentication references point to ignored local credential files.
- **Hidden defaults:** Key operational values (`seed: 182`, `n: 2`, `size: 1024x1024`, `num_inference_steps: 4`, `precision: bfloat16`, `true_cfg_scale: 1.0`) are declared explicitly in configuration. `test_run_values_follow_the_profile_not_the_source()` verifies that overrides in the profile govern execution rather than library defaults.
- **Assessment:** **PASS**.

### Check 7: Configuration Audit Rows and Literal Classes
- [R3_READY_8GB_TASK.md:124-137](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/R3_READY_8GB_TASK.md#L124-L137) provides an audit row for every operational parameter changed:
  - Generator selection (`configurable`)
  - Registry switch (`configurable`)
  - Generation mode (`configurable`)
  - Size (`configurable`)
  - Seed (`configurable`)
  - Images per call $n$ (`configurable`)
  - Steps, guidance, precision (`configurable / artifact-bound`)
  - Endpoint URL (`configurable`)
  - Evidence paths and digests (`configurable`)
  - Run directory (`configurable`)
  - Retained test constants (`test-only`)
- All retained literals conform to AGENTS.md Section 5 taxonomies.
- **Assessment:** **PASS**.

---

## 4. Findings Table

| ID | Severity | File:Line | Concrete Input | Observed vs Expected | Minimal Fix |
|---|---|---|---|---|---|
| F-01 | P3 | [notes/R3_READY_8GB_TASK.md:64](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/R3_READY_8GB_TASK.md#L64) | Line 64 PowerShell script snippet `$R = 'D:\Project_github\...'` | Hardcoded author-specific workspace directory in documentation notes snippet. Expected repository-relative path anchor like `Set-Location (Get-Item .).FullName` or `$PSScriptRoot`. | Non-blocking doc note; change `$R = '.'` or `$PSScriptRoot` for portable copy-paste. |
| F-02 | P3 | [scripts/qwen21_generation_smoke.py:1](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/scripts/qwen21_generation_smoke.py#L1) | Script invocation with `--generator flux2-klein` | Script filename is `qwen21_generation_smoke.py` despite being a generic runner for both FLUX and Qwen generators. | Non-blocking historical naming; consider renaming or aliasing to `generation_smoke.py` in a future cleanup cycle. |

*(No P0, P1, or P2 blocking findings detected. All acceptance gates pass.)*

---

## 5. Coverage Table

| Area / Scope | Verification Target | Status | Notes / Citations |
|---|---|---|---|
| Configuration Profile | [configs/evaluation/r3-gen-8gb.example.yaml](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/evaluation/r3-gen-8gb.example.yaml) | Covered | Validated YAML structure, exact fields, and disabled generation posture. |
| Configuration Base | [configs/dev.yaml](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/configs/dev.yaml) | Covered | Verified `generation_pipeline` and `flux2-klein` listener blocks against example. |
| Unit Test Suite | [tests/unit/test_r3_gen_8gb_profile.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/tests/unit/test_r3_gen_8gb_profile.py) | Covered | 5 tests reviewed: profile loading, switch enablement, override behavior, rejection rules, and exact diff assert. |
| Smoke Script | [scripts/qwen21_generation_smoke.py](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/scripts/qwen21_generation_smoke.py) | Covered | CLI options, path validation, batch handling, and error trapping audited. |
| Task Handoff & Audit | [notes/R3_READY_8GB_TASK.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/R3_READY_8GB_TASK.md) | Covered | Configuration impact, audit rows, blocker list (B1-B3), and commands checked. |
| Git Delta Integrity | [notes/delta.diff](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/delta.diff) & [notes/stat.txt](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/stat.txt) | Covered | 3 added files confirmed: example config, task doc, and test file. |

---

## 6. Unverified Items and Assumptions

1. **Live GPU Execution Not Run (Assumption & Constraint):** Under the review mandate (CPU only, offline, read-only analysis without commands), live inference with FLUX.2 Klein was not executed. Verification of live execution relies on code and contract inspection, existing CPU unit tests, and documented PM-owned blockers.
2. **PM Blockers B1 & B2 Acceptance:** As reported in [R3_READY_8GB_TASK.md:37-41](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/ready8gb-review-g/notes/R3_READY_8GB_TASK.md#L37-L41), live FLUX execution is blocked by the WeeLLM commit pin mismatch in `.venv` (B1) and stale R2 qualification evidence (B2). It is assumed that the PM will execute Step A qualification commands to resolve B2 and coordinate the approved dependency update to resolve B1 before initiating Step 2 live smoke runs.
3. **E2E Collector Generator (B3):** The collector script failure on branch `r3-e2e-collector-20261009` is assumed to be resolved on its owning branch and does not block this low-risk example profile task.
