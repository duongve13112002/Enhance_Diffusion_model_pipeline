> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# vLLM guard review

Task: [R3_VLLM_GUARD_TASK.md](R3_VLLM_GUARD_TASK.md). Change = commit `530137f8` on branch `r3-vllm-guard` (tests only: `tests/unit/test_vllm_local_schema_guard.py`; implementer Sonnet 5.5). Gemini `vllm-guard-rev-1`: clean (result `.tmp/agy-work/_results/vllm-guard-rev-1.json` in the canonical root). This file: second, independent review (plan item, due Tue 24-11) plus a feasibility note for the uncovered producers.

## Review (Opus)

Plan (Step 0, read-only): (1) read `git show 530137f8`, the transport (`qwen_client.py:365-650`), profile loading (`qwen_client.py:1573`, `vlm_selection.py:402`) and every producer; (2) class-sweep every `response_schema=`/`expected_schema=` caller under `src/`; (3) run the module once with an audit-hook probe, run one reviewer mutant on the transport seam, then write coverage, feasibility and verdict.

Reviewer: Opus 5.5 (claude-opus-5-5), single pass (decision 112). Git: read only. No src edits.

### Findings

No P0-P2. Every item below is P3 and does not block.

| # | Sev | File:line | Scenario | Observed vs expected | Impact | Minimal fix | Evidence |
|---|---|---|---|---|---|---|---|
| F1 | P3 | `tests/unit/test_vllm_local_schema_guard.py:105-141` | Step 0 answer 5 (approved) asks for a recorded count of recursive `$ref` cycles. Brief check 3 asks whether cycle counting is correct. | The walker counts no cycles: it never follows `$ref` and only checks that a ref resolves in root `$defs`. `refs` and `nullable_any_of` are computed, but the test drops them (`:444-445` asserts only `nodes > 0`). They are never recorded or asserted. Expected: a recorded cycle count and recorded nullable and ref counts. | Only information is lost. Under answer 5, a cycle does not fail the test either way, and a digest change still catches a new cycle. | Add a ref-graph DFS over `$defs` (`cycles` count). Then assert or pin `(refs, nullable_any_of, cycles)` per producer next to the digest. | reasoned (code read) |
| F2 | P3 | `tasks/R3_VLLM_GUARD_TASK.md:45,49` | Task file claims. | It says "37 producers". The registry has 36 (36 x 4 = 144, plus 5 tests = 149, matching the run). It says `count_removal.selection_schema` "needs SAM candidates", but `tests/unit/test_count_removal.py:180` `task_for(count_plan(t1_ledger(), T1_PROMPT))` builds them synthetically on CPU (see feasibility). | Task file is inaccurate. The not_run reason is too weak. | Correct the count. Cover the producer or restate the reason. | reproduced (run count) / reasoned |
| F3 | P3 | class sweep | Derived local schemas built at call time are not in the registry: (a) `reader_judges.py:338-344` `reader_as_verifier` replaces `request_sha256` with a one-value enum in a copy of the reference-verification schema before a local `qwen_negation_judge` may send it; (b) `merged_vlm_edit.py:538-548` sends the planner wire schema with `source_image=None` (other image indices than the fixture's `[0, 1]`). | Each follows its base producer, but the exact wire variant is not pinned. | Low. A change in the base builder is caught; a change in the derivation is not. | Add registry rows through `reader_as_verifier` (a capturing judge) and through `render_requirement_planner_prompt_for_envelopes(..., source_image=None)`. | reasoned |
| F4 | P3 | `tests/unit/test_vllm_local_schema_guard.py:381,447` | A producer removed from `PRODUCERS`. | Its pin stays as a dead entry. Nothing asserts `PINNED_DIGESTS.keys() == PRODUCERS.keys()`. | Pin table drifts over time. | Add one test asserting the two key sets are equal. | reasoned |

Sibling forms probed for the walker class (keyword confusion): property names `anyOf`, `$ref`, `properties` (visited only as map values), and enum, const, default or examples strings. None is visited as a keyword; the opacity test at `:464` kills a mutant that adds `enum` to the node keywords, because the string would hit the `isinstance(dict)` assert. A ref outside `#/$defs/`, a draft-07 `definitions` ref, a nested `$defs` ref, a `~1`-escaped ref name and a tuple-form `items` all fail closed (assert). Keywords not walked: `dependentSchemas`, `propertyNames`, `unevaluated*` and `dependencies`. No producer uses them, so this is not a finding.

### Coverage

| Check | Result | Evidence |
|---|---|---|
| 1 Real transport path, SDK-only double | Clean. `_sent_response_format` builds the real `_OfficialOpenAITransport` (real `OpenAI` object, closed before the swap), then calls the real `create_completion` → `_configured_response_format` → `_stage_request_fields`. Only `_client` is the labelled `_FakeSdkClient`. Production callers reach the same method unchanged: `QwenClient._request` `:1041`, inline `:1006` (with `deep_thaw`, an identity function on plain dicts), dispatch `:715`. The gateway (`vlm_gateway.py:670`) validates and never rewrites. | code read; reviewer mutant M1 below |
| 2 Registry calls each producer's own builder | Clean. All 36 rows import and call the src builder, model `model_json_schema()` or src constant at test time. No schema literal is copied into the test. Fixtures come from existing tests (`test_merged_vlm_contract.request`, `test_observation_audit.ledger/policy`, `test_count_removal.t1_ledger`, `test_fix282_count_reading.plan_for`, `test_concept_cards.settings`). | code read |
| 3 Walker visits nodes only; `$ref`; cycles | Node-only and `$ref` resolution are clean (sibling sweep above). There is no cycle counting (F1, P3). | code read |
| 4 Canonical digest, message | Clean. `sort_keys=True`, compact separators, `ensure_ascii=False`, UTF-8. The message says "review the wire change, then re-pin". A missing pin gets the same message via `.get`. | code read, `:100-102,447-450` |
| 5 Four profiles load offline like production | Clean. `qwen_client_config_from_settings(stage="verification")` uses the production loader. The owned dummy lambda is the only credential. All four profiles have `vlm.connections: {}`, so every stage uses the `vision` connection and its `structured_output` (`vlm_selection.py:443-457`), and the comment's claim holds. Audit probe: no `.secrets` open or list. | probe run (149 passed, events: only `\\.\nul`) |
| 6 Mutant credibility; fails on a real change per family | Clean. Every row pins a digest over the live builder output, so any byte change in any family fails. The implementer's mutant (`fold_order_check` `required`) is credible. Reviewer mutant M1 (transport drops root `additionalProperties`, runtime patch via a scratch plugin, no file edited): 144 failed / 144, so it was killed. | reproduced |
| 7 No network/GPU/global cache/outside root; S23/S27 | Clean. Audit probe: 0 socket connect, getaddrinfo or bind calls, and no write outside the root apart from the null device. No GPU. `git show --stat`: tests and the task file only, no `src/` change. The digests are classified `test-only` in the module header. Profile file names and the planner revision string are test-only selectors and assertions. | probe run, `git show --stat` |
| 8 Feasibility of uncovered producers | See the table below. | code read |

### Feasibility (check 8, read only)

| Producer | Small CPU fixture? | Real entry point |
|---|---|---|
| `count_removal.selection_schema` | Yes. Synthetic SAM candidates already exist: `tests/unit/test_count_removal.py:180` `task_for(count_plan(t1_ledger(), T1_PROMPT))` (`sam_candidates(column_masks(3))`). | `count_removal.render_selection_prompt(task, SOURCE)` returns the `(prompt, schema)` that `audit_service.py:909-926` sends |
| Merged equivalence reply schema | Yes. `tests/unit/test_merged_vlm_equivalence.py:51` `request_for(...)`. | `merged_vlm_equivalence.render_equivalence_request(request).response_schema` (sent at `merged_vlm_edit.py:588`) |
| `placement_call_schema` batch form | Yes. `tests/unit/test_fix282_multi_kind.py:172-176`: `plan_for()` plus `PlacementSession(...).next_call()` gives a two-kind call. | `observation_audit.render_placement_call(...)` → `placement_call_schema` multi-group branch `:2084-2092` (sent at `audit_service.py:1033-1063`) |
| Async transport variant | Yes. Same pattern with an `async def create` fake. Close the real `AsyncOpenAI` with `await` inside `asyncio.run`. | `_OfficialAsyncOpenAITransport.create_completion` `qwen_client.py:621-646` |

`not_run`: Ruff and mypy (the author ran them on the same bytes, decision 111). `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and the other listed sets: there is no src change, so a rerun finds nothing new (decision 111). Hypothesis explore: the walker has no generator in the change; F1 and F3 are reasoned. Scratch `.tmp/vllm-guard-review/` (probe, mutant plugin, basetemp) is removed.

### Verdict

ACCEPT. No P0-P2 defects. F1-F4 are P3: nonblocking, follow-up or backlog.

## Follow-up review (Gemini `vllm-fu-rev-1`, 2026-11-22)

Scope: commit `93a22951` (4 producers + 2 derived variants pinned on all 4 profiles, async transport parity, ref-graph cycle and structure pins, key-set equality; F1-F4). VERDICT: ACCEPT, no P0-P3 findings. Full text: `.tmp/agy-work/vllm-fu/review.md` in the canonical root.
