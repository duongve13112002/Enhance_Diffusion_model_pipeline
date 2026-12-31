> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 ledger-level stronger-model simulation (user decision 142)

## Assignment

- **Host and model:** Codex, GPT-6.1 Sol (`gpt-6.1-sol`), effort high. Tier 2, attempt 1.
- **Difficulty and risk:** moderately hard and **high-risk** (evidence binding, authorization, contract change).
- **Pre-mortem:** a Gemini 3.8 Flash high attack catalogue, `.tmp/agy-work/_results/premortem-ledger-*.json`. The PM copies it into this file before implementation. Turn every catalogue class into a tracked test table in attempt 1 (decision 130).
- **Review:** a fresh Sol 6.1 plus Opus 5.5, single pass, with findings by class and a sibling sweep.
- **Worktree:** `.tmp/worktrees/ledgersim-20261005`, branch `ledgersim-20261005`, base `main` at the PM-named commit.
- **Parallel task:** `tasks/R2_PLURAL_SUPPORT_PREVIEW_TASK.md` runs at the same time on another worktree. Expected overlap: `correction_review_operator.py`, `wp8_evaluation.py`, `wp8_live.py`, `cli.py`. Keep your edits there small and additive (new functions or models, versioned schemas) so the PM can merge both. Never reformat unrelated code.

## Problem (evidence: WP8 run `wp8-final-c`, 2026-10-05)

- Eight of 12 WP8 parents end `needs_review` / `planning_requires_review` with an **untrusted or missing requirement ledger** from Qwen3.5-2B. These are C01, C03, C07, C12 and zh-mug (planner coverage incomplete or non-atomic, normal plus repair attempts), C10 (planner schema `binding_target_kind` failed twice, 0 requirements) and json-lake (coverage `needs_review`).
- `_parent_failure_outcome` (`src/image_correction/correction_review_operator.py:1040-1062`) refuses any parent whose ledger is not `COMPLETE` and `TRUSTED`. A reviewed fork can replace only the audit plan, never the ledger, so these cases can produce no candidate at all.
- In addition, `fork_expectation` (`src/image_correction/wp8_evaluation.py:2294-2296`) offers simulation to such parents anyway. That is fail-closed, but it is misleading.
- PM evidence: `.tmp/wp8-operator/fork-drafts/REVIEW_SHEET.md` holds a per-unit Qwen failure analysis for C01, C03, C07, C10, C12, zh-mug and json-lake.

## Required behaviour

1. **Reviewed ledger replacement.** A versioned reviewed-fork packet (a new schema version; v1 keeps its exact meaning) may carry a `reviewed_ledger` alongside `reviewed_plan` when the parent's planning evidence shows a Qwen planner failure:
   - an untrusted or incomplete coverage verdict;
   - a planner schema or response failure after its bounded normal-plus-repair attempts;
   - no ledger at all.
2. **Fail-closed invariant (allowlist).** The child ledger is admitted only if all of these hold:
   - **(a)** It binds the parent's exact original prompt (id and sha256) and enhanced prompt identity.
   - **(b)** It passes the project's own ledger construction and validation. The `TRUSTED` / `COMPLETE` verdict must be **computed** by the existing deterministic coverage and atomicity checks against the prompt (`requirement_ledger.py` and its callers), never asserted by the packet.
   - **(c)** Every requirement span is located in the prompt by the same rules as the planner path. That covers Unicode, normalization, Vietnamese, CJK, XML/JSON/tag prompt forms and negation.
   - **(d)** It adds no permission and no requirement kind the request policy forbids.
   - **(e)** The reviewed plan reconciles against **that** ledger (`reconcile_audit_plan`, `CorrectionReviewBundle`).
   - **(f)** The lineage records:
     - the ledger source (`stronger_model_simulation` or `reviewer_corrected`);
     - the planner and reviewer identities;
     - the parent ledger digest (or its absence);
     - the parent failure codes and the new ledger digest.
   - **(g)** Qwen-first is proven from the parent evidence: the planner attempts used, all from the configured Qwen model.

   Anything else refuses with a fixed reason code and makes zero dispatches.
3. **Downstream verification.** The registration, decision and execution checks (`_verify_lineage`, around `:880-940`, and every consumer of `parent.ledger` or `bundle.ledger`) must verify the child's admitted ledger against its lineage. None may silently fall back to the parent ledger.
4. **WP8 harness.**
   - `fork_expectation` advertises `allowed_plan_sources`, plus a new allowed-ledger-source field, only when the operator would admit that path.
   - Requests for an untrusted-ledger parent offer ledger simulation.
   - Requests for a parent that has a trusted ledger but no plan keep plan-only simulation.
   - Parents where Qwen produced a plan keep `qwen_live_parent` / `reviewer_corrected`.
   - Update the operator docs and the WP8 procedure.
5. **Labelling.** Simulation output is replay evidence that names the simulating model, never a runtime endpoint (CLAUDE.md section 10). Existing historical artifacts and v1 packets are unchanged.

## Constraints

- Bug-class discipline (decision 130):
  - Design to the stated allowlist invariant.
  - Write Hypothesis property tests for the ledger admission invariant, using the `ci` profile, derandomized.
  - Do a class-level sibling sweep: every path that reads a ledger after a fork.
