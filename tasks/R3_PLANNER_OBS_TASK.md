# T-PLANNER-OBS: planner attempt evidence and failure attribution (2026-10-29)

Source: smoke 517 Diagnosis 2 in tasks/R3_SMOKE_517_TASK.md (root, untracked copy). Decisions 525, 526, 527; R-259, R-261, R-263; S25. Kind: code, fix 1 only (the prompt worked example is out of scope until the evidence shows the cause). Worktree `.tmp/worktrees/r3-planner-obs`, branch `r3-planner-obs-20261029`, root `68ee5de6` (planner V17 / wire-v7). No GPU, no paid call, no Git write, `.secrets/` untouched, `ANTHROPIC_BASE_URL` unset. Labels: `verified` = code read here; `reasoned` = from code; `not_run`.

## Step 0 (decision 336) - STOP for PM approval; no code edited

### Findings (verified, code read)
- `PlannerAttemptEvidence` (`requirement_ledger.py:158`) keeps outcome, `response_sha256`, two counters and closed codes; its docstring says raw prompts and replies are never stored there. `_attempt` (`requirement_planner.py:1239-1261`) computes `issues` from `resolve_planner_payload` and keeps only two counts, so codes, items and spans are dropped. `bind_merged_plan` (`:1907-1927`) does the same for the merged path.
- `PlannerIssue` (`requirement_ledger.py:690`) has `code, segment, detail`, and no item index. `detail` is prompt text for `segment_not_atomic`, `segment_uncovered`, `words_uncovered`, `excerpt_not_found` and `segment_invalid` (reply text), a fixed sentence for the others. The "item index" the brief asks for does not exist yet; the item loops know `index` (`:863`, `:928`), so it is a small addition.
- `untrusted_reason_code` (`planner_attribution.py:208-216`): rule 1 fires only when the last attempt is a non-local attempt with no ledger. A Claude attempt that returns `incomplete_coverage` is ledger-bearing, so rule 2 reads the standing ledger's diagnostics (the local 2B's). `requirement_planner.py:927-934` returns that local ledger with Claude's attempts attached. That is the defect that showed `planner_segment_not_atomic` for Haiku.
- `planner_evidence` (`generation_planning.py:123`) is the single writer of `job.json` `planner_evidence` and `planner_attribution` (`generation_pipeline.py:3271-3273`). `vlm_arm.row_arm_label` reads only `planner_provider` and `attempt_sequence` from the attribution, so new keys are safe.
- Raw reply: the only stored raw replies are `merged_reply` artifacts on the merged path (`generation_pipeline.py:3274-3287`, "purged with the prompts"). I found no decision or requirement forbidding a raw planner reply (grep of REQUIREMENTS, USER_STANDING_RULES, notes: none; `DECISIONS_INDEX` not exhaustively read, `not_run`). The only prohibition is the code docstring above, which covers the digest-bound attempt record, not artifacts. A reply echoes prompt text (a private-content class like the prompt artifact), and the planner path has no artifact plumbing from `RequirementPlanningResult` to the pipeline.
- Digests: the ledger digest excludes `planner_attempts` (`requirement_ledger.py:542`). Other holders of attempts: `reviewed_ledger.py:330` and `correction_gate.py:228` compare by equality; `reviewed_plan_lineage.py:129` and `correction_review_operator.py` store them as models (`extra=forbid`, so the new field must be optional or old records stop loading). `reasoned`; the pin suites decide.

### Unknowns and failure modes
1. A new field on `PlannerAttemptEvidence` changes every serialized attempt that carries it (lineage records, review operator, merged evidence, `job.json`); an unconditional field would move every pin. Mitigation: optional, `exclude_if` empty, so an attempt without detail serializes byte-identically.
2. Size: items and issues are bounded by the payload cap `MAX_LEDGER_REQUIREMENTS` (512) and `max_response_bytes` (profile); 4 attempts at worst-case 512 items is tens of KB in `job.json`. Truncation would be silent evidence loss, so none is applied; a total count accompanies every list.
3. Privacy: spans and enums only, no excerpt or word text, so the record stays payload-free (the prompt is bound by hash and kept as a purged artifact; spans index into it).
4. Attribution is read by `summarize_attributions`, `vlm_arm`, `run_generation_e2e.py`, and tests `test_planner_attribution_precedence`, `test_haiku_escalation`, `test_claude_arm_*`, `test_generation_degraded`, `test_r3_e2e_generation_driver`: a precedence change must keep every existing expectation for non-escalation cases.
5. The merged path also mints attempts; it must use the same builder or it would be the silent-empty hole.

