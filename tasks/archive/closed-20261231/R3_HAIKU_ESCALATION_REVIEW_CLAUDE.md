> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-ESCALATION attempt 1 review (Claude Opus 5.5)

Commit `45d483fe` against base `c05caa89`; single pass (decision 112); CPU only, no network, no `.secrets/`.

**Verdict: RETURN** (one P2 in the attribution scope item; every trust, budget and exposure dimension is clean).

## Findings

| # | Sev | Where | Evidence | Observed vs expected | Impact | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P2 | `src/image_correction/planner_attribution.py:166-170`, table `:49-95`; wrappers `requirement_planner.py:538-548`, `:877-883`; doc `docs/generation-pipeline.md:100` | `reproduced`. Probe A: `RequirementPlannerService` (test `planner_service`) with the escalation absent, or present with `plain(allow_cloud=False)`, and local replies `["{", "{"]`. Probe B: the local provider sleeps past `timeout_seconds=0.5` | A: diagnostics `[unstructured_prompt_requires_planner, trusted_ledger_incomplete]`, giving reason `unstructured_prompt_requires_planner` and cause `unclassified`; expected `local_schema_failure` and `model`. B: diagnostics `[unstructured_prompt_requires_planner, planner_deadline_exceeded]`, giving reason `unstructured_prompt_requires_planner` and cause `unclassified`; expected a deadline reason and `prompt_or_system`, as the doc says | Bug class: precedence in the reason code, plus wrapper/context diagnostics that are not in the table. A planner ledger that returned nothing falls back to the structured ledger, so the structured-parser diagnostic (and the `planner_deadline_exceeded` wrapper) shadow the real cause. All `local_*` table rows are unreachable for natural-language prompts. Every deadline (reachable on the 8 GB default path), every opt-out (`allow_cloud=false`) and every non-escalating profile (H200, dev) is reported as `unclassified`. This defeats objective 5 (the model-vs-prompt measurement of the R3-E2E summary) and contradicts the doc. It never blames the model wrongly and never changes trust | Treat the structured-parser codes (`prompt_has_no_content`, `source_not_losslessly_parsed`, `unstructured_prompt_requires_planner`, `structured_semantics_unresolved`) as context, not reasons, when planner attempts exist. Add `planner_deadline_exceeded` to the table as `prompt_or_system` and let it win. Add tracked tests for A, B and the queued-deadline sibling (`test_requirement_planner.py:858` path) |
| F2 | P3 | `docs/generation-pipeline.md:100`; task `Configuration impact` row "job record / e2e summary" | `reasoned`: `LedgerAttribution.as_record` (`planner_attribution.py:107-113`) | The doc names the field `cause_class`, and the task names `ledger_cause`/`planner_attempt_sequence`. The record keys are `untrusted_cause`, `untrusted_reason` and `attempt_sequence` | A reader of the doc queries a key that does not exist | Rename in the doc and the task row when F1 is fixed |
| F3 | P3 | `contracts/README.md` | `reasoned` | It documents `qwen_failure_code` only; the new `escalation_failure_code` evidence field is not mentioned | Contract readers miss the new closed field | Add one line |

Residual (not a finding of this attempt): on a resumed job that re-plans, the call id is deterministic per job. `reserve_escalation` would then raise `ClaudeLedgerError` (not budget-typed) for a duplicate id, and neither `_attempt` nor the plan stage catches it. This was already true for FALLBACK at base. The REPAIR id adds a second id with the same property. I did not trace whether resume re-runs planning; the PM may want a separate check.

## Mutants (scratch copy `.tmp/rev/m`, focused tests, `-n 2`, through the limiter)

| # | Mutant | Result |
|---|---|---|
| MR1 | `requirement_planner.py:1073` the REPAIR hold disabled (`and False`) | killed: `test_repair_that_retypes_the_negative_is_never_trusted`, `..._count_...` |
| MR2 | `requirement_planner.py:795` repair gate ignores trust (`and True`) | killed: `test_trusted_claude_reply_is_not_repaired` |
| MR3 | `planner_attribution.py:164` any terminal failed attempt beats diagnostics (scope check removed) | **survived**: `test_haiku_escalation.py`, `test_generation_planner_identity.py`, `test_r3_e2e_generation_driver.py` (166 passed). This confirms F1: precedence for a terminal local attempt is untested |

