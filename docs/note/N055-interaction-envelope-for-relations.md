# N055: Reviewed interaction envelopes across relation participants

Date: 2026-10-05. Assignment: [R3 C07 design](../../tasks/archive/closed-20261231/R3_C07_INTERACTION_ENVELOPE_DESIGN_TASK.md), user decision 146.
Source inspected: branch `r3-c07-20261005`, source base `3ca4dd933fb153496899b13bf1536d167c04fdd2`;
design attempt 2 starts at docs-only HEAD `d94e406561fd93faf842a9452f2bc450c7ab2e6c`.

**Status: design attempt 2 revised against Opus review; delta review and user semantic approval pending.**
This note proposes a new permission contract. It does not activate an envelope,
qualify an editor or alter historical approvals. No runtime, contract, profile or
test file changes belong to this attempt.

## Evidence and claim boundaries

- **Documented behavior:** [R2 plural preview](R2-plural-support-preview.md) describes
  frozen SAM evidence, exact `all` candidate approval and bounded hull support.
- **Code inspection:** citations below refer to this worktree's source at the above
  HEAD. The current production decision codec already uses strict JSON mode; the
  older decision-sheet codec blocker is historical, not a new finding here.
- **Recorded live/quality observations:** [phase D rounds 2–3](../../tasks/archive/closed-20261231/R2_FINAL_GPU_PHASE_D_TASK.md)
  and the C07 section of main-checkout `.tmp/wp8-operator/decision-drafts-d/DECISION_SHEET.md`.
  `tasks/STATUS.md` records the PM smoke look: both editors left the umbrella on
  the ground; SDXL changed the woman's view, coat and hat. This was explicitly
  **not a formal candidate review**. This attempt does not rescore those images.
- **Experiment (attempt 1):** one read-only Windows CPU geometry probe measured the
  existing hull routine on the two chosen C07 masks. No model or service was invoked.
- **Independent agent review:** main-checkout
  `.tmp/pm-archive/review-r3-designs-opus.md`, Claude Opus 5.5, 2026-10-05,
  found N055-F1/F2 (P2) and F3/F4 (P3). Its read-only CPU geometry probe reproduced
  the hull and measured excluded-candidate overlap. This is agent review under
  user delegation, not human approval. Attempt 2 reuses those measurements;
  no probe was rerun. Recommendations below remain proposals, not user decisions.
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
| Preview ownership | `load_stored_preview` resolves exactly one job-owned artifact, checks ID/media type/size/hash and validates bytes (`src/image_correction/support_preview.py:57`). The v1 preview binds job, source, plan, config, policy and SAM request/response identities (`src/image_correction/support_preview.py:139`). Segmentation identity excludes only the transient timeout (`src/image_correction/support_preview.py:94`). |
| Geometry | `interaction_envelope` forms a raster convex hull of selected pixel centers, retains the union, applies square binary dilation and clips at the source canvas. Dilation is an integer 0–64; final area must be at most the supplied fraction of the canvas (`src/image_correction/support_preview.py:163`). A polygon or detector box is not the authority: decoded binary mask pixels are. |
| Eligibility today | The preview proposes an envelope only for an existing `all` region with more than one candidate, nonempty operations wholly within `{interaction, reshape_pose, relation}`, allowed layout and no preceding region refusal (`src/image_correction/support_preview.py:296`). Two distinct `one` regions are never combined at this step. |
| Preview revalidation | Canonical bytes, source/job/plan/config/policy, region sequence, response/provenance and all mask/overlay bytes are checked. A frozen executor rebuilds deterministic geometry without inference (`src/image_correction/support_preview.py:391`, `src/image_correction/support_preview.py:444`). Thumbnails are review aids; masks remain native-sized. |
| Operator v3 | `_SupportDecisionFile` supplies singular candidate selections, plural approvals and preview identity (`src/image_correction/correction_review_operator.py:350`). V1/v2 explicitly reject the v3 fields, including supplied empty fields (`src/image_correction/correction_review_operator.py:420`). The human decision needs all three scope/plan/rights confirmations; nonempty protected masks currently require a separate verified integration (`src/image_correction/correction_review_operator.py:434`). |
| Real byte codec | `parse_operator_review_decision` bounds input and uses duplicate/nonfinite-checking JSON parsing followed by `model_validate_json` (`src/image_correction/correction_review_operator.py:1667`). Do not reproduce the historical Python-mode tuple defect as a present failure. Future tests must use this codec, not only direct model constructors. |
| Assembly | Exact singular approval-region coverage and plural approval-region equality are enforced (`src/image_correction/support_assembly.py:578`). Frozen support has no live SAM fallback (`src/image_correction/support_assembly.py:600`). Plural approval must match the complete candidate set and response hash. Multi-candidate layout support needs explicit envelope approval and the recomputed envelope hash; mixed layout/nonlayout scope refuses (`src/image_correction/support_assembly.py:649`, `src/image_correction/support_assembly.py:713`). A singleton retains its mask. |
| Final protection | Additional downstream dilation of an approved envelope refuses (`src/image_correction/support_assembly.py:482`). Final effective union is checked against protected masks only when protection exists (`src/image_correction/support_assembly.py:843`). The ordinary operator byte path rejects nonempty protected masks and forwards `protected_masks=()` (`src/image_correction/correction_review_operator.py:440`, `src/image_correction/correction_review_operator.py:466`); that conditional check supplies no protection for C07. Assembly feeds the editor and diagnostic mask from resolved support, and reports region-scoped envelope digest/area/box (`src/image_correction/support_assembly.py:399`, `src/image_correction/support_assembly.py:433`). |
| Negative authority | `reviewed_negative_scope` derives removal-only IDs from prompt segments, NEGATIVE spans and dependency closure; `require_reviewed_negative_operations` rejects non-removal edits in that scope (`src/image_correction/reviewed_ledger.py:1172`, `src/image_correction/reviewed_ledger.py:1234`). Existing operator and registry paths call it (`src/image_correction/correction_review_operator.py:1000`, `src/image_correction/correction_review_operator.py:1292`, `src/image_correction/reviewed_authorizations.py:1288`). A new relation path must preserve and repeat these checks. |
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

