# R3-PLACE-NA: the independent verifier judges placer-`not_applicable` ids

Step 0 (decision 336), read-only. Requirements: R-261 (intent), R-073, R-193 to R-195. Decisions: 130 (bug class), 148, 315, 457, 483, 502. Base: merged tree `a02a7b6f` (T-PLACE in r3-merge `82abd228`). Class: high-risk (verification semantics): pre-mortem plus 2 reviewers by the PM. No runtime code changed in this step.

## Brief header

- **Goal:** for an automatic boxes-mode ADD, a clause the placer wrote `not_applicable` (for example "thêm cái đèn vào góc, không khí ấm cúng") is judged by the independent verifier with `satisfied`, `violated` or `not_applicable`, and the job can end `completed` when that verdict is acceptable. F1 stays closed: the placer's mark never exempts a clause.
- **Done check:** see "Finish line" below.
- **Scope:** `support_assembly.py`, `verification_contracts.py`, `result_gate.py`, `visual_verifier.py`, `observation_verify.py`, `prompts/vlm/verify.md`, `placement_verification.py`, `candidate_coordinator.py` (facts only), `config.py`, five profiles, tests, docs. Not the planner, the editor, or the count route.
- **Run limit:** CPU only; no GPU, model, network or paid call.
- **Trivial:** no.

## 1. Trace (file:line, merged tree)

| Stage | Where | What happens |
|---|---|---|
| Written by the placer | `observation_audit.py:102-105`, `:117-120` | answer "not applicable to an image" maps to `NOT_APPLICABLE` + observation type `NOT_APPLICABLE`; `audit_plan.py:275-278` forces the pair. Prompt `prompts/vlm/audit-plan.md:20,64` |
| Assembled into the plan | `observation_audit.py:692-727` | status copied to the plan; each NA gets an open question; with no violated row the recommendation is `review` (`:722-727`); with a violated ADD row the NA row stays in the plan |
| Frozen upstream | `support_assembly.py:545-552` | `FrozenRequirement(applicable = status is not NOT_APPLICABLE)`; `correction_pipeline.py:297-309` refuses a pipeline whose applicability differs from the reviewed plan |
| Shown to the verifier | `visual_verifier.py:1162-1168` | the frozen requirement rows (with `applicable`) go into the prompt; the schema is `VerificationPayload` (all four statuses allowed by the enum) |
| Verifier answers, protocol `observation_first_v1` (profile `verification.protocol`, `configs/dev.yaml:7`) | `observation_verify.py:585-596`, answer sets `:90-100` | an inapplicable row is NOT ASKED: the application writes status `not_applicable` with the fixed evidence "Reviewed as not applicable to this candidate."; the answer sets have no not-applicable option at all |
| Verifier answers, protocol `full_payload_v06` | `prompts/vlm/verify.md:12-14` | the model may use NA "only when real applicability conditions fail" |
| Contract | `verification_contracts.py:294-299` | applicable and NA is refused; inapplicable and not NA is refused. `result_gate.py:517-520` repeats it |
| Result gate | `result_gate.py:335-336,359-360,464` | only mandatory AND applicable rows must be satisfied: an inapplicable row is exempt (the exemption F1 closed for the placement) |
| Placement judge | `placement_verification.py:274-296`, `CheckFacts.placer_not_applicable` (`:121`, built `:368`) | every plan id is required and must be `satisfied`; a placer-NA id the report does not confirm gives `placement_verification_unconfirmed_not_applicable` |
| Independence | `verification_contracts.py:352-372`; `placement_verification.py:254-266` | `verification_trust`: `trust_all` is always trusted, `model` trusts unless `same_model`, `provider` needs another provider. The placement judge ignores the scope: it refuses `relation == same_model`, a non-independent or replayed report, and any member whose normalised model id equals a placing model |

Consequence (verified by reading, no live run): in the real pipeline a placer-NA id is frozen inapplicable, so under `observation_first_v1` the id is never put to the verifier; the "verifier's" NA is application text. Round 2's `satisfied` path is unreachable end to end; the job always ends with the round-2 reason.

## 2. Gap table

