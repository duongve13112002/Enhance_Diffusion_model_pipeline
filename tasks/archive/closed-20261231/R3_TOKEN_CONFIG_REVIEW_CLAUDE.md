> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-TOKEN-CONFIG attempt 1 review (Claude, decision 112 single pass)

Reviewer `opus-tokencfg-rev` (`opus-qa-high`, Claude Opus 5.5, effort high). Diff `65e41963..2c2ed68c`; R-IDs per [R3_TOKEN_CONFIG_TASK.md](R3_TOKEN_CONFIG_TASK.md).

**Verdict: ACCEPT.** No P0-P2 finding. The four P3 items below are for the PM at integration.

## Findings

| ID | Sev | Location | Command / input | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P3 test-coverage | `src/image_correction/requirement_planner.py:641` (`_primary_repair_due`), `:896` (Gemini fallback guard) | Mutants on a scratch copy: m1 drops `and self._attempt_allowed(attempts)` at 641; m2 drops the guard at 896. Focused run: `test_slot.py -- python -m pytest tests/unit/test_planner_attempt_cap.py test_requirement_planner.py test_claude_escalation.py test_claude_roles.py test_gemini_flash_lite_planner.py -n 2` | Both mutants survived 362 tests; they should have been killed. m3 (the window guard at 702) was killed by `test_cap_of_one_ends_a_window_routed_claude_call_in_review`. | The current code is correct. A regression at either guard would let a cap-1 Claude-primary profile, or a cap-2 Gemini-fallback profile, make a paid call over the cap with no failing test. | Promote the 3 probe tests below into `tests/unit/test_planner_attempt_cap.py`. They pass on `2c2ed68c` and kill m1 and m2. | reproduced |
| F2 | P3 docs | `docs/dev-8gb.md:15` ("16,384 context tokens"; its VRAM figures were measured at 16384); `docs/note/N070-claude-provider-implementation.md:11` ("The profile's 4096 output cap"); `docs/note/N029-*.md:52` (Qwen `vision.max_output_tokens` 4096) | `git diff 65e41963 2c2ed68c -- docs` plus a grep of the live docs for `16384`, `16,384` and `4096` | These live docs still state the old values; they should say 28672 context and 8192 output. `N024:22` reads as historical, which is acceptable. | Operators read the wrong context size and the wrong VRAM basis for 8 GB. | Update these lines at acceptance (decision 113) and mark the 8 GB VRAM figures as measured at 16384. | reasoned |
| F3 | P3 audit | `configs/dev.yaml` and `configs/linux-h200.yaml` `claude.max_output_tokens` 4096→8192; the cost path is `claude_usd_budget.py:166-177` and `claude_client.py:727-731`; the context check is `claude_client.py:646` | Read the worst-case reservation formula: `input_upper*in_price + max_output_tokens*out_price` | The audit does not mention that the output share of the USD reservation per escalation call doubles; it should. | Small: Haiku has a 1M context, and the extra is about USD 0.02 per call against a budget of about USD 3.3 per day. Fewer calls fit the same daily cap. | Add one audit line: "Claude worst-case reservation output share 2×; budget unchanged". | reasoned |
| F4 | P3 merge | `tests/unit/test_auto_reference_off_golden.py` pins for `dev.yaml` (≈134) and `linux-h200.yaml` (≈142); only the `dev.yaml` comment records a pre-change digest | Compared these hunks with the R3-MASKFREE-ROUTES, R3-COUNT-REMOVE and R3-COUNT-READING (`04b59ada`) hunks | R3-MASKFREE-ROUTES also re-pins these two digests, which gives a textual conflict. Whichever lands second must recompute them, not pick a side. | A wrongly resolved pin fails CI loudly. It is not silent. | When merging, recompute the digests on the merged profiles and record the pre-change digest for all nine pins. | reasoned |

**Probe tests for F1.** I ran these on a scratch copy. They pass on `2c2ed68c` and kill m1 and m2. They reuse the helpers in `test_planner_attempt_cap.py`:

- **Gemini fallback blocked at cap 2.** Qwen returns `{` twice, with a Gemini fallback configured and no escalation.
  - Expected: `qwen.calls == [NORMAL, REPAIR]`, Gemini is never called, the result is a review ledger, and `len(planner_attempts) == 2`.
- **Gemini fallback runs at cap 3.** Same setup.
  - Expected: Gemini is called once and `len(planner_attempts) == 3`.
- **Claude-primary repair blocked at cap 1.** A window-routed Claude call returns an incomplete plan, with `primary_repair_attempts=1`.
  - Expected: exactly 1 Claude call, a review ledger, and `len(planner_attempts) == 1`.

## Coverage

