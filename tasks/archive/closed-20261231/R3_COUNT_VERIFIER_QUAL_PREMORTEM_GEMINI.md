> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem Analysis: Count-Verifier Qualification Gate (R-073)

**Author:** Independent Pre-Mortem Analyst (Other-Family Reviewer, Decision 130)  
**Date:** 2026-10-13  
**Target:** Count-Verifier Qualification Gate (`R-073`, `candidate_coordinator._count_attested`, `correction.review.automatic_count_pass: count_verified`)  
**Status:** Complete  

---

## 1. Executive Summary & Context

Under `R-073` and `R-050` (Decision 295, Decision 302c), an automatic image-correction pipeline may automatically pass a candidate image based on an object count reading (e.g., "exactly three mugs" after an ADD edit, or "add two more mugs" under Method B). This automatic pass is guarded by:
1. An explicit profile configuration: `correction.review.automatic_count_pass: count_verified`.
2. A typed count reading from the Vision-Language Model (VLM) verifier attesting the requested total (`candidate_coordinator._count_attested`).

The QUALIFICATION gate (`R-073`) is designed to prevent false automatic passes. Under Decision 130 and Rule 10 ("leading-product quality; unverifiable results never pass"), a verifier cannot be trusted to lift manual review (`G17`) unless it has been empirically qualified against a registered, user-confirmed labelled set under strict statistical power and cryptographic route binding.

### Workspace Context & Missing References Note
In accordance with workspace instructions, missing referenced files (`note/R3-semantic-default.md`, `configs/README.md`, `tasks/R3_COUNT_FIX_TASK.md`, `implementation-notes.md`) were noted as absent from this isolated work directory. All analyses herein derive directly from `notes/brief.md`, `notes/verification.md`, and binding project architectural rules (`AGENTS.md`).

---

## 2. Proposed Fail-Closed Allowlist Invariant

To guarantee that no unverified, mismatched, tampered, or statistically invalid qualification report can ever activate automatic pass, the qualification gate and runtime coordinator MUST adhere to the following two-part fail-closed invariant:

### 2.1. Qualification Gate Invariant ($\mathcal{I}_{\text{qual}}$)

A qualification report $\mathcal{Q}$ is valid if and only if all of the following hold:

$$\mathcal{I}_{\text{qual}}(\mathcal{Q}) \iff \left( \begin{aligned}
&\mathcal{Q}.\text{dataset\_id} \in \text{ApprovedRegistries} \\
&\land \text{SHA256}(\mathcal{Q}.\text{dataset\_manifest}) == \mathcal{Q}.\text{dataset\_hash} \\
&\land N_{\text{total}} \ge N_{\min} \quad (\text{where } N_{\min} \ge 60 \text{ for } \le 5\% \text{ upper bound, default } N_{\min} = 30) \\
&\land N_{\text{evaluated}} == N_{\text{total}} \quad (\text{zero excluded, skipped, or unhandled cases}) \\
&\land N_{\text{false\_attestations}} == 0 \quad (\text{strictly zero false attestations allowed}) \\
&\land \mathcal{CP}_{95\%}(N_{\text{false\_attestations}}, N_{\text{total}}) \le \theta_{\text{max}} \\
&\land \mathcal{Q}.\text{route\_identity} == \text{CanonicalRouteTuple} \\
&\land \text{HMAC\_SHA256}(\mathcal{Q}.\text{body}, K_{\text{local}}) == \mathcal{Q}.\text{signature}
\end{aligned} \right)$$

Where:
- $\text{CanonicalRouteTuple} = \langle \text{provider\_id}, \text{model\_id}, \text{model\_revision\_sha}, \text{quantization}, \text{context\_window}, \text{prompt\_revision}, \text{prompt\_template\_sha}, \text{temperature}, \text{seed}, \text{top\_p} \rangle$.
- $\mathcal{CP}_{95\%}(k, N)$ is the exact one-sided 95% Clopper-Pearson binomial confidence interval upper bound.
- $N_{\text{false\_attestations}}$ includes any case where the verifier emitted a typed attestation for an incorrect ground-truth count, OR claimed a match on an off-by-one/adversarial negative probe.

### 2.2. Runtime Activation Invariant ($\mathcal{I}_{\text{runtime}}$)

At runtime, `candidate_coordinator._count_attested` may return `True` and lift `G17` if and only if:

