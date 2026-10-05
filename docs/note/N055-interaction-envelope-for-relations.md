# N055: Reviewed interaction envelopes across relation participants

Date: 2026-10-05. Assignment: [R3 C07 design](../../tasks/R3_C07_INTERACTION_ENVELOPE_DESIGN_TASK.md), user decision 146.
Source inspected: branch `r3-c07-20261005`, base/HEAD `3ca4dd933fb153496899b13bf1536d167c04fdd2`.

**Status: design complete for PM review; implementation and semantic approval pending.**
This note proposes a new permission contract. It does not activate an envelope,
qualify an editor or alter historical approvals. No runtime, contract, profile or
test file changes belong to this attempt.

## Evidence and claim boundaries

- **Documented behavior:** [R2 plural preview](R2-plural-support-preview.md) describes
  frozen SAM evidence, exact `all` candidate approval and bounded hull support.
- **Code inspection:** citations below refer to this worktree's source at the above
  HEAD. The current production decision codec already uses strict JSON mode; the
  older decision-sheet codec blocker is historical, not a new finding here.
- **Recorded live/quality observations:** [phase D rounds 2–3](../../tasks/R2_FINAL_GPU_PHASE_D_TASK.md)
  and the C07 section of main-checkout `.tmp/wp8-operator/decision-drafts-d/DECISION_SHEET.md`.
  `tasks/STATUS.md` records the PM smoke look: both editors left the umbrella on
  the ground; SDXL changed the woman's view, coat and hat. This was explicitly
  **not a formal candidate review**. This attempt does not rescore those images.
- **Experiment:** one read-only Windows CPU geometry probe measured the existing
  hull routine on the two chosen C07 masks. No model or service was invoked.
- **Proposal/assumption:** every new type, wire version, field, UX step and acceptance
  rule below is proposed. An enlarged support mask may permit a grip; its sufficiency
  for editing quality is untested. Constrained support is a plausible contributing
  factor, not a proven exclusive cause of the observed editor failures.

Ignored evidence was read only in `D:/Project_github/Enhance_Diffusion_model_pipeline`.
Relative `runs/` and `.tmp/` paths in this note identify that checkout, not this
worktree. No evidence, private image or payload was copied into the note.

## 1. Current support and approval contract

| Boundary | Inspected behavior and source |
|---|---|
| Ledger vocabulary | `RequirementKind` has `relation`, `event`, `negative`, etc.; it has no enum for holding/carrying/touching (`src/image_correction/audit_plan.py:41`). `LedgerRequirement` carries text, source span and dependency IDs, not typed actor/object roles (`src/image_correction/requirement_ledger.py:218`). A `relation` kind alone cannot authorize a particular spatial expansion. |
| Edit binding and policy | Edits bind requirement, target-entity and region IDs (`src/image_correction/audit_plan.py:320`). Interaction/relation/reshape operations require `allow_layout_change`; `reshape_pose` additionally needs pose permission and placement support (`src/image_correction/audit_plan.py:644`, `src/image_correction/audit_plan.py:668`). Geometry never overrides these gates. |
| Preview ownership | `load_stored_preview` resolves exactly one job-owned artifact, checks ID/media type/size/hash and validates bytes (`src/image_correction/support_preview.py:52`). The v1 preview binds job, source, plan, config, policy and SAM request/response identities (`src/image_correction/support_preview.py:136`). Segmentation identity excludes only the transient timeout (`src/image_correction/support_preview.py:94`). |
| Geometry | `interaction_envelope` forms a raster convex hull of selected pixel centers, retains the union, applies square binary dilation and clips at the source canvas. Dilation is an integer 0–64; final area must be at most the supplied fraction of the canvas (`src/image_correction/support_preview.py:163`). A polygon or detector box is not the authority: decoded binary mask pixels are. |
| Eligibility today | The preview proposes an envelope only for an existing `all` region with more than one candidate, nonempty operations wholly within `{interaction, reshape_pose, relation}`, allowed layout and no preceding region refusal (`src/image_correction/support_preview.py:296`). Two distinct `one` regions are never combined at this step. |
| Preview revalidation | Canonical bytes, source/job/plan/config/policy, region sequence, response/provenance and all mask/overlay bytes are checked. A frozen executor rebuilds deterministic geometry without inference (`src/image_correction/support_preview.py:391`, `src/image_correction/support_preview.py:444`). Thumbnails are review aids; masks remain native-sized. |
| Operator v3 | `_SupportDecisionFile` supplies singular candidate selections, plural approvals and preview identity (`src/image_correction/correction_review_operator.py:350`). V1/v2 explicitly reject the v3 fields, including supplied empty fields (`src/image_correction/correction_review_operator.py:420`). The human decision needs all three scope/plan/rights confirmations; nonempty protected masks currently require a separate verified integration (`src/image_correction/correction_review_operator.py:434`). |
| Real byte codec | `parse_operator_review_decision` bounds input and uses duplicate/nonfinite-checking JSON parsing followed by `model_validate_json` (`src/image_correction/correction_review_operator.py:1667`). Do not reproduce the historical Python-mode tuple defect as a present failure. Future tests must use this codec, not only direct model constructors. |
| Assembly | Exact singular approval-region coverage and plural approval-region equality are enforced (`src/image_correction/support_assembly.py:578`). Frozen support has no live SAM fallback (`src/image_correction/support_assembly.py:600`). Plural approval must match the complete candidate set and response hash. Multi-candidate layout support needs explicit envelope approval and the recomputed envelope hash; mixed layout/nonlayout scope refuses (`src/image_correction/support_assembly.py:649`, `src/image_correction/support_assembly.py:713`). A singleton retains its mask. |
| Final protection | Additional downstream dilation of an approved envelope refuses (`src/image_correction/support_assembly.py:482`). Final effective union is checked against protected masks (`src/image_correction/support_assembly.py:837`). Assembly feeds the editor and diagnostic mask from resolved support, and reports region-scoped envelope digest/area/box (`src/image_correction/support_assembly.py:399`, `src/image_correction/support_assembly.py:433`). |
| Registration and registry | Registration loads the stored preview, checks support preflight and fully assembles it before constructing authorization (`src/image_correction/correction_review_operator.py:751`). The registry compares durable preview bytes, selected runtime preview settings and preservation strategy, then reassembles on resolution (`src/image_correction/reviewed_authorizations.py:742`). Config and job/request/actor bindings are independently checked (`src/image_correction/reviewed_authorizations.py:623`). Parsed decisions are data, not registry authority. |
| WP8 stage | `support-preview` follows the reviewed fork and owns SAM lifecycle pre-debit (`src/image_correction/wp8_live.py:989`). It resolves one stored artifact, binds it to the fork and exports each region's overlay/envelope metadata (`src/image_correction/wp8_live.py:1080`). Reruns compare receipt and overlay bytes with the sealed artifact (`src/image_correction/wp8_live.py:1191`). The decision expectation binds preview ID/hash (`src/image_correction/wp8_evaluation.py:2657`, `src/image_correction/wp8_evaluation.py:2690`). Matched-comparison identity currently includes singular/plural selections but has no relation-envelope record (`src/image_correction/wp8_evaluation.py:2737`). |

