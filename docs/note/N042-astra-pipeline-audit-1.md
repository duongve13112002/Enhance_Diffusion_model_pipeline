# N042: Pipeline Audit 1 (GPT-6 Astra, pre-WP13/WP8)

- **Status:** audit received 2026-09-27. Every finding has been verified statically (A01-A05 by the PM, A06-A12 by Codex Sol with a PM read of its evidence); see the table below. The original audit verification was static; the dated A08 follow-up below links subsequent CPU evidence.
- **Source:** Codex GPT-6 Astra (high) under user delegation, read-only, audited commit `e9ff47f`. Job `task-mujm969u-xz0bnt`. It was requested by the user as the first of two pipeline-level audits (effectiveness against the stated targets, security, edge cases). The second follows WP8.
- **Why it exists:** to adjust WP13 and WP8 so that their results prove or disprove effectiveness against the targets. It also lists pipeline gaps that component qualifications do not cover.
- **Used by:** the WP13 and WP8 briefs, and the final report.

## PM verification (Claude Opus 5.5, code inspection)

### 2026-10-04 A05 placement follow-up: F4 CPU/source acceptance

The original A05 finding and scorecard below describe audited commit `e9ff47f`, not the current placement implementation. C2/N1 now provide bounded placement planning; F4 Attempt 1 adds exact human accept/reject execution through the durable W2 child and in-process reviewed registry while retaining `review_required`. Sol 6.1 and Gemini returned READY under decision 138; the single final Opus integration review is pending. PM fix `6283edd` makes the WP8 harness parser refuse F4 decision packets and keeps the disabled-profile roundtrip.

