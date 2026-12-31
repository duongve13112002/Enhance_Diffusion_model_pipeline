> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# T-PLANNER-FLAG: say clearly where `requested_edit` goes (decision 554)

Kind: code (planner prompt wording + test). R-IDs: R-261 (intent first; unverifiable results never pass), R-236 (labelled, budgeted Claude path), R-262 (text carrier sentence V18). Decisions: 514, 515, 524 (negative items, flag), 545, 551 (schema codes, capture), 553, 554 (this task).

## User words

- "Ok B nha" on board question `q-20261031-demo2-edit8`, whose option B read: fix one planner instruction sentence (the `requested_edit` flag goes only on a negative item; e.g. "change X into Y" = a negative item X with the flag plus an item Y), add a test that replays the saved reply, and raise the Haiku call wait from 30 to 60 s ONLY in the local demo profile (committed profiles keep 30); FLUX requal if needed; rerun demo 2 with at most 2 calls.

## Evidence (live, demo 2 edit8, 2026-10-31 15:33)

- Prompt (registered case `edit-vn-02`, verbatim in `configs/evaluation/r3-vast-edit-plan.json`): "Thay bát mì trên bàn bằng một bát phở bò."
- Haiku 5.5 (merged path) put `"requested_edit": true` on the non-negative item `{"excerpt": "Đổi", "kind": "event", "change_kind": "object_replace"}` (requirements.3). Offline replay (`scripts/replay_planner_schema_failure.py --max-response-bytes 262144 runs/planner-schema-failures/47363b53….json`): `type=planner_item_flag location=requirements.3 code=requested_edit_not_negative`. You may read that saved record (model output about a committed prompt; no credentials).
- The repair call then hit `merged_vlm.escalation_timeout_seconds` 30 s (the PM changes the local demo profile; not your scope).
- Likely cause: `prompts/vlm/requirement-planner.md` line ~17 (and the system text it documents) says the planner sets the flag "when the user's own words order an existing thing taken away or swapped (remove, ... replace)"; a model can read that as "flag the swap order item".

## Scope

1. **One instruction sentence.** In the planner system text (`_PLANNER_SYSTEM_TEXT` or wherever the live text lives; same text for the local, Claude and merged paths), make explicit that `requested_edit` belongs only on a negative item (the thing taken away or swapped out), never on the event, relation or new-object item, and that a swap such as "change X into Y" is a flagged negative item for X plus a normal item for Y. Wording only: no schema, validator, binding or wire change; keep the byte budget (headroom test `test_configured_planner_token_budget_upper_bound`, the merged-contract byte-exact sentences). Bump the prompt revision the way V17/V18 did and document it in `prompts/vlm/requirement-planner.md` (live effect `not_run`).
2. **Replay test.** A tracked test that runs a fixture shaped like the saved edit8 reply through the same parse + `RequirementPlannerPayload` validation + classifier and asserts `requested_edit_not_negative` at `requirements.3`, plus the corrected shape (flag on a negative X item) validating. Decide in Step 0 whether the fixture copies the saved reply verbatim (prompt is already committed) or is a minimal synthetic equivalent.
3. Re-pin every digest or prompt hash the text change moves.

## Out of scope

- No validator relaxation, no automatic flag dropping or moving, no deadline/retry change in committed profiles, no local profile edit, no live call, GPU or network.

## Notes for the PM

- Say in Step 0 which files the sentence lives in, the byte headroom before/after, which pins move, and whether a changed file is FLUX-scoped (`test_evidence_hash_scopes`): then a requal is needed before the rerun.

## Step 0

Header: Goal = scope 1-3. Done check = test sets via test_slot (`-n 2`) pass once; Ruff/mypy clean on changed Python; 3-8 mutants killed; audit rows filled. Trivial: no. Run limit: no GPU/network/paid call/Git write.
Research: code read at `requirement_planner.py:1763-1809` (`_PLANNER_SYSTEM_TEXT`), `prompts/vlm/requirement-planner.md`, `test_planner_wf_fix.py:946-1061`, `test_planner_binding.py:349`, `planner_failure_replay.py`; saved record read (shape only). External APIs: none.

### Where the text lives
Only `_PLANNER_SYSTEM_TEXT` (`requirement_planner.py:1778-1788`). Local, Claude and merged paths all splice from it (merged keeps `Use contract_version 3. ` and `Return exactly one JSON object matching OUTPUT_SCHEMA.` byte-exact; both untouched). The planner wire schema, validator, binding and `merged_vlm_contract.py` do not change.

### Unknowns and failure modes
1. Headroom is 4 bytes (system text 3726 B, 15 profiles; measured now: min slack 3 under the strict `<`). The new clause is +109 B, so it only fits by condensing other wording (no rule dropped, no profile value changed, Q1 ruling of V18-V20).
2. FLUX scope: `requirement_planner.py` is in `flux2_private_http.IMPLEMENTATION_FILES` (line 427; also `gemini_reference_smoke.py:446`, `images_edit_served_evidence.py:449`). Any edit there stales the FLUX HTTP implementation digest, so a FLUX requal is needed before the demo rerun. Out of my scope to run; I only report it.
3. A condensed sentence may drop wording that a test or the 2B/Haiku quality relied on (live effect `not_run`).
4. Revision bump V20 -> V21 moves the literal in 6 tests and the request digest that hashes `{revision}\n{system}\n{user}` (`requirement_planner.py:2038`); fixtures that pin a digest are found by running the test sets.

