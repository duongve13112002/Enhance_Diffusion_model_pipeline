> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A3 merge fix attempt 1: delta re-review (Claude Opus 5.5, opus-qa-high)

Agent review under user delegation. Scope: delta `eee5738..415b9b7` only (decision 112 step 5). Worktree `r3-integration` on branch `r3-integration-20261008`, HEAD `415b9b7`, clean at review start. I did not write the change.

## Verdict: PASS (no blocking finding)

Every triaged item is fixed as a class. The changed lines have no P0-P2 regression. There is one new P3 finding (R1, fail-closed evidence mislabel) and several non-blocking notes. Decision 148 is preserved. Decision 190c is implemented as specified. The two residuals (Claude notes 3 and 4) are acceptable as residuals; see note N3 for how 190c raises the practical weight of note 4.

## Triaged items

| Item | Status | Evidence |
|---|---|---|
| Claude F1 P2 / Sol N1: unattestable synthesized ADD; no S8 guard | Fixed as a class | `auto_reference_synthesis.py:739-748`: the `review_required` gate runs first, then `placement is None`, then the "existing edits or other changes" guard, all before transport. `requirement_runtime.py:361-374` composes limits only when `placement_semantic_guard` is set. A success now returns only proposal data (`PlacementProposalEvidence`). The parent plan is unchanged, and the gate stops the parent at `NEEDS_REVIEW`/`placement_attestation_required` with `review_bundle=None` (`correction_gate.py:425-446`). The child executes only through real publication, attestation, claim and `resolve_placement`, and `placement_authorizes_plan` holds for the exact plan (`test_synthesized_proposal_attests_exact_plan_and_inherits_parent_locators`). The only remaining ADD producer is `_synthesize_absent`: `mismatch_edit_operation` is `Literal["replace","attribute"]` (`config.py:4874`). |
| Sol N2: exhaustive inventory | Fixed | Both fields are named with binding decisions (`test_reviewed_authorization_bindings.py:733-738`). `test_unknown_support_field_still_fails_the_exact_inventory` proves an unknown field still fails. A nonempty overlay or use refuses persistence (parametrized `test_a_stored_authorization_never_carries_an_overlay`). |
| Claude note 2: v2 byte pin | Fixed | Independent fixture `tests/fixtures/reviewed-authorization-v2-a3-pin.json`. Author M4 kills the old surviving mutant. |
| Claude note 1: dead budget helper | Fixed | Helper and its helper-only tests are removed. `rg candidate_flux_budget_fits` finds no remaining reference in `src` or `tests`. |
| Claude notes 3 and 4 (residuals) | Acceptable as residuals | The lines are unchanged and both notes stay fail-closed. See N3 for the 190c interaction with note 4. |
| Decision 190c: parent-bound authority | Implemented | Each final admission runs `_check_auto_reference_grant` -> `auto_reference_material` -> `_auto_reference_owner`. That chain re-reads `validate_stored_proposal`: parent etag (catches explicit revocation), parent state, cancel, parent/proposal deadline, proposal hash. It also reruns `resolve_placement` (claim, attestation, child state). It then checks parent purge state, rights expiry, the bundle and image hashes on read, and the lease on the parent id, so a parent purge drains the lease. Inherited allocation drops refuse with no text-only downgrade (`auto_reference_execution.py:108-114`). Parent rights purges cascade to the exact child. Reviewer probes confirmed parent cancel, revocation inside the consumer, replayed acceptance and use after child completion (all refused, zero calls). |

## Finding

### R1. P3 (non-blocking): a child-only failure is recorded as automatic-reference revocation on the parent (reproduced)

