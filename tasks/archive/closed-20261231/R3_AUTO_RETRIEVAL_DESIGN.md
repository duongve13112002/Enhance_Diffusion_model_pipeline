> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 design: automatic reference retrieval and reference-aware editor prompts

- **Status:** PLANNING. This is a design proposal for user review; nothing here is approved until the user answers the open questions at the end. No code has been written.
- **Branch:** `r3-auto-retrieval-20261006` (base `4d572c9`).
- **Inputs:**
  - user decisions 155 and 156 (2026-10-06);
  - the code map [R3_AUTO_RETRIEVAL_CODEMAP.md](R3_AUTO_RETRIEVAL_CODEMAP.md);
  - research note [N058](../docs/note/N058-editor-reference-prompting.md);
  - R3-P (bounded-drift preservation, decisions 153, 154, 156), running on its own branch.

## 1. User requirements (decisions 155-156, verbatim meaning)

1. **Query source.** Queries come from the prompt (original or enhanced, caption form), option (a), not from a VLM caption of the generated image.
2. **Retrieval rules.** Retrieval runs automatically inside one correction request. Each keyword (object) takes its top-k images, but only images whose score passes a threshold. There is a per-keyword image limit and a total limit.
3. **Total limit.** It is per deployment: about 2 on the 8 GB dev machine and about 10 on a server once qualified. When the total is exceeded:
   - keep the highest scores with at least 1 image per keyword;
   - if even one per keyword does not fit, drop the lowest-scoring keywords;
   - record every dropped image.
4. **No match above threshold.** That keyword gets no reference edit and is not mentioned as a reference. Every other violation the VLM finds (count, colour, missing object…) is still corrected text-only, as today.
5. **Trigger (configurable).**
   - `on_vlm_mismatch` (default): edit toward the reference only when the VLM, comparing against the reference, judges a mismatch.
   - `always`: always edit toward the reference.
   - A comparison flow evaluates both modes.
6. **Prompt.** The editing prompt names which input image shows which object ("image X / image Y"), per editor convention. A no-reference prompt is also defined per editor.
7. **Scope of the convention.** It applies to the **current** editing pipeline too: every editor call that carries references, including curator bundles and explicit references, not only the future generation feature.
8. **Strategies.** Mixed preservation strategies are allowed in one ordered route chain (decision 156; handled in R3-P).

## 2. What exists and what is missing (from the code map)

**Exists:**
- the curated knowledge store (curator-approved, active records only are indexed);
- hybrid retrieval: FTS5 1/rank plus dense (cos + 1) / 2, weighted sum;
- per-requirement top-k (20 → 8 per requirement, 64 total);
- query-time gates: rights, target identity, facets, negation;
- frozen bundles with editor, cloud-editor and verifier projections;
- schema 0.6 bundle binding in correction;
- route reference limits bound to qualification evidence;
- the FLUX reference prompt, which already uses "image N".

**Missing:**
1. Correction never calls retrieval; planner `retrieval_requests` is hard-coded empty.
2. There is no score threshold, and the dense scale maps unrelated records to about 0.5.
3. Caps are not tied to a route's qualified reference limit, and there is no per-keyword or total allocation rule.
4. A bundle freezes one requirement at a time, and unresolved requirements make it NEEDS_REVIEW. There is no "no match" resolution.
5. There is no service identity for correction (curator only), no server-side bundle fetch, and no blob transfer of reference bytes over the protocol.
6. The identity and facet gates need an applicability context that the automatic flow does not build.
7. Editor prompts:
   - Qwen and Gemini use opaque `REFERENCE:<asset_id>` ids with no image index;
   - the FLUX reference prompt uses negative "Never take" wording;
   - no route sends what the reference shows.
8. The verifier projection is never used. The verifier only sees the editor references.
9. In `configs/dev.yaml` the correction order `[flux2-klein, sdxl]` has 0 references on both routes. Only Qwen 1536 (2 references, not in the order) and Gemini (0 qualified) accept references.

## 3. Proposed flow