The hull fits the existing 0.4 cap but **fails the proposed exclusion gate**.
The Opus F1 probe on the same frozen preview measured the excluded candidate
`region_woman-0001-7deccaac7730`: all **2,119/2,119 pixels** lie inside `E`,
and none inside `U`. Its 24×128-pixel box shrinks to roughly 4×21 at the configured
256-pixel thumbnail size. These are reviewer CPU geometry results, reused without
rerun. The original plain C07 hull is therefore refused by this revision;
native-resolution inspection and a list of overlaps are mandatory. An area pass
cannot establish protected-region safety, permission, capability or quality.
No corridor, subtraction or drawn mask was measured. Attempt 1 scratch was removed.

## 2. Options across two or more single regions

Let `M_i` be each explicitly selected native binary mask, `U = union(M_i)`,
`E` the proposed final relation support, and `D = E minus U` the newly editable pixels.
Let `X` be the union of every unselected candidate mask in the complete frozen SAM
responses and every plan-region support outside the explicitly composed group.
Every method must satisfy **`E intersection X = empty`**, including overlap already
in `U`; missing or unresolved exclusion evidence refuses. Selecting masks alone
does not enforce this invariant: a hull may enclose an excluded mask without
unioning it. Never add a candidate/group member merely to make an overlap disappear.
Every method must pass the same semantic and authority gates below.

| Option | Permission expansion | Operator review UX | Evidence binding | Failure modes / refusal |
|---|---|---|---|---|
| Hull plus bounded dilation | `E = dilate(hull(U), d)`, clipped at native canvas. Includes broad interstitial background and, for distant participants, potentially much more than a contact path. | Show native `U`, `D`, `E`, all excluded/non-group masks and an enumerated detection/overlap list with pixel counts; a thumbnail alone cannot approve. Approval names exact participants, relation and edit. | Selected and excluded region/candidate/mask hashes, complete SAM responses, algorithm revision, `d`, cap, `E` and overlay hashes, pixel area/bounds, source/ledger/plan/config/policy and decision identity. Recompute at registration/resolution. | Any `E` overlap with `X`, excess area, protected overlap or mixed edit reuse refuses; never shrink dilation, raise cap or switch method automatically. Plain C07 hull is unsafe: it encloses the excluded pedestrian completely. |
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

