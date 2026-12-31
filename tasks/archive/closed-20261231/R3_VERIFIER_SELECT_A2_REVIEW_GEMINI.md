> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Review Report: R3-VERIFIER-SELECT Attempt a2

## Opened files

The following files were opened and reviewed in accordance with the task instructions:

1. `notes/a1-review-claude.md` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/notes/a1-review-claude.md`) — Attempt 1 review findings by Claude Sonnet (F-1 through F-7, questions Q-A and Q-B).
2. `notes/a1-review-gemini.md` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/notes/a1-review-gemini.md`) — Attempt 1 review findings by Gemini (P2 on wire alias, P3 on reason string, allowlist invariant audit).
3. `notes/a2-brief.md` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/notes/a2-brief.md`) — Task brief for Attempt a2 listing the 10 fix items, user requirements R-075, R-076, R-162, R-179, R-191, and PM decision on Q-A.
4. `notes/task-file.md` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/notes/task-file.md`) — Attempt 2 handoff report, research evidence table, configuration audit table, and mutant results.
5. `src/a2-src.diff` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/src/a2-src.diff`) — Delta source diff for `configs/README.md`, `src/image_correction/config.py`, and `src/image_correction/verifier_switch.py`.
6. `src/a2-tests.diff` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/src/a2-tests.diff`) — Delta test diff for `tests/unit/test_b3_best_effort.py`, `tests/unit/test_b3_cluster_smoke.py`, `tests/unit/test_qwen_smoke.py`, and `tests/unit/test_verifier_select.py`.
7. `src/verifier_switch.py` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/src/verifier_switch.py`) — Post-a2 implementation of the Decision-198 switch report helper and record schema.
8. `src/config.py` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/src/config.py`) — Post-a2 verification and vision configuration models and runtime cross-check validator (`VisionSettings`, `VerificationSettings`, `RuntimeSettings.validate_verification_selection`).
9. `src/test_verifier_select.py` (`file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/verifier-a2-delta/src/test_verifier_select.py`) — Post-a2 test suite covering verifier selection, cross-checks, dispatch, timeouts, aliases, and switch report.

No other paths or files were opened.

---

## Verdict

**PASS**

No blocking findings (P0, P1, or P2) were identified in the delta. All ten fix items specified in `notes/a2-brief.md` are correctly implemented and tested:
- The Qwen wire alias vs. canonical identity load rule is sound, and recorded verification identity strictly derives from `verification.model_id` without wire alias leakage.
- The `verification.timeout_seconds <= vision.request_timeout_seconds` load-time check for Qwen profiles with a `vision` section handles boundaries and floats correctly, leaves profiles without vision and Claude selections unbounded by vision, and adjusts older test cases while preserving their original test semantics.
- The `cannot_judge` label is excluded from false-pass counts and both denominators (per-pass and per-prompt); unlabelled automatic passes continue to raise errors, and unverifiable candidates cannot be scored as passes.
- The switch report keeps the Decision-198 verdict strictly driven by automatic passes (denominator A), with per-prompt statistics provided alongside for informational purposes without altering the verdict.
- Targeted tests (point estimate with $k > 0$, non-default `max_response_bytes`), removal of Hypothesis `max_examples` overrides, addition of `gemini_smoke._implementation_sha256` to the requalification list, and documentation alignment are complete.

---

## Findings table

| ID | File:Line | Severity | Title | Exact Input | Observed vs Expected | Minimal Fix | Status |
|---|---|---|---|---|---|---|---|
| — | — | — | No P0–P2 blocking defects found | — | — | — | Clean |

---

## Notes

### 1. Wire alias vs. Canonical verification identity (`config.py:5913-5927`)
- In `config.py:5913-5927`, when `vision.model_alias != selection.model_id`, the validator ensures `self.vlm` is present, collects all descriptor model IDs bound to `connection == "vision"`, and verifies `bound` is non-empty and all descriptors match `selection.model_id` (`APPROVED_QWEN_MODEL_ID`).
- If `vision.model_alias == selection.model_id` (the case in all 38 loadable committed profiles), this check passes immediately.
- Provenance and transport identity validation (`visual_composition.py:769,785-791`, `VisualVerifierSettings.verifier_model_id`) bind exclusively to `verification.model_id`, while `vision.model_alias` is preserved solely for wire transport protocol matching on `expected_model` in `qwen_client.py:1346-1348`.
- This resolves the concern from Attempt a1 (Gemini P2 / Claude F-3 MB) without breaking transport configurations where endpoints serve custom transport names.

### 2. Qwen timeout deadline cross-check (`config.py:5903-5910`)
- Boundary: `selection.timeout_seconds > vision.request_timeout_seconds` raises `ValueError`, meaning equal values (`<=`) are correctly accepted.
- Float comparison: both fields are typed as `StrictFloat` and bounded to $(0.0, 3600.0]$ with `allow_inf_nan=False`, ensuring clean float ordering without NaN/Inf hazards.
- Older test updates in `test_b3_best_effort.py`, `test_b3_cluster_smoke.py`, `test_qwen_smoke.py`, and `test_verifier_select.py` were necessary because those tests lowered `vision.request_timeout_seconds` or raised `verification.timeout_seconds`. The updates keep the tests valid under the new invariant without modifying the assertions or behaviors under test.

### 3. Handling of `cannot_judge` in `verifier_switch.py:146-174`
- `judged` is filtered as `[item for item in records if item.human_label != "cannot_judge"]`.
- `passes` is filtered from `judged` as `[item for item in judged if item.passed]`.
- Thus, any record with `human_label == "cannot_judge"` is excluded from:
  - `false_passes` (`sum(1 for item in passes if item.human_label == "unusable")`)
  - `auto_passed` (`scored = len(passes)`)
  - `prompts_scored` (`prompts = len(judged)`)
