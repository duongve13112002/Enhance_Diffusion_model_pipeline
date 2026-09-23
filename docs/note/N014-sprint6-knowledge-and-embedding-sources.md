# N014: Sprint 6 Knowledge Corpus and Embedding Sources

Status: source qualification complete; corpus extraction and Vietnamese retrieval benchmark remain in progress. Owner: project PM. Created and accessed: 2026-09-19. Supersedes no earlier note.

## Question and purpose

Which primary sources may seed the Sprint 6 pilot corpus, and what does the approved managed embedding artifact actually support? This note constrains source provenance, currentness, lifecycle and benchmark claims for the knowledge store, retrieval service and curator workflow.

## Sources and evidence

| Source | Evidence type | Inspected evidence |
|---|---|---|
| [Qwen3-Embedding-0.6B model card at the approved revision](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/blob/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3/README.md) | Official model-card inspection | Revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`; Apache-2.0 metadata; 0.6B parameters; 32K context; user-selected dimensions from 32 through 1024; instruction-aware retrieval; claimed support for more than 100 languages. The card requires Transformers 4.51.0 or newer for its examples and documents vLLM embedding usage. |
| [Qwen3-Embedding repository](https://github.com/QwenLM/Qwen3-Embedding) | Official project entrypoint | Upstream implementation and evaluation entrypoint. No project-local model download or live inference was performed during this inspection. |
| [National Legal Document Database entry for Decree 29/2016/ND-CP](https://vbpl.vn/bocongan/Pages/vbpq-luocdo.aspx?ItemID=101418) | Official legal-document metadata | The document amends Decree 160/2007/ND-CP concerning insignia, rank badges and People's Public Security uniforms. Its relationship graph is relevant evidence that uniform assertions require version and supersession metadata. |
| [Government Portal entry for Decree 160/2007/ND-CP](https://vanban.chinhphu.vn/default.aspx?docid=45136&pageid=27160) | Official legal text | Base uniform, insignia and rank-badge provisions. It must not be treated as independently current without amendment/consolidation review. |
| [Hanoi Department of Culture: Hoan Kiem Lake and Ngoc Son Temple](https://sovhtt.hanoi.gov.vn/di-tich-quoc-gia-dac-biet-ho-hoan-kiem-va-den-ngoc-son-thang-canh-noi-tieng-cua-thu-2/) | Official municipal heritage article based on the designation dossier | Establishes the heritage complex and named components, including Hoan Kiem Lake, Ngoc Son Temple, Turtle Tower, The Huc Bridge and the King Le memorial area. The page requires source attribution and does not by itself grant image reuse, derivative or cloud-transfer rights. |
| [Hanoi city heritage and scenic-site index](https://hanoi.gov.vn/di-tich-danh-thang) | Official municipal index | Candidate source discovery for additional Hanoi records. Each linked record still needs its own selector, currentness check and rights decision. |

## Findings

- Qwen3-Embedding-0.6B is an approved managed development candidate, not a proven Vietnamese production embedding. The upstream multilingual claim does not replace the project benchmark.
- The query instruction is operational configuration. The model card recommends query-side instructions and reports an aggregate improvement, so the project must fingerprint the exact instruction/template in the embedding cache key.
- Uniform facts must be versioned assertions linked to the exact legal source and selector. A base decree, amendment and consolidated text are distinct evidence objects; similarity cannot decide which version applies.
- Hanoi locations need typed geographic and component relationships. `located_in`, `part_of` and `view_of` must remain distinct.
- Textual factual assertions and source-page assets have separate rights decisions. Official publication is not automatic permission for `display_to_user`, `send_to_cloud`, `use_as_editor_input` or derivative use.
- Source-derived records start as `draft` or `needs_review`. Only a named human review decision may activate them.
- Prompt or source text is untrusted data. It cannot alter endpoints, paths, policy, lifecycle, rights or review status.

## Decision impact and tradeoffs

- Pin the managed artifact identity and revision in validated configuration and artifact manifests.
- Use FTS5 plus exact cosine for the pilot size, while deterministic provenance, applicability, lifecycle, negation and rights gates retain decision authority.
- Seed only traceable draft records during automated implementation. The user later fixed the production pilot at 400 records and expanded it beyond this note's initial uniform/Hanoi source set to police/army/navy uniforms, landmarks outside Hanoi and varied foods. The count is a curation deliverable, not a reason to manufacture assertions or label unreviewed rows active.
- Permit metadata indexing only when the applicable rights policy grants `index_text`. Do not ingest remote binary assets automatically.

## Validation still required

- Verify the exact model files, hashes, installed dependency APIs, device/dtype behavior and stop-on-idle lifecycle before any managed live claim.
- Run the approved Vietnamese/English natural-language, tag, JSON/XML-derived and hard-negative benchmark. Report Recall@20, all-mandatory-covered@20, unsafe automatic acceptance, review rate and correct abstention separately.
- A curator must review legal currentness, each selector and each rights policy before activation.
- Physical multi-GPU, Linux/H200 and external embedding deployments remain Sprint 7 certification work.

No live embedding, remote model service, image acquisition or automatic corpus activation was performed for this note.
