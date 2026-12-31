# T22b store settings (decision 1196)

R-206, R-258, R-261. The configuration slice reserves five settings. Use the
[configuration specification](../../configs/README.md) to update a local YAML
profile before loading it. The batch key belongs to the shared selection model
used by generation and the correction catalogue.

| Question | Source | Finding |
|---|---|---|
| How do profiles omit inert fields from identities? | [Runtime settings](../../src/image_correction/config.py) at `02c6dc45` (embedding options and profile/identity projections) | Embedding options use value-based field exclusion. For required runtime store keys, the identity projection excludes nulls while profile dumps retain them for validation. |
| What does the serializer exclude? | Installed Pydantic 2.13.5, `fields.py:1234` and `main.py:427` | `exclude_if` applies to both Python and JSON model dumps. Required fields still fail validation when missing. |
| What binds the curator profile to a manifest? | [Manifest writer](../../src/image_correction/knowledge_curator_manifest.py) and [canonical JSON encoder](../../src/image_correction/knowledge_contracts.py) | The writer digests the validated model's canonical JSON, so the omitted null key leaves its binding intact. |

## Picture vectors and representatives

R-206, R-258, R-261. The S2 build accepts explicitly approved and active pictures
whose current rights grant image indexing and text indexing and whose rights class
permits both; without a text record the catalogue could not resolve the picture. It
checks the current raster bounds, consults a project-local cache, then refuses
before image dispatch if the number of misses exceeds the configured build cap.
Qwen3-VL and Mistral supply bound preprocessing evidence through service-info.
Only this cache needs that evidence; `knowledge.image_channel` also serves EmbeddingGemma 2.

Each concept first takes a picture from the smallest group of depicted concepts.
The first pick is closest to the centroid of its concept. Picks after that maximize
distance to the closest already-selected picture, taking fresh groups in order of
ascending concept count. Exact ties use record ID. A candidate at or above the
configured cosine threshold to any prior pick is ineligible. The snapshot seals
the picture membership, vector identity, selection policy and ordered representatives.
Concept-bound freezes carry the selected concept's assertion ID and selector.

With `knowledge.reference_selection` configured, Route A publishes
`concept-pool-v2` with ordered `representative_asset_ids` and the full
`asset_count`. The catalogue digest covers order, count and full membership.
The pool echoes the activated index ID. Freeze admission uses the published
representative allowlist, and full membership stays in the service. A concept
without representatives is excluded from the representative catalogue. A
representative that was withdrawn or lost its right after the build is left out
and the other pictures and concepts stay published. A representative the index
never held, or whose picture digest differs, prevents publication. Align both deployment
profiles before opting in. The generation-side selection stage needs the
configured client's request builder for fresh v2 requests. Stored v1 replies
remain readable. With `reference_selection: null`, the v1 wire and digest
formats are unchanged.

## Request-wide picture choice

The automatic freeze intersects the caller's snapshot-bound pool with the
picked concepts' representatives. It gives each wanted concept a picture
before adding extras. A shared picture uses one slot while each keyword keeps
its own assertion. The v5 reply records the picture order, matched names,
co-depicted names and any concept left without a picture. Its keyword score
uses cosine against the representative's indexed text vector, with the image
channel fusion when configured. The order can
favor clean pictures or choose pictures that cover more wanted concepts.
The optional `total_reference_limit` on a concept request binds the consumer's
image capacity to the frozen choice.

| Question | Source at S4 base `0c4e5eed` | Finding |
|---|---|---|
| Where do picture IDs, names and assertions come from? | [Index build](../../src/image_correction/knowledge_index.py) | Representatives use asset IDs. Per-role retrieval records retain joined subjects and assertions. |
| Which evidence survives resume? | [Automatic freeze](../../src/image_correction/knowledge_production.py) and [bundle contract](../../src/image_correction/knowledge_auto_bundles.py) | The service validates stored v4 or v5 bundles with their respective readers. Currentness checks the selected pictures at fresh freeze. |

| Question | Source | Finding |
|---|---|---|
| How much distance state is needed? | NumPy 2.5.3 `_core/einsumfunc.py`, pinned in `requirements.txt` | Binary64 row contractions without a matrix product compute one distance per eligible picture and use linear workspace. |
| Who owns model lifecycle? | `knowledge_production.py`, `embedding_server.py`, `managed_embeddings.py` | The knowledge build uses existing asynchronous admission and cancellation. The configured embedding service owns on-demand model loading and release. |

See the [opt-in example](../../configs/README.md) before configuring a build.
CPU tests use a labelled embedding double. Live qualification is pending.

## Declared-name folder import

Set the [curator profile block](../../configs/README.md) to enable manifest v3.
The separator is one visible, normalized punctuation or symbol reserved in the
first line. For example, `Áo giao lĩnh | Nón quai thao` declares two concepts.
Each whole picture in the folder gets both links with `qualifiers.visibility:
declared`. Duplicate normalized names, aliases resolving to the same concept
within one folder, and identical picture bytes across folders refuse the import.
An exact repeat within one folder keeps the first filename in sort order. The
review report and PIN-bound manifest list each skipped path, its retained twin
and their hash. The file limits still count every input, including repeats.
Approved aliases in different folders resolve to their common concept ID.

Shared paragraphs are deduplicated exactly and joined with blank lines.
`folder_order` sorts by folder name. `single_name_folder_first` groups
single-name folders first and sorts each group by folder name. Exceeding
`max_description_characters` or `max_images_per_folder` refuses the folder import.
Vision-based modes, legacy VLM pre-screen and legacy folder attachments are
unavailable with this block.

Build the v3 store beside the existing store. Use `plan-folder-manifest` to
review topics, pictures, links, descriptions, hashes and the four-way record
difference. The v3 comparison follows prior records for the same project-relative
source tree. Changed or missing records hold the plan before the PIN. Adding
pictures can reuse identical active records in that store. Use the preview's
manifest ID for `approve-folder-manifest` and `import-approved-folder`.
Null keeps the v2 reader and manifest format for previous approvals.

CPU tests use synthetic pictures and scratch stores for parsing, merge and
approval evidence. The real store import, live retrieval and generation
qualification remain `not_run`.
## Shared pictures in generation

S6 uses the representative freeze's ordered image slots and keeps the assertion,
transfer permission and outcome for each requested keyword. Image verification v03
gets the approved concept names and the other names declared in the store. One
verdict may drop a keyword while another keyword keeps the same image slot.
The generation roster then names its surviving subjects. A description-only
roster supplies stored concept descriptions without attaching those pictures to
the generator. The reference verifier still receives the bound picture.

Import stores the description at `ConceptPayload.concept.description`. To attest
that a picture shows an item alone, import must populate
`AssetPayload.asset.item_alone_concept_id` on that exact picture. A missing value
is unknown. Only an active, approved picture bound to that concept and without
other depicted concepts can benefit from the explicit preference. Use the
preference mode in the profile for person-scene measurements. The runtime has
no person classification or filename heuristic. The S9 correction path owns its
own catalogue roster. GPU quality is unmeasured for S6.