### C07 reconstruction

The filed FLUX v3 decision and review request identify child
`wp8-wp8-final-d-64ff07ce9ea440cc6aea`, reviewed plan
`679e3c1658c1f11e2243f593a097b361d5fd9267b2f9b2d8ca8d900c9bc81e88`,
and source `c41a727564863a992032e311b3a8b253ffac6c6a7280da8a1a16df3ccefb66ab`.
The frozen preview is
`runs/r2-editor-comparison/wp8-final-d/store/artifacts/wp8-wp8-final-d-64ff07ce9ea440cc6aea/support_preview-40f5c2faf69b68810d5c5e036e07c4ca76b08b72ac23648a3f7bb8309d11df13.blob`.
Its complete byte hash was verified before the CPU measurement.

The decision selects `region_woman-0000-0ca3adc533a9` and
`region_umbrella-0000-80c52a597b6c`; the distant pedestrian candidate is excluded.
Both regions are existing/`one`; `plural_candidates` is empty and both envelope
fields in the preview receipt are null. The final FLUX report has empty
`support_envelopes`. Its composite records 259,530 support pixels on 1536×1024,
zero outside mismatch and no mask dilation. That is a composite integrity result,
not evidence that the raw editor preserved the outside or completed the relation.

The stored review bundle is `plan_review_bundle-b978dae30d143ef65f96a5570d57b3c5c67437c9b0beca1f09188c717237e566.blob`
in the same child directory. Its one `edit_hold_umbrella` operation binds both
regions and two `relation` requirements: `person holding` and
`holding the umbrella handle`. Each depends on only its own entity requirement;
there is no single existing requirement with both participant dependencies.
The handle entity must be explicitly mapped as a component of the selected
umbrella, and the intended person occurrence to the selected woman. Neither
containment nor a shared noun supplies that authority. The new relation group
must preserve these ledger IDs and exact spans, or refuse an unresolvable binding.

The stored C07 policy permits layout and pose changes, forbids global edits and
cloud use, and keeps placement `review_required`. A new interaction envelope must
not silently turn that last field into approved placement or bypass the existing
`reshape_pose` placement requirement.

### CPU geometry result

The worktree implementation was imported with the canonical read-only Python
3.12.10 interpreter and asserted worktree package origin. The probe decoded the
two masks from the hash-verified frozen preview, verified each mask's SHA-256 and
area against its candidate metadata, combined them at source size, then called
`interaction_envelope(union, dilation_px=8, max_fraction=0.4)`.

| Measured value | Result |
|---|---|
| Canvas | 1536×1024 = 1,572,864 pixels |
| Original union | 259,530 pixels; 0.16500473022460938 |
| Hull plus 8-pixel square dilation | 509,150 pixels; 0.32370885213216144 |
| Added permission | 249,620 pixels |
| Envelope bounds, x0/y0/x1/y1 | 382, 13, 1216, 918 |
| Envelope PNG SHA-256 | `49c4c4aecbe3275d28c5bfcc7735237e29899292e7b766746b66469b2c1f189f` |