### Proposed wording (old -> new, byte delta; all text is evaluated string, not source line breaks)
- Flag clause (+109): `... (remove, delete, erase, take out, replace X, any language) set requested_edit true with change_kind object_remove, object_replace or text; never for plain absence ...` -> `... (remove, delete, erase, replace X, any language) set requested_edit true with change_kind object_remove, object_replace or text, on its negative item only, never on an event, relation or new item ('change X into Y' = flagged negative X, normal Y); never for plain absence ...`
- Condensations paid for it (-109, rules kept): `Targets must exist, occur only once and name entities; bindings must not form a cycle.` -> `Targets must be existing, distinct entity items; no cycles.` (-27); `(this reply's requirements array and segment)` -> `(this reply's array and segment)` (-13); `none (nothing can be carried out, e.g. 'it' or 'there' with no referent)` -> `none (nothing can be carried out, e.g. an unreferenced 'it')` (-12); `both with change_kind text; plain absence never gets that tag.` -> `both with change_kind text.` (-35; the flag sentence and the earlier `A negative item normally means absence` already say plain absence takes no tag); `Every item names change_kind (an allowed value), the change` -> `Every item names change_kind, the change` (-19; the enum is in OUTPUT_SCHEMA); `(exact text copied from that segment;` -> `(copied exactly from that segment;` (-3); `take out, ` (-10, counted in the flag clause).
- Net 0: system text 3726 B before and after, headroom 4 before and after (measured by `scratch .tmp/planner-flag/delta.py`; re-measured on the real text after the edit).

### Questions (ranked)
1. Condensing: accept the list above (it removes the V18 clause `plain absence never gets that tag` and `(an allowed value)`)? Proposed: yes. Otherwise name what to keep, and I recompute.
2. Replay fixture: copy the saved edit8 reply verbatim (1530 B, `merged-vlm-v1` envelope, model output about the committed registered prompt, no credentials) into `tests/fixtures/planner_flag/edit8_reply.json` as a saved-record shape? Proposed: yes, verbatim `response_text` with its sha256, loaded through `load_saved_reply` + `replay_saved_reply` (the live parse + payload validation + classifier), expecting `requested_edit_not_negative` at `requirements.3`; plus a corrected-shape test that moves the flag to the negative item (built from the same reply in code) and validates with no code.
3. Revision name: `REQUIREMENT_LEDGER_V21` (wire stays v7, live effect `not_run`). Proposed: yes.

### Plan and finish line
1. Edit `_PLANNER_SYSTEM_TEXT`, `PLANNER_PROMPT_REVISION` -> V21; `prompts/vlm/requirement-planner.md` (title, V21 paragraph, flag paragraph line 17 says on the negative item only), `contracts/REQUIREMENT_PLANNER.md`, `contracts/README.md`, `prompts/README.md`, `prompts/vlm/merged-vlm.md` revision mentions; update pins `V19_SYSTEM_BYTES`/`V19_HEADROOM_BYTES` (values unchanged) and the V20 literal in the 6 tests; add new-text fragments to `test_the_prompt_states_the_enforced_rules_in_short_sentences` and drop `plain absence never gets that tag`.
2. Add the replay test file `tests/unit/test_planner_flag_replay.py` + fixture.
3. Run the brief's test sets once via test_slot; Ruff + mypy once; 3-8 mutants (flag clause removed, fixture flag moved, classifier expectation, revision literal, byte pin).
Finish line: all of the above pass; system text byte count and headroom printed; pins moved listed; Configuration impact = None (prompt wording, no profile key, no config schema; no committed profile value changes; audit rows = none new).
Configuration impact: None. Reason: wording of a fixed prompt string; no model, provider, device, timeout or budget value is read or changed; the byte headroom is measured, not configured.

## Steps
1. Text: `_PLANNER_SYSTEM_TEXT` edited per Step 0 (flag clause + 5 condensations); revision V21. Measured: system text 3726 B, headroom 4 B (min slack 3 under strict `<`) on all 15 profiles, same as V20.
2. Tests/docs: 5 revision literals moved V20->V21; `test_planner_wf_fix` fragments updated (dropped `plain absence never gets that tag`, whose rule stays in `never for plain absence`); new `tests/unit/test_planner_flag_replay.py` + verbatim fixture `tests/fixtures/planner_flag/edit8_reply.json` (sha256 verified by `load_saved_reply`); docs: requirement-planner.md, REQUIREMENT_PLANNER.md, contracts/README.md, prompts/README.md, merged-vlm.md.
3. Checks: new + wf_fix tests 127 passed; Ruff format/check clean, mypy clean (2 files); mutants 7/7 killed (m1 flag clause dropped, m2 revision V20, m3 example dropped, m4 validator allows any-kind flag, m5 plain-absence rule dropped, m6 +1 byte, m7 targets rule dropped). Importer test set: see Test results below.
Pins that moved: revision literal in 5 tests + `PLANNER_PROMPT_REVISION`; `V19_SYSTEM_BYTES`/`V19_HEADROOM_BYTES` unchanged in value. No profile digest, config, schema or wire pin moved (to be confirmed by the set below).
FLUX scope: `requirement_planner.py` is in `flux2_private_http.IMPLEMENTATION_FILES`, `gemini_reference_smoke.py` and `images_edit_served_evidence.py` lists: requal needed (PM).

## Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Planner system-text wording (flag placement) | none (fixed prompt string) | n/a | n/a | n/a; wording pinned by `test_the_prompt_states_the_enforced_rules_in_short_sentences`, `test_planner_flag_replay.py` | protocol-bound (prompt contract) |
| Byte headroom (slot - input bound - output) | existing keys `vision.context_size`, `server_parallel_slots`, `requirement_planner.*`, unchanged | existing | all 15 committed profiles | existing exact-headroom test `test_the_v19_prompt_fits_the_slot_of_every_committed_profile` | measured, not configured |
| Test bound `MAX_RESPONSE_BYTES` 262144 | none | n/a | n/a | n/a | test-only |