```text
prompt (+ optional enhanced prompt as a retrieval hint only)
  -> requirement ledger (existing) -> reference keywords = ENTITY requirements
     plus their attribute text; the planner also extracts facet values stated in the prompt
  -> knowledge-v1 automatic retrieval (service identity, HTTPS + key off loopback)
     per keyword: score threshold, top-k, gates -> accepted candidates
  -> auto-freeze ONE multi-keyword bundle on the knowledge service, bound to the job
     ledger hash; per-keyword resolution: matched | no_match_above_threshold
  -> audit (Qwen3.5-2B) sees the source plus a bounded set of keyword references
     -> per keyword: matches | mismatch | absent
  -> plan: reference edits by trigger mode; text-only edits unchanged
  -> for each ordered route attempt: allocate references to THIS route's
     qualified cap (per-keyword >= 1, then by score); compile the route-specific
     prompt from the final sent list
  -> editor -> technical checks (R3-P preservation) -> visual verification with the
     verifier projection (reference identity check) -> result gate
```

### 3.1 Keywords and queries

- **Keyword unit.** One reference keyword per ENTITY requirement of the existing ledger. The prompt defines intent; an enhanced prompt may add retrieval text but never creates a requirement (architecture rule).
- **Query text.** The requirement's prompt span plus its attribute words, for example "Vietnamese traffic police summer uniform". It is not the JSON of the record. The knowledge side already embeds the query with the configured instruction.
- **Facets.** The planner extracts facet values stated in the prompt (jurisdiction, organization, role, season, era) into the applicability context. See open question Q1 for facets the prompt does not state.

### 3.2 Scoring, threshold and per-keyword top-k (knowledge service)

- **Threshold on raw cosine.** Add a threshold on the raw dense cosine, `min_dense_cosine`, and optionally `min_fused_score`. Rank by the fused score as today.
  - Why raw cosine: the (cos + 1) / 2 mapping and the 1/rank lexical score are not calibrated probabilities.
  - The threshold is bound to the embedding model identity and revision. A model change invalidates the calibration.
- **Top-k.** `per_keyword_max_references` sets the per-keyword k. It applies after the gates and the threshold.
- **Calibration.** Calibrate the threshold on the synthetic set (section 5) and record it in a note. The value lives in the profiles, never in source.
- **Gates.** Candidates that FAIL a gate are dropped. Candidates with an UNKNOWN gate are dropped too (fail-closed, see Q1), never turned into a job-wide NEEDS_REVIEW.

### 3.3 Automatic multi-keyword bundle (knowledge service)

- **New route.** A new versioned route under knowledge-v1 runs retrieval and freeze in one transaction.
  - **Caller:** a non-curator service identity scoped to `retrieve_and_freeze` and `read_bundle_blobs` only.
  - **Input:** the job ledger hash, the keywords, the applicability context and the allocation inputs.
  - **Output:** a frozen bundle.
- **Per-keyword resolution.** `matched` (with ranked accepted candidates) or `no_match_above_threshold`. Both count as resolved, so the bundle is READY. NEEDS_REVIEW is kept for real conflicts.
- **What the bundle binds:** snapshot id, embedding model identity, threshold-set digest, per-keyword k, the job ledger hash, and every candidate's score, gates and rights.
- **Bytes.** Correction fetches the bundle and the reference bytes by id over the protocol, checking sha256 against the bundle. There is no shared filesystem and no client-supplied bundle in this mode.
- **Rights.** Cloud projections still need `SEND_TO_CLOUD` and retention rights; the default stays deny.

### 3.4 Trigger modes and the audit

- **Audit inputs.** The audit receives the source plus at most `max_audit_reference_images` references: by default the top-1 per keyword, labelled with their keyword and index. It returns, per keyword: `matches`, `mismatch` or `absent`.
- **`on_vlm_mismatch` (default):**
  - `mismatch` → reference edit (replace or restyle toward the reference);
  - `absent` → reference add via the existing placement logic;
  - `matches` → no edit for that keyword (the no-op path).
- **`always`:** every matched keyword gets a reference edit, except where an equal or stricter text edit already covers it.
- **Budget.** Calls are bounded by the existing `max_extra_vlm_calls` budget. If the audit cannot fit the references on the 8 GB VLM, it splits per keyword within budget, or reports `unsupported` for the excess keywords. It never silently skips them.

### 3.5 Per-route allocation (correction)

For each ordered route attempt, `cap = min(policy.max_reference_images, the route's qualified max_reference_images, total_reference_limit)`. All three are profile settings. Allocation follows decision 156:

1. Take each keyword's top-1, sorted by score, descending.
2. If the keyword count exceeds the cap, keep the first `cap` keywords and record the others as `dropped_by_cap`.
3. Fill the remaining slots by score across the kept keywords' further candidates, at most `per_keyword_max_references` each.
4. Break ties by score, then record id.

The allocation is deterministic. A route with cap 0, such as the SDXL fallback, runs the keyword edits text-only and records `dropped_by_route_cap`. The prompt is recompiled for each route attempt.

### 3.6 Prompt compiler (applies to the current pipeline as well)

One deterministic compiler runs after allocation. It has a per-editor adapter and a per-endpoint `reference_tag_style`. Its rules follow N058 (documented where marked; the rest are assumptions to test):

1. The source is image 1. References are 2..N in the order the prompt mentions them. An index is never emitted for an unsent or dropped reference.
2. A reference is described by its index, the category noun (the curated record's display name), at most one discriminator when two references share a category, and how it must fit (placement, scale, lighting). Its appearance is not restated (Qwen's documented rule; an assumption for the other editors).
3. Objects without a reference are described in text only, with no index.
4. One positive preservation clause, such as "Keep everything else unchanged". FLUX gets no negative wording (documented: FLUX.2 has no negative prompts).
5. Per editor:

| Editor | No-reference template | With references |
|---|---|---|
| Qwen-Image-2.1 | "{operation}. Keep everything else in the image unchanged." (no tags) | `<image1>` canvas, `<imageN>` per reference; `reference_tag_style: qwen_angle` or `picture_n`, chosen per endpoint by a live A/B |
| FLUX.2 Klein | about 30-80 words: change, location, "Keep X unchanged" | "Edit image 1. Put the {noun} from image 2 {fit}…" with positive constraints |
| Gemini | Google's inpainting template | "take the {noun} from the second image and place it…"; interleaved labels with the same ordinals |
| SDXL | final-state caption of the masked region (existing); optional configured negative prompt | references are not supported (cap 0) |

- **Current pipeline changes:**
  - the Qwen V06 route and Gemini switch from `REFERENCE:<id>` to index naming;
  - the FLUX reference wording turns positive.
- **Requalification.** These modules are in evidence hash scopes, so the affected Images Edit and Gemini reports need requalification at merge.

### 3.7 Verification

The visual verifier receives the **verifier projection**, the reference images of the edited keywords. It checks:
- the target requirement;
- that the edited object matches its reference (a VLM identity judgement).

A failed identity judgement gives NEEDS_REVIEW, never PASSED. The R3-P preservation evidence class still applies.

## 4. Configuration impact (proposed, all profile-level, none hidden in source)

| Setting | Where | Notes |
|---|---|---|
| `knowledge.retrieval.min_dense_cosine`, optional `min_fused_score` | knowledge profile | bound to the embedding identity; calibrated |
| `knowledge.retrieval.per_keyword_max_references` | knowledge profile | the user's top-k |
| `knowledge.auto_bundle.*` (enabled, max keywords, max age) | knowledge profile | new route |
| service identity scope `correction_retrieval` and its key | knowledge plus correction profiles | HTTPS plus key off loopback |
| `correction.references.mode`: `off` / `auto` | correction profile | `off` keeps today's behaviour |
| `correction.references.trigger`: `on_vlm_mismatch` / `always` | correction profile | default `on_vlm_mismatch` |
| `correction.references.total_reference_limit` | per deployment profile | dev ≈ 2, H200 up to the qualified value |
| `correction.references.max_audit_reference_images` | correction profile | VLM budget on 8 GB |
| per-route `reference_tag_style` | each editor route | from a live A/B |
| optional SDXL `negative_prompt` | SDXL route | off by default |

## 5. Data, calibration and the comparison flow