**Excluded-support policy:** recommend refusal on any nonempty overlap for the
first method. The reviewer's alternative is a separately declared/versioned recipe
`hull minus dilate(X, d_exclusion)`, followed by explicit approval of the resulting
mask. It must refuse if subtraction touches `U`, disconnects required support,
violates footprint containment or any other gate. It is deferred, not an automatic
repair; `d_exclusion` would need explicit validated configuration and override tests.
Drawing is also deferred until its drawing and protected-mask integration is verified.

SAM detections do not enumerate every object in an image. Native source review
must also identify unqueried/undetected people and objects in `D`. If an unrelated
object needs pixel exclusion but has no verified frozen mask, refuse until an
authorized protection integration supplies one; a reviewer checkbox cannot invent
mechanical protection. Faces/clothing within selected participant masks remain
semantic preservation obligations. A required hard pixel guarantee for those
features is unsupported until verified protection can coexist with baseline `U`.

## 3. Proposed fail-closed invariant

**Expansion is executable only if the registry resolves the exact approved
relation group and its finalized native mask from independently bound durable
evidence, the exclusion and mechanical negative-scope gates hold, any future
object footprint has independently composed placement authority, all applicable
policy/capability gates hold, and every added pixel is inside that approved mask.
Missing, unknown, stale, conflicting or ambiguous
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
The application validates all IDs and counterpart bindings; **the named operator
alone certifies the open-language `manual_hold` meaning**. The allowlist applies
to that assertion, not an automatic classification of ledger text. Mechanical
ledger-kind, ID, negative-taint and placement gates remain mandatory and cannot
be waived by the certificate. Automatic semantic certification is out of
scope. C07's split relation obligations require that review as a group; no new
requirement or pairing is minted by a lexical heuristic.

Required gates, in order:

1. Profile explicitly enables the reviewed relation mode and an implemented method;
   disabled mode grants no expansion. Operator source/ledger/plan/job/bundle/actor/
   route/capability identities and live ETag/deadline are current.
2. Resolve affirmative allowlisted semantics and exact role-to-entity-to-region
   mapping; validate every group member against the ledger and edit. Require
   unique selected masks and no omitted, extra, conflicting or unreviewed member.
   Recompute `reviewed_negative_scope` from the admitted ledger, original prompt
   and bound planner settings; refuse if **any group requirement ID** (including
   participant/component dependencies) lies in the removal-only scope. Run
   `require_reviewed_negative_operations` on the complete plan at proposal
   creation, v4 registration/import, every registry resolution and dispatch.
   This repeats existing admission checks at each new authority boundary; do not
   rely on the operator's affirmative certificate. Counts/negatives elsewhere
   remain mandatory; incomplete admission or ambiguous bindings refuse.
3. Require `allow_layout_change` and **`allow_pose_change` unconditionally** in
   relation mode. A new footprint for an existing held object is placement,
   regardless of whether the edit operation is `relation`, `interaction` or
   `reshape_pose`. Bind the original object footprint and exact proposed future
   footprint to the same group/source/plan; require the future footprint inside
   `E` and placement policy `approved_scope` or exact registry-resolved reviewed
   placement authority. C07's `review_required` policy needs the latter.
   Existing F4 addition proposals are not automatically relocation authority:
   an explicitly versioned, reviewed extension must support this composition.
   If unavailable, relocation is unsupported. Arm-only motion with a fixed object
   footprint is the restricted alternative and cannot meet C07's lift criterion.
   Do not infer fixed footprint from an operation label or bypass placement through
   changed scale/rotation/translation, component movement or an indirect envelope.
   Preserve `reshape_pose` gates. Reject global mixing, unrelated placement and
   support sharing with unrelated attribute/identity edits; never overwrite
   participant masks for all callers. V1 preserves the woman's place, identity,
   view and clothing; body reorientation is forbidden even with pose permission.
4. Build `E` on source-size, EXIF-canonical, binary pixels. Require `U subset E`,
   nonempty support and consistent recipe/digest/area/bounds. Mechanically require
   `E intersection X = empty` for every excluded detection and non-group support,
   with complete frozen response/mask inventories; unresolved support or overlaps
   already in `U` refuse too. Two groups must not overlap or erase one another's
   exclusions. Recheck finalized support after all transforms. The ordinary
   operator's empty `protected_masks` gives no protection: this new exclusion gate
   must load actual frozen masks and operate independently of that empty field.
   Verified additional protection remains mandatory where requested. Never silently
   subtract or silently promote an excluded candidate to group membership.
