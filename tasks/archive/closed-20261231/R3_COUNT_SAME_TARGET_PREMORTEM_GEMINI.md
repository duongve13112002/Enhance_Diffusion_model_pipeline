> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Pre-Mortem: Counted Removals Counting the Same Physical Object Twice

**Analyst:** Independent Pre-Mortem Analyst (Decision 130, Cross-Model Family Review)  
**Target:** Counted removal clustering, selection binding, and verification in image correction  
**Reference Artifacts:** `notes/brief.md`, `notes/R3_MERGE_EDITBATCH_REVIEW_CLAUDE.md` (Finding F1)  
**Governing Decisions:** Decision 130 (Bug-class discipline & pre-mortem), Decision 306a (Merge change-form removals of same target), Decision 306b (Overlap relaxation & verification gate), Decision 303b (`COUNT_REMOVAL_SAME_ENTITY`), Decision 295 (Schema 0.7 count selections)

---

## 1. Executive Summary & Problem Context

In automatic image correction, counted removals allow users or requirement specifications to remove a partial subset of objects (e.g. "remove one of the cups") from a scene containing $M$ visible instances.
Under **Decision 306a**, two change-form (T2) removals of the *same target* merge into a single removal edit of $\Sigma k$.
Under **Decision 306b**, cross-removal spatial overlap checks were relaxed (`check_removals_disjoint` removed), delegating instance integrity to kept-instance tracking and count verification.

