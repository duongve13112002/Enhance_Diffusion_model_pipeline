> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Sprint 6 Catalog Acquisition Pilot

> [!IMPORTANT]
> The user confirmed that 400 means curator-facing catalog reference items, not supporting graph nodes. This pilot collects source-bound candidates only; it does not import, activate, index, transmit or grant rights to content or imagery.

## Task brief

- **Task name:** S6-Catalog-Pilot official-source candidate acquisition.
- **Responsible role:** BA / curator research.
- **Task difficulty and assigned model:** Medium; GPT-6 Luna.
- **Reasoning effort and reason:** Medium; multilingual source/currentness/rights screening and duplicate avoidance require care, while this slice has no runtime code or live provider.
- **Objective:** Create a reviewable first batch of 40-60 non-dummy catalog-item candidates across police/army/navy uniform variants, Hanoi/other Vietnamese landmarks and diverse foods/foodways. Establish a repeatable, rights-safe collection procedure for scaling toward 400.
- **Current status:** Sprint 6 `TESTING`; current local corpus has zero records. [The prior inventory](S6_CORPUS_SOURCE_INVENTORY_TASK.md) identifies official source families but no item manifest. The user confirmed the item-counting unit and authorized the team to collect from internet sources on 2026-09-23.
- **What was already done:** Versioned knowledge schema/import/store/API and curator SPA exist; managed Qwen embedding live qualification v9 passes. No candidate has yet been imported or curator-activated.
- **Scope and affected files:** Read the prior inventory, `docs/knowledge-platform.md`, current knowledge/import contract and relevant plan. Browse primary official pages and source terms/currentness. Write a project-local ignored candidate manifest under `data/knowledge/candidates/` and a concise tracked research/collection note under `docs/note/`, updating `docs/note/README.md`. Do not edit runtime/configuration or download page HTML/images/archives in this pilot. The PM will review the manifest format and item count before bulk scaling.
- **Expected output:** 40-60 distinct catalog-item candidates, not synthetic assertions or duplicate page titles. Each row has a stable draft item ID, domain/subtype, canonical identity and parent where known, exact primary URL/selector/publisher, access date, bounded paraphrased facts with applicability/currentness, source-document version/decision reference, rights status separately for metadata/text/image/index/editor/cloud and explicit unknowns, proposed concept/assertion/edge mapping and curator questions. Report counts by domain/subtype and rejected/uncertain candidates separately. Include a repeatable source-list/robots/terms/dedup/validation procedure; no fixed final 400-category quota yet.
- **Acceptance criteria:** Direct primary sources support every nontrivial fact; no copied substantial text, unsupported uniform rank/season symbolism, photo-derived inference, flattened complex landmarks or universalized food recipe. A public page never implies image/cloud rights. Exact selectors permit curator rechecking. All candidates remain `draft/needs_review` and are excluded from active retrieval/editor/cloud. A reproducible duplicate check distinguishes catalog items from supporting graph nodes. The user can review the first batch before scaling.
- **Constraints and security cautions:** No `.secrets`, credentials, model/GPU/paid calls, private images, arbitrary high-rate spidering, robots/terms bypass, external temp/cache or downloads. Use only allowed internet browsing and project-local ignored storage. Do not fetch third-party linked assets without a separate rights decision. Keep repo documentation English; preserve Vietnamese names/data accurately.
- **What must not be repeated:** Do not relabel test fixtures as corpus, infer reuse rights from official status, import or activate an unreviewed item, invent category quotas, run Qwen embedding v9 or R1 tests, or reread unrelated project history.

### Configuration impact

None: this is source research and draft-data preparation only. Any later crawler, importer, download policy or runtime index change needs a separate task with validated source/allowlist/rate/size/path/deadline/cache/rights configuration and row-by-row audit.

## Completion report

- **Work completed:** Read the source inventory, knowledge platform/import contract, N014 and note index. Performed targeted web search/direct inspection of official Government, legal database, Hanoi heritage, UNESCO and Department of Cultural Heritage pages. Created an ignored project-local JSONL candidate manifest and indexed research note. No page/image downloads, import, activation, runtime edit, credential access, model/GPU or paid call occurred.
- **Result and evidence:** `data/knowledge/candidates/s6-catalog-pilot-2026-09-23.jsonl` contains 53 syntactically valid JSONL rows: 10 uniform, 33 landmark/place, 10 food/foodway. Candidate IDs and canonical names are unique. One Hoàn Kiếm “Turtle Tower island/islet” row is explicitly high duplicate risk, so report 52 provisionally distinct plus one uncertain candidate, not 53 confirmed unique. Every row remains `draft`/`needs_review`. Detailed URLs/selectors, bounded paraphrases, source versions/applicability and action-specific rights questions are documented in [N017](../docs/note/N017-s6-catalog-candidate-pilot.md).
- **Important changes and reasons:** Added a source-bound candidate queue without downloading copyrighted source media. The first batch demonstrates that 40–60 research candidates can be collected from official primary pages while preserving non-active status and rights uncertainty. Updated the research-note index.
- **Problems, risks and remaining work:** The import contract requires a local source asset linked from `SourceDocument`; these URL/selector rows are not import-ready. A lawful source-capture/asset path and rights for each action must be established before import/index/display/editor/cloud. Uniform records have elevated currentness risk: Decree 160/2007 is amended, and Army/Navy facts need exact consolidated-text selectors. Curator should resolve the likely Hoàn Kiếm duplicate and verify identities/local names before scaling to 400. No category quotas are recommended from this uneven convenience sample.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime operational value changes | Not applicable: draft research only | Review source/rights evidence | Not applicable | Not applicable | Not applicable |

## Handoff

- **Current status:** First research batch prepared; full 400-item corpus remains open.
- **What was already done:** User-confirmed counting unit, official-source inventory, 53-row ignored candidate manifest and indexed N017 note; previous local store inspection found 0 real records.
- **What the next agent must do:** Curator-review the 52 provisionally distinct rows, adjudicate one duplicate-risk row, resolve the source-asset import blocker and verify current uniform texts/foodway locality before attempting an import; then continue toward 400.
- **What must not be repeated:** No raw image/page downloads, importer activation, synthetic items, public-page license assumptions or production coverage claims.