The hull fits the existing 0.4 cap for these masks. This does not establish
protected-region safety, operator approval, editor capability or quality. The
number is diagnostic evidence, not a reusable approval. No corridor or drawn
mask was measured. The probe script is scratch and is removed at handoff.

## 2. Options across two or more single regions

Let `M_i` be each explicitly selected native binary mask, `U = union(M_i)`,
`E` the proposed final relation support, and `D = E minus U` the newly editable pixels.
Never include unselected candidates or every region in the scene merely to form
an envelope. Every method must pass the same semantic and authority gates below.

| Option | Permission expansion | Operator review UX | Evidence binding | Failure modes / refusal |
|---|---|---|---|---|
| Hull plus bounded dilation | `E = dilate(hull(U), d)`, clipped at native canvas. Includes broad interstitial background and, for distant participants, potentially much more than a contact path. | Show original `U`, added `D`, protected pixels and final `E` in distinguishable layers; native-resolution zoom, area and added-area counts. Approval names exact participants, relation and edit. | Selected region/candidate/mask hashes, SAM request/response, algorithm revision, `d`, cap, `E` and overlay hashes, pixel area/bounds, source/ledger/plan/config/policy and decision identity. Recompute at registration/resolution. | Excess area, protected overlap, mixed edit reuse or broad hull crosses unrelated people. Refuse; never shrink dilation, increase cap or switch method automatically. C07 has measured headroom but nearly doubles editable area. |
| Connecting corridor | `E = U union corridor(anchors/path, width)`. Smaller added area may follow hand-to-handle motion, but an automatic closest-point path may bridge near boots or canopy instead. | Operator confirms both contact anchors and path/width, with obstacle overlays. Show whole expected motion footprint, not just a thin line. | Above identities plus source-pixel anchors, ordered path vertices, rasterization/cap/join rule, explicit width and output mask hash. Use canonical integer coordinates; any reroute needs a fresh preview. | Wrong anchors, occlusion, obstacles, path too narrow for an arm or future umbrella footprint, edge rounding. A connected component is not proof of an appropriate hand grip. No shortest-path or obstacle-avoidance fallback. |
| Per-relation operator-drawn region | Operator supplies added support `D_draw`; final `E = U union D_draw` is frozen before approval. Drawing cannot remove baseline mask pixels. This can select a curved arm/motion footprint without authorizing the entire hull. | Draw against the immutable source after selecting candidates; see the resolved full-size raster and delta overlay; explicitly approve the final mask, not the original sketch. A changed drawing cancels the outstanding approval. | Store immutable drawing recipe and native binary mask as job-owned artifacts, linked to the frozen segmentation and semantic group. Bind rasterization revision and full mask digest/area/bounds; reject a caller path as authority. Validate stored bytes independently on resolution. | Stale canvas, scale/EXIF mismatch, holes, stroke antialiasing, excessive or protected areas, unsafe locators. The operator is specifying permission, not demonstrating that the editor can use it. Existing protected-mask CLI integration is incomplete; nonempty protection cannot be marked safe without that integration. |
| No change: refuse unsupported relation support | No new pixels; retain current decisions' meaning. If a reviewed relation needs support outside `U` and no approved qualified envelope exists, return `unsupported`/`needs_review` before generation. | Explain insufficient reviewed support and show the current union. Record decline/refusal reason; do not count an absent decision as success. | Current job/plan/source/config/policy and exact refusal outcome, zero editor debit, unchanged authority. | Legitimate edits remain unavailable. Existing v3 currently can execute a narrow union as a diagnostic, as C07 did; a new default refusal for such requests would itself be a behavior change requiring approval. Never call the current runtime an automatic relation-support refusal. |

For three or more masks, geometry uses the exact reviewed membership of one
relation group, not transitive closure over adjacent relations. A chain such as
person–umbrella–dog does not authorize one scene hull. The first proposed semantic
type below is binary; additional masks may represent explicitly bound components
of its two participants, but a third independent participant is unsupported.
Supporting multi-actor/group relations requires another semantic decision and
reviewed protocol, not an increased geometry limit.

## 3. Proposed fail-closed invariant

**Expansion is executable only if the registry resolves the exact approved
relation group and its finalized native mask from independently bound durable
evidence, all applicable policy/capability gates hold, and every added pixel is
inside that approved mask. Missing, unknown, stale, conflicting or ambiguous
inputs produce review/refusal before editor reservation or debit.**

The first proposed allowlist is:

