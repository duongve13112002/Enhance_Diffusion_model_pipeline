> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-VLM-SELECT a2 delta review (Claude Sonnet 5.5, sonnet-qa-high, 2026-10-09)

Saved by the PM from the reviewer's reply. Reviewed `6dfcecb` against `aca96f8`. Verdict: **PASS** (no P0-P2; F1-F5 and every a1 P3 note fixed as classes; six P3 items).

## Process slip (reported by the reviewer)
A first `robocopy` for the mutant tree omitted `.secrets` from its exclude list and began copying it into the reviewer's scratch; the reviewer did not list or read the copied files, stopped the copy, deleted the partial copy and the tree, and rebuilt from `src`, `tests`, `prompts`, `configs`, `contracts`, `scripts`, `tasks` only. PM check: no `.secrets` directory remains under the worktree `.tmp/`; the scratch directory is gone. Lesson: bulk copies for mutants use an explicit directory allowlist.

## P3 items (non-blocking)
1. **Wiring, `prompt_enhancement.py:385-392` (reproduced).** No `src` caller of `.generate(` passes `original_ledger` or `generator_prompt_budget` (only the unused factory `create_async_openai_images_generation_client` and `scripts/qwen21_generation_smoke.py`). With `vlm` mode, or `caller_supplied` plus verify, the client returns `original_ledger_unavailable`, status `fallback`, no model call, enhanced prompt not sent. With ledger and budget supplied the R-187 path runs end to end (`ledger_equivalence_verified`; wrong budget identity gives `generator_token_budget_identity_mismatch`). Fail-closed; modes cannot enhance in production until an orchestrator passes both. Missing client-level no-ledger test. Fix: add the test; file the orchestrator wiring as a task.
2. **Placeholder identity, `prompt_enhancement.py:585` (reproduced).** `model_id=descriptor.get("model_id") or "enhancer-role"`; unreachable from `from_resolved`, reachable by direct construction (`_identity_json = "{}"` gives a hashed candidate ledger with `model_id: "enhancer-role"` while lineage `enhancer_model_id` is None). Silent fallback against R-191. Fix: refuse an identity without a descriptor `model_id` in the constructor; drop the `or`.
3. **Verified rewrite fails the request, `image_generation_client.py:336`, `prompt_enhancement.py:_budget_refusal` (reproduced).** A whitespace-padded rewrite passing the token budget and ledger check with `max_prompt_characters=64` gives `GenerationError invalid_prompt` (400) instead of the plain-prompt fallback (R-184, R-187); practically unreachable with committed limits. Fix: apply the character and NUL checks (`normalize_generation` limits) to the candidate inside the enhancer.
4. **Deadline interplay, `image_generation_client.py:278`, `config.py` (reasoned).** The enhancement window (up to 85 s in dev) runs inside `generation.request_timeout_seconds`; a smaller or close generation timeout raises 504 `deadline_exceeded` instead of falling back. Sibling of F4. Fix: validator that the generation timeout exceeds the enhancement window plus cleanup when the mode is not `off`.
5. **R-187 strictness, `prompt_enhancement.py:ledger_mismatch`.** Compares `kind` and NFKC-casefolded `text` of every requirement (raw spans), so any paraphrase falls back. Fail-closed and conservative; needs a PM or user decision on whether valid enhancements should ever pass.
6. **Docs and audit.** Configuration audit groups several values per row. Literal classes: `enhancement-candidate` (`:534`) protocol-bound; `UNKNOWN SCRIPT` (`:135`) protocol-bound parser sentinel; HTTP 400/503 (`image_generation_client.py:256, 332, 265`) protocol-bound; `admission-check` request id (`:261`) protocol-bound, never persisted; `approved_directories={"runs"}` (`config.py:6915`) safety-bound. Stale: `docs/note/N067:33`, R-184 wording in `tasks/REQUIREMENTS.md`.

## Verification of a1 findings
| Item | Result |
|---|---|
| F1, D-V1 | fixed; `APPROVED_QWEN_MODEL_ID = "qwen35-2b"` from the manifest destination; consumers use `configured_planner_identity`; 21 profiles use `qwen35-2b` |
| F2 | fixed; wp9 and wp13 tests pass |
| F3 | fixed; `config.py:6465-6511`, `:5563-5567` cover every connection |
| F4 | fixed (sibling in P3 item 4) |
| F5 | fixed |
| `roles.verifier` removal | done; refused with migration message; no `verification.*` keys added |
| a1 P3 notes, Gemini P3 | done |

## Coverage
Correctness (R-187, R-188), failure paths, lease and cleanup, evidence binding (except P3 item 2), golden digests (nine pins justified; gate BASE unchanged), configuration audit (P3 item 6), security (connection keys), inherited failures (42 failed on a2 vs 43 on base, same families), Hypothesis explore, tests (missing client-level no-ledger test).

## Commands
Through `test_slot.py`: a2, modes, selection tests 145 passed; golden, modes, a2, selection, wp13, wp9, wp8 live process, image generation with `--hypothesis-profile=explore` 453 passed; inherited-failure families compared on a `git archive` of `aca96f8`. Reviewer mutants M1-M3 killed.

## not_run
Full suite, ruff, mypy, author's mutant runner, CI; live GPU/VLM/WeeLLM/H200; qualification-evidence rebinding for the edited `image_generation_client.py` and `prompt_enhancement.py` (in implementation-hash lists of several evidence modules); per-failure diagnosis of inherited failures.
