> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-NATIVE-ONLY Attempt a1 Independent Review

Files opened:
- `notes/brief.md`
- `notes/premortem.md`
- `notes/handoff.md`
- `src/a1.diff`
- `src/candidate_coordinator.py`

## 1. Verdict
**FAIL** (Blocked by P2 defect on R-025 mixed-chain route advance; PASS on pixel integrity, evidence binding, config audit, and allowlist validation).

## 2. Pixel Integrity & Composite Isolation
A `native_only` route cannot reach the deterministic composite verifier, produce composite evidence, or copy source pixels onto a candidate:
- **Verifier isolation:** `src/candidate_coordinator.py:1374-1376` (`_has_automatic_composite_evidence`) requires `route.preservation_strategy` and `result.preservation_strategy` to be `DETERMINISTIC_COMPOSITE`; otherwise exits immediately. `src/a1.diff:963-965` pins that composite verifiers raise if invoked.
- **Evidence isolation:** Composite provenance and artifacts are generated only if `result.composite is not None` (`src/candidate_coordinator.py:1151-1177`), which is `None` for native routes (`src/a1.diff:971-975`). A native route returning composite data triggers `COMPOSITE_EVIDENCE_UNBOUND` (`src/a1.diff:1178-1204`).
- **Pixel integrity:** Native delivery outputs editor bytes directly (`raw.data == editor.data`, `src/a1.diff:997`); no composite blending or source pixel pasting occurs.
- **Review / forks / retries:** `src/candidate_coordinator.py:931-944` validates stored strategy matches route strategy; relabeling triggers `CANDIDATE_REVIEW_ROUTE_MISMATCH` (`src/a1.diff:1076-1133`).

## 3. Mixed-Chain Strategy & Hash Binding
Each candidate binds its own route strategy, artifacts, and digests:
- `candidate_routes_from_runtime` binds route strategy to `CandidateRoute` (`src/candidate_coordinator.py:1666-1668`).
- `_persist_candidate` persists attempt record with distinct `raw_candidate_artifact_id`, `result_artifact_id`, summary `preservation_strategy` (`src/candidate_coordinator.py:1891`), and candidate SHA-256 (`:1914`).
- Verified in `src/a1.diff:1030-1074` (`test_native_rejection_advances_to_a_composite_route_with_its_own_bindings`): native ordinal 0 (`composite: null`) and composite ordinal 1 retain distinct raw digests (`provenance["raw_candidate_sha256"] != native_raw`), and stored composite verification passes only on ordinal 1.

## 4. Pre-Mortem Attack Coverage
| Class | Premortem Attack Scenario | Status | Tracked Test / Location |
|---|---|---|---|
| Config | Route silently retains composite via anchor/inheritance | Covered | `test_tracked_profiles_use_the_r172_strategy_and_drift_mode`, `test_property_strategy_outside_the_allowlist_is_refused` |
| Config | Strategy key missing in `preservation.<route>` | Covered | `test_property_a_single_route_defect_is_refused_in_any_chain`, `test_every_ordered_route_still_needs_its_own_preservation_entry` |
| Config | Drift report mode inadvertently blocks job | Covered | `test_report_mode_records_the_ratio_and_gates_nothing`, `test_native_route_drift_mode_controls_only_the_leakage_outcome` |
| Config | Native route retains non-null composite parameters | Covered | `test_property_a_single_route_defect_is_refused_in_any_chain` (`DEFECTS` table in `src/a1.diff:760-780`) |
| Binding | Drift metrics computed against downscaled/intermediate image | Covered | `test_native_route_drift_mode_controls_only_the_leakage_outcome` (`src/a1.diff:998` asserts source SHA-256) |
| Binding | Drift metrics bound to wrong candidate hash in record | Covered | `test_native_route_drift_mode_controls_only_the_leakage_outcome` (`src/a1.diff:1000-1003`), `test_native_rejection_advances...` |
| Binding | Drift evidence records incorrect route/service_id | Covered | `test_native_rejection_advances_to_a_composite_route_with_its_own_bindings` (`src/a1.diff:1050`), `candidate_coordinator.py:1202` |
| Integrity | Pipeline copies source pixels onto candidate under native | Covered | `test_native_route_drift_mode_controls_only_the_leakage_outcome` (`src/a1.diff:963-965`, `assert raw.data == editor.data`) |
| Integrity | Composite transform applied to native candidate in mixed chain | Covered | `test_native_rejection_advances...` (`src/a1.diff:1056`), `test_composite_precall_refusal_advances...` (`src/a1.diff:1174`) |
| Integrity | Composite fallback route omits storing raw candidate | Covered | `test_native_rejection_advances...` (`src/a1.diff:1060-1062`), `candidate_coordinator.py:1118-1124` |
| Chain | Native failure falls back to composite without distinct labelling | Covered | `test_native_rejection_advances...` (`src/a1.diff:1055-1057` asserts per-candidate strategy summaries) |
| Chain | Native candidate fails untrusted error but chain advances | Covered | `test_pixel_exact_request_pauses_at_a_native_route...` (`src/a1.diff:1235-1236` pauses at `NEEDS_REVIEW`) |
| Chain | Reviewer accepts candidate when active strategy mutated | Covered | `test_review_binds_the_stored_strategy_of_each_chain_position` (`src/a1.diff:1101`), `test_a_stored_native_candidate...` |
| Digest | Extending `preservation` drifts SDXL config hash | Covered | `test_auto_reference_off_golden.py` (`linux-h200.yaml` & `correction.example.yaml` digests invariant) |
| Digest | Schema additions invalidate evidence digests | Open | No schema additions made; `config.py` in import closure requires PM requalification (`notes/handoff.md:39`) |
| Auto | Report drift used as pass signal, bypassing visual check | Covered | `test_report_mode_records_the_ratio_and_gates_nothing` (`diff:900`), `test_native_route_drift_mode...` |
| Auto | Unverifiable native candidate completes in auto mode | Covered | `test_report_mode_without_a_support_mask_is_never_a_clean_pass` (`diff:886`), `test_report_mode_with_an_invalid_support_mask_fails` |
| Failure | Drift computation crashes (NaN / zero div / dimensions) | Open | Not tested in `test_native_only_routes.py`; relies on unchanged `technical_verifier.py` handling |
| Failure | `pixel_exact` requested on native route | Covered | `test_native_pixel_exact_request_is_refused_before_the_editor_at_the_support_stage` (`src/a1.diff:1008-1018`) |