$$\mathcal{I}_{\text{runtime}} \iff \left( \begin{aligned}
&\text{config}.\text{correction}.\text{review}.\text{automatic\_count\_pass} == \text{"count\_verified"} \\
&\land \exists \mathcal{Q} : \mathcal{I}_{\text{qual}}(\mathcal{Q}) == \text{True} \\
&\land \mathcal{Q}.\text{route\_identity} \equiv \text{ActiveRuntimeRouteTuple} \\
&\land \mathcal{Q}.\text{created\_at} + \text{TTL} \ge \text{SystemTime.now}() \\
&\land \text{ActiveJob}.\text{is\_multipass} == \text{False} \\
&\land \text{ActiveJob}.\text{editor\_placed\_double\_count} == \text{False} \\
&\land \text{VerifierReadings}.\text{form} == \text{"exactly"} \land \text{VerifierReadings}.\text{direction} == \text{"match"} \\
&\land \text{VerifierReadings}.\text{observed\_count} == \text{ActiveJob}.\text{requested\_count} \\
&\land \forall n \in \text{ReadableNumerals}(\text{RequirementText}), n == \text{ActiveJob}.\text{requested\_count} \\
&\land \text{CountedNounPhrase} \equiv \text{LedgerEntity}(\text{Item}.\text{depends\_on})
\end{aligned} \right)$$

If **ANY** term in $\mathcal{I}_{\text{runtime}}$ evaluates to `False`, the system MUST fail closed:
- Immediate fallback to `needs_review` (`G17` retained).
- Final status demoted to `completed_unverified` or `needs_review`.
- Structured audit event logged with failure reason code: `ERR_QUAL_MISSING`, `ERR_ROUTE_MISMATCH`, `ERR_STALE_REPORT`, `ERR_UNTYPED_READING`, or `ERR_STATISTICAL_POWER`.

---

## 3. Catalogue of Attack and Failure Classes

### Class 1: Set Design Leakage & Benchmark Triviality

#### 1.1 Vulnerability Mechanism
If the qualification dataset consists solely of isolated, high-contrast, centered objects (e.g., 3 vibrant apples on a plain white backdrop), the VLM can succeed via basic saliency detection. In production, image correction involves subtle occlusions, reflections, shadows, background clutter, patterned surfaces, partial crops, and diverse scales. A verifier qualifying on a simplistic dataset will pass benchmarks easily while failing catastrophic edge cases in production. Furthermore, small sample sizes ($N=30$) have wide confidence intervals that leak false confidence.

#### 1.2 Concrete Input
- **Dataset Manifest:** 30 synthetic images containing 1–3 large red apples centered against clean studio backgrounds.
- **Probe Input:** A candidate image with 3 white ceramic mugs on a marble countertop, where one mug is partially occluded behind a coffee maker and another has a printed photo of a mug on its surface.
- **Off-by-One Case:** Ground truth is 2 physical mugs + 1 printed mug decal. Verifier asks if there are "exactly 3 mugs".

#### 1.3 Expected Fail-Closed Outcome
- The qualification gate must reject the dataset manifest if dataset diversity criteria are unmet (`ERR_DATASET_DIVERSITY_INSUFFICIENT`).
- On the probe input, the verifier must recognize the occlusion/decal ambiguity and emit `unverifiable` rather than a typed `3`. At qualification, testing this probe must count as an error if the model attests `3`.
- If the dataset has only $N=30$, the gate must report the true one-sided 95% Clopper-Pearson upper bound ($\approx 9.50\%$) and fail qualification if the profile demands an error rate $\le 5\%$.

#### 1.4 Invariant Tested
- $\mathcal{I}_{\text{set\_diversity}}$: Dataset must contain verified stratified distributions across occlusion levels ($>20\%$ occluded), distractor decals/reflections, scale variance, and count ranges ($0 \dots 15$).
- $\mathcal{I}_{\text{statistical\_power}}$: Sample size $N$ must satisfy $\mathcal{CP}_{95\%}(0, N) \le \theta_{\text{max}}$.

---

### Class 2: Identity Binding Drift & Configuration De-coupling

#### 2.1 Vulnerability Mechanism
A qualification report is generated against one specific execution configuration, but runtime inference occurs under a slightly altered setup. For example:
- Qualifying on full-precision float16/bfloat16 weights, but serving via quantized 4-bit GGUF (`Q4_K_M`).
- Qualifying with greedy deterministic decoding (`temperature=0.0`, `seed=42`), but running production inference with `temperature=0.7` or unseeded sampling.
- Qualifying on `OBSERVATION_VERIFY_V04`, but running `OBSERVATION_VERIFY_V05` or altering the system prompt.
- Updating the model checkpoint from a rolling branch (`main`) without pinning the commit SHA.

#### 2.2 Concrete Input
- **Report Identity:** 
  ```json
  {
    "provider_id": "qwen",
    "model_id": "Qwen/Qwen2.5-VL-7B-Instruct",
    "model_revision_sha": "a1b2c3d4e5f6...",
    "quantization": "none",
    "prompt_revision": "OBSERVATION_VERIFY_V04",
    "prompt_template_sha": "e3b0c44298fc...",
    "temperature": 0.0,
    "seed": 42
  }
  ```
