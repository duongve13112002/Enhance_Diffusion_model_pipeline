> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Delta Review: R3-NATIVE-ONLY Attempt a2

Files opened:
- `notes/a1-review-claude.md`
- `notes/a1-review-gemini.md`
- `notes/a2-brief.md`
- `notes/a2-handoff.diff`
- `src/a2-src.diff`
- `src/a2-tests.diff`

## 1. Verdict
**PASS**. The P2 defect F1 (mixed-chain `pixel_exact` pause on native route) is completely resolved via a shared eligibility invariant across coordinator, operator, preflight, and backstop. No P0-P2 defects found. Pixel integrity, composite isolation, and evidence bindings remain intact.

## 2. PM Triage Fix-List Status (Items 1-9)
| # | Item | Fixed as class | Diff file and hunk | Tracked test | Sibling forms open |
|---|---|---|---|---|---|
| F1 | P2 route/mode compatibility per-route skip | Yes | `src/a2-src.diff`: `deterministic_composite.py:636-685`, `candidate_coordinator.py:465-488`, `:893-908`, `:1039-1050`, `:1120-1229`, `:1827-1845`, `:1997-2003`; `support_assembly.py:720-727`; `correction_review_operator.py:1113-1122`, `:1380-1389`, `:1481-1589` | `test_route_ineligibility_matches_the_allowlist`, `test_pixel_exact_on_the_dev_chain_skips_native_routes_and_reaches_the_composite`, `test_property_operator_route_equals_the_coordinator_first_eligible_route`, `test_a_chain_with_no_eligible_route_ends_unsupported_and_never_parks` | None |
| N1 | P3 automatic mode composite route on native result | Yes | `src/a2-tests.diff`: `test_native_only_routes.py:784-802` | `test_automatic_mode_never_completes_a_composite_route_on_a_native_labelled_result` | None |
| G1 | Gemini P3 drift failure paths in report mode | Yes | `src/a2-tests.diff`: `test_native_only_routes.py:1028-1067` | `test_report_mode_rejects_a_nan_threshold_before_any_measurement`, `..._zero_area_support_mask_fails...`, `..._mismatched_mask_canvas_fails...`, `..._full_canvas_support_records_zero_drift` | None |
| G2 | Gemini P3 dev.yaml qwen-image comment | Yes | `src/a2-src.diff`: `configs/dev.yaml:27-36` | `test_tracked_profiles_use_the_r172_strategy_and_drift_mode` | None |
| H1 | SGLang audit rows split; handoff status line | Yes | `notes/a2-handoff.diff:10`, `:98-106`; `src/a2-tests.diff`: `test_native_only_routes.py:178-204` | `test_sglang_example_route_blocks_validate_and_refuse_defects` | None |
| N2 | Hypothesis explore profile honored | Yes | `src/a2-tests.diff`: `test_native_only_routes.py:212`, `:220`, `:228` | `test_property_chain_admission_is_per_route_and_order_independent`, `test_property_a_single_route_defect_is_refused_in_any_chain`, `test_property_strategy_outside_the_allowlist_is_refused` | None |
| N3 | configs/README.md automatic review statement | Yes | `src/a2-src.diff`: `configs/README.md:18-19`, `docs/editors.md:76-77` | Documentation verified against `config.py:6377-6380` | None |
| N4 | R1 FLUX examples outside_support_mode to report | Yes | `src/a2-src.diff`: `configs/r1-c06-three-route-evaluation.example.yaml:46-48`, `configs/r1-private-flux-evaluation.example.yaml:61-63`; `src/a2-tests.diff`: `test_auto_reference_off_golden.py:8-18` | `test_auto_reference_off_golden.py` (`EXPECTED_PROFILE_DIGESTS`) | None |
| R1 | Remove a1 scratch residue | Yes | `notes/a2-handoff.diff:59` | Cleaned per handoff confirmation | None |