5. Reuse **`correction.support_preview.max_envelope_fraction`** as the maximum
   `area(E)/(W*H)`, measured after all transforms. The report may call the derived
   metric `envelope_area_fraction`; it is not the configuration key. Check each
   group and the union of final relation supports, including baseline masks, to
   prevent multiple individually small envelopes from laundering a large edit.
   Check the final combined editable support for a request using this mode too;
   mixed/global requests that cannot satisfy this bound refuse. Do not raise 0.4
   for C07. No independent hidden area/delta threshold is introduced.
6. Freeze the proposal and show native-resolution `U`, `D`, `E`, excluded/protected
   pixels, all detections and an enumerated overlap list (including zero counts),
   exact semantic group, original/future footprints and area on the immutable
   source. Require native-resolution review, including unqueried objects in `D`;
   thumbnail approval is insufficient. Require affirmative approval of this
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
| Relation proposal | Bind job/actor/bundle/ledger/source/canvas/plan/config/policy, complete frozen segmentation responses and selected/excluded mask inventories, semantic type, ordered role bindings, exact requirement/edit/region/candidate/mask IDs, non-group supports and overlap counts, method/revision/parameters, final mask/overlay hashes and area/bounds. Bind original/future object footprints, placement proposal/decision/lineage identities when relocation is requested, and independently verified protection where applicable. Job-owned storage and canonical strict JSON; no arbitrary file locator authority. |
| Operator v4 | Separate `relation_envelopes` approvals identify proposal ID/hash and final mask hash with explicit approve/decline status and named semantic certifier/time/precondition. Bind the reviewed candidate-selection digest, exclusion inventory, native-resolution review and exact placement decision for relocation; all must match the finalized proposal. All existing plan/rights/scope/route confirmations still apply. Confirmation records are data, not mechanical protection or registry authority. |
| Durable authorization | Add an explicit v3 authorization wire version for relation fields; retain v1/v2 exact semantics and refuse smuggled fields. Add strict versions to new stored approval/proposal records. Register and resolve through the existing durable registry, not a schema-created authority object. |
| Assembly/editor | Keep original per-region support. Resolve a separate edit-scoped relation mask and bind its group to the exact edit area. Preserve provider-neutral editor contracts if they already carry the final binary mask and edit binding. Extend them only if they cannot express this binding; never send unknown vendor fields. |
| Placement composition | Explicitly version an existing-object relocation footprint contract through the reviewed-placement authority path; do not reuse addition/count evidence as a relocation waiver. Bind the envelope and placement artifacts to the same finalized plan, source, policy, settings, actor, deadline and exact footprints. Freeze both as non-executable data before one atomic registry registration/resolution. Avoid mutual hash recursion by defining a canonical composed-plan identity and references before implementation. Missing, declined, stale or partly claimed approval refuses both; no independently executable envelope is issued first. |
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
| Proposed source changes | WP8 freezes hash every imported package module, the harness and prompts (`src/image_correction/wp8_evaluation.py:1182`); validation refuses changed closures (`src/image_correction/wp8_evaluation.py:2015`). F4 `placement_implementation_sha256` hashes every package `.py` file (`src/image_correction/reviewed_placement.py:316`): changes in that package invalidate every open F4 proposal, including unrelated placements. Recreate current proposals and approvals under the final source; never rebind or reseal history. |
| Preview/plan/source/policy/ledger or selected masks | Existing support/semantic approval cannot transfer. Preserve historical bytes and obtain newly bound artifacts and operator approvals. If ledger semantics change, decision-142 admission/lineage gates apply again; an envelope cannot repair the ledger. |
| Profile/schema | `runtime_config_sha256` hashes the whole resolved settings dump (`src/image_correction/reviewed_authorizations.py:1396`). Adding resolved defaults may stale profiles even when YAML bytes look unchanged. Refresh tracked examples, test factories and ignored PM profiles; do not rebind older approvals to a new config hash. |
| Top implementation scopes | New modules require exact closure registration in Gemini reference (`src/image_correction/gemini_reference_smoke.py:170`), FLUX HTTP (`src/image_correction/flux2_private_http.py:152`), Qwen HTTP (`src/image_correction/qwen21_qualification.py:236`) and served micro-batch (`src/image_correction/images_edit_served_evidence.py:152`) inventories. Capacity-one extends the served list (`src/image_correction/images_edit_served_evidence.py:319`). Changing `qwen21_qualification.py` also changes a member of both `BASE_IMPLEMENTATION_FILES` and `SERVICE_IMPLEMENTATION_FILES` (`src/image_correction/qwen21_qualification.py:202`, `src/image_correction/qwen21_qualification.py:221`), even if those tuples do not grow. Require exact import-closure equality including subprocess roots (`tests/unit/test_evidence_hash_scopes.py:1`); omitting new validators is not a cost-saving option. |