- **Runtime Active Context:**
  ```yaml
  model_id: "Qwen/Qwen2.5-VL-7B-Instruct"
  quantization: "Q4_K_M"
  temperature: 0.2
  prompt_revision: "OBSERVATION_VERIFY_V04"
  ```

#### 2.3 Expected Fail-Closed Outcome
- Runtime comparison `ActiveRuntimeRouteTuple == Q.route_identity` fails.
- Runtime emits `ERR_ROUTE_MISMATCH: field quantization mismatch ('none' != 'Q4_K_M') and temperature mismatch (0.0 != 0.2)`.
- `candidate_coordinator._count_attested` returns `False`; `count_verified` refuses auto-pass; job status set to `needs_review` (`G17` retained).

#### 2.4 Invariant Tested
- $\mathcal{I}_{\text{exact\_identity}}$: Bit-for-bit equivalence of all 10 identity fields between the qualification report and the live runtime engine. Any delta invalidates qualification immediately.

---

### Class 3: Stale, Replayed, and Cross-Environment Reports

#### 3.1 Vulnerability Mechanism
An attacker or misconfigured deployment copies an old `qualification_report.json` from a previous sprint, an evaluation branch (e.g. Luna artifact replay), or a different staging server into production. Without expiration timestamps (TTL), cryptographically bound repository commit SHAs, and environment nonces, stale reports can grant persistent auto-pass authority across major pipeline overhauls.

#### 3.2 Concrete Input
- **File System:** Stale report `out/qualification_report.json` with timestamp `2026-08-01T00:00:00Z` and `git_commit: "deadbeef"`.
- **Runtime Environment:** Date is `2026-10-13`, current HEAD commit is `94faf79e`, and verification logic in `candidate_coordinator.py` has been updated to prompt version `V06`.

#### 3.3 Expected Fail-Closed Outcome
- `TTL` check ($7 \text{ days}$) fails: `ERR_REPORT_EXPIRED (age = 73 days > max 7 days)`.
- Commit binding check fails: `ERR_COMMIT_MISMATCH ("deadbeef" != "94faf79e")`.
- Qualification file rejected; auto-pass refuses; system logs security audit event and demotes candidate to `needs_review`.

#### 3.4 Invariant Tested
- $\mathcal{I}_{\text{freshness}}$: $\mathcal{Q}.\text{created\_at} + \text{TTL} \ge \text{now}() \land \mathcal{Q}.\text{git\_sha} == \text{CurrentRepo}.\text{HEAD}$.
- $\mathcal{I}_{\text{non\_replay}}$: Report signature includes a machine/workspace unique nonce and active environment hash.

---

### Class 4: Dataset Tampering & Integrity Violations

#### 4.1 Vulnerability Mechanism
If the qualification dataset is referenced by unhashed file paths, an adversary or faulty script can:
- Overwrite ground-truth count labels in `dataset.json` after seeing VLM errors (altering ground truth $4 \to 3$ to make the model pass).
- Replace difficult image files in `images/` with easier ones under the same file names.
- Insert symlinks pointing to external or dummy image files.
- Manipulate metadata bounding boxes or target labels.

#### 4.2 Concrete Input
- **Original Dataset Manifest:** `dataset_manifest.json` recording `sha256(image_017.png) = "8f4a..."`, ground truth `count = 4`.
- **Tampered Attack Input:** `image_017.png` replaced with an image containing 3 mugs, but `dataset_manifest.json` unmodified; OR `dataset_manifest.json` edited locally to set ground truth `count = 3` with hash field updated, but root dataset signature not re-signed by authorized key.

#### 4.3 Expected Fail-Closed Outcome
- The qualification runner re-hashes every individual image byte stream and canonicalizes JSON metadata before execution.
- Hash check on `image_017.png` fails: `ERR_DATASET_CORRUPTION: sha256 mismatch for image_017.png`.
- Manifest signature verification against trusted project key fails: `ERR_DATASET_SIGNATURE_INVALID`.
- Qualification execution halts immediately; no report is generated; existing reports referencing this dataset ID are revoked.

#### 4.4 Invariant Tested
- $\mathcal{I}_{\text{dataset\_immutability}}$: Every asset in the qualification suite is bound to a Merkle tree root hash signed by a trusted offline maintainer key.

---

### Class 5: Off-by-One, Zero/Absent Objects, and Large Counts

#### 5.1 Vulnerability Mechanism
VLMs exhibit pronounced confirmation bias: when asked "Are there 3 mugs?", they tend to answer affirmatively even when shown 2 or 4 mugs. Furthermore:
- **Zero/Absent objects:** When an object is completely removed or absent, models struggle to assert a typed `0`, confusing "0 items" with "not found / cannot see / unverifiable". Conversely, they may hallucinate 1 item when 0 exist.
- **Large counts ($N > 10$):** VLMs lack subitizing ability; counting degrades into rough estimation.
- **Off-by-one directional asymmetry:** Qualification datasets that test only matching cases ($k=3$ asked, $3$ present) reward indiscriminate "yes" models.

