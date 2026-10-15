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

These are the production artifact classes. Sprint 4 implements raw editor candidates, technical/visual evidence, correction results and create-only live/evaluation reports; a particular run contains only stages that actually executed. Do not create fake result files for unexecuted stages or overwrite runs silently. Preserve run ID, stage ID and plan revisions.

## Replay and cache invalidation

Replaying a reviewed plan may call the editor live, but the manifest must still label the planner as replayed. Manual corrections are not autonomous model success. Production replay keys include the job ID, so a terminal result cannot be reused across jobs. Imported evaluation evidence must also match application-owned expectations for evidence source, planner provider/model and reviewer identity; artifact self-claims do not grant review authority.

Cache keys include canonical pixels/preprocessing, original prompt, selections, reference bytes/revisions, policy, prompt templates, model/runtime/processor revisions, precision, geometry, relevant seed/settings and effective execution parameters. Source edits, reference changes and new plan/support invalidate dependent masks and approvals. Filenames are insufficient.

Keep model/download caches project-local by default. In multi-worker execution, use atomic writes and ownership checks so independent workers cannot promote conflicting artifacts. Do not include API keys or unnecessary image base64 in public logs.

Qwen planner schema failures are classified in memory. Ordinary planning evidence contains only response hashes and fixed parser/Pydantic categories with allowlisted field locations. The rejected raw-capture implementation, configuration and replay path were removed before live use; no private planner response artifact is produced. See [N021](note/N021-qwen-planner-private-failure-capture.md).

## Project-level tracking

Research evidence is indexed under [docs/note](note/README.md). Cross-cutting decisions and deviations go into [implementation-notes.md](../implementation-notes.md). Implementation progress belongs in [tasks/STATUS.md](../tasks/STATUS.md); actual test evidence uses [the report template](../tests/TEST_REPORT_TEMPLATE.md). Do not confuse these project documents with an individual inference run's manifest.

## Generation job store (R3)

SQLite store with immutable terminal rows, per-job durable documents (`request`, `plan`, `prompt`, `progress`, `cloud_generation`, verdict and disagreement records) and candidate bytes under `generation_pipeline.store.artifact_root`; the correction stage nests below `<job id>/correction`. Restart behaviour and the resume cause strings: [generation-pipeline.md](generation-pipeline.md).
