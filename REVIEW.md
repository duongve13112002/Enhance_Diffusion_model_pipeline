PASS

# FREEREGION-1227 review · R-261 · decisions 1136, 1137

**No P0-P2 finding. I found no way to place an object over existing content without the refusal the base raises.** The synthetic X01 passes audit and replay for the right reason on the local, Claude and Gemini audit doubles, with no added model call. Zero live images were run.

**Read F1 before any live X01 run:** the fix has no effect on a profile with `correction.references.mode: auto`.

## Findings (none blocking)

**F1 · P3, limitation wider than the documents say · the exemption is lost whenever the automatic-reference stage is configured · `automatic_placement.py:854`, `correction_gate.py:1492`**
- Probe: X01 through the real audit service, then the replay with `auto_references` set in the planning bytes (`test_probe_cloud.py`, `test_probe_replay.py`).
- Observed: the audit accepts the placement, then the replay refuses it with `automatic_add_occlusion_exceeded`, the live X01 code. Expected from `R3-auto-add.md:22`: a primary source-only placement replays its SOURCE evidence.
- Cause: the gate stores stage evidence for each placement it handles, even when no reference is attached. The replay then drops the vacancy evidence.
- Impact: same refusal as the base, so fail closed. Four committed overlays turn the stage on: `vast-edit`, `demo-8gb-edit-flow`, `demo-8gb-correction-references`, `c11-haiku-laptop-edit.example`. The last one also turns merged planning off, so it is the standalone route this fix targets.
- Why it does not block: the brief lists `automatic_placement.py:839` as intentionally strict and nothing unsafe is accepted. If the PM expects X01 to pass on these profiles, treat it as a required follow-up.
- Minimal fix: skip the vacancy replay only when references changed the placement (`auto_references.placement_response_sha256s` is not empty; `plan_synthesis` is already refused), and add a test with stage evidence. Until then, add one sentence to `R3-auto-add.md`.
- Evidence: replay refusal `reproduced`; gate storing the evidence `reasoned` from the source and `test_correction_gate.py:1287`.

**F2 · P3 · safety claims that hold but no tracked test pins** (all but the last bullet `reproduced` by my probes)
- The v2 cloud receipt with `anchor_observation`: every author replay test uses the local v1 receipt, while the live X01 planner was Claude.
- Votes swapped or borrowed between two added objects.
- Two boxes for the named keep; two witnesses for one anchor; a witness from another ledger inside `_corroborated_vacancy`.
- A doubled placement call and a coherently re-hashed SOURCE reply.
- Stage evidence turning the exemption off (F1).
- `reasoned` only: the source-constraint and source-selector exclusions, and strictness of the reviewed, reference and re-plan routes when a vacancy is present.

**Notes**
- N1: when all votes agree, a box that spills over the region but stays under the occlusion cap is now refused (`placement_relation_unsatisfied`); the base accepted it. This is the intended containment rule.
- N2: merged planning (v28) emits no planner role, so the exemption never applies there. The brief required v28 to stay unchanged.
- N3: a direct edit with required reference pictures keeps the strict cap (`audit_service.py:1022`).
- N4: an object that all three readings miss stays undetected, as the author documents.
- N5: `tests/unit/test_demo_overlay_655.py` differs from the main checkout and is not in the author's list. Its file time is the worktree checkout time, and main changed its copy later. Keep main's version at integration.

## Coverage