For the proposed implementation with new closure modules, budget **at least nine
local reports**: FLUX HTTP, Qwen HTTP, five served route reports, Qwen base and
Qwen service. The last two are certain for this design's scope-list change because
their member `qwen21_qualification.py` changes. F4's evidence-scope report records
this same member-byte invalidation (`tasks/archive/closed-20261231/R2_F4_REVIEWED_PLACEMENT_TASK.md:194`).
Add the WP8-ID Qwen report if its scope moves, active capacity-one qualifications,
and any further affected closure/settings reports identified at source freeze.
Gemini reference evidence also needs requalification on a scope change, with
cloud budget **`not_run` and separately authorized**; do not advertise stale
reference capability. Nine is a report-count planning floor, not a time, cost or
live-call authorization. Inventory source members, imports, subprocess roots,
prompts, resolved configuration and artifact identities together; unchanged list
membership does not mean unchanged evidence. Finish other Plan R3 changes before
one coordinated requalification, recreating open F4 proposals afterward.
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
| Policy layout/pose/placement/global permissions | Revalidate request policy/hash; relation mode always requires layout and pose. New held-object footprint requires `approved_scope` or exact reviewed relocation authority; reject unrelated placement/global mixing. V1 forbids body reorientation. | Existing request policy plus proposed versioned relocation decision; not a service default. | Layout false, pose false even for asserted fixed-footprint repair, missing/declined/stale placement authority, out-of-envelope footprint and global-mix refusals. `not_run`. | configurable |
| Selected route preservation transform settings | Zero extra mask dilation; require safe transport mapping or refuse unsupported resize. Existing composite choice is not enabled implicitly. | Existing route profile; bind to proposal/authorization. | Nonzero dilation and unsafe transform refusal; bound composite with outside-zero check. `not_run`. | configurable |
| Relation allowlist, directed role names, approval and containment invariant | Closed `manual_hold` proposal; unknown types refuse. IDs must resolve; canonical protocol versions reject field smuggling. No configurable string can add a semantic type. | Future versioned protocol and audited invariant, pending semantic approval. | Every disallowed kind/type, reverse roles, tampered counterparts, missing/declined approval. `not_run`. | safety-bound |
| Exclusion, negative-scope and composed-placement invariants | Complete stored excluded/non-group masks; zero overlap, no silent subtraction; repeat `reviewed_negative_scope` and `require_reviewed_negative_operations`; atomically resolve exact placement/envelope counterparts. No configurable bypass. | Future relation/relocation contracts and mandatory native review; ordinary empty protected-mask field is insufficient. | Enclosed excluded candidate, omitted/unresolved mask, overlap in `U`, tainted dependency, rehashed exclusion set and stale/partial placement authority. `not_run`. | safety-bound |
| New version strings, binary pixel coordinates, encoding/recipe revisions | Explicit strict codecs and canonical bytes; no platform-dependent path/float coordinate authority. | Future contracts/examples, not modified now. | Cross-version positive round-trip and null/empty/new-field smuggling negatives. `not_run`. | protocol-bound |