| Ledger kind and semantic type | Eligible? | Conditions |
|---|---|---|
| `relation` + proposed `manual_hold` | Proposed initial allowlist only | Affirmative holding by one identified person of one identified existing object/component. Directed `holder`/`held_object` roles, exact ledger requirement IDs/source spans, edit ID and participant bindings reviewed together. |
| `relation` with unclassified predicate, spatial-only relation, ownership, carrying, touching, pushing, wearing or another meaning | No | Type is not inferred by substring, spelling normalization, filename, edit label or the VLM. A future type needs explicit approval and tests. |
| `event`, `negative`, `count`, `attribute`, `identity`, `entity`, `global` | No direct expansion entitlement | Keep and verify mandatory dependencies and preservation obligations. Relabelling an event or negative as interaction does not create entitlement. Mixed affirmative/negative or uncertain scope refuses. |

`manual_hold` is **not an existing ledger field or enum**. The proposed v4 operator
certificate supplies the reviewed semantic classification and directional role
bindings, checked against the admitted ledger and stored plan. A trusted ledger
kind alone is insufficient. An operator cannot use this certificate to override
missing coverage, contradictory requirements or unadmitted ledger replacements.
The application validates all IDs and counterpart bindings; the operator reviews
the open-language semantic meaning. Automatic semantic certification is out of
scope. C07's split relation obligations require that review as a group; no new
requirement or pairing is minted by a lexical heuristic.

Required gates, in order:

1. Profile explicitly enables the reviewed relation mode and an implemented method;
   disabled mode grants no expansion. Operator source/ledger/plan/job/bundle/actor/
   route/capability identities and live ETag/deadline are current.
2. Resolve affirmative allowlisted semantics and exact role-to-entity-to-region
   mapping; validate every group member against the ledger and edit. Require
   unique selected masks and no omitted, extra, conflicting or unreviewed member.
   Counts and negatives outside the group remain mandatory. Ambiguity refuses.
3. Require `allow_layout_change`; when the requested repair changes arm/body pose,
   also require `allow_pose_change`. Preserve the existing `reshape_pose` plus
   placement gate: the envelope is no placement approval. Reject global/placement
   mixing and support sharing with unrelated attribute/identity edits in the first
   version; never overwrite participant region masks for all their callers.
4. Build `E` on source-size, EXIF-canonical, binary pixels. Require `U subset E`,
   nonempty support, consistent recipe/digest/area/bounds and complete protected
   evidence. The final mask must not intersect protected support. If preservation
   forbids an in-mask feature (face/clothing), keep that semantic obligation or
   protect it through a verified pixel-mask integration; never silently subtract
   pixels to make a refused proposal pass.
5. Reuse **`correction.support_preview.max_envelope_fraction`** as the maximum
   `area(E)/(W*H)`, measured after all transforms. The report may call the derived
   metric `envelope_area_fraction`; it is not the configuration key. Check each
   group and the union of final relation supports, including baseline masks, to
   prevent multiple individually small envelopes from laundering a large edit.
   Check the final combined editable support for a request using this mode too;
   mixed/global requests that cannot satisfy this bound refuse. Do not raise 0.4
   for C07. No independent hidden area/delta threshold is introduced.
6. Freeze the proposal and show `U`, `D`, `E`, protected pixels, exact semantic
   group and area on the immutable source. Require affirmative approval of this
   digest and scope by the named reviewer; generic plan or layout confirmation
   alone is insufficient. Decline, missing approval or changed drawing produces
   no expansion. Version/field omission never means approval.
7. Registration and every registry resolution load actual stored artifacts and
   recompute/revalidate the whole group before granting authority. Dispatch checks
   the same finalized support, current policy/capability and deadline. No re-SAM,
   geometry fallback, post-approval dilation, broadening resize or repair is allowed.
   A certified conservative transport mapping must prove sent support projects
   back inside approved `E`; otherwise this mode refuses that transform.

The raw candidate is retained. If the already selected `deterministic_composite`
strategy is used, composite only within the approved finalized `E`, record source,
raw, mask and final hashes, and verify zero decoded-pixel mismatch outside `E`.
This exception proves composite integrity; it does not certify raw preservation,
in-mask identity or relation success. Visual hints remain soft hints.

## 4. Version, storage and hash impact

**Recommend an explicit `correction-operator-review-v4` decision schema.** Adding
cross-region permission into `plural_candidates` would change the meaning of v3
region ownership. Do not fake an `all` region or relabel a singleton plan to reuse
plural authority. V1–v3 retain their old meanings and reject v4-only fields,
including null or empty injected fields, at the strict byte boundary.

Proposed contracts (names below are proposals, not present APIs):

