> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Attack Catalogue & Design Analysis: R3-COUNT-ROUTES
**Document Revision:** 1.0  
**Date:** 2026-10-14  
**Author:** Fresh Pre-Mortem Author (Gemini)  
**Role:** Pre-mortem Author & Security Reviewer (Decision 130)  
**Target:** R3-COUNT-ROUTES (Selectable, Separately Qualified Count Verifiers)  
**Design Reference:** [notes/TASK_AND_DESIGN.md](file:///D:/Project_github/Enhance_Diffusion_model_pipeline/.tmp/agy-work/count-routes-pm/notes/TASK_AND_DESIGN.md)  
**Classification:** High-Risk Task (evidence binding, authorization of automatic passes, architecture)

---

## Executive Summary & Scope

The `R3-COUNT-ROUTES` task introduces selectable count verifier routes (`vlm`, `claude`, `sam`, `agreement`, `none`) to replace the previously hardcoded, single-verifier Qwen route. Because count verification directly gates automatic job passes (bypassing human review under `automatic_count_pass: count_verified` per Decision 295 F4, R-073, R-253, and new R-256), any flaw in route identity binding, qualification attestation, budget enforcement, or model execution can lead to silent false passes in production.

This document presents a comprehensive attack catalogue formulated prior to implementation (AGENTS.md Decision 130). It details 38 concrete attack vectors grouped across 7 vulnerability classes, proves the fail-closed invariants required to neutralize them, specifies test doubles and property tests, highlights the 5 critical system invariants, and identifies 4 architectural and configuration design flaws (rated P1 to P2) in the Phase 1 specification.

---

## Part 1: Attack Catalogue by Class

```
Summary of Attack Classes:
  1. Identity and Binding (ATK-ID-01 to ATK-ID-08)
  2. Authorization (ATK-AUTH-01 to ATK-AUTH-06)
  3. Negation and Quantity (ATK-QUANT-01 to ATK-QUANT-07)
  4. Unicode and Spelling (ATK-LANG-01 to ATK-LANG-05)
  5. Concurrency and Lifecycle (ATK-CONC-01 to ATK-CONC-04)
  6. Protocol and Platform (ATK-PLAT-01 to ATK-PLAT-04)
  7. Failure Paths (ATK-FAIL-01 to ATK-FAIL-04)
```

---

### Class 1: Identity and Binding

#### ATK-ID-01: VLM Route Parameter Drift & Prompt Fingerprint Bypass
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  A profile configures `route: vlm` and binds a valid passing qualification report `report-vlm.json`. Subsequently, a developer modifies `vision.request_parameters.temperature` (e.g. from `0.0` to `0.7`) or edits the system prompt template for V04 in `prompts/`, but leaves `count_verification.qualification.report_sha256` unchanged.
- **Wrong Result (Naive Implementation):**
  The runtime checks only that `settings.verification.provider_id == report.provider_id` ("qwen") and `model_id == report.model_id`, ignoring request parameters and prompt SHA-256. Production inference runs at temperature 0.7 with altered prompt instructions, yet counts are accepted as qualified, leading to stochastic, uncalibrated count attestations and false passes.
- **Fail-Closed Invariant:**
  **CR2 (Field-by-Field Route Identity Recomputation):** Runtime initialization (`resolve_runtime_settings` via `verified_route`) must reconstruct the exact canonical `route_identity(settings)`—including `ROUTE_VISION_FIELDS`, request parameters (e.g. `stop`, `temperature`), and rendered prompt fingerprints (`_prompt_fingerprint` for "total" and "relative")—and assert `route_differences(stored, current) == ()` and `identity_digest(current) == report.route_sha256`. Any difference must raise `CountQualificationError` and prevent service startup.
- **Test:**
  Unit test modifying each entry in `ROUTE_VISION_FIELDS`, `request_parameters`, and prompt template hashes individually; verify that `verified_route()` raises `CountQualificationError` with the exact differing field name.

#### ATK-ID-02: Claude Primary Route Identity Substitution via Escalation Settings
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  A profile configures `route: claude` with `model_id: claude-haiku-5-5`. The report binds this model ID, runtime revision `anthropic-1.12.1`, protocol `observation_first_v1`, and rendered prompt fingerprints. However, the runtime settings modify `claude.thinking_mode: true` or `claude.max_prompt_bytes: 50000` or change the image downscaling factor in the transport.
- **Wrong Result (Naive Implementation):**
  The identity comparison only checks `model_id` and provider `claude-api`. Claude runs with thinking tokens or altered image resolution (affecting small object counts), but the report from non-thinking, original-resolution Haiku is used to authorize passes.
- **Fail-Closed Invariant:**
  **CR2-Claude (Comprehensive Claude Route Identity):** Claude route identity must include `provider_id`, `model_id`, `CLAUDE_RUNTIME_REVISION`, `protocol`, all transport image-downscale settings, `max_output_tokens`, `thinking_mode`, `thinking_budget_tokens`, `thinking_display`, `effort`, `sampling_temperature`, `max_prompt_bytes`, rendered prompt fingerprints for `claude-api`, and structured output schema digest. Mismatch in any single field aborts with `CountQualificationError`.
- **Test:**
  Test constructing `route_identity` with modified `thinking_mode` or transport image resolution; assert that `verified_route` rejects the bound report with `the report route differs from the configured route: claude.thinking_mode`.

#### ATK-ID-03: SAM Route Hardware & Model Drift (Device/Dtype/Thresholds)
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  A SAM qualification report was produced on an H200 GPU (`device: cuda`, `dtype: bfloat16`, `instance_threshold: 0.5`, `mask_threshold: 0.5`). The profile is loaded on an 8 GB laptop running CPU inference (`device: cpu`, `dtype: float32`) or an external server with `instance_threshold: 0.3`.
- **Wrong Result (Naive Implementation):**
  SAM route identity only checks model repo name (`facebook/sam3`). Bfloat16 CUDA vs float32 CPU numeric divergence and lower segmentation thresholds produce differing mask counts, but the qualification verdict is trusted, causing false count attestations.
- **Fail-Closed Invariant:**
  **CR2-SAM (Hardware and Provenance Binding):** SAM route identity must bind `SamProvenance` (backend, repo, revision, transformers version, device, dtype, tf32), server-reported `instance_threshold` and `mask_threshold`, `attention_backend`, `max_count`, `sam_count_v1`, concept prompt revision `SAM_CONCEPT_EN_V01`, and the concept VLM route identity. At verification time, `response.provenance` must match this identity exactly; otherwise, record `provenance_mismatch` and return UNVERIFIABLE.
- **Test:**
  Mock a SAM response where `device="cpu"` while the bound report specifies `device="cuda"`; verify that `CountRoute.attests()` returns `False` and logs `provenance_mismatch`.

#### ATK-ID-04: Agreement Route Asymmetry & Lineage Collusion
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  A configuration specifies `route: agreement` with `members: [vlm, claude]`. However, the local VLM is configured with an external Claude adapter or a model distilled from Claude with provider lineage `claude` (`provider_lineage_identity == "claude"`).
- **Wrong Result (Naive Implementation):**
  The agreement check verifies that member names are strings `"vlm"` and `"claude"`. Because both members share underlying model lineage, correlated visual counting hallucinations agree, producing an automatic pass without true diverse agreement.
- **Fail-Closed Invariant:**
  **CR7 (Strict Member Lineage & Kind Diversity):** Agreement members must have distinct kinds (`len(set(members)) == 2`), no nested agreement or `none`, and distinct `provider_lineage_identity(member.provider_id)`. Loading an agreement route with shared lineage must raise `ConfigurationError` at schema validation.
- **Test:**
  Test config validation with `members: [claude, vlm]` where `verification.provider_id = "claude-adapter"`; assert `ConfigurationError("agreement members must have distinct provider lineage")`.

#### ATK-ID-05: Report Tampering & Digest Collision (Report / Set Digest Mismatch)
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  An adversary edits `report-sam.json` to change `false_attestations` from 3 to 0 and `passed` from `false` to `true`, keeping the filename the same. The config has `report_sha256` matching the original unedited file, or an attacker updates `report_sha256` in config without re-running the qualification runner.
- **Wrong Result (Naive Implementation):**
  The system loads `report-sam.json` directly from disk without hashing the file contents against `report_sha256`, or trusts the summary block in the JSON without recomputing row verdicts.
- **Fail-Closed Invariant:**
  **CR2 (Cryptographic Report Integrity):** The file at `report_path` must be read as raw bytes, hashed with SHA-256, and verified strictly equal to `qualification.report_sha256`. Furthermore, `load_report` must re-parse all 190 trial rows, recompute every row flag and summary statistic, recalculate the Clopper-Pearson bound and verdict, and assert `report.set_sha256 == qualification.set_sha256`.
- **Test:**
  Mutate one bit in `report-sam.json` while retaining `report_sha256` in YAML; assert `load_report` raises `CountQualificationError("report digest mismatch")`. Mutate `passed: true` in JSON with matching SHA; assert recomputed verdict is `False` and raises `CountQualificationError("the report verdict is failed")`.

#### ATK-ID-06: VLM English Concept Conversion Identity Drift
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  Under `route: sam`, a non-English entity is converted to English via the local VLM. During qualification, the VLM used is Qwen-2.5-VL-7B. In production, the VLM service is updated to Qwen-2.5-VL-3B or its system prompt is modified.
- **Wrong Result (Naive Implementation):**
  SAM's query text comes from the runtime VLM without verifying that the conversion VLM matches the one used during qualification. The new VLM translates "ly" (cups/glasses) to "jars", causing SAM to miss instances, or translates an attribute incorrectly, breaking qualification validity.
- **Fail-Closed Invariant:**
  **CR2-Concept (Translation Identity Binding):** The SAM route identity must include the full identity of the conversion VLM (`provider_id`, `model_id`, `ROUTE_VISION_FIELDS`, request parameters) and prompt revision `SAM_CONCEPT_EN_V01` + prompt SHA-256. At runtime, the concept conversion record must carry this exact identity digest. If the current VLM differs from the report's concept VLM identity, conversion fails closed with `sam_concept_provenance_mismatch`.
- **Test:**
  Run SAM count evaluation with a simulated concept record whose `conversion_vlm_digest` does not match the bound report; assert `CountRoute.attests()` returns `False`.

#### ATK-ID-07: Cross-Route Report Substitution (VLM Report Used for Claude or SAM)
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  A profile sets `count_verification.route: claude`, but configures `report_path: runs/count-verifier/report-vlm.json` (a passing VLM report) and sets `report_sha256` to the VLM report's hash.
- **Wrong Result (Naive Implementation):**
  The report loader checks that the report exists, matches the SHA, and passed. It does not match `report.route.kind` against `count_verification.route`. Claude calls are made in production and attested using the VLM's qualification report.
- **Fail-Closed Invariant:**
  **CR2-Kind (Route Kind Invariant):** `QualifiedCountRoute` must bind `route.kind`. When `count_verification.route == "claude"`, the loaded report must strictly have `report.route.kind == "claude"`. A mismatch between profile route kind and report route kind must fail with `CountQualificationError("report route kind mismatch")`.
- **Test:**
  Configure `route: claude` with a valid `report-E.json` (which has `route.kind == "vlm"`); assert `verified_route()` raises `CountQualificationError`.

#### ATK-ID-08: Stale or Replayed Verification Report Across Model Revisions
- **Class:** Identity and binding
- **Concrete Input or Sequence:**
  The Claude route is qualified on `claude-haiku-5-5` with `CLAUDE_RUNTIME_REVISION: "anthropic-1.12.1"`. The Anthropic SDK is updated in the project venv to `1.13.0` (`CLAUDE_RUNTIME_REVISION: "anthropic-1.13.0"`).
- **Wrong Result (Naive Implementation):**
  The system ignores `CLAUDE_RUNTIME_REVISION` in the identity check. Changes in SDK tokenization, default headers, or output parsing alter inference behavior, yet the stale report continues to authorize passes.
- **Fail-Closed Invariant:**
  **CR2-Revision (Runtime Revision Pinning):** `CLAUDE_RUNTIME_REVISION` is artifact-bound and explicitly compared field-by-field. An SDK revision bump changes the recomputed route identity digest, causing `route_differences` to flag `claude.runtime_revision` and refusing startup until re-qualified.
- **Test:**
  Patch `CLAUDE_RUNTIME_REVISION` to `"anthropic-1.13.0"` in memory; assert `verified_route()` rejects the existing qualification report.

---

### Class 2: Authorization

#### ATK-AUTH-01: Attestation Under `use: qualify_only`
- **Class:** Authorization
- **Concrete Input or Sequence:**
  A developer sets `count_verification.route: sam` and `count_verification.use: qualify_only` in `dev.yaml` so the qualification runner can profile SAM without a bound report. In production, a correction job with a COUNT requirement is submitted under this profile.
- **Wrong Result (Naive Implementation):**
  The candidate coordinator checks that `count_verification.route == "sam"`. It executes the SAM call, receives a valid count matching the requirement, and marks the requirement SATISFIED, allowing the job to pass without a bound report.
- **Fail-Closed Invariant:**
  **CR1 & CR5 (No Attestation Under Qualify-Only):** `CountRoute.attests()` must unconditionally return `False` if `count_verification.use != "attest"`. When `use == "qualify_only"`, no automatic count pass is permitted; the job must exit via `G17` (placement final count required) or terminate with `completed_unverified`, reason `count_route_unqualified`.
- **Test:**
  Create a candidate result with an exact matching count observation under `use: qualify_only`; call `candidate_coordinator._count_attested()` and assert it returns `False`.

#### ATK-AUTH-02: Attestation for Unqualified Claim Language (317(2))
- **Class:** Authorization
- **Concrete Input or Sequence:**
  The qualification report `report-sam.json` was run on the 60-case set, which contains trials in 6 languages (`en`, `vi`, `fr`, `es`, `de`, `ja`). A production user submits a prompt in Indonesian (`id`), Russian (`ru`), or Thai (`th`) (valid languages in `count_claims.CLAIM_LANGUAGES`): e.g., `"tambahkan dua cangkir lagi"`. The count matches.
- **Wrong Result (Naive Implementation):**
  The coordinator checks that the report passed and that the count number matches. It does not check the language of the claim, attesting a count in an untested language where the grammar parser or VLM translation may have unmeasured failure modes.
- **Fail-Closed Invariant:**
  **CR2-Lang (Language Scope Allowlist):** `CountRoute.attests()` must verify that every language in `language(claim)` is explicitly present in the report's `summary.languages` set. If `language(claim) - report.languages != set()`, attestation is strictly refused and the requirement status remains `completed_unverified` with reason `count_language_unqualified`.
- **Test:**
  Pass a claim in Indonesian (`id`) to `CountRoute.attests()` using a report containing only `{en, vi, fr, es, de, ja}`; assert it returns `False` and sets reason `count_language_unqualified`.

#### ATK-AUTH-03: Primary Claude Route Budget Exhaustion & Fallback Evasion
- **Class:** Authorization
- **Concrete Input or Sequence:**
  A job has 4 candidates, each with 1 COUNT requirement. Config has `claude.max_calls_per_job: 3`. Candidates 1, 2, and 3 consume the 3 calls. Candidate 4 arrives. Alternatively, the daily ceiling of 25 calls is reached, or the monthly USD budget is exhausted.
- **Wrong Result (Naive Implementation):**
  On budget exhaustion, the system falls back to the local VLM count or ignores the missing count and passes candidate 4 based on other criteria, or waits indefinitely.
- **Fail-Closed Invariant:**
  **CR5 & CR6 (Fail-Closed on Budget Exhaustion):** Any Claude ledger budget refusal (per-job, rolling 24h day ceiling, monthly USD limit, or error stop) must immediately record `status: budget_refused` on the count record. A `budget_refused` record can NEVER satisfy a requirement. The candidate verdict must become `completed_unverified` with reason `count_route_claude_budget_refused`. It must never fall back to an unlabelled or unqualified verifier, and must never hang.
- **Test:**
  Mock the Claude ledger to return `LedgerReservationDenied("day_ceiling_exhausted")`; verify that the candidate evaluation returns `completed_unverified` with reason `count_route_claude_budget_refused` and zero network calls are dispatched.

#### ATK-AUTH-04: Enforcement Relaxation in Generation Acceptance (`verifier_status`)
- **Class:** Authorization
- **Concrete Input or Sequence:**
  A profile configures `count_verification.enforcement.generation: verifier_status` (per Decision 317(1)). A text-to-image generation job has a prompt `"a kitchen table with 4 chairs"`. The candidate image has 2 chairs. The local unqualified VLM returns `RequirementStatus.SATISFIED` on the COUNT row.
- **Wrong Result (Naive Implementation):**
  The generation acceptance coordinator accepts the unqualified VLM's `SATISFIED` status and marks the candidate as `passed_automated_checks`, hiding the fact that the pass did not go through a qualified count route.
- **Fail-Closed Invariant:**
  **CR1-Audit (Truthful Audit Logging of Unqualified Passes):** While Decision 317(1) permits `verifier_status` as an explicit experimental override, any pass granted without an attesting qualified route MUST record `count_basis: verifier_status_unqualified` in the candidate verdict and technical report. Furthermore, under default `enforcement.generation: qualified_route`, a COUNT row can ONLY be satisfied if `CountRoute.attests()` returns `True`.
- **Test:**
  Run `judge_candidate` under `enforcement.generation: verifier_status` with a VLM SATISFIED report; assert candidate passes but verdict metadata explicitly contains `count_basis="verifier_status_unqualified"`. Run under `qualified_route` without a bound report; assert candidate is rejected as `completed_unverified`.

#### ATK-AUTH-05: Editor-Placed ADD Count Route Bypass via Result Gate
- **Class:** Authorization
- **Concrete Input or Sequence:**
  An editor-placed ADD job adds 3 apples. In `candidate_coordinator.py:948`, `_editor_placed_counts(job_id, result)` evaluates to `True` because `decision.editor_placed_policy is not None` and `technical.editor_placed is True`. The profile has `enforcement.editor_placed_add: qualified_route`.
- **Wrong Result (Naive Implementation):**
  The code retains `gate_counted = automatic_exits and self._editor_placed_counts(job_id, result)` before checking `self._count_attested`. Because `gate_counted` is `True`, `_count_attested` is bypassed entirely, and the job passes automatically on an unqualified VLM's say-so inside the result gate.
- **Fail-Closed Invariant:**
  **CR1-EditorPlaced (Unified Route Enforcement):** When `enforcement.editor_placed_add == "qualified_route"`, `_editor_placed_counts` must not bypass `_count_attested`. Instead, every COUNT requirement inside an editor-placed ADD must be explicitly validated by `CountRoute.attests(record, requirement)`. If the route is unqualified or does not attest, the job must not pass automatically.
- **Test:**
  Submit an editor-placed ADD result where the VLM marked SATISFIED, but `count_verification.route` is `none` or `qualify_only`. Assert that `coordinator` does not grant an automatic exit and routes to manual review (`G17`).

#### ATK-AUTH-06: `route: none` Silently Passing Count Requirements
- **Class:** Authorization
- **Concrete Input or Sequence:**
  A profile sets `count_verification.route: none`. A correction job contains 1 ENTITY requirement and 1 COUNT requirement ("add 2 lamps"). The editor successfully places 2 lamps, and the visual verifier marks all items SATISFIED.
- **Wrong Result (Naive Implementation):**
  Under `route: none`, count checks are skipped, meaning no count check returns `VIOLATED`. The coordinator sees all checks satisfied and grants an automatic pass (`PASSED_AUTOMATED_CHECKS`).
- **Fail-Closed Invariant:**
  **CR5 (Route None Never Passes Count Jobs):** Per Decision 316(2), `route: none` skips count checks, but any job that contains at least one COUNT requirement (or T2 removal) MUST terminate as `completed_unverified` with reason `count_route_none`. It can NEVER pass automatically.
- **Test:**
  Submit a job with a COUNT requirement under `route: none`; assert that even if all visual checks are SATISFIED, the final job status is `completed_unverified` with `reason="count_route_none"`.

---

### Class 3: Negation and Quantity

#### ATK-QUANT-01: Zero Count & Absent Entity Attestation
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  A prompt asks for `"3 cups on the counter"`. The generated image shows an empty counter with 0 cups. SAM queries for `"cup"` and returns `status: not_detected` (clean count 0).
- **Wrong Result (Naive Implementation):**
  The application treats `0` as an answered integer. In a flawed equality or range check, 0 is compared against the expected total or evaluated as "not violating" an upper bound, or in a removal scenario treats 0 remaining as valid when "at least one left" was required.
- **Fail-Closed Invariant:**
  **CR3 & CR2 (No Attestation of Zero for Total Claims):** Total count claims are strictly `1..999`. A count observation of `0` or `not_detected` can NEVER match a total claim. It must evaluate to `RequirementStatus.VIOLATED` (or `UNVERIFIABLE`), which triggers count reseed in generation or fails the correction candidate gate.
- **Test:**
  Pass `observed=0` with `expected=3` to `attested_match()`; assert it returns `False`. Pass `observed=0` to `QualifiedCountRoute.admits()`; assert it returns `False` (requires `1 <= observed <= max_count`).

#### ATK-QUANT-02: SAM Cap-Plus-One Truncation & False Positive Detection
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  Profile sets `sam.max_count: 5`. The image actually contains 6 apples. The requirement is `"5 apples"`. SAM is called with `max_candidates = max_count + 1 = 6`. SAM detects all 6.
- **Wrong Result (Naive Implementation):**
  If SAM were called with `max_candidates = max_count = 5`, SAM would truncate the results and return 5 candidates, causing a false exact match!
  Or, when called with 6, a naive implementation checks `len(ids) >= 5` and marks it satisfied.
- **Fail-Closed Invariant:**
  **CR-SAM-Cap (Strict Cap-Plus-One Sentinel):** SAM must always be invoked with `max_candidates = max_count + 1`. If SAM returns `len(candidates) > max_count`, the status must be strictly mapped to `over_limit`. An `over_limit` status yields no count reading (`count = None`), cannot attest, and marks the row `UNVERIFIABLE`.
- **Test:**
  Simulate SAM returning 6 candidates when `max_count=5`; assert the count source record has `status="over_limit"` and `count=None`, and `CountRoute.attests()` returns `False`.

#### ATK-QUANT-03: Off-By-One Boundary Attestation
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  Requirement states `"exact 4 chairs"`. Verifier returns `observed = 3` or `observed = 5`.
- **Wrong Result (Naive Implementation):**
  A lenient comparator or heuristic allows +/- 1 tolerance for "close enough" counts in automatic review.
- **Fail-Closed Invariant:**
  **CR3 (Exact Integer Matching):** Attestation requires strict equality between the application-parsed total from the stored plan text (`attested_total`) and the verified route's typed count observation (`observed`). Tolerances, ranges, or soft bounds are strictly prohibited.
- **Test:**
  Property-based test (Hypothesis): For all integers `N in 1..32` and `delta in [-5, 5] \ {0}`, assert `attested_match(f"exactly {N} cups", CountObservation(observed=N+delta), ...)` is strictly `False`.

#### ATK-QUANT-04: Large Count Integer Overflow & Parameter Clamping
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  A malicious or unvalidated profile configures `count_verification.sam.max_count: 1000`. The code calculates `cap = min(max_count + 1, _SAM_QUERY_CANDIDATE_MAX)`. Note that `SamQuery` has `max_candidates: Field(le=128)`.
- **Wrong Result (Naive Implementation):**
  `max_count: 1000` is accepted by config. When creating `SamQuery(max_candidates=1001)`, Pydantic raises a `ValidationError` at runtime during query execution, crashing the worker or recording a generic `sam_failed` instead of rejecting invalid configuration at load.
- **Fail-Closed Invariant:**
  **CR-Config-Bound (Validated Config Ranges):** `count_verification.sam.max_count` must be validated with `Field(ge=1, le=127)` so that `max_count + 1 <= 128` is guaranteed. `CountVerificationSettings` must reject any `max_count > 127` at profile load time.
- **Test:**
  Validate `CountVerificationSettings(sam={"max_count": 128})`; assert `ValidationError` is raised on `max_count`.

#### ATK-QUANT-05: Relative Claim Delta Sign Inversion ("add" vs "remove")
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  Requirement: `"remove two mugs"`. Plan binding indicates a removal (`k = 2`). Source count $M = 3$. Candidate count $N = 5$ (the model added 2 instead of removing 2).
- **Wrong Result (Naive Implementation):**
  The relative attestation checks `abs(N - M) == k` without respecting the sign of the change, falsely passing an addition when a removal was mandated.
- **Fail-Closed Invariant:**
  **CR2a & CR3 (Signed Relative Arithmetic):** For an ADD relative claim, $N$ must equal $M + k$. For a T2 removal, $N$ must equal $M - k$, with the invariant $N \ge 1$ ("at least one left", Decision 302c). Any deviation fails attestation.
- **Test:**
  Test `removal_attested` with $M=3, k=2, N=5$; assert `False`. Test with $M=2, k=2, N=0$; assert `False` (violates "at least one left").

#### ATK-QUANT-06: Method A vs Method B Source Counter Collusion
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  A profile configures `route: sam` and `relative_count.source_counter: sam` (using SAM to count both source and candidate), or `route: agreement` with `members: [sam, claude]` and `source_counter: claude`.
- **Wrong Result (Naive Implementation):**
  The system allows the same model/route to act as both the verifier of the candidate and the independent source counter, creating correlated measurement errors (e.g., SAM consistently mis-segmenting an object count on both images).
- **Fail-Closed Invariant:**
  **CR2a (Source Counter Independence):** `relative_count.source_counter` must be strictly distinct from `route` and from every member of `agreement.members`. A profile violating this must be rejected at config validation time.
- **Test:**
  Validate config with `route: sam` and `source_counter: sam`; assert `ValueError("relative_count.source_counter cannot be the same as route")`.

#### ATK-QUANT-07: Method A Selected Under Relative Claims
- **Class:** Negation and quantity
- **Concrete Input or Sequence:**
  Profile sets `relative_count.method: unverified` (Method A). A correction edit specifies a relative COUNT requirement ("add two more mugs"). The verifier returns a clean candidate count and clean source count matching $+2$.
- **Wrong Result (Naive Implementation):**
  The coordinator checks that candidate count matches $M + 2$ and marks the requirement SATISFIED.
- **Fail-Closed Invariant:**
  **CR2a (Method A Never Attests):** Under `relative_count.method: unverified`, relative count requirements must unconditionally terminate as `UNVERIFIABLE`. Only `cross_check` (Method B) with an independent source counter can attest.
- **Test:**
  Evaluate a relative count match under `method: unverified`; assert `relative_attested()` returns `False`.

---

### Class 4: Unicode and Spelling

#### ATK-LANG-01: Non-English Entity Text Injection to SAM (Bypassing Translation)
- **Class:** Unicode and spelling
- **Concrete Input or Sequence:**
  A Vietnamese prompt contains the requirement `"3 cái cốc trên bàn"`. Entity text in plan is `"cái cốc"`. A naive implementation passes `"cái cốc"` directly to SAM 3's `SamQuery(text="cái cốc")`.
- **Wrong Result (Naive Implementation):**
  SAM 3 uses CLIP tokenizer (32 tokens), trained predominantly on English concepts. Passing Vietnamese diacritics directly causes tokenizer out-of-vocabulary fallback or poor prompt embedding alignment, leading to random mask segmentations (either 0 or wrong objects), degrading qualification validity.
- **Fail-Closed Invariant:**
  **CR-VLM-En (Mandatory English Conversion for Non-English Claims):** Per Decision 316(5), if `language(claim) != {"en"}`, the ENTITY text must be converted to an English noun phrase by the configured VLM using prompt `SAM_CONCEPT_EN_V01`. Direct submission of non-English entity text to SAM is strictly prohibited.
- **Test:**
  Pass `entity="cái cốc"` with `language="vi"` to SAM route without prior VLM conversion; assert an exception is raised or conversion is enforced.

#### ATK-LANG-02: VLM Hallucinatory or Number-Biased Translation
- **Class:** Unicode and spelling
- **Concrete Input or Sequence:**
  In response to `SAM_CONCEPT_EN_V01` for `"3 cái ly vỡ"`, the VLM returns:
  `{"english_noun_phrase": "three broken glasses"}` or `{"english_noun_phrase": "there are cups"}`.
- **Wrong Result (Naive Implementation):**
  The text `"three broken glasses"` is passed to SAM. Because the text prompt contains the numeral word `"three"`, SAM's attention maps are biased by the number, corrupting instance segmentation.
- **Fail-Closed Invariant:**
  **CR-Concept-Val (Strict English Concept Validation):** The converted phrase must pass strict application-side validation:
  1. NFKC normalization + casefold.
  2. 1 to 5 ASCII-letter tokens (hyphens permitted).
  3. Maximum 64 characters.
  4. Zero digits (`0-9`).
  5. Zero number words recognized by the count grammar (`one`, `two`, `three`, etc.).
  6. Must not be function words only.
  Failure in any rule marks the concept as `sam_concept_phrase_refused`, producing no query and rendering the row UNVERIFIABLE.
- **Test:**
  Test validation logic with `"three broken glasses"`, `"cups 2"`, `"the and of"`, `"một hai ba"`; assert all are rejected and raise `sam_concept_phrase_refused`.

#### ATK-LANG-03: CLIP Tokenizer 32-Token Truncation on Complex Attribute Phrases
- **Class:** Unicode and spelling
- **Concrete Input or Sequence:**
  A prompt contains a very long attribute phrase: e.g., `"vintage handcrafted ceramic porcelain coffee mugs with intricate floral patterns and gold leaf rims"`. The VLM translates this into an English phrase with 35 tokens.
- **Wrong Result (Naive Implementation):**
  The phrase is passed to SAM. The CLIP tokenizer silently truncates the tokens at 32. The noun `"mugs"` at the end is truncated away, leaving only adjectives (`"vintage handcrafted ceramic..."`). SAM segments arbitrary textures instead of the entity.
- **Fail-Closed Invariant:**
  **CR-Token-Bound (Token Length Guard):** The English concept validation must enforce maximum 5 words / 64 characters, well below the CLIP 32-token limit. Any phrase exceeding 5 words or 64 characters is rejected with `sam_concept_phrase_refused`.
- **Test:**
  Pass a 10-word noun phrase to concept validator; assert it is rejected.

#### ATK-LANG-04: Unicode Normalization Mismatch in Entity Text Comparison
- **Class:** Unicode and spelling
- **Concrete Input or Sequence:**
  The plan stores entity text in NFD (decomposed Unicode: `e` + combining acute `\u0301`). The verifier or conversion output produces NFC (composed `\u00e9`).
- **Wrong Result (Naive Implementation):**
  Direct Python string equality `a == b` fails, causing valid entity bindings to be treated as unbound, or vice versa, causing cache key misses and redundant external calls.
- **Fail-Closed Invariant:**
  **CR-Unicode (NFKC Canonical Folding):** All entity texts, claim texts, and concept phrases must be normalized with `unicodedata.normalize("NFKC", text).casefold()` prior to comparison, hashing, or cache lookups (matching `count_source.folded`).
- **Test:**
  Assert `folded("caf\u00e9") == folded("cafe\u0301")`.

#### ATK-LANG-05: Non-English Claims with Multi-Language Grammar Overlap
- **Class:** Unicode and spelling
- **Concrete Input or Sequence:**
  A requirement text written in a language outside the qualification report (e.g., German `"4 Tassen"`) contains words that match the English grammar reader (e.g. if the grammar treated `"4"` as an English numeral).
- **Wrong Result (Naive Implementation):**
  The grammar assigns `language = {"en"}`, skipping VLM translation and passing `"Tassen"` directly to SAM as English, or improperly authorizing an unqualified language under CR2.
- **Fail-Closed Invariant:**
  **CR-Lang-Reader (Closed Multilingual Grammar Set):** `language(claim)` must return the exact set of languages whose closed grammatical rules parse the requirement. If multiple languages match, or if any language is not in the qualified report, VLM translation must be triggered (for SAM) and attestation must be refused (under CR2-Lang).
- **Test:**
  Pass `"4 Tassen"` to `language(claim)`; verify it identifies `de` in the set, and refuses direct `verbatim_en` usage.

---

### Class 5: Concurrency and Lifecycle

#### ATK-CONC-01: Race Conditions on Claude Ledger Reservations Under Concurrency
- **Class:** Concurrency and lifecycle
- **Concrete Input or Sequence:**
  Two generation jobs or candidate verification tasks run concurrently. Both read remaining daily budget as 1 call. Both call `reserve()` simultaneously on the Claude ledger.
- **Wrong Result (Naive Implementation):**
  Due to non-atomic check-then-act, both reservations succeed, causing 2 calls to be dispatched. The total calls in the 24h window reach 26, exceeding the user's hard ceiling of 25 (Decision 296a).
- **Fail-Closed Invariant:**
  **CR-Ledger-Atomic (Atomic Durable Ledger Reservations):** The Claude ledger must use SQLite transactional locking (`EXCLUSIVE` or `IMMEDIATE` transaction with `SqlitePolicy`) so that checking day/job caps and inserting the reservation ticket is atomic. If the limit would be exceeded, `reserve()` must fail closed immediately.
- **Test:**
  Concurrency stress test: Launch 10 concurrent async tasks attempting to reserve the last remaining Claude call; assert exactly 1 succeeds and 9 fail with `LedgerReservationDenied`.

#### ATK-CONC-02: GPU Memory Exhaustion on 8 GB Host (VLM + SAM Co-residence)
- **Class:** Concurrency and lifecycle
- **Concrete Input or Sequence:**
  On the 8 GB laptop host, a verification task invokes the local VLM to translate an entity. Before the VLM process/weights are completely unloaded and VRAM released, the SAM 3 worker is started to segment the candidate image.
- **Wrong Result (Naive Implementation):**
  Both models attempt to reside in VRAM simultaneously. The PyTorch CUDA allocator crashes with `torch.cuda.OutOfMemoryError`, terminating the service ungracefully.
- **Fail-Closed Invariant:**
  **CR-Lifecycle-Lease (Strict Mutual Exclusion of Heavy Models):** On single-GPU / 8 GB profiles, the system must enforce strict lifecycle sequencing:
  1. Local VLM loads, performs concept conversion, and is explicitly unloaded/drained.
  2. Device memory is synchronized and garbage collected.
  3. SAM 3 is loaded only after VRAM is fully released.
  4. SAM worker unloads on idle.
  The runner and worker pools must enforce mutual exclusion via a host-local GPU lease.
- **Test:**
  Unit test asserting that SAM worker initialization raises an exception if the VLM worker holds an active GPU lease.

#### ATK-CONC-03: Partial Qualification Run Budget Drain & Ghost Reports
- **Class:** Concurrency and lifecycle
- **Concrete Input or Sequence:**
  The qualification runner starts a 190-trial Claude qualification run with a day ceiling of 200. At trial 150, the runner encounters an unhandled exception or network timeout.
- **Wrong Result (Naive Implementation):**
  The runner leaves 150 paid calls recorded in the ledger. It writes a partial report file or aborts without recording the failure, leaving the user with depleted budget and no valid report.
- **Fail-Closed Invariant:**
  **CR-Qual-Atomic (All-or-Nothing Qualification):** A qualification report is only valid and serialized if ALL 190 trials complete. Any failure during execution must abort the run without writing a report file. Prior to the first call, the runner must verify that the available day ceiling and USD balance are sufficient for all 190 trials.
- **Test:**
  Mock an error at trial 50 of qualification; assert no report file is created in `runs/`, and the runner returns a non-zero exit code.

#### ATK-CONC-04: Subprocess & Task Leakage on Cancellation
- **Class:** Concurrency and lifecycle
- **Concrete Input or Sequence:**
  A client cancels a running verification request while SAM or the VLM is midway through inference.
- **Wrong Result (Naive Implementation):**
  Background threads or sub-processes continue computing, holding the GPU lease and blocking subsequent jobs until they time out.
- **Fail-Closed Invariant:**
  **CR-Lifecycle-Cancel (Clean Cancellation):** All async calls must propagate cancellation, release GPU leases immediately, and close open handles.
- **Test:**
  Issue an `asyncio.CancelledError` to a running SAM segmentation call; assert the GPU lease is immediately released.

---

### Class 6: Protocol and Platform

#### ATK-PLAT-01: Windows vs Linux Path Normalization & Report Path Escape
- **Class:** Protocol and platform
- **Concrete Input or Sequence:**
  A profile authored on Windows specifies `report_path: "runs\\count-verifier\\report-sam.json"`, or an attacker attempts directory traversal: `report_path: "runs/../../etc/passwd"`.
- **Wrong Result (Naive Implementation):**
  Direct string path joining or unnormalized OS path comparisons cause `verified_route` to fail on Linux (due to backslashes) or allow traversal outside the project root.
- **Fail-Closed Invariant:**
  **CR-Path-Containment (Normalized ProjectPaths Containment):** All report and image paths must be resolved strictly using `ProjectPaths.resolve()` with `approved_directories=REPORT_DIRECTORIES`, enforcing pure POSIX forward slashes in wire manifests and asserting containment strictly within `<project_root>`.
- **Test:**
  Test resolving paths with `..` and mixed separators; assert `ProjectPathError` is raised for traversal attempts and backslashes are normalized.

#### ATK-PLAT-02: SAM Wire Protocol Version Mismatch (0.1 vs 0.2 Threshold Omission)
- **Class:** Protocol and platform
- **Concrete Input or Sequence:**
  A client configured with SAM route connects to an older SAM microservice running wire protocol `0.1` where `instance_threshold` and `mask_threshold` are not returned in `SamProvenance`.
- **Wrong Result (Naive Implementation):**
  The client fills missing thresholds with defaults (`0.5`) or `None`, allowing unverified server thresholds to be used for attestation.
- **Fail-Closed Invariant:**
  **CR-Wire-Version (Strict Wire Schema Enforcement):** SAM route attestation requires wire protocol `0.2`. Any `SamResponse` missing explicit `instance_threshold` and `mask_threshold` must trigger `provenance_mismatch` and be rejected.
- **Test:**
  Simulate a `SamResponse` with `SamProvenance` wire version `0.1`; assert client flags `provenance_mismatch`.

#### ATK-PLAT-03: Primary Claude Route Trigger/Role Mislabeling
- **Class:** Protocol and platform
- **Concrete Input or Sequence:**
  A developer dispatches a primary Claude count request using trigger `per_request` or `failure_rate_window` (the Decision 236 escalation triggers) instead of `primary_count_route`, or role `verification` instead of `count`.
- **Wrong Result (Naive Implementation):**
  The Claude escalation transport accepts the call, but downstream acceptance fails with `verification_claude_unlabelled` or corrupts the Decision 242 escalation window statistics.
- **Fail-Closed Invariant:**
  **CR6 (Strict Trigger & Role Schema Pairing):** Primary Claude count calls must strictly use trigger `primary_count_route` and ledger role `count`. `ClaudeEscalationController.complete` must admit role `count` ONLY with trigger `primary_count_route`, and trigger `primary_count_route` ONLY for role `count`. Any unlabelled or cross-labelled call must raise `GenerationAcceptanceError("verification_claude_unlabelled")`.
- **Test:**
  Attempt to dispatch a primary count request with role `verification`; assert `ValueError("primary count route requires role 'count' and trigger 'primary_count_route'")`.

#### ATK-PLAT-04: Float Threshold IEEE 754 Representation Mismatch in Digest
- **Class:** Protocol and platform
- **Concrete Input or Sequence:**
  A SAM threshold in config is `0.5`. On one platform it serializes to JSON as `0.5`, on another as `0.5000000000000000`.
- **Wrong Result (Naive Implementation):**
  Canonical JSON string mismatch breaks the `route_sha256` identity digest across platforms.
- **Fail-Closed Invariant:**
  **CR-Float-Canon (Canonical Float Serialization):** All floating-point fields in route identity must be formatted via strict canonical JSON serialization (e.g., using `round(val, 6)` or strict Pydantic float formatting) before hashing.
- **Test:**
  Assert `identity_digest` produces the exact same hash across platforms with differing float string representations.

---

### Class 7: Failure Paths

#### ATK-FAIL-01: VLM English Concept Conversion Failure / Timeout
- **Class:** Failure paths
- **Concrete Input or Sequence:**
  During candidate count verification under `route: sam`, the local VLM times out or returns malformed JSON (e.g. HTTP 504 or truncated output).
- **Wrong Result (Naive Implementation):**
  The exception is caught and the system defaults to using the raw foreign entity text or skips the count requirement, allowing the candidate to pass.
- **Fail-Closed Invariant:**
  **CR5 (Fail-Closed on Conversion Error):** Any VLM failure, timeout, schema error, or refusal during concept conversion must immediately set count status to `UNVERIFIABLE` with specific code (`sam_concept_vlm_failed`, `sam_concept_reply_invalid`, etc.). A candidate with an unverifiable count row can NEVER pass.
- **Test:**
  Mock VLM conversion returning timeout; assert candidate evaluation produces `completed_unverified` with reason `sam_concept_vlm_failed`.

#### ATK-FAIL-02: SAM Segmentation Execution Crash or Deadlock
- **Class:** Failure paths
- **Concrete Input or Sequence:**
  The SAM inference server encounters an internal error (e.g., CUDA assert failure) or drops the HTTP connection.
- **Wrong Result (Naive Implementation):**
  The client hangs indefinitely waiting for a socket response, blocking the entire pipeline.
- **Fail-Closed Invariant:**
  **CR5-Timeout (Bounded Deadlines on All External Calls):** All SAM calls must have hard deadlines (`timeout_seconds`, max 60s). On timeout or connection drop, the executor must catch the error, return `status: "sam_failed"`, and terminate the count check as UNVERIFIABLE without hanging.
- **Test:**
  Mock SAM server hanging; assert client aborts after `timeout_seconds` and returns `sam_failed`.

#### ATK-FAIL-03: Agreement Route Disagreement Between Members
- **Class:** Failure paths
- **Concrete Input or Sequence:**
  Configured `route: agreement` with members `[sam, claude]`. For a candidate image, SAM detects 3 cups, while Claude counts 4 cups. The required total is 3.
- **Wrong Result (Naive Implementation):**
  The system trusts SAM because it is local/exact, or accepts the majority/partial match, marking the requirement SATISFIED.
- **Fail-Closed Invariant:**
  **CR7 (Strict Agreement Conjunction):** Agreement requires that BOTH members produce clean typed readings that are EQUAL to each other AND EQUAL to the required total. Any disagreement immediately sets status to `UNVERIFIABLE` with reason `count_route_disagreement`.
- **Test:**
  Submit SAM=3, Claude=4, Expected=3 to agreement route; assert `CountRoute.attests()` returns `False` and reason is `count_route_disagreement`.

#### ATK-FAIL-04: Retained Candidate Byte Hash Mismatch Post-Verification
- **Class:** Failure paths
- **Concrete Input or Sequence:**
  The candidate coordinator receives a visual report where the count check passed. However, the candidate image was modified in memory or re-encoded after verification, changing its SHA-256 digest.
- **Wrong Result (Naive Implementation):**
  The coordinator trusts the count verification report without validating that `provenance.candidate_sha256 == hashlib.sha256(candidate.bytes).hexdigest()`.
- **Fail-Closed Invariant:**
  **CR4 (Cryptographic Candidate Byte Binding):** The candidate byte digest must equal `provenance.candidate_sha256`, `descriptor.sha256`, and `expected_sha256`. Any mismatch must raise `GenerationAcceptanceError("candidate_bytes_changed")` or `verification_binding_mismatch`.
- **Test:**
  Alter 1 byte in the candidate image after verification; assert coordinator raises `GenerationAcceptanceError("verification_binding_mismatch")`.

---

## Part 2: The 5 Most Important System Invariants

1. **INVARIANT 1: The Single Qualified Attestation Gate (CR1 / CR2)**
   *Definition:* The ONLY mechanism in the entire codebase that may set a COUNT requirement to `SATISFIED` for an automatic pass is `CountRoute.attests(record, requirement)`. This function returns `True` if and only if:
   - `count_verification.use == "attest"`.
   - A passing qualification report is loaded whose `report_sha256` and `set_sha256` match config.
   - The route identity recomputed field-by-field from running settings matches the report's `route_sha256` digest exactly.
   - Every language in `language(claim)` is in the report's language set.
   - The call provenance matches the route identity.
   - The verified count is a clean typed integer with $1 \le \text{observed} \le \text{max\_count}$.
   - The observed count matches the application-parsed total from stored plan text.

2. **INVARIANT 2: Application Total Primacy & Reply Refusal Only (CR3 / I1)**
   *Definition:* The target count number is strictly parsed by the application from the stored requirement text using the Decision-278 closed grammar bound to the ENTITY ID (I1/I3). The model's returned count number can ONLY refuse the requirement (if mismatched); it can NEVER define or alter the target number.

3. **INVARIANT 3: Cryptographic Full-Chain Provenance Binding (CR4)**
   *Definition:* Every count record must bind `job_id`, `candidate_sha256`, `source_sha256` (for relative), `requirement_id`, `entity_text`, `route_digest`, and the raw `response_sha256`. A duplicate record, missing record, or hash mismatch is an immediate hard refusal.

4. **INVARIANT 4: Strict Failure-Closed Demotion to Unverified (CR5)**
   *Definition:* Any route exception, timeout, budget exhaustion (per-job, day ceiling, USD limit), VLM translation failure, `over_limit` truncation, member disagreement, or `route: none` must result in `completed_unverified`. An unverified count row can NEVER be converted into a pass, and can NEVER hang waiting for human intervention or retries.

5. **INVARIANT 5: Ledger-Budgeted Labelled Cloud Execution (CR6)**
   *Definition:* Cloud Claude count calls exist ONLY with label `primary_count_route`, ledger role `count`, an approved and priced model ID, and an atomic ledger reservation made BEFORE dispatch. Any unlabelled or mislabelled Claude evidence raises a fatal security exception (`verification_claude_unlabelled`).

---

## Part 3: Design Flaws Identified in Phase 1 Specification

### Flaw 1: Agreement Route Independence Compromised by Shared VLM Translation (Severity: P1)
- **Location:** `notes/TASK_AND_DESIGN.md` Section 2, Section 4a, and PM Resolution Q-N4.
- **Flaw Description:**
  In `route: agreement` with `members: [sam, vlm]`, when processing non-English claims (e.g. Vietnamese, French, German), SAM's input entity query is translated into English by the *same* local VLM that performs member verification.
  If the VLM hallucinates or mistranslates the entity (e.g., translating `"cốc vỡ"` [broken cup] into `"cốc"` [cup], or translating an entity to an incorrect semantic class), the VLM may count based on that distorted concept, and SAM will segment based on the exact same distorted concept. The two members are **not independent** on non-English inputs; they share a common point of failure.
- **Impact:**
  False agreement between SAM and VLM on mistranslated non-English claims, defeating the entire purpose of dual-route agreement verification.
- **Recommended Fix:**
  Require that for `route: agreement`, the members must be `[sam, claude]` or `[vlm, claude]` where translation is either independent or handled by Claude; or, if `[sam, vlm]` is retained, explicitly document the shared dependency in the qualification report and restrict `sam+vlm` agreement attestation to English-only claims unless an independent translation route is provided.

---

### Flaw 2: Editor-Placed ADD Bypassing Qualified Route Under Result Gate (Severity: P1)
- **Location:** `notes/TASK_AND_DESIGN.md` Section 0 (Fact F4), Section 7, Section 8 (CR1), and `files/src__image_correction__candidate_coordinator.py:948-957`.
- **Flaw Description:**
  In the current code:
  ```python
  gate_counted = automatic_exits and self._editor_placed_counts(job_id, result)
  count_attested = (
      automatic_exits
      and not gate_counted
      and self._requires_final_count(...)
      and self._count_attested(...)
  )
  gate_counted = gate_counted or count_attested
  ```
  `_editor_placed_counts` currently checks ONLY `decision.editor_placed_policy is not None` and `technical.editor_placed`. If true, `_count_attested` is bypassed. In the result gate, the VLM's visual check merely needs `status == RequirementStatus.SATISFIED`. But Fact F12 proves that Qwen 3.5-2B had **exact count 0/85** on the evaluation set—it blindly outputs SATISFIED.
  While the design introduces `enforcement.editor_placed_add: qualified_route | verifier_status` (Decision 317(1)), if the coordinator logic is not restructured, `_editor_placed_counts` will continue to short-circuit `_count_attested`, allowing editor-placed ADD jobs to pass on unqualified VLM outputs.
- **Impact:**
  Editor-placed ADD jobs automatically pass with incorrect counts because the result gate trusts the unqualified VLM.
- **Recommended Fix:**
  In `candidate_coordinator.py`, ensure that when `enforcement.editor_placed_add == "qualified_route"`, `_editor_placed_counts` delegates strictly to `_count_attested`, ensuring that every COUNT row in an editor-placed ADD passes through `CountRoute.attests()`.

---

### Flaw 3: Language Scope Grammar Identification Ambiguity (Severity: P2)
- **Location:** `notes/TASK_AND_DESIGN.md` Section 4a (line 159), Research Evidence row 3.
- **Flaw Description:**
  The design specifies: *"any route attests a claim only when every language in `language(claim)` has at least one trial in the passing report (6 of 13 today: en vi fr es de ja)."*
  However, Research Evidence row 3 states: *"phase 2: confirm the reader can return the languages that read a claim."* Currently, `count_claims.read_claim` does not return the language set that matched, and several language grammars in `count_claims.py` share numeral formats or loanwords. If a prompt in an unqualified language (e.g. Indonesian `id`) parses under English rules, `language(claim)` would return `{"en"}`, erroneously authorizing attestation for an unqualified language. Conversely, if an English claim triggers a rule in an unqualified language, it is falsely blocked.
- **Impact:**
  Bypass of the Decision 317(2) language qualification boundary or unexpected denial of service on valid English prompts.
- **Recommended Fix:**
  Before Phase 2 implementation, implement an explicit `claim_languages(text: str) -> frozenset[str]` function that executes each language's parser independently, and test it against all 13 supported languages. If an entity or claim matches an unqualified language, fail closed.

---

### Flaw 4: Qualification Runner Concurrency Day-Ceiling Exhaustion Risk (Severity: P2)
- **Location:** `notes/TASK_AND_DESIGN.md` Section 6 (line 175).
- **Flaw Description:**
  The qualification runner runs 190 trials for Claude with a day ceiling profile of 200. The runner checks that `remaining_day_ceiling >= 190` before starting. However, if `concurrency > 1` is used, or if any background service or external test executes a single Claude call during the qualification run, the remaining budget drops to 189 while trials are in flight. Trial 190 then hits the day ceiling, receives `budget_refused`, and fails.
  Because Decision 309 dictates that any failed call fails the qualification run, the entire 190-trial run is rejected. The user spends ~189 paid API calls with **zero bindable qualification report**.
- **Impact:**
  Wasted financial cost and failed qualification runs without recovery.
- **Recommended Fix:**
  In the qualification runner:
  1. Acquire an exclusive lock or dedicated key reservation for the entire 190-call batch before dispatching.
  2. Implement an atomic retry/buffer allowance (e.g., day ceiling of 220 for 190 trials) to absorb isolated transient issues, or run strictly at `concurrency = 1` with a dedicated key reservation.

---

## Conclusion & Gate Verification

This pre-mortem catalogue demonstrates that selectable count verification introduces significant authorization and evidence-binding attack surfaces. Implementation must adhere strictly to the fail-closed invariants and verification gates documented above. Phase 2 must incorporate the recommended design flaw resolutions before code is merged.
