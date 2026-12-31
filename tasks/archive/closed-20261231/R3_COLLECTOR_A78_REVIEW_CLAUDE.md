> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-E2E COLLECTOR a7+a8: first review (Claude Opus 5.5, effort high)

Scope: `git diff f7afa38 4bb5925` (a7 `promote-agent-review`, per-concept binding, `generate_images.py` registry port; a8 `export-knowledge`, `knowledge_export.py`). Reviewer did not write this code. Read only, except this file.

## Verdict: PASS

No P0-P2 finding. Six P3 findings and one coverage gap (surviving mutant) below. None blocks the import (decision 238d). F1 is the main point for the quality target: the 39 references can be retrieved by contract, but nobody has measured whether they clear the dense threshold.

## Findings

| Id | Sev | File:line | Steps | Observed vs expected | Minimal fix | Evidence | Bug class and sibling sweep |
|---|---|---|---|---|---|---|---|
| F1 | P3 (quality risk, not measured) | `scripts/r3_e2e/knowledge_export.py:131-151, 218-226`; index side `src/image_correction/knowledge_index.py:590-607` | `.tmp/a78-review-claude/probe_real_package.py` on the real JSONL: `_project_snapshot` with a labelled stand-in snapshot, then measure each `searchable_text` | The embedded document is the whole canonical JSON (4,313-4,707 chars). 64-hex runs make up 28.6-31.2% of it; the concept label, queries and assertion value make up 1.4-2.3%. Most of the hex comes from exporter choices: digest-bearing ids (`asset-<64hex>`, `rights-`, `applicability-`, `transfer-`, `source-`, `activity-`, `assertion-<64hex>-<concept>`) plus 2-3 file hashes and paths in the provenance `method`. Expected: the semantic text should dominate the dense input, because `auto_bundle.min_dense_cosine` (0.75, provisional) is a raw-cosine gate and the auto route leaves target identity unconstrained (`knowledge_auto_bundles.py:950-954`). | (a) Exporter: use short ids, e.g. a 16-hex digest prefix, refused on collision (the asset `sha256` field keeps the full digest). Shorten `method` to `agent_review by <label>; pm spot check yes; user decision 238a`; the file hashes are already bound in `review-records.json` and `approval.json`, and can also go in the export report. (b) Before claiming retrieval-backed quality, the PM measures raw cosine for the 11 concept queries against the imported index (R3-A4 calibration). (c) Separate index task: embed only the semantic fields, not the full JSON. | reasoned + measured composition (no embedding run, as the brief requires) | Retrieval-text pollution. Sweep: rights `attribution_duties` (URLs) and `rights_holder` also enter the text, which is required metadata. Source `title` = query, which helps retrieval. Concept `labels` = all configured queries, which is fine. |
| F2 | P3 (truthfulness) | `knowledge_export.py:88-92, 248`; task file a8 "PM decisions" item 5 | Read `knowledge_auto_bundles.py:111-114` (`AUTO_FACET_NAMES` = `_FACETS_BY_GATE` names) and `knowledge_index.py:186-194` | `depiction_context` is not a gate facet, so a request can never state it. The claim "a requirement that states it gets gate UNKNOWN" is therefore vacuous. Actual behaviour is still fail-closed: any stated gate facet (e.g. `season`) is missing on these records, so the gate is UNKNOWN and the entry is dropped (`dropped_gate_unknown`). | Reword the comment and decision 5 ("placeholder facet required by the contract; any stated gate facet is UNKNOWN"), or use real gate names (`jurisdiction`, `depiction_time`) with state `unknown`, which behaves the same. | reasoned (code path cited) | Doc-vs-contract claim. Sweep: README a8 bullets carry no facet claim. |
| F3 | P3 (truthfulness) | `knowledge_export.py:160-175, 286-289` | Real JSONL: the one overlay-approved image `5327ef5418e7…` (e2e-045, agent `needs_user`, `logo_or_trademark: null`) | Its knowledge `review.reviewed_by` and `assertion.reviewed_by` are `claude-haiku-5-5-agent-review`, but the user made the approval. Only the provenance `method` text says "user decision 238a". | When `ReviewRecord.reviewer == "user"`, use a configured `user_reviewer_id` (validated `REGISTRY_ID`, in the example YAML, with an override test). | reasoned + data | Identity labelling. Sweep: `asserted_by=curator_id` names the collector, which is acceptable as curator. Openverse publisher (F5). |
| F4 | P3 (provenance completeness) | `review_references.py:184-197` (`AgentProvenance`) | Compare `AgentImage` fields with `AgentProvenance` | The person and logo flags (`null` logo on the user-approved image) are kept only in `.tmp/haiku-review/verdicts-batch-*.json`. Neither the review record nor the knowledge records carry them, and `.tmp` is subject to decision-109 cleanup and archive moves, so the recorded paths go stale. Hashes still allow verification if the files are archived. | Add `identifiable_person` and `logo_or_trademark` to `AgentProvenance`. Archive the five verdict files, five batch files and the user-decision file under a durable ignored path (e.g. `data/private/r3-e2e/agent-review-inputs/`) before any `.tmp` cleanup. | reasoned | Evidence held in temp storage. Sweep: `quality_note` and `reason` are carried; overlay `haiku_reason` is carried as `reason`. |
| F5 | P3 (truthfulness) | `knowledge_export.py:318-326, 349-358`; example `publishers` | Real JSONL: the 4 `publisher-openverse` sources | `source_locator` is `commons.wikimedia.org/w/index.php?curid=…`. Openverse is the discovery API; the actual publisher is Wikimedia Commons. | Map the publisher from the source host (or the Openverse `provider` field) rather than the collector API id, or document that the publisher is the "discovery API". | data | Aggregator vs publisher. Sweep: wikimedia rows are correct. |
| F6 | P3 (wording) | `scripts/r3_e2e/README.md` a8 bullets; `knowledge_export.py:371, 399-400` | Read `write_package` | "Published atomically" is not true for the pair: two separate `replace` calls. If the second fails, the JSONL is new and the ZIP old, and the old report remains. The validator refuses that mixed pair (fail-closed). The README also says markup is refused in the licence URL and source URL, but `attribution_text` checks `<` only in the creator. | Reword to "each file replaced atomically; a mixed pair is refused by the validator". Fix the markup sentence. | reasoned | Doc-vs-code. |
| F7 | P3 (test coverage) | `review_references.py:885`; `tests/unit/test_r3_e2e_collector_a7.py:46-89` | Mutant m3: `concepts = batch[digest].concepts` for approved images too | **Survived** (110 passed on a7+a8). Every fixture uses batch concepts == `concepts_shown` == `{"e2e-0": ["Basenji"]}`, so the a7 core invariant (bind only the shown concepts) is never exercised at plan or promotion level. Current code is correct: real data shows one concept per image, and 5 id-level differences were bound by shown concept. | Add one test: batch row concepts `{"e2e-0": [q1, q2], "e2e-1": [q3]}` (manifest collected for both), shown `{"e2e-0": [q1]}`. Assert the record, outcome and exported assertions bind only `e2e-0`/`q1`. Also add it as a Hypothesis dimension. | reproduced (mutant) | Binding-subset class. Sweep: `concepts_bound` unit test covers the record side (m2 killed); exporter per-concept is covered by the Hypothesis test; the overlay-approved path uses the same line (also uncovered). |