| Clause (placer says NA) | Current behaviour | Evidence | Gap |
|---|---|---|---|
| "cozy mood" next to "add a lamp" | frozen inapplicable; report NA (application-written); judge: `unconfirmed_not_applicable`; ends `completed_unverified` | `support_assembly.py:549`, `observation_verify.py:589-596`, judge `:295` | over-refusal: R-261 intent lost for a non-visual clause |
| "no plant" (negative) | same path; refused (fail closed) | F1 tests, `test_placement_verification.py` per-kind test | none today; must stay refused after the change even if the verifier says NA |
| "and a plant" (second entity kind) | refused | same | must stay refused; verifier `violated` or NA refuses |
| "a red lamp" (attribute) | refused | same | must stay refused unless the PM puts `attribute` in the list (Q3) |
| "two lamps" (count) | refused; the count is attested only by the R-073 route | `candidate_coordinator.py` count order | never accepted as NA |
| identity / relation / event | refused | same | never accepted as NA |
| verifier NA on an id the placer called applicable | contract refuses (`:296`) | `verification_contracts.py:296-297` | keep: verifier NA is only possible on a placer-NA id |
| same-model verifier (`trust_all`, decision 483) says NA | judge refuses (`REASON_NOT_INDEPENDENT`) | `placement_verification.py:261,264` | keep |
| Non-placement jobs (human flow, F4 child, generation) | placer NA stays exempt (decision 148) | `result_gate.py:335` | unchanged |

## 3. Unknowns and failure modes

How this could fail:

- the placer's mark acting as an exemption again (F1 by another door);
- a lazy or wrong independent NA letting "no plant", "red" or "a second lamp" pass;
- the open flag forged, or a stale registry reused across jobs;
- prompt revision and frozen-registry changes moving hash-bound pins and stored evidence;
- the verifier anchoring on the placer's claim;
- a protocol (`observation_first_v1`) that cannot express NA for a row.

Questions, ranked by impact (each with a proposed answer):