## 3. Eligibility Invariant Analysis
- **Shared rule:** Exactly one pure function `route_ineligibility(strategy, supports_pixel_exact, preservation_mode, global_edit)` (`src/a2-src.diff:636-661`) enforces the allowlist.
- **Call sites in diff:**
  1. `support_assembly.py:720-725`: `_preflight` refuses ineligible route before editor invocation.
  2. `candidate_coordinator.py:465-470`: `_run_admitted` skips ineligible route with `_skip_ineligible_route` (persisting `candidate_route_unsupported`).
  3. `candidate_coordinator.py:1042-1044`, `:1128-1135`: `require_current_route_authorization` / `first_eligible_route_index` enforces cursor matches first eligible route.
  4. `correction_review_operator.py:1113-1122`, `:1380-1389`, `:1545-1552`: `_require_first_eligible_route` checks plan registration and child forks.
  5. `candidate_coordinator.py:393-402`: `_may_advance` admits zero-editor SUPPORT-stage refusals only when reason is in `ROUTE_ELIGIBILITY_REFUSALS` (`pixel_exact_unsupported`), mode is `pixel_exact`, and route lacks capability.
- **Divergence check:** No call site decides eligibility differently.
- **Bypass / Misrouting audit:**
  - *Stored records / Restarts:* Coordinator dynamically recalculates `route_ineligibility` on every pass; stored skip artifacts cannot forge or suppress skips.
  - *Request fields:* Invalid preservation modes fail-closed (`ValueError` in `route_ineligibility`).
  - *Reviewed forks:* `fork_reviewed_child` enforces `_require_first_eligible_route`.
  - *Ineligible route execution:* Blocked at 3 independent layers (coordinator skip, operator authorization, and preflight `_SupportFailure(UNSUPPORTED)`). Editor logical calls strictly 0.
  - *Operator authorization:* Strictly bounded by `if first != service_id: raise OperatorReviewError(...)`.

## 4. All-Ineligible Chains
- An all-ineligible chain transitions to `CorrectionJobState.FAILED` with `reason_code="candidate_route_unsupported"` (`candidate_coordinator.py:309-328`, `:895-908`).
- In automatic mode, `_only_unsupported_records(job_id)` confirms every candidate was an editor-free skip/refusal, terminating in `FAILED` and never parking in `NEEDS_REVIEW` or `AWAITING_ROUTE_AUTHORIZATION` (verified in `test_a_chain_with_no_eligible_route_ends_unsupported_and_never_parks`).

## 5. Sibling Sweep Consistency
- Classification in `notes/a2-handoff.diff:61-74` is fully consistent with `support_assembly.py`:
  - `pixel_exact_unsupported` is the sole preflight refusal decided purely from static route/request facts `(strategy, capability, mode, global_edit)`.
  - Dilation refusals (`envelope_transform_unqualified`, `placement_support_dilation_forbidden`) depend on dynamic plan/mask evidence.
  - Reference refusals (`references_unsupported`, `reference_limit_exceeded`, etc.) depend on request reference assets and rights ledger.
  - Leaving dilation and reference refusals as fail-closed stops (pauses) is sound and safe.

## 6. Evidence & Profile Re-Pins
- `configs/r1-c06-three-route-evaluation.example.yaml` (`044d885b...`) and `configs/r1-private-flux-evaluation.example.yaml` (`7f356847...`): Re-pinned digests in `test_auto_reference_off_golden.py` are justified solely by changing FLUX `outside_support_mode` from `off` to `report` (brief item 8).
- `configs/dev.yaml`: Only an explanatory comment was added (lines 1709-1711). YAML comments do not alter parsed settings; the runtime config digest is invariant and was correctly left unchanged.

## 7. Other Defects in Changed Lines
- No P0, P1, or P2 defects found.
- Non-blocking note (P3): `_stored_scope_facts` (`candidate_coordinator.py:273`) exits on first store read exception rather than continuing over `self._routes`. It safely returns `None, None`, which correctly defaults `global_edit` to False, avoiding premature skips and letting the preflight/backstop handle it.

## 8. What Could Not Be Checked
1. Live command execution (pytest, Hypothesis, ruff, mypy) prohibited by review instructions.
2. Unchanged repository files outside the 6 specified files (e.g., `technical_verifier.py`, `config.py`).
3. Real hardware/GPU and external endpoint inference.
4. PM hash-scoped evidence requalification (`capacity-one`, `flux-http`, etc.).
5. Pre-existing base test failures noted in handoff (e.g., `test_loopback_composition_security.py`).

## PM triage (2026-10-09)
- Verdict PASS accepted. No P0-P2.
- P3 note _stored_scope_facts early exit on store read error: fail-safe (global_edit False -> preflight/backstop still decide); residual, no fix required.
- Gemini did not run tests (by design); Sonnet QA covers execution.