Non-blocking notes (no wrong result): `pm_spot_check_prefixes` that match no image, or more than one, are accepted silently; consider refusing them. Every export is revision 1 with `revision_of: null`, so a second import of an extended set needs a revision path (one-shot today). `generate_images.py` does not consult `generation_pipeline.enabled`, which matches `AsyncImageGenerationClient.from_resolved`; the product switch governs the service, not this evaluation client. `RightsAction.STORE` is not granted although the store keeps the bytes; no runtime gate reads it.

## Rights and licences (judgement)

- Only the configured ids pass (`check_rights`, exact match); permissions contain exactly `index_text` and `use_as_editor_input`, verified on the real package (`any privacy restriction set: False`; all 39 rights records have the two grants). Licence id, creator (as `rights_holder`) and an attribution duty with licence URL and source URL are carried. Commercial use is left unknown, which is conservative.
- 3 CC0-1.0 records: "Estormiz; Own work" ×2 (Commons own work) and Nationaal Archief/Anefo (`proxy.handle.net` handle). CC0 is a public-domain dedication, so both grants are fine. The attribution duty is not legally required but harmless as a courtesy. **Accept.**
- CC BY-SA (28 images): ShareAlike obligations on any adaptation are not recorded. `create_derivative` and `publish_output` stay denied by omission, but no runtime gate reads them. Question for the user, not a defect: should published generations guided by BY-SA references carry SA attribution?

## Knowledge records against the real contracts