1. **Which independent NA verdicts may count?** Recommend: only when the id is placer-NA, its ledger kind is in a profile list `post_edit_verification.not_applicable_kinds` (required, every committed profile, today `[global]`), the verifier is the independent listed one, and its evidence is non-blank. Example: "add a lamp, cozy mood", `mood` kind `global`, placer NA, Haiku NA with evidence "a mood is not a visible object" -> `completed`. Example: "add a lamp, no plant", `plant` kind `negative`, placer NA, Haiku NA -> refused `placement_verification_unconfirmed_not_applicable` (kind not listed); Haiku `violated` -> refused too. The placer's mark alone never changes the outcome.
2. **Under `trust_all` with the same model, does an independent NA count?** Recommend no. Example: `verification` = `local/qwen35-2b` with `trust_all` (decision 483: relation `same_model`) reports NA for the mood -> `placement_verifier_not_independent` (`placement_verification.py:261,264`); the same report from the listed `claude/claude-haiku-5-5` arm -> counts. `trust_all` only marks the evidence trusted for the result gate; it never makes a same-model verdict independent for the placement.
3. **What kind does the ledger planner give "ấm cúng"?** Unverified assumption: `global`. `attribute` is possible. Recommend: before code, read the kinds the requirement planner produced for 5 stored mood and style phrases (R3 run evidence, no new call); if they are `attribute`, ask the PM, because F1 named attribute ("red") as a clause that must not pass by NA. Example: kind `attribute` not in the list -> the mood job stays unverified (safe default).
4. **Where does the verifier get to answer NA?** Recommend a third frozen state, created only for an automatic boxes-mode placement: a placer-NA id is frozen `applicable=True` with a new flag `placer_not_applicable=True` (open); every other job freezes as today. The contract, the result gate and `observation_first_v1` then allow NA on open rows only (an extra answer "not applicable to an image" in that row's enum). Alternative: a separate second verifier call on the open ids only (one more paid call per such job, and a second report to bind). Recommend the first (one verification, one report). Example: open row, verifier `satisfied` -> counts; NA -> kind rule (Q1); `unverifiable`/missing -> refused.
5. **Blind or disclosed?** Recommend blind: the prompt rows show `applicable: true` and never the placer's claim (no anchoring); the new flag is excluded from the prompt dump. Cost: `prompts/vlm/verify.md` revision `VERIFY_V06` -> `V07` (a sentence for open rows), which moves the verify prompt hashes and the settings pins again. Ask the PM to approve the revision bump.

## 4. Plan

Invariant (fail-closed allowlist, decision 130): `verified=True` implies, for every stored-plan id, exactly one report entry and either (a) `satisfied`, or (b) `not_applicable` where all of: the id is placer-NA in the stored plan, its ledger kind is in `not_applicable_kinds`, the row was frozen open, and the evidence is non-blank; plus P3-P6 of decision 502 unchanged (listed, independent, outside the placer set, live, full gate pass, preservation all passed). Anything else, unknown status, missing, duplicate, forged flag, unlisted kind, is a closed reason and never a pass. The kind is read from the stored ledger, never from the plan, the prompt or the report.

Steps (two task-file lines each when built):

1. Config: `not_applicable_kinds` in `PostEditVerificationSettings`; subset of `RequirementKind` values, no duplicates; required in the five profiles (`[global]`); a missing, unknown or duplicate entry is refused; an empty list is valid and means no NA verdict is ever accepted.
2. `FrozenRequirement.placer_not_applicable` (default false, only with `applicable=True`); `support_assembly.py` sets it for an automatic boxes placement; `correction_pipeline.py:297-309` accepts exactly that pair; frozen registries and stored evidence carry it.
3. Contract and gate: `verification_contracts.py:296-299` and `result_gate.py:335,359,464,517-520` treat an open row as applicable, NA allowed; an open NA is exempt for the gate only (the placement judge decides acceptance).
4. Verifier: `observation_verify.py` adds the NA answer to open rows only; `prompts/vlm/verify.md` V07; the dump to the prompt omits the flag.
5. Judge: `check_facts` collects per id status, kind and evidence presence; `judge_placement_verification` applies the allowlist above; reasons: keep `placement_verification_incomplete` (missing, duplicate, violated ordinary id) and `..._unconfirmed_not_applicable` (open id not confirmed or NA of a kind not listed).
6. Docs once: `R3-auto-add.md`, `architecture.md`, `configs/README.md`, `implementation-notes.md`, this file.

Tracked tests (attempt 1, from the F1 sibling forms and the catalogue):

- negation: "no plant" NA by placer, Haiku NA -> refused (kind); Haiku `violated`/`unverifiable` -> refused;
- quantity: "two lamps" NA with NA verdict -> refused (count never listed); count route untouched;
- second kind: "and a plant" entity NA + NA verdict -> refused;
- attribute: "red lamp" NA + NA verdict -> refused with the default list;
- identity binding: report NA for an id the placer called applicable -> contract refuses; unknown, duplicate or missing id -> incomplete; verifier model equal to the placer (case, width, spacing variants) with an NA verdict -> `not_independent`; `trust_all` same model NA -> `not_independent`;
- cozy mood: verifier `satisfied` -> `completed`; NA with evidence and kind `global` -> `completed`; NA with blank evidence -> refused;
- forged flag: stored plan applicable but registry open -> pipeline refuses; registry applicable but plan NA -> placement judge refuses;
- non-placement jobs freeze exactly as before (golden pins unchanged for them);
- both protocols: `observation_first_v1` row enum has the NA answer on open rows only; `full_payload_v06` accepts it;
- coordinator end to end: mood job completes only with the listed independent verifier; every other variant ends G17 with a named reason.

Hypothesis property: for drawn ledgers (kinds, placer statuses including invented ones), report maps (statuses, omissions, duplicates, blank evidence), and lists of accepted kinds, `verified` implies the invariant above, checked against an oracle written without the judge's control flow; the profile `explore` run by reviewers.

Configuration impact: new required key `review.automatic_add.post_edit_verification.not_applicable_kinds` (schema `PostEditVerificationSettings`, five committed profiles, override test with `[global, attribute]`, refusal tests for missing, unknown kind, duplicate, non-list). Retained literals: the answer label "not applicable to an image" (protocol-bound, reuses the planner's label); the status `not_applicable` (protocol-bound). No new model, call, timeout, path, device, worker or budget; no extra paid call (one verification as today). Hashed scopes moved: config digests (five profiles), frozen registries, verify prompt revision/hash: the pins in `test_auto_reference_off_golden`, `test_call_limit_null`, `test_vlm_provider_neutral`, `test_object_fit_config` and any prompt-hash pin are recomputed once with each test's own procedure.

Size: about 150 source lines (judge 40, contracts/gate/assembly 40, verify protocol 40, config 25), about 400 test lines, 5 profile edits, 5 docs; one attempt, one fix round.

Finish line (checkable):

1. All new and edited tests pass through `test_slot.py` with `-n 2`; the property passes under `--hypothesis-profile=explore`.
2. The "cozy mood" coordinator test completes with the listed independent verifier and ends G17 for each refusal variant above, each with its named reason.
3. 3 to 5 mutants killed: kind check dropped, placer-NA treated as exempt, open flag not required, blank evidence accepted, `trust_all` same model accepted.
4. Pins recomputed with each test's own procedure, digest lines only; configuration audit rows complete; `ruff check` and `ruff format --check` clean; one mypy on the changed modules.
5. `test_automatic_gate_sweep.py` (from r3-auto-gaps) passes against the tree.

`not_run` in this step: all code, tests, mutants and the sweep (Step 0 is read-only); no live verifier call is planned (doubles only, labelled).

Research evidence (source-verified, merged tree `a02a7b6f`, no external API involved): every claim in section 1 comes from the file:line cited; `observation_verify.py:589-596` and `:90-100` were read directly. Unverified: the ledger kind of mood clauses (Q3); the real Haiku arm's behaviour on an NA answer (no live call).
