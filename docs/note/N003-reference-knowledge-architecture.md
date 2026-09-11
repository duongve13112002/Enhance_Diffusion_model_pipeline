# N003: Reference Knowledge Architecture and Retrieval Evaluation

Status: research complete; architecture proposal, not implemented. Owner: project PM. Created and accessed: 2026-09-11. Supersedes no earlier note.

## Question and purpose

How should the correction system represent, retrieve and bind heterogeneous reference data such as uniform variants, insignia, places, landmarks, identity images and contextual material without treating every relationship as one taxonomy tree or copying unrelated visual properties into the result?

This note informs the future knowledge service, requirement ledger, retrieval contracts, reference bundle, rights checks, evaluator and human-review workflow. It also records the user's confirmed constraints:

- `original_prompt` and the generated image are mandatory upstream inputs; `enhanced_prompt` is optional.
- Prompt text may be natural language, tags, JSON, XML or another caption representation.
- References may be binding, identity-specific, component-specific, contextual or illustrative.
- Correctness and naturalness are both required, but a mandatory factual failure cannot be averaged away by a good-looking image.
- Implementation begins only on a later explicit command.

## Sources and evidence

The following sources were inspected on 2026-09-11. They support the data-model patterns below; they do not validate project code or prove that a reference assertion is factually correct.