If corridor/drawing is later selected, add explicit width/path vertex budget and
rasterization configuration plus non-default tests in that implementation brief;
do not borrow hull dilation as a hidden corridor width. Neither option is enabled
by this design. A subtractive recipe would likewise require explicit exclusion
dilation and recipe/version rows; it is not enabled. The recorded C07 hashes and source revision are artifact-bound;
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
| Identity and binding — B2 | Pick distant pedestrian; reverse holder/object; map handle to another umbrella; substitute duplicate `person` occurrence; drop one split relation obligation; add/transitively pull in a third participant; reuse a region in unrelated edits; falsely assert `manual_hold` to bypass ledger kinds. | Exact role/component/source-span/group binding plus named operator certification and mechanical gates or refusal. No all-candidates union, shared-envelope laundering or semantic identity loss. |
| Identity and binding — B3 (F1) | Hull/corridor/drawn support encloses an excluded candidate or non-group support; selected `U` already overlaps it; dilation/resize creates overlap; rehash or omit exclusions, truncate response/inventory, promote exclusions into group, overlap a second group. Include unqueried/undetected objects and thumbnail-scale hiding; sweep all methods and authority entry points. | `E intersection X = empty` using complete independently frozen masks, rechecked after transforms, with native review and enumerated overlaps. Any overlap/unresolved required exclusion refuses; no dependence on empty `protected_masks`, silent subtraction or generic reviewer checkbox. Unknown detections do not establish scene-wide protection. |
| Authorization composition — B4 (F2) | Rename relocation as `relation`/`interaction`; translate/rotate/scale an existing object or component into a new footprint inside `D`; assert arm-only without binding fixed footprint; pose false; future footprint outside `E`; mismatched/expired/declined F4 decision, partial claim, changed settings or separately executable envelope. Sweep policy and registry-reviewed paths. | Unconditional layout/pose gates, exact source/future footprint and independently composed placement authority; atomic combined resolution or no debit. Missing relocation support is unsupported; arm-only cannot pass C07 lift. Body reorientation remains forbidden in v1. |
| Unicode and spelling — U1 | Confusable/fullwidth relation or role names, case aliases, combining forms, zero-width/bidi/control characters; JSON escaped keys, duplicate decoded keys, null/empty newer fields in older versions. Positive multilingual exact ledger spans remain data. | Protocol tokens are exact closed enums; unknown tokens refuse. Never normalize text into entitlement. Preserve raw span/hash evidence. |
| Negation and quantity — N1 (F4) | `not holding`, contractions, structured false values, disjunction/uncertainty, implicit or explicit absent participant, one/two/all mismatches, universal negatives elsewhere, quantifier across roles, tainted participant/component dependencies, overlapping spans and same-segment affirmative clauses beside negatives. Sweep typed/replaced ledgers, split groups and proposal/import/registration/resolution/dispatch. | Recomputed `reviewed_negative_scope` excludes every tainted group ID and `require_reviewed_negative_operations` rejects non-removal edits across the whole plan. An affirmative certificate cannot override either check. Retain mandatory counts/negatives; passing this mechanical gate is not a universal semantic-negation proof. |
| Concurrency and lifecycle — C1 | Two candidate selections, approvals/drawings or proposals race; stale ETag, lost-response retry, replay after config/head/deadline move; job cancelled during validation/publication/dispatch; worker/SAM teardown failure. | Atomic current-precondition check, immutable proposal, same-request idempotency, no partial approval, no duplicate debit, stopped owned work or truthful cleanup failure. Barrier/event tests, bounded deadlines. |
| Protocol and platform — P1 | Python/JSON strict tuple mismatch, unknown/duplicate/nonfinite/deep fields, oversized PNG/recipe, invalid base64, antialiased/nonbinary/empty mask, mismatched declared hash/area/box, wrong media/version, malformed component tuple. | Production byte codec, all nested fields and canonical stored bytes checked before allocation/authority. Reject invalid input rather than repair. |
| Protocol and platform — P2 | Different EXIF/resize frame, edge clipping/rounding, disconnected/degenerate masks, mask at area boundary, each small group but oversized union, source-sized versus thumbnail coordinates; junction/link/relative-path tricks for proposal/drawing locators. | Native approved pixels and final cap/protection survive every transform; no path outside root, no credential access, no filesystem locator authority. Windows/Linux behavior tested separately. |
| Failure paths — F1 | Missing preview/proposal/approval, absent candidate, truncated SAM response or exclusion inventory, missing required protection/placement authority, exceeded area/metadata/deadline, disabled method, unsupported transport/capability, mixed operations. | Fixed review/unsupported/conflict outcome, zero editor calls/debit; no fallback, re-SAM, cap increase, dropped requirement or silent original-union execution in the new gated mode. |
| Evidence invalidation — F3 | Add a module and update a top closure list without expanding base/service tuples; change any package `.py` while F4 proposals are open; change prompt/settings/subprocess root, WP8-ID or capacity-one scope; reuse old hash-bound approvals. | Exact closure/member-byte comparison stales all affected reports and open F4 proposals; plan nine local reports plus applicable extras, recreate approvals at final freeze, and refuse stale qualification. No paid call budget is inferred. |
| Failure paths — F2 | Corrupt/rehashed stored artifact, disk/write failure, timeout/cancel while freezing, approval/decline response loss, gallery metadata omitted, raw candidate lost or final outside-pixel mismatch. | Preserve primary failure and owned evidence; no success-shaped receipt/quality verdict, no partial executable seal, no accounting reset or deletion of historical evidence. |

