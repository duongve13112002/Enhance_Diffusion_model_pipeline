> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-HAIKU-USD-BUDGET attempt 1 review (Claude)

- **Reviewer:** `opus-usd-rev`, Claude Opus 5.5, effort high, single pass (decision 112). Reviewed `6887e561` against `99fea7ba`, with the PM's `tzdata==2026.5` pin.
- **Requirements:** R-094, R-236, R-246; decisions 296a, 297c.
- **Verdict: ACCEPT.** No P0-P2 finding. Six P3 findings follow; none blocks.

## Checks run (once)

| Check | Result |
|---|---|
| Import origin | worktree `src/image_correction/__init__.py`; `ZoneInfo('Asia/Ho_Chi_Minh')` resolves (tzdata 2026.5 in `.venv`) |
| `tests/unit/test_claude_usd_budget.py --hypothesis-profile=explore -n 2` | 96 passed; the real-zone test runs and passes now |
| Pricing page (https://platform.claude.com/docs/en/about-claude/pricing, read 2026-10-13) | Haiku 5.5 up to 100,000 prompt tokens: $0.10 / $0.125 / $0.20 / $0.01 / $0.50. Over 100,000: $0.50 / $0.625 / $1 / $0.05 / $2.50. "A request's prompt length counts all of its input tokens, including cache reads and cache writes"; `inference_geo: "us"` is 1.1x on all categories, including the over-100k tier on Haiku 5.5. **All six profiles and the task's research row match.** |
| Reviewer probes (scratch, real zone, no stand-in) | 3 passed: (1) a reservation at 2026-10-31 23:59 +07 is admitted, and one at 2026-11-01 00:00:01 +07 is refused with `usd_no_credit_for_month`; (2) a row at 00:30 local counts in today; (3) a credit of `0.3` with 3 × `1/10` is admitted exactly, and 1e-12 more is refused (exact `Fraction`, no float drift) |
| Real ledger, read-only (`mode=ro`) | 0 escalation rows; 24 evaluation rows. The 21 succeeded ones total ≈ $0.042 at Haiku 5.5 prices (max $0.003 per call) |
| Reviewer mutants (scratch copy; focused files `test_claude_usd_budget.py`, `test_generation_resume_claude.py`; `-n 2`) | m1 **survived**: USD spend skips resume-exempted rows (`claude_call_ledger.py:433` SQL). m2 **survived**: `today_start` uses UTC midnight instead of the zone's midnight (`claude_usd_budget.py:206`). m3 killed: the worst case is always priced at the standard tier (`:164`). |

## Findings

| # | Sev | Where | Input / probe | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P3 (test gap) | `claude_usd_budget.py:206`; tests `:457-515` | mutant m2 (UTC day start) | No test places a row between local midnight and 07:00 (+07) of today, so a wrong day boundary goes unnoticed. Expected: a boundary test. | The code is correct today. A regression would over-admit pacing by about x·(1-1/days) for spend x made in the first 7 local hours. | A test with a row at `at(16, 0, minute=30)` and now `at(16, 20)`: it must count in today (the reviewer's probe 2 is that test). | reproduced (mutant survived) |
| F2 | P3 (test gap) | `claude_call_ledger.py:428-434` | mutant m1 (resume-exempted rows unpriced) | No test proves that a crash-left row exempted by `exempt_interrupted_escalation_calls` still costs its worst case in USD. Expected: a test for that. | The code is correct. A regression would let a resumed job free money that may already be billed (decision 246 (b) exempts only the per-job cap). | Reserve, dispatch, exempt, then assert that `usd_status().month_spend` is unchanged and that the cap still refuses. | reproduced (mutant survived) |
| F3 | P3 (attribution) | `prompt_enhancement.py:1171`; verification `generation_acceptance.py:1412` | USD refusal during prompt enhancement or verification escalation | Enhancement records `claude_rate_limited` (from `error.outcome`), and verification records `claude_escalation_failed_escalation_error` (reasoned: no handler maps `escalation_failure_code` in `claude_visual_transport.py` or `generation_verification_escalation.py`). Expected: the closed label `usd_budget_exhausted`. The planner path is correct. | Diagnostics only. Fail-closed is kept: the plain prompt or the local verdict is used and nothing is sent. The same conflation already exists for the call-cap `budget_exhausted`. | Map `error.escalation_failure_code` when it is present (`claude_{code}`) in enhancement, and carry it into the verification failure label; do the same for the call-cap sibling. | reasoned (full path read) |
| F4 | P3 (read-out) | `claude_call_ledger.py:461-470`; `claude_usd_budget.py:225` | `usd_status` uses `unknown=0` and `worst_case=0` | The read-out prices a pre-guard row at 0, but the guard charges it the current worst case. The read-out's `refusal` is `None` even when the remainder is smaller than one call's worst case. Expected: the read-out matches what the guard will do. | Reporting only. There are 0 escalation rows in the real ledger, so no pre-guard rows exist and the summary equals the ledger today. | Document `refusal` as "for a zero-cost call", or report `next_call_worst_case_usd`. | reasoned |
| F5 | P3 (integration) | 12 untracked `configs/**/*.local.yaml` in the main checkout (`claude-vlm.local.yaml`, `r3-gen-8gb*.local.yaml`, `r3-e2e-knowledge-profile.local.yaml`, `zz-2bdec-*`) | grep shows `max_api_errors` present and `usd:` absent | After the merge these profiles fail validation (`usd` is required, with no default). This is fail-closed, so nothing is spent. Expected: the user's live profiles keep loading. | The next live run aborts at load until the block is copied in. | The PM copies the `usd` block from `overlays/claude-escalation.example.yaml` into each live local profile. | reproduced (grep) |
| F6 | P3 (docs) | `tasks/R3_HAIKU_USD_BUDGET_TASK.md:31,35,71,78-79,85` | read | The task file still says tz data is missing, the real-zone test skips, and tzdata must be added. The PM pin is in, and the test now passes. | A stale record. | Update these rows at integration; optionally note `tzdata` in `docs/dependencies-and-environments.md` (section 9). | reproduced |

Also noted, not a finding: `CLAUDE_USD_MONTH` uses `\d`, which also matches Unicode digits. A month key such as `２０２６-10` validates but never matches the computed month, so escalation is refused (fail-closed, no wrong spend). Use `[0-9]` if you want to reject it at load time.

## Coverage

| Dimension | Status | Evidence |
|---|---|---|
| Concurrency and credit | clean | The USD check runs inside the same `BEGIN IMMEDIATE` as the call caps, before the insert (`claude_call_ledger.py:360-416`). In-flight, ambiguous and `no_response` rows are charged their admitted worst case. The race tests at `:716-758` pass. |
| Strict repair and prompt enhancement | clean | Both reach `ClaudeEscalationController.complete` → `escalation=ticket` (`claude_escalation.py:143-144`). Repair test at `:819`. |
| Resume and crashes | clean (F2 is a test gap) | Rows are never deleted. Exempted and crash-left rows keep their worst case (`resumed_escalation_call_id` reserves a new id; the old row remains). |
| Un-settled and errored calls | clean | `api_error` and `cancelled` cost 0 (Anthropic does not bill non-200 responses). HTTP 200 without usage is charged its worst case. `sdk_max_retries` is `Literal[0]` (`claude_settings.py:340`), so there is no hidden second request per reservation. |
| Worst-case bound | clean (residual) | Input is priced at the dearest input-side price (1h write). Output is priced at `max_tokens`, which includes thinking (documented). The tier is picked on the upper bound (monotone, so correct). The text bound is UTF-8 bytes, at least as large as the token count for byte-level BPE. Residual, not proven: provider-side framing or structured-output preamble tokens are not counted explicitly. The byte slack (about 3-4x for English) covers them in practice; the impact is a few hundred tokens × $0.10/MTok. |
| Float rounding | clean | Exact `Fraction(repr(float))` arithmetic (probe 3). Only the read-out formats to 6 decimals. |
| Calendar | clean (F1 is a test gap) | Month and day boundaries use the zone. `days_left` includes today. On the last day the allowance is the whole remainder. A month without credit refuses. An unknown zone raises `ClaudeUsdSetupError` before any row. DST gaps at midnight could only over-count (not relevant for +07). |
| Configuration | clean | Every leaf is validated and has an override and a refusal test. The price row is keyed by model id, and escalation without a row fails validation. All six profiles are as described. `dev.yaml` and `linux-h200.yaml` have escalation off and a credit of 0.0. All profiles on one host share one ledger path, so the credit cannot be double-counted per host. |
| Failure paths and attribution | clean (F3) | Closed `UsdRefusal`; the log line carries only the label; `RATE_LIMITED` + `USD_BUDGET_EXHAUSTED` are consistent with `escalation_failure_code_matches_outcome`. Both new table keys are `_SYSTEM`, alongside `budget_exhausted`. |
| Reporting and secrets | clean (F4) | The e2e summary and `scripts/claude_usd_status.py` both call `ledger.usd_status`. The script never loads the key. Note: the ledger constructor creates the DB and tables if they are absent. |
| Tests, Hypothesis, mutants | clean (F1, F2) | Explore profile green. The implementer's 12 mutants were not replayed (unchanged targets). Reviewer mutants: 1 killed, 2 survived (test gaps). |

## Views on the pending decisions

| Decision | View |
|---|---|
| `tzdata==2026.5` pin | Endorse. Windows needs it. Linux uses the system database first. |
| Credit per ledger (8 GB 100.0; dev and H200 0.0) | Endorse. One Anthropic key is shared across hosts, so the user must split the $100 explicitly before H200 escalation is enabled; until then 0.0 is correct. |
| Evaluation rows unpriced | Accept as a bounded under-count: lifetime at most 60 calls; the real ledger's 21 calls total ≈ $0.04. Record it as a known residual. |
| `no_response` at worst case; `api_error`/`cancelled` at 0 | Endorse. |
| Cache writes at the dearer TTL; a missing cache counter is 0; missing input or output means worst case | Endorse. |
| Pre-guard rows at the current worst case | Endorse for the guard (none exist). See F4 for the read-out. |
| NULL or future `reserved_at` counts in the month and today | Endorse (it can only over-count). |
| `*.local.yaml` skip in the profile test | Acceptable. |
| Monthly keys | Operational: there is no `2026-11` key, so **escalation is refused from 2026-11-01 00:00 +07** until the user states November's credit. The PM should ask the user before the month ends. |
| Pacing vs the user's goal (297c) | `even_daily` matches "make it last to month end". At about $0.002-0.006 a call and 25 calls a day, the monthly spend is about $5 or less, so the call caps bind first and most of the credit is saved. |

## Cleanup

All reviewer scratch files under the worktree `.tmp/rev/` (mutants, probes, basetemps) were deleted. Nothing is running. `.secrets/` was not touched.