- **Bug class:** identity and binding. The storage-owner identity is conflated with the consumer identity when the revocation outcome is recorded.
- **Location:** `correction_jobs.py:1991` (`self.record_auto_reference_revocation(job_id)` inside `auto_reference_use`). The delta now passes the storage owner as `job_id` (`reviewed_authorizations.py:858`, `job_id=grant.reference_job_id`), so for a 190c child that id is the parent.
- **Steps:**
  1. Reviewer probe `test_probe_child_side_failure_is_recorded_on_parent` uses the tracked `inherited` fixture from `tests/unit/test_a3_synthesized_placement.py` with real store, F4 and registry objects and labelled doubles.
  2. Run `prepare(value)`.
  3. Dispatch a consumer that calls `store.request_cancel(child_id, ...)` (a child-only event) and then raises `RuntimeError` (labelled editor double failure).
  4. Command: the canonical `.venv` Python through `test_slot.py`, `-m pytest -p origin_guard -p tests.conftest -n 0`, `PYTHONPATH=<wt>/src`.
- **Observed:** `PROBE1 planning_requires_review -> auto_reference_authority_revoked etag_changed True parent_revoked_flag True purge_state none`.
  - The post-call recheck fails only because `resolve_placement` refuses a cancel-requested child.
  - The store still rewrites the parent's durable reason code to `auto_reference_authority_revoked` and changes the parent ETag.
  - `placement_parent_reference_revoked(child)` now returns True, so every child-derived artifact read (`read_artifact`, `_AUTO_REFERENCE_DERIVED_KINDS`) raises as if rights were revoked.
- **Expected:**
  - No rights event happened, so the parent's record and the child's derived outputs should not change.
  - The failure belongs to the consumer (child). It is recorded on the child, or the coordinator marks the child `FAILED`, which it already does.