- **Synthetic set.** The user approved a PM-built synthetic set on 2026-10-01. Generate reference objects with our own local generators (rights are clean), plus generated scenes with the objects present-correct, present-wrong or absent. Curate them as labelled test records under a test curator identity. Real data (the 400 records) replaces them later.
- **Calibration.** Score distributions for true and false keyword-record pairs set `min_dense_cosine` with a margin. Recorded in a note.
- **Comparison flow.** A WP8-style harness runs the same cases in `on_vlm_mismatch` and `always` modes. Cases:
  1. object already matches;
  2. object wrong;
  3. object absent;
  4. keyword with no match;
  5. over-cap;
  6. mixed text-only plus reference.

  **Metrics:** target pass (VLM), reference identity (see Q2), no-op correctness on case 1, preservation class (R3-P), editor calls and latency. Stronger-model verification is allowed only as labelled replay.
- **GPU validations** (separate approval and runs):
  - the Qwen `<imageN>` / "Picture N" / V06 A/B at N = 2;
  - the FLUX Klein reference count and positive wording;
  - then the comparison runs.

## 6. Work packages (proposal)

| WP | Scope | Risk | Proposed owner |
|---|---|---|---|
| A1 | Prompt compiler plus switching the current routes (Qwen, Gemini, FLUX wording) to index naming; CPU tests | medium-high (evidence hash scopes) | Opus 5.5, or Sol 6.1 after 2026-10-10 |
| A2 | Knowledge side: threshold, per-keyword k, auto multi-keyword bundle with resolutions, service identity, blob fetch | high (authorization, evidence) | Gemini pre-mortem → Opus 5.5 → two reviewers |
| A3 | Correction side: keywords and facets from the ledger, retrieval client, audit with references, trigger modes, per-route allocation, verifier projection | high | Gemini pre-mortem → Opus 5.5 → two reviewers |
| A4 | Synthetic set, calibration tooling, comparison harness | medium | Sonnet 5.5 |
| A5 | GPU: tag A/B, FLUX reference count, comparison runs | live | operator agent, one heavy model at a time |

**Order:** A1 can start now (independent of A2/A3). A4 data prep runs alongside A2. A3 follows A2. A5 runs after A1, then after A3. At most 4 agents at once; R3-P is already running.

## 7. Risks

- **The Qwen tag convention is unresolved** (`<imageN>` vs "Picture N"), and the WeeLLM template has not been inspected. Wrong tags could leave references unbound, as the current id text may already do (N058 R-1, R-2).
- **The threshold scale needs calibration.** The synthetic set may not represent the real 400-record corpus, so recalibrate when the real data arrives.
- **8 GB audit capacity.** The source plus references may not fit the Qwen3.5-2B context or VRAM, so capacity is bounded by `max_audit_reference_images`.
- **A wrong but above-threshold match** (a near-identical uniform from another unit) is mitigated by the facets, the VLM mismatch trigger, the verifier identity check and curator approval. It is not eliminated.
- **Reference bleeding** and background copying are community-reported. Prefer object crops with a plain background in curated records.
- **Evidence hash scopes.** A1 and A3 touch hash-scoped modules, so requalification is needed at the R3 merge.

## 8. User answers (decision 157, 2026-10-06)

- **Q1 facets:** a facet the prompt does not state is **unconstrained**. Any value is accepted and recorded as `facet_unconstrained`. A candidate is rejected only when the prompt states a facet and the record contradicts it.
- **Q2 identity metric:** VLM-judged first. An image-embedding metric (for example DINOv2) may come later as a separate decision.
- **Q3 dev routing:** qualify FLUX Klein references on dev (2-3 references at 1024) and keep the order `[flux2-klein, sdxl]`.
- **Q4:** start A1 now, in parallel with R3-P.
- **Design status:** the design above is approved as the R3 direction. Each work package still gets its own brief with Configuration impact.

## 9. Open questions for the user (answered, kept for the record)

- **Q1.** A facet the prompt does not state, for example the season of a uniform: should it be treated as unconstrained (any value accepted and recorded), or as unknown (the candidate is dropped)?
- **Q2.** The reference-identity metric for the comparison flow: VLM-judged only for now, or also add an image-embedding identity metric (for example DINOv2 as its own service, which needs a model download and its own profile)?
- **Q3.** Dev routing for references. The dev order `[flux2-klein, sdxl]` accepts 0 references. Options:
  - qualify FLUX Klein references on dev and keep the order;
  - put Qwen 1536 (2 references) first in the order;
  - keep dev text-only and test references only on the server.
- **Q4.** Start A1 now in parallel with R3-P, or after R3-P is accepted?
