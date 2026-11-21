# HOOK-0171 review: Codex 0.171 hook guard (R-261)

## Step 0 plan (read-only reviewer)

1. Read the diff `6e74b8bf..8aec9330` for `tools/agent-workflow`, the task file and the pre-mortem.
2. Decode the pinned fixture, check its SHA-256 and compare its required keys, enums and nullability with `identity()` and `validate_model_request()`.
3. Probe `identity()` by feeding hook-shaped dicts (no attack fixtures) and trace receipt writing, readback and the probe flow.
4. Run `test_codex_hooks.py` and `test_codex_hook_probe.py` once through `test_slot.py`.
5. Check pre-mortem coverage plus peer lessons (a) no exception text or key names, (b) subagent thread refused, (c) compaction writes no context observation.

Reviewed bytes: HEAD `8aec9330` (worktree `tools/agent-workflow` clean against it). Scratch copies came from `git show`.

## Verdict: ACCEPT

No P0-P2 defect. Five P3 items, none blocking. `test_codex_hooks.py` + `test_codex_hook_probe.py`: 263 passed in 82.37 s (`-n 2 --dist loadfile`, one slot).

## Findings

| # | Sev | Where | Evidence |
|---|---|---|---|
| F1 | P3 | `codex_guard.py:185-186`, `:246` | reproduced |
| F2 | P3 | `codex_guard.py:418-427` | reproduced (test asserts it) |
| F3 | P3 | `codex_guard.py:188-190`, `:237` | reproduced |
| F4 | P3 | `codex_hook_probe.py` finally block (`receipt.unlink` then `policy.unlink`) | reasoned |
| F5 | P3 | `codex_guard.py:187` | reasoned |

### F1 (P3): fresh launch admits a subagent-shaped event; only the readback refuses it

- **Input:** policy `thread_id = None`, event `session_id = "T"`, `thread_id = "sub"` (and a variant with both foreign).
- **Observed:** `identity()` returns without error (probe output `fresh: thread_id != session_id ACCEPTED`, `fresh: both differ ACCEPTED`). The guard appends a `context` receipt. `read_receipts` later raises `model request receipt belongs to another thread` (`codex_hooks.py:403-404`). `test_model_request_binds_fresh_receipt_at_readback` pins exactly this.
- **Expected (peer lesson b):** the adapter refuses a thread whose `thread_id` differs from `session_id`. The upstream schema describes `thread_id` as "the issuing thread within its shared session", which is the subagent case.
- **Impact:** fail-closed at readback, so no wrong acceptance. The refusal comes after the turn, from the receipt log rather than the adapter. Not P2 because no wrong result is produced.
- **Minimal fix:** in `validate_model_request`, require `event["thread_id"] == event["session_id"]` whether or not the policy thread is known. The README already says both equal the policy thread when known, which implies this equality. The PM host probe should confirm it on a live root thread.
- **Class:** identity binding when the anchor is unknown. **Siblings probed:** the known-thread case is refused (`unexpected model request thread`); the PreToolUse, PostToolUse and Stop events never carry `thread_id`.

### F2 (P3): compaction kinds write a `context` observation

- **Input:** `kind = foreground_compaction` or `background_compaction`, completed with usage.
- **Observed:** `observe()` writes `{"type": "context", "kind": ..., "input_tokens": N}` for every kind (`test_model_request_schema_matrix` asserts the row for each kind). Isolation is done only by the reader (`codex_hooks.py:426`).
- **Expected (peer lesson c):** compaction writes no context observation.
- **Impact:** the task invariant (a compaction observation cannot set or clear sampling context) holds at readback. The only readers are `read_receipts` and the probe (grep over `tools/`), both kind-aware. A future reader that tests `type == "context"` alone would count compaction tokens.
- **Minimal fix:** write compaction under another `type` (for example `compaction`) or write nothing, and keep the kind-aware reader as a second layer.
- **Class:** accounting by category. **Siblings:** none found.

### F3 (P3): empty-string `agent_id` or `agent_type` passes

- **Input:** valid PostModelRequest plus `agent_id: ""`.
- **Observed:** accepted (probe `agent_id empty str, known ACCEPTED`). The check is `event.get("agent_id") or event.get("agent_type")` (`codex_guard.py:237`), which only refuses truthy values. The new check at `:188-190` only requires a string.
- **Expected:** a stricter guard refuses any presence of subagent metadata. `agent_id: None` is refused by the new check, but not by the older PostToolUse/PreToolUse path, which accepts it.
- **Impact:** low. An empty id plausibly means "no agent".
- **Minimal fix:** refuse `"agent_id" in event or "agent_type" in event` for all kinds, or require a nonempty string and then refuse.
- **Class:** falsy-versus-present marker. **Sibling:** same line for PreToolUse and PostToolUse (older code).

### F4 (P3): probe cleanup order

