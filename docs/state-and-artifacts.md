# State, Replay, Caches and Artifacts

## Per-run artifacts

```text
request.json                 original intent, policy and registry IDs
source_original.*            original source bytes
source.png                   canonical source
retrieved_records.json       candidates, revisions and applicability
requirements.json            frozen requirement ledger
plan.json                    proposed and validated plan revisions
sam3_instances/              real instance masks, boxes and scores
region_manifest.json         producer, assignment and coordinate mapping
edit_mask.png                allowed-support union
mask_preview.png             diagnostics only
editor_request.json          redacted metadata and prompt revision
candidate_raw.*              provider-returned bytes when available
candidate.png                decoded result without hidden compositing
pixel_diagnostics.json       same-geometry metrics or unavailable reason
verification.json            checks and evidence
result.png                   only a justified no-op or accepted candidate
manifest.json                status, timings, versions and evidence modes
```

These are intended deliverables, not existing output from this handoff. Do not create fake result files for unexecuted stages or overwrite runs silently. Preserve run ID, stage ID and plan revisions.

## Replay and cache invalidation

Replaying a reviewed plan may call the editor live, but the manifest must still label the planner as replayed. Manual corrections are not autonomous model success.

Cache keys include canonical pixels/preprocessing, original prompt, selections, reference bytes/revisions, policy, prompt templates, model/runtime/processor revisions, precision, geometry, relevant seed/settings and effective execution parameters. Source edits, reference changes and new plan/support invalidate dependent masks and approvals. Filenames are insufficient.

Keep model/download caches project-local by default. In multi-worker execution, use atomic writes and ownership checks so independent workers cannot promote conflicting artifacts. Do not include API keys or unnecessary image base64 in public logs.

## Project-level tracking

Research evidence is indexed under [docs/note](note/README.md). Cross-cutting decisions and deviations go into [implementation-notes.md](../implementation-notes.md). Implementation progress belongs in [tasks/STATUS.md](../tasks/STATUS.md); actual test evidence uses [the report template](../tests/TEST_REPORT_TEMPLATE.md). Do not confuse these project documents with an individual inference run's manifest.