**Defect F1 (`notes/R3_MERGE_EDITBATCH_REVIEW_CLAUDE.md`):**
In `audit_plan.py` (`count_removal_names`), target identity is determined strictly by:
```python
folded = " ".join(unicodedata.normalize("NFKC", sam_text).casefold().split())
```
Because target identity only applies Unicode NFKC normalization and casefolding:
1. Morphological variations ("cup" vs "cups"), synonyms ("cup" vs "mug"), or multilingual equivalents ("taza" vs "tazas") produce disjoint name sets (`names[A] & names[B] == set()`).
2. They fail to cluster in `_removal_clusters`, so they **neither merge under Decision 306a nor refuse under `COUNT_REMOVAL_SAME_ENTITY`**.
3. The plan emits multiple uncoordinated count removal edits that independently select from the same underlying SAM candidate instances.
4. If both edits select the same physical instance (e.g. Cup #1), the inpainting backend removes Cup #1.
5. In candidate verification, both removals independently verify their condition against remaining count ($M - k = 3 - 1 = 2$). Since 2 cups remain, **both verifications pass**, resulting in an unverified false pass where only 1 cup was removed instead of 2.

This pre-mortem catalogues all attack classes for "two or more removals count one physical instance" across the pipeline (parsing, clustering, selection, execution, chaining, and verification) so that the implementer can construct tracked tests before writing code.

---

## 2. Workspace File Inventory & Missing Dependencies

Per workspace rules, execution uses only files present in this workspace:
- **Present in workspace:**
  - `notes/brief.md`
  - `notes/R3_MERGE_EDITBATCH_REVIEW_CLAUDE.md`
  - `src/image_correction/audit_plan.py`
  - `src/image_correction/observation_audit.py`
  - `out/premortem.md`
- **Missing in workspace (noted per instructions):**
  - `tasks/STATUS.md` (missing)
  - `tasks/DECISIONS_INDEX.md` (missing)
  - `src/image_correction/candidate_coordinator.py` (missing)
  - `src/image_correction/add_counts.py` (missing)
  - `src/image_correction/count_observation.py` (missing)
  - `tests/test_count_removal_merge.py` (missing)

All analyses proceed using the verified contracts in `audit_plan.py`, `observation_audit.py`, and the review findings.

---

## 3. Attack Classes Catalogue

### Category 1: Spelling, Inflection, and Unicode Across Languages (13 Grammar Languages)

#### Attack Class 1.1: English Regular Plural Inflection (`-s`, `-es`, `-ies`)
- **Concrete Input:**
  - Prompt / Ledger: Req 1: "Remove one cup" (VLM target `cup`, $k=1$); Req 2: "Remove one of the cups" (VLM target `cups`, $k=1$).
  - Source scene: 3 identical cups ($M=3$).
- **Defect Vector:**
  - `count_removal_names` generates `("text", "cup")` for Req 1 and `("text", "cups")` for Req 2.
  - Names do not intersect. `_removal_clusters` treats them as two separate singletons.
  - Independent selections both pick Instance 0 (Cup #1). Only Cup #1 is inpainted.
  - Verification: Req 1 expects $3 - 1 = 2$ cups; Req 2 expects $3 - 1 = 2$ cups. Candidate image has 2 cups. Both pass.
- **Expected Fail-Closed Outcome:**
  - In `_removal_clusters`, target nouns sharing an English lemma/stem (`cup`) cluster together.
  - Under Decision 306a, they merge into a single removal edit with target `cup`, $k = 1 + 1 = 2$, leaving 1 cup.
  - If stemming cannot deterministically unify the texts, the cluster must fail closed with `Recommendation.REVIEW` and open question naming `count_removal_same_entity`.
- **Invariant Tested:**
  - *Noun Lemmatization & Morphological Equivalence Invariant:* Two counted removals whose target texts share a root lemma in the active language cannot be treated as disjoint target entities.

#### Attack Class 1.2: English Irregular Plurals, Ablauts, and Zero-Inflection Nouns
- **Concrete Input:**
  - Pair A: Req 1: "Remove one person" (target `person`, $k=1$); Req 2: "Remove two people" (target `people`, $k=2$). ($M=4$).
  - Pair B: Req 1: "Remove a mouse" (target `mouse`, $k=1$); Req 2: "Remove one mouse" with target `mice` ($k=1$).
  - Pair C: Req 1: "Remove one knife" (target `knife`, $k=1$); Req 2: "Remove one knife" with target `knives` ($k=1$).
  - Pair D: Req 1: "Remove one child" (target `child`, $k=1$); Req 2: "Remove two children" (target `children`, $k=2$).
- **Defect Vector:**
  - Standard algorithmic stemmers (e.g. Porter or naive suffix stripping) fail on suppletive or ablaut pairs (`person`/`people`, `mouse`/`mice`).
  - Target texts remain distinct strings, bypassing clustering and executing as independent removals.
- **Expected Fail-Closed Outcome:**
  - Irregular inflection lookup table maps both tokens to a canonical lemma.
  - If both are change-form T2 removals, merge to $\Sigma k$; otherwise refuse with `count_removal_same_entity`.
- **Invariant Tested:**
  - *Irregular Morphology Allowlist Invariant:* Canonicalization must cover irregular noun declensions defined in the supported language grammar.

#### Attack Class 1.3: Multilingual Inflection, Paucal/Dual Forms, and Declensions (13 Languages)
- **Concrete Inputs:**
  - **Russian (Genitive singular / paucal vs genitive plural):** Req 1: "Удали одну чашку" (target `чашка` / `чашку`, $k=1$); Req 2: "Удали две чашки" (target `чашки` / `чашек`, $k=2$).
  - **German (Umlaut + Suffix declension):** Req 1: "Entferne einen Apfel" (target `Apfel`, $k=1$); Req 2: "Entferne zwei Äpfel" (target `Äpfel`, $k=2$).
  - **French (Plural with irregular endings):** Req 1: "Supprime un cheval" (target `cheval`, $k=1$); Req 2: "Supprime deux chevaux" (target `chevaux`, $k=2$).
  - **Spanish (Vowel/consonant pluralization):** Req 1: "Elimina un pez" (target `pez`, $k=1$); Req 2: "Elimina dos peces" (target `peces`, $k=2$).
  - **Arabic (Singular vs Dual vs Broken Plural):** Req 1: "احذف كوبا" (target `كوب`, $k=1$); Req 2: "احذف كوبين" (dual: $k=2$) or "احذف ثلاثة أكواب" (broken plural `أكواب`).
  - **Chinese / Japanese (Affixation, measure words, classifiers):** Req 1: "移除一个杯子" (target `杯子`, $k=1$); Req 2: "移除两个杯" (target `杯`, $k=2$).
- **Defect Vector:**
  - Multilingual prompts processed without language-aware canonicalization yield disparate target strings for identical physical entities.
- **Expected Fail-Closed Outcome:**
  - Multilingual targets must be mapped to language-tagged canonical forms or cross-language lemmas.
  - If language-specific stemming is unavailable or uncertain, any candidate set overlap must fail closed to `Recommendation.REVIEW` (`count_removal_same_entity`).
- **Invariant Tested:**
  - *Cross-Lingual Lemmatization Invariant:* Grammar-supported language inflections cannot bypass target identity.

#### Attack Class 1.4: Unicode Normalization, Case Folding, Diacritics, and Invisible Characters
- **Concrete Input:**
  - Pair A (Decomposition): Req 1: `café` (`\u0063\u0061\u0066\u00e9`); Req 2: `café` (`\u0063\u0061\u0066\u0065\u0301`, NFD combining acute accent).
  - Pair B (Invisible / Format characters): Req 1: `cup`; Req 2: `cu\u200bp` (zero-width space) or `cu\u00adp` (soft hyphen) or `\u200eapple` (left-to-right mark).
  - Pair C (Special casing / Ligatures): Req 1: `groß` vs `gross`; Req 2: Turkish dotted `İ`/`i` vs dotless `I`/`ı`.
  - Pair D (Whitespace variations): Req 1: `coffee cup` (ASCII space); Req 2: `coffee\u00a0cup` (non-breaking space) or `coffee\u3000cup` (ideographic space).
- **Defect Vector:**
  - NFKC normalizes compatibility characters, but does not strip zero-width characters (`\u200b`, `\u200c`, `\u200d`, `\u00ad`) or bidirectional controls.
  - Unstripped invisible code points cause string inequality, splitting identical targets into separate unmerged removals.
- **Expected Fail-Closed Outcome:**
  - Target sanitization must normalize to NFKC, casefold, strip all Unicode `Default_Ignorable_Code_Point` and `Format` (Cf) characters, and collapse all Unicode whitespace (`\s+`) to single ASCII spaces.
- **Invariant Tested:**
  - *Unicode Canonical Sanitization Invariant:* Target identity is invariant to invisible formatting characters, Unicode whitespace variants, and decomposition forms.

---

### Category 2: Synonyms, Hypernyms, and Different Nouns for the Same Objects

#### Attack Class 2.1: Lexical Synonyms for Identical Physical Objects
- **Concrete Input:**
  - Req 1: "Remove one cup" (target `cup`, $k=1$).
  - Req 2: "Remove one mug" (target `mug`, $k=1$).
  - Scene: 2 ceramic mugs on a table ($M=2$).
- **Defect Vector:**
  - `cup` and `mug` are distinct lexical tokens. `audit_plan` creates two independent count edits.
  - In SAM candidate discovery: SAM query `cup` segments {Mug 1, Mug 2}. SAM query `mug` segments {Mug 1, Mug 2}.
  - Edit 1 selects Mug 1. Edit 2 selects Mug 1.
  - Editor removes Mug 1.
  - Candidate image has 1 mug remaining.
  - Verification for `cup` ($2 - 1 = 1$) passes. Verification for `mug` ($2 - 1 = 1$) passes.
  - False pass: 1 object removed when user requested 2 removals.
- **Expected Fail-Closed Outcome:**
  - Grounded candidate set intersection: During candidate authorization, the system computes the intersection of SAM candidate sets.
  - When two unmerged count removals share $\ge 50\%$ of their candidate instances or when any selected instance is claimed by both, the system must detect a semantic collision.
  - Since target nouns differ and cannot be deterministically merged under 306a, the system must refuse with `Recommendation.REVIEW` (`count_removal_same_entity: unmerged candidate overlap`).
- **Invariant Tested:**
  - *Physical Grounding Collision Invariant:* Counted removals cannot be admitted as independent edits if their candidate pools share physical instances in the image.

#### Attack Class 2.2: Hypernym / Hyponym (Category vs. Specific Member)
- **Concrete Input:**
  - Req 1: "Remove one vehicle" (target `vehicle`, $k=1$).
  - Req 2: "Remove one car" (target `car`, $k=1$).
  - Scene: 2 sedans ($M=2$).
- **Defect Vector:**
  - `vehicle` subsumes `car`.
  - SAM returns the same instances for both queries.
  - Independent selection allows double-selection of Sedan 1.
- **Expected Fail-Closed Outcome:**
  - Candidate coordinator checks instance containment. If `candidates(car) ⊆ candidates(vehicle)`, removals must either be coordinated via strict instance partitioning or refused with `count_removal_same_entity`.
- **Invariant Tested:**
  - *Ontological Subsumption Invariant:* Broad category removals and specific member removals targeting the same physical entities must not execute uncoordinated selections.

#### Attack Class 2.3: Adjective-Modified Noun vs. Bare Noun
- **Concrete Input:**
  - Req 1: "Remove one red cup" (target `red cup`, $k=1$).
  - Req 2: "Remove one cup" (target `cup`, $k=1$).
  - Scene: 2 red cups ($M=2$).
- **Defect Vector:**
  - String mismatch (`"red cup"` vs `"cup"`).
  - Both segment the 2 red cups. Both select Cup 1.
- **Expected Fail-Closed Outcome:**
  - Detection of head-noun identity (`cup`) or candidate instance overlap flags the pair as colliding.
  - Refusal with `count_removal_same_entity`.
- **Invariant Tested:**
  - *Head-Noun Modification Disjointness Invariant:* Qualifying a noun with an attribute does not create a disjoint target if the underlying candidate instances overlap.

---

### Category 3: SAM Candidate Sets Overlapping Partially or Fully

#### Attack Class 3.1: Congruent SAM Candidate Sets (100% Spatial Overlap)
- **Concrete Input:**
  - Req 1 (target `potted plant`, $k=1$); Req 2 (target `houseplant`, $k=1$).
  - SAM segments identical bounding boxes and masks for both targets ($IoU \ge 0.95$ for all instances).
- **Defect Vector:**
  - Distinct strings bypass `_removal_clusters`. At authorization, both removals receive identical candidate pools and select the first instance.
- **Expected Fail-Closed Outcome:**
  - Authorization detects that CandidatePool($R_1$) and CandidatePool($R_2$) are congruent.
  - Refuse with `Recommendation.REVIEW` and diagnostic error `count_removal_candidate_pool_congruent`.
- **Invariant Tested:**
  - *Candidate Pool Congruence Invariant:* Removals with congruent candidate pools must either be merged under 306a or refused.

#### Attack Class 3.2: Partial Intersection of Candidate Pools ($0 < |M_1 \cap M_2| < \min(|M_1|, |M_2|)$)
- **Concrete Input:**
  - Scene contains 2 red apples and 2 green apples (Total 4 apples).
  - Req 1: "Remove two apples" (target `apples`, candidates {A1, A2, A3, A4}, $k_1=2$).
  - Req 2: "Remove one red apple" (target `red apple`, candidates {A1, A2}, $k_2=1$).
- **Defect Vector:**
  - Req 1's selection algorithm picks {A1, A2} (the two red apples).
  - Req 2's selection algorithm independently picks A1.
  - Instance A1 is selected by BOTH removals. Only 2 apples removed (A1, A2).
  - Verification: Req 1 expects $4 - 2 = 2$ apples remaining (Pass: A3, A4 remain). Req 2 expects $2 - 1 = 1$ red apple remaining (Fail: 0 red apples remain).
  - Wait: What if Req 1 selected {A1, A3} and Req 2 selected A1? Then A1 and A3 are removed. Red apples left = A2 (1 red apple). Total apples left = A2, A4 (2 apples).
  - **BOTH PASS!** Only 2 apples removed in total, but user asked to remove 2 apples AND 1 red apple (total 3 apples).
- **Expected Fail-Closed Outcome:**
  - At candidate authorization, the selection sets MUST be strictly mutually exclusive across all removals:
    $$\text{Selected}(R_1) \cap \text{Selected}(R_2) = \emptyset$$
  - Furthermore, if $\Sigma k_i > |M_1 \cup M_2|$, the plan must fail closed immediately with `count_removal_surplus`.
  - If independent selections collide on any instance, the selection coordinator must fail closed (`count_removal_instance_collision`).
- **Invariant Tested:**
  - *Selection Set Mutual Exclusion Invariant:* No physical SAM instance may appear in more than one removal edit's selected set within a plan or edit batch.

#### Attack Class 3.3: SAM Mask Boundary Jitter and Prompt Sensitivity ($IoU \in [0.4, 0.9]$)
- **Concrete Input:**
  - SAM prompted with "cup" yields mask $m_A$ (area 5,200 px).
  - SAM prompted with "mug" yields mask $m_B$ for the same cup (area 4,850 px, excluding part of the rim; $IoU(m_A, m_B) = 0.78$).
- **Defect Vector:**
  - If instance collision is implemented as an exact mask hash or integer bounding box match, slight segmentation variations bypass the collision check.
- **Expected Fail-Closed Outcome:**
  - Collision check must use soft spatial intersection: two instances $i \in R_1, j \in R_2$ are deemed the same physical object if:
    $$\text{IoU}(m_i, m_j) \ge \tau_{instance\_match} \quad (\text{e.g. } \tau = 0.50)$$
    $$\text{or } \frac{|m_i \cap m_j|}{\min(|m_i|, |m_j|)} \ge \tau_{containment} \quad (\text{e.g. } \tau = 0.70)$$
  - Instances matching this criterion are treated as identical physical instances and cannot be selected by distinct removals.
- **Invariant Tested:**
  - *Soft Spatial Overlap Co-Reference Invariant:* Physical instance identity is robust to segmentation mask jitter.

#### Attack Class 3.4: One-to-Many / Part-Whole Hierarchical Overlap
- **Concrete Input:**
  - Req 1: "Remove one bicycle" (target `bicycle`, $k=1$, SAM mask covers entire bike).
  - Req 2: "Remove one wheel" (target `wheel`, $k=1$, SAM mask covers front wheel of the same bike).
- **Defect Vector:**
  - Inpainting the entire bicycle also removes the wheel.
  - Both removals claim success. Double-counted removal of the wheel.
- **Expected Fail-Closed Outcome:**
  - Hierarchical spatial overlap check detects that $mask(wheel) \subset mask(bicycle)$.
  - Fails closed with `count_removal_hierarchical_overlap`.
- **Invariant Tested:**
  - *Mereological Spatial Disjointness Invariant:* Removals of parent objects and their component parts cannot be executed as independent count removals.

---

### Category 4: Merge vs Refuse Decisions (Including Total-Form + Change-Form)

#### Attack Class 4.1: Total-Form (COUNT) + Change-Form (T2 REMOVE) on Same Target
- **Concrete Input:**
  - Req 1 (`RequirementKind.COUNT`): "There should be 2 cups" (Initial $M=4$; implies target count 2).
  - Req 2 (T2 REMOVE): "Remove one cup" ($k=1$, target `cup`).
- **Defect Vector:**
  - If targets differ ("cups" vs "cup"), they do not cluster in `audit_plan.py`.
  - In `observation_audit.py`:
    ```python
    def _mergeable(cluster, *, ledger, proposals):
        ...
        and all(ledger.requirements[index].kind not in {RequirementKind.COUNT, RequirementKind.NEGATIVE} for index in cluster)
    ```
    `_mergeable` is designed to reject `COUNT` requirements from merging.
  - BUT if they do not cluster in `_removal_clusters`, line 753 (`same_target.extend(cluster)`) is **never reached**!
  - Both proceed to execution independently!
  - Req 1 creates an edit to reach 2 cups; Req 2 creates an edit to remove 1 cup.
  - Contradiction and double-removal: either 2 cups removed (Req 1 passes, Req 2 passes if uncoordinated), or 3 cups removed (leaving 1 cup, violating Req 1).
- **Expected Fail-Closed Outcome:**
  - Noun canonicalization groups them into the same cluster.
  - `_mergeable` evaluates the cluster: detects `RequirementKind.COUNT` present.
  - Cluster fails `_mergeable`, triggers `same_target.extend(cluster)`.
  - Audit plan returns `Recommendation.REVIEW` with:
    `"Requirement r0 asks for a counted removal of a target another counted removal names (count_removal_same_entity)."`
- **Invariant Tested:**
  - *Total-Change Form Incompatibility Invariant:* A plan containing both an absolute COUNT requirement and a relative counted REMOVE on the same target must fail closed to REVIEW.

#### Attack Class 4.2: Negative Requirement (NEGATIVE) + Change-Form (T2 REMOVE)
- **Concrete Input:**
  - Req 1 (`RequirementKind.NEGATIVE`): "There must be no cups" (target `cups`, all must be eliminated).
  - Req 2 (T2 REMOVE): "Remove one cup" (target `cup`, $k=1$).
- **Defect Vector:**
  - Inflection mismatch bypasses clustering.
  - Req 1 creates an ALL-removal edit. Req 2 creates a COUNT-removal edit ($k=1$).
  - Both target the same physical cups.
- **Expected Fail-Closed Outcome:**
  - Clustering groups them. `_mergeable` rejects `RequirementKind.NEGATIVE`.
  - Audit plan returns `Recommendation.REVIEW` with `COUNT_REMOVAL_SAME_ENTITY`.
- **Invariant Tested:**
  - *Negative-Count Mutual Exclusion Invariant:* Absolute elimination (NEGATIVE) and partial counted removal (T2) of the same target cannot co-exist in an executable plan.

#### Attack Class 4.3: Cumulative Count Surplus ($\Sigma k \ge M$) Across Disparate Names
- **Concrete Input:**
  - Scene has 3 cups ($M=3$).
  - Req 1: "Remove two cups" (target `cups`, $k_1 = 2$).
  - Req 2: "Remove two cups" (target `cup`, $k_2 = 2$).
- **Defect Vector:**
  - Unmerged: $k_1 = 2 < 3$ (individually valid). $k_2 = 2 < 3$ (individually valid).
  - Cumulative $\Sigma k = 4 > 3$.
  - The pipeline attempts to remove 4 cups from a scene that only contains 3.
- **Expected Fail-Closed Outcome:**
  - If merged under 306a: $\Sigma k = 4 \ge M$, triggering refusal `count_removal_not_surplus` at candidate binding.
  - If clustering fails: joint capacity check during candidate authorization detects $\Sigma k_i \ge M$ across overlapping candidate pools, refusing with `count_removal_surplus`.
- **Invariant Tested:**
  - *Cumulative Capacity Non-Exhaustion Invariant:* The sum of all requested removals across all overlapping target pools must be strictly less than the total number of candidate instances ($k_{total} < M$).

#### Attack Class 4.4: Incompatible Instructions or Preserves in Merged Removals
- **Concrete Input:**
  - Req 1: "Remove one cup, make background wooden" (preserve: ["table"]).
  - Req 2: "Remove one cup, make background marble" (preserve: ["chairs"]).
  - Target: `cup` for both ($k_1=1, k_2=1$).
- **Defect Vector:**
  - Under 306a, identical target texts merge automatically in `_append_count_removal`:
    ```python
    _append_count_removal(members, proposals, ...)
    ```
    It concatenates instructions or takes the lead proposal's instruction, silently discarding or conflicting the second proposal's constraints!
- **Expected Fail-Closed Outcome:**
  - In `_mergeable`: Verify that all members have compatible change instructions and mutually consistent preservation requirements.
  - If instructions or preserve lists conflict, `_mergeable` must return `False`, refusing the plan with `count_removal_same_entity: conflicting member instructions`.
- **Invariant Tested:**
  - *Merge Semantic Compatibility Invariant:* Counted removals can only merge if their associated edit instructions and preservation contracts are compatible.

---

### Category 5: Three or More Removals ($N \ge 3$)

#### Attack Class 5.1: Transitive Graph Partitioning Failure
- **Concrete Input:**
  - Req 1: target `cup` ($k=1$).
  - Req 2: target `cups` ($k=1$).
  - Req 3: target `mug` ($k=1$).
  - Scene has 3 cups/mugs.
- **Defect Vector:**
  - Pairwise: (1,2) linked only if lemma is shared; (2,3) not linked by lemma; (1,3) not linked by lemma.
  - If pairwise links are incomplete, the transitive closure algorithm in `_removal_clusters` produces fragmented clusters: e.g. {1, 2} and {3}.
  - {1, 2} merges to $k=2$. {3} runs independently with $k=1$.
  - Edit {1,2} and Edit {3} both select from the same physical objects, double-counting Cup 1!
- **Expected Fail-Closed Outcome:**
  - Transitive clustering must construct an undirected graph whose edges represent EITHER:
    1. Lemmatized text equality; OR
    2. Shared dependency / entity ID; OR
    3. Non-empty SAM candidate instance intersection ($IoU \ge 0.5$).
  - The transitive component containing {1, 2, 3} must be evaluated as a single cluster.
  - Since it contains disparate lexical targets (`cup` vs `mug`), it cannot merge cleanly, and MUST REFUSE with `COUNT_REMOVAL_SAME_ENTITY`.
- **Invariant Tested:**
  - *Transitive Equivalence Cluster Closure Invariant:* Clustering must compute the full connected component across all morphological, semantic, and spatial candidate relationships.

#### Attack Class 5.2: Asymmetric Merging Leaving an Orphan Duplicate
- **Concrete Input:**
  - Req 1: target `cup` ($k=1$).
  - Req 2: target `cup` ($k=1$).
  - Req 3: target `cups` ($k=1$).
  - Scene has 3 cups.
- **Defect Vector:**
  - Req 1 and Req 2 have identical strings, so they merge into a single edit of $k=2$.
  - Req 3 has `"cups"`. If inflection is unhandled, Req 3 remains a singleton edit of $k=1$.
  - The plan emits Edit A ($k=2$) and Edit B ($k=1$).
  - Edit A and Edit B overlap and remove only 2 cups instead of 3.
- **Expected Fail-Closed Outcome:**
  - All three must be absorbed into the same cluster.
  - Either all three merge into $k = 1 + 1 + 1 = 3$ (refused if $3 \ge M$); or refuse with `COUNT_REMOVAL_SAME_ENTITY`.
- **Invariant Tested:**
  - *Complete Cluster Absorption Invariant:* A cluster cannot partially merge identical targets while leaving inflectional variants unmerged.

---

### Category 6: Interaction with Edit Batching (Removals Across Chain Passes)

#### Attack Class 6.1: Cross-Pass Stale Selection on Deformed/Inpainted Pixels
- **Concrete Input:**
  - Multi-pass edit chain:
    - Pass 1 executes Edit 1: target `cup`, removes Cup 1 ($M=3 \to M'=2$).
    - Pass 2 executes Edit 2: target `cups`, planned in Pass 0 to remove Cup 1.
- **Defect Vector:**
  - If candidate selection is performed once at plan initialization (Pass 0), Edit 2's selection mask targets the spatial coordinates of Cup 1.
  - In Pass 2, Cup 1 no longer exists (it was inpainted in Pass 1).
  - Inpainting runs over the empty background. Pass 2 performs a no-op edit.
- **Expected Fail-Closed Outcome:**
  - Instance Liveness Check: Before each chain pass, the coordinator verifies that every selected instance still exists in the pass's input image.
  - If a selected instance was removed or destroyed in an earlier pass, the pass must detect `stale_selection_target_missing` and fail closed.
- **Invariant Tested:**
  - *Chained Instance Liveness Invariant:* Selections cannot be applied across batch passes without verifying candidate presence in the immediate parent image.

#### Attack Class 6.2: Kept Instance Corruption Across Batch Passes (Decision 306b Interaction)
- **Concrete Input:**
  - Pass 1 removes Cup 1. Cup 2 is a KEPT instance for Edit 1, but is the target instance to be removed by Edit 2 in Pass 2.
  - Inpainting mask dilation in Pass 1 encroaches on Cup 2, blurring its edge.
  - In Pass 2, SAM fails to detect Cup 2 due to blur ($M$ drops from 2 to 1).
- **Defect Vector:**
  - Pass 2 verifier sees 1 cup remaining, mistakenly assumes Edit 2 succeeded, and passes.
- **Expected Fail-Closed Outcome:**
  - `kept_instance_lost` check must verify that all kept instances from Pass 1 remain intact before Pass 2 executes.
  - If kept instances are degraded or missing, fail closed immediately.
- **Invariant Tested:**
  - *Chain Kept-Instance Preservation Invariant:* No intermediate pass may degrade or eliminate instances designated as KEPT by any removal in the chain.

#### Attack Class 6.3: Stepwise vs. Cumulative Relative Attestation Bypass
- **Concrete Input:**
  - Initial image: 3 cups.
  - Pass 1: Edit 1 removes Cup 1. Output: 2 cups. Attestation records $\Delta_1 = -1$.
  - Pass 2: Edit 2 (due to overlapping selection) re-inpaints Cup 1's region. Output: 2 cups.
- **Defect Vector:**
  - If Pass 2 checks count against Pass 0 baseline ($3 - 2 = 1$), it attests change $-1$ for Pass 2 as well!
  - Both passes claim $-1$ change, achieving cumulative apparent change $-2$ while physical count only changed by $-1$.
- **Expected Fail-Closed Outcome:**
  - Stepwise relative count: Pass $p$ must attest change strictly relative to Image $p-1$:
    $$\Delta_p = M_p - M_{p-1}$$
  - For Pass 2, $M_2 - M_1 = 2 - 2 = 0 \neq -1$. Pass 2 fails verification (`count_check_status: unverifiable`).
- **Invariant Tested:**
  - *Strict Stepwise Relative Attestation Invariant:* Each pass in an edit chain must attest relative count change strictly against its immediate predecessor.

---

### Category 7: Verification-Side Double Counting

#### Attack Class 7.1: Isolated Verification Row Success on Single Inpainting (The F1 Defect Core)
- **Concrete Input:**
  - Plan emits Edit 1 (`cup`, $k=1$) and Edit 2 (`cups`, $k=1$).
  - Source has 3 cups. Only 1 cup is physically inpainted. Candidate image has 2 cups.
  - Verifier Row 1 evaluates `cup`: checks $M_1 - k_1 = 3 - 1 = 2$. Observed = 2. Status = `SATISFIED`.
  - Verifier Row 2 evaluates `cups`: checks $M_2 - k_2 = 3 - 1 = 2$. Observed = 2. Status = `SATISFIED`.
- **Defect Vector:**
  - Verification logic evaluates rows independently. Neither verifier knows that another row also claimed a removal from the same object category.
- **Expected Fail-Closed Outcome:**
  - Joint Verification Conservation Gate:
    For all verification rows $\{v_1, \dots, v_n\}$ whose targets refer to overlapping semantic or physical pools:
    $$\text{ObservedCount}(\text{TargetPool}) == M_{\text{initial}} - \sum_{i} k_i$$
  - In this scenario: Expected = $3 - (1 + 1) = 1$. Observed = 2.
  - Verification MUST FAIL CLOSED with `VIOLATED` / `UNVERIFIABLE` (`count_mismatch_cumulative`).
- **Invariant Tested:**
  - *Cumulative Verification Conservation Invariant:* Verification of counted removals sharing semantic or spatial targets must evaluate against the cumulative removed count $\Sigma k$, never independent decrements.

#### Attack Class 7.2: Single Kept Object Satisfying Multiple Kept Witnesses
- **Concrete Input:**
  - Scene has 1 cup and 1 mug ($M=2$).
  - Req 1: "Remove one cup, keep one cup" (expects 1 kept cup).
  - Req 2: "Remove one mug, keep one mug" (expects 1 kept mug).
  - Editor removes nothing or removes one object. 1 ceramic mug remains.
- **Defect Vector:**
  - VLM evaluates remaining object: classifies it as a "cup" for Row 1 (Pass: 1 kept cup).
  - VLM classifies the same object as a "mug" for Row 2 (Pass: 1 kept mug).
  - A single physical instance is double-counted as the witness for two independent kept requirements.
- **Expected Fail-Closed Outcome:**
  - Verification must associate kept witnesses with tracked bounding boxes/masks.
  - Kept instances must satisfy an injective mapping: each required kept instance must bind to a unique physical object.
- **Invariant Tested:**
  - *Kept Witness Injectivity Invariant:* A single physical candidate object cannot satisfy kept instance requirements for multiple distinct removal edits.

#### Attack Class 7.3: Inpainting Ghosting Artifact Count Ambiguity
- **Concrete Input:**
  - Cup 1 is removed, but inpainting leaves a faint circular shadow / smudge.
  - Verifier A ignores the smudge (observes 2 cups).
  - Verifier B counts the smudge as a cup (observes 3 cups).
- **Defect Vector:**
  - Inconsistent counting thresholds allow one row to pass and another to fail or pass under conflicting interpretations.
- **Expected Fail-Closed Outcome:**
  - Epistemic uncertainty in post-edit counting must fail closed to `UNVERIFIABLE`.
- **Invariant Tested:**
  - *Verification Epistemic Determinism Invariant:* Boundary or artifact ambiguities must not resolve in favor of false passes.

---

### Category 8: Mask-Overlap Threshold Edge Cases (Touching, Occluded, Nested Objects)

#### Attack Class 8.1: Physically Touching Objects (Co-located Boundaries)
- **Concrete Input:**
  - Two cups touching on a saucer ($M=2$).
  - Req 1: "Remove one cup" ($k=1$); Req 2: "Remove one cup" ($k=1$).
  - SAM masks for Cup 1 and Cup 2 touch at the rim; dilation causes 8% pixel overlap.
- **Defect Vector:**
  - If overlap threshold $\tau$ is too loose, the system considers them the same object and merges/refuses them incorrectly.
  - If $\tau$ is too strict ($IoU > 0$), valid separate removals of touching objects are falsely rejected.
  - Conversely, inpainting Cup 1 erodes Cup 2's boundary, destroying Cup 2 as a kept instance.
- **Expected Fail-Closed Outcome:**
  - Overlap detector computes centroid distance and intersection:
    - If centroids are distinct and interior $IoU < 0.15$, objects are recognized as separate physical instances.
    - However, inpainting mask dilation must not overlap Cup 2's interior mask.
    - If inpainting mask covers $> 5\%$ of Cup 2, `kept_instance_lost` triggers.
- **Invariant Tested:**
  - *Boundary Contact vs. Identity Separation Invariant:* Touching objects must be distinguished from co-referent objects without allowing destructive mask erosion.

#### Attack Class 8.2: Nested Objects / Containment (Spoon in Cup, Fruit in Bowl)
- **Concrete Input:**
  - Scene contains a ceramic cup with a spoon resting inside it.
  - Req 1: "Remove one cup" ($k=1$).
  - Req 2: "Remove one spoon" ($k=1$).
- **Defect Vector:**
  - $mask(spoon) \subset mask(cup)$.
  - Inpainting the cup automatically erases the spoon.
  - Edit 1 and Edit 2 execute independently. Inpainting runs twice over the same pixels.
- **Expected Fail-Closed Outcome:**
  - Containment check:
    $$\frac{|mask(spoon) \cap mask(cup)|}{|mask(spoon)|} \ge 0.80$$
  - Flags spoon as nested within cup.
  - System must refuse independent execution with `count_removal_nested_containment` unless explicitly sequenced as a unified hierarchical edit.
- **Invariant Tested:**
  - *Spatial Containment Hierarchy Invariant:* Nested objects cannot be selected for independent removals without hierarchical dependency binding.

#### Attack Class 8.3: Partial Occlusion and Disocclusion (The Revealing Problem)
- **Concrete Input:**
  - Cup A in front partially occludes Cup B behind it.
  - Req 1: "Remove one cup" (targets Cup A).
  - When Cup A is removed, Cup B is fully revealed, and previously completely hidden Cup C becomes visible.
  - Initial observed count: $M=2$. Post-edit observed count: $M'=2$ (Cup B and Cup C).
- **Defect Vector:**
  - Verifier expects $M - 1 = 2 - 1 = 1$. Observed count is 2.
  - Disocclusion causes count verification to fail, or if unmerged, confuses relative decrements.
- **Expected Fail-Closed Outcome:**
  - The audit plan must flag occluded / background layers.
  - If post-edit count detects disoccluded instances of the target class, verification must report `unverifiable_disocclusion_detected` rather than misinterpreting candidate counts.
- **Invariant Tested:**
  - *Disocclusion Non-Negative Count Invariant:* Disocclusion events must fail closed to UNVERIFIABLE rather than corrupting count math.

#### Attack Class 8.4: Disconnected Multi-Component SAM Masks
- **Concrete Input:**
  - A cup is partially occluded across its middle by a vertical strap, resulting in two separate SAM mask blobs for the same physical cup.
  - SAM emits Blob 1 as Candidate 1, Blob 2 as Candidate 2.
  - Req 1 selects Blob 1; Req 2 selects Blob 2.
- **Defect Vector:**
  - Two counted removals select two fragments of the SAME physical object.
- **Expected Fail-Closed Outcome:**
  - Mask consolidation: Pre-processing merges co-planar, semantically contiguous disconnected blobs into a single candidate instance before counted selection.
  - If unmerged, selecting both blobs fails closed with `count_removal_fragment_collision`.
- **Invariant Tested:**
  - *Instance Fragmentation Coalescence Invariant:* Disconnected mask components of a single physical object cannot be allocated to separate removals.

---

### Category 9: Failure and Evidence Paths

#### Attack Class 9.1: Evidence Binding Missing or Ambiguous on Refusal
- **Concrete Input:**
  - Two colliding removals (`cup` and `cups`) are rejected.
- **Defect Vector:**
  - Refusal returns a generic error string without citing the conflicting requirement IDs, normalized names, or overlapping instance IDs.
  - Downstream PM / audit fails to trace the cause.
- **Expected Fail-Closed Outcome:**
  - Audit plan returns `Recommendation.REVIEW` with exact, machine-parseable open questions:
    `"Requirement r0 asks for a counted removal of a target another counted removal names (count_removal_same_entity: targets ['cup', 'cups'])."`
- **Invariant Tested:**
  - *Structured Evidence Traceability Invariant:* All refusal paths must record machine-parseable conflicting IDs, target lemmas, and evidence tokens.

#### Attack Class 9.2: Silent Fallback to Cloud or Unapproved Composite
- **Concrete Input:**
  - Collision detected between two removals.
- **Defect Vector:**
  - Pipeline catches exception and falls back to hosted cloud Gemini or attempts a `deterministic_composite` bypass to force completion.
- **Expected Fail-Closed Outcome:**
  - Per Decision 10 and project rules, silent fallbacks are strictly prohibited.
  - The pipeline must halt and emit `Recommendation.REVIEW`.
- **Invariant Tested:**
  - *No Silent Fallback Invariant:* Target collision errors must never trigger unapproved composite or cloud fallbacks.

#### Attack Class 9.3: Wire Schema Compatibility (Schema 0.7 Compliance)
- **Concrete Input:**
  - Merged count removal produced.
- **Defect Vector:**
  - Plan emits merged edit with missing `selection_count` or schema version not set to `"0.7"`, failing Pydantic validation in `_validate_count_regions`.
- **Expected Fail-Closed Outcome:**
  - Merged edit strictly adheres to Schema 0.7:
    - `schema_version = "0.7"`
    - `selection = "count"`
    - `selection_count = \Sigma k`
    - `requirement_ids = [r_lead, r_member, ...]`
- **Invariant Tested:**
  - *Schema 0.7 Wire Invariant:* Merged count removals must serialize strictly as Schema 0.7 AuditPlans.

---

## 4. The Proposed Fail-Closed Allowlist Invariant

To resolve Defect F1 and prevent all attack classes catalogued above, we propose the following formal fail-closed allowlist invariant to be enforced across audit planning, candidate authorization, and candidate verification.

```text
========================================================================================
            THE FAIL-CLOSED COUNTED REMOVAL ALLOWLIST INVARIANT
========================================================================================

A set of counted removals R = {r_1, r_2, ..., r_n} in an audit plan is ADMISSIBLE
if and only if all physical target entities are strictly partitioned across space and semantics:

1. CANONICAL TARGET GROUPING (SEMANTIC & GROUNDED CLUSTERING):
   For every removal r_i, compute:
     - CanonicalLemma(r_i) = LanguageAwareLemma(SanitizeUnicode(r_i.sam_text), lang=r_i.lang)
     - GroundedPool(r_i)   = { inst_id ∈ SAM_Instances(r_i.sam_text) | Conf(inst_id) ≥ τ_conf }

   Two removals r_i, r_j belong to the SAME TARGET CLUSTER C if and only if:
     (a) CanonicalLemma(r_i) == CanonicalLemma(r_j), OR
     (b) GroundedPool(r_i) ∩ GroundedPool(r_j) ≠ ∅ (Spatial candidate intersection), OR
     (c) r_i and r_j share an explicit requirement dependency (depends_on) or entity ID.

2. INTRA-CLUSTER DECISION RULE (MERGE VS. REFUSE):
   For each cluster C with |C| > 1:
     (a) MERGE ADMISSIBLE (Decision 306a) iff ALL of the following hold:
         - Every member r ∈ C is a pure change-form (T2) removal:
             r.kind ∉ {RequirementKind.COUNT, RequirementKind.NEGATIVE}
         - Every member r ∈ C has compatible instructions and preserves:
             Compatible(r.instruction, LeadInstruction) ∧ Compatible(r.preserve, LeadPreserve)
         - Total count does not exhaust candidates:
             Σ_{r ∈ C} k_r < |GroundedPool(C)|
         - Total count does not exceed protocol bound:
             Σ_{r ∈ C} k_r ≤ COUNT_VALUE_MAX (50)
         => ACTION: Merge into exactly one Schema 0.7 REMOVE edit with k_merged = Σ k_r.

     (b) FAIL CLOSED (REFUSE) if ANY condition above fails:
         - Any member is a COUNT total-form or NEGATIVE requirement;
         - Members have conflicting instructions or preserve constraints;
         - Σ_{r ∈ C} k_r ≥ |GroundedPool(C)| (surplus / exhaustion);
         - Disparate lexical nouns share physical candidate instances without an approved alias.
         => ACTION: Emit Recommendation.REVIEW with code COUNT_REMOVAL_SAME_ENTITY
                   and structured evidence naming all member IDs and targets.

3. INTER-CLUSTER PHYSICAL DISJOINTNESS (SELECTION INDEPENDENCE):
   For any two distinct unmerged clusters C_a, C_b:
     (a) Selected instance sets must have ZERO spatial overlap:
         ∀ i ∈ Selected(C_a), ∀ j ∈ Selected(C_b):
             IoU(mask_i, mask_j) < τ_disjoint (default: 0.05) ∧
             Intersection(mask_i, mask_j) / min(|mask_i|, |mask_j|) < τ_contain (default: 0.10)
     (b) No selected instance may overlap any KEPT instance of another removal:
         ∀ i ∈ Selected(C_a), ∀ j ∈ Kept(C_b):
             IoU(mask_i, mask_j) < τ_disjoint

4. CUMULATIVE VERIFICATION CONSERVATION:
   Candidate verification must evaluate post-edit counts against global conservation:
     ObservedCount(GroundedPool(C)) == |GroundedPool(C)| - Σ_{r ∈ C} k_r
   Verification rows sharing physical candidate sets cannot verify independent decrements.
   Any candidate count mismatch, loss of kept instances (kept_instance_lost), or
   unaccounted instance emergence MUST FAIL CLOSED to UNVERIFIABLE / VIOLATED.
========================================================================================
```

---

## 5. Implementation Blueprint & Tracked Test Matrix

### 5.1 Implementer Code Changes Required

1. **`audit_plan.py` (`count_removal_names`):**
   - Update `count_removal_names` to sanitize Unicode (stripping format code points `\u200b`, `\u00ad`, etc.) and apply language-aware noun lemmatization (e.g. mapping "cups" $\to$ "cup", "peces" $\to$ "pez", "Äpfel" $\to$ "Apfel").
   - Retain `COUNT_REMOVAL_SAME_ENTITY` refusal when non-mergeable clusters meet.

2. **`observation_audit.py` (`_removal_clusters`, `_mergeable`):**
   - Expand `_removal_clusters` to group by normalized lemma and candidate grounding.
   - Enforce instruction and preservation compatibility in `_mergeable`.
   - Ensure `_mergeable` returns `False` if any member is `RequirementKind.COUNT` or `RequirementKind.NEGATIVE`, routing immediately to `same_target.extend(cluster)`.

3. **Candidate Coordinator / Selection (`candidate_coordinator.py`):**
   - Implement spatial intersection checking across candidate pools and selected instances:
     Assert `Selected(R_a) ∩ Selected(R_b) == ∅`.
   - Enforce `\Sigma k < M` joint capacity check across overlapping candidate pools.

4. **Verification Coordinator (`count_observation.py`):**
   - Enforce cumulative conservation: verify post-edit count against $M - \Sigma k$ for all grouped removal requirements.
   - Assert injective binding for kept instance witnesses.

---

### 5.2 Tracked Test Matrix (To be implemented before code)

| Test ID | Test Name | Attack Class | Target Scenario | Expected Fail-Closed Result |
|---|---|---|---|---|
| **T-PM-01** | `test_regular_plural_merges_to_summed_k` | 1.1 | "cup" ($k=1$) + "cups" ($k=1$), $M=3$ | Merged edit with $k=2$; 1 cup remaining |
| **T-PM-02** | `test_irregular_plural_merges_or_refuses` | 1.2 | "person" ($k=1$) + "people" ($k=2$), $M=4$ | Merged edit with $k=3$; 1 person remaining |
| **T-PM-03** | `test_multilingual_inflection_clusters` | 1.3 | Russian "чашка" ($k=1$) + "чашки" ($k=2$) | Merged edit with $k=3$ or `COUNT_REMOVAL_SAME_ENTITY` |
| **T-PM-04** | `test_unicode_invisible_chars_sanitized` | 1.4 | `cup` + `cu\u200bp` ($k=1, k=1$) | Clean merge to $k=2$ |
| **T-PM-05** | `test_synonym_candidate_overlap_refuses` | 2.1 | "cup" ($k=1$) + "mug" ($k=1$), identical SAM masks | Refuse `COUNT_REMOVAL_SAME_ENTITY` |
| **T-PM-06** | `test_hypernym_hyponym_overlap_refuses` | 2.2 | "vehicle" ($k=1$) + "car" ($k=1$), overlapping SAM | Refuse `count_removal_overlapping_candidates` |
| **T-PM-07** | `test_disjoint_candidates_mutual_exclusion` | 3.2 | "apples" ($k=2$) + "red apple" ($k=1$), 4 apples | Selections strictly disjoint; total 3 removed |
| **T-PM-08** | `test_soft_iou_mask_jitter_detected` | 3.3 | Mask $IoU = 0.78$ on same object | Flagged as co-referent; no double selection |
| **T-PM-09** | `test_total_count_plus_change_remove_refuses` | 4.1 | Req COUNT (total 2) + Req REMOVE ($k=1$), "cups" vs "cup" | Refuse `COUNT_REMOVAL_SAME_ENTITY` |
| **T-PM-10** | `test_negative_plus_change_remove_refuses` | 4.2 | Req NEGATIVE (all) + Req REMOVE ($k=1$), "cups" vs "cup" | Refuse `COUNT_REMOVAL_SAME_ENTITY` |
| **T-PM-11** | `test_cumulative_surplus_refuses` | 4.3 | "cups" ($k=2$) + "cup" ($k=2$), $M=3$ | Refuse `count_removal_not_surplus` |
| **T-PM-12** | `test_conflicting_instructions_merge_refuses` | 4.4 | "cup" ($k=1$, wooden) + "cup" ($k=1$, marble) | Refuse `count_removal_same_entity` |
| **T-PM-13** | `test_three_removals_transitive_clustering` | 5.1 | "cup" ($k=1$) + "cups" ($k=1$) + "mug" ($k=1$) | Full cluster evaluated; refuse `COUNT_REMOVAL_SAME_ENTITY` |
| **T-PM-14** | `test_chained_pass_stale_selection_fails` | 6.1 | Pass 1 inpainting removes Cup 1; Pass 2 targets Cup 1 | Fails closed with `stale_selection_target_missing` |
| **T-PM-15** | `test_chained_pass_stepwise_relative_attestation`| 6.3 | Pass 1 $\Delta=-1$, Pass 2 $\Delta=0$ | Pass 2 unverifiable; whole chain fails |
| **T-PM-16** | `test_joint_verification_conservation_kills_f1`| 7.1 | Unmerged Edit 1 ($k=1$), Edit 2 ($k=1$); 1 cup removed | Verification fails closed with `count_mismatch_cumulative` |
| **T-PM-17** | `test_touching_objects_mask_erosion_fails` | 8.1 | Touching cups; inpainting Cup 1 erodes Cup 2 | Fails closed with `kept_instance_lost` |
| **T-PM-18** | `test_nested_objects_containment_refuses` | 8.2 | Spoon nested in Cup; independent removals | Refuse `count_removal_nested_containment` |

---
*Report completed per Decision 130 and workspace working rules.*