| Dimension | Result |
|---|---|
| **Inventory** | Clean. I grepped `src` and `scripts` for `max_tokens`, `max_output_tokens`, `max_new_tokens`, `n_predict`, `maxOutputTokens` and `num_predict`, and every hit is config-wired. `vlm_gateway.py:159` takes the max of the stage outputs, and the enhancer's 8192 equals the stages. `qwen_client.py:349` raises on a budget mismatch, which is fail-closed. The Gemini planner sends `max_output_tokens` (`gemini_flash_lite_planner.py:98,221`). |
| **Fit checks** | Clean. The per-slot split is `context_size // server_parallel_slots`, and the rule is `max(stage outputs) + images*image_max_tokens < per-slot`. The thinking budgets are validated below the output limit (`config.py:1187`, `vlm_runtime.py:100`, `claude_settings.py:407`, `wp8_contracts.py:579`). The guard is partial and static (prompt text is excluded), and the docs say so. |
| **No clamp** | Clean. No runtime clamp exists. `test_undersized_context_fails_validation_instead_of_clamping` covers both a 16384 context and a planner override of 14336. |
| **Context raise 16384→28672** | Consistent across the 4 managed profiles, the Vast `l40s-host.json` and `rtx5090-host.json`, and the task docs. External profiles have `context_size: null` and are unchecked. F2 covers the stale docs. |
| **Attempt cap, branches** | Clean in code. Guards sit at 641, 702, 780, 817, 838 and 896. The first NORMAL attempt is unguarded, which is correct because the cap is at least 1. Tracked tests cover caps 1-4 on Qwen + escalation and caps 1-2 on the window route. The 641 and 896 guards are untested (F1). |
| **Evidence and ledger schema** | Clean. `_attempt` appends exactly one evidence record per call. `planner_attempts` has `max_length=MAX_PLANNER_ATTEMPTS` (= the protocol limit) and a uniqueness check. Capped sequences are prefixes of valid sequences, and a blocked call ends in the existing `trusted_ledger_incomplete` review. |
| **Protocol limit of 4** | Truthful. The longest legal sequence is normal, Qwen retry, Claude escalation and its repair. The constructor forbids escalation together with another fallback (`requirement_planner.py:397-414`). |
| **Config validation** | Clean. `max_attempts` has `ge=1` and `le=PLANNER_ATTEMPT_PROTOCOL_LIMIT`, is required, and has no source default. `gemini_fallback.max_output_tokens` has `ge=1` and `le=65536`. My probe on raw `dev.yaml` with either key deleted fails through the explicit-declaration validator ("must declare every setting explicitly"), which is the right reason. |
| **Defaults and profiles** | Clean. Every committed profile and example uses 8192 and `max_attempts: 4`; the test checks at least 60 sites. |
| **Golden pins (9)** | Every re-pinned profile changed in this diff. Only the `dev.yaml` pin records its pre-change digest (nit, F4). |
| **Stale-evidence list** | Plausible. I did not re-verify it entry by entry. |
| **Audit rows** | Overrides and refusals exist for vision, the enhancer, the cap, the Gemini fallback and Claude, plus the context refusal. The Claude cost row is missing (F3). |
| **Docs** | F2. |
| **Mutants (3 of 3)** | m1 survived, m2 survived (F1), m3 killed. All ran on a scratch copy with focused tests at `-n 2`. |
| **Merge risk** | F4. Hunks in `config.py`, `requirement_runtime.py`, the profiles and `test_config.py` do not overlap: R3-COUNT-REMOVE touches `config.py` 5341-7400, R3-MASKFREE-ROUTES touches 3382-3828, and R3-COUNT-READING touches neither `config.py` nor the profiles. The new required fields make any sibling-added profile or constructor call fail loudly. |
| **Security and secrets** | `.secrets/` was not opened. The diff adds no credentials. |
| **Lifecycle** | No process was started apart from pytest and probes; none remain. |

## View on the context raise

The raise is necessary and fail-closed:

- With 2 slots at 16384, an 8192 output plus one image could not fit, so validation would rightly refuse the profile.
- With 28672, the per-slot context is 14336. That keeps the enhancer's old room of 6144 tokens and raises the stage prompt room after one image from 3072 to 5120 tokens.

Two caveats remain:

- **8 GB KV-cache VRAM at 28672 is unmeasured** (`not_run`, no GPU). It stays a "PM decision pending user review" until the RTX smoke measures it.
- **Prompt length is not admitted dynamically.** The static guard excludes prompt text, so an over-long prompt is still caught only by the server's own context error.

## not_run

- **Full suite:** worktrees never run it (decisions 111/120); Ubuntu CI is canonical.
- **GPU or VRAM measurement, and live Qwen, Gemini or Claude calls:** no hardware, and no paid calls.
- **Rerun of the implementer's Ruff, mypy and focused checks:** superseded (decision 111); only my probes and mutants ran.

## Process disclosure

- **Wrong interpreter.** The script that wrote the 3 mutant copies (plain string replacement) ran with a bare `python` from Git Bash instead of the project `.venv`. Every pytest and probe ran through the `.venv` interpreter via `test_slot.py`, with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH` set to the scratch `src`.
- **Cleanup.** The scratch directory `.tmp/rev/` is deleted before handoff.