### Questions (ranked)
1. **Raw reply storage?** Recommend NO now. Parsed items (kind, span, `change_kind`, `requested_edit`, plus `depends_on`, see Q2) replay `resolve_planner_payload` exactly, so the blocking code is reproducible without the reply; the only loss is the text of an excerpt that did not locate (its issue is recorded with item index and segment). Example: Haiku's item 3 `change_kind_conflict` is reproduced from the stored items. If the paid run shows a gap, add a `planner_reply` artifact (same policy as `merged_reply`, bounded by `max_response_bytes`) as a follow-up that needs a profile switch.
2. **Add `depends_on` to the item record?** Recommend YES (the brief omits it). Probes G/H of Diagnosis 2 (`binding_inference_conflict`, `binding_fan_out`) cannot be diagnosed without the reply-local binding indices. Example: relation `[0]` only versus `[0, 5]`.
3. **Profile key for the recorded-issue/item limit?** Recommend NO new key: the bound is the existing payload cap (protocol-bound) and nothing is truncated, so committed profiles do not move. If you want a profile limit, it is a new required key in every committed profile, and a missing key is refused.
4. **Reported cause when an escalation fails?** Recommend: `untrusted_reason` = the escalation's first blocking code (`planner_<code>`, same table keys, so cause stays `model`), new keys `deciding_attempt` (index), `deciding_scope`, and `standing_ledger` {`provider`, `reason`, `cause`} carrying the old local reason. Example: Haiku `change_kind_conflict` reported as the job's cause, the 2B's `planner_segment_not_atomic` under `standing_ledger`. An old record without detail falls back to `escalation_incomplete_coverage`.
5. **Where does the invariant bite?** Recommend `planner_evidence` (the single job-record writer) raising a closed `planner_evidence_incomplete` stage failure, plus a model validator on the detail. Alternative (rejected): validator on `PlannerAttemptEvidence` for all ledger-bearing outcomes, which would refuse every stored ledger and fixture.

### Record shape (proposal; `PlannerAttemptDetail`, optional field `detail` on `PlannerAttemptEvidence`, `extra=forbid`, frozen)
- Attempt level (already on the attempt, projected into the job record): provider_id, model_id, `attempt` kind, `escalation_trigger`, plus a derived `attempt_index` and `attempt_label` in {first, repair, escalation, escalation_repair}, computed from kind and trigger in `planner_evidence` (no new stored state).
- `detail.items[]`: `index`, `segment`, `kind`, `start`/`end` offsets into the original prompt (`null` if unlocated), `change_kind`, `requested_edit`, `depends_on` (list or `null`).
- `detail.issues[]`: `code` (`PlannerIssueCode`), `blocking`, `item` (reply item index or `null` for a segment-level issue), `segment`, `start`/`end` (when the issue has a span).
- `detail.uncovered[]`: spans of uncovered word runs per segment (`uncovered_alnum_spans`, which exists in `prompt_segments.py`), plus `segment` and unit count.
- Totals: `item_count`, `issue_count`, `blocking_issue_count`. Validator: `blocking_issue_count > 0` iff outcome `incomplete_coverage`; `item_count == len(items)`; spans inside the prompt length (checked at write against the prompt in `_attempt`); no text field exists.
- `PlannerIssue` gains `item: int | None = None` (last field, defaulted; positional callers and prompt rendering unchanged, so prompt digests stay).

### Fail-closed invariant
Every attempt that parsed a payload (`succeeded`, `incomplete_coverage`, `domain_failure`) carries `detail`, built by one function used by `_attempt` and `bind_merged_plan`. The builder raises on any inconsistency (span outside the prompt, count mismatch, blocking issues without `incomplete_coverage`). `planner_evidence` raises `planner_evidence_incomplete` for such an attempt without detail; it never emits an empty list as "no issues". Attempts that parsed nothing (provider, schema, deadline) keep their existing closed codes and have no items by construction.