- `finally: receipt.unlink(missing_ok=True); policy.unlink()`. If the receipt unlink raises (for example a Windows sharing violation), the policy file stays behind.
- **Fix:** unlink the policy in an inner `finally` or in its own `try`.
- **Evidence:** reasoned. The tests cover only the success and fault paths where unlink works.

### F5 (P3, residual risk, PM-approved decision): non-null `transcript_path` is required

- Upstream `NullableString` allows null. The guard refuses it for PostModelRequest (`codex_guard.py:187`, README "requires transcript path metadata"), per PM answer to Q3.
- If a live 0.171 session ever emits null (for example an ephemeral thread), every model request becomes a `hook_failure` and the turn fails at readback. The synthetic probe cannot surface this. Record it for the live host checklist.
- The attempt minimum of 1 (upstream generated minimum 0) is likewise a PM-approved, documented narrowing.

## Coverage table

| Dimension | Result |
|---|---|
| Fixture bytes | Decoded to 4151 bytes, SHA-256 `5182c45d…13b0`, equals the pinned value in the fixture README and `test_model_request_schema_is_pinned`; no trailing newline preserved. Clean. |
| Required/optional keys | Guard set = 6 common + `attempt_number`, `kind`, `request_id`, `thread_id` + `status`, `error`, `response_id`, `token_usage`; optional `agent_id`, `agent_type`. Equals the schema `required` union. Unknown or missing keys refused (`shape`, `codex_guard.py:164-171`). Clean. |
| Nullability | Only `error`, `response_id`, `token_usage` accept null (`:191-195`). `kind`, `status`, `attempt_number`, ids, transcript refuse null (tests at `{"status": None}`, `{"request_id": None}`, `{"transcript_path": None}` and others). Clean. |
| bool as int | `type(x) is int` for `attempt_number` and every usage count; bool refused (probe `bool token REFUSED`; tests cover `True`). Clean. |
| `attempt_number` | Must be at least 1; 0, -1, 1.0, None refused; `10**12` accepted, so no source ceiling (S23). Clean. |
| Enums | `kind` and `status` closed enums; unhashable or dict values refused with a fixed message. Clean. |
| Usage object | Required five counts, optional `cache_write_input_tokens`, unknown key refused, counts non-negative ints. Clean. |
| Identity | Known policy thread binds `session_id` and `thread_id` (`:246`, `:185`); fresh launch binds at readback (F1). |
| Receipt after validation | `run()` calls `identity()` before `observe()` (`:502`, `:523`); invalid input yields exactly one `hook_failure` row (test `invalid_input_leaves_only_failure_receipt`). Clean. |
| Readback | Both ids and kind checked per context row; compaction does not set or clear sampling context (`codex_hooks.py:426`). Clean for the task invariant (F2 for peer lesson c). |
| Probe | Dispatches four events through the real adapter, iterates the whole receipt stream so any `hook_failure` raises, requires a sampling receipt with the expected count, cleans receipt and policy (F4). Tests: none, missing, compaction-only, injected failure. Clean. |
| Lesson (a) texts | Every new refusal message is a fixed literal; `shape` names no keys; `failure_reply` records only the exception class name (`:530`, `:547`). The readback echoes only guard-written `event` and `reason`. Clean. |
| Lesson (b) | Known thread refused; fresh launch refused only at readback (F1); truthy `agent_id` or `agent_type` refused, empty string not (F3). |
| Lesson (c) | See F2. |
| Source ceiling (S23) | None added. Clean. |
| Docs vs code | README sections on context, schema binding, nullability, probe flags and checklist match the code. Fixture README gives tag, commit, upstream path and SHA-256. Clean. |
| Pre-mortem classes | 1.1 tested; 1.2 tested; 1.3, 1.4, 1.5 reasoned rejections (stateless append-only receipts; policy carries no Codex turn id); 2.1-2.5 tested; 3.1-3.3 tested; 4.1 tested from the pinned artifact; 4.2 matrix covered in the guard tests, the probe sends one sampling variant by design; 5.1, 5.2, 5.3 tested; 5.4 reasoned rejection; 6.1 Windows-only test, 6.2 invalid UTF-8 tested. Clean. |
| Tests | 263 passed. |
| Mutants | `not_run` (reviewer sample not needed; implementer killed five). |

## Handoff

- **Current status:** review complete; verdict ACCEPT with five P3 items (F1-F5).
- **What was already done:** diff read, fixture decoded and hashed, guard probed with hook-shaped dicts, the two named suites run once (263 passed), scratch removed.
- **What the next agent must do:** the PM decides on F1 and F2 (cheap, aligned with peer lessons b and c); record F5 in the live host checklist; run the host probe against the real binary.
- **What must not be repeated:** rerunning the two suites on unchanged bytes, or adding an attempt or token ceiling.