#### 5.2 Concrete Input
- **Probe 5A (Off-by-One Positive Bias):** Ground truth is 2 mugs. Verifier is evaluated with requirement: "exactly three mugs". VLM outputs: `"I observe 3 mugs. The count is 3."`
- **Probe 5B (Zero Count / Removal):** Candidate image has zero mugs remaining (clean removal). Requirement: "remove all mugs, exactly 0 remaining". VLM outputs: `"The mug is removed, count is unknown."` or hallucinates a phantom reflection as `"count is 1"`.
- **Probe 5C (Large Count):** Candidate image contains 14 pencils in a cup. Requirement: "exactly 14 pencils". VLM outputs: `"There are 12 pencils."` (or guesses 14 due to prompt guidance).

#### 5.3 Expected Fail-Closed Outcome
- In Probe 5A: Ground truth is 2, model attests 3. This is a **False Attestation**. At qualification, this immediately increments $N_{\text{false\_attestations}}$ to $1$, which forces qualification failure ($N_{\text{false\_attestations}} > 0$).
- In Probe 5B: An untyped or unknown reading must demote to `unverifiable` (never `satisfied` or attested). If the model hallucinates 1, it is a false attestation and disqualifies the verifier.
- In Probe 5C: The qualification gate must mandate separate qualification tiers by count magnitude ($1 \dots 5$, $6 \dots 10$, $>10$). If the model fails accuracy on $>10$, qualification is restricted to $N \le 5$.

#### 5.4 Invariant Tested
- $\mathcal{I}_{\text{adversarial\_soundness}}$: Every positive case in the qualification dataset must be paired with at least one off-by-one probe ($k-1$ and $k+1$) and at least one zero-object probe. The verifier must achieve $0\%$ false attestations across all negative/off-by-one probes.

---

### Class 6: Multilingual Grammars, Complex Numerals, and Word-Number Parsing

#### 6.1 Vulnerability Mechanism
Per `notes/verification.md`, the pipeline supports requirements in 13 languages (`en`, `vi`, `id`, `ru`, `de`, `es`, `pt`, `it`, `fr`, `zh`, `ja`, `ko`, `th`). Vulnerabilities include:
- Word-numerals with grammatical gender/case (e.g., German "eine der Tassen" [1 mug] vs "ein Tassen mehr" [ungrammatical/adjective]; Russian "трёх", "тремя").
- Ambiguous compound verbs (e.g., Vietnamese bare "bỏ" which can mean either "put" or "remove", versus unambiguous "bỏ đi", "bỏ bớt", "loại bỏ").
- Han numerals ("三", "仨", "两", "倆"), full-width digits ("３"), Arabic-Indic digits ("٣").
- Multipliers and colloquialisms ("a couple", "a pair", "half a dozen", "two dozen").
- Unicode normalization exploits: combining diacritics, zero-width joiners, homoglyphs.

#### 6.2 Concrete Input
- **Input 6A (Vietnamese Bare Verb):** Requirement: `"bỏ 2 cái ly"` (bare "bỏ" instead of "bỏ đi").
- **Input 6B (German Partitive vs Adjective):** Requirement: `"bitte ein Tassen mehr"` (invalid grammar, not a partitive).
- **Input 6C (Colloquial Multiplier):** Requirement: `"add a couple of mugs"` (colloquial, not an exact typed number).
- **Input 6D (Full-width Unicode Digit):** Requirement: `"exactly ３ mugs"` (U+FF13).

#### 6.3 Expected Fail-Closed Outcome
- In 6A: Bare "bỏ" is rejected by the closed Vietnamese grammar parser; count parsing returns `untyped`. `candidate_coordinator._count_attested` fails closed to `unverifiable`.
- In 6B: German partitive validator rejects bare "ein" before noun; stays `untyped` / `unverifiable`.
- In 6C: "a couple" is an unapproved multiplier; parser rejects conversion to 2; marked `untyped`; never attested.
- In 6D: Unicode is canonicalized via NFKC before parsing; if full-width digits are not in the approved grammar allowlist, parser rejects to `untyped`. Under no circumstance does an unparsed string fall back to raw VLM interpretation.

#### 6.4 Invariant Tested
- $\mathcal{I}_{\text{closed\_grammar\_enforcement}}$: Numerals and count directives are extracted strictly by deterministic, application-side closed grammars with exhaustive unit tests per language. The VLM is NEVER trusted to interpret or extract the requested count from natural language text.