### Configuration impact
- New operational values: none. Bounds are protocol-bound (payload cap 512, `max_response_bytes` profile key, `PLANNER_ATTEMPT_PROTOCOL_LIMIT` 4). Committed profiles do not move; no profile key added (Q3). If Q3 is answered "profile", one required key `requirement_planner.evidence_*` in every committed profile, its override test and refusal test.
- Literals classified in the changed path: `MAX_EVIDENCE_ATTEMPTS` 8 / `MAX_EVIDENCE_DIAGNOSTICS` 8 (`protocol-bound`, existing); attempt label names (`protocol-bound` wire names); new `PlannerAttemptDetail` bounds (`protocol-bound`, derived from the payload cap).
- Existing settings that must still take effect: `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction`, `max_attempts`, `max_response_bytes` (a non-default override test that the recorded issues follow the configured thresholds).

### Digest impact (reasoned, pins to prove)
- Ledger digest: unmoved (excludes attempts). Planner prompt, merged contract, request digest, profile dump: unmoved (no prompt text, no config change; `PlannerIssue.item` is not rendered).
- Attempt serialization: unmoved when `detail` is absent (`exclude_if`); moved only for newly minted attempts, i.e. lineage and `job.json` of new runs. `job.json` `planner_evidence` / `planner_attribution` gain keys (additive; job-record schema pin test decides). Committed profiles: unmoved.

### Class test sets (named in the brief)
`rg -l "configs/" tests` sweep, `test_config_key_effect`, `test_evidence_hash_scopes` (`requirement_planner`/`planner_*` module lists at `:184-201`; a new module, if any, must be listed), `test_json_depth`, digest-pin suites (planner prompt, merged contract, request digest, profile dump, job-record schema), all tests importing `requirement_ledger`, `requirement_planner`, `planner_attribution`, `generation_planning`, `merged_vlm_service`, plus the 15 tests naming `PlannerAttemptEvidence` and the attribution tests above. Hypothesis property: every `PlannerIssue` from a random payload maps to a detail issue with the same code, and spans lie inside the prompt.

### Mutants planned (about 8, changed lines only, focused tests, at most 2 workers)
Drop blocking flag; off-by-one span end; omit `depends_on`; builder returns empty `issues` on blocking outcome; `planner_evidence` skips the missing-detail check; attribution still prefers the standing ledger; `standing_ledger` omitted; merged path skips the builder.

### High-risk (evidence binding)?
**Yes, moderate.** It changes durable evidence shape (attempt records shared with lineage and review) and the cause that S25 and the arm labels read, and it adds a fail-closed write rule. No authorization, no secrets, no GPU or process lifecycle. So: pre-mortem by a fresh other-family agent (decision 130) and two reviewers (CLAUDE.md section 13). Bug classes to catalogue: span offsets under Unicode (Vietnamese combining marks, NFC vs NFD versus byte vs code-point offsets), duplicate-span merging (`bound.setdefault`), negative items whose kind is dropped, repair-vs-first attempt indexing, escalation-repair labelling, stored-ledger round trip.

### Finish line (checkable)
1. Every parsed attempt in a unit-built `job.json` record has detail with codes, item indices, segments, spans, uncovered spans, items; a test fails if one is empty while the outcome is blocking.
2. A scripted Haiku-escalation failure after a failing 2B reports the escalation's code as `untrusted_reason`, `standing_ledger` holds the local one, `deciding_attempt` is the escalation (and the repair when that decided).
3. Existing attribution precedence tests unchanged and green; pin suites show the digests above unmoved; committed profiles byte-identical (git diff empty on `configs/`).
4. Ruff format/check and mypy once; focused tests, then the named sets; mutants 8/8 killed or explained; docs once at acceptance (planner note, R3 smoke note index, `scripts/r3_e2e/README.md` record keys).
5. Not in scope and recorded `not_run`: the V18 prompt/worked example, any Haiku live behaviour.

### Paid diagnostic after the fix (needs your go; inside decision 525's remaining 6 smoke calls)
- **Planner alone, no GPU:** `scripts/r3_a0/planner_only.py` (A0 harness, Claude-primary planner chain, CPU) on the single registered Vietnamese prompt of `gen-vn-02`: 1 call, at most 2 with a repair. It shows Haiku's real blocking codes, item indices and spans. It does not exercise the 2B-then-escalation attribution path (that needs the 2B on the GPU); that path is covered by the scripted test above. I have not read the script's output options yet (`not_run`): I will check that it prints `planner_evidence` before asking for the go.
- A full smoke job (GPU) is not needed for the diagnosis; it is needed only to confirm the end-to-end record, a later decision.