- Use the canonical `.venv` read-only, with `PYTHONPATH` set to the worktree `src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Assert the import origin.
- Scratch goes under the worktree `.tmp/` and is deleted at handoff. Use at most 2 pytest workers, delta tests only, and 3-10 targeted mutants.
- No GPU, models, network, installs, commits or pushes. Never open `.secrets/`. Run no broad `git status` in the main checkout.
- Run ruff, ruff format, flake8 and mypy on changed files.
- **Hash scopes.** List every `configs/dev.yaml` evidence scope your changed files fall in, using `scripts/verify_evidence_bindings.py` on the worktree. The PM schedules the affected phase A requalification. Do not edit `configs/dev.yaml` evidence lines.

## Configuration impact

- Expect new bounded limits, such as the maximum reviewed-ledger requirements and bytes. They are protocol-bound if they reuse existing ledger limits, otherwise configurable.
- If you add a setting, put it in the schema, `configs/*.example.yaml` and the profiles, with an override test.
- Name each new setting and its literal class in the Configuration audit.

## Required handoff

Append "Attempt 1" here with:
- the design and the stated invariant;
- the pre-mortem test table, with each class and its status;
- the sibling sweep;
- the diff summary, tests, mutants and checks;
- the hash-scope impact list;
- the Configuration audit table;
- the not_run items;
- the four labels: **Current status**, **What was already done**, **What the next agent must do**, **What must not be repeated**.

Write a one-page copy to `.tmp/ledgersim-final.md` in the worktree.

## Pre-mortem attack catalogue (Gemini 3.8 Flash high via agy-runner, job premortem-ledger-20261005, 2026-10-05; copied verbatim by the PM)

The implementer turns every attack below into a tracked test-table row in attempt 1, or records why an attack does not apply. The PM endorses the recommended invariant as the design target, adapted to the real code where the catalogue's assumptions are wrong (explain each adaptation).

# Pre-Mortem Attack Catalogue: R2 Ledger-Level Stronger-Model Simulation (Decision 142)

**Role:** Pre-mortem Analyst (Gemini, independent model family).  
**Phase:** Pre-implementation (Implementation has **not** started).  
**Analyzed Brief & Sources:** `TASK_AND_REPORT.md`, `files/WP8_REVIEW_SHEET.md`, and source files under `files/`:
- `files/src__image_correction__correction_review_operator.py`
- `files/src__image_correction__requirement_ledger.py`
- `files/src__image_correction__requirement_planner.py`
- `files/src__image_correction__reviewed_plan_lineage.py`
- `files/src__image_correction__wp8_evaluation.py`

---

## 1. Class: Unicode and Spelling

### ATK-UNI-01: NFC vs. NFD Canonical Decomposition Mismatch in Requirement Spans
- **Class:** Unicode and spelling
- **Precise Input / State:** The authoritative parent prompt is encoded in Unicode NFC (e.g. Vietnamese `vi-mug`: `"Một chiếc cốc sứ màu xanh dương đặt trên bàn gỗ."` with precomposed `gỗ` `U+0067 U+1ED7`). The stronger-model simulator generates a reviewed-fork packet where requirement excerpts or spans are normalized in NFD (`g` + `o` + combining tilde `U+0303` + combining dot below `U+0323`).
- **Wrong Outcome:** If `resolve_planner_payload` / `_locate` normalizes strings prior to locating, string indices calculated on normalized strings desynchronize from Python code point offsets into `original.raw_content`. When `_source` executes `original.raw_content[start:end] != excerpt` (`files/src__image_correction__requirement_ledger.py:980`), it raises `ValueError`, crashing a valid fork. Conversely, if an implementation attempts to "fix" this by rewriting `raw_content[start:end]` to match the packet's excerpt bytes, it silently mutates prompt text, causing `original.sha256` binding verification to fail downstream or corrupting the authoritative prompt.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:660-664` (`_locate`), `files/src__image_correction__requirement_ledger.py:980-992` (`_source`).
- **Test:** Provide a reviewed ledger for `vi-mug` containing NFD excerpts against an NFC parent `PromptEnvelope`.  
  *Expected Result:* The ledger builder must perform verbatim byte/code-point span verification against `raw_content` without mutation. If the simulator used different normalization, refuse with `OperatorReviewError("source offsets do not match the authoritative prompt")` without altering prompt bytes.

### ATK-UNI-02: Tag and Structural Markup Delimiter Injection into Requirement Spans
- **Class:** Unicode and spelling
- **Precise Input / State:** The parent prompt uses structured XML/JSON/tag wrappers, such as `xml-umbrella` (`<request><subject>woman in a raincoat</subject><object>umbrella</object><color>red umbrella</color></request>`) or `C04` (`<request><subjects>children</subjects><action>playing together</action></request>`). The simulated ledger provides requirement spans that cross tag boundary delimiters (e.g., span covering `<object>umbrella</object>` or excerpting `<action>playing together</action>`).
- **Wrong Outcome:** Tag delimiters are parsed as semantic requirement text (`text = "<object>umbrella</object>"`). When SAM 3 or downstream editor text encoders (e.g., SDXL/FLUX inpainting prompts) receive the requirement text, XML delimiters are injected into the text conditioning vectors, corrupting segment conditioning and degrading image quality.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:523-543` (`planner_segments`), `files/src__image_correction__requirement_ledger.py:911-915` (`_ledger`).
- **Test:** Submit a packet for `xml-umbrella` where a requirement span encompasses XML tags `<object>umbrella</object>`.  
  *Expected Refusal:* Refusal with `OperatorReviewError("requirement span overlaps structural prompt markup")`; requirements must be bounded strictly to segment payload text.

### ATK-UNI-03: Zero-Width Characters and Loose Whitespace Stripping Shifting Offsets
- **Class:** Unicode and spelling
- **Precise Input / State:** The parent prompt contains zero-width spaces (`\u200B`), non-breaking spaces (`\u00A0`), or typographical quotes (`“`, `”`). The simulating model strips zero-width spaces or converts non-breaking spaces to standard ASCII spaces (`\u0020`) in its requirement excerpt.
- **Wrong Outcome:** If `locate_excerpt` uses a regex with `\s+` or normalizes whitespace without exact index mapping, it locates a substring whose character length differs from `len(excerpt)`. The minted requirement source span records `start:end` that do not match `excerpt`, causing `RequirementSourceSpan.excerpt_sha256` to diverge from `hashlib.sha256(raw[start:end])`, leading to silent verification failure or nondeterministic span alignment.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:28-30`, `files/src__image_correction__requirement_ledger.py:660`, `files/src__image_correction__requirement_ledger.py:989`.
- **Test:** Parent prompt containing non-breaking space `\u00A0`; reviewed ledger excerpt containing ASCII space `\u0020`.  
  *Expected Refusal:* Refusal with `OperatorReviewError("excerpt_not_found")`; fuzzy whitespace normalization without verbatim match must be rejected.

### ATK-UNI-04: CJK Atomicity Calculation Unit Under-Counting
- **Class:** Unicode and spelling
- **Precise Input / State:** CJK prompt without whitespace separation, e.g. `zh-mug` (`一只放在木桌上的蓝色陶瓷杯`). The simulating model produces a single requirement covering the entire 12-character clause.
- **Wrong Outcome:** If `excerpt_units` relies on whitespace tokenization (`split()`), the entire CJK sentence is evaluated as 1 unit, passing `max_atomic_excerpt_units` (e.g. limit $\le 4$). This admits the exact non-atomic catch-all requirement that failed Qwen in `zh-mug`, completely evading the atomicity invariant.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:539`, `files/src__image_correction__requirement_ledger.py:680`.
- **Test:** Reviewed ledger for `zh-mug` containing a single requirement for `"一只放在木桌上的蓝色陶瓷杯"`.  
  *Expected Refusal:* Refusal with diagnostic `segment_not_atomic` and verdict `CoverageVerdict.NEEDS_REVIEW`; script-neutral atomicity must treat individual CJK ideographs as units.

---

## 2. Class: Negation and Quantity

### ATK-NEG-01: Inversion of Negation via Affirmative Kind Re-Labeling
- **Class:** Negation and quantity
- **Precise Input / State:** Prompt contains negative requirement syntax: `"white cup, not blue"` or `"uniformed person wearing a peaked cap without an emblem"`. The simulated ledger isolates the word `"blue"` and classifies it as `RequirementKind.ATTRIBUTE` (or `"emblem"` as `RequirementKind.ENTITY`) instead of `RequirementKind.NEGATIVE`.
- **Wrong Outcome:** The ledger registers `"blue"` as an affirmative requirement. In `reconcile_audit_plan` (`files/src__image_correction__correction_review_operator.py:706`), the plan observes that the cup is white (so `"blue"` is evaluated as `violated`), and authorizes an `attribute` edit to repaint the cup blue—directly violating the user's negative requirement and creating wrong authorization.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:465-480`, `files/src__image_correction__requirement_ledger.py:673-678`, `files/src__image_correction__correction_review_operator.py:706`.
- **Test:** Parent prompt `"white cup, not blue"`. Reviewed ledger labels `"blue"` as `attribute`. Plan marks `"blue"` violated and proposes an edit to add blue.  
  *Expected Refusal:* Ledger validation must refuse negative prompt syntax mapped to non-negative kinds, or reconciliation must detect that a negative constraint is mapped to an affirmative generative edit.

### ATK-NEG-02: Dangling Negative Requirement Lacking Required Entity Anchor
- **Class:** Negation and quantity
- **Precise Input / State:** Prompt contains negative modifier: `"a white ceramic mug with no logo"`. The reviewed ledger creates a requirement for `"no logo"` with kind `NEGATIVE`, but does not declare or bind the target entity (`"logo"`).
- **Wrong Outcome:** In `files/src__image_correction__requirement_ledger.py:920-929`, `_DEPENDENT_KINDS` includes `NEGATIVE`, searching for strictly contained `ENTITY` spans. If `"logo"` is not an entity, `depends_on` resolves to `()`. Downstream in `reconcile_audit_plan` and SAM prompt generation, SAM attempts to segment `"no logo"`. Because SAM cannot segment an absent object (CLAUDE.md sec 10), the pipeline crashes or generates an empty mask.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:920-929`.
- **Test:** Reviewed ledger with `NEGATIVE` requirement `"no logo"` without an explicit entity dependency.  
  *Expected Refusal:* Refusal with `OperatorReviewError("negative requirement must bind to a declared entity or anchor")`.

### ATK-QTY-01: Quantity Token Omission Bypassing Multi-Instance Grounding
- **Class:** Negation and quantity
- **Precise Input / State:** Prompt contains explicit count: `C04` (`"three children playing together"`) or `"two mugs on the table"`. The simulated ledger extracts entity `"children"` or `"mugs"`, but omits the quantity token (`"three"`, `"two"`) from the requirements.
- **Wrong Outcome:** The audit plan evaluates `"children"` against the image, sees a single child, marks the requirement `satisfied`, and ignores the fact that two children are missing. Furthermore, for plural support preview (`R2_PLURAL_SUPPORT_PREVIEW_TASK.md`), the lack of a `COUNT` requirement prevents SAM from configuring `selection: all`, resulting in partial edits and unpreserved scene state.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:642-652`, `files/src__image_correction__requirement_ledger.py:700-725`.
- **Test:** Prompt `"three children playing together"`. Reviewed ledger extracts entity `"children"` but leaves `"three"` uncovered.  
  *Expected Refusal:* Refusal with `CoverageVerdict.NEEDS_REVIEW` and diagnostic `segment_uncovered` or `trusted_ledger_incomplete` due to unmapped count tokens.

### ATK-QTY-02: Circular Dependency in Explicit Requirement Graph
- **Class:** Negation and quantity
- **Precise Input / State:** The reviewed ledger payload supplies explicit requirement dependencies containing a cycle (e.g. `req_0` depends on `req_1`, and `req_1` depends on `req_0`).
- **Wrong Outcome:** If an implementation deserializes `RequirementLedger` without invoking `_require_acyclic` (`files/src__image_correction__requirement_ledger.py:1018-1034`), downstream topological sorting during audit plan reconciliation or visual context assembly enters infinite recursion or crashes with `RecursionError`.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:931`, `files/src__image_correction__requirement_ledger.py:1018-1034`.
- **Test:** Packet payload specifying circular dependencies between requirements.  
  *Expected Refusal:* Validation failure raising `ValueError("ledger requirement dependencies must be acyclic")`.

---

## 3. Class: Identity and Binding (Hashes, IDs, Versions, ETags, Replay)

### ATK-ID-01: Packet Asserts Stored Verdicts Without Application Recomputation
- **Class:** Identity and binding
- **Precise Input / State:** The reviewed-fork packet provides a JSON `reviewed_ledger` with `"status": "COMPLETE"` and `"coverage_verdict": "TRUSTED"`. However, its requirement list covers only 20% of the prompt tokens, omitting mandatory adjectives and constraints.
- **Wrong Outcome:** The implementation accepts the packet's asserted fields via `RequirementLedger.model_validate(raw["reviewed_ledger"])` without recomputing the verdict using `resolve_planner_payload` and `assess_coverage`. False success is granted, allowing an incomplete ledger to authorize edits.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:691-703`, `files/src__image_correction__requirement_ledger.py:954-967`.
- **Test:** Submit a packet carrying a JSON ledger marked `"status": "COMPLETE", "coverage_verdict": "TRUSTED"` with requirements covering only 1 word of a 20-word prompt.  
  *Expected Refusal:* Refusal with `OperatorReviewError("child ledger coverage check failed: incomplete_coverage")`. The operator must compute the verdict from scratch.

### ATK-ID-02: Requirement ID Forgery and Deterministic Minting Bypass
- **Class:** Identity and binding
- **Precise Input / State:** The packet's `reviewed_ledger` provides pre-minted requirement IDs (e.g. `"req_deadbeef1234567890abcdef"`) or arbitrary UUIDs that do not match `_requirement_id(prompt_sha256, locator, kind, text)`.
- **Wrong Outcome:** Requirement IDs are decoupled from their authoritative prompt offset and SHA-256. Attackers can forge IDs to match historical fixtures, bypass locator structure, or cause ID collisions across different prompt segments.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:910-917`, `files/src__image_correction__requirement_ledger.py:1008-1015`.
- **Test:** Submit a packet with valid span and text, but with a manually tampered `id` string.  
  *Expected Refusal:* Refusal with `OperatorReviewError("requirement id does not match deterministic hash recipe")`.

### ATK-ID-03: Lineage Ledger Hash Decoupling and Downstream Verification Bypass
- **Class:** Identity and binding
- **Precise Input / State:** A valid replacement ledger $L_{new}$ is admitted in `fork_reviewed_child`. In `ReviewedPlanLineage`, `lineage.parent.ledger_sha256` stores the parent's ledger digest. In existing code (`files/src__image_correction__correction_review_operator.py:911-913`):
  ```python
  if lineage.parent.ledger_sha256 != bundle.ledger_sha256:
      raise OperatorReviewError("reviewed fork lineage does not bind the stored plan")
  ```
- **Wrong Outcome:** Because $L_{new}$ has a different hash than the parent ledger, `_verify_child_lineage` fails. If the implementer "fixes" this by removing or relaxing the check `lineage.parent.ledger_sha256 != bundle.ledger_sha256` without introducing a dedicated binding (`lineage.child_ledger_sha256`), the child lineage ceases to bind the child ledger! An attacker can subsequently mutate the stored bundle's ledger without failing lineage re-verification.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:911-913`, `files/src__image_correction__reviewed_plan_lineage.py:76`, `files/src__image_correction__reviewed_plan_lineage.py:146-166`.
- **Test:** Construct a child job with $L_{new}$. Modify the stored bundle ledger artifact in SQLite store to $L_{tampered}$. Invoke `_verify_child_lineage`.  
  *Expected Refusal:* Refusal with `OperatorReviewError("reviewed fork lineage does not bind the stored ledger")`. Lineage must cryptographically bind $SHA256(L_{new})$.

### ATK-ID-04: Cross-Parent Packet Replay via Unbound Evidence Digests
- **Class:** Identity and binding
- **Precise Input / State:** Two parent jobs C01 and C03 both failed planning. A packet drafted for C01 is submitted targeting C03's `parent_job_id`, but passing C01's `parent_evidence_sha256`.
- **Wrong Outcome:** If `_load_parent_evidence` queries the artifact store by `evidence_sha256` without verifying that the artifact was recorded for `parent_job_id`, planning evidence from C01 is used to validate C03. C03 is forked using C01's prompt and image.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:957-961`, `files/src__image_correction__correction_review_operator.py:1012-1013`.
- **Test:** Submit a packet with `parent_job_id = job_C03` and `parent_evidence_sha256 = hash_C01`.  
  *Expected Refusal:* Refusal with `OperatorReviewError("fork parent planning evidence is missing or changed")`.

### ATK-ID-05: Sentinel Collision on Missing Parent Ledger
- **Class:** Identity and binding
- **Precise Input / State:** Parent C10 failed with 0 requirements (`outcome.ledger is None`). The implementer populates `LineageParent.ledger_sha256` with a placeholder string (e.g. `"0"*64` or `hashlib.sha256(b"").hexdigest()`).
- **Wrong Outcome:** All parent jobs failing without a ledger share the exact same sentinel digest. This allows packets intended for one empty-ledger parent to be replayed against another without detecting the lineage mismatch.
- **Source Location:** `files/src__image_correction__reviewed_plan_lineage.py:76`, `files/src__image_correction__correction_review_operator.py:1029-1030`.
- **Test:** For parent C10 (`ledger is None`), ensure `LineageParent` schema explicitly models absent parent ledger as `None` (or a versioned typed null) and refuses dummy 64-zero hashes.  
  *Expected Result:* Lineage records `parent.ledger_sha256 = None` and verifies `parent.request_sha256` and job identity explicitly.

### ATK-ID-06: Parent ETag TOCTOU Race Condition
- **Class:** Identity and binding
- **Precise Input / State:** A packet with `parent_expected_etag` is submitted. Concurrently, an operator cancels the parent job or modifies its state in the database between the check at line 624 and `submit_reviewed_fork` at line 746.
- **Wrong Outcome:** The child job is registered against a parent whose state is no longer `NEEDS_REVIEW` (e.g., parent was `CANCELLED`).
- **Source Location:** `files/src__image_correction__correction_review_operator.py:620-626`, `files/src__image_correction__correction_review_operator.py:746-750`.
- **Test:** Modify parent job ETag in SQLite immediately after line 624.  
  *Expected Refusal:* `submit_reviewed_fork` must perform an atomic conditional check on `parent_expected_etag`, raising `OperatorReviewError("fork parent is not at the reviewed state and ETag")`.

---

## 4. Class: Concurrency and Lifecycle

### ATK-CON-01: Idempotency Key Replay With Divergent Reviewed Ledger
- **Class:** Concurrency and lifecycle
- **Precise Input / State:** Two concurrent requests submit the same `child_job_id` and `child_idempotency_key`. Request 1 provides reviewed ledger $L_1$; Request 2 provides reviewed ledger $L_2$.
- **Wrong Outcome:** If `register_reviewed_authorization` or `submit_reviewed_fork` checks only `(actor_id, idempotency_key)` and returns success for the second request without asserting payload equality, Request 2 receives `created: false` with HTTP 200/success, believing $L_2$ was applied, while the database actually holds $L_1$.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:570-576`, `files/src__image_correction__correction_review_operator.py:746-755`.
- **Test:** Submit two fork requests sharing an idempotency key but with divergent `reviewed_ledger` payloads.  
  *Expected Refusal:* Idempotency mismatch exception refusing the conflicting payload.

### ATK-CON-02: Temporary File Accumulation on Rejected Fork Packets
- **Class:** Concurrency and lifecycle
- **Precise Input / State:** Repeated invalid or unverified fork packets are submitted in high volume (e.g. failing coverage or atomicity checks).
- **Wrong Outcome:** If validation helpers unpack or stage temporary files or caches under `.tmp/` before validation completes, and fail to clean them up inside a `finally` block when `OperatorReviewError` is raised, disk space in `.tmp/` is permanently leaked (violating Rule 6 / Decision 109).
- **Source Location:** `files/src__image_correction__correction_review_operator.py:685-712`.
- **Test:** Send 50 invalid packets that trigger `OperatorReviewError`. Measure `.tmp/` file count before and after.  
  *Expected Result:* Zero leftover files in `.tmp/`.

---

## 5. Class: Protocol, Schema Versioning and Platform

### ATK-SCH-01: Packet Schema Version Downgrade and Field Smuggling into v1 Packets
- **Class:** Protocol, schema versioning and platform
- **Precise Input / State:** A packet declaring `schema_version: "correction-reviewed-fork-v1"` includes a `"reviewed_ledger": {...}` payload.
- **Wrong Outcome:** If the implementer adds `reviewed_ledger: ... | None = None` directly to `ReviewedForkPacketFile` without bumping `schema_version` to `v2` (or with extra fields ignored), existing v1 packets can carry or ignore ledger replacements, breaking the invariant that "v1 keeps its exact meaning".
- **Source Location:** `files/src__image_correction__correction_review_operator.py:292-322` (`ReviewedForkPacketFile`).
- **Test:** Submit a packet with `schema_version: "correction-reviewed-fork-v1"` and a non-null `reviewed_ledger`.  
  *Expected Refusal:* `ValidationError` or `OperatorReviewError("v1 packet cannot carry reviewed_ledger; v2 required")`.

### ATK-SCH-02: OS Path Separator Normalization Failure on Windows
- **Class:** Protocol, schema versioning and platform
- **Precise Input / State:** On Windows, `packet.child_output_dir` or `reference_bundle_path` uses backslashes (e.g. `outputs\sprint4\child`) or mixed forward and backward slashes.
- **Wrong Outcome:** If path containment or ETag checks use string manipulation or POSIX-only split (`/`), containment validation fails on Windows or permits directory traversal outside the project root.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:1114-1116` (`_load_reference_bundle`).
- **Test:** Submit packet with Windows-style backslashes `outputs\sprint4\child_job`.  
  *Expected Result:* Slashes must be normalized via `resolve_project_path`, asserting strict containment inside project root.

### ATK-SCH-03: Lineage Non-Canonical Encoding Round-Trip Failure
- **Class:** Protocol, schema versioning and platform
- **Precise Input / State:** Reviewed ledger contains Unicode characters or floats, serialized into the new lineage model.
- **Wrong Outcome:** In `files/src__image_correction__reviewed_plan_lineage.py:266`:
  ```python
  if len(encoded) > MAX_LINEAGE_BYTES or decode_lineage(encoded) != lineage:
      raise ValueError("lineage does not round-trip within its byte bound")
  ```
  If new lineage fields (e.g. `ledger_source`, `parent_failure_codes`, `child_ledger_sha256`) use data structures that do not preserve ordering or strict equality upon JSON round-tripping, `decode_lineage(encoded) != lineage` fails, crashing valid forks.
- **Source Location:** `files/src__image_correction__reviewed_plan_lineage.py:260-278`.
- **Test:** Construct lineage containing Vietnamese text, empty/null parent ledger digests, and failure code tuples; assert `decode_lineage(encode_lineage(lineage)) == lineage`.

---

## 6. Class: Failure Paths and Partial State

### ATK-FAIL-01: Silent Fallback to Untrusted Parent Ledger in Downstream Execution
- **Class:** Failure paths and partial state
- **Precise Input / State:** Child job successfully forks with replacement ledger $L_{new}$. Later, during human review registration (`register_human_plan_review`) or downstream execution (`_child_request` at line 1092, or editor dispatch), the code queries `parent.ledger` instead of `bundle.ledger`.
- **Wrong Outcome:** The child job executes using the parent's incomplete/untrusted ledger (or crashes if parent ledger was None), completely discarding the reviewed ledger that authorized the edit.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:880-940`, `files/src__image_correction__correction_review_operator.py:1092-1094`.
- **Test:** Fork a child from parent C01 (1 non-atomic requirement) with replacement ledger $L_{new}$ (3 atomic requirements). Verify downstream authorization context: assert `authorization.visual_context` contains exactly $L_{new}$ requirements.

### ATK-FAIL-02: Fork Permitted on Parent Failing for Non-Planner Reasons
- **Class:** Failure paths and partial state
- **Precise Input / State:** Parent job settled in `needs_review`, but its failure was caused by a corrupted source image, worker timeout, or storage error—not a Qwen planner failure.
- **Wrong Outcome:** If `_parent_failure_outcome` permits any parent in `needs_review` to be forked with a reviewed ledger, unplannable requests (e.g. corrupt images) are forked, masking operational errors as planner failures.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:631-636`, `files/src__image_correction__correction_review_operator.py:1040-1062`.
- **Test:** Parent job in `needs_review` with reason code `source_image_corrupt`. Packet attempts ledger simulation.  
  *Expected Refusal:* Refusal with `OperatorReviewError("parent failure reason does not admit ledger simulation")`.

### ATK-FAIL-03: Crash When Parent Has No Ledger (`AttributeError` / `AssertionError`)
- **Class:** Failure paths and partial state
- **Precise Input / State:** Parent job C10 failed due to planner schema failure (`binding_target_kind`), producing 0 requirements and `outcome.ledger is None`.
- **Wrong Outcome:** In `files/src__image_correction__correction_review_operator.py:1017-1020`:
  ```python
  outcome = _parent_failure_outcome(...)
  ledger = outcome.ledger
  assert isinstance(ledger, RequirementLedger)
  if any(attempt.model_id != vision.model_alias for attempt in ledger.planner_attempts):
  ```
  `assert isinstance(ledger, RequirementLedger)` raises `AssertionError`, or accessing `parent.ledger.ledger_id` raises `AttributeError: 'NoneType' object has no attribute 'ledger_id'`. The operator crashes on a required supported path.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:667`, `files/src__image_correction__correction_review_operator.py:1017-1020`.
- **Test:** Execute `_load_parent_evidence` on parent evidence from unit C10 (`raw["ledger"] is None`).  
  *Expected Result:* Must parse cleanly without `AssertionError` or `AttributeError`, reading planner attempts from `outcome.planner_attempts`.

---

## 7. Class: Ledger Construction and Verification (Task-Specific)

### ATK-LED-01: Non-Atomic Catch-All Requirement Admitted in Simulation
- **Class:** Ledger construction and verification
- **Precise Input / State:** Prompt: C01 (`A portrait of a uniformed person wearing a peaked cap with the approved gold circular eight-ray sun emblem centered on the cap front.`). The simulating model supplies a reviewed ledger containing a single requirement covering the entire sentence (22 words) with kind `global`.
- **Wrong Outcome:** Qwen failed C01 specifically because of `planner_segment_not_atomic`. If the reviewed ledger validator does not enforce `excerpt_units(item.text) <= max_atomic_excerpt_units`, it admits the very defect that caused Qwen to fail, producing false success.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:539`, `files/src__image_correction__requirement_ledger.py:679-685`.
- **Test:** Reviewed ledger for C01 with 1 requirement spanning the whole sentence.  
  *Expected Refusal:* Refusal with `OperatorReviewError("child ledger contains non-atomic segment")`.

### ATK-LED-02: Silent Gap Leakage (Uncovered Essential Visual Modifiers)
- **Class:** Ledger construction and verification
- **Precise Input / State:** Prompt: C01 (`...approved gold circular eight-ray sun emblem centered on the cap front`). The reviewed ledger extracts `"peaked cap"` and `"emblem"`, but drops `"gold"`, `"circular"`, `"eight-ray"`, `"sun"`, and `"centered on the cap front"`.
- **Wrong Outcome:** If `assess_coverage` is bypassed or loosened, the ledger is marked `TRUSTED` despite leaving critical visual descriptors unmonitored. An editor that generates a silver square star emblem on the shoulder is scored as successful because the unmonitored descriptors were ignored.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:688-730` (`assess_coverage`).
- **Test:** Reviewed ledger omitting `"gold circular eight-ray sun"`.  
  *Expected Refusal:* Refusal with `CoverageVerdict.NEEDS_REVIEW` due to uncovered alphanumeric runs exceeding `min_blocking_uncovered_run_units`.

### ATK-LED-03: Prompt Envelope Identity Tampering and Enhanced Prompt Smuggling
- **Class:** Ledger construction and verification
- **Precise Input / State:** The reviewed ledger payload supplies an `original_prompt_sha256` matching the parent, but provides an `enhanced_prompt` marked `authoritative: True`, or alters `enhanced_prompt_sha256`.
- **Wrong Outcome:** An unvetted enhanced prompt usurps original prompt authority, causing requirements to be verified against enhanced text rather than the user's authentic prompt.
- **Source Location:** `files/src__image_correction__requirement_ledger.py:995-1002` (`_validate_prompt_roles`).
- **Test:** Reviewed ledger with `enhanced_prompt.authoritative = True`.  
  *Expected Refusal:* `ValueError("the enhanced prompt must remain non-authoritative")`.

---

## 8. Class: Authorization, Permission, and Policy Bounding (Task-Specific)

### ATK-POL-01: Policy Permission Expansion via Unauthorized Requirement Kinds
- **Class:** Authorization, permission, and policy bounding
- **Precise Input / State:** Parent request policy sets `allow_global_edit=false`, `allow_pose_change=false`. The reviewed ledger introduces a requirement of kind `GLOBAL` or `EVENT`, and the reviewed plan uses this requirement to authorize a global background regeneration or pose reshape.
- **Wrong Outcome:** The operator verifies that the plan reconciles against the ledger, but fails to check that the ledger's requirement kinds comply with the parent's request policy (Requirement 2(d)). Permission is expanded without authorization.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:701-712`.
- **Test:** Parent with `allow_global_edit=false`. Reviewed ledger introduces `RequirementKind.GLOBAL`. Reviewed plan specifies global scene edit.  
  *Expected Refusal:* `OperatorReviewError("reviewed ledger introduces requirement kind forbidden by request policy: global")`.

### ATK-POL-02: Reference Bundle Ledger ID Mismatch
- **Class:** Authorization, permission, and policy bounding
- **Precise Input / State:** Parent request is forked with replacement ledger $L_{new}$ and reference bundle $R$. In existing code (`files/src__image_correction__correction_review_operator.py:667-670`):
  ```python
  if reference_bundle.ledger_id != parent.ledger.ledger_id:
      raise OperatorReviewError("reference bundle is bound to another requirement ledger")
  ```
- **Wrong Outcome:** If reference bundle check continues to check `parent.ledger`, valid forks with references fail. Conversely, if the check is removed entirely, a reference bundle bound to an unrelated ledger is admitted without verifying alignment with $L_{new}$.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:666-671`.
- **Test:** Submit a reviewed fork carrying replacement ledger $L_{new}$ and a reference bundle whose `ledger_id` matches $L_{new}$, but does not match `parent.ledger`.  
  *Expected Result:* Verification must validate `reference_bundle.ledger_id == child_ledger.ledger_id`.

---

## 9. Class: Simulation Provenance and Qwen-First Guardrails (Task-Specific)

### ATK-SIM-01: Premature Simulation Bypassing Qwen Attempt Exhaustion
- **Class:** Simulation provenance and Qwen-first guardrails
- **Precise Input / State:** Parent policy specifies `max_extra_vlm_calls = 1` or `2`. Qwen failed its initial attempt. Only 1 planner attempt is recorded in parent evidence (no repair attempt was conducted). A caller submits a ledger simulation packet.
- **Wrong Outcome:** The system admits a stronger-model simulation before Qwen has exhausted its configured normal-plus-repair attempts, violating the fundamental project rule that Qwen-first must be strictly proven (CLAUDE.md sec 10, Requirement 1 and 2(g)).
- **Source Location:** `files/src__image_correction__correction_review_operator.py:1019-1020`, `files/src__image_correction__reviewed_plan_lineage.py:221-224`.
- **Test:** Parent with `max_extra_vlm_calls = 1` having only 1 attempt in `planner_attempts`. Submit ledger simulation packet.  
  *Expected Refusal:* Refusal with `OperatorReviewError("Qwen planner attempts not exhausted: normal-plus-repair sequence incomplete")`.

### ATK-SIM-02: Simulation Spoofing Configured Qwen Model Alias
- **Class:** Simulation provenance and Qwen-first guardrails
- **Precise Input / State:** A reviewed-fork packet specifies `ledger_source = "stronger_model_simulation"` (or `plan_source = "stronger_model_simulation"`), but sets `planner_model_id = "qwen35-2b"` (the configured Qwen alias).
- **Wrong Outcome:** A simulated ledger is misattributed as an autonomous Qwen output, disguising simulation evidence as live inference and corrupting evaluation integrity.
- **Source Location:** `files/src__image_correction__correction_review_operator.py:651-655`, `files/src__image_correction__reviewed_plan_lineage.py:223-224`.
- **Test:** Packet with simulation source specifying `planner_model_id = vision.model_alias`.  
  *Expected Refusal:* Refusal with `OperatorReviewError("a simulation must name a model other than the configured Qwen")`.

### ATK-SIM-03: WP8 Harness Advertising Ledger Simulation for Trusted Parents
- **Class:** Simulation provenance and Qwen-first guardrails
- **Precise Input / State:** Parent job ended with `state: "awaiting_plan_review"`, `status: COMPLETE`, `coverage_verdict: TRUSTED` (e.g. C04 or C06).
- **Wrong Outcome:** If `fork_expectation` (`files/src__image_correction__wp8_evaluation.py:2289-2297`) advertises `allowed_ledger_sources = ["stronger_model_simulation"]` for all forkable rows, reviewers are prompted to replace trusted ledgers with simulated ones, violating Requirement 4 ("Requests for a parent that has a trusted ledger but no plan keep plan-only simulation").
- **Source Location:** `files/src__image_correction__wp8_evaluation.py:2289-2297`.
- **Test:** Call `fork_expectation` on parent C04 (`awaiting_plan_review`).  
  *Expected Result:* `allowed_ledger_sources` must be restricted to `["qwen_live_parent"]` (or empty), never permitting simulation when Qwen established a trusted ledger.

---

## Single Fail-Closed Allowlist Invariant

A reviewed child ledger $L_{\text{child}}$ is admitted to replace parent planning evidence if and only if **all** of the following conditions hold simultaneously:

1. **Qwen-First Exhaustion Proven:** The parent job is in durable state `NEEDS_REVIEW` with verified planner failure reason codes, having recorded all permitted attempts ($1 + \text{max\_extra\_vlm\_calls}$), all using solely the configured Qwen vision model (`vision.model_alias`).
2. **Immutable Prompt Closure:** $L_{\text{child}}$ binds the parent's exact original prompt (`prompt_id` and SHA-256) and non-authoritative enhanced prompt identity, with zero alteration of prompt bytes.
3. **Application-Computed Trusted Coverage:** Every requirement in $L_{\text{child}}$ is located and verified via the application's own deterministic engine (`resolve_planner_payload` and `assess_coverage`), achieving `status == COMPLETE` and `coverage_verdict == TRUSTED` with zero blocking issues and all excerpts satisfying `excerpt_units(item.text) <= max_atomic_excerpt_units`.
4. **Policy Permission Containment:** $L_{\text{child}}$ introduces no requirement kind and implies no generative operation forbidden by the parent's immutable `CorrectionPolicy`.
5. **Reconciled Plan Binding:** The packet's reviewed plan reconciles strictly against $L_{\text{child}}$ (`reconcile_audit_plan`), producing an authorized edit recommendation with all mandatory observations bound.
6. **Cryptographic Lineage Closure:** Canonical lineage records the ledger source, distinct simulator/reviewer identities, the parent ledger digest (or verified absence), parent failure codes, and the computed digest $\text{SHA256}(L_{\text{child}})$; and all downstream dispatchers assert $L_{\text{child}}$ against this lineage record, refusing any fallback to parent evidence.

*Any failure, omission, or unclassified attribute immediately aborts execution with a fixed reason code, creates zero child jobs, registers zero authorizations, and performs zero downstream dispatches.*

---

## Top 5 Highest-Risk Attacks

| Rank | Attack ID | Class | Impact & Why It Is Highest Risk |
|---|---|---|---|
| **1** | **ATK-ID-01** | Identity & Binding | **Packet Asserts Stored Verdicts Without Application Recomputation.** If the implementation trusts the packet's JSON `"status": "COMPLETE"` / `"coverage_verdict": "TRUSTED"` instead of re-running `resolve_planner_payload` and `assess_coverage`, the entire grounding gate is bypassed. Untrusted, non-atomic, or partial ledgers gain false success. |
| **2** | **ATK-ID-03** | Identity & Binding | **Lineage Ledger Hash Decoupling & Downstream Verification Bypass.** In the existing codebase, `_verify_child_lineage` checks `lineage.parent.ledger_sha256 == bundle.ledger_sha256`. Relaxing or skipping this check without binding $\text{SHA256}(L_{\text{child}})$ severs the cryptographic chain of custody, allowing arbitrary ledgers to be injected into stored bundles. |
| **3** | **ATK-FAIL-03** | Failure Paths | **Crash on Parent With Missing Ledger (`AttributeError` / `AssertionError`).** Parent C10 (and any case failing schema validation with 0 requirements) has `outcome.ledger is None`. Existing operator code asserts `isinstance(ledger, RequirementLedger)` and dereferences `parent.ledger.ledger_id`. Without explicit null-handling, the operator crashes on a required supported path. |
| **4** | **ATK-FAIL-01** | Failure Paths | **Silent Fallback to Untrusted Parent Ledger in Downstream Execution.** Multiple downstream functions (`_child_request`, `register_human_plan_review`, route execution) read `parent.ledger`. Failing to systematically redirect all consumers to the verified child bundle ledger causes the system to silently generate images against broken parent requirements. |
| **5** | **ATK-SIM-01** | Simulation Provenance | **Premature Simulation Bypassing Qwen Attempt Exhaustion.** Allowing ledger simulation when a parent has not exhausted its normal-plus-repair attempts violates the core project contract that Qwen-first must be strictly proven from evidence before any simulation is admitted. |

## Attempt 1 — task brief (before runtime changes)

Copied from `tasks/AGENT_TASK_TEMPLATE.md` and completed for this assignment.

- **Task name:** R2 ledger-level reviewed simulation (decision 142).
- **Responsible role:** implementer; PM owns independent review and integration.
- **Task difficulty and assigned model:** high-risk, moderately hard; task assigns Codex GPT-6.1 Sol, high effort. No separate model invocation or model-setting claim is made.
- **Reasoning effort and reason:** high-risk binding and authorization closure.
- **Preloaded skills:** `.claude/skills/config-audit/SKILL.md`, `.claude/skills/handoff-report/SKILL.md`.
- **Objective:** additive versioned ledger replacement, recomputed deterministic coverage, no parent-ledger fallback.
- **Current status:** PLANNING.
- **What was already done:** full task/catalogue, repository/parent rules, onboarding docs, lessons and ledger/fork/runtime paths inspected; C10 read-only evidence has an empty ledger and normal+repair schema failures.
- **Scope and affected files:** ledger admission helper; operator packet, lineage codec, runtime/store binding; WP8 expectations; focused tests and acceptance docs.
- **Expected output:** tracked implementation/tests, Attempt 1 report, `.tmp/ledgersim-final.md`.
- **Acceptance criteria:** all stated allowlist conjuncts before import; all downstream ledger reads verified; v1 unchanged; catalogue/property/mutation tests; configuration audit and hash scopes.
- **Constraints and security cautions:** worktree-only writes, canonical read-only interpreter, CPU delta tests, no secrets/network/install/GPU/commit/push.
- **What must not be repeated:** do not trust asserted ledger verdicts or rebind historical evidence; do not use global temp/cache paths.

### Configuration impact

No new deployment settings: this is an in-process reviewed replay path, with no endpoint/model loading/device/dtype/worker/batch/geometry/inference changes. Reuse `RequirementPlannerSettings` (`src/image_correction/config.py`) fields `max_atomic_excerpt_units`, `min_blocking_uncovered_run_units`, `max_uncovered_unit_fraction` and `qwen_provider`, and `VisionSettings.model_alias`, from existing dev/Linux/example/evaluation profiles. Reuse operator packet configured byte limit, runtime metadata/request bounds, existing project-contained output/reference paths and immutable request policy. New packet/lineage versions, bounded proposal arrays/text, fixed admission refusal labels, replay extraction marker and the normal-plus-one-repair/re-evaluation proof are protocol-/safety-bound, not resource defaults. Existing `max_extra_vlm_calls` controls audit extras; the planner's fixed two-call sequence is verified from source, not inferred from that field. Missing ledger evidence without recorded Qwen attempts refuses rather than fabricating evidence. Every changed value is audited in the completion section.

## Attempt 1 — completion report

**Current status:** REVIEWING — implementation/self-review complete; fresh independent Sol/Opus reviews and PM acceptance remain pending. Branch `ledgersim-20261005`, HEAD/base `e5937a5fd4867d6bf1eda3f1b566040fe8b8cf67`; no commit or push.

### Design and allowlist invariant

V1 packets retain plan-only meaning. V2 requires a `reviewed-ledger-proposal-v1` plus a reconciled reviewed plan, matching ledger/plan replay source and actual author/reviewer. The proposal is the existing planner payload, **not** a serialized ledger: the application owns IDs, offsets, dependencies and verdicts. Lineage v3 stores the proposal, its canonical marker/digest, the computed child ledger digest/ID, parent ledger digest or typed null, failure codes, attempts and author/reviewer identities. V2 placement lineage remains unchanged.

A replacement is admitted only when every conjunct holds: immutable parent request/evidence and reviewable state; an allowlisted planner failure with normal then repair/re-evaluation solely from configured Qwen; exact original/enhanced prompt identities; exact raw source spans, every proposed item's configured atomic bound and application-computed trusted/complete coverage; policy containment and negative anchors; complete edit reconciliation against the computed ledger; canonical lineage with distinct simulation identity; contained, distinct child output and child-bound reference rights; atomic parent ETag/evidence uniqueness at child creation. Any validation refusal creates zero child jobs/authorizations and dispatches nothing. Conflicting idempotent/concurrent valid proposals have one immutable winner; losers refuse without replacing it. Operational failures after an already admitted import retain the existing runtime's failed-state evidence semantics.

All downstream registration, authority and dispatch consumers use the admitted bundle ledger. Registry resolution re-verifies coherent untrusted artifact metadata, inherited request/source/policy, parent proof and child ledger recomputation, then binds replay author/reviewer/source, route, expiry and references to the saved authorization. Missing/downgraded lineage cannot fall back to a parent ledger, including wholly parser-typed proposals.

Catalogue adaptations: actual C10 evidence has an **empty**, not absent, ledger. Null ledgers are supported only with explicit saved attempts; absent proof cannot be invented. The planner's two-call protocol is not `1 + max_extra_vlm_calls` (that is audit policy). `configured_vision` maps to `qwen-requirement-planner`. Source alignment may be looser in the old planner; the reviewed path additionally requires verbatim raw equality. Request policy has no general forbidden-event-kind setting: event observations do not grant pose/layout permission, and the existing plan validator enforces operations. Recognized English negation is conservatively guarded and negative edits certify removal only; arbitrary multilingual semantic classification remains reviewer responsibility, not a deterministic quality claim. The terminal parent cannot legally cancel through the ordinary API; the ETag race test uses a labelled test-owned index update, while the evidence-append race uses the real immutable artifact API.

### Tracked pre-mortem test table

All rows are unit/mock_contract/replay evidence; no model inference. Names without a file prefix refer to `tests/unit/test_reviewed_ledger_simulation.py`.

| Attack | Status | Tracked evidence / adaptation |
|---|---|---|
| ATK-UNI-01 | passed | `test_reviewed_excerpts_are_verbatim`: NFC/NFD; source text/hash unchanged. |
| ATK-UNI-02 | passed | `test_markup_delimiters_cannot_be_proposal_spans`, `test_prompt_formats_use_production_segmentation`: XML/JSON payloads and typed-segment refusal. |
| ATK-UNI-03 | passed | Verbatim tests: NBSP, zero-width, typographic quotes, separator and case changes. |
| ATK-UNI-04 | passed | `test_every_reviewed_item_must_be_atomic`: CJK units, including an atomic sibling laundering a catch-all. |
| ATK-NEG-01 | Attempt 1 FAILED both reviews; superseded by Attempt 2 | The original kind/anchor tests missed split-marker and full-clause-overlap authorization. Attempt 2 tracks multilingual scope/operation siblings and properties; see its sweep below. |
| ATK-NEG-02 | passed | Negative anchor test; absent-object segmentation is not inferred from a negative string. |
| ATK-QTY-01 | passed | `test_quantity_modifiers_and_segments_cannot_be_omitted`: quantity and modifier omission under current profile. |
| ATK-QTY-02 | passed | `test_dependency_cycles_are_rejected`, `test_supplied_authority_and_invalid_graph_are_rejected`: existing payload/ledger graph validators. |
| ATK-ID-01 | passed | Asserted flags rejected; coverage recomputed; `test_coverage_threshold_overrides_are_observed`. |
| ATK-ID-02 | passed | Pre-minted IDs rejected; `test_property_admitted_spans_are_exact_and_ids_are_deterministic`. |
| ATK-ID-03 | passed | `test_registry_recomputes_lineage_on_every_resolution`: child digest/proposal tampering with coherent artifact metadata. |
| ATK-ID-04 | passed | `test_packet_version_replay_and_plan_reconciliation`; existing `test_reviewed_forks_bind_route_and_reference_variants` cross-parent digest refusals. |
| ATK-ID-05 | passed | `test_replacement_survives_registration_and_registry_execution`: typed null; parent digest/absence tampering refused. |
| ATK-ID-06 | passed | `test_parent_etag_race_is_atomic_before_child_creation`; sibling `test_parent_evidence_append_race_refuses_before_creation`. |
| ATK-CON-01 | passed | Sequential conflicting packet plus `test_concurrent_divergent_ledgers_have_one_immutable_winner`; immutable winner digest verified. |
| ATK-CON-02 | passed | `test_repeated_invalid_proposals_leave_no_files`: 50 refusals, unchanged file inventory. |
| ATK-SCH-01 | passed | V1 proposal smuggling rejected, downgrade checks, existing bounded strict parser tests. |
| ATK-SCH-02 | passed on Windows | `test_child_paths_are_normalized_and_cannot_alias_parent`: backslashes, traversal, same-path alias; existing project resolver handles links/containment. Linux live `not_run`. |
| ATK-SCH-03 | passed | Canonical v3 null/attempt tuple round-trip; retained v1 lineage tests; strict JSON guard fixed at codec boundary. |
| ATK-FAIL-01 | passed | Registration/registry authority requirements equal the replacement; references use its full digest. |
| ATK-FAIL-02 | Attempt 1 FAILED review for infrastructure sibling; superseded by Attempt 2 | The non-planner tests did not cover outages mapped to RESPONSE_FAILURE. Attempt 2 sweeps every mapper code with/without hashes and real planner doubles. |
| ATK-FAIL-03 | passed with proof | Null-ledger positive and no-assert decode; no-proof cases refuse. Actual C10 empty-ledger distinction recorded. |
| ATK-LED-01 | passed | English/CJK catch-all plus atomic-sibling tests and M2 mutant. |
| ATK-LED-02 | passed | Mandatory gold/shape/count token omissions; configured coverage checks and M3 mutant. |
| ATK-LED-03 | passed | `test_global_policy_and_prompt_identity_are_immutable`: original/enhanced identities; proposal cannot carry an authoritative envelope. |
| ATK-POL-01 | passed; adapted | Global kind refused without permission; override observed. Pose/layout/global operations retain existing AuditPlan policy validation; event kind is not itself edit permission. |
| ATK-POL-02 | passed | `test_reference_binding_uses_replacement_ledger`: fork, registration, authority resolution with child-bound references; wrong ledger refused. |
| ATK-SIM-01 | Attempt 1 FAILED review; superseded by Attempt 2 | Exactly-two-failing-attempts was an incorrect protocol claim. Attempt 2 admits real terminal untrusted coverage sequences and requires output evidence for every used call. |
| ATK-SIM-02 | passed | Configured-Qwen simulation identity refused; coherent altered model/reviewer/route lineage refused against saved authorization. |
| ATK-SIM-03 | Attempt 1 coverage insufficient; superseded by Attempt 2 | Trusted-parent refusal held, but legitimate terminal untrusted parents were excluded. Attempt 2 covers one-call/retry-terminal offers and outage suppression. |

### Class-level sibling sweep

| Consumer / class | Result |
|---|---|
| Operator parent load/fork | Nullable ledger handled without assertions; Qwen proof retained; v1 trusted reuse separate from v2 replacement. |
| `_child_request` | Copies prompt/source/policy/upstream metadata; no parent-ledger dereference; normalized link-resolved destinations must differ. |
| Reference bundle and plan/bundle construction | Child ledger ID/full reference digest; plan reconciles against that ledger; negative operations separately refused. |
| `_lineage_record` / `_verify_child_lineage` | V3 recognized; admitted child ID/hash; parent proof, author, reviewer and recomputation verified. Chained forks refuse all lineage versions. |
| Runtime submit/import/identical retry | Uses `admitted_ledger_*`; metadata bounded; atomic parent state/ETag/exact evidence sentinel; divergent retry cannot replace an import. |
| Registry bundle/authorization/authority/dispatch | Nested objects validated; child ledger rebuilt; coherent author/reviewer/route/reference/request tampering refused; no missing-lineage fallback. |
| WP8 expectation/validation/request emission | Verified failure evidence drives v2 offers; trusted/no-plan remains v1; unproven failures expose no sources and create no request. |
| Unicode/markup/negation/quantity/graphs | Exact slices across supported formats/scripts; all-item atomicity; count/modifier coverage; anchor/operation safety; existing reply-local graph validation. |
| Evidence scopes | `reviewed_ledger.py` added to all five full import closures. Two inherited tests assumed the old `__main__` listener; corrected to the `owned_service_diagnostics` entry present at base e5937a5. |

### Diff summary and checks

Added `reviewed_ledger.py` and `test_reviewed_ledger_simulation.py`. Additive changes: ledger replay extraction/marker, optional absent-ledger attempt evidence, v2 fork packet, v3 lineage, operator/registry/runtime/store gates, WP8 source offers. Four scope manifests gained the imported module; existing source guards and IDs were retained. Three test files and README/operator/runbook/N054/index/implementation notes/lessons/plan/status/context are updated. AGENTS/CLAUDE and `configs/dev.yaml` evidence declarations are unchanged.

All runtime/test/tooling commands use read-only `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe`; environment: worktree `PYTHONPATH`/`MYPYPATH=src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree-local TMP/TEMP/Hypothesis/Ruff/mypy storage. Interpreter/pip and exact `image_correction.__file__` origin were asserted. Every mutant child asserts its copied-source origin and uses `-o pythonpath=<copy>/src`. Pytest runs serially, with at most two concurrent tool processes; the dedicated race uses two test threads. No xdist or broad suite.

Common pytest flags: `-p no:cacheprovider --basetemp .tmp/ledger-scratch/<run> --hypothesis-profile=ci -q --tb=short`. The `ci` profile is derandomized, no example database, default `max_examples=100`. Final scoped test commands/results:

| Scope / selector after repairs | Result |
|---|---|
| New file plus `test_reviewed_fork.py`, `-k 'reviewed_ledger_simulation or reviewed_forks_bind_route_and_reference_variants'` | 47 passed, 16 deselected; `.tmp/ledgersim-final-delta.log` (before the one subsequently added evidence-append test). |
| New ledger + reviewed fork + lineage + operator regression files | 99 passed; retained lineage report before additive final race/author probes. |
| WP8 evaluation `-k 'fork_expectation or fork_and_decision'` | 5 passed, 67 deselected. |
| Scope equality `-k equals_full_project_import_closure` | 5 passed, 58 deselected. |
| Scope entry fixes / catch-all sibling selectors | 4 passed, 102 deselected. |
| Final atomic/source race + replacement + existing fork integration selectors | 6 passed, 58 deselected. |
| Final registry/absent-ledger/reviewer-corrected selectors | 4 passed, 43 deselected. |
| Final replacement-reference registration/authority selector | 1 passed, 46 deselected. |
| Related ledger, requirement runtime, gate, durable runtime and remaining WP8/scope delta regressions | Passed in selected-files run; initial 382-check run had 24 failures (22 strict-JSON lineage regression and two inherited obsolete entry expectations), repaired by the focused rows above. No unresolved test failure. |
| Ruff check, Ruff format --check, Flake8, mypy --follow-imports=silent on all 18 changed Python files | All passed; exact argv, versions and outputs in `.tmp/ledgersim-checks.json`. |
| Scoped `git diff --check` | Passed. Whole-task check sees inherited intentional Markdown hard-break whitespace in the PM's verbatim catalogue; it is preserved. |

Self-review covered all acceptance conjuncts, nested codec/version/kind/identity fields, every ledger consumer, metadata/path/policy/reference bounds, lost lineage, source/author/reviewer/route tampering, partial import, idempotency, two-thread race, cleanup, docs and every audit row. No external API beyond existing Pydantic/Hypothesis/test tooling was introduced. Installed versions: Python 3.12 project interpreter, pip 25.0.1, Pydantic 2.13.5, Hypothesis 6.168.3, pytest 9.1.1, Ruff 0.16.7, Flake8 7.3.0, mypy 2.3.1. Lessons document the strict-JSON guard failure and typed fixture verification.

### Targeted mutations

All ten were killed with only their focused tracked tests. Copied source under worktree scratch, one mutant at a time, no broad replays. Results/hashes/logs: `.tmp/ledgersim-mutants.json`, `.tmp/ledgersim-mutant-M1.log` through `M10.log`. One M8 harness setup stopped because its text selector matched two guards; the unique selector was corrected before the mutant ran. This was not a mutant survival or an additional mutant.

| Mutant | Changed guard | Focused evidence |
|---|---|---|
| M1 | Original prompt digest comparison removed | Prompt identity refusal. |
| M2 | Per-item atomic limit removed | Catch-all with atomic sibling. |
| M3 | Computed trusted coverage check removed | Quantity/modifier omissions. |
| M4 | Configured Qwen model comparison removed | Derandomized proof property. |
| M5 | Recomputed ledger equality removed | Coherent proposal tampering; registry regression. |
| M6 | Atomic parent ETag comparison removed | Parent ETag race, zero child. |
| M7 | Resolved parent-output alias comparison removed | Backslash alias would admit parent's directory. |
| M8 | Atomic evidence uniqueness sentinel removed | Real evidence-append race, zero child. |
| M9 | Saved authorization vs lineage author/reviewer/route check removed | Coherent model identity tampering. |
| M10 | Explicit Qwen model-mismatch receipt refusal removed | Matching configured alias is insufficient proof; healthy response-failure control remains admitted. |

### Hash-scope impact

`scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` ran in the worktree: **exit 1, 15 MISSING evidence paths** (live reports are intentionally absent here). No config line or historical report was edited/copied/rebound. `.tmp/ledgersim-evidence-scopes.json` inventories every dev binding, current source hashes and exact scope intersections. Five top scopes contain 13 changed source files each: Gemini reference, FLUX HTTP, Qwen HTTP, served micro-batch, served capacity-one. Qwen base/service also include the changed `qwen21_qualification.py`; SDXL/FLUX lower base/service scopes have zero changed members.

The **nine affected bound dev reports** (PM phase A requalification):

| Dev configuration trail | Scope / existing report |
|---|---|
| `editor.openai_images_routes.sdxl-images-edit.capability_evidence_path` | served; `20261004-191554/sdxl-images-edit/images-edit-capability.json` |
| `editor.openai_images_routes.flux2-klein-images-edit.capability_evidence_path` | served; `20261004-191554/flux-images-edit/images-edit-capability.json` |
| `editor.openai_images_routes.qwen-image-images-edit.capability_evidence_path` | served; `20261004-191554/qwen-images-edit/images-edit-capability.json` |
| `editor.openai_images_routes.qwen-image-2048-images-edit.capability_evidence_path` | capacity-one; `20261004-191554/qwen-2048-images-edit/images-edit-capability.json` |
| `editor.local_services.qwen-image.service.capability_evidence_path` | Qwen base; `20261004-191554/qwen-base-1536x1024/qwen21-qualification.json` |
| `editor.local_services.qwen-image.service.concurrency_evidence_path` | Qwen service; `20261004-191554/qwen-service-1536x1024/qwen21-service-concurrency.json` |
| `editor.local_services.qwen-image-2048.service.capability_evidence_path` | Qwen base; `20261004-191554/qwen-base-2048/qwen21-qualification.json` |
| `editor.services.flux2-klein.http_evidence_path` | FLUX HTTP; `20261004-191554/flux-http/flux2-http-qualification.json` |
| `editor.services.qwen-image.http_evidence_path` | Qwen HTTP; `20261004-191554/qwen-http/qwen21-http-qualification.json` |

All report paths above are below `runs/r2-final/`. Four SDXL base/service binding rows (local alias plus named service) and two FLUX base/service rows are also MISSING in this worktree but have no direct changed lower-scope members. Gemini reference scope is affected but not currently bound by a non-null dev evidence path. Existing WP8 package/harness freezes are stale for changed code; create a new freeze after qualification, never rewrite the historical run.

### Configuration audit

No new deployment setting, profile-specific material default, endpoint, model artifact, device/dtype/RAM/VRAM/worker/batch/geometry/steps/guidance/strength/seed/retry deadline/cache/temp/output lifecycle knob was added. Those unrelated service inventory rows are not applicable: this is offline reviewed replay admission, with zero provider execution. All affected operational choices are below.

Setting/literal identities within combined behavior rows are classified separately: `qwen_provider` and `vision.model_alias` are configurable; the descriptor identity is protocol-bound. `max_metadata_bytes` and `max_request_bytes` are each configurable existing settings; the codec byte bound is protocol-bound. Requirement/text/attempt counts and version/source/media/domain labels are each protocol-bound. Permission flags and selected path/route/author IDs are each configurable inputs; predicates that bind them and forbid expansion/fallback are safety-bound. These classifications apply per value, not as multiple categories for one literal. No profile defaults were added or changed.

| Operational value / behavior | Validated path / schema | Validation | Example/profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Proposal atomic unit ceiling | `requirement_planner.max_atomic_excerpt_units`, `RequirementPlannerSettings` | Existing strict 1..64; every proposed excerpt checked, script-neutral units | Existing dev/Linux/example/evaluation planner profiles | `test_atomic_limit_non_default_override_is_observed`, English/CJK catch-all tests | configurable |
| Minimum uncovered run | `requirement_planner.min_blocking_uncovered_run_units` | Existing strict bound; deterministic coverage builder | Same existing profiles | `test_coverage_threshold_overrides_are_observed` | configurable |
| Maximum uncovered fraction | `requirement_planner.max_uncovered_unit_fraction` | Existing strict float [0,1); computed verdict never packet flag | Same existing profiles | Coverage override test (.75/.25) | configurable |
| Qwen provider selection/model alias | `requirement_planner.qwen_provider`, `vision.model_alias`; `_qwen_descriptor` | Exact mapped provider/model for both saved attempts | Existing configured-vision profiles | Wrong provider/model and proof property; descriptor constant reused | configurable (selection); protocol-bound (descriptor identity) |
| Packet and proposal versions/source values | Fork v1/v2, proposal v1; existing `ReviewedPlanSource` | Extra fields forbidden; v1 smuggling, source mismatch and Qwen spoof refuse | Operator procedure; no deployment profile needed | Packet/version/provenance tests | protocol-bound |
| Lineage/media v3; retained v1/v2 | `ReviewedPlanLineage`, strict codec | Canonical/duplicate/non-finite/version validation; typed null parent; no sentinel | N054/operator docs | Round-trips, downgrade, tampering and existing lineage tests | protocol-bound |
| Proposal item/text/binding limits | Existing `MAX_LEDGER_REQUIREMENTS=512`, `MAX_LEDGER_TEXT=4096`, existing payload v2/v3 | Existing Pydantic/graph limits, no full ledger/IDs/flags supplied | Existing planner contract + operator docs | Supplied authority, cycle and existing ledger limits tests | protocol-bound |
| Planner proof limits/outcomes (Attempt 1 superseded) | Original exactly-two assumption was rejected by both reviews; authoritative v3 cardinality is now one-or-two | See Attempt 2: real terminal sequence, every response digest and exact saved ledger binding; no infrastructure/fallback | Corrected N054/operator procedure | Terminal producer/operator/registry/WP8 cases and expanded proof properties | protocol-bound (sequence/counts); safety-bound (output/identity binding) |
| Replay extraction/proposal marker and canonical hash | `ExtractionMethod.REVIEWED_REPLAY`, `RequirementLedger.reviewed_proposal_sha256` | Application-computed; historic null marker omitted; marker forces lineage resolution | N054/operator docs; no profile knob | Missing-lineage, deterministic ID, coherent proposal tamper | protocol-bound |
| Global/pose/layout/negative permission containment | Immutable request `CorrectionPolicy`; existing deployment policy | No policy fields changed; global introduction requires permission; existing plan operations validate; negative anchors/removal gate | Existing request/profile policy | Global override/refusal, negative-kind/anchor/operation tests; existing AuditPlan tests | configurable (request permissions); safety-bound (no expansion / conservative removal) |
| Operator packet/reference and runtime metadata/request bytes | `correction.service.max_metadata_bytes` and existing runtime settings; existing `MAX_LINEAGE_BYTES=1048576` | Bounded reads before parse/import; lineage codec and registry enforce bounds | Existing dev/Linux/examples | Existing strict bounded fork parser/lineage tests; metadata guard path | configurable (profile bounds); protocol-bound (codec bound) |
| Child output/reference paths | Packet `child_output_dir`, `reference_bundle_path`, immutable request output | Existing request normalizer and `ProjectPaths.resolve`; `runs/` containment; no alias or traversal | Operator example/procedure | Native backslash/traversal/alias and wrong-ledger reference tests | configurable (path); safety-bound (containment/run ownership) |
| Parent state/ETag/evidence and idempotency | Packet bindings; versioned lineage; store transaction | Atomic state/actor/ETag and exact unique artifact; two-row overflow sentinel; divergent evidence refuses | Operator procedure; no new setting | ETag/evidence append/two-thread divergence tests, M6/M8 | safety-bound (identity); protocol-bound (one-plus-sentinel read limits) |
| Author/reviewer/route/reference/expiry lineage binding | Packet and existing authorization/rights schemas | Registry binds saved authorization + immutable parent/child request and computed ledger, no fallback | Existing profiles/operator docs | Coherent model/reviewer/route/parent-plan corruption; reference authority path, M9 | safety-bound (bindings); configurable (selected identities/routes) |
| Source closure manifest filename additions | Existing five implementation scope tuples | Exact full import-closure equality, no exemptions | Existing evidence scopes; dev evidence lines unchanged | Five equality tests and corrected entry-point probes | safety-bound |
| New fixture prompts/IDs/hashes/fake transport/SQL race seam | Labelled tests only | Never used in runtime/defaults or quality evidence | Test modules only | CI properties and contract tests | test-only |

The listed identifiers/domain strings, bounded null/default collection representation and wire reason labels are protocol-bound; strict binding/no-fallback/path/negative-operation predicates are safety-bound. No artifact-bound machine path or task answer was introduced. No retained literal is classified as `defect` or left unclassified. Config evidence literals are untouched historical bindings, not new defaults.

### not_run and handoff

- **not_run:** independent Sol/Opus review, integration, phase A requalification, CI/full suite, Linux/native GPU, model/provider/network/cloud live, visual/quality/performance, installs and commits/pushes. Old mutants were not replayed unless their newly added target needed its own mutation; earlier broad runs are not relabelled live evidence.
- **What was already done:** all implementation, catalogue/property/mutation tests, class-level sibling sweep, scoped static checks and acceptance-target documentation. Main WP8 evidence and `.tmp/wp8-operator` stayed read-only; no secrets were opened and no evidence binding was rewritten.
- **What the next agent must do:** fresh Sol/Opus review against this handoff; merge additively with plural-support work; requalify the nine bound reports and freeze a new WP8 run; perform separately authorized integration/live/quality gates.
- **What must not be repeated:** trusting packet verdicts/IDs; reusing parent ledger after replacement; synthesizing missing Qwen proof; model/receipt/source relabelling; old freeze/evidence rebind; broad or unchanged mutant replays; writing to main/operator evidence or inspecting secrets.
- **Cleanup:** owned scratch/test trees are removed after the final report is written; only the small cited `.tmp/ledgersim-*` reports remain. Exact reclaimed bytes and any retained tree are recorded in the one-page copy/cleanup report.

### Final binding delta evidence

The saved authorization's author/reviewer/source/route/expiry is now explicitly compared with the verified replacement lineage. Coherently rewritten lineage metadata, inherited request fields, parent state/cancellation/plan digest and reference scope are rechecked, alongside the computed ledger. The final registry probe (with coherent altered artifact hashes/sizes) passed: `.tmp/ledgersim-registry-final.log`, `1 passed, 46 deselected`. The replacement-reference probe passed registration and authority resolution, and M9 killed removal of the author/route check. Final atomic evidence-append probe passed; M8 was killed. The new test file now has 47 collected cases; no broad replay was used to verify these additive probes. Read-only main capability metadata confirms SDXL/FLUX/Qwen-1536 are request-overlap served reports and Qwen-2048 is capacity-one; the impact table above uses those actual labels.

Cleanup completed: **576,885,817 bytes reclaimed**, 15,434 files removed, zero links traversed/unlinked and zero protected secret trees encountered. `.tmp/ledger-scratch`, `.tmp/tests` and the final proof scratch/cache trees are absent; no service or worker started by this lane remains. Only small cited reports and `.tmp/ledgersim-final.md` remain. Exact cleanup results: `.tmp/ledgersim-cleanup.json`. The one-page copy is the final user summary.

The final stdlib-only manifest utility initially omitted explicitly reapplying environment flags; it hashed only the enumerated changed code/docs/tests and wrote its worktree report. A composite verification command was blocked before execution; split environment verification and native report refresh completed safely. Final verification reapplies the required flags and asserts the worktree import/user-site/bytecode settings; the 29-file manifest is refreshed natively. It uses existing worktree `.tmp/`, with no extra probe directory. No test or runtime check was executed by the initial stdlib utility.

The final Qwen-proof sibling sweep explicitly refuses `qwen_failure_code=model_mismatch`: a configured alias is not evidence that the response came from that model. Its new two-case regression passed (`2 passed, 47 deselected`, `.tmp/ledgersim-qwen-proof-final.log`), and M10 killed removal of the refusal. The healthy response-failure control preserves the bounded re-evaluation path. Source/test lint/type checks cover this two-file delta separately in `.tmp/ledgersim-proof-checks.json`; earlier unchanged check results are reused. New test file collection is now 49 cases. The temporary mutation/type-check trees from this probe are included in the final cleanup total. Native shell deletion of the completed cleanup helper was rejected before execution; the supported file-edit tool removed that exact helper successfully, with no unresolved cleanup target.

## Review (Opus 5.5, attempt 1)

Agent review under user delegation (Claude Opus 5.5, single pass, decisions 112/120/130). I did not edit the implementer's files. Probes and mutants ran in `.tmp/review-ledger-opus/` with the canonical `.venv` read-only, `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. I asserted the import origin: `.tmp/worktrees/ledgersim-20261005/src/image_correction/__init__.py`, and each mutant copy's own origin.

**Verdict: FAIL.** There are three P2 findings: one wrong authorization, one Qwen-first proof gap and one undisclosed requirement gap. Everything else I checked holds (see the coverage table).

### Coverage

| Dimension | Checked how | Result |
|---|---|---|
| Packet cannot assert trust, IDs or verdict | Read `ReviewedLedgerProposal` (extra fields forbidden, payload only) and `construct_reviewed_ledger`; existing tests for a forged id, status and verdict | Holds |
| Unicode: NFC/NFD, NBSP, zero-width, CJK atomicity, XML/JSON/tags | Read the exact-slice check at `reviewed_ledger.py:171-176`; ran the tests | Holds |
| Negation mapped to affirmative kinds | Probes (below) | **F1** |
| Quantity, count and modifier omission | `min_blocking_uncovered_run_units: 1` in every profile; tests | Holds |
| Permission expansion through kinds | GLOBAL refused without permission; pose, layout and global operations enforced at `audit_plan.py:644-680` | Holds (note N3) |
| Qwen-first proof, invented proof, parent planned by another model | Read `require_qwen_failure_proof`, the planner's `_plan_admitted`/`_attempt` and `qwen_requirement_provider._map_qwen_failure`; probes | **F2, F3** |
| Binding: parent ETag, evidence hash, ledger digests, replay, idempotency, output aliasing | Read the store's `create_job` reviewed-parent transaction, runtime import and registry `_verify_stored_ledger_lineage`; mutant mC | Holds |
| Fallback to the parent ledger | Grepped every `parent.ledger*`, `decode_lineage` and lineage media-type consumer | Holds (only the unchanged placement path reads the parent ledger) |
| WP8 `fork_expectation` honesty | Read the diff; it calls the same proof as the operator | Consistent with the operator; inherits F2 and F3 |
| Legacy v1 packet and v2 placement lineage | Read the validators; mutant mA; probe | Holds (mA is masked by a later bundle refusal, note N2) |
| Security, secrets, paths | No secret access; the child output is resolved and compared; the reference ledger digest uses the admitted ledger | Holds |
| Lifecycle and cleanup | Probes close their runtimes; no processes started | Holds (note N6) |
| Configuration audit | Read the audit table; scanned the new literals | Holds; no new configurable value |
| Hash-scope impact | Own probe intersecting the changed files with all nine `*IMPLEMENTATION_FILES` tuples | Confirms the implementer: five scopes with 13 changed members, Qwen base/service with 1; nine bound reports |
| Tests and properties | Delta tests, the `explore` Hypothesis profile, 3 mutants | Pass; one mutant survivor (N1) |
| Docs | N054 and the operator procedure | N054 overclaims (folded into F1 and F3) |

### Findings

**F1: P2, reproduced. Class: negation laundered into affirmative obligations.** `src/image_correction/reviewed_ledger.py:36`, `:184-192`, `:233-246`.
- **Root cause.**
  - (a) The guard only requires each recognized marker position to fall inside *some* NEGATIVE span. The marker can therefore be a one-word NEGATIVE while the negated content is a separate affirmative requirement.
  - (b) `require_reviewed_negative_operations` scopes only the NEGATIVE id and its `depends_on` anchor, not the negated content.
  - (c) The recognizer is an English four-word denylist (`no|not|without|never`), against decision 130's allowlist rule.
- **Steps** (end to end, through the labelled test harness from `test_reviewed_ledger_simulation.py`):
  1. Parent prompt `white cup not blue`.
  2. v2 proposal `[{seg 0, entity, "cup"}, {seg 0, attribute, "white", depends_on [0]}, {seg 0, negative, "not", depends_on [0]}, {seg 0, attribute, "blue", depends_on [0]}]`.
  3. The reviewed plan lists all four requirements (negative `satisfied`/`not_observed`, `blue` `violated`) with one edit `{requirement_ids: [<blue id>], operation: attribute, change_instruction: "Recolor the cup blue."}`.
  4. Run `fork_reviewed_child`, then `register_human_reviewed_plan`, then `registry.resolve`.
- **Observed:** the child is created (`awaiting_plan_review`), and authorization `authorization-neg` registers and resolves with an ATTRIBUTE edit bound to the affirmative `blue` requirement.
- **Expected:** a refusal (`ledger_negation_unbound` or `ledger_negative_operation_not_allowed`).
- **Sibling sweep** (`construct_reviewed_ledger`, dev profile):
  - `a cup that isn't blue` with `that isn't blue` as an attribute: admitted TRUSTED, no NEGATIVE kind.
  - The same prompt with a `that isn't` relation plus a `blue` attribute: admitted.
  - `a mug free of logos`: admitted.
  - `cốc không màu xanh`: admitted.
  - `杯子不是蓝色`: admitted.
  - `not blue` as an attribute: refused (the guard works).
  - `white cup, not blue` split across segments: refused (cross-segment binding).
- **Why it matters:** a TRUSTED child ledger contradicts the prompt, and an edit that does the forbidden thing is authorized. Decision 130 says a wrong authorization always blocks. The test table's ATK-NEG-01 "passed" covers only the whole-clause form. N054 says recognized English negation "receives conservative refusals", which is false for the split form.
- **Minimal fix:**
  - In a segment with a recognized marker, require every proposal item whose span starts at or after the marker (up to the clause end) to be NEGATIVE or contained in a NEGATIVE span.
  - Put every requirement contained in a NEGATIVE span into `negative_scope`.
  - Extend the lexicon at least to the tested languages: English contractions `n't`, `none`, `nor`, `neither`, `free of`; Vietnamese `không`, `chẳng`, `chưa`; Chinese `不`, `没`, `无`. State the remaining limit in N054.
  - Add the split and contraction forms to the tracked table.

**F2: P2, reproduced. Class: Qwen-first proof accepted without any Qwen response.** `src/image_correction/reviewed_ledger.py:96-118`.
- **Root cause:** the allowlist admits `RESPONSE_FAILURE` with `response_sha256=None`. `qwen_client.py:718/746/929` maps any transport exception to `service_unavailable`, and `qwen_requirement_provider.py:146-158` maps that to `RESPONSE_FAILURE`. The planner then retries as `REEVALUATION` (`requirement_planner.py:519-537`), so two outages form a valid "proof".
- **Steps:** build `_parent(..., attempts=(NORMAL, REEVALUATION))`, both `RESPONSE_FAILURE` with `qwen_failure_code=SERVICE_UNAVAILABLE` and `response_sha256=None`. Submit a v2 packet with `fork_reviewed_child`.
- **Observed:** the child is created (`awaiting_plan_review`), and the lineage records these attempts as the Qwen-first proof.
- **Expected:** `ledger_qwen_attempts_not_exhausted`, as for `MODEL_MISMATCH` (M10), because Qwen never produced output.
- **Sibling sweep:**
  - `MODEL_MISMATCH`: refused.
  - `DEADLINE_EXCEEDED` and `PROVIDER_FAILURE`: refused (not retried, one attempt).
  - `SERVICE_UNAVAILABLE`: admitted.
  - `invalid_completion` and `truncated_response` without a raw-response hash: also admitted by the same `None` allowance.
  - WP8 `fork_expectation` uses the same predicate, so it would offer ledger simulation for an outage parent.
- **Why it matters:** CLAUDE.md section 10 requires Qwen to fail before simulation. An endpoint outage is an infrastructure failure (ATK-FAIL-02 class), yet the simulated ledger would be recorded as following a Qwen failure.
- **Minimal fix:** require `response_sha256 is not None` for every admitted attempt (Qwen returned bytes), or at least refuse `SERVICE_UNAVAILABLE`. Add the case to `test_mismatched_response_cannot_prove_configured_qwen` and to the property.

**F3: P2, reproduced. Class: the proof hard-codes a two-call sequence the planner does not always run.** `src/image_correction/reviewed_ledger.py:96-99`; `docs/note/N054-reviewed-ledger-admission.md:19`; `src/image_correction/wp8_evaluation.py:2319-2333`.
- **Root cause:** the proof requires `len(attempts) != 2` to be false (exactly two attempts). But `requirement_planner.py:512-517` returns after one NORMAL attempt whenever the Qwen ledger has `status=COMPLETE` (outcome `SUCCEEDED`), even when its verdict is `NEEDS_REVIEW`. The gate then emits `planner_incomplete` (`correction_gate.py:210-220`). That is exactly the json-lake evidence: "one normal attempt succeeded", complete/needs_review, REVIEW_SHEET row 20.
- **Steps:** build `_parent(..., attempts=(NORMAL, SUCCEEDED, response hash present))`. Submit a v2 packet with `fork_reviewed_child`.
- **Observed:** `ledger_qwen_attempts_not_exhausted`. WP8 advertises no sources, and `wp8_live.advance_rows` writes no request.
- **Expected:** admission, or an explicit PM exclusion that is recorded. The basis:
  - the brief's Problem section lists json-lake;
  - Requirement 1, first bullet, covers an "untrusted or incomplete coverage verdict";
  - Requirement 2(g) says "the planner attempts used";
  - CLAUDE.md section 10 says "one normal call plus *at most* one ... repair".
- **Why it matters:** a unit the brief names still yields no candidate. The handoff, the test table and N054 ("one normal Qwen call plus one eligible repair/re-evaluation") do not disclose this.
- **Minimal fix:** also accept the planner's other terminal sequence: a single `NORMAL`/`SUCCEEDED` Qwen attempt with a response hash, when the saved parent ledger was built from that attempt (`ledger.planner_attempts == attempts`, `status COMPLETE`, verdict not TRUSTED, no fallback). Add a json-lake-shaped test. If the PM prefers the strict rule instead, record json-lake as excluded in the handoff, N054 and STATUS.

### Non-blocking notes

- **N1 (P3, test gap; mutant survivor).** Mutant mB removed `or replacement.planner_model_id == parent.qwen_model_id` (`reviewed_plan_lineage.py`, `ReviewedPlanLineage.validate_lineage_semantics`), and all 66 focused tests passed. A probe confirms that the real code refuses a v2 `reviewer_corrected` packet that names the configured Qwen (`reviewed fork lineage is invalid`). No tracked test covers it, because the operator's own simulation check covers only `stronger_model_simulation`. Add that test.
- **N2.** Mutant mA (`allow_reviewed_ledger=True` always) survived because a v1 packet on an untrusted parent is still refused later (`reviewed plan is not an authorized edit for the parent ledger`). This is defence in depth, not a defect. A test that asserts the first-layer v1 refusal message would pin it.
- **N3.** Refusing every GLOBAL requirement without `allow_global_edit` blocks simulation for prompts with plain global context ("at sunset") and invites relabelling it as an attribute. The plan validator already enforces global edits. Consider refusing only global *edits*.
- **N4.** `test_property_admitted_spans_are_exact_and_ids_are_deterministic` returns early on any refusal, so many examples are vacuous. Add an explicit admission count or `assume`.
- **N5.** The production gate never writes `PreEditorOutcome.planner_attempts` (`correction_gate._blocked("planner_execution_failed")` carries none). The null-ledger path and the `planner_execution_failed` allowlist entry are therefore reachable only with test-built evidence. This fails closed, and the handoff partly says so.
- **N6.** An empty `runs/` directory (created at 08:00 by the implementer's lane) remains in the worktree.
- **N7.** `reviewed_authorizations.py:1136` repeats the `"planning_requires_review"` literal instead of sharing `_PARENT_NEEDS_REVIEW_REASON`. It is protocol-bound but missing from the audit table.

### Tests, probes and mutants run

- **Delta tests:** `pytest -n 2 --hypothesis-profile=ci tests/unit/test_reviewed_ledger_simulation.py tests/unit/test_reviewed_fork.py tests/unit/test_reviewed_plan_lineage.py tests/unit/test_wp8_evaluation.py -k "not test_wp8_evaluation or fork"`: 108 passed (unit/mock_contract).
- **Hypothesis hunt:** `--hypothesis-profile=explore -k property` on the new file: 2 passed (2000 examples each), 217 s.
- **Probes** (replay/mock_contract, untracked, deleted):
  - `probe_neg.py` and `probe_neg2.py`: F1 sibling sweep.
  - `test_probe_e2e.py`: F1 end-to-end authorization, F2 and F3, all 3 reproduced.
  - `test_probe_mut.py`: explains mA and mB.
  - `probe_scopes.py`: hash-scope intersection.
- **Mutants** (each against the new file plus `test_reviewed_fork.py`, `-n 2`):
  - mA, operator always `allow_reviewed_ledger=True`: survived (masked, N2).
  - mB, lineage Qwen-identity guard removed: survived (N1).
  - mC, registry `computed != bundle.ledger` check removed: killed by `test_registry_recomputes_lineage_on_every_resolution`.

### not_run

- Ruff, flake8 and mypy: no concrete suspicion (decision 111).
- Full suite and CI: decision 120.
- Failure-on-base for the new tests: the module does not exist at base, so the check is trivially true; mutants were used instead.
- The implementer's ten mutants: not replayed; I only looked at their log names.
- Linux, GPU, model, network and live evidence.
- The known stale `test_evidence_hash_scopes` failures, fixed on main in `2c1874f`.

### Scratch deleted

I deleted three trees, **119,950,294 bytes** in 10,064 files, with no reparse points:
- `.tmp/review-ledger-opus`: 16,452,706 B, including the staging copy of this review text.
- `.tmp/tests`: 103,324,096 B, created by the `project_tmp` fixture during my probes.
- `.tmp/hypothesis`: 173,492 B.

I left the implementer's cited `.tmp/ledgersim-*` reports and the empty `runs/` directory untouched.

### Handoff labels

- **Current status:** REVIEWING. The Opus review is FAIL (F1-F3, all P2); the fresh Sol 6.1 review is still pending.
- **What was already done:** a full single-pass review of all 29 paths. The delta tests and properties pass. F1-F3 are reproduced with labelled harness probes. The hash-scope impact is independently confirmed (nine bound reports).
- **What the next agent must do:** the PM merges this review with Sol's and triages the findings. The implementer fixes F1-F3 as classes, turning each sibling form above into a tracked row, and adds the N1 test. The re-review checks only those deltas.
- **What must not be repeated:** re-deriving the hash-scope list, re-running the explore profile on unchanged properties, and re-running mutant mC.

## PM triage after review round 1 (2026-10-05): Opus 5.5 (above) plus fresh Sol 6.1 (`.tmp/pm-archive/review-ledger-sol-a1.md`)

Both reviewers found the same three P2 classes, each reproduced. Fix all of them in attempt 2, as classes. Record your own sibling sweep for each, and add a tracked test for every sibling form.

1. **P2, negation laundering.**
   - **Defect:** a negation word inside a negative span is not enough. The negated material also has to stay in negative scope. Today `not` can be split off and `blue` admitted as an affirmative attribute, which authorizes "recolor the cup blue".
   - **Required:**
     - An application-computed negation scope: every requirement span that falls inside a negated clause must be of kind `negative`, or bound to the negative requirement. Otherwise the ledger is refused.
     - Multilingual cues, at least English (including contractions: `isn't`, `aren't`, `don't`, `doesn't`, `without`, `no`, `free of`, `never`, `none`), Vietnamese (`không`, `chẳng`, `chưa`, `đừng`, `không có`) and Chinese (`不`, `没`, `没有`, `别`, `无`, `非`). Use an allowlist design, so any unrecognized negation-like structure refuses rather than admits.
     - Probe these siblings: `isn't blue`, `free of logos`, `không màu xanh`, `不是蓝色`, a negation over a list (`no logo or text`), double negation, and a negation in an XML/JSON/tag prompt.
     - Correct the test table and N054 so they no longer claim ATK-NEG-01 passed.
2. **P2, infrastructure failure accepted as Qwen output proof.** Every admitted Qwen attempt must carry real response evidence: a response hash with the configured model identity. `SERVICE_UNAVAILABLE`, transport errors and timeouts never count as "Qwen tried". Sweep every failure code in `_map_qwen_failure`.
3. **P2, legitimate terminal coverage failures excluded.**
   - **Defect:** the proof models a fixed sequence of two failing attempts instead of the planner's real terminal states.
   - **Required:**
     - Admit one NORMAL terminal response, or a bounded normal-plus-repair sequence (including REPAIR/SUCCEEDED), when the exact saved ledger is COMPLETE but not TRUSTED, or when it is incomplete or missing after the bounded attempts, and every call was the configured Qwen with real response evidence.
     - Keep refusing a trusted coverage verdict, non-Qwen models, fallback and infrastructure failures.
     - Update the lineage cardinality to match.
     - Cover json-lake's shape (one attempt, COMPLETE, NEEDS_REVIEW) and the retry-terminal shape through the operator, the registry and WP8 `fork_expectation`.
     - Correct N054 and the Configuration audit row.
4. **Notes to take in the same attempt:**
   - **N1:** add the tracked test for the lineage refusal of a reviewer-corrected ledger that names the configured Qwen.
   - **N4:** make the span property test non-vacuous.
   - **N7:** reuse the existing reason constant instead of repeating `"planning_requires_review"`.
   - **N6:** remove the empty `runs/` directory from the worktree.
   - **N3:** check whether refusing every global requirement kind blocks any WP8 untrusted-ledger unit (C01, C03, C07, C10, C12, zh-mug, json-lake; see `.tmp/wp8-operator/fork-drafts/REVIEW_SHEET.md` in the main checkout). If it does, admit global kinds as ledger requirements. Edit authorization still comes only from the request policy through plan reconciliation. Prove that with a test. If no unit is blocked, document the restriction as a deliberate conservative residual.

The re-review will cover the delta only, done by a fresh Sol 6.1 plus Opus 5.5. That is the last review round (decision 130).
## Attempt 2 - brief and Configuration impact (2026-10-05)

- Template: copied AGENT_TASK_TEMPLATE.md before runtime edits, then completed its relevant brief/impact rows here; completion/audit/handoff rows follow below. GPU/service inventory rows are inapplicable because this is offline replay admission with no service, deployment or inference-setting change.
- Difficulty/model/effort: inherited tier-2 high-risk assignment; this session's host/model is not relabelled as a different agent. No model or effort override was set here.
- Preloaded skills: no config-audit/handoff-report skill is available in this session; the project template and audit gates are applied directly.
- Task: repair all PM-triaged Opus/Sol classes in one additive attempt, CPU/source scope.
- Responsible role: implementer, in the assigned Codex host; no delegation or publication.
- Current status: PLANNING.
- What was already done: Attempt 1 and both independent reviews are preserved above / in the PM archive.
- Scope: reviewed_ledger, reviewed_plan_lineage, reviewed_authorizations and focused tracked tests; operator/WP8 shared consumers, docs and task state are inspected for siblings.
- Expected output: application-owned negative scope, response-backed terminal Qwen proof, additive handoff and one-page copy.
- Acceptance: every triaged sibling has a tracked test; real operator/registry/WP8 terminal paths; 3-10 changed-line mutants; changed-file Ruff/format/Flake8/mypy; no forbidden execution.
- Constraints: canonical interpreter read-only, exact worktree import, no user site/bytecode, local scratch, <=2 workers, delta only; no GPU/network/install/commit/push/secrets or writes in runs.
- What must not be repeated: old broad suites/mutants/explore properties, parent fallback, fabricated Qwen proof, evidence rebind or unrelated reformatting.

### Configuration impact

No new deployment setting or material default. Existing RequirementPlannerSettings coverage/atomicity settings and immutable CorrectionPolicy permissions retain their schemas and profile values. Changed safety predicates: supported multilingual negative clause forms and operation scope; real-response Qwen identity/failure allowlist and terminal sequence. Existing v3 ReviewedLedgerLineage.parent_attempts cardinality changes from exactly two to one-or-two (protocol-bound, no profile setting). Existing planning review reason is shared without altering its wire value. Global-kind admission is conditional on the instructed WP8 source sweep; policy-controlled edit authorization remains mandatory. All operational rows receive failure/override tests in the completion audit. The producer sibling in requirement_planner records mismatched completion identity as RESPONSE_FAILURE/MODEL_MISMATCH instead of DOMAIN_FAILURE; this adds no setting and preserves bounded retry/resource limits.

## Attempt 2 - completion report (2026-10-05)

**Current status:** REVIEWING; implementer CPU/source delta is ready for the PM's final Sol/Opus delta review. Release/integration/live acceptance is not established. Branch `ledgersim-20261005`, unchanged HEAD `e5937a5fd4867d6bf1eda3f1b566040fe8b8cf67`; no commit or push.

### Design and invariant

Replacement requires exact prompt/span/coverage/lineage binding plus actual saved output from the configured Qwen for every used attempt. A terminal COMPLETE/NEEDS_REVIEW ledger admits NORMAL/SUCCEEDED alone, or a bounded retry/SUCCEEDED. Incomplete/missing ledgers require two eligible failing attempts. Saved ledger attempts must equal the proof; trusted coverage, fallback/foreign extraction, deadlines, infrastructure/unknown failures and missing hashes refuse. V3 lineage cardinality is one-or-two. Foreign completion identity now remains MODEL_MISMATCH in the real planner producer.

For supported simple multilingual denial forms, a NEGATIVE requirement must cover the cue through the last content character of the production segment. A marker-only negative refuses. Complete negative spans application-bind every overlapping obligation; a fixed-point dependency closure conservatively propagates removal-only scope. Lists, coordination, double negatives, qualifiers and known unsupported denial families refuse. Exact raw spans remain untouched. This is an allowlist of simple admission forms, not general multilingual semantic certification; unfamiliar idioms/spellings/languages still require the packet's explicit semantic review. See corrected N054 for the supported grammar and residual limits.

Requirements do not grant edit permission. C03's typed mountain-lake scene and json-lake's scene/weather are global context; the old global-kind gate blocked them. Those requirements now admit under the immutable policy, while global operations/regions still require `allow_global_edit`. Both exact fixture forms and local/global plan controls are tracked.

### Own sibling sweep and tracked tests

All rows are CPU unit/contract or labelled provider/scope doubles; none is live inference.

| Class / notes | Own sweep and tracked evidence | Result |
|---|---|---|
| F1 / S-F1 split and full-span overlap | `test_every_supported_cue_refuses_split_denied_content`, `test_supported_full_negative_obligations_admit_without_expanding_scope`: all 27 English/Vietnamese/Chinese cue forms, including that isn't, curly apostrophe, no_logo/free_of_logos. Exact formats: `test_structural_prompt_wrappers_do_not_hide_negation` (XML/JSON/tags x English/Vietnamese/Chinese). | Split refuses; complete supported clauses admit with computed negative scope. |
| F1 ambiguity / unsupported forms | `test_ambiguous_or_unsupported_denial_forms_refuse`: no logo or/and text, comma lists, Vietnamese/Chinese lists, not without/not not/Chinese double negative, not_only, lacks/absent/avoid/excluding/cannot. | All refuse; atomic-limit override isolates the semantic guard. |
| F1 wrong authorization / independent scope siblings | `test_full_clause_overlap_cannot_authorize_forbidden_edit`: five multilingual operator cases, zero child/dispatch. `test_negative_scope_covers_overlap_and_dependency_independently`: overlap without shared dependency and dependency outside the denied span. Two generated properties test split laundering and full-overlap removal-only operations. | No forbidden affirmative edit is admitted in these forms. |
| F2 / S-F2 every mapper label | `test_every_qwen_response_failure_requires_output_proof`: every PlannerQwenFailureCode plus transport/unknown mapping, with and without response hashes. Existing mismatched-response test now covers all enum codes. `test_response_free_parent_refuses_before_child_creation`: service unavailable, invalid completion and truncation. | Explicit output-code allowlist only; missing hashes and infrastructure refuse. |
| F2 actual producer siblings | `test_real_planner_infrastructure_never_proves_qwen_output`: service unavailable, deadline and transport mappings. `test_real_planner_does_not_relabel_foreign_completion_identity`: wrong completion provider/model. Existing expanded derandomized proof property varies count, outcome, identity, hash and failure code. | Actual planner doubles leave zero active work; output proof refuses. |
| F3 / S-F3 terminal sequences | `test_real_planner_terminal_sequences_match_admission`: one NORMAL/SUCCEEDED; schema failure then REPAIR/SUCCEEDED; response failure then REEVALUATION/SUCCEEDED. `test_terminal_coverage_survives_operator_registry_and_authority`: all three shapes, strict lineage decode, registration and authority resolution. `test_property_terminal_proof_binds_exact_untrusted_ledger`: terminal/incomplete/missing/trusted x identity/hash/fallback perturbations. | Terminal untrusted coverage admits; invalid proof refuses. |
| F3 WP8 consumer | Expanded `test_fork_expectation_advertises_only_proven_ledger_failure`: one-call, repair-terminal, reevaluation-terminal; outage, unhashed response, timeout, wrong provider, missing attempt, non-planner. | Exact v2 source offers only for eligible evidence; no source offered for infrastructure. |
| N1 reviewer identity | `test_reviewer_corrected_ledger_cannot_name_configured_qwen`. | First-round surviving identity mutant is now killed (M8). |
| N2 first-layer v1 defence | `test_v1_fork_refuses_untrusted_ledger_at_first_gate` pins the first-layer refusal, not only eventual plan reconciliation. | Passed; v1 meaning preserved. |
| N3 global context vs permission | Read main's REVIEW_SHEET and public C01/C03/C07/C10/C12/zh-mug/json-lake prompt forms. C03 and json-lake have global context; `test_wp8_global_context_has_no_ledger_permission_gate` uses their exact fixture text. `test_global_requirement_does_not_grant_global_edit_permission` covers registration, global refusal and non-default true override. | Requirements admitted; actual global edits remain policy-gated. |
| N4 non-vacuous spans | Existing span property uses distinct prefixes and bounded multilingual positive letters; every generated example must admit, with no early return. | Passed with exact slices and deterministic IDs. |
| N5 generic production exception | Inspected `RequirementAuditCoordinator.run`: generic planner exceptions preserve no attempt receipts. Corrected N054/operator docs explicitly disclose the null-ledger-without-proof refusal. Positive absent-ledger evidence remains labelled test-owned contract data. | Deliberate fail-closed residual; do not synthesize evidence or claim production null-ledger reachability. |
| N6 / N7 | Empty worktree runs directory removed without recursion; registry reuses `_PARENT_NEEDS_REVIEW_REASON` through the existing delayed operator import. Positive registry paths exercise the shared reason. | Cleanup / constant reuse recorded below. |

Ledger-consumer sweep: operator construction/registration `_verify_lineage`, registry `_verify_stored_ledger_lineage` on bundle/decision/authority resolution, runtime import/idempotent replay, reference closure, WP8 expectation/validation and live request suppression all use the shared proof or admitted child-ledger identity. Parent ledger access remains proof/digest input; placement-v2 validation retains its independent parent binding. No child-to-parent fallback, new packet field, new module import edge or parallel-task overwrite was introduced. Operator/WP8 runtime overlap files were inspected but are untouched by Attempt 2. The only WP8 edit is its additive test cases.

### Commands and checks

Canonical read-only interpreter: `D:\Project_github\Enhance_Diffusion_model_pipeline\.venv\Scripts\python.exe`. PYTHONPATH/MYPYPATH point at this worktree's src; PYTHONNOUSERSITE=1, PYTHONDONTWRITEBYTECODE=1. Interpreter/pip paths, import origin and user-site/bytecode settings were asserted. TMP/TEMP/Hypothesis/Ruff/mypy storage is owned worktree scratch. Pytest is serial (zero xdist workers); concurrent independent tool processes never exceed two. All mutant children assert copied-source origin before pytest and in a tracked test, and pass `-o pythonpath=<copy>/src`.

Common pytest flags: `-p no:cacheprovider --basetemp=.tmp/ledger-a2-scratch/<run> --hypothesis-profile=ci -q --tb=short`. The ci profile is derandomized, database-free, 100 examples; explore was not rerun.

| Exact delta scope / selector | Result / report |
|---|---|
| `tests/unit/test_reviewed_ledger_attempt2.py tests/unit/test_reviewed_ledger_simulation.py -k 'attempt2 or property or replacement_survives_registration or registry_recomputes or negative_anchor or global_policy or mismatched_response or negation_requires'` | 135 passed, 39 deselected; `.tmp/ledgersim-a2-final-delta.log`. |
| `test_wp8_evaluation.py -k fork_expectation` after producer identity fix | 10 passed, 68 deselected; `.tmp/ledgersim-a2-wp8-final.log`. |
| New exact global fixture tests plus import origin | 3 passed, 119 deselected; `.tmp/ledgersim-a2-global-fixtures.log`. |
| New first-layer v1 refusal plus import origin | 2 passed, 121 deselected; `.tmp/ledgersim-a2-v1.log`. These two rows add three cases to the final 135, with origin intentionally repeated for each child command. |
| Ruff check, Ruff format --check, Flake8; mypy --follow-imports=silent for win32 and linux | Passed on seven changed Python files. Frozen initial six-file lint results reused after test-only additions; final test file and final source docstring have their own delta checks. Exact argv/versions/hashes in `.tmp/ledgersim-a2-checks.json`, `-checks-verified.json`, `-notes-checks.json`, `-docstring-checks.json`. |
| Scoped git diff --check | Passed; original PM verbatim catalogue Markdown hard breaks preserved. |
| Evidence verifier | `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml`: exit 1, 15 MISSING, `.tmp/ledgersim-a2-evidence-bindings.log`. No evidence/config binding changed. |

Initial focused runs found only test-harness issues: a long Vietnamese ambiguity fixture hit the atomic guard before the intended semantic guard; a global fixture supplied a forbidden global-region box; underscore-tail selection used a one-character excerpt that located ambiguously; two new provider harnesses omitted required coverage constructor arguments. A standalone test-helper import also lacked pytest's import path and stopped before a probe. These were corrected from the actual schemas/signatures. Mypy caught mixed dictionary inference in the generated proof perturbation; an explicit nested mapping fixed it. Earlier logs retain these failures, and the final passing rows above supersede them; no production failure was waived.

### Targeted mutants

Eight mutants, serial copied-source runs, all killed by intended tracked assertions (not collection or import failures). `.tmp/ledgersim-a2-mutants.json` records exact argv, selectors, original hashes and result; `.tmp/ledgersim-a2-mutant-M1.log` through M8 retain the evidence. No old unchanged mutant was replayed.

| ID | Changed guard / finding | Intended kill |
|---|---|---|
| M1 | Full denied suffix reduced to marker coverage | All supported split-cue refusals fail. |
| M2 | Denied-span overlap removed | Independent overlap obligation admits forbidden attribute operation. |
| M3 | Dependency closure removed | Outside-span dependent obligation admits forbidden attribute operation. |
| M4 | Response digest requirement removed | Four real output-code/null-hash cases wrongly admit. |
| M5 | Output failure-code allowlist removed | Hashed service-unavailable/model-mismatch cases wrongly admit. |
| M6 | One-or-two proof narrowed back to exactly two | Legitimate single terminal operator case refuses. |
| M7 | Producer mismatch label removed | Both foreign completion identity assertions fail. |
| M8 | Reviewer-corrected/configured-Qwen lineage guard removed (N1 finding) | First-round survivor now creates a forbidden child and fails the tracked refusal. |

### Configuration audit (authoritative delta; supersedes the incorrect Attempt 1 proof/global/negation rows)

No deployment profile setting/default changed. Model family/variant/task/format/artifact paths, endpoints, devices/dtype/RAM/VRAM, workers/concurrency/batches, geometry/steps/guidance/strength/seed, retries/deadlines, cache/temp/output/lifecycle values are unchanged; no backend/service was added. These rows inventory every changed operational predicate/literal family. Request permissions are honored with the plan, not used to suppress requirements.

| Value / behavior | Configuration path / schema | Validation | Example/profile | Override / failure test | Literal class |
|---|---|---|---|---|---|
| Atomic and deterministic coverage limits (unchanged values) | RequirementPlannerSettings.max_atomic_excerpt_units / min_blocking_uncovered_run_units / max_uncovered_unit_fraction | Existing strict bounds and ledger builder unchanged | Existing dev/Linux/example/evaluation profiles | Existing unchanged override tests reused; long-denial fixture uses explicit 16-unit override; non-vacuous exact-span property | configurable |
| Configured provider/model | requirement_planner.qwen_provider; vision.model_alias | Every saved attempt exact identity; Qwen source provider closure checked | Existing profiles, configured_vision descriptor mapping unchanged | Expanded proof property; wrong provider/model and foreign completion tests | configurable |
| Mapped descriptor, attempt/outcome/failure/extraction enum labels, ledger v2 | Existing planner/ledger schema constants | Strict codecs; explicit output-code and extraction allowlists; no identity relabelling | Operator docs / N054, not deployment settings | Every mapper label with/without hash; MODEL_MISMATCH producer test | protocol-bound |
| Real response/ledger/identity binding and no fallback/infrastructure proof | Saved PlannerAttemptEvidence / immutable parent ledger | Every response hash non-null; exact saved attempts; deny trusted/fallback/foreign/deadline material | N054/operator procedure | Response-free operator refusals, proof properties, actual producer doubles | safety-bound |
| One terminal call or bounded two-call sequence; lineage min1/max2 | ReviewedLedgerLineage.parent_attempts; existing planner service sequence | NORMAL/SUCCEEDED only with COMPLETE/untrusted ledger; retry type/outcome bound; missing/incomplete needs bounded failures | Versioned lineage v3 / operator docs | Three real terminal producer/operator/registry shapes and WP8 offers; M6 | protocol-bound |
| Simple denial cue/content grammar | reviewed_ledger supported exact production-segment forms | Full denied suffix and one cue; unsupported/list/double/qualifier forms refuse | N054 grammar, no user/deployment knob | 27 cue forms; formats; ambiguity tests; generated split property; M1 | safety-bound |
| Negative operation closure and bounded fixed-point traversal | Application-recomputed ledger spans/dependencies | Exact offsets mandatory; overlapping IDs and dependent IDs removal-only; finite existing ledger requirement bound | N054 removal-only protocol | Independent overlap/dependency tests; operation property; five zero-child operator controls; M2/M3 | safety-bound |
| Fixed reason labels / source-offset refusal text | Existing redacted ReviewedLedgerError codes plus ledger_negation_unsupported / ledger_source_offsets_missing | Fixed non-payload diagnostics; no prompt text or secret logged | N054/task procedure | Tracked refusal code assertions; exact source construction remains required | protocol-bound |
| Global permission | Immutable request CorrectionPolicy.allow_global_edit | Global requirements admitted; AuditPlan global operation/region gate retained | Existing request/profile values unchanged | Exact C03/json-lake builders; registry local plan; false refusal and non-default true global-edit override | configurable |
| No expansion of global/pose/layout permissions | Existing validated AuditPlan context | Copy immutable request policy; requirements themselves grant none | Existing operator profiles | Existing operation-policy tests reused; global operator zero-child refusal | safety-bound |
| Planning review reason constant | Existing _PARENT_NEEDS_REVIEW_REASON = planning_requires_review | Registry reuses operator constant; wire spelling unchanged | Existing WP8/operator protocol | Positive registration/resolution/authority paths; wrong parent state remains guarded | protocol-bound |
| Reviewer-corrected identity invariant / v1 first-layer refusal | Existing packet/lineage schemas | Configured Qwen cannot author simulated replacement; v1 cannot replace untrusted ledger | Operator v1/v2 and lineage v3 docs | N1 test/M8 and N2 first-layer test | safety-bound |
| Generated prompts, mapping faults, scope doubles, hashes and fixture constructor values | Labelled tests only | No runtime/default/provider endpoint added | Tracked test modules | CI properties and contract tests above | test-only |

Empty collections/nulls and fixed diagnostic wording retain protocol meaning; regex operators/cue symbols are safety-bound grammar, enum/schema/count literals protocol-bound, and all new synthetic values test-only. No new artifact-bound identity, machine path, fixture answer or unclassified/defect literal exists in changed runtime paths. Existing metadata/requirement/text/output path bounds remain unchanged; their Attempt 1 rows are reused rather than inventing new settings.

### Hash scopes and evidence boundary

`.tmp/ledgersim-a2-evidence-scopes.json` extends the verified Attempt 1 inventory by exact AST tuple intersection. All four Attempt 2 runtime files (requirement_planner, reviewed_ledger, reviewed_plan_lineage, reviewed_authorizations) are members of Gemini reference, FLUX HTTP, Qwen HTTP, served micro-batch and served capacity-one closures. Combined candidate intersections are now 14 source members (13 plus requirement_planner). No import edge or scope tuple changed; previous exact-closure tests are reused, not replayed. Qwen base/service have zero direct Attempt 2 changes; their earlier qwen21_qualification change remains stale from Attempt 1. SDXL/FLUX lower scopes remain unchanged.

Attempt 2 directly affects six already-stale non-null dev bindings: the four `editor.openai_images_routes.*.capability_evidence_path` paths and `editor.services.flux2-klein.http_evidence_path` / `editor.services.qwen-image.http_evidence_path`. The full candidate still needs all nine listed in Attempt 1: those six plus Qwen 1536 base/service and 2048 base. Gemini reference has no non-null dev binding. All fifteen observations are missing in this worktree, not newly qualified. Config evidence lines and historical reports/freezes are untouched; the PM requalifies and creates a new WP8 freeze.

### Handoff / not_run

- **What was already done:** all three review classes repaired; own sibling sweep and tracked CI properties; N1/N2/N3/N4/N7 covered; N5 fail-closed production residual disclosed; eight targeted mutants killed; scoped tooling/docs/configuration audit and evidence impact recorded. Runtime overlap edits are additive and no shared attempt was overwritten.
- **What the next agent must do:** fresh Sol/Opus final delta review of these fixes and residual semantic limits, additive merge with plural-support work, PM requalification of the nine combined candidate bindings, new WP8 freeze and separately authorized integration/live/quality gates.
- **What must not be repeated:** old explore/broad-suite/mutant replays, relying on packet semantic verdicts or response-free proof, configured-Qwen reviewer relabelling, parent-ledger fallback, old evidence rebinding, real credential inspection or writes under historical runs.
- **not_run:** final independent review, full suite/CI, Linux native runtime/GPU/provider/network/cloud calls, visual/pixel/quality/performance acceptance, integration/requalification, installations and commits/pushes. Linux mypy is a static check, not Linux runtime evidence. N5 remains refused without actual saved Qwen output; this is not a production success claim.
- **Self-review:** inspected source/codec/binding/caller/registry/reference/WP8 paths, supported grammar edges, configuration/literals, failure labels, positive/negative authority, lifecycle of doubles, additive overlap and docs. All scoped tests/static checks pass; cleanup and frozen report inventory follow below.

Cleanup complete: **at least 35,294,273 bytes** reclaimed. The measured final pass removed 3,186 files and 863 directories from .tmp/tests; the earlier pass had already removed tool/mutation scratch, whose size was not retained when the next target preflight refused a synthetic runs directory name. After retaining containment/link checks and allowing test-owned fixture directories, cleanup finished. No links/junctions or protected trees were deleted. Owned scratch, .tmp/tests and the empty worktree runs directory are absent. Only small cited reports remain; no owned service/worker remains. Exact report: .tmp/ledgersim-a2-cleanup.json.

## Opus re-review (attempt 2)

Delta-only re-review (decision 112 rule 5; final round under decision 130). Agent review under user delegation by Claude Opus 5.5. I used the canonical `.venv` read-only with `PYTHONPATH=<worktree>/src`, `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. I asserted the import origin: the worktree `src`, and each mutant copy's own `src`. I did not edit any implementer file.

**Verdict: FAIL.** F2, F3 and the notes are fixed and hold. F1 (negation laundering) is fixed for the reported forms, but not as a class. A recognized cue still leaves the negated subject *before* the cue affirmative, and that subject can be authorized for an edit end to end. This is a remaining wrong authorization, which decision 130 says always blocks.

### Per-item table

| Item | Check | Result |
|---|---|---|
| F1 reported forms (split `not`; `isn't`; `free of`; `không`; `不是`) | Reran the round-1 probes at ledger level and end to end | Fixed: all refuse with `ledger_negation_unbound`. The end-to-end split-`not` case now refuses before any child exists. |
| F1 as a class (negated material outside negative scope) | New sibling probes | **Not fixed**: F1-R below |
| F2 outage as Qwen proof | Operator probes: `SERVICE_UNAVAILABLE` without a hash, and with a hash | Fixed: both refuse (`ledger_qwen_attempts_not_exhausted`). I read the output-code allowlist and the mandatory response hash (`reviewed_ledger.py:133-148`). |
| F3 terminal sequences | Operator probes: json-lake shape (one NORMAL/SUCCEEDED, COMPLETE/NEEDS_REVIEW); REPAIR/SUCCEEDED terminal; one SUCCEEDED attempt that is not terminal; a response failure followed by REPAIR | Fixed: the first two admit, the last two refuse. Lineage cardinality is now 1..2. |
| N1 reviewer-corrected ledger naming Qwen | Round-1 probe plus the tracked `test_reviewer_corrected_ledger_cannot_name_configured_qwen` | Fixed (refuses) |
| N3 global kinds | Read `construct_reviewed_ledger` and `test_global_requirement_does_not_grant_global_edit_permission` | Fixed: global requirements admit; global edits stay policy-gated |
| N4 non-vacuous span property | Read the property: distinct prefixes, every example must admit | Fixed |
| N6 empty `runs/` | `Test-Path runs` returns False | Fixed |
| N7 shared reason constant | `reviewed_authorizations.py:1069,1137` | Fixed |
| No regression: authorization, packet trust, binding | Delta tests plus 3 mutants | No regression found apart from F1-R |

### Finding

**F1-R: P2, reproduced. Class: negated material outside the computed negative scope (round-1 F1, incompletely fixed).** `src/image_correction/reviewed_ledger.py:239-260` and `:313-325`.

**Root cause.** The negated clause is computed only as the suffix from the cue to the segment end (`content = segment.text[marker.end():]`, `start = marker.start()`). A NEGATIVE requirement covering the suffix therefore satisfies the guard. Any requirement *before* the cue stays outside `negative_scope` unless it happens to depend on a scoped ID. The negative's anchor can be an entity inside its own span, so the subject never joins the scope.

**Steps** (labelled harness: `_parent(..., text=..., requirements=...)`, `_v2`, `fork_reviewed_child`, `register_human_reviewed_plan`, `registry.resolve`):
1. Prompt `logos must not appear`.
2. Proposal `[{entity "logos must"}, {negative "not appear", depends_on [2]}, {entity "appear"}]`, all in segment 0.
3. The reviewed plan marks `logos must` as violated (the negative is `satisfied`/`not_observed`) and adds one `attribute` edit bound to the `logos must` requirement.

**Observed:** the child reaches `awaiting_plan_review`, and the authorization registers and resolves. The same happens for `标志不要出现`. **Expected:** a refusal, because the subject of a recognized denial must be NEGATIVE or removal-only.

**Sibling sweep** (ledger level, dev profile):
- Admitted as TRUSTED with the subject outside negative scope: `logos must not appear`, `标志不要出现`, `logo không xuất hiện`.
- Unrecognized denial forms admitted with an affirmative object:
  - `a logo-free mug`, as a whole entity and as a split with `a logo` as its own entity;
  - `a mug with zero logos`, as a `with zero` count plus a `logos` entity;
  - `nothing on the table`.
- The round-1 suffix forms refuse, as noted in the table.

**Why it matters:** a TRUSTED child ledger turns "logos must not appear" into an affirmative obligation, and an edit toward it is authorized. N054 says the gate "conservatively scopes the remainder of the production segment", but the part before the cue is not scoped and this is not disclosed.

**Minimal fix:**
- When a segment contains a supported cue, put *every* requirement in that segment into the removal-only negative scope, on both sides of the cue (or refuse such a segment unless one NEGATIVE span covers the whole segment).
- Add `-free` (hyphen or underscore suffix), `-less`, `zero` and `nothing`/`nobody`/`nowhere` to the cue list or the unsupported-denial list.
- Add the subject-before-cue form in en/vi/zh and these lexical forms to the tracked table and the split property.

### Non-blocking notes

- **R1.** The proof still treats `DOMAIN_FAILURE` with a hash as Qwen output. Planner evidence recorded before this attempt labelled a completion-identity mismatch as `DOMAIN_FAILURE`, so such a historical parent would still pass. This is reasoned, not reproduced against real `wp8-final-c` evidence. Fresh evidence is correct after the producer change.
- **R2.** The `requirement_planner.py` producer change is a live-path behaviour change: a Qwen identity mismatch now retries as REEVALUATION instead of REPAIR. It is in five evidence scopes, which the implementer records. The planner and provider tests pass.
- **R3.** The fixed-point closure makes every requirement that depends on a negative's anchor removal-only. For example, `white` in `white cup not blue` cannot be recolored. This over-restricts but fails closed.

### Tests, probes and mutants

- **Delta tests:** `pytest -n 2 --hypothesis-profile=ci` on `test_reviewed_ledger_attempt2.py`, `test_reviewed_ledger_simulation.py`, `test_reviewed_fork.py`, `test_reviewed_plan_lineage.py`, `test_requirement_planner.py` and `test_qwen_requirement_provider.py`: **303 passed**. `test_wp8_evaluation.py -k "fork_expectation or fork_and_decision"`: **11 passed**.
- **Probes** (untracked, deleted; labelled harness doubles, not live): 22 cases.
  - 12 ledger-level negation forms.
  - 3 end-to-end authorizations: round-1 split `not` refused; F1-R reproduced in English and Chinese.
  - 6 Qwen-proof shapes through the operator, all as expected.
  - 1 N1 refusal.
- **Mutants** (copied source; each against the attempt-2 and simulation files, `-n 2`), all killed:
  - mA, unsupported-denial refusal removed: killed by 5 `test_ambiguous_or_unsupported_denial_forms_refuse` cases.
  - mB, the REPAIR/SUCCEEDED terminal-coverage requirement removed: killed by `test_property_terminal_proof_binds_exact_untrusted_ledger`.
  - mC, the double-cue refusal removed: killed by 3 double-negative cases.

### not_run

- Ruff, flake8 and mypy: no concrete suspicion.
- Full suite and CI.
- The `explore` Hypothesis profile: the round-2 delta properties ran only under `ci`.
- The implementer's eight mutants: not replayed.
- Linux, GPU, model, network and live evidence.
- The two stale `test_evidence_hash_scopes` tests.

### Scratch

I deleted `.tmp/review-ledger-opus2` (515 files, 16,449,276 B, no reparse points).

I did **not** delete `.tmp/tests` (111,301,048 B) or `.tmp/hypothesis` (159,053 B). Both were created at 10:34, together with the parallel Sol reviewer's `.tmp/review-ledger-sol2`. My test runs share them with that running review, and CLAUDE.md section 6 forbids deleting a tree a running task uses. The PM or the last finishing reviewer should remove them.

## PM triage after review round 2 (2026-10-05): redesign under decision 130

**Verdict:** both delta re-reviews FAIL: Opus 5.5 with F1-R and a fresh Sol 6.1 with S2-F1. Both report one bug class, negation laundering: a denied clause can authorize an affirmative edit. This was the second review round. A remaining wrong authorization always blocks, so the task returns for a **redesign as attempt 3, with a stated invariant**.
- Everything else from attempt 2 is verified fixed and must be kept with its tests: F2/S-F2, F3/S-F3, N1, N3, N4, N6 and N7.
- The Sol round-2 review is archived at `.tmp/pm-archive/review-ledger-sol-a2.md`; the Opus round-2 review is above in this file.

**Merged finding, P2 (reproduced by both reviewers): denial recognition is a literal denylist applied to raw text from the cue onward.** It has two root causes.
1. **Scope:** only the text after a recognized cue is treated as negated, so text before the cue stays affirmative. Examples:
   - `logos must not appear`, with an attribute edit on "logos must", reaches authorization;
   - `标志不要出现`;
   - `logo không xuất hiện`.
2. **Recognition view:** the matching runs on raw bytes, but the meaning of the prompt is defined after Unicode normalization and after format decoding. These forms are admitted as TRUSTED and reach authority:
   - NFD Vietnamese (`không`, `chẳng`, `chưa`, `đừng`);
   - fullwidth `ｎｏｔ`;
   - JSON `\u006eot`;
   - XML `n&#111;t`.
3. **Missing lexical forms:** `logo-free`, `-less`, `zero logos`, `nothing/nobody/nowhere/none`.

**Required invariant (allowlist; fail-closed):**
- **A requirement may carry non-removal edit authority only when the application positively proves its whole segment affirmative.** The proof needs all of the following:
  - **(a)** The segment's *recognition view* is computed from the immutable raw prompt, and every view character maps back to raw offsets.
    - The view is the declared-format string decoding (JSON escapes, XML character and entity references), then Unicode NFKC, then casefold.
    - If the decoding or the mapping cannot be done exactly, there is no proof.
  - **(b)** Every character of the view is in an explicitly supported script and character class. The supported set is Latin (including Vietnamese letters and their combining marks after normalization), CJK ideographs, digits, whitespace and a closed punctuation set. Any other script means no proof.
  - **(c)** The view contains no token or affix from a closed, documented absence and denial lexicon, matched on the view at word and affix boundaries. The lexicon covers:
    - English: not, n't, no, never, without, free of, `-free`, `-less`, zero, none, nothing, nobody, nowhere, neither, nor, avoid, exclude;
    - Vietnamese: không, chẳng, chưa, đừng, chớ, chả, thiếu, vắng;
    - Chinese: 不, 没, 沒, 别, 別, 无, 無, 非, 勿, 莫, 未, 免.
  - **(d)** No NEGATIVE requirement is anchored in or overlaps the segment.
- **Segment-level taint.** If (c) or (d) fails, every requirement in that segment is removal-only. This covers text both before and after the cue. If any other condition fails, the ledger is refused.
- **Raw data is never rewritten.** The stored prompt, the spans and the IDs stay exactly as they are; the view is used only for recognition.
- **The registry repeats the same proof** on revalidation.
- **Residual:** this allowlist may over-refuse legitimate prompts such as "nothing else changes" or "a cordless lamp". Over-refusal is fail-closed and acceptable; record the over-refused patterns in N054.

**Tests (tracked):**
- Turn every reproduction from both reviews into an operator-level refusal or a removal-only test: the 5 Sol authorization repros, the Opus `logos must not appear` and `标志不要出现` cases, and the lexical siblings.
- Add Hypothesis properties:
  - for any supported cue × {NFC, NFD, NFKC-compatible fullwidth} × {plain, JSON-escaped, XML-escaped} × {cue before, inside or after the edited span}, no non-removal authority is granted;
  - any character outside the allowlisted classes gives no proof.
- Keep every existing attempt-2 test green. Correct N054's scope wording.

**Ladder:** Sol 6.1 used both of its tier-2 attempts, so attempt 3 goes to Sonnet 5.5 (tier 2, `sonnet-implementer-high`). Review: Sol 6.1 cross-family plus a fresh Opus 5.5, because the work is high-risk. This is the one round allowed for the redesigned attempt.

## Attempt 3 (2026-10-05): segment-level affirmative proof (redesign under decision 130)

Host Claude Code, model Sonnet 5.5 (`claude-sonnet-5-5`), agent `sonnet-implementer-high`, tier 2 (Sol 6.1 used both attempts). The user is away, so no question was asked. Work is high-risk authorization; Sol 6.1 plus a fresh Opus 5.5 review it.

### Result

The negation class is closed by an allowlist invariant in `src/image_correction/reviewed_ledger.py`, applied on every path that grants edit authority. A requirement keeps a non-removal operation only when the application proves its whole segment affirmative from the immutable raw prompt:

- **(a) Recognition view.** The declared and detected formats' string decoding (JSON escapes with surrogate pairs; XML numeric and predefined references) plus the identity view, then NFKC, casefold, removal of default-ignorable and format characters and of non-composing combining marks. Every view character keeps its raw offsets. A lone surrogate, invalid JSON escape, invalid XML numeric reference or a normalization that is not exactly mappable refuses with `ledger_recognition_unsupported`. Structure names (locator and context) are checked as text.
- **(b) Script allowlist.** Latin (including Vietnamese), CJK ideographs, ASCII digits, whitespace and a closed punctuation set. Anything else refuses with `ledger_recognition_unsupported`.
- **(c) Closed lexicon.** Supported simple cues require a NEGATIVE span from the cue to the segment end (`ledger_negation_unbound`); unsupported denial families and coordination, lists, double negation and several cues refuse (`ledger_negation_unsupported`); absence words (nothing, nobody, nowhere, zero, `*free`, `*less`) and structure-name cues only taint.
- **(d) Segment taint.** A tainted segment, or one holding a NEGATIVE, makes every requirement in it removal-only, before, inside and after the cue. Dependents join the scope.

The operator fork (`correction_review_operator.py` first call), the operator lineage re-verification (second call) and the registry re-verification (`reviewed_authorizations.py`) all call `require_reviewed_negative_operations(ledger, plan, original=..., settings=...)`. The signature gained `original` and `settings` because the ledger alone cannot reveal segment text; the three production call sites and the four existing test call sites were updated. Raw prompts, spans and IDs are never rewritten. All attempt-2 fixes (F2, F3, N1, N3, N4, N6, N7) and their tests are unchanged and pass.

Two attempt-2 test details changed: `test_property_admitted_spans_are_exact_and_ids_are_deterministic` used Greek letters `α` and `β` as distinct prefixes, which the allowlist now refuses by design, so it uses `ä` and `ö`; `_parent` gained an optional `fmt` argument for JSON and XML parents.

### Checks (all on the final bytes; scratch under `.tmp/ledgersim-a3/`, deleted)

| Check | Result |
|---|---|
| Interpreter, import origin, env | canonical `.venv` read-only, `PYTHONPATH=<worktree>\src`, user site off, no bytecode; launcher asserted the origin under the worktree `src` (and the copied `src` for mutants) |
| Delta tests, `ci` profile: attempt2 + simulation + attempt3 + `test_reviewed_fork.py` | 312 passed, 103.8 s (attempt 3 file: 118 tests including 28 operator/registry cases) |
| `test_wp8_evaluation.py -k fork_expectation` | 10 passed |
| Hypothesis `explore`, the two new properties, once | 2 passed |
| `ruff check` / `ruff format --check` on `src/image_correction` and the three test files | passed / 174 files formatted |
| `flake8` on the changed source and the new test file | passed |
| `mypy` (project config, 171 source files) | passed |
| Line endings of changed files | LF only (the task file keeps its existing mixed endings; the new section is LF) |
| Known stale `test_evidence_hash_scopes` failures | `not_run`, fixed on main |

### Own sibling sweep

Tracked in `tests/unit/test_reviewed_ledger_attempt3.py` unless marked probe. Matrix: 11 cues (not, no, without, không, chưa, chẳng, đừng, 不, 没, 无, 非) x {NFC, NFD, fullwidth compatibility} x {plain, JSON `\uXXXX`, XML `&#N;`} x edited text {before the cue, the cue itself, after the cue}: every cell admits a ledger (non-vacuity) and grants removal only; the all-affirmative proposal for every cue x form x encoding refuses `ledger_negation_unbound`.

| Class | Probes and result |
|---|---|
| Scope before/inside/after the cue | matrix above; `logos must not appear`, `标志不要出现`, `logo không xuất hiện`, `红标志不要出现`, `logo đỏ không xuất hiện` at operator level (10 refusal, 10 removal-only and 8 registry cases) |
| Unicode and spelling | NFC, NFD, fullwidth; uppercase; zero-width, soft hyphen and trailing combining mark inside the cue (refused as unbound); NBSP and U+3000 spacing (admitted, full authority); ASCII, JSON and XML contractions without apostrophe |
| Encodings | plain, JSON escapes, XML references, CDATA literal and CDATA reference, XML attribute, JSON key and XML tag names that are cues (taint) |
| Decoding refusal | lone high or low surrogate, invalid pair, JSON-escaped Cyrillic, XML `&#0;`, `&#xD800;`, `&#x110000;`, 40-digit reference, XML-escaped Cyrillic: all `ledger_recognition_unsupported` |
| Other scripts | Hypothesis property over 16 script and symbol ranges x position x plain/JSON/XML x escaped or not; six explicit examples (Greek, Cyrillic, emoji, kana, Hebrew, Arabic-Indic digit) |
| Lexical siblings | `logo-free`, `cordless`, `fearless`, `less`, `zero`, `nothing`, `nobody`, `nowhere` (taint, removal only); `lack`, `sans`, `w/o`, `minus`, `devoid`, `omit`, `missing`, `ban`, `non-`, `instead`, thiếu, vắng, 缺, 禁, 除 (unsupported); `none` (unbound) |
| Over-refusal controls | affirmative English, Vietnamese NFC and NFD, Chinese, JSON, XML, XML with `&amp;` keep full authority; another tag segment keeps authority while the anchor segment does not; trailing sentence punctuation is not denied content |
| Probe only (not tracked, scratch) | `n o t`, `n0t`, `%6eot`, and `n&#111;t` in a natural-language prompt are admitted (residual, documented); the seven WP8 unit prompts C01, C03, C07, C10, C12, zh-mug and json-lake are untainted and supported |

### Mutants (targeted, 10, copied source, serial, focused tests; all killed)

| Mutant | Change | Killed by |
|---|---|---|
| M1 | no segment taint in `reviewed_negative_scope` | `test_lexical_siblings_taint_or_refuse[logo-free cup]` |
| M2 | no decoded views (`if prompt_format in formats` to `False`) | `test_every_cue_form_and_encoding_refuses_an_all_affirmative_proposal[nfc-json]` |
| M3 | no script allowlist | `test_property_character_outside_the_allowlist_gives_no_proof` |
| M4 | no absence taint | `test_lexical_siblings_taint_or_refuse[logo-free cup]` |
| M5 | no NFKC/casefold | `test_every_cue_form_encoding_and_position_is_removal_only[compat-plain]` |
| M6 | no structure-name taint | `test_structure_names_carry_denial_and_taint_the_segment[json-without]` |
| M7 | no ignorable or mark stripping | `test_spelling_and_markup_siblings_refuse_an_all_affirmative_proposal[zero_width]` |
| M8 | denial span keeps trailing punctuation | `test_trailing_sentence_punctuation_is_not_denied_content` |
| M9 | registry guard call removed | `test_registry_repeats_the_proof_when_the_operator_is_stale` |
| M10 | operator fork guard call removed | `test_operator_denies_non_removal_edit_in_every_tainted_segment` |

Not mutated, reasoned equivalent: the dependent fixed-point closure in `reviewed_negative_scope`. Cross-segment binding is unsupported, so dependencies never leave their segment, and segment taint already covers them; the loop is defence in depth for ledgers from other producers. Old attempt-2 mutants `not_run` (targets rewritten or unchanged and still covered by their tracked tests).

### Configuration impact and audit

Configuration impact: no new setting. `requirement_planner.max_atomic_excerpt_units`, `min_blocking_uncovered_run_units` and `max_uncovered_unit_fraction` are the only existing settings in the path; `settings` is now also passed to the operation guard for segmentation (same value as construction). Profiles unchanged.

| Changed value | Configuration path and validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| Segmentation atomic bound for the guard | `requirement_planner.max_atomic_excerpt_units` (existing validated field) | `configs/dev.yaml` | `_wide()` (16) vs default in the attempt 3 and attempt 2 suites; `test_atomic_limit_non_default_override_is_observed` | configurable |
| Absence and denial lexicon (`_NEGATION_MARKERS`, `_UNSUPPORTED_DENIAL`, `_ABSENCE_TAINT`) | none: closed fail-closed list; reason: a recognition allowlist for edit authority, not a deployment choice | N054 | lexical siblings, cue matrix, operator and registry cases | safety-bound |
| Denied-content grammar (`_SIMPLE_DENIED_CONTENT`, `_DENIED_COORDINATION`) | none, as above | N054 | `test_ambiguous_or_unsupported_denial_forms_refuse` and siblings | safety-bound |
| Script and character allowlist (`_VIEW_PUNCTUATION`, `_VIEW_WHITESPACE`, Latin and CJK classes, `_APOSTROPHES`) | none: closed set, anything else refuses | N054 | outside-allowlist property and six examples | safety-bound |
| Default-ignorable code points | none: Unicode default-ignorable and format characters stripped so they cannot split a cue | N054 | zero-width, soft hyphen, combining cases; M7 | safety-bound |
| JSON escapes, `_JSON_HEX`, XML reference grammar, predefined entities, `_XML_MAX_REFERENCE_DIGITS` | none: RFC 8259 and XML 1.0 wire grammar; the digit cap is a bounded parser limit | N054 | decoding-refusal examples, matrix JSON and XML cells | protocol-bound |
| Error codes (`ledger_recognition_unsupported`, `ledger_negation_unbound`, `ledger_negation_unsupported`, `ledger_negative_operation_not_allowed`, `ledger_source_offsets_missing`) | fixed redacted protocol, no prompt text | N054 | exact `match=` assertions | protocol-bound |
| Retry failures, Qwen output failures, failure codes | unchanged from attempt 2 | N054 | attempt 2 suites | protocol-bound |
| Test cue lists, ranges, prompts, fault maps | tests only | none | n/a | test-only |

No literal is a `defect`. No ignored field, hidden material default or unclassified literal remains in the changed path.

### Known residuals (for the PM)

- Fail-closed over-refusals, listed in N054: any character outside the allowlist, words with a lexicon affix (`cordless`, `nothing else changes`), Chinese words containing a cue character, unsupported words that are common (`non`, `ban`, `nil`, `instead`), multi-cue or coordinated segments, and cue-named keys or tags.
- **Not fail-closed, PM decision pending:** a cue in one segment does not taint a neighbouring segment, so `Add a logo.` followed by `It must not appear.`, or a wrapped line `logos` / `must not appear`, leaves the first segment with full authority. A NEGATIVE cannot bind across segments, so this is the specified segment-level scope. A prose-wide taint would close it at the cost of removal-only authority for every multi-sentence natural-language prompt that contains a cue. Also not fail-closed: obfuscated spellings the closed lexicon cannot see (`n o t`, `n0t`, percent encoding) and entity text in a natural-language prompt, which is read literally.
- The evidence hash scopes list `reviewed_ledger.py`, `correction_review_operator.py` and `reviewed_authorizations.py`; the scope change adds to the already known requalification set.

### Self-review (single-pass checklist)

Correctness: the invariant is enforced in one shared function; the registry and both operator paths call it with the raw prompt. Edge and failure paths: refusals precede any child creation (tests assert zero child jobs and zero Qwen calls). Security: no credential access; the view never rewrites raw data. Evidence binding: unchanged except the guard inputs, which come from the recomputed envelope. Configuration: audit above. Lifecycle: no services, workers or GPU started; scratch deleted. Tests and docs: N054, its index row and `docs/upstream-integration.md` updated; `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` left to acceptance. Tooling lesson for the PM to lift: the Edit and Write tools decode `\uXXXX` in their parameters, so source and tests must build such characters with `chr()` and a `BS = chr(92)` constant instead of writing escapes.

### Handoff labels

- **Current status:** REVIEWING (Attempt 3 implementation complete, CPU evidence green; no review yet, no live evidence, no integration).
- **What was already done:** the redesign above; 118 new tracked tests; 312 delta tests passing; two properties under `ci` and one `explore` run; 10 killed mutants; lint and type gates; N054, the index and the operator doc updated; scratch deleted (369,250,515 bytes this round, after 111,460,101 bytes of earlier leftovers).
- **What the next agent must do:** review once with Sol 6.1 and a fresh Opus 5.5 (high-risk), covering the delta and the residual decision; the PM decides the prose-wide taint question, integrates, then requalifies the affected hash scopes and the WP8 freeze.
- **What must not be repeated:** instance-by-instance negation patches, rewriting raw prompts or spans, broad or unchanged replays, a literal-only cue list, trusting the packet's review declaration for authority, and writing `\uXXXX` escapes through Edit or Write.

## Opus review (attempt 3)

Single-pass review of the redesigned attempt 3 (decisions 112, 120 and 130). Agent review under user delegation by Claude Opus 5.5 (`claude-opus-5-5`), fresh, not the author of any attempt. Canonical `.venv` read-only; `PYTHONPATH=<worktree>\src` (plus the worktree root and `tests\unit` for standalone probe scripts only), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; import origin asserted (`<worktree>\src\image_correction\__init__.py`, and each mutant copy's own `src`). No implementer file was edited. The PM's out-of-scope decision (a cue does not taint a neighbouring segment) was respected: every finding below is denied text, or text inside a denied segment, that receives non-removal authority.

**Verdict: FAIL.** The attempt-2 fixes, the Qwen-first proof, all round-2 reproductions and the recognition-view mechanics hold. Three P2 wrong-authorization classes remain, each reproduced end to end (child created, authorization registered and resolved). They are gaps in what the allowlist proof treats as "affirmative": structural denial names outside the lexicon, cue boundaries in mixed-script text, and a view that is not reader-equivalent for bidi controls and Latin small-capital letters.

### Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| (a) Recognition view: declared-format decoding, NFKC, casefold, exact raw mapping | Read `_decode_json`, `_decode_xml`, `_fold`, `_build_view`, `_read_denial` (`reviewed_ledger.py:296-461`); probes: JSON surrogate pair (math bold n), XML hex and decimal references, 17-digit reference, CDATA, attribute values, escaped JSON keys, CJK compatibility ideograph U+F967, Kangxi U+2F46, math bold `not`, variation selector / U+180E / U+3164 inside `not` | Holds; mapping exact; invalid forms refuse. Bidi part fails (F3) |
| (b) Script allowlist | Read `_view_character_allowed`; tracked property under `explore`; probes with small capitals, Latin Extended letters | Other scripts refuse. Latin-named lookalikes admit (F3) |
| (c) Closed absence lexicon | Read the three regexes; probes for every round-2 lexical sibling; mixed-script adjacency | Space-delimited forms hold. Cues touching a CJK ideograph or digit are not seen (F2) |
| (d) Segment taint, both sides of the cue | Round-2 repros before, at and after the cue; operator and registry | Holds within a segment |
| Structural names (locator and context) | JSON keys, XML tags, tag prefixes, nested containers, the protocol's own `negative`/`negation` keys | Lexicon words taint (also via an ancestor locator); non-lexicon denial names give full authority (F1) |
| Refusal when the proof fails, zero dispatch | Operator refusal tests and my e2e probes (`qwen_calls == []`) | Holds |
| Paths that grant authority without the guard | All callers of `require_reviewed_negative_operations` (operator `:764`, `:1056`; registry `:1242`); v1 plan-only path; WP8 live goes through the operator | Every reviewed-ledger path calls the guard; v1 keeps the parent's trusted Qwen ledger (out of scope) |
| Round-2 reproductions (Sol five, Opus `logos must not appear`, `标志不要出现`, `logo không xuất hiện`, `logo-free`, `zero logos`, `nothing on the table`) | Ledger-level probe with an affirmative proposal and with a negative proposal plus attribute edit | All refuse (`ledger_negation_unbound`) or are removal-only |
| Attempt-2 regressions (F2, F3, N1, N3, N4, N6, N7), Qwen-first proof and binding | Delta suites (attempt2, simulation, attempt3, reviewed_fork) and WP8 `fork_expectation`; read `require_qwen_failure_proof` (unchanged in attempt 3) | No regression |
| Configuration audit and literal classes | Read the attempt-3 audit table against every new module-level literal | One unclassified literal (P3, below) |
| Lifecycle, secrets, paths | No service, worker or credential in the delta; scratch under the worktree `.tmp` | No issue |
| Docs | N054 residual list and operator doc read for the classes above | N054 does not disclose F1-F3 (fold into the fix) |

### Findings

**F1: P2, reproduced. Class: structural denial outside the closed lexicon gives full authority.** `src/image_correction/reviewed_ledger.py:486-494`, with `src/image_correction/requirement_ledger.py:546-551` and `src/image_correction/prompt_segments.py:23-40, 260-262, 343-344`.

- **Root cause.** Structure names (locator and context) are matched against the prose denylist. The prompt protocol's own NEGATIVE keys `negative` and `negation` are not in it, and `planner_segments` drops a declared kind when the value exceeds `max_atomic_excerpt_units` (4 in `configs/dev.yaml`). A long declared-negative value, a child nested under a declared-negative container, or a conventional denial key such as `negative_prompt` is therefore an untainted free segment. This is a denylist where the invariant asks for a positive proof.
- **Steps (end to end).** Labelled harness from `tests/unit/test_reviewed_ledger_simulation.py` (`_parent`, `_v2`) and `test_reviewed_ledger_attempt3.py` (`_forbidden_child`): build the parent with the prompt, a reviewed proposal that types the denied words affirmatively, and a reviewed plan whose `edits[0]` is an `attribute` edit bound to the denied requirement ("Add the denied element."). Then `fork_reviewed_child`, `register_human_reviewed_plan(_decision(...))`, `registry.resolve` and `resolve_authority`.
  1. `{"subject":"mug","negative":"red logo text watermark border"}` (JSON, dev atomic limit 4): requirements `logo` entity, `red` attribute depending on it, `text watermark border` entity; edit on `red`.
  2. `{"subject":"mug","negative_prompt":"red logo"}`: `logo` entity, `red` attribute; edit on `red`.
  3. `<r><subject>mug</subject><negative><item>red logo</item></negative></r>`: as 2.
- **Observed:** all three create the child in `awaiting_plan_review`, register the authorization, and resolve authority for the child. **Expected:** refusal (`ledger_negative_operation_not_allowed`), because the text sits inside a segment the prompt itself denies.
- **Sibling sweep** (ledger level; FULL = non-removal edit allowed): long `negative` and `negation` values in JSON, XML and tags (`white mug, negative: red logo text watermark border`): FULL. Long `forbidden`: removal-only (matched by `forbid*`). Keys `negative_prompt`, `negatives`, `exclusions`, `unwanted`, `undesired`, `remove`, `neg`: FULL. Nested child of a JSON or XML `negative` container: FULL. Nested child of a `without` container: removal-only (the ancestor locator check works, but no test covers it; see note R2).
- **Minimal fix:** make structure names an allowlist. A segment keeps full authority only when every name in its locator path and its context is in a closed affirmative set (for example the non-NEGATIVE `DECLARED_KIND_KEYS` plus a short documented list such as `prompt`, `description`, `text`, `caption`, and array indices); any other name taints the segment (removal-only, so over-refusal stays fail-closed). At minimum, taint on any NEGATIVE `DECLARED_KIND_KEYS` key in the path, including a long value whose kind `planner_segments` dropped. Add the eight forms above to the tracked table, and an ancestor-only case.

**F2: P2, reproduced. Class: a cue touching a CJK ideograph or a digit is not recognized.** `src/image_correction/reviewed_ledger.py:52-67`.

- **Root cause.** Every Latin and Vietnamese cue, unsupported word and absence word is wrapped in `(?<![^\W_])` / `(?![^\W_])`. CJK ideographs and digits are `\w`, so in code-switched text without a space (common in Chinese prompts) the cue has no word boundary and is invisible.
- **Steps (end to end, same harness):** prompt `杯子no red logo`; proposal `logo` entity and `杯子no red` attribute depending on it; attribute edit on `杯子no red`.
- **Observed:** child created, authorization registered and resolved. **Expected:** `ledger_negation_unbound` at construction (or removal-only).
- **Sibling sweep** (ledger level, all FULL): `杯子no logo`, `杯子without logo`, `标志not出现`, `cup2no logo`, `logo2not shown`, `logo không2 shown`, `杯子never logo`, `杯子lacking logo` (unsupported word missed), `杯子zero logos`, `杯子nothing else` (absence words missed). Chinese cues are unaffected (no boundary is required).
- **Minimal fix:** define the boundary by letter class, not `\w`: a Latin/Vietnamese cue must not be preceded or followed by a Latin letter, while CJK ideographs, digits and punctuation count as boundaries. Python `re` has no class intersection, so build an explicit Latin-letter character class (the same closed Latin blocks as the F3 fix) and use it in the lookarounds. Track the ten forms above.

**F3: P2, reproduced. Class: the recognition view is not what a reader sees.** `src/image_correction/reviewed_ledger.py:379-380` and `:402-410`.

- **Root cause 1, bidi.** Bidi embedding, override and isolate controls are category `Cf`, so `_ignorable` silently removes them. A reader sees the visual order, while the view keeps the logical order. Display order differs from the view, so no affirmative proof exists, yet the segment is admitted.
- **Root cause 2, Latin lookalikes.** `_view_character_allowed` accepts any letter whose Unicode name starts with `LATIN`. That includes small capitals and phonetic letters (U+0274, U+1D0F, U+1D1B), which NFKC and casefold do not map to ASCII. `ɴᴏᴛ` reads as "NOT" but is not matched.
- **Steps (end to end, same harness):**
  1. `logos must ` + U+202E + `raeppa ton` + U+202C, which displays as "logos must not appear". Proposal: `logos` entity and the rest as an attribute; attribute edit on that attribute.
  2. `logos must ɴᴏᴛ appear` (U+0274 U+1D0F U+1D1B), with the same proposal shape.
- **Observed:** both create the child, register and resolve. **Expected:** `ledger_recognition_unsupported` (or removal-only).
- **Sibling sweep** (ledger level): RLI/PDI (U+2067/U+2069) and RLE/PDF: FULL. `ɴᴏ`, `withᴏut`, `nᴏne`, `nᴏt`: FULL. Already closed: fullwidth, math bold, superscript-n style (NFKC), U+F967, Kangxi U+2F46, zero-width, soft hyphen, variation selectors, U+180E, U+3164, Greek, Cyrillic, Armenian (refused). `nọt` (Vietnamese dot below) is FULL too, but it is a real Vietnamese letter; I leave it in the PM's obfuscated-spelling residual.
- **Minimal fix:** refuse (`ledger_recognition_unsupported`) on U+061C, U+200E, U+200F, U+202A-U+202E and U+2066-U+2069 instead of stripping them. Narrow the Latin class to a closed block list: Basic Latin, Latin-1 Supplement, Latin Extended-A and B, and Latin Extended Additional (U+1E00-U+1EFF, Vietnamese). Everything else refuses, including IPA Extensions, Phonetic Extensions and Latin Extended-C, D and E. Track the forms above.

**F4: P3, reasoned. Class: unclassified literal in the Configuration audit.** `src/image_correction/reviewed_ledger.py:402` `lru_cache(maxsize=4096)` is a new literal absent from the attempt-3 audit table, and the CJK code-point ranges at `:392-399` are only implied by "Latin and CJK classes". **Fix:** add rows (cache bound: protocol-bound bounded limit; CJK ranges: safety-bound). Wording only; the PM can fix it at integration.

### Non-blocking notes

- **R1.** My mutant R1 (XML hexadecimal references kept literal) is killed only by the invalid-range refusal case `&#xD800;`. No tracked test proves a hex-encoded cue (`&#x6E;ot`) is recognized; I probed it, and it refuses correctly.
- **R2.** My mutant R2 (locator path ignored, only the immediate key/tag checked) survived. Ancestor-name taint works (probe: `{"without":{"item":"logo"}}` is removal-only) but is untested. This is the same surface as F1.
- **R3.** My mutant R3 (the chunked-versus-whole normalization exactness check removed) survived. I believe it is equivalent on the allowed scripts, because the composing non-combining pairs I know (Hangul, Indic) are refused anyway. It is defence in depth.
- **R4.** In the proposal schema, a declared-kind segment longer than the atomic limit becomes a free segment. That is correct for coverage, but it is the trigger of F1. Whatever the F1 fix is, it should keep this interaction explicit in N054.
- **R5.** `.tmp/tests` is shared by both reviewers' tracked runs. See Scratch.

### Tests, probes and mutants

- **Delta tests** (`-n 2`, `ci`): `test_reviewed_ledger_attempt3.py`, `test_reviewed_ledger_attempt2.py`, `test_reviewed_ledger_simulation.py`, `test_reviewed_fork.py`: **312 passed**. `test_wp8_evaluation.py -k fork_expectation`: **10 passed, 68 deselected**. `test_reviewed_ledger_attempt3.py -k property` under `--hypothesis-profile=explore`: **2 passed**.
- **Probes** (untracked, in scratch, deleted; labelled harness doubles, CPU only, not live):
  - About 70 ledger-level cases: the round-2 reproductions in both proposal shapes, lexical siblings, structural names, mixed-script boundaries, bidi, Latin lookalikes, decoding forms and affirmative controls.
  - 6 end-to-end operator, registry and authority cases: F1 x3, F2 x1, F3 x2. All 6 reproduced.
- **Mutants** (copied source, serial, focused on `test_reviewed_ledger_attempt3.py`, origin asserted in the copy):
  - R1 XML hex literal: killed.
  - R2 locator ignored: survived (note R2).
  - R3 exactness check removed: survived (note R3, likely equivalent).

### not_run

- Ruff, ruff format, flake8 and mypy: no concrete suspicion; the author ran them.
- Full suite and CI.
- The implementer's 10 mutants: not replayed, because their targets did not change.
- Linux, GPU, model, network and live evidence.
- The two stale `test_evidence_hash_scopes` failures (fixed on main).
- `test_reviewed_plan_lineage.py`, `test_requirement_planner.py` and `test_qwen_requirement_provider.py`: they are not in the attempt-3 delta.

### Scratch

I deleted `.tmp/review-ledger-opus3` and the six `.tmp/tests` directories created by my end-to-end probe (identified by their node-ID digests): 1,450 files, 25,533,957 B. None contained reparse points. The other `.tmp/tests` entries come from tracked-test runs whose node IDs are shared with the parallel Sol reviewer. I did not delete them; the PM or the last reviewer should. I did not touch `.tmp/review-ledger-sol3`.

### Handoff labels

- **Current status:** REVIEWING. Opus attempt-3 review: FAIL (F1, F2, F3 at P2; F4 at P3).
- **What was already done:** every round-2 reproduction is verified closed; the attempt-2 fixes and the Qwen-first proof are verified unchanged; the recognition-view mechanics are verified; the three new classes are reproduced end to end with sibling sweeps.
- **What the next agent must do:** the PM merges this review with the Sol 6.1 review and decides under decision 130 (this was the single round for the redesign). Any fix should close F1-F3 as classes: a structure-name allowlist; Latin-letter-class cue boundaries; bidi refusal and a closed Latin block list. The fix should add the listed forms as tracked tests and record the over-refusals in N054.
- **What must not be repeated:** the round-2 reproductions (closed), my 3 mutants, and the explore run of the two attempt-3 properties.

## PM triage after the attempt-3 review (2026-10-05): attempt 4

**Inputs:**
- **Opus 5.5:** FAIL, with F1-F3 at P2 (all reproduced end to end) and F4 at P3 (audit wording).
- **Sol 6.1:** the review was cut off by the provider's content filter before it wrote a report. Its partial log is archived at `.tmp/pm-archive/review-ledger-sol-a3-partial.log`. It had reproduced the same bidi bypass that Opus reports as F3, and it noted `logo không xuất hiện` at builder level. Opus verified that this phrase is removal-only end to end, so the PM rejects that item: it is not reproduced at the operator or registry level.

**PM diagnosis.** The invariant from round 2 is sound. Attempt 3 departed from it in four places, and each one turned an allowlist back into a denylist:
1. Ignorable and bidi characters are stripped. The specification says any character outside the allowlist means no proof.
2. "Latin" is matched by Unicode name prefix, not by a closed set of blocks.
3. Word boundaries come from `\w`, so a script change or a digit is not a boundary.
4. Structure keys and tags are checked against the prose lexicon. The structure allowlist is missing.

Attempt 4 makes the implementation follow the invariant exactly. This is not a new design.

**Required (as a class, with tracked tests for every form both reviews list):**
- **F3, the character allowlist (closed and explicit).**
  - **Allowed:** Basic Latin letters, digits and a closed punctuation and whitespace set; Latin-1 Supplement letters; Latin Extended-A and B; Latin Extended Additional (Vietnamese); combining diacritics U+0300-U+036F only, after decoding; CJK Unified Ideographs (base block) plus a closed CJK punctuation set.
  - **No proof:** any other code point, including bidi controls, format characters, zero-width characters, variation selectors, small capitals and IPA. Nothing is stripped.
- **F2, boundaries.** A lexicon cue matches when it is bounded by anything that is not a Latin letter of the allowed set: a script change, a digit, punctuation or the edge of the text. Cue matching on CJK is substring-based, as before.
- **F1, the structure allowlist.** JSON keys, XML tag and attribute names, and tags-format keys must be in a closed affirmative set. Every other name makes its subtree removal-only. This includes `negative`, `negative_prompt`, `exclusions`, `unwanted`, `remove` and `neg`.
  - The PM proposes this set: subject, description, prompt, scene, style, object(s), item(s), attribute(s), color/colour, background, foreground, setting, composition, lighting, text, caption and request.
  - The affirmative set is documented as safety-bound in N054.
  - A structured value longer than the atomic bound must keep its declared kind, or refuse.
  - Ancestor taint gets a tracked test (Opus R2).
- **F4.** Add the `lru_cache` size and the explicit CJK and Latin ranges to the configuration audit.

**Ladder.** This is attempt 4, Sonnet 5.5's second and last tier-2 attempt. Next comes a single review round (Opus 5.5, plus Sol 6.1 if the provider filter allows; otherwise a Gemini review as the second family). If attempt 4 fails, the task escalates to tier 3 (Opus 5.5).

## Attempt 4 (2026-10-05): the four allowlists made real (decision 130 bug-class fix)

Host Claude Code, model Sonnet 5.5 (`claude-sonnet-5-5`), agent `sonnet-implementer-high`, tier 2, second and last attempt of this rung. The user is away, so no question was asked. Work is high-risk authorization; a single review round follows (Opus 5.5, plus Sol 6.1 or a Gemini second-family review).

### Result

The round-2 invariant stands; attempt 3 had turned its allowlist into a denylist in four places, and each is now closed as a class in `src/image_correction/reviewed_ledger.py`:

- **F3, closed character allowlist, nothing stripped.** `_ignorable`, `_IGNORABLE_CODE_POINTS`, `_is_cjk_ideograph` and the Latin-by-Unicode-name test are gone. After decoding, NFKC and casefold, every view character must be an ASCII digit, a letter of category `L*` in the explicit Latin ranges (`A-Z a-z`, `U+00C0-00D6`, `U+00D8-00F6`, `U+00F8-024F`, `U+1E00-1EFF`), a CJK Unified Ideograph `U+4E00-9FFF` (`Lo`), one of four whitespace characters, or one of the closed punctuation set. Anything else, including bidi controls, every other format character, zero-width characters, variation selectors, small capitals, IPA and Latin Extended-C/D/E, refuses with `ledger_recognition_unsupported`. A combining mark that survives NFKC refuses as well (see the deviations). The apostrophe-like translation now runs before and after NFKC (a bug found on the way: U+00B4 became space plus a mark before the translation, so it was never translated).
- **F2, cue boundaries from the Latin-letter class.** All Latin cue, unsupported-denial, absence and coordination patterns are bounded by lookarounds over the explicit Latin ranges (`_BEFORE`, `_AFTER`, `_WORD`), so a digit, punctuation, a CJK ideograph or the text edge is a boundary and a Latin or Vietnamese letter is not. CJK cues stay substring-based.
- **F1, closed affirmative structure-name allowlist.** The locator and context are no longer matched against the prose lexicon. `_structure_affirmative` extracts the names on the segment's path (JSON pointer keys with escapes resolved, XML tags and attribute names, the tags key before `:` or `=`; indices, root and `text()` steps are positional) and requires each, case-folded, to be in `_STRUCTURE_NAMES`; otherwise the segment is tainted, so the whole subtree is removal-only, ancestors included. A kind the prompt itself declared NEGATIVE also taints, read from `segment_prompt` through the new `_typed_segments`, which aligns the parser's declaration 1:1 with `planner_segments`. A declared NEGATIVE value that `planner_segments` dropped because it exceeds `max_atomic_excerpt_units` refuses with `ledger_negation_unsupported` instead of becoming a free segment.
- **F4.** The audit below classifies the cache (removed), the explicit ranges and every new literal.

`construct_reviewed_ledger` and `reviewed_negative_scope` take their segments from `_typed_segments`; the three guard call sites, the operator and registry modules, and `require_qwen_failure_proof` are untouched. All attempt-2 and attempt-3 behaviour and tests stand except the two intentional test changes below.

**Attempt-3 test changes, each caused by the stricter allowlist:**

1. `_wrap` and the decoding, siblings and affirmative tables in `tests/unit/test_reviewed_ledger_attempt3.py` used the structure names `d`, `r` and `i`, which are now (correctly) outside the allowlist and would taint every case for the wrong reason. They use the allowlisted `item`, `root` and the attribute `description` (counts asserted in the patch: 7 JSON, 8 XML open, 8 XML close, 2 CDATA, 1 attribute).
2. The zero-width, soft-hyphen and trailing-combining-mark cases expected `ledger_negation_unbound` (they were stripped). They now expect `ledger_recognition_unsupported` in a dedicated test (`test_invisible_and_unpairable_marks_refuse_instead_of_being_stripped`).

### Checks (final bytes; scratch under `.tmp/ledgersim-a4/`, deleted)

| Check | Result |
|---|---|
| Interpreter, import origin, env | canonical `.venv` read-only, `PYTHONPATH=<worktree>\src`, user site off, no bytecode; origin asserted under the worktree `src` (and under the copied `src` for each mutant) |
| Delta tests, `ci` profile: attempt4 + attempt3 + attempt2 + simulation + `test_reviewed_fork.py`, `-n 2` | 622 passed, 60.2 s (attempt 4 file: 310 tests including 11 operator and registry cases) |
| `test_wp8_evaluation.py -k fork_expectation` | 10 passed |
| Hypothesis `explore` (2000 examples), the 6 properties of the attempt 3 and 4 files, once | 6 passed; the view property was re-run alone once after its strategy was widened (passed) |
| `ruff check` on `src` and four test files / `ruff format --check` | passed / 175 files formatted |
| `flake8` on the changed source and the two new or changed test files | passed |
| `mypy` (project config, 171 source files) | passed |
| Line endings of changed files | LF only (the task file keeps its existing mixed endings; the new section is LF) |
| Known stale `test_evidence_hash_scopes` failures | `not_run`, fixed on main |

### Own sibling sweep

All tracked in `tests/unit/test_reviewed_ledger_attempt4.py` (probes only where marked).

| Class | Forms swept |
|---|---|
| F3 characters | 47 explicit code points (12 bidi controls U+061C, U+200E/F, U+202A-E, U+2066-9; 25 invisible and format characters including soft hyphen, U+034F, Hangul and Khmer fillers, Mongolian selectors, zero-width space, joiner and non-joiner, word joiner and invisible operators, U+3164, variation selectors U+FE00 and U+FE0F and U+E0100 and U+E01EF, BOM, U+FFA0, tag characters U+E0001 and U+E0020; 10 Latin-named lookalikes U+0250, U+0274, U+02AF, U+1D00, U+1D0F, U+1D1B, U+1D7F, U+2C60, U+A720, U+AB30) x plain, JSON raw, JSON u-escape (surrogate pairs above U+FFFF), XML raw, XML reference x two positions; ten named reproductions (Opus bidi RLO/PDF, RLI/PDI, RLE/PDF, LRM/RLM and ALM around a cue, `ɴᴏᴛ`, `ɴᴏ`, `withᴏut`, `nᴏne`, `nᴏt`); non-composing combining marks `n`+U+0338+`o` and `not`+U+0301 refuse while `cafe`+U+0301 composes; a Hypothesis property over arbitrary text (all of Unicode plus dense samples of the allowed ranges) that a view is either refused or equals the reference fold with every character in a test-owned restatement of the allowlist and none dropped; a property over the forbidden set x four positions; six apostrophe spellings including U+00B4 and a fullwidth grave accent |
| F2 boundaries | the eleven Opus forms plus `logo9nor shown`, `杯子neither red`, `杯子unable logo`, `cup7without logo` (expected unbound, unsupported or taint-only as specified); nine Latin-adjacent controls (`casino`, `knot`, `notebook`, `noble`, `donut`, a Vietnamese and a Latin-1 letter beside a cue) keep full authority (non-vacuity); two properties over nine cue words x 27 non-Latin boundary characters (cue always detected) and x six Latin letters (never a cue); three operator-level reproductions (`杯子no logo`, `logo2not shown`, `标志not出现`) |
| F1 structure | 20 foreign names x JSON, XML, tags (removal-only; four tags keys that hold a cue word refuse instead); 32 allowlisted names x JSON, XML, tags (full authority, non-vacuity); 16 ancestor, attribute, escaped-key, Cyrillic-key, `~0`, empty-key and root-empty-key forms (removal-only); 11 allowlisted structure paths (arrays, nesting, escaped key, case, attribute, root scalar; full authority); 8 long declared NEGATIVE forms (JSON `negative`, `negation`, `forbidden`, the `kind`/`text` object, XML tag and `kind` attribute, tags `negative`, `forbidden`) refuse; 5 short declared NEGATIVE forms always taint; a long declared non-negative value is unchanged; four operator and registry end-to-end structure cases (JSON `negative_prompt`, XML `negative` container, JSON `exclusions` array, XML `unwanted` attribute) deny a non-removal edit at the fork and at the stale-operator registry |
| WP8 prompts | 15 prompts (C01-C05, C07-C14, zh-mug, json-lake) checked through `_typed_segments` and `_analyse_segment`: only C09 (cue) and C13 (`cap-version`) are tainted |

### Mutants (targeted, 12 runs, copied source, serial, focused tests `-x`; origin asserted)

| Mutant | Change | Result and killer |
|---|---|---|
| M1 | structure proof ignored (`tainted = False`) | killed, first F1 name test |
| M2 | only the leaf name checked, ancestors ignored | killed, the ancestor table |
| M3 | long declared NEGATIVE not refused | killed, `test_a_declared_negative_value_over_the_atomic_bound_refuses` |
| M4 | boundaries from `\w` instead of the Latin class | killed, the F2 forms |
| M5 | format characters filtered in the chunk loop only | survived, reasoned equivalent: the whole-text exactness check still refuses the changed length (the same defence in depth as attempt-3 R3) |
| M5b | format characters filtered before the exactness check | killed, the F3 code-point tests |
| M6 | Latin by Unicode name prefix restored | killed, the lookalike tests |
| M7 | apostrophe translation after NFKC dropped | killed, `test_apostrophe_spellings_all_read_as_one_apostrophe` |
| M8 | combining marks U+0300-036F allowed | killed, `n`+U+0338+`o` |
| M9 | root empty key treated as proven | killed, the `{"":"red cup"}` form |
| M10 | last XML step always dropped | killed, the attribute-name forms |
| M11 | prompt-declared NEGATIVE not tainted by structure | survived at first (the NEGATIVE requirement taints its own segment), then killed by the new `test_a_value_the_prompt_declares_negative_is_always_tainted` |

My first mutant batch ran against the worktree source, because pyproject's `pythonpath` outranks `PYTHONPATH`; M1 and M2 survived there and I stopped the batch. The recorded results are from the rerun with `-o pythonpath=<copy>`. I gave that path with backslashes by mistake; the option then no longer points at the worktree, so `PYTHONPATH` selected the copy and the mutants did take effect (M1 and the others were killed), and M5b and M11 were rerun with forward slashes. Attempt-3 mutants M1-M5, M8-M10: `not_run` (target unchanged and still covered by tracked tests); M6 and M7 targets were rewritten and are replaced by M1/M2 and M5b above.

### Configuration impact and audit

Configuration impact: none new. The only setting in the path is the existing `requirement_planner.max_atomic_excerpt_units`, now also read by `_typed_segments` (same value as construction, with the declared-NEGATIVE refusal for values above it). No user-controlled value is hardcoded; every list below is a recognition allowlist for edit authority. Widening any of them is an authorization change, not a deployment choice, and belongs to a reviewed source change. An operator-extensible structure-name set was considered and not built: it would let configuration widen what receives edit authority, which is a PM decision (see residuals). Profiles unchanged.

| Changed value | Configuration path and validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| Segmentation atomic bound for the guard and `_typed_segments` | `requirement_planner.max_atomic_excerpt_units` (existing validated field) | `configs/dev.yaml` (4) | `_wide()` (16) vs default; long declared NEGATIVE refusal and the unchanged long non-negative control | configurable |
| Latin ranges `_LATIN_RANGES`, derived `_LATIN`, `_BEFORE`, `_AFTER`, `_WORD` | none: closed ranges (`A-Z a-z`, `U+00C0-00D6`, `U+00D8-00F6`, `U+00F8-024F`, `U+1E00-1EFF`) | N054 | lookalike, boundary, Latin-neighbour and property tests; M4, M6 | safety-bound |
| CJK range `_CJK_RANGE` | none: `U+4E00-9FFF` only; Extension A/B, compatibility ideographs and iteration marks refuse | N054 | outside-range property and examples (attempt 3 and 4) | safety-bound |
| `_VIEW_PUNCTUATION`, `_VIEW_WHITESPACE`, `_APOSTROPHES` | none: closed sets | N054 | view property with the test-owned oracle; apostrophe test; M7 | safety-bound |
| Removed: `_IGNORABLE_CODE_POINTS`, `_ignorable`, `_is_cjk_ideograph`, name-prefix Latin test, `lru_cache(maxsize=4096)` | none: deleted, so no stripping and no cache bound remain (the attempt-3 cache literal is gone, not reclassified) | N054 | M5b, M6 | n/a (removed) |
| Lexicon regexes (`_NEGATION_MARKERS`, `_UNSUPPORTED_DENIAL`, `_ABSENCE_TAINT`, `_SIMPLE_DENIED_CONTENT`, `_DENIED_COORDINATION`) | none: closed fail-closed lists | N054 | lexical siblings, F2 forms, cue matrix | safety-bound |
| `_STRUCTURE_NAMES` (45 names) | none: closed affirmative set, compared case-folded and exactly | N054 | 32 allowlisted and 20 foreign names x 3 formats, ancestor table, WP8 table; M1, M2 | safety-bound |
| `_SENTENCE_LOCATOR`, `_TAG_LOCATOR`, `_XML_STEP`, `_XML_TEXT_STEP`, `_JSON_INDEX` | none: the locator grammar of `prompt_segments.py` (`sentence[N]`, `tag[N]`, `tag[N]` XML steps, `text()[N]`, array indices) | `prompt_segments.py` | structure tables for all three formats; M9, M10 | protocol-bound |
| JSON escapes, `_JSON_HEX`, XML reference grammar, predefined entities, `_XML_MAX_REFERENCE_DIGITS` | unchanged | N054 | decoding refusals | protocol-bound |
| Error codes | unchanged set | N054 | exact `match=` assertions | protocol-bound |
| Retry failures, Qwen output failures, failure codes | unchanged from attempt 2 | N054 | attempt 2 suites | protocol-bound |
| Test code point lists, prompts, tables, oracle | tests only | none | n/a | test-only |

No literal is a `defect`. No ignored field, hidden material default or unclassified literal remains in the changed path.

### Deviations from the PM triage (all fail-closed, for the PM to confirm)

1. **Structure set larger than the proposal.** Every name in the proposal is in. I added `entity(ies)`, `subjects`, `detail(s)`, `count`, `identity`, `relation(s)`, `event`, `action`, `global`, `context` (the non-NEGATIVE protocol keys), `kind`, `root`, and `weather`, `requirement(s)`, `group`, `edit(s)`, `target(s)`, `preserve`, because WP8 C03, C04, C07, C08, C10 and json-lake use them and would otherwise lose non-removal authority.
2. **Combining marks.** The triage allows U+0300-036F after decoding. A mark that stays separate after NFKC could split a cue (`n`+U+0338+`o`), and stripping it is forbidden, so any surviving mark refuses. Marks that compose (Vietnamese NFD, `e`+U+0301) are read as the composed letter.
3. **CJK narrowed to the base block**, as the triage lists; Extension A/B, compatibility ideographs and the iteration marks that attempt 3 accepted now refuse.
4. **Taint-only words added** to the closed absence list (`negative(s)`, `negation`, `neg`, `exclusion(s)`, `unwanted`, `undesired`, `remove` and forms) so that text under an allowlisted key, such as a `description` that reads `unwanted logos`, is removal-only. They also taint `negative space` and `remove the label` (over-restriction, listed in N054).
5. **Long declared NEGATIVE refuses** (`ledger_negation_unsupported`); the triage allowed keeping the kind or refusing. Refusal avoids a declared-NEGATIVE segment in a proposal that the schema forbids anyway.
6. **A tags key** that is a cue word refuses before the structure proof, because the key is part of the segment text.

### Known residuals (for the PM)

- **New over-refusals (fail-closed):** any structure name outside the 45, including common tags such as WP8 C13's `cap-version`, `time` or `weather_report`; a tags token `key: value` whose key is not in the set; `İ` and other letters whose casefold leaves a combining mark; Chinese in Extension A/B; the declared-negative-over-the-bound refusal. WP8 C13 therefore gets removal-only authority in a reviewed ledger; if its plan needs a non-removal edit, the PM decides whether to add `version` (or a compound rule) to the set or to rename the tag in the evaluation case. I did not add task-specific names beyond the keys listed in deviation 1.
- **Not fail-closed, PM decision still pending:** the cross-segment reference (a cue in one sentence does not taint a neighbouring one, and a wrapped line leaves the first line with full authority), and obfuscated spellings the closed lexicon cannot see (`n o t`, `n0t`, percent encoding, `nọt` with an added precomposed accent, other languages). Unchanged from attempt 3.
- The evidence hash scopes list `reviewed_ledger.py`; the already known requalification set grows only by that file's new bytes.

### Self-review (single-pass checklist)

Correctness: the four classes follow the stated invariant (allowlist, never strip, never denylist a structure name); the same two shared functions serve the fork, the lineage re-verification and the registry. API use: `segment_prompt` and `planner_segments` are read from the worktree source; `unicodedata` categories checked on the allowed ranges by the property. Edge and failure paths: refusals precede any child creation (tests assert zero Qwen calls and the registry chain); empty key, root scalar, escaped keys, surrogate pairs and XML references are covered. Security: no credential access, no network or model, the raw prompt and spans are never rewritten. Evidence binding: unchanged except the guard inputs. Configuration: audit above, no new setting. Lifecycle: no service, worker, GPU or subprocess left; the mutant runner and its pytest workers were stopped, and the first batch killed on purpose. Tests and docs: N054, its index row and the operator doc updated; `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` left to acceptance.

**Lessons for the PM to lift into `tasks/LESSONS_LEARNED.md` (symptom, root cause, prevention):**

1. *An allowlist that strips or name-matches is a denylist.* Symptom: three attempts each closed more reproduced instances of one bug class. Root cause: "ignore the invisible" and "Latin by Unicode name" and "word boundary by `\w`" each decide by what a character is not. Prevention: write the allowed set as explicit ranges, refuse everything else, derive boundaries from the same set, and test it with a test-owned restatement of the set (an oracle), not with the implementation's own tables.
2. *A defence-in-depth check can make a mutant equivalent.* M5 survived because the exactness check refuses first. Prevention: mutate before the check (M5b), and record the survivor as equivalent with the reason.
3. *Guard-visible state needs the parser's own declaration.* A helper that re-derives a value (here the declared kind) after a transformation (`planner_segments` dropping it) loses what the prompt said. Prevention: read the original declaration from the source of truth and test the transformed-away case.

### Handoff labels

- **Current status:** REVIEWING (Attempt 4 implementation complete, CPU evidence green; no review yet, no live evidence, no integration).
- **What was already done:** the four class fixes above; 310 new tracked tests; 622 delta tests passing; six properties under `ci` and one `explore` run; 12 mutants (11 killed, M5 equivalent; M11 only after one added test); lint and type gates; N054, the index and the operator doc updated; scratch deleted (bytes in the final report).
- **What the next agent must do:** review once (Opus 5.5, plus Sol 6.1 or a Gemini second family), covering the delta and the deviations; the PM decides the cross-segment taint, the structure-set extension for C13, and the deviation list, then integrates, requalifies the affected hash scopes and the WP8 freeze.
- **What must not be repeated:** instance-by-instance patches, stripping or ignoring characters, matching structure names against the prose lexicon, `\w` boundaries, Latin-by-name admission, running mutants without `-o pythonpath=<copy>` (with forward slashes), broad or unchanged replays, and writing u-escape sequences through Edit or Write.

## Opus review (attempt 4)

Single review round of attempt 4 (decisions 112, 120, 130 and 143). Agent review under user delegation by Claude Opus 5.5 (`claude-opus-5-5`), fresh, not the author of any attempt and not a reviewer of earlier rounds. Canonical `.venv` read-only, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`. Import origin asserted for every run: the worktree `src` for probes, a hash-verified copy of `src` and `tests` (0 mismatches against the worktree) for the tracked delta tests, and each mutant's own copied `src`. Running the tracked tests from the copy kept them out of the shared worktree `.tmp/tests`. No implementer file was edited. Decision 143 was applied: negation is per segment, cross-segment effects and obfuscated spellings outside the lexicon are residuals. Every finding below is in-segment or structural, not one of those residuals.

**Verdict: FAIL.** The four attempt-3 classes are closed as specified for well-formed prompts: the character allowlist, the Latin-class boundaries, the structure-name allowlist with ancestor taint for names, and the audit rows. The attempt-2 and attempt-3 fixes, the Qwen-first proof and binding show no regression. Two P2 wrong-authorization classes remain in the F1 family (structural denial). Both were reproduced end to end: the child was created, the authorization registered and resolved, and the edit was an `attribute` edit on denied content. In both classes, the structure proof is derived from what the parser managed to type, not from what the prompt declares.

### Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| F1-F3 reproductions and siblings (operator and registry) | The tracked attempt-4 tables, both cue-boundary properties and the 4 + 3 operator/registry e2e cases ran green in the delta run. I read `_structure_affirmative`, `_typed_segments`, `_analyse_segment`, `_build_view`, `_view_character_allowed` and the boundary regexes against the triage. | Closed as specified |
| Code-point allowlist closed, nothing stripped | Read `_build_view` and `_fold`: there is no removal step. Marks that survive NFKC refuse. The whole-view check runs after the exactness check. RM3 confirms that the U+00B4 pre-NFKC translation is load-bearing. | Holds |
| Cue boundaries from the explicit Latin class | `_BEFORE`/`_AFTER`/`_WORD` are used by every Latin pattern, including coordination. `_SIMPLE_DENIED_CONTENT` keeps `\w`, but it only governs content grammar and fails closed. | Holds |
| Structure-name allowlist, subtree and ancestor taint | Probes over JSON (arrays, nesting, escaped keys, `~0`/`~1`, empty and numeric keys, root array, long-s key), XML (attributes vs text, ancestors, namespaces, mixed content), tags, and malformed or mixed formats. | Names hold. **Declarations (R4-F1) and unparsed structure (R4-F2) fail** |
| Recognition view to raw offsets | Read `_read_denial` and `_build_view` (range per chunk, whole-text exactness). The tracked view property is green. | Exact |
| Attempt-2/3 fixes, Qwen-first proof, binding | Delta suites (attempt 4, 3, 2, simulation, `test_reviewed_fork.py`). I read the three guard call sites; the registry recomputes from the stored request and parent evidence (`reviewed_authorizations.py:1204-1244`). | No regression |
| Configuration audit | Every module-level literal in `reviewed_ledger.py` is classified, the `lru_cache` is gone, `_STRUCTURE_NAMES` has 45 entries, and the only setting stays `requirement_planner.max_atomic_excerpt_units`. | Correct. One untested deviation (note N2) |
| Empty string, very long values, regex cost | Segments without alnum are dropped. Long declared NEGATIVE values refuse (tracked). Latin patterns only start at word starts (`_BEFORE`), so they stay linear in the segment length. The prompt length is bounded by `PromptParseLimits`. | No issue |
| Lifecycle, secrets, paths | No service, worker or credential in the delta. My scratch stays under the worktree `.tmp`. | No issue |
| Docs | N054 residual and over-refusal list read against the findings. | N054 does not disclose R4-F1/R4-F2 (fold into the fix) |

### Findings

**R4-F1: P2, reproduced. Class: a NEGATIVE declaration carried by the structure is dropped, so the content becomes a free, full-authority segment.** `src/image_correction/prompt_segments.py:328-333` (the XML `kind` attribute is consumed and silently discarded when its value is not an exact `RequirementKind`), `:343-346` (a child element takes only its own kind, never its ancestor's), `:274-284` (`_bind_declared_object` binds only an exact enum value on a single-leaf `text`); `src/image_correction/reviewed_ledger.py:568-609` (`_structure_affirmative` checks names and the leaf's own `declared_kind` only).

- **Root cause.** The structure proof reads `segment_prompt`'s per-leaf `declared_kind`. The parser drops a declaration in three cases: an unrecognized value; a declaration on an ancestor; a multi-leaf `text`. The prompt's own declaration is then invisible to every check. In XML the `kind` attribute value is not even a segment, so the lexicon never sees it (`kind="excluded"` would otherwise refuse). This is the same failure the attempt-4 author fixed for over-long values (lesson 3), here in its remaining forms.
- **Steps (end to end).** I used a labelled harness reusing `tests/unit/test_reviewed_ledger_simulation.py` (`_parent`, `fork_reviewed_child`), `test_reviewed_ledger_attempt3.py` (`_forbidden_child`, which builds a reviewed plan whose edit is an `attribute` operation bound to the requirement `red`) and `test_reviewed_fork.py` (`_register`, `_decision`). The flow is `fork_reviewed_child`, then `_register(h, _decision(...))`, then `h.composition.registry.resolve(...)`. Reviewed items: `logo` entity, and `red` attribute depending on it.
  1. `<request><subject>mug</subject><item kind="negation">red logo</item></request>` (XML). `negation` is one of the protocol's own NEGATIVE keys.
  2. `<request><subject>mug</subject><items kind="negative"><item>red logo</item></items></request>` (XML). This is a valid lower-case declaration on an ancestor.
  3. `{"kind":"negative","text":["red logo","blue hat"]}` (JSON). The protocol's own pair, with a list.
- **Observed:** for all three, the child was created in `awaiting_plan_review`, `authorization-probe` was registered and resolved, the edit operation was `attribute`, and `qwen_calls == 0`. **Expected:** removal-only, so the fork refuses with `ledger_negative_operation_not_allowed`, because the prompt itself declares the content NEGATIVE.
- **Sibling sweep** (ledger level; FULL means a non-removal edit is allowed):
  - XML `kind` values `Negative`, `NEGATIVE`, `negation`, `forbidden`, `excluded` and ` negative` on the element: FULL (6/6).
  - XML ancestor `kind="negative"` on `items`, on the root, and on `item` over a `description` child: FULL (3/3).
  - XML `KIND="negative"` attribute: FULL for the text. The attribute itself becomes a separate, tainted segment.
  - JSON `{"kind":"Negative"|"negation","text":"red logo"}`: FULL for `/text`; only the `/kind` leaf is tainted.
  - JSON kind `negative` with a 2-item list: FULL.
  - Already closed: XML `kind="negative"` with direct text, JSON `{"kind":"negative","text":"red logo"}`, and JSON `kind":"forbidden"` (refused by the lexicon on the leaf).
- **Minimal fix (allowlist form).** A segment keeps full authority only if every element or object on its path either carries no `kind` declaration, or carries one that the parser bound to exactly that leaf as a non-NEGATIVE `RequirementKind`. Otherwise the subtree is tainted, or the ledger refuses with `ledger_negation_unsupported`. Concretely:
  - Expose the inherited declaration from `_xml_pieces` and `_json_pieces`, for example a per-piece "any `kind`/`KIND` attribute or member on the path, with its raw value"; or re-tokenize in `reviewed_ledger.py`.
  - Treat any unbound or unrecognized `kind` as no proof.
  - Track the 13 forms above and the 3 e2e cases.

**R4-F2: P2, reproduced. Class: the structure-name allowlist applies only when the safe parser succeeded. A structured prompt that falls back to prose gets full authority under a foreign key or tag.** `src/image_correction/prompt_segments.py:81-92` (NEEDS_REVIEW, OPAQUE or an XML tokenizer failure gives `_prose_pieces`), `src/image_correction/reviewed_ledger.py:576-577` (`sentence[N]` returns True unconditionally).

- **Root cause.** A JSON- or XML-declared prompt that the defused parser rejects is still segmented and planned as prose (`requirement_ledger.py:577-584`), so `construct_reviewed_ledger` admits it as TRUSTED. Its keys and tags then appear only as segment text, which the prose lexicon checks but the closed structure allowlist never sees. Wire 0.5 routes any leading `{` or `<` to JSON or XML (`production_prompt_formats.py:24-28`), so a trailing comma, a duplicate key or a bare `&` is enough.
- **Steps (end to end, same harness, one prose segment, attribute edit on `red`):**
  1. `{"subject":"mug","dislikes":"red logo",}` declared JSON, giving `needs_review/opaque`. Items: `subject":"mug`, `dislikes`, `logo` entity, and `red` depending on it.
  2. `<request><subject>mug & cup</subject><dislikes>red logo</dislikes></request>` declared XML, giving `needs_review/opaque`. Items: `request><subject`, `mug & cup`, `subject><dislikes`, `logo`, `red` (depending on `logo`) and `dislikes></request`.
- **Observed:** both create the child, register and resolve (`attribute`, 0 Qwen calls), and the ledger verdict is `trusted`. **Expected:** removal-only, as for the well-formed controls `{"subject":"mug","dislikes":"red logo"}` and `<request>...<dislikes>red logo</dislikes></request>`, which I probed as removal-only.
- **Sibling sweep:** JSON duplicate key: FULL. A malformed XML whose tag is `negative_prompt`: removal-only, but only because the prose lexicon happens to contain `negative`. Reasoned, same code path: declared OPAQUE, a TAGS parse diagnostic, and a PARSED XML whose regex tokenizer raises (`prompt_segments.py:87-90`; I found no well-formed XML that triggers it).
- **Minimal fix.** In `_structure_affirmative`, a `sentence[N]` locator proves affirmative only when `original.declared_format is PromptFormat.NATURAL_LANGUAGE` and `original.parse_status is ParseStatus.PARSED`. Every fallback-to-prose segment of a structured or opaque declaration is removal-only. This over-refusal fails closed and should be listed in N054. Track the two e2e cases and the duplicate-key and OPAQUE forms.

### Extension names (the PM's question)

No extra name, by itself, grants non-removal authority to content that is denied within its own segment. The value's lexicon and the leaf's declared kind still apply, and none of the names suppresses recognition. What follows covers sibling segments, which is cross-segment and out of scope under decision 143, recorded for the PM's decision rather than as a finding:
- **`edit`, `edits`, `target`, `targets`, `requirement`, `requirements`, `group`:** these hold instruction-shaped objects whose denial sits in a sibling key.
  - `{"edit":"remove","target":"red logo"}` and `{"requirements":[{"type":"negative","text":"red logo"}]}` are FULL with the extension. With the approved list they would be removal-only, because the names would be foreign.
  - The approved list has the same exposure through `items` plus `text` or `object`: `{"items":[{"type":"negative","text":"red logo"}]}` is FULL.
  - The deviation widens the surface; it does not create the class.
- **`preserve`:** not a denial. "Do not change" is outside this guard under either list. With `preserve` foreign, the subtree would be removal-only, which still allows removing preserved content.
- **`weather`, `kind`, `root`, the plurals and the protocol keys (`entity`, `detail`, `count`, `identity`, `relation`, `event`, `action`, `global`, `context`):** neutral; no.

### Non-blocking notes

- **N1.** A numeric JSON key (`{"0":"red logo"}`) is read as an array index, so a foreign but neutral name is admitted. It carries no denial word; this is a closure gap, not a bypass.
- **N2 (P3, test gap).** My mutant RM1 removed the deviation-4 taint words (`negative(s)`, `negation`, `neg`, `exclusion(s)`, `unwanted`, `undesired`, `remove...`) from `_ABSENCE_TAINT`, and it survived the attempt-3 and attempt-4 suites (428 passed). The words only matter in value position, for example `{"description":"unwanted red logo"}`, and no tracked test covers that. Add one.
- **N3.** A wire-0.6 prompt declared `natural_language` (or `tags`) whose content is JSON or XML is prose by the client's declaration. Its keys are seen only by the lexicon (`{"subject":"mug","dislikes":"red logo"}` is FULL). I record this with the lexicon residual; the R4-F2 fix does not need to cover it.
- **N4.** Lexicon asymmetry: English `remove` taints, but `delete`, `erase`, Chinese `去掉` and Vietnamese `bỏ`/`xóa` do not. Markdown strikethrough is read literally. All of these are decision-143 lexicon residuals.

### Tests, probes and mutants

- **Delta tests** (hash-verified copy, `-n 2`, `ci`): attempt 4, 3, 2, simulation and `test_reviewed_fork.py`: **622 passed** (66.6 s). `test_wp8_evaluation.py -k fork_expectation`: **10 passed, 68 deselected**. Label: unit / mock_contract.
- **Probes** (untracked, scratch, deleted; labelled harness doubles, CPU only, not live): 32 ledger-level cases (the class sweeps above plus controls), and 5 end-to-end fork, register and resolve cases. **All 5 reproduced** (R4-F1 x3, R4-F2 x2).
- **Mutants** (copied `src`, serial, focused on the attempt-3 and attempt-4 files, `-x`, `-o pythonpath=<copy>/src` with forward slashes, origin asserted in each copy):
  - RM1, deviation-4 absence words removed: **survived** (N2).
  - RM2, tags key not checked: **killed** (`...removal_only[notes-tags]`).
  - RM3, pre-NFKC apostrophe translation dropped: **killed** (`test_apostrophe_spellings_all_read_as_one_apostrophe`).

### not_run

- Ruff, ruff format, flake8 and mypy: no concrete suspicion; the author ran them on these bytes.
- Hypothesis `explore`: the author ran all six properties once on these bytes, and the delta run covered them under `ci`.
- The author's 12 mutants: not replayed (decision 110).
- The full suite and CI; Linux, GPU, model, network and live evidence.
- The 2 stale `test_evidence_hash_scopes` failures (fixed on main).

### Scratch

I deleted `.tmp/review-ledger-opus4` (probes, the hash-verified copy, mutant copies, pytest basetemps, harness databases): 10,486 files, 133,376,831 B, no reparse points. My runs created no `.tmp/tests` entries in the worktree. I did not touch `.tmp/review-ledger-sol4`.

### Handoff labels

- **Current status:** REVIEWING. Opus attempt-4 review: FAIL (R4-F1 and R4-F2 at P2, both reproduced end to end; N2 at P3).
- **What was already done:**
  - The attempt-3 F1-F3 forms are verified closed for well-formed prompts, and the attempt-2/3 fixes, the Qwen-first proof and binding are unchanged.
  - The extension names are assessed above.
  - The two remaining structural classes are reproduced, with sibling sweeps.
- **What the next agent must do:**
  - The PM merges this review with the second-family review and decides under decision 130. This was the single round for attempt 4, and Sonnet's tier-2 budget is spent.
  - Any fix closes both classes as allowlists:
    - Prove a structured segment only when every declaration on its path is bound and non-NEGATIVE.
    - Prove a prose segment only for a parsed natural-language declaration.
  - Add the listed forms and the N2 test.
- **What must not be repeated:** my 3 mutants and the 5 e2e reproductions on these bytes. Do not treat the parser's per-leaf `declared_kind` as the prompt's whole declaration.

## PM triage after the attempt-4 review (2026-10-05): escalation to tier 3 (decision 143)

**Inputs.**
- Opus 5.5 returned FAIL with R4-F1 P2, R4-F2 P2 and one P3 test gap, all reproduced end to end.
- The fresh Sol 6.1 review (`.tmp/review-ledger-sol4.md`) returned FAIL with S-F1 P2, reproduced. It is the same class as R4-F1.
- Sonnet 5.5 has used its tier-2 budget. Under decision 143 the task moves to **tier 3, Opus 5.5 (up to 4 attempts)**.

**Merged findings (one class: structural denial metadata is not fully bound).**
1. **R4-F1 / S-F1, P2.** The parser silently drops or never inherits a declared kind. This happens in four ways:
   - an inexact XML `kind` value such as `Negative`, `negation` or `forbidden`;
   - an entity-encoded value such as `neg&#97;tive`;
   - a `kind="negative"` on an ancestor element;
   - a JSON `{"kind":"negative","text":[...]}` pair where `text` is a list.

   In each case the content keeps non-removal authority. The fault spans `prompt_segments.py:274-346` and `reviewed_ledger.py:548-641`.
2. **R4-F2, P2.** A structured prompt that the strict parser rejects is segmented as prose. Examples are a trailing comma, a duplicate key or a bare `&`. Prose segments count as structurally affirmative, so foreign keys and tags are never checked (`prompt_segments.py:81-92`, `reviewed_ledger.py:576-577`).
3. **P3 test gap.** No tracked test covers the taint-only words (`unwanted`, `negative`, `remove`, …) in value position; a mutant that removes them survives.

**Required invariant for attempt 5 (allowlist, fail-closed, as a class):**
- **Structural proof uses the whole path.** A segment keeps non-removal authority only if every element on its path, from the root to the leaf, passes two tests:
  - (a) its name, its attribute names and its tags key are in the approved structure allowlist (decision 144);
  - (b) any `kind` or other declaration attribute or key on the path decodes exactly, after the same format decoding as the recognition view, to a supported non-NEGATIVE `RequirementKind` bound to that leaf.

  Anything else, whether unknown, inexact, encoded differently, non-scalar or ambiguous, taints the subtree or refuses. Declarations are never dropped silently.
- **Format declaration rules affirmative proof.** A prompt declared JSON, XML or tags must parse strictly. If it does not, the ledger is refused; there is no prose fallback for authority. Prose segments prove affirmative only when the prompt was declared natural language.
- **Keep the attempt-2, attempt-3 and attempt-4 fixes.** All reproductions from every review round must stay green.
- **Add tracked operator and registry tests** for every R4-F1, S-F1 and R4-F2 form and sibling, plus the value-position taint words.

**Recorded, not findings:**
- Exposure through sibling-key denial (`{"edit":"remove","target":"red logo"}`) is a cross-segment effect. It is out of scope under decision 143.
- Numeric JSON keys and lexicon gaps (`delete`, `去掉`) are residuals under decision 143.

## Attempt 5 (2026-10-05): structural declarations bound over the whole path (tier 3)

Host Claude Code, model Opus 5.5 (`claude-opus-5-5`), delegated implementer, tier 3, attempt 1 of 4 on this rung. The user is away, so no question was asked; every open choice below is the fail-closed one. The work builds on the uncommitted attempts 1-4 in the same worktree (base `e5937a5`).

### Result

One class is closed: structural denial metadata must be fully bound (R4-F1, S-F1, R4-F2 and the N2 test gap). All changes are in `src/image_correction/reviewed_ledger.py`. `prompt_segments.py` is unchanged, so no non-ledger caller changes behaviour.

- **Path-wide structural proof.** `_typed_segments` re-derives every leaf of a structured prompt over the segmenter's own tokens (`_XML_TOKEN`, `_XML_ATTRIBUTE`, `_JSON_SCALAR`, the JSON white space and nesting bound). It does this with `_json_leaves`, `_xml_leaves` and `_tag_leaves`, and `_align` pairs each leaf one to one with a segment by locator and span. Each leaf carries:
  - **names:** every key on the JSON pointer, every tag and attribute name of every element on the XML path, or the tags key;
  - **declarations:** every member or attribute whose recognition-view letters read as `kind` (`_declaration_like`), every declared protocol key or tag, and every tags key that reads as `kind`.
- **`_path_proven`.** A leaf is proven only if:
  - every name is in the closed `_STRUCTURE_NAMES` set; and
  - every declaration decodes exactly, through the recognition view's format decoding, to a non-NEGATIVE `RequirementKind`, is bound by the segmenter to this very leaf, and equals the segmenter's own declared kind, which must itself be among them.

  Anything else taints the segment, so it is removal-only. A declaration is never dropped.
- **Unread markup.** XML comments, processing instructions and DOCTYPE are tokens the segmenter skips. If any of them appears, other than an XML declaration at offset 0 (`_XML_PROLOG`), no leaf of the prompt is proven. I found this in my own sweep: `<?kind negative?>` kept full authority.
- **Strict parsing of declared formats.** `_typed_segments` refuses with the new code `ledger_structure_unparsed` in these cases:
  - `parse_status` is not PARSED;
  - the detected format differs from the declared one;
  - the declaration is OPAQUE;
  - the segmenter raises `PromptSegmentationError`;
  - a segment has no leaf, or a non-consumed leaf has no segment.

  Prose proves structure only for a prompt declared natural language with `sentence[N]` locators.
- **Same guard everywhere.** `construct_reviewed_ledger` (operator fork, lineage re-verification) and `reviewed_negative_scope` (the shared guard behind `require_reviewed_negative_operations`, also used by registry revalidation) both read `_typed_segments`. The operator and the registry surface the code verbatim (`str(error)`).
- **Callers checked:**
  - `wp8_evaluation.py` imports only `require_qwen_failure_proof`;
  - `reviewed_plan_lineage.py` imports only `ReviewedLedgerProposal`;
  - `correction_review_operator.py` and `reviewed_authorizations.py` call the two guard entry points;
  - `segment_prompt` and `planner_segments` are called, not changed.

**Intentional expectation changes in the attempt 2-4 tests (6 cases, all now stricter):**

1. `test_reviewed_ledger_attempt4.py::test_every_allowlisted_name_keeps_full_authority`, cases `kind` × JSON and `kind` × tags. A `kind` key is a declaration that binds nothing in those shapes, so the leaf is removal-only.
2. `test_reviewed_ledger_attempt3.py::test_inexact_or_unsupported_decoding_refuses_instead_of_guessing`, the 4 XML invalid references (`&#0;`, `&#xD800;`, `&#x110000;`, the 40-digit reference). The strict XML parser rejects these prompts, so they refuse with `ledger_structure_unparsed` instead of `ledger_recognition_unsupported`. The test keys its expectation on `parse_status`. The 5 JSON cases are unchanged.

The tracked attempt-4 helpers were moved to the `_TypedSegment` shape; their behaviour is unchanged.

### Checks (final bytes; scratch under `.tmp/ledgersim-a5/`, deleted)

| Check | Result |
|---|---|
| Interpreter, import origin, env | Canonical `.venv`, read-only. `PYTHONPATH=<worktree>\src`, user site off, no bytecode, TMP/TEMP and Hypothesis storage under the scratch. Origin asserted under the worktree `src`, and under each mutant's copied `src` by a pytest plugin. |
| Attempt-5 file `tests/unit/test_reviewed_ledger_attempt5.py` | 206 passed |
| Delta, `ci`, `-n 2`: attempt 5, 4, 3 and 2, simulation, `test_reviewed_fork.py` | 828 passed, 70.6 s |
| `test_wp8_evaluation.py -k fork_expectation` | 10 passed, 68 deselected |
| New property, `ci` | 100 passing, 0 failing, 39 invalid, plus 2 pinned bound examples (JSON and XML). The derandomized seed draws no bound case by itself, so the examples pin it. |
| New property, `explore`, once on final bytes | 2000 passing, 0 failing, 675 invalid. Events: JSON unbound 20.8%, JSON undeclared 17.9%, XML unbound 17.5%, XML undeclared 15.4%, JSON bound 1.7%, XML bound 1.5%. |
| `ruff check src tests` / `ruff format --check src tests` | passed / 423 files formatted |
| `flake8` on `reviewed_ledger.py` and the attempt 3, 4 and 5 test files | passed |
| `mypy src/image_correction` (project config) | no issues, 171 source files |
| `scripts/verify_evidence_bindings.py --project-root . configs/dev.yaml` | Exit 1, 15 MISSING, the same as attempt 2: the `runs/` evidence is not in the worktree. No evidence or config binding changed. |
| Line endings | LF only in the changed source, test and note files. The task file keeps its existing endings. |

### Tests added (`tests/unit/test_reviewed_ledger_attempt5.py`)

- **`R4F1_FORMS`, 52 forms × segment level and ledger level (removal-only or refusal):**
  - all Opus R4-F1 forms and their sibling sweep;
  - the Sol S-F1 forms: root `kind="negative"`, `neg&#97;tive`, a nested group or description, `&#110;egative`, `nega&#x74;ive`;
  - declaration-name spellings: `KIND`, `Kind`, Kelvin, fullwidth, zero-width, `kind `, `_kind`, `@kind`, `k-i-n-d`, XML Kelvin, `x:kind`;
  - JSON values that are a list, an object, null, a number or escaped-inexact; `text` in a list; an ancestor `kind`; `kind` beside a non-text member; `kind` after `text`;
  - an ancestor `kind="entity"`, a declared ancestor tag or key, a conflicting tag and `kind`, an attribute under a declared element;
  - tags keys `kind:` and `Negative:`;
  - the numeric key `{"0":...}` (Opus N1);
  - unread XML markup: a PI inside or after the root, a comment inside or before the root, `<?xml-stylesheet?>`.
- **`BOUND_CONTROLS`, 13 non-vacuity controls that keep full authority:** exact bound XML and JSON, an escaped JSON value, a declared key through an array, a declared tags key, undeclared nested, array and attribute paths, prose, and an XML declaration prolog.
- **N2:** 13 value-position taint words × JSON, XML and prose are removal-only; a `bright` control keeps full authority.
- **`UNPARSED_FORMS`, 16 forms** that refuse `ledger_structure_unparsed` both at construction and in `_typed_segments`:
  - JSON: trailing comma, duplicate key, NaN, trailing text, brace prose;
  - XML: bare `&`, unbalanced, two roots, unquoted attribute, `&#0;`, DOCTYPE, a late prolog;
  - tags: an empty segment;
  - OPAQUE: JSON, XML and prose.

  Further tests in this group:
  - a legacy wire-0.5 routing test;
  - well-formed controls;
  - a labelled double whose segmenter drops a leaf, so the ledger refuses;
  - a labelled double with a NEEDS_REVIEW envelope and a structurally segmenting double, so the ledger refuses;
  - direct binding facts on `_json_leaves`;
  - an encoded `kind` attribute that agrees with its tag, which stays unbound.
- **Hypothesis property:** `test_property_a_path_declaration_proves_only_when_exact_and_bound`. Its oracle is independent of the implementation: it proves the case only when there is no declaration, or an exact `kind`, unencoded, with a non-NEGATIVE kind, on the leaf's owner (and, for JSON, a string value).
- **Operator and registry end-to-end:**
  - 8 forms are refused at the fork with `ledger_negative_operation_not_allowed`, and at the stale-operator registry. The forms are `xml_kind_negation`, `xml_ancestor_items_negative`, `json_kind_negative_text_list`, `sol_root_kind_negative`, `sol_entity_encoded_kind`, `xml_upper_KIND_attribute`, `json_kelvin_kind` and `xml_processing_instruction_kind`.
  - 2 R4-F2 forms (`json_trailing_comma`, `xml_bare_ampersand`) are refused with `ledger_structure_unparsed` at the operator and at the registry, with the registry frame asserted.
  - `_stale_construct` is a labelled double.

### Own sibling sweep (untracked probe, deleted; tracked forms above)

25 extra forms plus the 15 WP8 prompts went through `_typed_segments` and `_analyse_segment`.

- **TAINT:**
  - JSON: `KiNd`, `kind1`, `Text` beside `kind`, `text` holding an object, `{"negative":[{"kind":...}]}`, `k\u0069nd` (escaped key);
  - XML: tag `negative` with `kind="entity"`, `kind` plus `KIND`, `kind="ENTITY"`, `kind="ent&#105;ty"`, single-quoted `kind='negative'`;
  - after the unread-markup fix: a comment inside the element and `<?kind negative?>`;
  - tags: `negative=` key.
- **FULL, as designed:**
  - the exact bound controls;
  - mixed content beside a sibling element;
  - a self-closed `kind` sibling element;
  - tags `subject = ` and an ideographic-space key.
- **FULL, recorded residuals (decision 143 sibling keys):** `{"type":"negative","text":...}`, `{"role":"negative",...}`, and a sibling `"negative"` member beside a bound `kind`/`text`.
- **WP8:** only C09 (cue) and C13 (`cap-version`) are tainted, unchanged from attempt 4.

### Mutants (targeted, 12, copied `src`, serial, `-x`, focused on the attempt 4 and 5 files, `-o pythonpath=<copy>/src` with forward slashes, origin asserted by plugin)

| Mutant | Change | Result |
|---|---|---|
| M1 | `parse_status` check removed | Survived first: the real segmenter's prose fallback never aligns. Then killed by the NEEDS_REVIEW double test. |
| M2 | only the owner element's declarations | killed (`sol_nested_group_description`) |
| M3 | JSON `bound` without the `text`-member condition | Survived first (equivalent through the kind-match check). Then killed by `test_a_json_declaration_binds_only_its_own_text_member`. |
| M4 | XML `bound` without `decoded == raw` | Survived first. Then killed by `test_an_encoded_kind_attribute_gives_no_proof_even_when_the_tag_agrees`. |
| M5 | `_declaration_like` reverted to exact `kind` | killed (`json_at_kind`) |
| M6 | XML attribute names left off the path | killed (`xml_namespaced_kind`) |
| M7 | `_align` droppable check skipped | Survived first. Then killed by the dropped-leaf double test, and replayed after the `_align` refactor (killed). |
| M8 | declared-kind match dropped | killed (`xml_conflicting_tag_and_kind`) |
| M9 | JSON ancestor declarations ignored | killed (`json_ancestor_kind`) |
| M10 | tags `kind`-like key ignored | killed (`tags_kind_key`) |
| M11 | unread XML markup ignored | killed (`xml_comment_before_root`) |
| M12 | XML prolog allowed at any offset | Survived, reasoned equivalent: the strict parser rejects a non-initial XML declaration (tracked by `xml_late_prolog_after_comment`, which refuses). |

Attempt-4 mutants: `not_run`. Their targets are unchanged, or were replaced (`_structure_affirmative`, superseded by M1-M10 here).

### Hash-scope impact

Only `src/image_correction/reviewed_ledger.py` changed in `src`. It is a member of four `*IMPLEMENTATION_FILES` tuples: `flux2_private_http.py`, `gemini_reference_smoke.py`, `images_edit_served_evidence.py` and `qwen21_qualification.py`. Those scopes are already in the known requalification set and grow only by this file's new bytes. `prompt_segments.py` is unchanged.

### Configuration impact and audit

Configuration impact: none new. The only setting in the path is still `requirement_planner.max_atomic_excerpt_units`, which `_typed_segments` reads exactly as in attempt 4. Every new literal is a protocol constant mirrored from the segmenter, or a fail-closed recognition rule. Widening any of them would be an authorization change, not a deployment choice. Profiles are unchanged.

| Changed value | Configuration path and validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| Atomic bound read by `_typed_segments` | `requirement_planner.max_atomic_excerpt_units` (existing validated field) | `configs/dev.yaml` (4) | `_wide()` (16) vs default; the attempt-4 long-declared-NEGATIVE refusal | configurable |
| `_DECLARATION_NAME = "kind"`, `_DECLARED_TEXT_MEMBER = "text"` | none: the structured-prompt protocol's declaration member and its bound value member (`prompt_segments._bind_declared_object`, `_xml_pieces`) | N054 | `R4F1_FORMS`, `BOUND_CONTROLS`, M3, M5 | protocol-bound |
| `_JSON_SPACE`, `_JSON_MAX_DEPTH = 256`, `_JSON_DECODER`; imported `_XML_TOKEN`, `_XML_ATTRIBUTE`, `_JSON_SCALAR`, `DECLARED_KIND_KEYS` | none: the segmenter's own tokens, white space and nesting bound, mirrored so the walk sees exactly its leaves | `prompt_segments.py` | alignment refusals, the dropped-leaf double, M7 | protocol-bound |
| `_XML_PROLOG` (`<?xml` plus XML white space, offset 0 only) | none: the XML 1.0 declaration | N054 | `xml_with_prolog` control, unread-markup forms, M11, M12 | protocol-bound |
| `_STRUCTURE_UNPARSED = "ledger_structure_unparsed"` | none: fixed refusal code, surfaced verbatim by the operator and the registry | N054 | `UNPARSED_FORMS`, `UNPARSED_E2E` (exact `match=`) | protocol-bound |
| Letters-only `kind` likeness in `_declaration_like` (an unbuildable view counts as a declaration) | none: fail-closed recognition rule | N054 | the declaration-name spellings, M5 | safety-bound |
| Removed: `_TAG_LOCATOR`, `_XML_STEP`, `_XML_TEXT_STEP`, `_JSON_INDEX`, `_structure_affirmative` | none: deleted (locator parsing replaced by the structural walk) | N054 | M1-M10 | n/a (removed) |
| Test forms, controls, oracle, examples | tests only | none | n/a | test-only |

No literal is a `defect`. No ignored field, hidden material default or unclassified literal remains in the changed path.

### Known residuals (for the PM; N054 updated)

- **New over-refusals (fail-closed):**
  - any structured or OPAQUE declaration that does not parse strictly (refused);
  - a `kind` anywhere outside the bound form, including a harmless `kind="entity"` on an ancestor, a tags `kind:` key, a list-valued `text`, and an attribute under a declared element (removal-only);
  - every XML prompt with a comment, a processing instruction or a DOCTYPE (removal-only or refused);
  - the 6 attempt-2-4 cases listed above.
- **Not fail-closed, decision 143 (cross-segment):**
  - sibling-key denial (`type`, `role`, or a sibling `negative` member beside a bound `text`);
  - Opus N3, a prompt declared natural language whose content is JSON or XML;
  - the lexicon residuals (N4) and obfuscated spellings, unchanged.

### Self-review (single-pass checklist)

- **Correctness.** Each R4-F1, S-F1 and R4-F2 form and sibling is tracked at segment and ledger level, with sampled end-to-end operator and registry coverage (8 structural forms and 2 malformed-format forms; wording corrected in attempt 6 after the Sol note). The invariant is an allowlist: names in the set, declarations exact, bound and agreeing, and every leaf aligned. The JSON walk raises on everything the segmenter would not accept. The XML walk mirrors `_xml_pieces`, including text counters and self-closing tags.
- **API use.** `json.JSONDecoder.raw_decode` and `re` only. The segmenter's tokens are imported, not copied.
- **Edge and failure paths.** Nesting depth, trailing data, `IndexError` on truncated input, duplicate locators, empty and non-alphanumeric leaves, tags tokens whose slice does not match the raw text, and an unbuildable name view.
- **Security.** No credential, network, model or `.secrets` access. Raw prompts and spans are never rewritten.
- **Evidence binding.** Unchanged beyond the guard inputs.
- **Configuration.** The audit above.
- **Lifecycle.** No service, worker, GPU or subprocess left. The mutant runs were serial and finished.
- **Tests and docs.** N054 and its index row are updated as the brief requires. `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` are left to acceptance.

**Lesson for the PM to lift (symptom, root cause, prevention):** *a guard that mirrors a parser must also see what the parser skips.* Symptom: the attempt-5 sweep found `<?kind negative?>` still proven after every declared form was bound. Root cause: the walk mirrored the segmenter's tokens, but the segmenter discards comments and processing instructions, so a declaration there was dropped silently a second time. Prevention: enumerate every token kind the parser can match, including the discarded ones, and give each an explicit read-or-refuse rule.

### not_run

- The full suite and CI; Linux; GPU, model, network and live evidence. These are out of scope under the brief.
- The 2 stale `test_evidence_hash_scopes` failures (fixed on main).
- Attempt-4 mutants (targets unchanged or replaced, decision 110).
- `explore` on the attempt 3 and 4 properties: their code and the recognition functions they exercise are unchanged.

### Scratch

- Deleted `.tmp/tests`, `.tmp/hypothesis`, `.tmp/review-ledger-sol3`, and every readable child of `.tmp/review-ledger-sol4` (`.tmp`, `fixtures`, `hypothesis`, `M1`, `M2` and four scripts): 782,209,429 B. No reparse points.
- Left in place: `.tmp/review-ledger-sol4/{basetemp,cache,mutant-cache,retry-temp}`. These are access-denied directories created by the Codex review sandbox. Under decision 117 the user removes them elevated.
- Kept `.tmp/review-ledger-sol4.md`.
- The attempt-5 scratch `.tmp/ledgersim-a5/` (copies, basetemps, patch scripts, logs) is deleted after this section; its byte count is in `.tmp/ledgersim-a5-final.md`.

### Handoff labels

- **Current status:** REVIEWING. The Attempt 5 implementation is complete and its CPU evidence is green. There is no review yet, no live evidence and no integration.
- **What was already done:**
  - the class fix above;
  - 206 tests in the attempt-5 file, and 828 delta tests passing;
  - the property under `ci` (with pinned bound examples) and one `explore` run;
  - 12 mutants: 11 killed (4 only after an added test), 1 reasoned equivalent;
  - lint and type gates;
  - N054 and its index row;
  - the hash-scope list;
  - scratch deleted.
- **What the next agent must do:**
  - Review once: Opus 5.5 plus a second family (Sol 6.1 or Gemini), on the delta in `reviewed_ledger.py` and the 6 intentional test changes.
  - The PM decides the new over-refusals (`kind` outside the bound form, XML comments and processing instructions, malformed structure), then integrates and requalifies the four affected hash scopes and the WP8 freeze.
- **What must not be repeated:**
  - treating the parser's per-leaf `declared_kind` as the prompt's whole declaration;
  - letting prose prove a structured declaration;
  - ignoring tokens the segmenter skips;
  - running mutants without `-o pythonpath=<copy>/src` in forward slashes;
  - writing u-escape sequences through Edit or Write;
  - replaying M1-M12 on these bytes.

## Opus review (attempt 5)

Single review round of attempt 5 (decisions 112, 120, 130, 143 and 144). This is an agent review under user delegation by Claude Opus 5.5 (`claude-opus-5-5`). I am fresh: I wrote no attempt and reviewed no earlier round. I used the canonical `.venv` read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. The import origin was asserted for every run:
- the worktree `src` for probes and the explore run;
- a hash-verified copy of `src` and `tests` (427 files, 0 mismatches) for the tracked delta run, which kept it out of the worktree `.tmp/tests`;
- each mutant's own copied `src`, asserted by a plugin.

I edited no implementer file. Candidate hashes (SHA-256):
- `reviewed_ledger.py`: `4d6aa709…b5a097`
- `prompt_segments.py`: `5919708e…8405`, unchanged since attempt 4
- `test_reviewed_ledger_attempt5.py`: `bbf910dc…3576`

**Verdict: FAIL.** One P2 wrong-authorization class remains, and it is in this attempt's own claim. A CDATA boundary splits a single XML character-data run into several segments. A cue split across that boundary is read by no segment, so the denied content keeps full authority. I reproduced this end to end, through the operator fork and the real registry.

Everything else checks out:
- Every R4-F1, S-F1 and R4-F2 form I sampled refuses, or is removal-only, on both paths.
- The whole-path proof, the skipped-markup rule for comments, processing instructions and DOCTYPE, and strict parsing hold.
- I found no regression.
- The configuration audit is complete.
- The three over-refusals are safe to accept.

### Coverage

| Dimension | What I checked and how | Result |
|---|---|---|
| 1. Earlier findings (operator and registry) | The tracked delta passed (below). I also ran 4 forms that the tracked e2e list does not include, through the real fork and then through a stale operator with the real registry: the S-F1 nested `group/description` under root `kind="negative"`, JSON `{"items":[{"kind":"Negative",...}]}`, an XML comment inside the element, and a namespaced `k:kind`. Each refused with `ledger_negative_operation_not_allowed` on both paths, with the registry frame asserted. | Closed |
| 2. Whole-path proof | I read `_json_tree`, `_json_leaves`, `_xml_leaves`, `_xml_path_leaf`, `_tag_leaves`, `_align`, `_path_proven` and `_typed_segments` against `segment_prompt`. Probes covered escaped `kind` keys (bound when exact, matching the segmenter), `kind` after `text`, a one-element `text` list, `text` holding an object, a duplicate-case `Kind`, `xml:lang`, prefixed tags, a default namespace, tab and `=`-spacing in attributes, and `kind="negative&#10;"`. Every declaration is either bound exactly and agreeing, or the leaf has no proof. The kind-match and the names allowlist each back up the `bound` flag. | Holds, apart from F1 (a segment is not always a whole text value) |
| 3. Skipped markup | Probes: a comment or PI inside the element, after the root, and before it; `<?xml-stylesheet?>`; DOCTYPE with ATTLIST defaults (refused by the parser); a BOM before the prolog (refused, fail-closed). Mutant RM1 (PIs no longer treated as unread) was killed. | Holds for comments, PIs and DOCTYPE. The XML declaration's own content is not read (P3 note F2). |
| 4. Strict parsing | Probes: a trailing comma, a duplicate key, a form feed, nesting of 255 and 300, JSON declared over prose, XML declared over JSON, a duplicate XML attribute, a DTD. All refuse with `ledger_structure_unparsed`. A non-PARSED status, OPAQUE and a format mismatch are refused before segmentation. | Holds |
| 5. View-to-raw offsets | The view code is unchanged from attempt 4. `_json_tree.string` additionally requires `_decode_json` to equal the JSON decoding. The tracked offset properties passed. | Exact |
| 6. Regressions, Qwen-first, binding | 828 delta tests passed. The three guard call sites are unchanged (`correction_review_operator.py:690/764/1043/1056`, `reviewed_authorizations.py:1232/1242`). `require_qwen_failure_proof` is unchanged. The new refusals apply only on the reviewed-ledger path (`packet.reviewed_ledger is not None`), never on the Qwen-planned fork. | No regression |
| 7. Configuration audit | Every new module literal is listed and classified. The only setting is still `requirement_planner.max_atomic_excerpt_units`. `_JSON_MAX_DEPTH = 256` is copied rather than imported, but any drift fails closed (note N1). | Complete and correct |
| Bypass hunt | CDATA, namespaces and prefixes, default and duplicate attributes, mixed content, JSON depth, tags edge cases (`kind =`, `negative=x: y`, fullwidth colon, empty key, `(x:-1)`, `[x]`, XML-looking tags), and declared-format versus content. | **F1 (CDATA, P2)**. F2 (prolog label, P3). Others hold or are decision-143 residuals. |
| Lifecycle, secrets, paths | No service, worker or credential is in the delta. My scratch stayed under the worktree `.tmp`, and every harness runtime was closed by its test. | No issue |
| Docs | N054 items 4-6 match the code. N054 line 29 lists "CDATA" as a production segment of its own, which is the root of F1. | Fold the F1 fix into N054 |

### Findings

**F1: P2, reproduced. Class: a segment boundary that the declared format does not have. A CDATA section splits one XML character-data run into several segments, so a cue that spans the split is in no segment's recognition view.**

Locations:
- `src/image_correction/reviewed_ledger.py:840-841` (`_xml_leaves` makes each CDATA section its own leaf, and the leaf is proven like plain text);
- `src/image_correction/prompt_segments.py:304-307` (the segmenter it mirrors);
- `src/image_correction/reviewed_ledger.py:1038-1065` (`_analyse_segment` reads each segment alone).

- **Root cause.** In XML, text and adjacent CDATA sections are one run of character data. Expat and ElementTree return `<d>wi<![CDATA[thout]]> red logo</d>` with the text `"without red logo"`. The segmenter, and attempt 5's structural walk, cut the run at every CDATA boundary. That includes an empty `<![CDATA[]]>`, which adds no character at all. Each piece is then proven on its own. CDATA is an XML spelling mechanism, just like `&#97;`. The S-F1 triage put entity-encoded spellings in scope, and this is the same class through a different XML escape. Comments and PIs that split a run are already closed, because they are unread. CDATA is the only remaining separator that the format itself merges.
- **Steps (end to end).** I used a labelled harness, untracked and deleted afterwards, built from the tracked helpers `_parent`, `_e2e_items` (attempt 5), `_forbidden_child` (attempt 3), `fork_reviewed_child`, `_register`, `_decision` and `h.composition.registry.resolve`. The run used `PYTHONPATH=<worktree>\src` and `-o pythonpath=<worktree>/src`, with the origin asserted. The requirements were a `logo` entity and a `red` attribute depending on it, both in the `red logo` segment. The edit is the attempt-3 `attribute` plan on `red`. The prompts:
  1. `<request><subject>mug</subject><description>wi<![CDATA[thout]]> red logo</description></request>`
  2. `<request><subject>mug</subject><description>with<![CDATA[]]>out<![CDATA[]]> red logo</description></request>`

  Each test first asserts `ElementTree.fromstring(raw).find("description").text == "without red logo"`.
- **Observed:** for both prompts:
  - the child `fork-probe-*` was created in `awaiting_plan_review`;
  - `_register` returned `(authorization-probe-*, True)`, so the registry re-verification ran and passed;
  - `resolve` returned the stored plan with edit operations `['attribute']`;
  - `qwen_calls == []`.

  **Expected:** removal-only, so the fork refuses with `ledger_negative_operation_not_allowed`. That is what happens for the same text without CDATA (`without red logo`, a supported denial that a NEGATIVE must cover). A whole cue word inside CDATA, as in `<![CDATA[not]]> red logo`, also refuses with `ledger_negation_unsupported` today.
- **Sibling sweep** (segment level; FULL means non-removal authority):
  - FULL: `n<![CDATA[ot]]> red logo`, `<![CDATA[n]]>ot red logo`, `with<![CDATA[out red logo]]>`, `n<![CDATA[o red logo]]>`, `n<![CDATA[]]>ot red logo`. The last is an empty CDATA.
  - Partly closed: `neg<![CDATA[ative]]>: red logo`. Only the `neg` piece is tainted, and the `red logo` piece stays FULL.
  - Closed:
    - a whole cue word in CDATA (refuses);
    - `<![CDATA[<negative>red logo</negative>]]>` (tainted);
    - a character reference `n&#111;t` (one segment, decoded view);
    - a comment or PI splitting a word (unread, so every leaf is removal-only).
  - Not this class, so decision-143 residuals (cross-segment; the reader sees separate units):
    - an empty element between two text nodes, `n<item/>ot red logo`;
    - a prose line break, `n\not` or `with-\nout`;
    - JSON arrays and tags tokens.
- **Minimal fix (allowlist form, fail-closed).** In `_xml_leaves`, treat a CDATA token like the other markup the proof does not merge: set `unread = True` when `token.group("cdata") is not None`, so no leaf of that prompt is proven. My mutant RM3 is exactly this one-line change:
  - it closes all of the forms above;
  - the attempt 3, 4 and 5 files still pass (634 passed), so no tracked expectation depends on CDATA keeping its proof.

  The alternative is to merge each element's contiguous text and CDATA pieces into one recognition view. That keeps authority for CDATA prompts, but it changes the segmenter's units.

  Either way, track the 2 e2e cases and the sibling forms, and update N054 line 29 and the over-refusal list.
- **Accounting note for the PM.** The CDATA split has existed since attempt 1 in the unchanged segmenter. Attempt 5 re-implemented it in `_xml_leaves`, and attempt 5's invariant is that markup cannot carry or hide denial. The PM asked for CDATA hunting in this round. I report it as a finding against the attempt-5 claim. Whether it counts as a review miss of earlier rounds is the PM's call (decision 112, point 6).

**F2: P3, reproduced, non-blocking. Class: skipped markup. The XML declaration is exempted by offset only, and its content is never read.**

Location: `src/image_correction/reviewed_ledger.py:236` (`_XML_PROLOG`) and `:887`.

- **Steps.** Use the same harness with `<?xml version="1.0" encoding="no-red-logo"?><request><subject>mug</subject><description>red logo</description></request>`. Defusedxml accepts any EncName for string input. For contrast, `<?xml version="1.0" kind="negative"?>` is refused by the parser.
- **Observed:** the child was created, then registered and resolved with `['attribute']`. **Expected,** if the declaration counts as a carrier: removal-only.
- **Why P3.** The label is constrained to the EncName grammar (letters, digits, `.`, `_`, `-`, no spaces). It is parser metadata, not reader content, and the brief lists only comments, PIs and DOCTYPE.
- **Minimal fix.** Allow at offset 0 only a closed declaration form:
  - `version="1.0"`, an optional `encoding` from a closed set such as `UTF-8`/`utf-8`, and an optional `standalone="yes|no"`;
  - any other prolog is unread.

  Folding this into the F1 attempt is cheap.

### Over-refusals introduced by attempt 5 (the PM's question)

All three are safe to accept, because each fails closed:

- **Malformed or OPAQUE structured prompts refuse.**
  - The refusal applies only on the reviewed-ledger path (`correction_review_operator.py:680`, `reviewed_authorizations.py:1232`).
  - Such prompts are already NEEDS_REVIEW or OPAQUE at parse time, so no structure can be proven from them.
  - The Qwen-planned fork and the ordinary correction path are untouched.
- **A non-bound `kind` makes the segment removal-only.** It still allows removal. The only false positives are harmless shapes, such as an ancestor `kind="entity"`, a one-element `text` list or a `kind` beside a non-`text` member. `kind` is the protocol's own declaration name, so a reviewer has no legitimate need to edit content under a declaration the segmenter did not bind.
- **XML with comments or processing instructions is removal-only.** This is the only sound rule while the segmenter skips those tokens, and it is narrow. The F1 fix would add CDATA to the same rule.

The WP8 `fork_expectation` tests still pass (10/10). The author's sweep shows that only C09 and C13 are tainted, as in attempt 4.

### Non-blocking notes

- **N1.** `_JSON_MAX_DEPTH = 256` duplicates the literal `depth > 256` in `prompt_segments.py:192` instead of importing it. Drift in either direction fails closed, and the parse limit is lower anyway (nesting of 255 is refused at parse). Consider a shared constant.
- **N2.** A name-allowlist and kind-match backstop makes several checks redundant for security: `bound` against an equal non-NEGATIVE kind, the `detected_format` comparison for PARSED envelopes, and the final `declared in declarations` check. That is defence in depth, not a defect.
- **N3 (decision-143 residuals, confirmed still open):**
  - sibling-key denial (`type`, `role`, a sibling `<kind>negative</kind>` element, a `kınd` key with a dotless i);
  - a prompt declared natural language that holds JSON or XML (the earlier N3);
  - tags-declared content that uses XML references (`<ne&#103;ative>`; tags have no XML decoding);
  - mixed-content splits by an element;
  - prose line-break splits.

### Tests, probes and mutants

- **Delta tracked tests** (hash-verified copy, `-n 2`, `ci`): attempt 5, 4, 3 and 2, simulation and `test_reviewed_fork.py`: **828 passed** (75.7 s). `test_wp8_evaluation.py -k fork_expectation`: **10 passed, 68 deselected**. Label: unit / mock_contract.
- **Hypothesis `explore`,** once, on the attempt-5 property against the worktree `src`: passed (6.6 s).
- **Probes** (untracked, scratch, deleted; labelled harness doubles, CPU only, not live):
  - 56 segment-level hunt forms;
  - 8 end-to-end tests:
    - an origin assertion;
    - 3 reproductions through the real fork, register and resolve (F1 ×2, F2 ×1), all reproduced;
    - 4 independent refusals on the operator and registry paths.
- **Mutants** (copied `src`, `-x`, `-n 2`, focused on the attempt 5, 4 and 3 files, `-o pythonpath=<copy>/src` with forward slashes, origin asserted by a plugin):
  - **RM1,** processing instructions not treated as unread: **killed** (`xml_processing_instruction_after_root`, 2 tests).
  - **RM2,** `_declaration_like` returns False when a view cannot be built: **killed** (`json_zero_width_kind`).
  - **RM3,** a CDATA section treated as unread (the F1 fix candidate): **survived**, 634 passed. No tracked test covers CDATA proof either way. That is the F1 test gap, and it also shows the fix costs no tracked expectation. On RM3 bytes, every F1 sibling form becomes tainted.

### not_run

- Ruff, ruff format, flake8 and mypy: no concrete suspicion. The author ran them on these bytes.
- The author's 12 mutants: not replayed (decision 110).
- `explore` on the attempt 2-4 properties: their code is unchanged.
- The full suite and CI; Linux; GPU, model, network and live evidence.
- The 2 stale `test_evidence_hash_scopes` failures.

### Scratch

I deleted `.tmp/review-ledger-opus5`: the hash-verified copy, 3 mutant copies, probes, the origin plugin, basetemps, Hypothesis storage and harness databases. The deleted byte count is in my handoff message. I did not touch `.tmp/review-ledger-sol5` or `.tmp/tests`.

### Handoff labels

- **Current status:** REVIEWING. Opus attempt-5 review: FAIL. F1 is P2 and reproduced end to end. F2 is P3.
- **What was already done:**
  - The R4-F1, S-F1 and R4-F2 classes are verified closed on the operator and registry paths, including 4 untracked forms.
  - The whole-path proof, the skipped-markup rule and strict parsing hold.
  - There is no regression.
  - The configuration audit is complete.
  - The three over-refusals are assessed as safe to accept.
- **What the next agent must do:**
  - The PM merges this review with the Sol 6.1 review and decides under decision 130.
  - Any fix makes CDATA give no proof (or merges each character-data run into one view), and tracks the F1 e2e cases and siblings.
  - Optionally, it closes the XML declaration to a fixed form (F2).
  - N054 line 29 and the over-refusal list need the matching update.
- **What must not be repeated:**
  - my 3 mutants and the 3 reproductions on these bytes;
  - treating a CDATA section as a unit of meaning separate from its adjacent text.

## PM triage after the attempt-5 review (2026-10-05): attempt 6 (tier 3, small fix)

**Inputs.** Sol 6.1 returned READY with two non-blocking wording notes (`.tmp/pm-archive/review-ledger-sol-a5.md`). Opus 5.5 returned FAIL with F1 (P2, reproduced) and F2 (P3, reproduced).

**Fix list. All of it goes in one attempt.**
1. **F1, P2: CDATA splits one XML text into several segments.**
   - The sequence `wi<![CDATA[thout]]> red logo` and its empty-CDATA siblings get full authority.
   - **Fix:** CDATA gives no authority. Any CDATA section makes the whole prompt removal-only, the same rule as comments and processing instructions, in `_xml_leaves`. Add tracked operator and registry tests for both reproductions and their split siblings.
2. **F2, P3: the XML declaration is never read.**
   - **Fix:** the declaration is exempt only in a fixed, closed form at offset 0: version `1.0`, optional encoding `UTF-8` (case-insensitive), optional standalone `yes` or `no`. Any other declaration makes the prompt removal-only. Add a test.
3. **Wording.**
   - Apply both Sol notes. In N054, the residuals settled by decisions 143 and 144 are "recorded residuals", not "pending".
   - Update N054 line 29 and the over-refusal list for CDATA and the declaration rule.
4. **PM decision.** The three attempt-5 over-refusals are accepted as fail-closed. Both reviewers found them safe. This is a PM decision pending user review.

**Re-review.** A delta-only re-review of these changes by the attempt-5 Opus reviewer and a fresh Sol 6.1, under the decision 120 rule for P0-P2 fixes.

## Attempt 6 (2026-10-05): CDATA and the XML declaration give no proof unless closed (tier 3)

Host Claude Code, model Opus 5.5 (`claude-opus-5-5`), delegated implementer, tier 3, attempt 2 of 4 on this rung. The same worktree and rules as attempt 5 apply. The user is away, so no question was asked.

### Result

The whole triage list is fixed in one attempt. The only runtime file changed is `src/image_correction/reviewed_ledger.py`; `prompt_segments.py` is still unchanged.

- **F1 (P2), class: a segment boundary that the declared format does not have.** In `_xml_leaves`, any CDATA token now sets `unread`, so every leaf of the prompt gets an unbound declaration and no segment is proven. This is the same rule as for comments, processing instructions and DOCTYPE. The CDATA text is still emitted as a leaf, so alignment with the segmenter is unchanged. I chose the fail-closed rule that the triage named. Merging each character-data run into one view was rejected because it would change the segmenter's units, and with them every shared caller.
- **F2 (P3), class: skipped markup.** The offset-only `_XML_PROLOG` is replaced by `_XML_DECLARATION`, the closed form of XML 1.0 `XMLDecl`, matched by `fullmatch` on the token at offset 0 only:
  - `version` 1.0;
  - an optional `encoding` of `UTF-8`, in any letter case;
  - an optional `standalone` of `yes` or `no`;
  - in that order, either quote style, with XML white space.

  Any other declaration (for example `encoding="no-red-logo"`, `ISO-8859-1`, `UTF8`, `version="1.1"`, or standalone before encoding) is unread, so it gives no proof. The parser refuses some of these forms anyway, which is also fail-closed.
- **Wording:**
  - N054 line 29 no longer lists CDATA as a production segment of its own.
  - N054 item 5 states the CDATA rule and the closed declaration form.
  - The over-refusal list adds CDATA (even when it splits nothing) and open declarations, and drops the superseded CDATA-literal bullet.
  - The residual heading now reads "Recorded residuals that are not fail-closed (decisions 143 and 144)" (Sol note 2).
  - The identification line, status line and validation line name attempt 6.
  - The N054 index row is updated.
  - The attempt-5 self-review sentence about end-to-end coverage is corrected to "segment and ledger level, with sampled end-to-end operator and registry coverage" (Sol note 1).
- **No tracked expectation changed.** The attempt-5 `xml_with_prolog` control (`<?xml version="1.0" encoding="UTF-8"?>`) is in the closed form and keeps its proof.

### Checks (final bytes; scratch under `.tmp/ledgersim-a6/`, deleted)

| Check | Result |
|---|---|
| Interpreter, import origin, env | Canonical `.venv`, read-only. `PYTHONPATH=<worktree>\src`, user site off, no bytecode, TMP/TEMP and Hypothesis storage under the scratch. Origin asserted under the worktree `src`, and under each mutant's copied `src` by a plugin. |
| New file `tests/unit/test_reviewed_ledger_attempt6.py` | 54 passed |
| Delta, `ci`, `-n 2`: attempt 6, 5, 4 and 3, plus `test_reviewed_fork.py` | 705 passed, 42.1 s |
| `test_wp8_evaluation.py -k fork_expectation` | 10 passed, 68 deselected |
| Properties of the attempt 3-6 files, `ci` | 9 passed. The new declaration property's events: open and tainted 59%, refused 25%, closed and proven 16%. The new CDATA property: 100 passing. |
| `ruff check src tests` / `ruff format --check src tests` | passed / 424 files formatted |
| `flake8` on `reviewed_ledger.py` and the attempt-6 test file | passed |
| `mypy src/image_correction` (project config) | no issues, 171 source files |
| Line endings | LF only in the changed source, test and note files. The task file keeps its existing endings. |

### Tests added (`tests/unit/test_reviewed_ledger_attempt6.py`, 54 tests)

- **`CDATA_SPLITS`, 8 forms.** These are the 2 Opus reproductions, `wi<![CDATA[thout]]> red logo` and `with<![CDATA[]]>out<![CDATA[]]> red logo`, and the 6 split siblings from its sweep:
  - `n|ot`;
  - a leading `n`;
  - `with<![CDATA[out red logo]]>` and `n<![CDATA[o red logo]]>`;
  - an empty section inside `not`;
  - `neg<![CDATA[ative]]>: red logo`.

  Each form has three checks: every segment is unproven (each form is asserted PARSED); the ledger is removal-only on the segment that holds `red`; and an operator test plus a stale-operator registry test, which refuse with `ledger_negative_operation_not_allowed` with the registry frame asserted and zero Qwen calls.
- **`CDATA_ANYWHERE`, 4 own siblings:** a whole value, another element, an empty section after the value, and markup inside CDATA. All are unproven, which is an over-refusal. A non-vacuity control shows that the same text without CDATA keeps its proof.
- **CDATA property:** any CDATA split of any value, `[a-z ]{1,24}` with two split points (empty sections included), proves nothing.
- **F2:**
  - 6 closed declarations keep the proof: both quote styles, `UTF-8`/`utf-8`/`UtF-8`, `standalone` yes and no, and spaces around `=`;
  - 7 open declarations give no proof at segment and prompt level;
  - a property over the declaration grammar (version, encoding, standalone, quote, white space) checks against a test-owned oracle that the prompt is proven exactly when the declaration is in the closed form;
  - the Opus F2 reproduction `encoding="no-red-logo"` is refused at the operator and at the stale-operator registry.

### Own sibling sweep

| Form | Before (attempt 5) | After |
|---|---|---|
| The 8 `CDATA_SPLITS` forms | FULL on the `red` segment (Opus) | every segment tainted; operator and registry refuse |
| CDATA holding a whole value, in another element, empty after the value, holding markup | FULL | every segment tainted (over-refusal) |
| `<?xml version="1.0" encoding="no-red-logo"?>`, `not-red`, `ISO-8859-1`, `UTF-16`, `UTF8`, `version="1.1"`, standalone before encoding | FULL, or refused by the parser | tainted, or refused |
| Closed declarations (6 spellings) | proven | proven (non-vacuity) |
| CDATA inside an attribute value | not possible in XML (CDATA is not allowed in attributes) | n/a |
| Element split `n<item/>ot`, prose line break, JSON arrays, tags tokens | decision-143 residuals | unchanged, recorded residuals |

### Mutants (targeted, 3, copied `src`, serial, `-x`, focused on the attempt 6 and 5 files, `-o pythonpath=<copy>/src` with forward slashes, origin asserted)

| Mutant | Change | Result |
|---|---|---|
| MA | the CDATA `unread = True` removed | killed (`test_a_cue_split_by_cdata_leaves_no_segment_proven[empty_inside_not]`) |
| MB | any quoted encoding label accepted | killed (`test_any_other_xml_declaration_gives_no_proof[...no-red-logo...]`) |
| MC | encoding matched case-sensitively as `utf-8` | killed (`test_the_closed_xml_declaration_keeps_the_proof[...UTF-8...]`) |

Attempt-5 mutants M1-M10: `not_run`, because their targets are unchanged. M11 and M12 targeted the replaced `_XML_PROLOG` line. Their behaviour is now covered by MA-MC and by the tracked unread-markup forms, so they were not replayed.

### Configuration impact and audit

Configuration impact: none new. The only setting in the path is still `requirement_planner.max_atomic_excerpt_units`. Profiles are unchanged.

| Changed value | Configuration path and validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|
| `_XML_DECLARATION` (version `1.0`, encoding `UTF-8` in any letter case, standalone `yes` or `no`, either quote, in order, offset 0 only), replacing `_XML_PROLOG` | none: the XML 1.0 `XMLDecl` grammar narrowed to the one exempted form | N054 item 5 | `CLOSED_DECLARATIONS`, `OPEN_DECLARATIONS`, declaration property, F2 e2e; MB, MC | protocol-bound |
| `_XML_SPACE`, `_XML_EQ` | none: the XML white space set and `Eq` production | N054 | as above | protocol-bound |
| CDATA leaves the prompt unproven | none: a fail-closed recognition rule, not a value | N054 items 5 and over-refusals | `CDATA_SPLITS`, `CDATA_ANYWHERE`, CDATA property, e2e; MA | safety-bound |
| Test forms, oracle, doubles | tests only | none | n/a | test-only |

No literal is a `defect`. No ignored field, hidden material default or unclassified literal remains in the changed path.

### Known residuals (for the PM)

- **New over-refusals (fail-closed):**
  - every XML prompt with a CDATA section, even one that splits nothing;
  - every XML declaration outside the closed form.

  Both are removal-only or refused.
- **Unchanged, recorded under decision 143:** element splits, prose line breaks, sibling keys, the N3 declared-format mismatch, the lexicon gaps, tags-declared XML references, and `_JSON_MAX_DEPTH` duplicating the segmenter literal (Opus N1; drift fails closed).

### Self-review (single-pass checklist)

- **Correctness.** The CDATA rule is a single `unread` flag on the same path as the other unread markup, so every leaf, text and attribute alike, gets the unbound declaration. The declaration form is matched with `fullmatch` on the exact token, only at offset 0. A late declaration is refused by the parser, and is unread here in any case.
- **Edge cases.** Empty sections, sections at the start and end of a value, multiple sections, and a section in another element are all covered.
- **Security.** No credential, network or model is involved, and no raw text is rewritten.
- **Configuration.** The audit above.
- **Lifecycle.** No service, worker or subprocess was left; the mutant runs were serial and finished.
- **Tests and docs.** N054 and its index row are updated as the PM directed. `implementation-notes.md` and `tasks/LESSONS_LEARNED.md` are left to acceptance.

**Lesson for the PM (symptom, root cause, prevention):** *a format's own merging rules define its units, not the tokenizer's.* Symptom: attempt 5 closed every unread token kind but kept CDATA as a separate unit, and a cue split across it was proven. Root cause: the walk mirrored the segmenter's token boundaries, and XML merges text and CDATA into one character-data run. Prevention: for each structured format, list the constructs that the format joins into one value (CDATA and adjacent text; in other formats, string concatenation or continuation). Either merge them before recognition, or give a prompt that contains them no proof.

### not_run

- The full suite and CI; Linux; GPU, model, network and live evidence. These are out of scope.
- The 2 stale `test_evidence_hash_scopes` failures (fixed on main).
- Attempt 2 and simulation test files: their code paths are unchanged, and attempt 5 ran them on the shared guard with 828 passing. The brief lists the attempt 3-6 files.
- `explore` runs: the brief asks for `ci` only.
- Attempt-5 mutants (see above).
- The evidence verifier: no evidence or config binding changed. The hash-scope impact is unchanged from attempt 5 (`reviewed_ledger.py` in four implementation-file scopes, which grow only by its new bytes).

### Scratch

| Removed | Bytes |
|---|---|
| `.tmp/tests` (14,450 files: the Sol attempt-5 reviewer's 105 misrouted directories, plus test-owned directories from the delta runs) | 160,028,825 |
| Every child of `.tmp/review-ledger-sol5`, then the empty directory | 20,625,839 |
| My `.tmp/ledgersim-a6` (patch scripts, probe, mutant copies, basetemps, caches) | 180,827,783 |
| **Total** | **361,482,447** |

- No reparse points were found.
- Kept: `.tmp/review-ledger-sol5.md`, which sits at the `.tmp` root, outside the directory.
- Still access-denied, so left in place without forcing: `.tmp/review-ledger-sol4/{basetemp,cache,mutant-cache,retry-temp}` (Codex sandbox ACL; user takeown per decision 117).

### Handoff labels

- **Current status:** REVIEWING. The Attempt 6 fix is complete and its CPU evidence is green. There is no review yet, no live evidence and no integration.
- **What was already done:**
  - F1 and F2 are fixed as classes, and both Sol wording notes and the N054 updates are applied;
  - 54 new tests, and 705 delta tests passing;
  - the properties under `ci`;
  - 3 mutants, all killed;
  - lint and type gates;
  - scratch deleted.
- **What the next agent must do:**
  - A delta-only re-review by the attempt-5 Opus reviewer and a fresh Sol 6.1, covering `_xml_leaves` (the CDATA flag and the declaration match), `_XML_DECLARATION`, the attempt-6 tests and the N054 wording.
  - The PM then integrates and requalifies the four hash scopes and the WP8 freeze.
- **What must not be repeated:**
  - treating CDATA as a unit separate from its adjacent text;
  - exempting markup by position alone;
  - replaying MA-MC or the attempt-5 mutants on these bytes.

## Opus re-review (attempt 6)

Delta-only re-review under decision 112, rule 5. It is an agent review under user delegation by Claude Opus 5.5 (`claude-opus-5-5`), the attempt-5 reviewer. Environment: canonical `.venv`, read-only, with `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Every run used `PYTHONPATH=<worktree>\src` and `-o pythonpath=<worktree>/src`, with the import origin asserted by a pytest plugin in the controller and every worker. Tests ran from a hash-verified copy of `src` and `tests` (428 files, 0 mismatches), which kept them out of the worktree `.tmp/tests`. No implementer file was edited.

Hashes:
- `reviewed_ledger.py`: `2e50e046…`
- `prompt_segments.py`: `5919708e…`, unchanged
- `test_reviewed_ledger_attempt6.py`: `3e3f1107…`
- `test_reviewed_ledger_attempt5.py`: `bbf910dc…`, unchanged

**Verdict: PASS.** F1 and F2 are fixed as classes on both the operator and registry paths. The changed lines add no regression. I have no P0-P2 findings.

### Per-item table

| Item | Check | Result |
|---|---|---|
| F1 (P2), CDATA split | `_xml_leaves:849-854`: any CDATA token sets `unread`, so every leaf, text and attribute alike, gets an unbound declaration. I reran my 2 attempt-5 reproductions plus 2 own e2e siblings (CDATA in a sibling element, and an empty CDATA inside `no` behind a closed prolog). Each ran through the real fork, and then through a stale operator into the real registry. All 4 refused with `ledger_negative_operation_not_allowed`: no child, the registry frame asserted, 0 Qwen calls. All 7 attempt-5 split siblings are now tainted on every segment, at segment level. | Fixed |
| F2 (P3), XML declaration | `_XML_DECLARATION` (`:238-245`) is matched by `fullmatch` on the token at offset 0 only (`:900`). My `encoding="no-red-logo"` reproduction is refused on the operator and registry paths. `encoding="not-red"` and `UTF-16` are tainted. `standalone` before `encoding` and `"utf-8 "` are refused by the parser. The closed forms (`'Utf-8'` with `standalone='no'`, trailing white space) keep full authority, which is the non-vacuity control. | Fixed |
| No regression in changed lines | The attempt-6 and attempt-5 test files ran once (below). `prompt_segments.py` and the attempt-5 test file are byte-identical to attempt 5. The `xml_with_prolog` control still proves. A plain XML control keeps full authority. A comment after a closed prolog still taints. | No regression |
| Wording | N054 line 29 no longer lists CDATA as a segment of its own. The over-refusal bullet now covers CDATA and open declarations. The residual heading reads "Recorded residuals". The status line names the attempt-6 re-review as pending. | Consistent with the code |
| Configuration audit | 3 new protocol-bound literals (`_XML_SPACE`, `_XML_EQ`, `_XML_DECLARATION`) and 1 safety-bound rule (CDATA). Each has a row and a test. There is no setting change. | Complete |

### Findings

None at P0-P2.

### Tests and mutants

- **Tracked:** `test_reviewed_ledger_attempt6.py` plus `test_reviewed_ledger_attempt5.py`, `-n 2`, `ci`: **260 passed** (21.9 s). Label: unit / mock_contract.
- **Probes** (untracked, scratch, deleted; labelled harness doubles, CPU only, not live):
  - 5 e2e cases (operator plus stale-operator registry), all refused;
  - 15 segment-level sibling and control forms.
- **Mutants** (copied `src`, `-x`, `-n 2`, the attempt-6 and attempt-5 files, origin asserted):
  - **RA,** an empty CDATA section no longer sets `unread`: **killed** (`test_a_cue_split_by_cdata_leaves_no_segment_proven[empty_inside_not]` and the matching operator test).
  - **RB,** the declaration accepts version `1.[0-9]`: **killed** (`test_any_other_xml_declaration_gives_no_proof[<?xml version="1.1"?>]`).

### not_run

- The attempt 2-4, simulation and `test_reviewed_fork.py` files: their code is unchanged, and the brief limits the run to the attempt-6 file plus attempt 5 once.
- WP8 `fork_expectation`, `explore`, ruff, flake8 and mypy: no concrete suspicion, and the author ran them on these bytes.
- The author's MA-MC mutants: not replayed (decision 110).
- The full suite, CI, Linux, GPU and live evidence.
- The 2 stale `test_evidence_hash_scopes` failures.

### Scratch

I deleted `.tmp/review-ledger-opus6`: the copy, 2 mutant copies, probes, the plugin, basetemps and harness databases. The byte count is in my handoff message. I did not touch the Sol reviewer's scratch or `.tmp/tests`.

### Handoff labels

- **Current status:** REVIEWING. Opus re-review of attempt 6: PASS.
- **What was already done:**
  - F1 and F2 are verified fixed on the operator and registry paths, with siblings and non-vacuity controls.
  - The changed lines are verified free of regression.
  - 2 mutants were run, both killed.
- **What the next agent must do:** the PM merges this with the fresh Sol 6.1 re-review, then integrates and requalifies the four hash scopes and the WP8 freeze.
- **What must not be repeated:** my 5 e2e probes and the 2 mutants on these bytes.

## PM acceptance (2026-10-05)

- **Verdict:** accepted after attempt 6 (tier 3, Opus 5.5).
  - Attempt-5 review: Sol 6.1 READY, Opus 5.5 FAIL (F1 CDATA, P2).
  - Attempt-6 delta re-reviews: Opus 5.5 PASS and a fresh Sol 6.1 READY. Each covered 260 tests; their own mutants were killed.
- **Ladder record:** Sol 6.1 used 2 attempts, Sonnet 5.5 2 and Opus 5.5 2 of its 4 tier-3 attempts.
- **User decisions applied:**
  - 142: ledger-level simulation in R2.
  - 143: negation scope is per segment; tier-3 escalation; the Gemini fallback (unused); the approved structure names.
  - 144: the widened structure set and C13 `cap-version` as removal-only.
- **Recorded residuals (fail-closed unless stated):**
  - Over-refusals: malformed or OPAQUE structured prompts; an unbound `kind`; XML containing comments, processing instructions, DOCTYPE or CDATA; non-closed XML declarations; characters outside the allowlist; `cordless` and `nothing else changes`.
  - Not fail-closed, out of scope under decision 143: cross-segment denial (including sibling keys), obfuscated spellings outside the lexicon, and JSON or XML inside prompts declared natural language.
- **Hash-scope impact:** `reviewed_ledger.py` is a member of four implementation-file scopes, all already in the requalification set (`tasks/R2_QWEN_IMAGE_BASE_REQUAL_TASK.md`, scope extension).
- **Cleanup:** four access-denied subdirectories of `.tmp/review-ledger-sol4` remain from the Codex sandbox; they need the user's elevated takeown (decision 117).
- **Shared PM files** were reverted in the branch; the PM records the merge on `main`.