- **Why it matters:** this is false durable evidence. The parent's audit record states that its reference authority was revoked when it was not. A child's surviving derived outputs (for example, an earlier route's raw candidate) become permanently unreadable. Other child-only triggers behave the same: the child's own authorization expiry margin, or a child claim or lineage change during a failing call.
- **Why P3:**
  - It is fail-closed. No authorization is widened, no bytes are deleted and the child is already failing.
  - Pre-delta, consumer and owner were the same job, so this is new only for 190c children.
- **Minimal fix:**
  - Have `bound_auto_reference_lease` pass the consumer id (`grant.authorization.job_id`) as the record target for `auto_reference_use`.
  - Keep the lease, purge-drain and purge-state checks on the storage owner.
  - Add a regression: a child-only failure leaves the parent reason and ETag unchanged, and `placement_parent_reference_revoked` stays False.
- **Sibling sweep (other uses of the storage-owner id after this delta):**
  - `_auto_reference_lease(job_id)` (purge drain) and `check_auto_reference_use(job_id)` (owner purge state) are correct on the parent.
  - `read_auto_reference_image` binds `lease.job_id`, which is correct.
  - The coordinator's own failure transition uses the child id, which is correct.
  - Line 1991 is the only place that writes an outcome to the storage owner.

## Non-blocking notes

- **N1. Stale code docstring (doc).** `config.py:4857-4863` still says `synthesize_absent_add` synthesizes the edit "before the review bundle is frozen". It now publishes an F4 proposal, needs a semantic guard and `review_required`, and executes only in an attested child. The PM can fix this wording at integration.
- **N2. Reviewer mutants: three survivors, none a blocking gap.**
  - **MA** (drop `resolve_placement` from `_auto_reference_owner`): equivalent. `_fresh_auto_reference_authorization` -> `resolve` already re-resolves the placement (`reviewed_authorizations.py:1001/1040`).
  - **MD** (drop `reference_job_id != job_id` from `_validate_auto_reference_storage_owner`): equivalent at the current callers. The lease is minted only through the dispatch door with `grant.reference_job_id`, and the read path enforces `lease.job_id == job_id` (`correction_jobs.py:1643`).
  - **MB** (drop "decision not accept ends retention" in `retain_placement_parent_references`): a real test gap. With a rejected proposal, parent image retention extends only to `publication.deadline_at` (bounded) instead of the next sweep. The audit row claims rejection ends retention but names no rejection test. Suggest one regression at acceptance.
- **N3. Residual note 4 weighs more under 190c.**
  - The preparation horizon is the candidate deadline (dev profile `candidate_timeout_seconds: 1400`).
  - A bundle whose rights expire before that horizon is now refused as a whole (`dropped_rights_expiring` makes the ADD refuse, with no text-only fallback).
  - An inherited child dispatches only after human F4 review. Unless the knowledge service's rights lifetime exceeds review latency plus the candidate horizon, the 162b on/off measurement will mostly measure refusals.
  - This is fail-closed product behaviour, not a defect. The PM should check the configured rights TTL before that measurement.
- **N4. Any non-sent inherited allocation refuses the ADD.** This includes a partial route-cap drop where at least one reference would still be sent (`auto_reference_execution.py:108-114`). It is a stricter reading of "never downgrading to text-only". It is conservative and acceptable, but it is a product-semantics choice the PM may want the user to confirm.
- **N5. Exception labelling.** `prepare_auto_reference_support` now maps any `ReviewedAuthorizationError`/`CorrectionJobStoreError`/`ValueError` from material resolution to `AutoReferenceRevokedError`, so non-rights binding drift is reported as `auto_reference_authority_revoked`. It is fail-closed; the label only.

## Inherited 8 failures: classification verified by reading code

| Nodes | Verified cause | Origin | Who should fix |
|---|---|---|---|
| 7 × `test_support_deadline_completion.py` placement variants: tail-past, timely, boundary -0.001/0/+0.001, inactive guard, property | The `placement` kind builds an ADD via `test_support_assembly._request("placement")` with no `placement_authority`. `support_assembly.py:706-712` (I1, decision 148) returns `placement_not_permitted` before `combine_masks` runs, so `assert now[0] == tail_clock` fails. | Integration parent `4d3bee1`. Both the test (`5bf6376`, R3-T) and the I1 gate are integration-side. `git diff --stat 4d3bee1 415b9b7` is empty for both test files, and the support-assembly delta since `4d3bee1` is only A3 overlay code. | A small test-only fixture fix assigned by the PM: give the placement kind a registry-shaped authority (for example `fixture_authority` from `test_reviewed_placement_authority.py`). Not the A3 fix author. |
| `test_correction_runtime.py::test_configuration_factories_consume_non_default_operational_values` | The override `support 320 / candidate 1120` violates `config.py:5788-5794`, which requires candidate >= support + max editor budget + cleanup. In `dev.yaml` the slowest route is 1080 s, so 320 + 1080 + 20 = 1420 > 1120. The profile's own value is 1400 = 300 + 1080 + 20. | Integration parent. The validator exists at `4d3bee1`, the test is unchanged since `4d3bee1`, and the dev config delta is additive only. | The same integration-side test-only fix: raise the candidate and job overrides consistently. The validator is correct; do not relax it. |

## Coverage table (delta only)

| Dimension | Checked and how | Result |
|---|---|---|
| F1/N1 correctness, policy order | Read the synthesis gate order and the runtime guard composition; tracked zero-call tests ran in the delta selection | Fixed |
| Decision 148 preserved | Traced gate stop -> publication -> `validate_stored_proposal`/`revalidate_proposal` (exactly one absent owner, `verify_auto_plan`) -> fork -> `resolve_placement`; positive exact-plan test | Preserved |
| 190c authority (rights, revocation, purge, expiry, hashes, wrong parent, replay, race) | Code trace plus tracked parametrized tests plus 4 reviewer probes (parent cancel, revocation inside the consumer, replayed acceptance, use after child completion), all refused | Correct; R1 is a recording-side mislabel |
| Lifecycle and retention | `retain_placement_parent_references`, sweep branch, job-end hook, cascade purge, coordinator pre-advance check, periodic sweep caller (`correction_jobs_api.py:1143`) | Bounded; MB test gap (N2) |
| Evidence binding | Proposal `auto_references` validator (v2, guard, ledger, bundle, no synthesis), stored-planning equality, automatic reply receipt and publication reply verification | Correct |
| N2 / byte pin / dead helper | Diff read; the tests ran in the delta selection | Fixed |
| Parser bounds | Three new depth-inventory rows read against code | Consistent |
| Configuration audit | Author's table reviewed against the diff: no new setting or default; new literals (`auto-reference-reply/` locator, `placement_attestation_required`, revoked reason) are classified protocol-bound | Adequate |
| Security and secrets | No secret, provider, network, GPU or model access; `.secrets/` untouched | Clean |
| Tests adequacy | Delta files run; 3 reviewer mutants | MB gap (N2); others equivalent |
| Docs | Code docstrings in the changed path | N1 stale docstring |
| Inherited failures | Code and git-history reading (above) | Classification confirmed |

## Checks (CPU unit / mock_contract; labelled doubles only)

Environment: canonical `.venv` Python 3.12.10. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONFAULTHANDLER=1` were set. The import origin was asserted in the controller and the workers (`-p origin_guard`), and `PYTHONPATH`/`-o pythonpath` pointed to the worktree `src` (copied `src` for mutants). TEMP, TMP and basetemp were under `<wt>/.tmp/review-a3fix1-claude/`. Every pytest command ran through `.tmp/pm-scripts/test_slot.py`, with at most 2 workers.

| Check | Result |
|---|---|
| Changed and new test files (9): `test_a3_synthesized_placement`, `test_auto_reference_execution`, `test_auto_reference_synthesis`, `test_flux_correction_prompt_budget`, `test_r3_a3_merge`, `test_reviewed_authorization_bindings`, `test_reviewed_authorizations`, `test_reviewed_placement`, `test_reviewed_placement_properties`; `-n 2` | **426 passed, 2 skipped** (FLUX tokenizer absent), 686 s |
| Reviewer probes (5), worktree source, `-n 0` | **5 passed**; PROBE1 output above (R1); PROBE4 `OperatorReviewError placement acceptance refused`; PROBE5 child `awaiting_candidate_review`, later use refused |
| Mutant MA, copied source | Survived (14 + 5 passed); equivalent (N2) |
| Mutant MB, copied source (`test_a3_synthesized_placement`, `test_auto_reference_artifacts` and probes) | Survived (27 + 5 passed); test gap (N2) |
| Mutant MD, copied source (`test_a3_synthesized_placement`, `test_auto_reference_one_door` and probes) | Survived (52 + 5 passed); equivalent (N2) |
| Mutant restore | Each copy file was restored and hash-checked against the worktree file |

## not_run

| Item | Reason |
|---|---|
| ruff, mypy, flake8, format | Author ran them once; the PM reruns at integration; no concrete suspicion (decision 111) |
| Author's 76-file selection, its 10 mutants, the full suite, CI | Forbidden or redundant per the brief; the 10 author mutants were sampled by reading the table only |
| `test_candidate_coordinator.py`, `test_correction_jobs.py` (unchanged files covering changed source) | Outside "changed and new test files"; the author's frozen 259-test control covers them; my probes exercised coordinator and store paths |
| The 8 inherited failures and the 16 environment nodes | Classified by reading code, as instructed |
| Hypothesis `explore` profile | No new grammar in the delta; the new property test ran in its default profile |
| Linux native, GPU, live editor, provider, network | Not authorized |

## Handoff

- **Current status:** REVIEWING complete. Delta re-review PASS; R1 is a P3 non-blocking finding.
- **What was already done:** all triaged items were verified fixed as a class; 190c rechecks were traced and probed; the 8 inherited failures were confirmed integration-side; 3 reviewer mutants were run; the reviewer scratch was deleted.
- **What the next agent must do:**
  - PM: merge this review with the parallel review.
  - Optionally have R1 fixed (record revocation on the consumer, plus a regression) and fix the N1 docstring at integration.
  - Add an MB rejection-retention regression at acceptance.
  - Assign the integration-side test-only fix for the 8 inherited failures before the canonical batch.
  - Check the knowledge rights TTL against F4 review latency before the 162b measurement (N3).
- **What must not be repeated:** the delta selection (426 passed), probes 1-5, and mutants MA, MB and MD on the same bytes.