| Artifact/boundary | Proposed change |
|---|---|
| Frozen SAM preview | Preserve v1 segmentation bytes as a segmentation artifact. Use a separately versioned, immutable `correction-relation-envelope-preview-v1` proposal linked to that preview, so candidate selection can precede geometry. Do not mutate the one-preview-per-job artifact. |
| Relation proposal | Bind job/actor/bundle/ledger/source/canvas/plan/config/policy, segmentation artifact/hash/SAM identities, semantic type, ordered role bindings, exact requirement/edit/region/candidate/mask IDs, method/revision/parameters, final mask/overlay hashes, area/bounds and protected evidence. Job-owned storage and canonical strict JSON; no arbitrary file locator authority. |
| Operator v4 | Separate `relation_envelopes` approvals identify proposal ID/hash and final mask hash with explicit approve/decline status and reviewer/time/precondition. The envelope proposal binds a reviewed candidate-selection digest; the final decision must match it. All existing plan/rights/scope/route confirmations still apply. |
| Durable authorization | Add an explicit v3 authorization wire version for relation fields; retain v1/v2 exact semantics and refuse smuggled fields. Add strict versions to new stored approval/proposal records. Register and resolve through the existing durable registry, not a schema-created authority object. |
| Assembly/editor | Keep original per-region support. Resolve a separate edit-scoped relation mask and bind its group to the exact edit area. Preserve provider-neutral editor contracts if they already carry the final binary mask and edit binding. Extend them only if they cannot express this binding; never send unknown vendor fields. |
| Results/WP8 | Version relation-envelope result metadata rather than stuffing a synthetic region ID into `EnvelopeSupportEvidence`. Update pipeline result, final report, WP8 receipt, decision expectation, comparison identity and gallery/validator consumers. Include semantic membership and recipe/mask identity in matched comparison. Varying support is a new experiment condition, not another editor with identical support. |

The two-step proposal resolves an existing ordering issue: today's immutable
preview is built before singular candidates are chosen. Relation hulls must use
the reviewed woman, not both woman candidates. Candidate selection can be a
non-executable staging artifact; it must not register executable v3 authority
before the relation proposal is approved. A changed selection gets a new proposal
and invalidates its old approval, with no fresh SAM call unless separately allowed.
If storage cannot support this staging without mutating sealed evidence, return
review rather than execute the original union automatically.

### Evidence that becomes stale

| Change | Required invalidation / cost |
|---|---|
| This docs-only attempt | Existing inspected source/config hashes are unchanged. No runtime requalification is caused by this note. It creates no new live acceptance. |
| Proposed source changes | WP8 freezes hash every imported package module, the harness and prompts (`src/image_correction/wp8_evaluation.py:1182`); validation refuses changed closures (`src/image_correction/wp8_evaluation.py:2015`). Old runs remain historical; start a new run, never overwrite/reseal `wp8-final-d`. |
| Preview/plan/source/policy/ledger or selected masks | Existing support/semantic approval cannot transfer. Preserve historical bytes and obtain newly bound artifacts and operator approvals. If ledger semantics change, decision-142 admission/lineage gates apply again; an envelope cannot repair the ledger. |
| Profile/schema | `runtime_config_sha256` hashes the whole resolved settings dump (`src/image_correction/reviewed_authorizations.py:1396`). Adding resolved defaults may stale profiles even when YAML bytes look unchanged. Refresh tracked examples, test factories and ignored PM profiles; do not rebind older approvals to a new config hash. |
| Top implementation scopes | All four central proposed paths already occur in Gemini reference, FLUX HTTP, Qwen HTTP and served micro-batch scopes: `src/image_correction/gemini_reference_smoke.py:188`, `src/image_correction/flux2_private_http.py:269`, `src/image_correction/qwen21_qualification.py:349`, `src/image_correction/images_edit_served_evidence.py:270`. Capacity-one extends the served list (`src/image_correction/images_edit_served_evidence.py:319`). New modules/imports must satisfy exact import-closure equality, including subprocess roots (`tests/unit/test_evidence_hash_scopes.py:1`). Do not omit the new envelope validator to save requalification. |

For the current local WP8 route set, budget at least the same **seven affected
reports** recorded after the codec change: FLUX and Qwen HTTP plus five served
route reports. This is a planning lower bound, not a measured duration or universal
count. Any activated capacity-one route needs its affected report too. Gemini
reference evidence also goes stale if its scope changes; do not rerun paid probes
or advertise references without a separately authorized budget. Base model and
service-concurrency reports require reruns only when their own source/settings
scopes change; inspect those scopes rather than assume all thirteen reports must
run. Finish other Plan R3 in-scope changes before one coordinated requalification.
CPU source/codec/registry review, per-host technical qualifications and C07 visual
re-evaluation are separate costs. Windows evidence cannot qualify Linux/H200.

## 5. Configuration impact and proposed audit

**Current impact: none.** This attempt changes documentation only; no schema,
operational value, example, profile or default is installed. The following is the
future implementation inventory, not an assertion that tests passed. Proposed
settings must have explicit profile values, validated schemas and non-default
override tests before any runtime handoff.