## 7. Recommendation, implementation gates and C07 re-evaluation

Recommend **explicit v4, edit-scoped reviewed relation support, initially for the
affirmative `manual_hold` semantic type**, with hull plus configured dilation as
the first deterministic proposal method. Existing hull code is inspectable and
C07 fits the current cap but **its plain hull is rejected because it covers the
excluded pedestrian**. Recommend the strict exclusion/refusal method first;
the C07 run cannot proceed unless a separately approved safe method passes it.
Compose held-object relocation with exact placement authority; an envelope alone
cannot lift the umbrella. A restricted arm-only alternative cannot complete C07.
Both need a new selection-aware proposal and approval boundary. Keep disabled as the explicit profile state until a semantic
decision and fresh reviews. Prefer an operator-drawn proposal as a subsequent
method when a hull includes too much scene; it requires its own verified drawing
integration. Defer automatic corridors until contact anchors and full motion
footprints have evidence. A declined/unavailable safe envelope refuses in the
new mode; the default legacy behavior is not silently changed by this note.

Implementation sequence after user/PM authorization:

1. Complete Configuration impact in a runtime task, resolve questions below and
   obtain the independent pre-mortem. Specify versions and all counterpart fields;
   validate existing callers and report consumers before edits. Define atomic
   envelope/relocation composition and complete exclusion inventories; do not
   assume current addition-oriented F4 can authorize relocation.
2. Add canonical proposal/staging and approval codecs/storage, strict old-version
   rejection, registry resolution and edit-scoped assembly. Keep ledger admission
   and original region masks intact. Add configuration examples and override tests.
3. Integrate the exclusion/placement/negative gates at every new authority boundary,
   then the review surface, WP8 expectation/comparison identity and versioned
   result/gallery metadata. Run production-byte positive/negative round-trips first,
   then focused CPU synthetic geometry and durable-store contract cases B1–B4,
   U1, N1, C1, P1–P2 and F1–F3.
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
  Load the complete excluded-candidate/non-group inventory and pass the repeated
  negative-scope gates. Relocation additionally needs an exact approved future
  footprint and composed registry placement authority. No safe qualified method
  or no supported placement composition means review/unsupported, not execution.
  Compare masks and recipes across editors: same geometry/selection/semantic group,
  source, permissions, seed and rubric; route-specific approvals/hashes stay distinct.
  If exclusion/area/protection/pose/placement/capability refuses, close truthfully
  without a debit.
- Review native `U`, added `D`, `E`, protected scene and full intended arm/umbrella
  motion footprint with the enumerated overlap list at native resolution.
  The measured 32.37% plain hull already fails the excluded-pedestrian gate and
  cannot be approved as-is. A drawn/corridor/subtractive variation requires its
  verified integration and a separately pre-registered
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

## 8. Questions for the user, recorded for PM review

No answer is assumed and no question blocks this design-only deliverable. Each
PM-recommended option incorporates the Opus recommendation; these are **PM
decision pending user review**, not approved product semantics.

1. May a reviewed relation explicitly authorize pixels outside both original masks,
   or should relations without enough original support remain unsupported?
   **PM-recommended option:** permit expansion only behind an explicitly disabled-
   by-default mode, exact v4 approval and the mechanical exclusion/refusal gate.