- `cannot_judge_count` is calculated as `total - prompts`. Because `__post_init__` strictly validates `human_label in {"usable", "unusable", "cannot_judge"}`, any record not in `judged` has `human_label == "cannot_judge"`.
- `VerifierMeasurementRecord.__post_init__` retains:
  - `if self.passed and self.unverifiable: raise ValueError` (unverifiable cannot pass).
  - `if self.passed and self.human_label is None: raise ValueError` (unlabelled pass raises).
  - If all passes are `cannot_judge`, `scored == 0`, leading to `verdict == "switch_to_haiku"` with `reason == "no scored automatic passes: no evidence for the Qwen self-check"`.

### 4. Denominator A verdict vs. Per-prompt statistics (`verifier_switch.py:154-178`)
- The verdict logic:
  ```python
  retain = scored > 0 and upper <= criterion.max_upper_bound
  verdict = "retain_qwen" if retain else "switch_to_haiku"
  ```
  depends strictly on `scored` (denominator A) and `upper` (Clopper-Pearson upper bound on `false_passes / scored`).
- Neither `prompts`, `prompt_upper`, nor `per_prompt_point_estimate` affects `retain` or `verdict`.
- The `reason` string formats `criterion.max_upper_bound`, `criterion.confidence`, and `upper:.4f`, resolving Gemini P3 from a1 where criterion values were hardcoded as "decision-198 limit".
- When `prompts == 0`, `per_prompt_point_estimate` is `None` and `per_prompt_upper_bound` defaults to `1.0`.

### 5. Hypothesis explore profile and mutation results
- Removal of `@hypothesis_settings(max_examples=...)` from `test_property_no_accepted_profile_selects_a_disagreeing_provider` and `test_property_bound_solves_the_exact_binomial_tail` allows the configured profile (`explore` with 2000 examples or `ci` derandomized) to govern execution.
- In `notes/task-file.md`, 11 targeted mutants on the Attempt 2 delta (M1–M11) were all killed.

---

## Coverage table

| Item | Scope | Evaluation & Findings | Status |
|---|---|---|---|
| **1** | Qwen wire alias vs. verification identity (`config.py:5913-5927`, `test_verifier_select.py:350-418`) | Verified that `vision.model_alias` must equal `verification.model_id` or resolve through all `vlm` descriptors on `connection == "vision"`. Recorded verification identity is always derived from `verification.model_id`, while wire transport expects `vision.model_alias`. No profile can load while binding a discordant identity. | Clean |
| **2** | Deadline cross-check `verification.timeout_seconds <= vision.request_timeout_seconds` (`config.py:5903-5910`, `test_verifier_select.py:305-346`) | Verified load rule `<=` when `vision` is present. Boundary test accepts equal deadlines and rejects `+0.5`. Both fields use `StrictFloat` without NaN/Inf hazards. Profiles without vision (`sam3.example.yaml`) accept up to 3600.0s. Claude selections are unbounded by vision deadline. The 3 adjusted older tests maintain their original test assertions. | Clean |
| **3** | `cannot_judge` human label handling (`verifier_switch.py:22-66, 146-174`, `test_verifier_select.py:978-1012`) | Verified `cannot_judge` is excluded from false-pass counts, denominator A (`auto_passed`), and denominator B (`prompts_scored`). Counted in `cannot_judge_count`. Unlabelled automatic passes raise `ValueError`. Unverifiable results cannot pass (`passed and unverifiable` raises). | Clean |
| **4** | Dual-denominator report and verdict preservation (`verifier_switch.py:69-92, 146-194`, `test_verifier_select.py:953-976`) | Verified verdict is strictly computed on denominator A (`scored = len(passes)`). Per-prompt statistics (`prompts_scored`, `per_prompt_point_estimate`, `per_prompt_upper_bound`) are provided beside it and cannot alter `retain` or `verdict`. Verified with PM decision Q-A case ($N=60, \text{auto}=40, k=0 \implies 7.2\%$ switch vs. $4.87\%$ prompt). | Clean |
| **5** | Minor fix items and documentation audit (`test_verifier_select.py:612, 939`, `configs/README.md:358`, `notes/task-file.md:179, 220`) | Verified `test_point_estimate_is_the_false_pass_fraction_of_automatic_passes` tests $k=3 > 0$. Verified Claude non-default `max_response_bytes` reaches verifier settings. Verified Hypothesis decorators do not override `max_examples`. Verified `gemini_smoke._implementation_sha256` added to requalification list. Verified `configs/README.md` and task file documentation match code. | Clean |

---

## not_run

In accordance with the review constraints and execution rules:
- No shell commands or pytest runs were executed (per user rule: "run no commands unless the task says so"). All code paths and logic were verified by inspection of the source, tests, diffs, and review notes.
- No network, cloud provider, or live external API calls were made (no live Anthropic Claude API or Qwen VLM calls).
- No GPU execution was performed (agent environment is CPU-only).
- No subagents, web search, URL reading tools, or file system traversal outside the designated files were used.
- Stale live evidence bound to the modified hash scopes was not requalified (listed for post-acceptance qualification in `notes/task-file.md`).

## PM triage (2026-10-09)
- PASS accepted (job verifier-a2-delta-g3; g1/g2 ended without output after a denied read_file). No residual beyond the task file's list.