| Value / configuration path | Validation / enforcement proposed | Example/profile ownership | Override or refusal test | Literal class |
|---|---|---|---|---|
| Proposed `correction.support_preview.relation_envelope_mode` | Required enum: disabled/reviewed; missing or unknown refuses configuration. Enabling grants no authority without v4 approval. | All tracked correction profiles and PM-owned WP8 local profiles explicitly declare disabled until approval. | Explicit reviewed override reaches approval gate; missing/unknown refuses. `not_run`. | configurable |
| Proposed `correction.support_preview.relation_envelope_methods` | Required nonempty subset of implemented methods when enabled, empty only when disabled. First proposal implements hull only; unsupported methods refuse. | Same profiles; no source-selected method fallback. | Hull selected; corridor/drawing refused while unimplemented; omitted value refused. `not_run`. | configurable |
| Proposed `correction.support_preview.max_relation_groups` | Positive bounded strict integer when enabled; capacity overflow must prove no omitted group/no debit. No value selected here. | PM sets explicit resource budget; protocol ceiling must be justified. | Small non-default limit and limit-plus-one. `not_run`. | configurable |
| Proposed `correction.support_preview.max_relation_regions` | Strict bounded integer permitting at least two masks; exact group membership completeness, no truncation. No value selected here. | PM explicit profile budget, shared across methods. | Non-default three-mask component group and overflow/third-actor refusal. `not_run`. | configurable |
| Existing `correction.support_preview.envelope_dilation_px` | Strict integer 0–64, hull only; use actual configured value and bind it. Disabled/unimplemented methods must not silently consume it. | Existing declared 8 in profiles; no new value approved. | 0 and a non-default permitted value; invalid bool/float/out-of-range refusal. `not_run`. | configurable |
| Existing `correction.support_preview.max_envelope_fraction` | Finite strict float `(0,1]`; enforce final per-group, aggregate relation and final editable-support area. | Existing declared 0.4; reuse without increase. | Reduced cap rejects C07 hull; exact-boundary and just-over controls. `not_run`. | configurable |
| Existing `correction.support_preview.preview_max_side` | Bounded strict integer; affects overlays only. Native mask/canvas/authority unaffected. | Existing declared 256; native-resolution inspection remains available. | Two thumbnail sizes keep mask digest/area equal. `not_run`. | configurable |
| Existing `correction.service.max_image_pixels` | Reuse native canvas/decode bound before allocation; no larger relation-only default. | Selected correction profile. | Lower ceiling refuses decode before proposal. `not_run`. | configurable |
| Existing `correction.service.max_metadata_bytes` | Bound proposal, drawing recipe, decision and report input before decode; no hidden larger payload budget. | Selected correction profile. | Small non-default bound, oversized/nested byte failures. `not_run`. | configurable |
| Existing `correction.service.support_timeout_seconds` and job deadline | One absolute remaining budget covers segmentation/proposal; transient reduction changes no semantic identity. Cancellation stops owned work. | Selected profile plus durable job. | Non-default deadline/expiry/cancel controls. `not_run`. | configurable |
| Policy layout/pose/placement/global permissions | Revalidate request policy and hash; certificate cannot replace policy. First version rejects global/placement mixing. | Existing request policy; not a service default. | Layout false, pose false for a motion repair, placement review and global-mix refusals. `not_run`. | configurable |
| Selected route preservation transform settings | Zero extra mask dilation; require safe transport mapping or refuse unsupported resize. Existing composite choice is not enabled implicitly. | Existing route profile; bind to proposal/authorization. | Nonzero dilation and unsafe transform refusal; bound composite with outside-zero check. `not_run`. | configurable |
| Relation allowlist, directed role names, approval and containment invariant | Closed `manual_hold` proposal; unknown types refuse. IDs must resolve; canonical protocol versions reject field smuggling. No configurable string can add a semantic type. | Future versioned protocol and audited invariant, pending semantic approval. | Every disallowed kind/type, reverse roles, tampered counterparts, missing/declined approval. `not_run`. | safety-bound |
| New version strings, binary pixel coordinates, encoding/recipe revisions | Explicit strict codecs and canonical bytes; no platform-dependent path/float coordinate authority. | Future contracts/examples, not modified now. | Cross-version positive round-trip and null/empty/new-field smuggling negatives. `not_run`. | protocol-bound |

If corridor/drawing is later selected, add explicit width/path vertex budget and
rasterization configuration plus non-default tests in that implementation brief;
do not borrow hull dilation as a hidden corridor width. Neither option is enabled
by this design. The recorded C07 hashes and source revision are artifact-bound;
the CPU probe's 1536×1024, 8 and 0.4 literals are test-only reproductions of a
recorded case. No defect-class literal or new runtime literal is retained here.

Model family/variant/task/format, provider/endpoints, artifact paths, device/dtype,
RAM/VRAM, workers/concurrency/batch, steps/guidance/strength/seed, retries and
cache/temp/output/lifecycle settings are unchanged in this attempt. Future
envelopes add CPU geometry/metadata work only; reuse selected service resource,
containment and lifecycle limits without changing model identity or budgets.
Any implementation that changes those values must add audit rows and profile
override tests. C07's recorded seed is evidence, never a production default.

## 6. Pre-mortem attack catalogue and test map

This catalogue is authored in this design attempt, **not a fresh cross-family
review**. Before implementation, PM must obtain the required independent
cross-family pre-mortem and high-risk reviews. Every row below is a proposed test
family, `not_run`; related spellings/entry points are swept as a class.

