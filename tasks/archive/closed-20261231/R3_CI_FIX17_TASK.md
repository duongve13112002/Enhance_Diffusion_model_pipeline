> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-CI-FIX17: exact-float backoff assertions fail on Ubuntu (decisions 112, 130, 259; R-254)

Role: Sonnet implementer (claude-sonnet-5-5). Branch `r3-ci-fix17-20261017`, base `2f9b8301`. Step 0 skipped: the brief marks the task `trivial`. Test-side only; no product defect found.

## Configuration impact

None: only test files changed. No setting, default, profile or literal in `src/` is touched (no Configuration audit rows apply).

## Diagnosis (confirmed, with one correction to the PM text)

- The failing value is not `Dispatcher._wait_until` (`client_dispatch.py:425-437`; callers sleep `until - clock()` at `generation_http_client.py:764`, `dino_identity_client.py:218`). A lone-endpoint 429/502/503/504 retry never reaches a `wait` step.
- The value is the backoff pause in the send branch: `pause = min(settings.retry_backoff_seconds - (self._monotonic() - failed_at), deadline - self._monotonic())` at `generation_http_client.py:774-777` and `dino_identity_client.py:231-234`. `failed_at` is read at `generation_http_client.py:811` / `dino_identity_client.py:272`.
- A real `time.monotonic()` advances by microseconds between `failed_at` and the pause computation, so the pause is `0.5 - 3.8e-5`. The Windows clock is too coarse to move.
- Product behaviour is right (the backoff counts from the failed attempt and never sleeps past it); the exact `==` was wrong.

## Fix

Both clients already take a `monotonic` seam (`HttpGenerationService(monotonic=)`, `DinoIdentityClient(monotonic=)`), so no product change.

- `tests/unit/test_generation_http_client.py`: `adapter()` gets an opt-in `monotonic` keyword; `test_a_transient_status_is_retried_within_the_bound_then_succeeds` passes a frozen clock (`lambda: 1000.0`). Added `from collections.abc import Callable`.
- `tests/unit/test_dino_identity_client.py`: `_client()` gets an opt-in keyword-only `monotonic`; `test_refusals_before_start_are_retried_within_max_attempts` and `test_a_gateway_answer_is_retried_on_a_lone_endpoint_up_to_the_profile_total` (recovery half) pass the frozen clock.
- Opt-in only: other tests keep the real clock (the deadline tests need it).

## Sweep (class: a duration computed from a real clock asserted with `==`)

Greps over `tests/` (regex on `sleeps?|slept|delays?|pauses|waits|waited|backoffs?|timeouts?|elapsed|durations?|intervals?` followed by `== [0.x` and the wider `sleep\w*|nap\w*|backoff\w*|until\w*`, plus `== [` forms), about 60 hits. Each hit was classified:

- Real clock, fixed: the 3 tests above (8 parametrised cases). No other site found.
- Fake or injected clock already (exact value is deterministic): `test_flux2_private_http.py:2870` (`monotonic` patched), `test_auto_reference_client.py:482`, `test_r3_e2e_yield.py:1137,1157` (`clock=lambda: now[0]`), `test_r3_e2e_a3_followup.py`, `test_generation_pipeline_attempt2.py:525,550`, `test_generation_resume_pipeline.py:459`, `test_sam3_smoke.py:419`, `test_region_replan_gate.py:313`, `test_relative_count_method.py:639`, `test_generation_reference_verification.py:594`, `test_wp8_live_*`, `test_linux_process_ownership.py` (already `pytest.approx`).
- Constants passed through, not clock-derived: `test_b3_wire_lifecycle.py:541`, `test_qwen_client.py:468`, `test_editor_smoke.py:99`, `test_auto_reference_a8_fix1.py:563` (fixed poll), `test_count_set_generation.py`, `test_retrieval_eval_cli.py` (fixed pauses), config-value assertions (`*_seconds == 0.0`, `0.123`).
- S3 clients VLM, SAM 3, SDK and embedding: `test_sam3_client_dispatch.py`, `test_sdk_dispatch.py`, `test_client_dispatch.py`, `test_vlm_backend_dispatch.py` use injected `Clock` doubles; none compares a real-clock duration.
- Tests using `time.monotonic()` themselves (`test_dino_identity_client.py:878-931`) assert only upper bounds (`< 1.2`), not equality.

Limit: a grep sweep; a duration asserted under a name the patterns miss would not be found.

## Evidence

- Import origin asserted: `image_correction.__file__` under the worktree `src`.
- `test_slot` pytest, worktree `src` on `PYTHONPATH` and `-o pythonpath`, `ANTHROPIC_*` cleared, basetemp under `.tmp/ci-fix17/`: `tests/unit/test_generation_http_client.py tests/unit/test_dino_identity_client.py` -> `196 passed in 16.53s`.
- `ruff check` -> `All checks passed!`; `ruff format --check` -> `2 files already formatted`; `flake8` -> no output (clean). mypy not run on tests (not requested).
- Mutants (scratch copy, `-k retried`, both clients mutated at `generation_http_client.py:775` / `dino_identity_client.py:232`): `2 * retry_backoff_seconds - ...` -> 8 failed (every target case); `retry_backoff_seconds + 0.25 - ...` -> 8 failed. Both killed by the intended assertions (`sleeps == [0.5]`, `slept == [0.25]`); the unmutated run passes.
- Linux itself was not run: the frozen clock removes the dependence on clock granularity by construction, so the Ubuntu CI of the push is the confirmation.

## LESSON and budget

`tasks/LESSONS_LEARNED.md` gets the CI-FIX17 entry. The CI-FIX16 entry is archived verbatim in `tasks/archive/LESSONS_LEARNED-entries-20261017.md` with its prevention rule folded into the "Scope tests for a delta by class" digest bullet. Size 19972 of 20000 characters (`tools/agent-workflow/doc_budgets.json`).

## not_run

Full suite (worktrees never run it; Ubuntu CI is canonical); Windows+Ubuntu dispatch; mypy; Hypothesis (no grammar or parser changed); GPU, network and paid calls (none allowed).

## Handoff labels

- Current status: complete, uncommitted (the PM commits).
- What was already done: diagnosis, 3 tests fixed with a frozen clock, sweep, lesson with archive, 2 mutants killed.
- What the next agent must do: commit; confirm on the Ubuntu CI of the push.
- What must not be repeated: no re-sweep or re-mutation on the same bytes; do not add a product seam (both clients already have one).