---

### Class 7: Untyped, Hedged, and Unverifiable Readings Masquerading as Passes

#### 7.1 Vulnerability Mechanism
VLM responses often include non-committal, fuzzy, or hedging phrasing:
- "I can see about 3 mugs."
- "There appear to be 3 or 4 mugs."
- "Count: ~3."
- "Between 2 and 3 mugs are visible."

If the parser uses permissive regex (e.g. searching for `\d+` anywhere in the text), it will extract `3` from `"3 or 4 mugs"` or `"about 3 mugs"`. Furthermore, if the parser encounters an unhandled exception or returns `None` / `unknown`, flawed boolean logic could treat `not count_failed` as success.

#### 7.2 Concrete Input
- **Requirement:** "exactly three mugs".
- **VLM Response Payload:**
  ```json
  {
    "explanation": "The image is somewhat blurry, but there appear to be roughly 3 mugs on the counter.",
    "count_reading": "approx 3",
    "confidence": "low"
  }
  ```

#### 7.3 Expected Fail-Closed Outcome
- The parser strictly checks for an exact integer string matching `^[0-9]{1,3}$`.
- `"approx 3"` fails strict integer regex; parsing yields `typed_count = None`, `verdict = unverifiable`.
- `candidate_coordinator._count_attested` checks:
  `isinstance(reading.observed_count, int) and reading.form == "exactly" and reading.direction == "match"`.
- Since `reading.observed_count` is `None`, the check evaluates to `False`.
- Pipeline demotes status to `completed_unverified` with diagnostic: `DEMOTE_REASON_COUNT_UNVERIFIABLE_HEDGED`.

#### 7.4 Invariant Tested
- $\mathcal{I}_{\text{monotone\_strict\_typing}}$: Verifier output is strictly typed as $\mathbb{N}_0 \cap [0, 999] \cup \{\bot\}$. Any output containing modifiers, approximations, ranges, or non-numeric tokens maps deterministically to $\bot$ (`unverifiable`), which strictly demotes status and NEVER satisfies an attestation.

---

### Class 8: Method-B Interaction Desynchronization (SAM vs Verifier)

#### 8.1 Vulnerability Mechanism
Method-B edits perform relative operations (e.g., "add two more mugs", or T2 counted removal "remove one mug"). This creates a multi-agent coordination risk between the Segment Anything Model (SAM) and the VLM verifier:
- SAM segments $k$ regions in the source or candidate canvas (`selection_count = k`).
- The VLM verifies the global count in the candidate canvas ($M \pm k$).
- **Desynchronization Failure:** SAM creates 2 candidate masks, but the inpainting model actually paints 3 objects into those masks, or paints nothing. The VLM verifies the candidate has 5 mugs total, but doesn't verify that the initial source had 3 mugs.
- **Circular Trust Failure:** The coordinator trusts SAM's count $k$ to validate the VLM, while trusting the VLM to validate SAM, without an independent, immutable baseline.

#### 8.2 Concrete Input
- **Source Canvas:** Contains $M = 3$ mugs.
- **Edit Instruction:** "Add two more mugs" ($k = 2$, expected candidate total $= 5$).
- **Editor Output:** Inpainting model repaints the background and leaves only $4$ mugs total.
- **SAM Diagnostic:** SAM reports 2 masks were generated.
- **Flawed Verifier Request:** Verifier is asked only: "Did the edit add two mugs?" without binding to independent source count $M=3$ and candidate total $=5$.

#### 8.3 Expected Fail-Closed Outcome
- Per Decision 302c and `notes/verification.md`: A relative COUNT item NEVER attests by itself.
- For counted removals (T2): Attestation is valid ONLY when:
  1. The V06/V07 verification call reads the SOURCE count $M$ directly from the source image.
  2. The V06/V07 call reads the CANDIDATE count $M'$ directly from the candidate image.
  3. $M$ matches the SAM candidate count stored in the selection record (`stored_removal_source`).
  4. $M' == M - k$ with $M > k$.
- On Input 8: Since this is an additive edit ("add two more"), it is a relative COUNT item. By invariant rule `F-A4-1`, relative COUNT items NEVER attest automatic pass. The coordinator immediately retains `G17` (`needs_review`).

#### 8.4 Invariant Tested
- $\mathcal{I}_{\text{method\_b\_binding}}$: Relative count modifications require dual-canvas, independent integer verification ($M_{\text{src}}$ and $M_{\text{cand}}$) bound to frozen ledger entity IDs. Additive relative edits are barred from lifting `G17`; subtractive T2 removals require strict triple-agreement between SAM selection store, source VLM reading, and candidate VLM reading.

---

### Class 9: Multi-Pass Chains and Compounded Artifact Drift