Measured on the real package: 39 documents project, all role `illustration`; status `user_approved`; domain `other`; lifecycle `active`.
- Retrievable for generation: yes. The auto route sets `TARGET_IDENTITY_MATCH` to PASS with `domain_unconstrained` (`knowledge_auto_bundles.py:950-954`). `illustration` is in `EDITOR_INPUT_ROLES` and `use_as_editor_input` is granted, so the entries reach the editor projection (`:857-863`). The index only rejects `unverified` or withdrawn assertions (`knowledge_index.py:479`). `authority_tier` is free text and no selector reads it. Retrieval still depends on F1 (threshold) and `auto_bundle.enabled: false` in `configs/dev.yaml` (PM setting).
- Truthfulness: `community_licensed`, `illustration` (SHOULD_GUIDE) and `other` are honest. `user_approved` is defensible under decisions 238d/238a (recorded as a PM decision pending user review). Exceptions: F3 (reviewer id), F5 (publisher), source `title` = approved query rather than the real file title (a deliberate way to keep web text out, but the field name overstates it).

## Coverage

| Dimension | Result |
|---|---|
| Correctness (a7 plan/promotion, a8 build/write) | Read in full; no wrong result found. F7 coverage gap. |
| Fail-closed binding | SHA recomputed from quarantine bytes (`:405-414`), `seen` checked, exact label and batch number, fixed file names (no `INVALID` read), sampled and unique across batches, the verdict set equals the batch set, overlay only on `needs_user`, flagged or null-flag or concept-less approvals downgraded, user approval of a concept-less image refused, existing records refused. m1 (null logo flag treated as clean) **killed**; m2 (empty query list bound) **killed**. |
| Per-concept binding | `concepts_bound` correct for both kinds; `cached_assets` uses it without sources (shown ⊆ requested + context hash). Exporter asserts one claim per shown concept (real data: 39 images, 11 concepts, one concept each). F7. |
| Rights and licences | See section; F5. |
| Contracts and retrievability | See section; F2, F3. |
| Retrieval quality | F1 (measured composition, cosine not measured). |
| Registry port | `selected_generator` refuses absent, unknown, disabled (`enabled` includes `mode == disabled`, `generation_registry.py:82-86`) and client-less slots. `resolve_count(1)` is the documented one-per-receipt literal. The plan-time refusal of a disabled default is documented. No regression found. |
| Configuration audit and literals | Rows match the code. Classes are correct (`GRANTED_ACTIONS` safety-bound; ids, predicate, selector, format protocol-bound). `UNKNOWN_FACET` is protocol-bound but its comment is wrong (F2). New settings: override and refusal tests present. F3 would add one setting. |
| Security and secrets | No secret access; paths through `project_path` with area checks; outputs outside the stores and distinct; ZIP has fixed names and no traversal (validator re-checks). |
| Lifecycle and cleanup | Staged `.part` files removed in `finally`; promotion lock around record write. F6 (pair not atomic, fail-closed). |
| Tests and Hypothesis | 125 passed (a7, a8, generator). Hypothesis properties in a7 (promotion decisions) and a8 (licence, rights and concept). Neither varies shown vs assigned concepts (F7). |
| Docs | README and task file are accurate apart from F2 and F6. |

## Checks run

| Check | Result |
|---|---|
| Import origin | `…/r3-e2e-collector/src/image_correction/__init__.py` |
| `pytest -n 2 tests/unit/test_r3_e2e_collector_a7.py tests/unit/test_r3_e2e_knowledge_export_a8.py tests/unit/test_r3_e2e_generator.py` (slot limiter, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, ANTHROPIC env removed, basetemp under `.tmp/a78-review-claude`) | **125 passed** in 16.26 s |
| Real-package probe (read-only; JSONL and `export-report.json` only, plus `.tmp/haiku-review` verdict JSON for flags; no image bytes) | 39 docs projected; composition numbers in F1 |
| Mutants on copied allowlisted trees (`src tests scripts configs prompts contracts`), a7+a8 tests, `-x -n 2` | m1 killed, m2 killed, m3 **survived** (F7) |

## Not run

- ruff and mypy: not run, because the brief allows them only on concrete suspicion and there was none.
- Embedding, index build, store import, retrieval, generation, GPU, network: not run (forbidden by the brief). F1 cosine is therefore unmeasured.
- Full and non-collector suites: not run (worktrees never run the full suite).

## Handoff

- **Current status:** review complete, verdict PASS, 7 P3 items (F1-F7).
- **What was already done:** full read of the delta; delta tests; real-package projection probe; 3 mutants.
- **What the next agent must do:** the PM triages F1-F7. Recommended before relying on retrieval quality: F1(a) + F1(b) measurement, F7 test, F4 archive of the `.tmp/haiku-review` inputs. F2, F3, F5 and F6 are wording or labels, fixable at integration.
- **What must not be repeated:** the delta tests and m1/m2 (killed); the composition probe (numbers above, script kept at `.tmp/a78-review-claude/probe_real_package.py`).