| Class / test IDs | Attack family and sibling sweep | Fail-closed oracle |
|---|---|---|
| Identity and binding — B1 | Substitute actor/job, source pixels/size, ledger/plan/bundle/config/policy, route/capability, SAM revision, candidate/mask, preview/proposal ID; update attacker-controlled hashes together. Cover registration, byte import, resolution and dispatch with independently fixed stored counterparts. | No authority or editor reservation emerges; a self-consistent caller object is not approval. |
| Identity and binding — B2 | Pick distant pedestrian; reverse holder/object; map handle to another umbrella; substitute duplicate `person` occurrence; drop one split relation obligation; add/transitively pull in a third participant; reuse a region in unrelated edits. | Exact role/component/source-span/group binding or refusal. No all-candidates union, shared-envelope laundering or semantic identity loss. |
| Unicode and spelling — U1 | Confusable/fullwidth relation or role names, case aliases, combining forms, zero-width/bidi/control characters; JSON escaped keys, duplicate decoded keys, null/empty newer fields in older versions. Positive multilingual exact ledger spans remain data. | Protocol tokens are exact closed enums; unknown tokens refuse. Never normalize text into entitlement. Preserve raw span/hash evidence. |
| Negation and quantity — N1 | `not holding`, contractions, structured false values, disjunction/uncertainty, implicit or explicit absent participant, one/two/all mismatches, universal negatives elsewhere, quantifier across actor/object roles. Sweep typed ledgers and reviewed split groups. | Only fully reviewed affirmative allowlisted meaning; all mandatory counts/negatives retained. Mask count/word presence never proves semantic quantity. |
| Concurrency and lifecycle — C1 | Two candidate selections, approvals/drawings or proposals race; stale ETag, lost-response retry, replay after config/head/deadline move; job cancelled during validation/publication/dispatch; worker/SAM teardown failure. | Atomic current-precondition check, immutable proposal, same-request idempotency, no partial approval, no duplicate debit, stopped owned work or truthful cleanup failure. Barrier/event tests, bounded deadlines. |
| Protocol and platform — P1 | Python/JSON strict tuple mismatch, unknown/duplicate/nonfinite/deep fields, oversized PNG/recipe, invalid base64, antialiased/nonbinary/empty mask, mismatched declared hash/area/box, wrong media/version, malformed component tuple. | Production byte codec, all nested fields and canonical stored bytes checked before allocation/authority. Reject invalid input rather than repair. |
| Protocol and platform — P2 | Different EXIF/resize frame, edge clipping/rounding, disconnected/degenerate masks, mask at area boundary, each small group but oversized union, source-sized versus thumbnail coordinates; junction/link/relative-path tricks for proposal/drawing locators. | Native approved pixels and final cap/protection survive every transform; no path outside root, no credential access, no filesystem locator authority. Windows/Linux behavior tested separately. |
| Failure paths — F1 | Missing preview/proposal/approval, absent candidate, truncated SAM response, missing protection, exceeded area/metadata/deadline, disabled method, unsupported transport/capability, mixed operations. | Fixed review/unsupported/conflict outcome, zero editor calls/debit; no fallback, re-SAM, cap increase, dropped requirement or silent original-union execution in the new gated mode. |
| Failure paths — F2 | Corrupt/rehashed stored artifact, disk/write failure, timeout/cancel while freezing, approval/decline response loss, gallery metadata omitted, raw candidate lost or final outside-pixel mismatch. | Preserve primary failure and owned evidence; no success-shaped receipt/quality verdict, no partial executable seal, no accounting reset or deletion of historical evidence. |

## 7. Recommendation, implementation gates and C07 re-evaluation

Recommend **explicit v4, edit-scoped reviewed relation support, initially for the
affirmative `manual_hold` semantic type**, with hull plus configured dilation as
the first deterministic proposal method. Existing hull code is inspectable and
C07 fits the current cap; it still needs a new selection-aware proposal and
approval boundary. Keep disabled as the explicit profile state until a semantic
decision and fresh reviews. Prefer an operator-drawn proposal as a subsequent
method when a hull includes too much scene; it requires its own verified drawing
integration. Defer automatic corridors until contact anchors and full motion
footprints have evidence. A declined/unavailable safe envelope refuses in the
new mode; the default legacy behavior is not silently changed by this note.

Implementation sequence after user/PM authorization:

1. Complete Configuration impact in a runtime task, resolve questions below and
   obtain the independent pre-mortem. Specify versions and all counterpart fields;
   validate existing callers and report consumers before edits.
2. Add canonical proposal/staging and approval codecs/storage, strict old-version
   rejection, registry resolution and edit-scoped assembly. Keep ledger admission
   and original region masks intact. Add configuration examples and override tests.
3. Integrate the review surface, WP8 expectation/comparison identity and versioned
   result/gallery metadata. Run production-byte positive/negative round-trips first,
   then focused CPU synthetic geometry and durable-store contract cases B1–F2.