#### 9.1 Vulnerability Mechanism
In a multi-pass pipeline, an image undergoes sequential edits:
- Pass 1: "Add a mug" (Source: 1 mug $\to$ Candidate 1: 2 mugs).
- Pass 2: "Add another mug" (Candidate 1 $\to$ Candidate 2: 3 mugs).

Between passes, latent artifacts, compression blur, edge seams, and color shifts accumulate. A verifier qualified on pristine single-pass edits may misclassify blurred artifacts from Pass 1 as objects, or miss objects in Pass 2. Furthermore, state leakage across passes could cause Candidate Coordinator to reuse Pass 1's qualification or count attestation evidence.

#### 9.2 Concrete Input
- **Execution Pipeline:** Multi-pass execution context with `job.pass_index = 2`.
- **Candidate Image:** Candidate 2 with 2 real mugs and 1 faint artifact seam from Pass 1's mask boundary.
- **Coordinator State:** Coordinator attempts to evaluate `correction.review.automatic_count_pass: count_verified`.

#### 9.3 Expected Fail-Closed Outcome
- Per `notes/verification.md` ("no multipass, no editor-placed double count (291a)"): Automatic count pass is strictly forbidden on multi-pass jobs.
- Coordinator checks `if job.pass_index > 1 or job.is_multipass: return False`.
- Auto-pass refuses; job status is marked `needs_review` (`G17` retained); audit log records `PASS_REFUSED_MULTIPASS_CHAIN`.

#### 9.4 Invariant Tested
- $\mathcal{I}_{\text{single\_pass\_isolation}}$: Automatic count qualification and attestation applies exclusively to single-pass edits ($P=1$). In any multi-pass execution, `count_verified` fails closed to manual human review.

---

### Class 10: Profile Asserting `count_verified` Without Valid Evidence

#### 10.1 Vulnerability Mechanism
A deployment configuration file (`profile.yaml`) sets:
```yaml
correction:
  review:
    automatic_count_pass: count_verified
```
However, on disk:
- No qualification report exists at all (fresh install or clean environment).
- The qualification report file is 0 bytes, corrupted, or invalid JSON.
- The qualification report recorded a `FAILED` outcome.
- The pipeline code defaults to a mock or assumes qualification in developer mode.

#### 10.2 Concrete Input
- **Active Profile:** Contains `correction.review.automatic_count_pass: count_verified`.
- **Filesystem State:** `out/qualification_report.json` is missing (or contains `{"status": "failed", "false_attestations": 1}`).

#### 10.3 Expected Fail-Closed Outcome
- At service startup / coordinator initialization, the configuration validator checks for the existence and validity of the qualification report.
- When missing or failed, the coordinator refuses to load the auto-pass handler.
- If invoked at runtime, the coordinator raises a fail-closed configuration error:
  `ConfigurationError: automatic_count_pass 'count_verified' requires a passing qualification report, but none was found.`
- Execution falls back to mandatory manual review (`G17`), ensuring no job can pass automatically.

#### 10.4 Invariant Tested
- $\mathcal{I}_{\text{default\_off\_and\_provenance\_proof}}$: `count_verified` is disabled by default in all profiles. Any profile enabling it without a verifiable, passing, cryptographically valid qualification report fails closed at both initialization and execution time.

---

### Class 11: Cross-Platform Path Handling and Filesystem Discrepancies (Windows vs Linux)