See [current architecture](../architecture.md#f4-reviewed-missing-object-placement-decisions-137-and-138), [operator instructions](../upstream-integration.md#f4-placement-review-operator) and [acceptance/audit](../../tasks/archive/closed-20261231/R2_F4_REVIEWED_PLACEMENT_TASK.md#acceptance). This closes the reviewed-placement product path only in CPU/source scope, without waiving C2/N1 refusals. Hypernym/synonym negation (138b), visual-count truth and permanent placement job-graph retention remain residuals. GPU live, Linux live, CI and quality/performance are `not_run`; no automatic effectiveness or image-quality score is upgraded. All seven affected top evidence scopes require fresh qualification in the final GPU batch.

| Finding | Verdict | Evidence checked |
|---|---|---|
| A01 complete ledger can omit meaning | **Confirmed (code).** `words_uncovered` is advisory; only `segment_uncovered` and `segment_not_atomic` block. This is a documented design trade-off, not an accident. Whether to tighten it is a user decision. | `requirement_ledger.py:343-346,519-530,661` |
| A02 observation audit cannot complete knowledge/reference cases | **Confirmed (code).** The observation audit sends only the source image and emits empty `knowledge_decisions`, while `audit_plan` requires a decision for every supplied candidate. Its impact on WP8 depends on whether the WP8 reference arm goes through this audit or through a reviewed plan; check this in the WP8 brief. | `audit_service.py:303-335`, `observation_audit.py:533-541`, `audit_plan.py:541-543` |
| A03 specific instance becomes `selection: all` | **Confirmed (code).** | `observation_audit.py:610-638` |
| A04 capability hashes do not prove current qualification | **Known.** Already recorded as open WP12-B2d/B2e scope (served re-check, hash-scope expansion); not re-verified here. | `tasks/STATUS.md` WP12-B2d entry |
| A05 missing-object placement unreachable from the default planner | **Confirmed (code).** `add_missing_object` is routed to review. | `observation_audit.py:559-576` |
| A06 prompt says words, validator counts units | **Confirmed** by Codex GPT-6 Sol (medium, read-only, under user delegation). It is the WP13 hypothesis. | `requirement_planner.py:762,785`, `prompt_segments.py:379`, `configs/dev.yaml:994` |
| A07 mixed-aspect references are center-cropped | **Confirmed statically** (Sol), including the pinned Diffusers source. No mixed-aspect live run exists. Addressed by WP12-B2d, which fails closed with `reference_geometry_mismatch`; that change is not yet committed at the time of writing. | `flux2_editor.py:389`, `reference_downscale.py:112`, pinned `pipeline_flux2_klein_inpaint.py:1037`, `image_processor.py:125` |
| A08 negation in verification | **Partially confirmed** (Sol). The prompt asks whether the requirement is satisfied, so absence can correctly receive "yes". But the ambiguous "no - missing" label maps to `violated`, so a false rejection is possible. No test covers a negative requirement. Minimal fix: explicit wording for negative requirements, plus a "no spoon" mapping test. | `observation_verify.py:35-49,221-264` |
| A08 authority boundary, QA4 follow-up (2026-09-28) | **Threat model supplied as PM-pending; concurrent STATUS decision 94 records approval:** in-process Python is trusted; files, blobs, stored jobs and network inputs require registry resolution and revalidation. Both visual entry points now require an immutable registry-produced binding; parsing alone grants no authority. Deliberate Python object forgery is outside this boundary. CPU regressions and copied-source mutations cover self-made authority and forged manifests; this is not live verifier-quality evidence. | `tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md`, Attempt 5 (Astra 2); `reviewed_authorizations.py`, `visual_composition.py` |
| A08 stored review, QA5 follow-up (2026-09-28) | **Attempt 6 under approved decision 94:** registry resolution explicitly decodes all nested review fields, uses full gate validation, recomputes the canonical plan hash and refuses legacy/upgraded or review-only coverage. Real-resolver tests use matching artifact/index metadata, including QA5's alternate negative plan and v1 ledger. Three requested copied-source mutants fail precise-diagnostic assertions through redundant defenses; an additional authorization plan-binding mutant reaches unintended resolution and fails DID NOT RAISE. Current-bundle controls pass. WP10 still refuses stale configuration; no evidence rebind or live quality claim. Final full/static evidence is in the task handoff. | `tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md`, Attempt 6 (Astra 3); `reviewed_authorizations.py`; `test_reviewed_authorizations.py` |
| A08 durable fields, QA6 follow-up (2026-09-28) | **Attempt 7 (Astra 4), first extra decision-99 attempt:** full index projection/equality now verifies ETag and creation time; strict encode/decode validates all scalar and nested wire fields. The exhaustive 12-index/14-payload field table plus wire version inventories every field; valid upgrade metadata cannot change any resolved authority slot. Both copied-source mutants fail with DID NOT RAISE, with 98 passing controls and verified copied imports. Existing authority construction, bundle validation and production resolver callers are unchanged. WP10 still refuses stale configuration and the exact stale inventory remains unchanged. Final full/static results and limitations are recorded in the task; no live-quality or independent-QA claim. | `tasks/archive/closed-20261231/R2_D76_AUDIT_FIXES_TASK.md`, Attempt 7 (Astra 4); `reviewed_authorizations.py`; `test_reviewed_authorizations.py` |
| A09 client cancel does not stop server generation | **Confirmed as a possible path** (Sol). The actual remote continuation time is unmeasured. | `openai_images_correction_route.py:128`, `editor_service.py:1232`, `resources.py:39` |
| A10 `allow_cloud` relies on declared ownership | **Confirmed as a configuration trust boundary** (Sol). This is not unprivileged SSRF. | `config.py:4296,3695`, `qwen_client.py:1525` |
| A11 tokenizer exemption trusts a runtime label | **Confirmed at HEAD** (Sol). It is in the WP12-B2d/B2e scope. | `config.py:2483,2886`, `openai_images_editor.py:484` |
| A12 stale snapshot statements | **Confirmed** (Sol). | `PROJECT_CONTEXT.md:403,459`, `prompts/README.md:3` |

## Audit report (verbatim)
**Executive summary**

Audited commit **`e9ff47f95f78647a93e49db53d52b13491ac283d`**. HEAD remained unchanged during inspection. No files were changed, tests executed, services started, downloads performed, or network calls made.

The pipeline has substantial defensive infrastructure: explicit capabilities, reviewed edit authorization, bounded inputs, real model adapters, raw-candidate retention, deterministic compositing, and conservative result gates. Recorded Windows live reports demonstrate actual editor execution and micro-batching.

**It does not yet demonstrate general correction effectiveness.** The main blockers are:

- A ledger can be labelled complete while omitting substantive requirements, potentially producing a false no-op.
- The default observation-first audit cannot complete the reference/knowledge flow and does not plan missing-object placement.
- Specific-instance intent becomes `selection: all`.
- Committed editor evidence validation has freshness gaps.
- Multilingual planning and visual verification remain unreliable.

No P0 was established. The P1 findings below should be resolved or explicitly bounded before WP8 results are presented as evidence of complete pipeline effectiveness.

Evidence labels used throughout:

- **C — Code inspection:** committed HEAD, including configuration and test source.
- **L — Recorded live evidence:** existing reports; no experiment was repeated.
- **D — Documentation claim:** specification, research note, or status narrative.
- **I — Inference:** a failure scenario derived from those sources, not a reproduced exploit.

Paths and line numbers refer to **HEAD**, unless explicitly labelled **in-progress change**. Historical requirements are interpreted using later numbered user decisions where those supersede them.

**Target scorecard**

“Met” below applies to the stated boundary, not general image quality.

| Target / acceptance criterion | Assessment | Evidence and missing proof |
|---|---|---|
| Original prompt authoritative; enhanced prompt non-authoritative; upstream generation remains separate | **Met — contract boundary** | **C:** `correction_gate.py:318–350` binds prompt, consent and image identities. **D:** architecture:7–11. Upstream generation itself was not evaluated. |
| Natural language, tags, JSON, XML; lossless source evidence | **Partially met** | **C:** `prompt_segments.py:76–112`, `requirement_ledger.py:641–657`; exact raw spans retained. Multilingual decomposition and escaped/complex structured semantics need broader evidence. |
| R01–R03: general requirement representation without keyword or clothing-slot core | **Met — representation** | **C:** `requirement_planner.py:756–762`, `prompt_segments.py:21–40`. Objects, attributes, counts, identity, relations, events, global conditions and negation are explicit kinds. Structured key names are protocol labels, not a general semantic keyword engine. |
| Complete understanding of all mandatory requirements; R09/R25 | **Not met** | **C:** `requirement_ledger.py:519–530,661–668` permits substantive omissions once a segment contains one atomic excerpt. See A01. |
| Qwen3.5-2B first, bounded repair, truthful fallback | **Partially met** | **C:** planner/provider contracts implement the boundary. **L:** WP9 recorded Qwen off/on at **3/5 complete ledgers**; Gemini 5/5. `tasks/STATUS.md:497–513`. This is not broad semantic qualification. |
| Vietnamese/CJK planner atomicity; decisions 52,57,67 | **Not met** | **C:** prompt says “words”; validator uses different units. **L:** vi/zh failures in N029:86–105. WP13 remains necessary. |
| R04: distinguish missing, occluded, out-of-frame, too-small | **Partially met** | **C:** typed observations and reconciliation preserve uncertainty (`requirement_reconciliation.py:50–58`). Correct classification across real images is unproven. |
| R05: missing-object host/placement logic | **Partially met** | **C:** downstream support implements host intersection and placement (`support_assembly.py:549–577`), but default audit explicitly declines additions (`observation_audit.py:559–576`). |
| R13: real SAM 3 Transformers backend | **Met — implementation; bounded live evidence** | **C:** `sam3_adapter.py:126–129` imports `Sam3Model`/`Sam3Processor`. **L:** WP12-B1 requalification recorded in STATUS:515 onward. Arbitrary geometry, ambiguity and target-domain accuracy remain unproven. |
| Correct selection among repeated objects; no highest-score shortcut | **Partially met** | **C:** support accepts hash-bound candidate approvals, but default audit emits `selection: all` (`observation_audit.py:610–638`). See A03. |
| R11–R12: coordinated edits and coupled relations/events | **Partially met** | **C:** one coordinated pipeline call and dependency representation exist. **I:** structural span dependencies and per-requirement proposals do not prove coherent multi-entity editing. |
| SDXL route: real editing, truthful mask/reference limits | **Partially met** | **L:** served qualification exists under `runs/r2-wp12b2c/sdxl-images-edit/`. **L/D:** N026:77–79 records failed recolouring and destructive global editing. Transport capability is stronger than quality evidence. |
| FLUX.2 Klein default route, native mask, ordered references | **Partially met** | **L:** B2c dev/reference reports show real candidates and batching; reference report exercises three images. Mixed-aspect handling and evidence freshness have gaps. |
| Qwen-Image-2.1 route and hardware limits | **Partially met** | **L:** B2c capability/report records maskless editing, batch-two service, zero references qualified on dev. Separate 2048 capacity-one qualification is recorded. Reference quality and full-flow correction remain unproven. |
| Gemini route with separate capabilities and cloud consent | **Partially met** | **C:** consent checks in `gemini_correction_route.py:180,226`. **L/D:** earlier candidates exist, with geometry/detail limitations. No current broad correction-quality qualification; excluded from WP8 by decision 46. |
| R06–R08/R14: truthful capabilities, no paste, no invented standards | **Partially met** | **C:** explicit adapters, capability gates and visible composite strategy. Default reference audit is incomplete; stale evidence can still be accepted. No reference-asset paste was identified in inspected execution paths. |
| R19: evidence/cache invalidation on relevant changes | **Partially met** | **C:** extensive hashes and bindings exist; served capability loading and manually enumerated hash scopes leave gaps. See A04. |
| R20: no silent loss of requirements, references or resolution | **Not met in identified paths** | **C:** advisory requirement omissions; reference cap preserves sent-byte provenance. **D/source analysis:** backend reference cropping can still discard content. |
| Transparent composite; decisions 16,19,25,30,35 | **Partially met** | **C:** binary support, inner-only feather, explicit dilation/resizing and refusal rules. **L:** N035 records 12/12 exact-outside finals for tested SDXL/FLUX rasters. Full durable three-editor quality, seams and shape-change cases remain unproven. |
| Verification loop; R16–R18 | **Partially met** | **C:** exact registry coverage, technical checks and same-model independence gate. **L/D:** correct and false rejections are recorded; WP9 did not score audit correctness. See A08. |
| No-op/review/unsupported/failure paths; R10 | **Met — control flow; semantics partial** | **C:** `correction_pipeline.py:559–595`, `result_gate.py:97–233`. A false no-op remains possible through incomplete extraction. |
| Real concurrency and bounded admission | **Partially met** | **L:** inspected B2c served reports record real micro-batching. **C:** bounded scheduler and deadlines. Reference-bearing workload concurrency, whole-stack overlap and sustained load are not established by those runs. |
| R24: every selected GPU used appropriately | **Unproven live** | **C/D:** worker/topology support exists. Recorded reports use one GPU; no physical multi-GPU/H200 proof. Capacity-one Qwen is an explicit user-approved exception, not a batching claim. |
| R23: independent service deployment, HTTPS/key boundary | **Partially met** | **C:** standalone profiles, TLS/key middleware, byte transports. **D/L:** loopback TLS tests recorded; WP12-B3, two-host operation and container execution remain unproven. |
| R21: Windows and Linux support | **Partially met** | **D/L:** earlier CPU CI reports exist. Current B2c report explicitly leaves Linux/H200 unrun; Windows live results cannot qualify them. |
| R22: stop/unload after success, failure, timeout and cancellation | **Partially met** | **C/L:** owned-process cleanup and successful teardown reports are substantial. Images Edit client cancellation does not establish immediate server-side cancellation. See A09. |
| Sprint 6 corpus/retrieval thresholds | **Unproven / incomplete** | **D:** plan:1030–1035 requires 400 reviewed records, Recall@20 ≥95%, all-mandatory-covered@20 ≥90%, zero unsafe acceptance. PROJECT_CONTEXT:407–408 records corpus/evaluation gaps. |
| Configuration, reproducibility and delivery gates | **Partially met** | **D/L:** B2c records 4,501 passes and 87.39% coverage, configuration audits and mutations. Not rerun here; VLM evidence is explicitly stale, working changes are unfinished, and snapshots contain superseded statements. |
| WP8 matrix, ranking and visual review; decisions 36,46,49,69 | **Unproven — upcoming** | No completed 14-case × three-editor durable comparison was established. Component smoke reports do not satisfy this criterion. |

**Severity-ranked findings**

**A01 — P1 · Effectiveness: “complete” ledger can omit mandatory meaning and produce false no-op**

- **Evidence:** **C:** `requirement_ledger.py:343–346,519–530,661–668`; `requirement_planner.py:690–710`; `correction_gate.py:234–242`. Uncovered words are advisory; completeness requires at least one atomic requirement per segment. The no-op path returns directly.
- **Scenario — I:** For “A red mug beside two blue plates, with no spoon,” Qwen extracts only “mug.” The source contains a mug but lacks the plates and contains a spoon. The ledger can be complete and the audit can return no-op against that reduced ledger.
- **Impact:** Violates complete mandatory coverage and makes requirement omissions invisible to downstream verification. Edit-review protection does not necessarily intercept this no-op.
- **Fix:** Separate structural extract validity from trusted semantic completeness. Unexplained substantive source coverage must block automatic no-op/authorization or require explicit coverage review. Do not solve this with an English keyword list.
- **Confidence:** **High** for the acceptance logic; scenario not executed.

**A02 — P1 · Effectiveness: default audit cannot complete reference/knowledge-dependent cases**

- **Evidence:** **C:** `audit_service.py:303–335` sends only SOURCE; `observation_audit.py:533–541` produces empty knowledge decisions; generated edits have empty reference IDs at :603 and :647. `audit_plan.py:541–543` requires decisions for every supplied knowledge candidate.
- **Scenario — I:** A retrieved binding standard supplies the exact badge/version requirement. Observation-first Qwen never receives that reference or candidate content. With knowledge candidates present, the assembled plan fails validation; without them, it cannot ground the reference-specific comparison.
- **Impact:** WP8 reference cases can stop before editing, regardless of FLUX reference transport qualification. A backend reference probe is not proof of pipeline reference reachability.
- **Fix:** Add an explicitly bounded, reference-aware observation protocol and application-owned applicability/reference assignments; otherwise declare this protocol unsupported for such cases. Never discard candidates to make validation pass.
- **Confidence:** **High**.

**A03 — P1 · Edge cases: specific-instance intent is converted to all matching instances**

- **Evidence:** **C:** `observation_audit.py:610–638` groups targets by text and always creates existing regions with `selection: "all"`. `support_assembly.py:455–460,525–530` requires candidate approvals for ONE/ROI, while ALL unions candidates.
- **Scenario — I:** “Make only the left mug red” yields target “mug.” SAM returns two mugs and the generated support covers both.
- **Impact:** The default plan cannot reliably express single-instance permissions. A reviewer may catch it, but the application’s generated proposal has already broadened target selection.
- **Fix:** Represent intended cardinality and identity explicitly. Require reviewed ROI/instance evidence for singular or relational targets; use ALL only when authorized by the requirement.
- **Confidence:** **High** for generated selection; **medium** for frequency of the failure.

**A04 — P1 · Security/evidence: capability hashes do not fully establish current qualification**

- **Evidence:** **C:** `external_openai_services.py:193–209,333–363` validates capability-file bytes/schema and listener budgets, without loading/revalidating its bound served report. `qwen21_qualification.py:214–247` uses an incomplete manually enumerated implementation scope. **L:** B2c capability files advertise `production_qualified: true`. **D:** STATUS:283–294 independently records these defects.
- **Scenario — I:** Change served request handling or an omitted dependency while retaining capability JSON and its configured digest. Correction can continue accepting qualification that describes older behavior.
- **Impact:** Weakens capability truthfulness, reference/geometry guarantees and reproducibility. A hash proves matching bytes, not authentic live execution; someone able to replace both configuration and evidence can fabricate a consistent unsigned pair.
- **Fix:** Validate the complete report chain, implementation/dependency scope, settings, artifacts and candidate identities at binding. Add mutation tests for every omitted behavior-bearing dependency. Keep release evidence under a trusted, preferably immutable approval boundary.
- **Confidence:** **High**.
- **In-progress change:** The inspected WP12-B2d diff adds served-report validation and expands hash scope. That is unfinished work, not credited as a HEAD fix.

**A05 — P2 · Effectiveness: missing-object support exists downstream but is unreachable from the default automatic planner**

- **Evidence:** **C:** `observation_audit.py:559–576` explicitly routes `add_missing_object` to review because the protocol does not plan it. `support_assembly.py:549–577` implements host-subregion and placement support.
- **Scenario — I:** A cap has no required emblem. The correct observation is absence, but the default protocol cannot produce an approved host-region insertion plan.
- **Impact:** Missing-object correction is only partially implemented end to end. Safe review is appropriate, but does not meet automatic correction effectiveness.
- **Fix:** Add reviewed host/placement proposals with explicit insertion permissions and protected-region checks. Until then, report these cases as review, not successful corrections.
- **Confidence:** **High**.

**A06 — P2 · Planner: prompt and validator disagree about atomic excerpt units**

- **Evidence:** **C:** `requirement_planner.py:762–766,785–790` says “words”; `prompt_segments.py:379–391` counts non-wide alphanumeric runs and approximately two wide characters per unit. `configs/dev.yaml:994` sets four units. **L:** N029:86–100 records vi/zh failure and thinking regressions.
- **Scenario — I:** Qwen treats a Vietnamese lexical phrase or unspaced Chinese phrase as a short semantic unit, while validation counts it differently. Repair repeats the same misleading instruction.
- **Impact:** Avoidable review stops and misleading attribution of all failures to model capacity.
- **Fix:** Align prompt, repair feedback and validator terminology exactly. Prefer feedback that demonstrates the permitted segmentation on the actual source without supplying task answers. Preserve the one-repair limit.
- **Confidence:** **High**. This mismatch alone is not proven to explain all multilingual failures.

**A07 — P2 · References: mixed geometry silently changes effective conditioning**

- **Evidence:** **C:** `flux2_editor.py:389–390` passes a list of references; `reference_downscale.py:112–138` preserves each reference’s own aspect ratio. **D — recorded pinned-source analysis:** N032:50–63 describes center-cropping/padding all references to the first reference’s rounded dimensions. Qualification used same-sized references.
- **Scenario — I:** A square badge reference follows a landscape reference. Its badge edge is cropped, or black padding changes its effective presentation, while sent-byte provenance still describes the uncropped upload.
- **Impact:** Correct order and upload hashes do not prove preservation of reference meaning.
- **Fix:** Refuse unsupported mixed geometry or implement an explicitly approved, provenance-visible transform. Qualify actual backend conditioning geometry, including off-center details and reference reordering.
- **Confidence:** **High** for the source-described behavior; no mixed-aspect live run inspected.
- **In-progress change:** Reference handling is being modified in WP12-B2d/B2e; those changes are not validated here.

**A08 — P2 · Verification: structured completeness exceeds demonstrated semantic reliability**

- **Evidence:** **C:** `observation_verify.py:35–40` uses the same presence-oriented answer labels for all requirements, including negation. `verification_contracts.py:255–267` and `result_gate.py:206–225` correctly prevent same-identity verification from being treated as independent. **L/D:** N026:72–79 records wrong audit instructions and genuine failures; STATUS:929 records a false C06 verifier rejection. N029:97 explicitly says audit correctness was not scored.
- **Scenario — I:** “No spoon” is satisfied by absence, but the answer vocabulary includes “no — missing,” mapped to violated. A correct edit is rejected, or an unchanged/incorrect image gets a plausible but wrong observation.
- **Impact:** Schema-valid verdicts do not establish precision, recall or end-to-end quality. Default same-Qwen verification also requires review even when every check is positive.
- **Fix:** Use kind-aware verification wording, particularly for negation. Measure false acceptance and false rejection against independently reviewed images; include unchanged and intentionally corrupted candidates. Preserve the independence gate.
- **Confidence:** **High** for the evidence gap; **medium** for the specific negation failure.

**A09 — P2 · Lifecycle: cancelling correction does not prove cancellation of served generation**

- **Evidence:** **C:** `openai_images_editor.py:303–304` advertises cancellation NONE; `openai_images_correction_route.py:128–157` cancels the client task. `editor_service.py:1210–1254` runs generation without a disconnect watcher; `resources.py:39–45` deliberately waits for blocking work.
- **Scenario — I:** The user cancels after a long Qwen edit is submitted. Correction closes transport, but the server can continue generation until completion or its own deadline, retaining GPU capacity and a host lease.
- **Impact:** Capabilities are honest, but immediate cancellation/resource-release targets are not met across this boundary.
- **Fix:** Specify cancellation semantics explicitly. If immediate cancellation is required, add a versioned job/cancel mechanism and worker acknowledgement. Otherwise record remote work as possibly in flight and measure the release bound; do not equate client closure with teardown.
- **Confidence:** **High** for the protocol limitation; live cancellation timing unverified.

**A10 — P2 · Policy/security: `allow_cloud=false` depends on trusted endpoint classification**

- **Evidence:** **C:** `config.py:4297–4309` gates routes declared third-party; `openai_images_correction_route.py:216–218` uses that classification. `qwen_client.py:1501–1537` accepts explicitly authorized HTTPS hosts. External embedding construction at `external_openai_services.py:136–148` has no equivalent per-request cloud classification.
- **Scenario — I:** An operator configures a public compatible provider as `self_hosted`, or points external VLM/embedding configuration at a third-party endpoint. HTTPS and credentials can be valid while data leaves the intended ownership boundary despite `allow_cloud=false`.
- **Impact:** This flag is not an independent egress guarantee. No model-controlled endpoint or silent public fallback was found.
- **Fix:** Define endpoint ownership as privileged configuration, bind it to approved service identities, and apply consistent data-boundary policy to VLM/embedding/retrieval as well as editors. For stronger isolation, enforce an outbound destination allowlist. Do not prohibit legitimate private-service addresses indiscriminately.
- **Confidence:** **High** for the configuration trust boundary; this is not a demonstrated unprivileged SSRF exploit.

**A11 — P2 · Capability enforcement: FLUX token guarding trusts a runtime label**

- **Evidence:** **C:** `config.py:2483–2493` exempts `runtime_id == PROJECT_EDITOR_RUNTIME_ID` from the external tokenizer requirement; `external_openai_services.py:281–283` returns no counter when the path is absent.
- **Scenario — I:** A separately deployed FLUX endpoint carries the project runtime label but does not enforce the expected tokenizer limit. An overlong compiled instruction reaches a backend that truncates it.
- **Impact:** Required edits or preservation instructions can be lost despite the no-truncation target.
- **Fix:** Exempt only a positively bound managed listener whose current qualified implementation enforces the limit. Otherwise require the verified client tokenizer.
- **Confidence:** **High** for the guard condition; truncation depends on endpoint behavior.
- **In-progress change:** The inspected B2d diff replaces label-only exemption with managed-listener checks. Not yet credited.

**A12 — P3 · Documentation: current and superseded status are mixed**

- **Evidence:** **D:** PROJECT_CONTEXT:403–420 retains old licensing, release and quality blockers; :459–468 describes an earlier active task. `prompts/README.md:3` says later-stage templates remain specifications despite implemented later stages. Newer STATUS decisions supersede parts of these statements.
- **Scenario — I:** The next evaluator selects an obsolete route or mistakes an older qualification/restriction for the current boundary.
- **Impact:** Reduces reproducibility and increases the chance of evaluating the wrong configuration.
- **Fix:** Replace the authoritative snapshot with a compact current state and move historical statements into explicitly dated history. Publish one qualification matrix keyed by HEAD, profile and report.
- **Confidence:** **High**.

**Security assessment beyond the findings**

- **Credentials:** **C:** `secrets.py:58–107,110–121,188–201` provides bounded opaque loading, containment, permission checks and redacted errors. No credential contents were accessed. Actual permissions and deployed logging remain unverified. Secret loading uses separate path-check/open operations, so it is less race-hardened than the stable-descriptor artifact reader.
- **HTTPS and keys:** **C:** `service_boundary.py:104–147,168–184` validates inbound material and compares one authorization header in constant time. `outbound_tls.py:94–105` retains certificate and hostname verification. Non-loopback deployment compliance still needs live two-host proof.
- **Input safety:** **C:** prompts are bounded (`contracts.py:173`); multipart uploads are streamed with limits; `image_headers.py:161–183` checks geometry and treats decompression warnings as errors before full pixel loading. Mask parsing rejects incompatible geometry, animation and encoding. No obvious unrestricted image decoder path was established in the inspected request boundaries.
- **Paths, symlinks and junctions:** **C:** `paths.py:61–104` resolves containment; `safe_artifact_io.py:48–100,124–157` adds link/reparse rejection and descriptor identity checks. These are meaningful controls, not proof that every filesystem access is race-free.
- **SSRF:** **C:** explicit endpoints, disabled redirects/environment proxy inheritance, inline image transport and no automatic result-URL retrieval materially reduce exposure. Configuration-selected destinations remain a privileged trust boundary, as A10 explains.
- **Subprocess safety:** **C:** editor launches use argument arrays and `shell=False`, Windows job ownership or POSIX process groups, and bounded termination (`editor_process.py:556–688`). Qwen also uses explicit subprocess arguments. No shell-injection path was identified.
- **Denial of service:** **C:** queues, upload limits and deadlines are bounded. However, authenticated expensive jobs and unauthenticated connection saturation can still exhaust capacity; architecture:66 explicitly records the connection-level limitation. Sustained adversarial load was not tested.
- **Prompt injection:** **C:** runtime prompts label text as data; schemas prevent model-selected paths, credentials and permissions. However, bounded free-text edit instructions flow into editor prompts (`observation_audit.py:425–431`, `edit_compiler.py:153–169`). Review, masks and verification constrain effects, but do not prove semantic injection resistance. WP8 should include malicious text inside prompts, references and visible image inscriptions.
- **Retries:** **C:** Images Edit requires zero transport retries (`openai_images_editor.py:410`); Qwen SDK retries are disabled (`qwen_client.py:423`). This reduces duplicate stochastic edits. Any later route attempt must remain separately recorded, especially after ambiguous timeouts.

**What WP13 must measure**

1. **Keep the approved experiment budget:** at most two candidate prompts; choose using tuning data; run only the winner on held-out data once. No additional Gemini calls.
2. **Compare against V09 on identical inputs and runtime settings.** Record normal-call and post-repair outcomes separately, model/projector/runtime identity, schema revision, sampler settings, token use and stage latency.
3. **Measure meaning, not just ledger status:** requirement precision/recall by kind; omitted negation/count/relation; wrong entity binding; invented requirements; contradictory requirements; exact source grounding; and false-no-op risk.
4. **Make held-out data structurally different:** Vietnamese multi-syllable phrases, unspaced Chinese, mixed scripts, repeated entities, relational selectors, cross-sentence references, quoted image text, JSON escapes/nesting, XML attributes, and injection-shaped content. Keep expected requirements hidden from prompt authors.
5. **Apply decision 57 literally:** vi/zh tuning cases complete; no English/structured/control regression; held-out results no worse than V09. A “complete” ledger with omissions must count as failure.
6. **Requalify VLM evidence after the final prompt/runtime change.** Re-run audit and verifier checks too: better extraction may expose downstream defects. Thinking should remain off unless the approved per-stage benefit/no-regression/≤2× latency rule is met.

**What WP8 must measure**

- **Separate pipeline reachability from editor quality.** Every one of the 42 core case/editor cells needs an outcome, including planner stop, review, unsupported and service failure. Report both end-to-end yield and editor success conditional on receiving a correct reviewed plan.
- **Freeze one approved plan and support per case.** Record any human/agent correction separately. An oracle/replay plan can diagnose editor quality but cannot be counted as autonomous planner success.
- **Preserve negative controls.** C08 should remain no-op; C09/C11/C13/C14 should retain their intended safe stops unless new trusted evidence resolves them. Editing every case is not the success criterion.
- **Run the qualified reference arm separately.** Keep the no-reference baseline for all three editors; run FLUX’s three-reference route on applicable cases after final requalification. Unsupported reference requirements on SDXL/Qwen must remain unsupported, without silently dropping assets.
- **Test reference meaning:** correct/wrong version, reordered references, irrelevant references, off-center details, mixed aspect ratios and the fixed 1 MP cap. Confirm effective backend geometry, not only uploaded-byte hashes.
- **Retain source, approved mask, sent mask, raw candidate and composite final.** Measure outside-mask decoded-pixel mismatch separately for raw and final; score inside-mask success, seams, ghost outlines, identity and scene preservation. Exact compositing does not prove raw-editor preservation.
- **Follow geometry decisions:** 1536×1024 Qwen batch route for WP8; explicit disclosure of any permitted resizing. Test extreme aspect ratios, minimum sides, divisibility boundaries, tiny masks lost during downscaling, empty masks and nearly full masks.
- **Use independent visual scoring.** Per mandatory requirement and preservation goal, record reviewer verdict beside Qwen’s verdict. Report verifier false acceptance, false rejection and uncertainty. Agent review must remain labelled as such.
- **Exercise failures across the real service boundary:** disconnect mid-edit, deadline expiry, wrong key, overload, lease contention, worker death and partial response. Record whether work continued remotely and when RAM/VRAM/processes returned to baseline.
- **Measure performance fairly:** cold startup, queue wait, generation, verification, total latency, peak process-tree RAM and clearly defined VRAM. Separate component batching from concurrent durable-job throughput.
- **Rank using decision 36:** fully satisfied cases without preservation violations, then visual naturalness/seams, then median latency. Safe-stop accuracy should be reported separately from successful edits.
- **Freeze HEAD/profile/report hashes before evaluation.** B2d/B2e and WP13 changes must not silently invalidate evidence halfway through the matrix.

**What could not be verified**

- Current test results, mutations, CI status or exact report-digest recomputation: no tests or executable qualification were run.
- Visual quality of retained candidates: this audit inspected code and report metadata, not every image.
- Final WP12-B2d/B2e behavior: changes were in progress; selected diffs were read only.
- Physical multi-GPU scheduling, Linux/H200 behavior, remote vLLM/SGLang interoperability, Docker execution and two-host deployment.
- Immediate server cancellation, sustained hostile load, DNS/egress enforcement and filesystem race resistance under attack.
- Authenticity of historical live execution beyond the retained reports; unsigned hashes alone cannot establish it.
- Broad multilingual understanding, contradiction handling, retrieval thresholds and verifier accuracy: the required labelled evaluations are incomplete or absent.
- Actual credential permissions or deployment secrets: intentionally not inspected.

### 2026-09-28 QA7 follow-up: Attempt 8 cross-artifact authority

QA7 found one P2 after confirming Attempt 7's full index/codec checks: refreshed source bytes and a changed stored source ID could resolve before support rejected them. Attempt 8 (Astra 5, final decision-99 attempt) adds a complete cross-artifact inventory and registry checks for source bytes/IDs, stored request/source/reference submission identity, geometry, support evidence/regions and frozen reference destinations. Optional Qwen receipt provenance is also compared. Future SAM response checks remain a separate enforced support boundary; the table explains and tests fields without independent durable counterparts. Both requested copied-source mutants are killed by DID NOT RAISE, with 216 unmodified controls. Both token entry points bind the stored request/source/reference scope. See the task's Attempt 8 for full/static evidence, Configuration audit, unchanged WP10 refusal/stale inventory and four-part handoff. This is CPU integrity evidence, not live-quality qualification or independent QA acceptance.