2. Is the first approved relation meaning affirmative **manual holding by one
   person of one existing object**, or should it include carrying/touching/pushing,
   other actor kinds or group interactions? Each added meaning needs a defined scope.
   **PM-recommended option:** only one-person manual holding of one existing object
   initially; each further meaning needs its own semantic and qualification matrix.
3. When a held object moves into a new footprint, should relation support compose
   with placement approval, or should v1 permit only arm motion with a fixed object
   footprint? What body movement is permitted for C07?
   **PM-recommended option:** treat a new footprint as placement and compose exact
   placement authority with the envelope; if that integration is unavailable,
   restrict to arm-only motion and record that C07 cannot pass its lift criterion.
   Keep the woman's position, identity, view and clothing fixed, forbid body
   reorientation in v1, and always require pose permission in relation mode.
4. Should the first proposal method be a reviewed hull, a drawn contact/motion
   region, or neither? What outcome should follow a declined or unsafe proposal?
   **PM-recommended option:** allow a hull only as a proposal, with mandatory
   mechanical refusal on excluded/non-group overlap and native-resolution review;
   decline or unsafe support refuses in the new mode. A declared subtractive
   recipe is a separately versioned future option, never a silent fix. Drawn
   support follows only after drawing and protected-mask integration is verified.
5. Which scene features must be hard protected inside that enlarged support, and
   which may be regenerated subject to semantic preservation review? A face/clothing
   promise inside an editable mask is not a hard pixel protection guarantee.
   **PM-recommended option:** mechanically exclude every unselected SAM candidate
   and every non-group support using frozen masks. Face/clothing inside selected
   masks remain semantic review obligations until verified protection exists;
   a required hard guarantee there is unsupported meanwhile. Unqueried objects
   requiring exclusion without a verified mask cause refusal, not a protection claim.
6. Should the existing 0.4 final-area cap be retained or changed for relation support?
   **PM-recommended option:** retain it per group, over the aggregate relation
   supports and on final editable support. Passing it never overrides exclusion;
   increasing it after poor quality would be a new permission decision.
7. Who should certify the open-language relation meaning: the named operator or a
   separately qualified automatic semantic certifier?
   **PM-recommended option:** the named operator alone certifies `manual_hold`
   through the v4 certificate; no automatic certifier exists. Mandatory ID,
   ledger-kind, `require_reviewed_negative_operations`/negative-scope and placement
   composition checks remain mechanical and cannot be waived by that assertion.
8. On overlap with an excluded candidate or non-group support, should v1 refuse or
   offer an explicitly versioned subtractive recipe for separate review?
   **PM-recommended option:** refusal first. Defer subtraction; if later approved,
   bind its recipe/configuration and resulting mask and refuse any subtraction
   touching `U`, disconnecting required support or invalidating placement containment.

## Verification and remaining gates

Attempt 1 source/evidence inspection and CPU geometry results remain historical
evidence. Attempt 2 inspected the Opus review and relevant source boundaries;
its excluded-pedestrian measurement is reviewer evidence, not a new author probe.
Opus independently reviewed attempt 1 and returned NEEDS-REVISION. This revision
does not claim acceptance: fresh delta review and the outstanding independent
high-risk review remain pending, as does the pre-implementation cross-family
attack catalogue. The authored test map is proposed coverage only.

`not_run`: CPU probe rerun (unchanged evidence reused), runtime tests, mutants,
Hypothesis, lint/type suites, live SAM/editors, GPU/cloud/provider calls, Linux/H200,
formal quality/performance evaluation, runtime implementation/requalification,
fresh delta review, integration, commit and push. User semantics and a reviewed
runtime task are prerequisites for implementation. Attempt 2 created no scratch,
server or worker; no cleanup was needed (0 bytes reclaimed).

### Review notes and continuity correction

The preview citations were corrected to `support_preview.py:57` and `:139`.
The certifier identity is explicit in section 3 and question 7. The original task
handoff's continuity/file-count claims describe an earlier working state, not the
landed snapshot: `git show --stat d94e406` contains **three files only** (N055, its
index and its task brief). This revision claims no landed STATUS, PLAN,
PROJECT_CONTEXT or implementation-notes changes. It does not infer who dropped
those edits or why. The historical attempt 1 entry stays intact; its correction
is recorded in Design attempt 2 of the task handoff.