4. Add Hypothesis invariants for arbitrary mask layouts/membership, one-field and
   self-consistent binding tampering, version-field presence and area monotonicity.
   Derandomized CI profile; reviewer exploration separate. About 3–10 changed-line
   mutants, at most two workers, each with a passing baseline/import-origin check.
   Include `test_evidence_hash_scopes.py` for new imports/scopes. No live factory
   may be reached by CPU tests; platform-specific process checks stay labelled.
5. Self-review and fresh high-risk reviews, complete audit, freeze all R3 source,
   then PM-owned affected route requalification once. Lint/types/delta checks and
   Windows/Ubuntu CI follow the project integration policy, never a worktree full
   suite. Linux/H200 live qualification remains separately `not_run` until run.

Proposed C07 WP8 protocol, with budget and numerical quality tolerances decided
before live calls:

- Use a **new run ID and create-only accounting** with qualified SDXL and FLUX
  routes. Keep `wp8-final-d` as diagnostic history. Never rerun its debited execute
  phase, overwrite receipts or rebind its approvals. Do not add Qwen/cloud/reference
  calls implicitly. If a current baseline is needed for causal comparison, request
  its separate bounded budget; historical images are descriptive only.
- Preserve source/prompt, admitted ledger and reviewed plan semantics where valid;
  recreate current job/bundle/lineage under the frozen candidate. Qwen remains the
  first planner with its bounded normal/repair allowance; simulation stays labelled
  replay and cannot hide failed Qwen coverage. A reused plan/ledger must meet the
  current reviewed-fork admission rules, not merely match old hashes.
- Run `fork`, frozen SAM `support-preview`, explicit selection of the woman and
  umbrella, then the proposed relation proposal/review stage before `execute`.
  Approve precisely the two split relation requirements and component mappings.
  Compare masks and recipes across editors: same geometry/selection/semantic group,
  source, permissions, seed and rubric; route-specific approvals/hashes stay distinct.
  If area/protection/pose/capability refuses, close truthfully without a debit.
- Review native `U`, added `D`, `E`, protected scene and full intended arm/umbrella
  motion footprint. The measured 32.37% hull is only a candidate; operator may
  decline it. A drawn/corridor variation requires a separately pre-registered
  condition and approval, not an opportunistic retry after poor quality.
- Execute only the authorized slots with existing resource watchdogs, account for
  every attempt, retain raw/final/mask/provenance and verify outside-mask decoded
  equality for the selected composite. Record source-to-sent/final transforms and
  effective envelope hashes, actual timings, lifecycle return and missing telemetry.
- Conduct formal candidate review and WP8 grounding/scoring: the identified woman's
  hand visibly grips the identified handle; the umbrella is supported from her hand
  rather than standing on the ground; plausible arm/shaft geometry; no extra limb,
  person or umbrella; woman's face/view/hair/clothes/place/size preserved; street,
  storefronts and background meet the preservation rubric **inside the enlarged
  mask as well as outside**. Mask connectivity and HTTP success never satisfy these.
- Complete WP8 review, grounding, sealing/validation and required human quality
  acceptance gates before making a completion claim. A grip success with identity
  damage fails; a technical/composite pass with no grip fails. Report quality and
  performance separately by editor/platform; one C07 pass is not broad relation
  qualification. No new quality/performance result exists in this design attempt.

## 8. Semantic questions for the user, recorded for PM review

No answer is assumed and no question blocks this design-only deliverable.

1. May a reviewed relation explicitly authorize pixels outside both original masks,
   or should relations without enough original support remain unsupported?
2. Is the first approved relation meaning affirmative **manual holding by one
   person of one existing object**, or should it include carrying/touching/pushing,
   other actor kinds or group interactions? Each added meaning needs a defined scope.
3. For C07, may the arm move and the umbrella lift/translate into a new footprint
   while the woman's position, identity, view and clothing stay fixed? Is body
   reorientation forbidden even though the stored policy permits pose change?
4. Is a broad, area-bounded hull proposed for explicit review acceptable (C07 adds
   249,620 pixels), or must added permission be an operator-drawn local contact/
   motion region? If the proposal is declined, should the new mode refuse rather
   than allow a diagnostic union-only attempt?
5. Which scene features must be hard protected inside that enlarged support, and
   which may be regenerated subject to semantic preservation review? A face/clothing
   promise inside an editable mask is not a hard pixel protection guarantee.
6. Should the existing final-area cap of 0.4 be retained for relations and aggregate
   support? This design recommends retaining it; a larger allowance is a separate
   user permission decision, not a response to a failed edit.

## Verification and remaining gates

Source/evidence inspection and one CPU geometry experiment are complete. Runtime
tests, mutants, Hypothesis, lint/type suites, live SAM/editors, GPU/cloud/provider
calls, Linux execution, formal quality/performance evaluation, independent review,
integration, commit and push are `not_run`. The design contains its own attack
catalogue; it does not claim independent review. User semantics and a reviewed
runtime task are prerequisites for implementation. Scratch is deleted; no server
or worker was started.
