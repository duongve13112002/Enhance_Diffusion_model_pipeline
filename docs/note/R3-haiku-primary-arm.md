# Haiku 5.5 as the primary VLM of the merged step (decision 412)

Task: [R3_HAIKU_ARM_TASK.md](../../tasks/archive/closed-20261231/R3_HAIKU_ARM_TASK.md); window widened by [R3_HAIKU_60_TASK.md](../../tasks/archive/closed-20261231/R3_HAIKU_60_TASK.md). Requirements R-258, R-261; decisions 236, 309, 315, 316, 321(2), 365, 382, 407, 412, 423.

## What it is

User words (decision 412): "với VLM thì bạn có thể thay thế thành haiku 5.5 nha nhưng max call là 40 lần ko tính retry". In the 8 GB requalification window the merged VLM call goes to Claude Haiku 5.5 first and only. It is a labelled arm, not a default: every committed profile keeps `claude.escalation.roles.merged_vlm_primary` off, and [the overlay](../../configs/overlays/claude-haiku-primary-arm.example.yaml) is the only place that turns it on.

| Question | Answer |
|---|---|
| What moves | The merged call, its strict repair and eligible rewrite checks use the arm. Verification, count, placement and editing retain their configured providers. |
| Local VLM | `merged_vlm.local_attempts` and `local_timeout_seconds` must be `null` under the arm. The merged route and its rewrite check make zero local calls. |
| On failure | The job ends with its closed `claude_*` code (`claude_arm_window_exhausted`, `claude_job_not_registered`, `claude_setup_refused`, budget, deadline, provider); it is a failed arm job, never a pass and never a local retry. |
| Evidence | Role `merged_vlm_primary`, label `primary_vlm_route`, `claude-api` / `claude-haiku-5-5`; the first arm call is the `normal` attempt (a fallback attempt exists only after a local one). A run is one arm (`vlm-arm.json`, summary `vlm_arm`); every row is labelled by the route that planned it (planner attribution), and a contradicting row fails the run. The blind page takes the label and the role table from the run directory by code (`hidden_arm_identity.run_directory`), and the unblinder re-reads them and refuses a key that omits or contradicts them; it reports each arm on its own and never pools. The Haiku section carries the banner "Haiku 5.5 primary VLM arm (decision 412), not Qwen 2B evidence" and asserts no R-261 qualification. |

A third arm role, `concept_select_primary` (route A, [note](R3-route-a.md)), books into the same decision-439 window and ledger; `ARM_ROLE_WINDOWS` in `claude_settings.py` is the closed pairing of role and window (the two VLM roles: 412, 429, 439; the route-A role: 439 only).

The overlay uses `candidate_check: structured_then_vlm` and lists `[local, claude]` under `verification.attesting_providers` (676, confirmed by 679). This listing applies profile-wide to separately configured verifiers. Each role still needs its own selection, grant and applicable trust or qualification checks. Rewrite-check calls use `merged_vlm_primary` within the arm's existing limits. [Candidate checks and capacity](R3-merged-vlm-escalation.md#merged-candidate-rewrite-checks-r-261-decisions-672-673-676-679)

## Run 439 standalone migration (decisions 869 and 870, R-261)

The run-439 profile explicitly lists the legacy roles plus `planner` and `reader` in `claude.escalation.primary_vlm_arm.granted_roles`. This opts into the committed standalone binding for the original arm ID, job manifest, Claude model and ledger path. The profile selects standalone v16 with count verdict route `reader`, merged mode off and the local Qwen concept selector. A reservation requires a registered generation job and request-level cloud permission. The planner, repair, reader and both Claude verifiers share the 12-call job cap and the authorized 500-call window and day caps. The SQLite transaction reuses the existing 439 row and witness and includes its previous calls in the count. Standalone evidence identifies the Haiku planner and reader in the arm role table. Legacy profiles keep their original grant lists.

## The 60 calls

Decision 412 granted 40 calls; decision 423 widened the window to 60 for this run ("Tui cho 60 lần luôn nha cho lần chạy này", before any window was opened, so no stored ceiling conflicts). The authorizing decision stays `412` everywhere (the create-only manifest pins it). PM reading, pending user review (it can be widened by the user alone): **the 60 count calls, and a strict repair is a call**; only SDK transport retries are outside the 60. The profile bounds those (`claude.sdk_max_retries`), and each retry weighs the day and job caps (decision 321(2)).

