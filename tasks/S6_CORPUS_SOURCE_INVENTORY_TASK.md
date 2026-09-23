# Sprint 6 Corpus Source Inventory and Rights Gate

## Task brief

- **Task name:** S6-Corpus-Inventory source and rights feasibility for the 400-record pilot.
- **Responsible role:** BA / curator research.
- **Task difficulty and assigned model:** Medium; GPT-6 Luna.
- **Reasoning effort and reason:** Medium; multilingual official-source discovery and rights/provenance screening need careful but bounded review, not a hard runtime redesign.
- **Objective:** Inventory the current local pilot corpus/review states and propose a source-bound path to 400 non-dummy records across Vietnamese police/army/navy uniforms, Hanoi and other landmarks, and varied foods. Distinguish metadata facts from image-asset reuse rights.
- **Current status:** Sprint 6 remains `TESTING`; managed embedding v9 is qualified, but the 400-record reviewed corpus and quality benchmark are open. R1 editor-route baseline is in fresh CI. No corpus item becomes active without human curator review.
- **What was already done:** Immutable knowledge store, rights/provenance schema, retrieval, curator SPA and source import/API exist. The user approved exactly 400 pilot records but no per-category quota; do not invent balance or mark downloaded records active.
- **Scope and affected files:** Read-only inspect `tasks/PROJECT_CONTEXT.md`, Sprint 6 sections of `tasks/IMPLEMENTATION_PLAN.md`, knowledge schema/import examples, current corpus manifests and research-note index. Research authoritative sources and their terms via primary websites; return a concise source matrix and gaps in this brief. Do not bulk download, import, activate, edit runtime or open private data.
- **Expected output:** Current record count by type/review state, a proposed evidence-based category split totaling 400 only if source availability supports it, official candidate sources with exact URLs/attribution/usage-right status and currentness needs, import-field mapping, human-review queue and poison/rights edge cases. Separate facts from images and mark unknown rights as `needs_review`.
- **Acceptance criteria:** No fake records, no inference from source imagery alone, no active status without curator approval, no unauthorized asset copying. At least one primary candidate source per domain is independently verified where available; uncertainty and inaccessible terms are explicit. Handoff fits one page plus source table; no long generic report.
- **Constraints and security cautions:** English repo notes; no `.secrets`, private images, model/GPU/paid service, global cache or arbitrary file writes. Browse official sources for current facts and license terms. Cite direct URLs and access date; never assume public visibility grants reuse rights.
- **What must not be repeated:** Qwen embedding v9, R1 code/CI, full knowledge test suite or earlier superseded 300–800/two-domain corpus proposal.

### Configuration impact

None: read-only inventory/research. If later import work changes corpus paths, batch/resource/rights settings, it requires a separate pre-edit Configuration impact and row-by-row audit.

## Completion report

- **Work completed:** Pending.
- **Result and evidence:** Pending.
- **Important changes and reasons:** Pending.
- **Problems, risks and remaining work:** Pending.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No operational value changed by read-only inventory | Not applicable | No runtime/profile edit | Not applicable | Not applicable | Read-only |

## Handoff

- **Current status:** Inventory pending.
- **What was already done:** User-approved scope and existing platform are recorded.
- **What the next agent must do:** Inspect current corpus and authoritative sources, document feasibility/rights and return concise handoff.
- **What must not be repeated:** No import/activation, model or R1 gate work.
