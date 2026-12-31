> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VERIFIER-SELECT a1 review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `a8a6ede` against `958cde2`. Verdict: **PASS** (no P0-P2; seven P3; two product questions). Read-only; no network, provider or GPU.

## Findings (all P3)
| ID | Where | Finding | Evidence | Minimal fix |
|---|---|---|---|---|
| F-1 | `gemini_smoke.py:836-863` | `_implementation_sha256()` hashes `config.py` but is missing from the requalification list; sibling scopes (`embedding_live_smoke`, `flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`, wp9, wp10) are listed. | reproduced (grep) | add `gemini_smoke` to the list |
| F-2 | `test_verifier_select.py:342`, `:888` | explicit `@settings(max_examples=120/60)` overrides the `explore` profile (2000). All 144 discrete combinations checked by script: 17 accepted, 0 mismatches. | reproduced | drop decorator `max_examples` or set it only under `ci` |
| F-3 | `visual_composition.py:787`, `verifier_switch.py:155`, `visual_composition.py:710` | survivors: MB `expected_model_id=vision.model_alias` (no test with alias != `verification.model_id`); MC `point_estimate` never asserted with k > 0; MA `max_response_bytes` literal (fixture equals default, probably equivalent) | reproduced | differing-alias test; assert `point_estimate` with k > 0; non-default Claude `max_response_bytes` in a test profile |
| F-4 | `config.py:5803` vs `:1377-1380`, `:6111` | `verification.timeout_seconds` (0-3600) is not bounded by the vision gateway deadline chain; a larger value loads but the gateway cuts the call (fail-closed, setting not honoured). | reasoned | Qwen-only rule `verification.timeout_seconds <= vision.request_timeout_seconds` when `vision` is present |
| F-5 | `verifier_switch.py:51-60` | no `cannot_judge` label (R-179 excludes it from counts); an automatic pass with None raises, aborting the report. | reasoned | explicit `cannot_judge` label excluded from counts; decide when wiring R3-AUTO-MODE fields |
| F-6 | N067, `configs/README.md` | BOM stripped; stale cell refs `C:766`, `D:30`; duplicated `independence_scope` sentence | read | wording at acceptance |
| F-7 | task file | no Lessons section; Qwen `max_prompt_bytes` (294912) and `max_images` (66) unclassified (pre-existing V06 caps, `protocol-bound`); `explore` marked `not_run` by author | read | handoff fixes |

## Product questions
- **Q-A, false-pass denominator:** implementation uses automatic passes (n = auto passes, conservative). Decision 202b ("60 prompts so 198a is attainable") reads as n = prompts. Example: 60 prompts, 40 auto passes, 0 false: 7.2% (switch) vs 4.87% (retain). Recommend reporting both. User decision.
- **Q-B, author open questions:** (1) keep `verification.timeout_seconds >= claude.request_timeout_seconds` for `claude-api`; (2) keep Qwen byte/image caps as V06 protocol-bound source values; (3) keep the inert required block on 18 service profiles; (4) keep project-wide whitespace normalisation (4000 Hypothesis examples: only plain padding normalised; zero-width, case, fullwidth, trailing dot/hyphen refused).

## Coverage
Allowlist (144-combination oracle, 44-row attack table, 127 tests pass): clean. `model_id`/`provider_id` string space (4000 examples): clean. Factory dispatch: no residual `vision.model_alias`, `vision.verification_protocol` or `vision.request_timeout_seconds` read on the verification path; unknown provider raises. No cross-provider fallback; cloud refused unless `allow_cloud`. Reviewed replay identity unchanged. B3 lease budget: Qwen verifier deadline joins `vlm_callers`. Runtime revision (anthropic 1.12.1): fail-closed for missing/wrong version. Decision-198 helper: independent mpmath check, worst diff 5.7e-15; n=58 k=0 5.03% switch, n=59 4.95% retain. Provenance meaning unchanged. 38 profile digests change by exactly the four keys plus the removed `vision.verification_protocol`; the 39th (`external-sglang-qwen-image-2-1.example.yaml`) fails identically before and after. 8-file sample: no new failure. Cleanup clean.

## Commands
Slot limiter, worktree `src` origin asserted. `test_verifier_select.py`: 127 passed. `explore` runs capped (F-2). Own scripts: oracle, string probe, Clopper-Pearson check, profile dump comparison. Mutants MA, MB, MC.

## not_run
ruff, mypy (no suspicion); full suite; three known hanging files; live calls; stale-evidence requalification; per-file rerun of 133 profile-loading modules (sampled).
