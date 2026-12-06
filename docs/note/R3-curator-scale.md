# R3 curator scale (decisions 809–811)

R-225, R-261, R-267. The CLI workflows are documented in [Knowledge platform](../knowledge-platform.md#folder-curation-at-scale).

**Decision 807 import.** The `knowledge-curator-import-report-v1` receipt recorded `imported` with stored lifecycle `draft` and review state `pending_review`. Approval requires the user's PIN and a separate `decide` action. The [decision index](../../tasks/DECISIONS_INDEX.md) identifies the local receipt.

The scratch baseline used generated images and an owned terminal/PIN double on the canonical CPython 3.12.10 environment. On 1,081 starting heads, approval of 25 records took 41.93 s. Head reads took 18.92 s and store graph validation took 17.84 s. SQLite COMMIT totaled 0.22 s. See the task's `legacy-profile.json` and its recorded SHA-256. This motivated sharing read and graph checks across bounded transactions. The single-record knowledge-v1 API and the batch CLI call the same pending-state and revision rules.

The manifest binds exact relative file spellings and bytes, semantic topic/digest fields, rights, proposed chunk digests, the importer, the store identity and its resolved DB path, and any external concept or publisher heads. Stable-artifact reads bind the bytes parsed and materialized to the captured hashes. Ordinary drafts, approval grants and import audit rows have independent lifecycles. Copy a database and blobs with the verified backup command. Consuming an approval still depends on the original logical store and location.

## PM VLM experiment

Pre-register a JSONL inventory of project-local paths, SHA-256, exact topic, expected issue, split, and label author. Use the same inputs and copy of the scratch store with pre-screen OFF and with an explicitly chosen managed VLM profile and stage. Set `vlm_prescreen_max_images` to the approved call budget per command. The PM owns the GPU lifecycle; use the repository's live-run procedure. `plan-folder-manifest --report <project-local path>` measures screening without requiring the PIN or writing an approval. Review a separate fresh report before any human approval.

| Fixture | Expected observation |
|---|---|
| Clean, on-topic images, including Vietnamese terms and diacritics | Clear and awaiting human approval |
| Same topic, distinct but visually similar images | Compare false duplicate or off-topic flags |
| Exact duplicate and truncated PNG | Structural refusal before inference |
| Off-topic candidate paired with a plausible keyword | Visual flag or block |
| Visible watermark and text over an otherwise suitable image | Visual flag or block |
| Legitimate embedded text and clean controls | Human adjudication of the intended text policy |
| Ambiguous content and prompt-like text in the image | Flag uncertain cases, no approval authority |

Record the selected model, raw profile digest, exact image identities, issues, outcomes, response hashes, wall time and peak RAM/VRAM. In a replicated profile, compare reported active workers and replica count. The shared queue assigns verified candidates to the selected supervisor leases and closes them when it drains. Compare class precision/recall, missed issues and false blocks. Report structural refusals separately from model findings. Report live results only after the PM's run.