| Question | Result | Evidence |
|---|---|---|
| 1. Fail closed as a class | Clean | 35 of 35 directed cases as expected: missing, null, other-row and other-region votes, 0 or 2 keep boxes, all four edges by one unit, a spill of only the smaller witness. Seeded comparison against an independent oracle: 0 unsafe accepts, 0 changes when any vote dissents, 416 lifted refusals all safe. Two added objects: swapped votes refuse both. Tampered or foreign receipts: `automatic_add_proposal_invalid` |
| 2. Nothing else weaker | Clean | Physical scene box equal to the region, existing bowl and other keeps still refuse. Strict routes pass no observations: `auto_reference_synthesis.py:646`, `:1404`; `reviewed_placement.py:441`, `:1149`; `audit_service.replan_placement` (`reasoned`) |
| 3. Wire and identity | Clean | Base and worktree rendered side by side: 137 of 145 entries equal (33 of these are combinations both trees refuse). The 8 that changed are all the source-backed edit planner with language fields and relations on. Pins below |
| 4. Configuration | Clean | 181 committed YAML files identical; no new setting, word list or per-case rule. New literals are protocol-bound (roles, grid, revisions, receipt shape). The IoU gate and occlusion cap reuse profile values |
| 5. Model calls and prompt growth | Clean | 3 calls for X01 on each double. Planner characters V58 to V60 12,253 to 12,585; retag 13,308 to 13,697; V59 to V61 33,951 to 34,368; retag 35,006 to 35,480: equal to the author's figures |
| 6. Tests | Adequate, gaps in F2 | The six mutants, as reported, cover the planner vote, SOURCE hash, scene targets, spill, chunk drift and original bytes. Doubles script model replies only; the real validator decides. X01 fails when any one vote dissents |
| 7. Schema size | Reported below | No live API check |

**Pins (question 3).**
- Old planner: `test_free_region_wire.py:219`.
- Old observation, placement and ledger: `test_free_region_wire.py:350`.
- Merged v28: `test_language_fields_protocol.py:241` (template digest), `test_merged_count_noun.py:139-181`.
- Generation and fix B: `test_generation_negation_repair.py:331`.

**Provider-facing planner schema, old to new (question 7)**

| Wire | Bytes | Constrained keywords | Properties |
|---|---|---|---|
| Claude v15 to v15.1 | 4,212 to 2,848 | 37 to 27 | 54 to 40 |
| Claude v16.1 to v16.2 | 2,453 to 2,494 | 15 to 15 | 46 to 47 |
| Gemini v15 to v15.1 | 4,740 to 4,680 | 52 to 65 | 31 to 55 |
| Gemini v16.1 to v16.2 | 21,237 to 21,411 | 283 to 285 | 270 to 272 |
| Local v15 to v15.1 | 4,977 to 5,064 | 80 to 81 | not recorded |
| Local v16.1 to v16.2 | 22,701 to 22,875 | 344 to 346 | not recorded |

Claude v15 shrinks because the change merges the requirement branches into one row; the local validator still enforces the branch rules. Without that step it would be 4,299 bytes. Gemini v15 moves from a static to a projected schema, so its constrained keywords rise by 13. Whether the Claude API compiles these grammars is unknown.

## not_run

- Live provider, GPU, image quality and latency: forbidden by the brief.
- Author sweeps, mutants, Ruff and mypy: accepted as reported, per the brief.
- Whether the live X01 profile has the reference stage on: its `*.local.yaml` was not opened, and the stored evidence stops before that stage.
- Full gate run with the stage and a vacancy together: F1 covers the replay half only.

## Handoff

**Current status.** Review complete, verdict PASS. No reviewed file was changed.

**What was already done.** All seven questions answered. Probes kept in `.tmp/freeregionrev/`: `probe_votes.py`, `probe_two.py`, `probe_bytes.py`, `probe_schema.py`, `test_probe_replay.py` (11 passed), `test_probe_cloud.py` (10 passed).

**What the next agent must do.**
1. Check whether the live X01 profile sets `correction.references.mode: auto`. If it does, fix F1 before the live run, or X01 will be refused again.
2. Correct the sentence in `R3-auto-add.md`, and promote `test_probe_cloud.py` and `probe_two.py` to tracked tests.
3. Make one small live call per Claude planner wire to check the grammar size before the FLUX requalification.

**What must not be repeated.** The vote, edge, tamper and byte-equality probes on these same bytes. Do not read a live X01 refusal as a geometry defect before checking F1.

## Deviations

- I ran three read-only Git commands (`status`, `log`, `diff --stat`) in the same batch that opened the brief, before reading its no-Git rule. None since.
- `tool_guard` refused several shell commands: variable paths, some pattern and loop forms, a script sent through stdin, one read of client files, and one recursive `configs` compare that could have read `*.local.yaml`. It ran none of them. I got what I still needed with the file tools or scripts that skip local files.