## 5. Pixel_Exact Residual (Defect Analysis & Minimal Fix)
- **Defect against R-025:** Yes. R-025 permits mixed preservation strategies in an ordered chain so execution can advance across differing route capabilities. Under `preservation_mode: pixel_exact`, a native route refuses before the editor at `SUPPORT` stage (`pixel_exact_unsupported`). Because `_may_advance` admits only `PREFLIGHT`, the coordinator treats this as retry-unsafe and halts at `NEEDS_REVIEW`, never advancing to downstream composite routes (e.g., SDXL) capable of fulfilling the request.
- **Minimal safe fix (`src/candidate_coordinator.py:1821-1831`):** In `_may_advance`, permit `result.terminal_stage in {PipelineStage.PREFLIGHT, PipelineStage.SUPPORT}` and add `"pixel_exact_unsupported"` to the admitted reason code set. Because line 1824 already guarantees `result.editor_result is None` (zero editor compute/leakage), advancing is safe and non-polluting.

## 6. Evidence: Changed Digest Pins
| File Pin (`tests/unit/test_auto_reference_off_golden.py`) | New Digest (`runtime_config_sha256`) | Justification |
|---|---|---|
| `configs/dev.yaml` | `804f09ae5004407f0b74000a20822659b05a582070c5971bf51a3f41ad455b14` | Justified: Qwen & FLUX switched to `native_only`, composite settings nulled, `outside_support_mode: report`. |
| `configs/external-vllm-omni-flux2-klein-9b.example.yaml` | `d6bcea48378d56a5ed1f820e2a020e1ea80daff54304be86ea3249af80e98e8b` | Justified: Route switched to `native_only`, composite settings nulled, `outside_support_mode: report`. |
| `configs/external-vllm-omni-flux2-klein.example.yaml` | `c46bfd78b3e40eebf120c9837f725f4fca1010dbe688ec005870a442c6f8943d` | Justified: Route switched to `native_only`, composite settings nulled, `outside_support_mode: report`. |

## 7. Defects (P0-P3)
```yaml
defect:
  severity: P2
  location: "src/candidate_coordinator.py:1821-1831"
  input: "Request with policy.preservation_mode='pixel_exact' on ordered chain [qwen/flux (native_only), sdxl (deterministic_composite)]"
  observed: "Job pauses at route 0 with CorrectionJobState.NEEDS_REVIEW ('candidate_outcome_not_retry_safe'); sdxl route never attempted."
  expected: "Coordinator advances past zero-call SUPPORT pre-editor refusal to sdxl route to fulfill pixel_exact request."
  bug_class: "Incomplete pre-call refusal allowlist in coordinator route advancement (_may_advance)."
  minimal_fix: "Allow result.terminal_stage in {PipelineStage.PREFLIGHT, PipelineStage.SUPPORT} with reason code 'pixel_exact_unsupported'."
```
- **P3 (Test Gap):** Premortem Attack 18 (crash on NaN/dimension mismatch) lacks dedicated tests in `test_native_only_routes.py`.
- **P3 (Doc Minor):** `configs/dev.yaml:1706-1714` (`qwen-image`) omits the explanatory comment block added to `flux2-klein` at `:1685-1688`.

## 8. What Could Not Be Checked
1. **Dynamic test execution:** Commands prohibited by prompt instructions; tests could not be run live with pytest/Hypothesis.
2. **Unread codebase files:** Constrained to strictly the 5 specified files; `technical_verifier.py`, `correction_pipeline.py`, etc., were not directly opened.
3. **Live GPU / model inference:** No real hardware or endpoint verification performed (doubles and synthetics only).
4. **Evidence requalification:** Full import closure hash changes from `config.py` require PM requalification.
5. **Base test failures:** Pre-existing hangs (`test_a3_synthesized_placement.py`) and failures noted in `notes/handoff.md:128-136` could not be independently reproduced.

## PM triage (2026-10-09, preliminary; merged with the Claude review before the fix round)
- P2 `pixel_exact` route advance accepted as a defect against R-025 (a configured eligible route is never tried). The fix must keep the zero-editor-call guarantee and must also hold under automatic mode (no NEEDS_REVIEW rest); sibling sweep over every SUPPORT-stage pre-call refusal reason, not only `pixel_exact_unsupported`.
- P3 drift-computation failure tests and the dev.yaml comment: include in the fix round.