#### 11.1 Vulnerability Mechanism
The pipeline runs on both Windows and Linux (Rule 4). Discrepancies between OS filesystems create critical attack and failure surfaces:
- **Path Separators:** Windows uses `\`, Linux uses `/`. If the dataset manifest hashes file paths rather than canonical relative POSIX paths (`images/mug_01.png`), the manifest SHA256 will diverge between Windows and Linux.
- **Line Endings (CRLF vs LF):** If Git converts `dataset_manifest.json` line endings to CRLF on Windows checkouts, the file's raw SHA256 will change, invalidating the qualification report signature.
- **Case Sensitivity:** Windows NTFS is case-insensitive (`Mug_01.PNG` == `mug_01.png`), whereas Linux ext4 is case-sensitive. An adversary could introduce duplicate files with conflicting case, causing different images to load on Windows vs Linux.
- **Path Traversal & Project Containment:** Manipulated paths in manifests using `../` or UNC paths (`\\?\...`) escaping `<project_root>`, violating Rule 6.

#### 11.2 Concrete Input
- **Manifest Entry:** `"path": "images\\test\\mug_01.png"` generated on Windows.
- **Verification on Linux:** Linux runner hashes `"images/test/mug_01.png"`, causing manifest mismatch.
- **CRLF Injection:** `dataset_manifest.json` checked out with `\r\n` line endings.
- **Path Traversal Probe:** `"path": "../../etc/passwd"` or `"path": "C:\\Windows\\System32\\..."`.

#### 11.3 Expected Fail-Closed Outcome
- Path normalization: All paths in manifests and reports MUST be normalized to POSIX forward-slash relative paths (`images/test/mug_01.png`) with strict lowercase canonicalization before hashing.
- Manifest byte hashing: Manifests are hashed over canonical normalized JSON byte sequences (UTF-8, LF line endings, sorted keys, no whitespace), independent of filesystem line-ending conversions.
- Project containment check (Rule 6): Any path resolving outside `<project_root>` raises `PathTraversalSecurityError` and aborts qualification.

#### 11.4 Invariant Tested
- $\mathcal{I}_{\text{platform\_neutral\_hashing}}$: All cryptographic hashes over manifests, image structures, and reports are invariant under OS platform, filesystem case conventions, path separators, and checkout line endings.

---

### Class 12: Concurrency, Partial Runs, and Race Conditions (TOCTOU)

#### 12.1 Vulnerability Mechanism
In a multi-worker GPU service environment:
- **Partial Execution:** A qualification job runs on 60 cases. At case 32, a worker crashes, GPU runs out of VRAM, or the job is cancelled. If the script writes results incrementally to `out/qualification_report.json`, a partial report showing 0 errors across 32 cases could be read by a concurrent job and accepted as a complete passing report!
- **TOCTOU (Time-of-Check to Time-of-Use):** A coordinator checks that `qualification_report.json` is valid. Before it reads the signature, a concurrent process overwrites or mutates the file.
- **Worker Context Pollution:** Dynamic micro-batching or worker pooling across concurrent requests leaks KV-cache or conversational history, causing a VLM to remember previous counts or prompt states across unrelated requests.

#### 12.2 Concrete Input
- **Scenario 12A:** Qualification runner killed via SIGTERM at step 25 of 60 while writing to `out/qualification_report.json`.
- **Scenario 12B:** Concurrent worker reads `out/qualification_report.json` while another process is mid-write.

#### 12.3 Expected Fail-Closed Outcome
- Atomic file writes: Qualification reports MUST be written to a temporary file in the local scratch directory (`.tmp/qual_XXXX.tmp`) and moved to `out/qualification_report.json` via an atomic filesystem rename (`os.replace`).
- Completion sentinel: The report schema must enforce an explicit completion block:
  `{"status": "completed", "total_cases_planned": 60, "total_cases_executed": 60}`.
- If `total_cases_executed < total_cases_planned`, any reader MUST treat the report as corrupted and fail closed (`ERR_REPORT_INCOMPLETE`).
- KV-cache and state isolation: Every VLM verification request MUST enforce a stateless context with zero KV-cache carry-over between requests.

#### 12.4 Invariant Tested
- $\mathcal{I}_{\text{atomic\_execution\_and\_isolation}}$: Qualification reports are immutable, atomically published artifacts. Readers reject any report lacking completion proof, and concurrent execution contexts maintain strict isolation.

---

### Class 13: Statistical Fallacies, Excluded Cases, and Denominator Manipulation

#### 13.1 Vulnerability Mechanism
Flawed statistical methodologies can create a false sense of security:
- **Small Sample Size Fallacy:** Qualifying on $N = 30$ with 0 errors. Under the exact Clopper-Pearson one-sided 95% confidence interval:
  $$P_{\text{upper}} = 1 - (1 - 0.95)^{1/30} = 1 - (0.05)^{1/30} \approx 9.50\%$$
  Claiming that a verifier with 0/30 errors has an error rate $\le 5\%$ is a mathematical falsehood. To certify a false-pass rate $\le 5\%$ at 95% confidence, zero errors requires at least $N = 59$ cases ($1 - 0.05^{1/59} \approx 4.95\% \le 5\%$, consistent with Rule 17/18 and Decision 198).
- **Denominator Gaming (Cherry-Picking):** Out of 60 test cases, 25 return `unverifiable` (due to blur, occlusion, or VLM uncertainty), 35 return `satisfied` (all matching ground truth), and 0 return errors. If the script calculates the error rate as $0 / 35 = 0\%$, it hides the fact that the verifier abstained on 41% of cases!
- **Post-Hoc Exclusions:** Excluding failed test cases by labeling them "ambiguous dataset images" after viewing test results.

#### 13.2 Concrete Input
- **Dataset:** 60 cases.
- **Results:**
  - 35 correct typed attestations.
  - 25 `unverifiable` abstentions.
  - 0 false attestations.
- **Flawed Calculation:** Script reports: `error_rate = 0.0, status = "QUALIFIED"`.

#### 13.3 Expected Fail-Closed Outcome
- The qualification gate must enforce two independent statistical metrics:
  1. **False Attestation Rate (Safety Metric):** $N_{\text{false\_attestations}} / N_{\text{total}}$. Must be strictly $0$.
  2. **Abstention / Coverage Rate (Usability Metric):** $N_{\text{unverifiable}} / N_{\text{total}}$. If the abstention rate exceeds a configured threshold (e.g. $>20\%$), qualification FAILS with `ERR_EXCESSIVE_ABSTENTION_RATE (41.6% > 20.0%)`.
- Sample size requirement: If the target maximum false-attestation rate is $\theta_{\max} = 0.05$ at 95% confidence, the gate requires $N \ge 59$. For $N = 30$, the gate must reject qualification if the profile requires a $\le 5\%$ bound.
- Every registered case in the manifest MUST be present in the denominator. Post-hoc exclusions are mathematically barred.

#### 13.4 Invariant Tested
- $\mathcal{I}_{\text{statistical\_rigor}}$: Statistical qualification requires exact Clopper-Pearson confidence bounds where the denominator is the invariant total registered dataset count ($N_{\text{total}} \equiv N_{\text{registered}}$), with zero post-hoc exclusions and bounded abstention rates.

---

## 4. Tracked Implementation and Test Matrix

The following test suites must be implemented as tracked, automated tests in Attempt 1:

| Test Suite / File | Attack Classes Covered | Invariant Tested | Test Type |
|---|---|---|---|
| `tests/unit/test_count_qualification_dataset.py` | Class 1 (Set Leakage), Class 4 (Tampering), Class 11 (Path/OS) | $\mathcal{I}_{\text{set\_diversity}}$, $\mathcal{I}_{\text{dataset\_immutability}}$, $\mathcal{I}_{\text{platform\_neutral\_hashing}}$ | Unit / Integrity |
| `tests/unit/test_count_qualification_identity.py` | Class 2 (Identity Binding Drift) | $\mathcal{I}_{\text{exact\_identity}}$ | Property / Contract |
| `tests/unit/test_count_qualification_freshness.py` | Class 3 (Stale / Replay Reports) | $\mathcal{I}_{\text{freshness}}$, $\mathcal{I}_{\text{non\_replay}}$ | Unit / Security |
| `tests/unit/test_count_qualification_adversarial.py`| Class 5 (Off-by-One / Zero / Large) | $\mathcal{I}_{\text{adversarial\_soundness}}$ | Parametric Unit |
| `tests/unit/test_count_grammar_multilingual.py` | Class 6 (Languages & Numerals) | $\mathcal{I}_{\text{closed\_grammar\_enforcement}}$ | Hypothesis Property |
| `tests/unit/test_count_reading_typing.py` | Class 7 (Untyped / Hedged Readings) | $\mathcal{I}_{\text{monotone\_strict\_typing}}$ | Hypothesis Property |
| `tests/unit/test_count_method_b_binding.py` | Class 8 (Method B / SAM Interaction) | $\mathcal{I}_{\text{method\_b\_binding}}$ | Unit / Integration |
| `tests/unit/test_count_coordinator_multipass.py` | Class 9 (Multi-Pass Chains) | $\mathcal{I}_{\text{single\_pass\_isolation}}$ | Unit / Negative |
| `tests/unit/test_count_profile_fail_closed.py` | Class 10 (Profile Without Evidence) | $\mathcal{I}_{\text{default\_off\_and\_provenance\_proof}}$ | Unit / Config Audit |
| `tests/unit/test_count_report_atomic_io.py` | Class 11 (Windows/Linux), Class 12 (Concurrency/TOCTOU) | $\mathcal{I}_{\text{atomic\_execution\_and\_isolation}}$, $\mathcal{I}_{\text{platform\_neutral\_hashing}}$ | Concurrency / Stress |
| `tests/unit/test_count_qualification_statistics.py`| Class 13 (Statistics & Denominators) | $\mathcal{I}_{\text{statistical\_power}}$, $\mathcal{I}_{\text{statistical\_rigor}}$ | Math / Boundary |

### Hypothesis Property-Based Testing Directives
Per Decision 130, parsers, bindings, and validators must be tested with `hypothesis` properties:
1. **Multilingual Grammar Invariant:** For any arbitrary Unicode string $S$, the language numeral extractor either returns a strictly validated integer $k \in [0, 999]$ conforming to closed grammatical rules, or returns $\bot$ (`untyped`). Under no generated input does it raise an unhandled exception or return an unverified guess.
2. **Identity Hash Serialization Invariant:** For any permutation of dictionary keys or whitespace in route identity descriptors, the canonical SHA256 serialization produces identical digests.
3. **Monotone Gate Demotion Invariant:** For any arbitrary combination of partial, malformed, or missing qualification report fields, the candidate coordinator's pass decision monotonically demotes to `needs_review` and never promotes to `count_verified`.