## Coverage

| Dimension | Result | Basis |
|---|---|---|
| 1 Trust / false passes | clean | The REPAIR hold sits in `_attempt` for every provider (MR1 killed). The repair runs only on a readable, untrusted escalated ledger (MR2 killed). A dropped obligation gives NEEDS_REVIEW. Truncation maps to RESPONSE_FAILURE plus `output_truncated` and is never repaired. Attribution is computed after trust and never feeds back into it. `MAX_PLANNER_ATTEMPTS` 4 is the exact bound: NORMAL, retry, FALLBACK, REPAIR. The window route adds no repair (at most 3 attempts). `_primary_repair_due` needs a Claude primary, which excludes escalation |
| 2 Budget | clean | The repair reserves through the same controller under `BEGIN IMMEDIATE`, so the job cap of 3 includes it. Day ceiling 25 with shares 15 (8 GB) + 10 (H200). R-094 spend states are unchanged. FALLBACK and REPAIR call ids are distinct, and the FALLBACK id is unchanged. Resume exemption is unchanged. Explore-profile Hypothesis: 3 property tests passed (69 s). Note: the repair can use the third job slot; verification escalation is off in the 8 GB profiles, so no current conflict |
| 3 Default-allow exposure | clean | Only the two 8 GB profiles default to true. H200, dev and the other generation profiles are explicit false. The Gemini generator needs `submission.allow_cloud is True`, so the profile default never buys it. The 8 GB correction `policy.allow_cloud` true opens no cloud editor: there is no `gemini_interactions`/evaluated route. `include_source_image` is false, so planner requests are text-only. Credential code is untouched |
| 4 Failure paths | clean | Budget, truncation, refusal, malformed reply, timeout, connection and rate limit end `needs_review`/untrusted with closed codes (the test matrix passes). The duplicate-id residual is above |
| 5 Attribution | **F1, F2** | The table is closed and unknown codes are `unclassified` (never `model`). The summary reconciles. The provider label comes from the requirement producers. Precedence is defective, see F1 |
| 6 Config audit / goldens / stale evidence / JSON depth | clean | All audit rows are present and classified, with no `defect` literal. The digests were re-pinned with a comment. The stale list is complete and nothing was relabelled. There is no new parse site |
| Tests / docs | F2, F3 (P3) | `test_haiku_escalation.py`: 64 passed (`-n 2`). The doc is otherwise accurate |

## Pending decisions (views)

- Shared `max_output_tokens` 8192 on 8 GB; 4096 for dev/H200: agree.
- Repair only per request, not for the window trigger: agree; it is conservative.
- The correction contract default is unchanged, and the handoff passes the resolved `allow_cloud`: agree (exposure is reasoned clean above).
- No ledger still FAILS with `planner_identity_missing`: agree.
- A dropped-obligation repair returns the held ledger as NEEDS_REVIEW: agree.
- Cause precedence (a terminal escalation failure wins): acceptable. Recommend also recording the first Claude reply's model reason when a repair fails for budget or truncation, so model failures are not hidden as system failures in the summary. Not blocking.
- `claude_schema_failure` and `escalation_schema_failure` are `prompt_or_system` while `local_schema_failure` is `model`: defensible (Claude has a contract/format risk), but the user should confirm it, because it moves Haiku format failures out of the model class.
- Gemini needs an explicit `true`: agree.
- Overlay 15, H200 10, dev 15 with escalation off: agree.
- `MAX_PLANNER_ATTEMPTS` 3→4: agree (exact bound, above).
- H200 unchanged: confirmed.
- R-236 text update to 25 (15 + 10): PM action.

## Checks run

- Import origin is the worktree `src`, with no user site.
- `pytest tests/unit/test_haiku_escalation.py -n 2`: 64 passed.
- `-k property --hypothesis-profile=explore`: 3 passed.
- Probes A and B, and MR1-MR3, as above.

`not_run`: full suite (CI is canonical); Ruff and mypy (no suspicion; the author ran them); live calls and GPU.

The scratch copy included `pyproject.toml` besides the listed directories, for the pytest config. `.tmp/rev/` is deleted.