| Source | Evidence used |
|---|---|
| [W3C SKOS Recommendation](https://www.w3.org/TR/skos-reference/) | Concept schemes, multilingual labels, typed broader/narrower/related links and exact/close mappings. |
| [DCMI Metadata Terms](https://www.dublincore.org/specifications/dublin-core/dcmi-terms/) | `isPartOf`, spatial/temporal coverage, provenance, rights, source and version relationships. |
| [W3C PROV-O](https://www.w3.org/TR/prov-o/) | Entity/activity/agent provenance, attribution, derivation, specialization and revision. |
| [W3C Web Annotation Data Model](https://www.w3.org/TR/annotation-model/) | Binding evidence to a precise target or region with selectors, motivations and lifecycle metadata. |
| [W3C ODRL 2.2](https://www.w3.org/TR/odrl-model/) | Permissions, prohibitions, duties and constrained usage actions. |
| [W3C DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) | Catalog records, checksums and dataset version chains. |
| [W3C SHACL](https://www.w3.org/TR/shacl/) | Deterministic graph validation and machine-readable validation reports. |
| [IIIF Presentation API 3.0](https://iiif.io/api/presentation/3.0/) and [Image API 3.0](https://iiif.io/api/image/3.0/) | Ordered image resources, rights/provider metadata and top-left image-region coordinates. |
| [OGC GeoSPARQL 1.1](https://www.ogc.org/standards/geosparql/) | Separation of geographic features, geometry and spatial relationships. |
| [C2PA 2.4](https://spec.c2pa.org/specifications/specifications/2.4/specs/C2PA_Specification.html) | Content binding, ingredients and action history; integrity evidence rather than factual truth. |
| [CLIP](https://arxiv.org/abs/2103.00020), [SBERT](https://arxiv.org/abs/1908.10084) and [ColBERT](https://arxiv.org/abs/2004.12832) | Dense retrieval and reranking patterns; CLIP's own limitations include counting and fine-grained distinctions. |
| [NIST AI RMF 1.0](https://doi.org/10.6028/NIST.AI.100-1) | Provenance, limitations, evidence, transparency and accountable risk handling. |
| [Guo et al. on calibration](https://proceedings.mlr.press/v70/guo17a.html) and [El-Yaniv and Wiener on selective prediction](https://jmlr.csail.mit.edu/papers/v11/el-yaniv10a.html) | Separate calibrated confidence from similarity and measure the risk/coverage tradeoff of abstention. |
| [MagicBrush](https://arxiv.org/abs/2306.10012) and [Emu Edit](https://arxiv.org/abs/2311.10089) | General image-edit regression datasets, not authoritative domain-standard benchmarks. |

The National Database of Legal Normative Documents pages for [Decree 29/2016/ND-CP](https://vbpl.vn/bocongan/Pages/vbpq-thuoctinh.aspx?ItemID=101418&Keyword=) and [consolidated document 04/VBHN-BCA](https://vbpl.vn/bocongan/Pages/vbpq-thuoctinh-hopnhat.aspx?ItemID=118846&dvid=316) were inspected only as examples showing that uniform rules can be revised and consolidated. This note does not extract or certify a current police-uniform standard.

## Proposed model

### Three layers instead of one tree

1. **Concept layer:** `Concept`, `Place`, `Organization`, `Role`, `Uniform`, `Component`, `Insignia`, `Landmark`, `Event` and `Style`.
2. **Evidence layer:** `ReferenceAsset`, `SourceDocument`, `ImageRegion`, `Assertion`, `Publisher`, `ProvenanceRecord` and `RightsPolicy`.
3. **Decision layer:** `ApplicabilityRule`, `ReferenceBinding`, `TransferPolicy`, `ReferenceBundle` and `ReviewDecision`.

Every logical record has a stable ID. Every mutable representation has an immutable `version_id`, content hash and lifecycle state. A correction run freezes exact versions so replay does not silently use newer knowledge.

### Typed relationships

Do not encode every relationship as `parent` or `child`.

| Relationship | Meaning |
|---|---|
| `broader_than` / `narrower_than` | Concept classification. |
| `variant_of` | A variant of the same general kind. |
| `part_of` | A physical or logical component. |
| `located_in` | Geographic containment. |
| `depicts` | An asset depicts an entity. |
| `view_of` | An asset or crop shows a viewpoint of an entity/component. |
| `applies_to` | A rule or assertion applies under stated conditions. |
| `requires_component` | A valid configuration requires a component. |
| `incompatible_with` | Configurations or properties must not be combined. |
| `supersedes` | A version replaces an earlier version. |
| `exact_match` / `close_match` | Mapping across vocabularies, not local hierarchy. |

Examples:

```text
winter-duty-uniform variant_of police-uniform
shoulder-board part_of winter-duty-uniform
rank-insignia applies_to rank=major
Hoan-Kiem-Lake located_in Hanoi
Turtle-Tower located_in Hoan-Kiem-Lake-area
front-view-photo depicts Turtle-Tower
```

`Hoan-Kiem-Lake` is not a subtype of `Hanoi`. A shoulder board is not a subtype of a uniform. These distinctions must survive retrieval and reasoning.

### Faceted applicability

Variants should be described by orthogonal facets rather than expanding every combination into a taxonomy path:

```text
jurisdiction
organization
branch_or_unit
role_or_duty
rank
season_or_climate
formality_or_event
wearer_profile_or_cut
valid_time
depiction_time
locale
viewpoint
component_scope
```

Each facet supports `known`, `unknown` and `not_applicable`. `unknown` is not a wildcard. This prevents a highly similar summer or obsolete reference from satisfying a winter/current requirement.

### Reference roles

Use explicit roles with bounded authority:

| Role | Permitted use | Binding authority |
|---|---|---|
| `binding_standard` | Approved rule for a fully applicable configuration. | Only declared binding attributes. |
| `identity_reference` | Preserve or establish observable identity features. | Only approved identifying features. |
| `component_evidence` | Prove a specific component, symbol or detail. | Only the selected component and placement facts. |
| `context_reference` | Explain terminology, hierarchy, location or history. | None; never creates a visual requirement by itself. |
| `illustration` | Show one acceptable pose, activity, material or composition. | None; not a universal template. |
| `negative_example` | Show a forbidden feature or wrong configuration. | `MUST_NOT_MATCH` only. |
| `verification_only` | Evidence reserved for an evaluator or reviewer. | Never transmitted to the editor. |
| `placement_guide` | Guide an approved location or geometry. | Spatial guidance only when permitted. |

Roles do not imply usage rights. An authoritative source may still be prohibited from cloud transmission or derivative use.

### Assertions and provenance

Represent claims as subject-predicate-object assertions with qualifiers, source selectors and status. Minimum fields should include:

```text
assertion_id, subject_id, predicate, object_or_value
qualifiers: jurisdiction, organization, role, rank, season, valid_from, valid_to
source_document_id, selector, publisher_id, authority_tier
extraction_activity_id, asserted_by, reviewed_by, reviewed_at
status: official | expert_curated | user_approved | unverified
version_id, sha256, revision_of, supersedes, withdrawn
currentness_checked_at
```

A schema validator can confirm types and cardinality; it cannot confirm that the claim is true. Official or expert curation remains necessary.

## Retrieval and binding flow

```text
raw prompt envelope
  -> canonical requirement ledger
  -> lexical/identifier + dense candidate retrieval
  -> deterministic applicability and rights filters
  -> optional cross-encoder/late-interaction reranking
  -> requirement-coverage selection
  -> binding evaluator and ambiguity check
  -> frozen ReferenceBundle
  -> editor-visible and verifier-only projections
```

Semantic similarity generates candidates only. It must never override a jurisdiction, identity, version, rank, season, negation or rights conflict.

An eligible binding requires all mandatory gates to be true:

```text
approved_source
AND rights_ok
AND target_identity_match
AND jurisdiction_match
AND organization_match
AND role_rank_match
AND version_time_match
AND season_context_match
AND no_negated_constraint_conflict
```

If a mandatory gate is false, reject the candidate. If it is unknown, return `needs_review`; do not compensate with a high embedding score. A user-selected reference bypasses candidate search, not provenance, rights or applicability checks.

### Requirement-level binding

Each accepted or rejected binding is independently traceable:

```text
binding_id
requirement_id
target_entity_id / target_region
reference_asset_id + version_id + sha256
reference_role
binding_strength: MUST_MATCH | SHOULD_GUIDE | CONTEXT_ONLY |
                  MUST_NOT_MATCH | VERIFY_ONLY
source_assertion_id + selector
matched_facts, conflicting_facts, unknown_facts
allowed_transfers, prohibited_transfers
decision: accepted | rejected | needs_review
reason_codes, retrieval_scores, reviewer, reviewed_at
```

### Default-deny transfer policy

References expose an allowlist of transferable properties. Everything else is forbidden by default.

For an insignia reference, allowed properties might be geometry, color and approved placement. Face, body, pose, background, lighting and unrelated clothing remain prohibited. For a landmark reference, the approved identity geometry may transfer, while weather, bystanders, camera angle, season, layout and style remain prohibited.

Standard prohibited groups should include `person_identity`, `body_shape`, `pose`, `expression`, `background`, `layout`, `lighting`, `weather`, `unbound_text`, `watermark`, `signature`, `unbound_logo`, `style` and `color_palette`.

### Rights gate

Record permissions separately for:

```text
store, index_text, index_image, display_to_user, send_to_cloud,
use_as_editor_input, create_derivative, publish_output, train_or_finetune
```

Also record the license/version, rights holder, attribution duties, territory, commercial limits, expiry, privacy/biometric restrictions and cloud-retention permission. Missing `send_to_cloud` permission blocks sending that asset to Gemini. Ambiguous inference or derivative rights cause `needs_review` rather than an inferred permission.

## Prompt envelope for arbitrary caption formats

Preserve the raw input and its hash. Parsing produces additional evidence; it does not replace the original.

```text
prompt_id
role: original | enhanced
content_type
raw_content
sha256
declared_format
detected_format
parse_status
parser_name + parser_revision
source_locators
diagnostics
```

The original prompt remains authoritative. The enhanced prompt may improve retrieval but cannot create mandatory requirements absent from the original or user selections.

- JSON uses bounded parsing and JSON Pointer source locators.
- XML disables external entities, DTD/network resolution and includes XPath-like locators.
- Tags retain order, duplicates and original spans.
- Unknown or malformed structured formats become opaque text with diagnostics or `needs_review`; the system does not execute embedded instructions.

Images, captions and reference metadata are untrusted data. They cannot select endpoints, modify policy, grant rights, create filesystem paths or override application instructions.

## Evaluation proposal

### Retrieval and applicability

Report separate metric families:

- Candidate quality: Recall@K, Precision@K, MRR, MAP and nDCG@K.
- Coverage: mandatory-binding-coverage@K and all-mandatory-covered@K.
- Applicability: eligibility precision/recall, wrong-binding rate, stale-revision rate and negation-conflict rate.
- Hierarchy diagnosis: exact-leaf accuracy plus hierarchical F1 or lowest-common-ancestor distance. Partial hierarchy credit is diagnostic only; it cannot pass a child-specific mandatory requirement.
- Abstention: correct-abstention rate, unsafe-auto-accept rate, review rate, calibration error and risk-coverage curves.

Test hard negatives must include sibling variants, obsolete versions, wrong jurisdictions, wrong ranks, wrong seasons, parent-only matches, negated attributes and visually similar but unauthorized sources. Split evaluation data by source family and revision to avoid near-duplicate leakage.

### End-to-end image quality

Acceptance is a conjunction:

```text
all mandatory requirements satisfied
AND all binding/applicability checks pass
AND the selected preservation policy passes
AND no critical naturalness defect exists
```

Naturalness needs blinded human review for lighting, shadow, reflection, perspective, occlusion, contact, geometry, anatomy, texture, boundary seams, identity and overall plausibility. Automated image-text or distribution scores are supporting diagnostics, not acceptance certificates.

For `pixel_exact`, compare canonical RGB arrays at identical geometry outside the frozen edit support. Strict pass means `changed_pixel_count == 0` and `max_abs_diff == 0`. PSNR, SSIM and LPIPS cannot prove pixel equality. A global edit makes outside-support comparison not applicable. A backend without tested native preservation returns `unsupported` or `needs_review`; source-pixel reinsertion remains prohibited.

## Decision impact and tradeoffs

This proposal should eventually affect the knowledge schema, prompt envelope, reference bundle, retrieval service, editor projection, verifier inputs and QA corpus. It deliberately prefers review over a false binding. That may reduce automatic coverage until authoritative data and rights metadata improve.

The proposal does not select an embedding model. A later benchmark should compare at least a multilingual text baseline and a richer hybrid model on Vietnamese/English natural language, tags, JSON/XML-derived requirements and fine-grained hard negatives. Multimodal embeddings should be added only if they measurably improve identity/viewpoint/component retrieval.

## Validation still required

- Curate authoritative reference sources, rights policy and revision workflow.
- Define the minimal JSON Schema or JSON-LD contract and migration from wire schema 0.5.
- Build a labelled retrieval/applicability set with hierarchical hard negatives.
- Benchmark embedding and reranking candidates; calibrate thresholds on held-out data.
- Validate user overrides, source conflicts, supersession and review workflows.
- Run privacy, prompt-injection, graph-poisoning and cloud-transmission tests.
- Run end-to-end image quality tests only after editor candidates and exact capabilities are selected.

No runtime, model, index, API call or live image edit was tested for this note.