- The window lives in the ledger, keyed on the authorizing decision (`claude_arm_windows.authorizing_decision` is the primary key and `arm_id` is `UNIQUE`). A reservation is admitted only in the same `BEGIN IMMEDIATE` transaction that counts the decision's non-cancelled arm calls (no time clause, so a clock step changes nothing; two processes cannot both take the last slot).
- Changing `arm_id` or `max_window_calls` in a profile grants nothing: the ledger refuses a second window under the decision and a changed ceiling. A new window needs a new decision from the user, whom the PM records in `tasks/DECISIONS_INDEX.md`.
- `AUTHORIZED_ARM_WINDOWS` in `claude_settings.py` (a read-only mapping proxy; `AUTHORIZED_ARM_CEILINGS` is derived from it) is the only literal (safety-bound, source: the decision index): for `"412"` the ceiling 60 (decision 423; 40 before) and the one ledger `runs/claude-provider/call-ledger.sqlite3`. `max_window_calls` is a validated profile value no larger than the ceiling of its decision; an unknown decision is refused.
- **One window, one ledger (review F1).** The window is counted in a single file, so a profile that declares the arm must name exactly the registered ledger (`claude.ledger.path`; case, aliases, `..` and streams are refused), and the ledger refuses an arm admission unless the file it really opened is that path under the project root with no link or junction. A `<ledger>.arm-412.witness` file beside it records the window id, the ledger identity and the admissions made, written inside each reservation transaction and checked before the next: a deleted or replaced ledger (new identity) or an older copy restored over it (fewer admissions) is refused instead of opening a fresh window. No setting or environment value selects a window table or file.
- **Named residual.** Deleting the ledger and its witness together (or the whole `runs/claude-provider` directory) looks like a first use and cannot be detected in code; the day and USD caps live in the same ledger and reset with it. Another project root (a second worktree or checkout) has its own `runs/` and so its own ledger and window; the PM uses one root for the paid window. Both are process rules, not code checks; the per-run go of the user (decision 365) is where they are confirmed.
- Day caps (decision 423, PM reading pending user review: "Tui cho haiku 30 lượt luôn" is 30 a day for this host, within a per-key ceiling of 30; the ledger enforces `max_calls_per_day`, the per-key value is a validated ceiling it may not exceed, and other hosts' calls on the key are not counted): the overlay sets `max_calls_per_day` and `max_calls_per_key_per_day` to 30 (before: 15 and 25), so 60 calls take at least two days. They are validated profile values with no source ceiling; the H200 share of the key is the user's to reconcile if both hosts spend that day.

## Window limits (moved verbatim from CLAUDE.md section 10, decision 1192)

- **Haiku primary VLM arm (decision 412):** the merged VLM call may use Haiku 5.5 only through the labelled example overlay: at most 60 calls (decisions 423, 482: a repair counts, SDK retries do not) in its one ledger window, pre-registered jobs, no local fallback, reported as its own arm and never as Qwen 2B evidence (this note). The run-439 window is separate: 500 calls in total for the generation rerun, including the `reference_verify_primary` role (decisions 478, 491); the edit rerun, 446 and pc_r2 each need their own go with a call count.

## The job list

The PM pre-registers the jobs with `scripts/r3_e2e/register_arm_jobs.py --plan <plan.json> --decision 412 --output configs/evaluation/<name>.json`. It writes a create-only manifest with each job's mode and original prompt SHA-256, then prints the digest. The profile pins the path and digest. Startup checks the pin and forecasts the registered jobs' call demand against the window. The step refuses unregistered jobs before ledger admission. The example manifest is a placeholder. [Capacity rule](R3-merged-vlm-escalation.md#merged-candidate-rewrite-checks-r-261-decisions-672-673-676-679)

## Edit jobs (decision 429)

The edit driver (`scripts/r3_e2e/run_generation_e2e.py`) accepts an edit plan with `allow_cloud: true` only on an arm profile whose other hosted surfaces are ledgered Claude ones (`edit_cloud_permitted`; the allowlist is in [the driver README](../../scripts/r3_e2e/README.md)). The shared `editor.gemini` adapter must be off in that profile; the committed `dev` profile keeps it on and is refused. Tests: `tests/unit/test_r3_e2e_edit_driver.py` (CPU, doubles plus the real `dev` + overlay settings).

Decisions 526-528 (see [the neutral-edit note](R3-vlm-edit-neutral.md)): the gate now reads the profile's window (`provider_windows.py`) instead of a Claude literal; the edit verifier is booked as `verification_primary` in this same window (a legacy window 412/429/439/451 never grants it; a new window must list it in `granted_roles`), and a spent window leaves the edit unverified (`window_exhausted`). The ledger, store and manifest code and every stored literal are unchanged.

Decisions 529, 530: the grants of the four legacy windows are no longer a source table. They are the data file `src/image_correction/legacy_arm_grants.json` (package data), read when `claude_settings` is imported and refused unless its bytes match `LEGACY_ARM_GRANTS_SHA256`; a missing, unreadable, altered or malformed file stops the import and never leaves an empty table. The roles per window are exactly the former table, and a new window writes `granted_roles` in its profile instead of editing the file.

## Verification status

CPU tests with labelled doubles only (`tests/unit/test_claude_arm_*.py`; a `no_network` guard fails any socket). No live Claude call, key read, GPU run or paid run has happened; Haiku plan quality is `not_run`. Any paid run needs the user's per-run go (decision 365).

## Separate laptop C11 overlay (decisions 706, 711)

`configs/overlays/c11-haiku-laptop-gen.example.yaml` is a second, unrelated Haiku route (planner plus C11 second reader, window `c11-haiku-laptop`, at most 300 calls, `merged_vlm` off). It is not this arm and shares no window with it; details: [configs/README.md](../../configs/README.md) (C11 Haiku laptop generation overlay).

## Closing the predecessor window (decision 755 C1)

Run `python scripts/close_claude_window.py --project-root . --config configs/evaluation/demo706-gen.local.yaml --decision 755` to preview closure of the ledger named by the rendered profile. The command parses strict UTF-8 YAML and validates the `claude.ledger` block. It refuses duplicate keys and incomplete call-limit declarations before opening the ledger. Paths must stay within the project root. Relative paths use the current working directory. Add `--apply` to record the closure.

## Image-aware primary rewrite (decision 755 C3)

The C11 successor overlay selects Claude for generation rewrite. The generation enhancer sends the allocated references within the profile limits and charges the named window's `prompt_enhancement_primary` role. It uses the structured ledger check on the reply. Missing Claude setup reports `enhancer_claude_primary_unavailable`.

## Named-window generation attestation (decision 788)

A profile can set `generation_pipeline.named_claude_verification` to a complete visual verifier selection, with provider `claude`, the model configured in `claude.model_id`, protocol `observation_first_v1`, an explicit attester list containing `claude`, and its own deadline, independence and payload bounds. The top-level `verification` remains the edit selector. A named evaluation role beside a local top-level verifier requires this explicit generation block.

The route requires an enabled, cloud-permitted Claude profile, a partitioned named ledger with a positive finite `role_limits.verification`, and a pinned named-primary manifest granting the original generation prompt. Capacity must hold a default generation job and its configured reseeds at the configured SDK attempt weight. Each candidate uses the direct evaluation reservation and runs through the existing requirement and count qualification checks. Requests that refuse admission leave the result unverified. An exhausted window leaves the entire job unverified even if an earlier candidate was checked.

The generation job's verifier record carries `route: named_claude`, its `reader_window`, call counters and hashed evaluation call IDs for reconciliation with the reservation rows. The existing `primary_cloud` record has an arm ID and its own ledger-call count. The evaluation API-error stop is shared across roles. Guarded automatic reference carriers still require a qualified Claude transport and are refused by the existing visual boundary.

## Known limits

- The arm is an exploratory sample of at most 60 jobs; its gate statuses are information, not a qualification.
- A profile renamed after the window opened reports `claude_ledger_refused` and counts as a sent call in the job label (conservative, nothing reaches the client).
- HTTP-mode runs carry the arm of the profile: the server runtime digest must equal this run digest before any case runs.
- The role table lists merged_vlm, verification, count, placement, candidate_check and diagnostic; a role served by the own VLM of the profile is `profile_vlm`, a role that is not run is `none`.
- A key hand-edited to carry neither a label nor a `run_directory` reads as legacy (the key alone cannot name a run); the generator closes that gap by refusing a case whose images sit inside a labelled run unless it names that run.
