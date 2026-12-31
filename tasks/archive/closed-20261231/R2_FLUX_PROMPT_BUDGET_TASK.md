> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R2 FLUX correction prompt budget — decision 100

## Task brief

- **Task name:** R2 FLUX correction prompt budget, Sol attempt 1.
- **Responsible role:** Developer and QA, with PM handoff.
- **Task difficulty and assigned model:** Complex cross-boundary runtime change; GPT-6 Sol.
- **Reasoning effort and reason:** High; prompt semantics, authorization timing, tokenizer identity and immutable evidence interact.
- **Preloaded skills:** None.
- **Objective:** Compile every reviewed FLUX correction requirement into a deterministic compact instruction that fits the approved encoder when possible, and refuse an unfit plan before review authorization and again before transport.
- **Current status:** Reviewing; CPU and static gates passed.
- **What was already done:** Read `.tmp/flux-prompt-diag/REPORT.md`; the job-f V06 transport prompt hashes to its final report and counts 810 tokens against a 512-token listener bound. The existing FLUX reference projection, client counter and listener tokenizer call were inspected.
- **Scope and affected files:** FLUX compiler, Images Edit route, review gate/runtime, tokenizer/route/listener configuration and capability evidence, FLUX-bearing profiles, focused tests, documentation and this task record.
- **Expected output:** Versioned projection, two refusal checks, matched route/listener descriptor, regression and mutation evidence, stale inventory and handoff.
- **Acceptance criteria:** The exact job-f plan fits under its configured limit; every mandatory requirement and preservation text remains; unfit plans fail before authorization and before transport with redacted typed outcomes; mismatched identities fail closed; full CPU and static gates run.
- **Constraints and security cautions:** Main checkout only; no install, network, GPU, cloud, secret access, `runs/` change, evidence rebind, commit, push or stash. Leave `tasks/STATUS.md`, `tasks/PROJECT_CONTEXT.md` and `implementation-notes.md` untouched.
- **What must not be repeated:** Do not reinterpret the 19-token qualification probe as correction-prompt fitness or reuse consumed authorization.

### Configuration impact

The FLUX route settings in `src/image_correction/config.py` / `OpenAIImagesEditorSettings` gain an explicit projection revision, token ceiling and exact approved tokenizer/template identity. `LocalEditorSettings` gains the matching listener identity and ceiling. The resolved `OpenAIImagesEditConfig` and served capability must bind these values, and all FLUX-bearing examples/profiles must declare them. The currently qualified project ceiling of 512 remains an upper validation limit; a lower profile budget is operator-controlled. Tokenizer files, repository, revision and hashes are validated against the pinned component manifest; paths stay under the project root. No model/provider/device/resource/concurrency/timeout/lifecycle setting otherwise changes. Non-FLUX routes retain their existing behavior and values.

## Attempt 1 — completion report

- **Work completed:** Added `flux_correction_compact_v1` with one shared preservation section, exact compiled-text/template hashes, a review-bundle preflight, route and adapter predispatch guards, explicit route/listener tokenizer contracts and ceilings validated to the currently qualified project ceiling. Updated all 76 FLUX-bearing YAML files found under `configs/` (six tracked examples/profiles and 70 ignored local profiles); all 76 validate structurally. Added capability advertisement and v5 FLUX Images Edit evidence; SDXL/Qwen qualification documents retain v4. Updated hash scopes and editor/prompt/contract documentation plus N046.
- **Result and evidence:** The job-f plan compiles to **106 chat-templated tokens** with the approved local tokenizer, against the configured 512 limit; exact plan and final request text, all four requirements, the change, region kind/purpose and three preservation goals are asserted in `test_flux_correction_prompt_budget.py`. A low non-default ceiling refuses before the review bundle exists (`needs_review`, `flux_prompt_budget_unsupported`). The route and adapter refuse before a network call (`unsupported`), with no truncation. The copied-source check-A and preservation-guard mutants each fail their targeted tests with import origins asserted. Full suite: `5028 passed, 28 skipped, 1 warning in 473.86s (0:07:53)` using a fresh project-local `--basetemp=.tmp/flux-prompt-budget/full-final2`. Repository Ruff check (`src tests scripts`) passed, Ruff format checked 354 files, and configured mypy found no issues in 147 source files. `git diff --check` passed on the changed task paths.
- **Important changes and reasons:** The compiler emits editor-useful text and retains all reviewed semantic content while removing repeated opaque IDs. The currently qualified project ceiling is 512 tokens; route and listener may select a lower matching ceiling. The full seven-file tokenizer and chat-template identity is validated against the approved component manifest and rechecked when loading the project-local counter. New FLUX qualification must prove the advertised contract; v4 FLUX evidence is rejected.
- **Problems, risks and remaining work:** CPU counting proves fit, not successful image editing or visual preservation. All latest bound qualification reports listed below are stale; fresh GPU/served qualification and human visual review remain `not_run`. The FLUX ordered-reference evaluation route keeps its existing reference projection; the new pre-review compiler is selected only for reference-free correction plans. Qwen-Image Images Edit still has the diagnosed pre-authorization token-gap and is outside decision 100.

### Stale qualification inventory under decision-89 hash scopes

The four exact entry-root implementation closures (`flux-http`, `qwen-http`, `served`, `capacity-one`) now include `flux_correction_prompt.py` and `flux_prompt_contract.py`; their equality tests pass. The latest configured, previously bound reports below are stale from changed implementation bytes and/or changed FLUX profile values. This classification does not rebind any report or revoke the historical observations.

| Scope | Stale report paths |
|---|---|
| FLUX base and service prerequisites | `runs/r2-wp12b2/flux-base-dev/flux2-qualification.json`; `runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json`; `runs/r2-wp12b2/flux-base-reference/flux2-qualification.json`; `runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json` |
| SDXL service prerequisite | `runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json` (its scope contains changed `editor_contracts.py`; the narrower SDXL base scope remains separate) |
| Qwen base/service prerequisites | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json`; `.../qwen-base-2048/qwen21-qualification.json`; `.../qwen-service-1536x1024/qwen21-service-concurrency.json` (their scopes contain changed compiler/FLUX backend or shared service/contract modules) |
| Latest HTTP reports | All five under `runs/r2-d76-g1/20260928-093818/`: `flux-http-{reference,dev,native-mask,c06}/flux2-http-qualification.json` and `qwen-http-dev/qwen21-http-qualification.json` |
| Latest served Images Edit reports | All five `images-edit-capability.json` under the same G1 root: `sdxl-images-edit`, `flux-images-edit-dev`, `qwen-images-edit-dev`, `flux-images-edit-reference`, `qwen-2048-images-edit`. Each companion `images-edit-qualification.json` is historical too; FLUX capability documents lack the v5 prompt contract. |
| WP10 | `runs/wp13-vlm-requalification/evidence-manifest.json` remains stale; already mismatched `config.py` and `requirement_runtime.py` changed again here. Job-f authorization and final-report blobs remain immutable historical failure evidence. |

Fresh GPU/served qualification, prompt-budget route execution and human visual review are `not_run` under this CPU-only assignment. The earlier 19-token qualification does not establish correction prompt or image quality.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Reference-free FLUX projection selection | `editor.openai_images_routes.<route>.prompt_projection`; `editor.openai_images.prompt_projection` | Variant/reference validator requires `flux_correction_compact_v1`; FLUX reference stays `flux_reference_compact_v1` | All FLUX route examples and local profiles | `test_prompt_projection_is_bound_to_the_model_variant`, `test_projection_and_cap_are_refused_where_they_do_not_apply` | configurable |
| Listener-supported projection revisions | `editor.local_services.<service>.flux_prompt_projections`; `editor.local.flux_prompt_projections` | Nonempty unique FLUX-only tuple; managed route projection must be advertised | Every FLUX listener profile | `test_non_default_budget_and_route_listener_identity_mismatch`, `test_direct_named_route_validates_selected_flux_without_rebinding_evidence_paths` | configurable |
| Route and listener prompt token ceiling | `editor.openai_images_routes.<route>.flux_prompt_contract.max_tokens` and matching `editor.local_services.<service>.flux_prompt_contract.max_tokens` | Strict integer 1–512, exact managed match and capability match | All FLUX route/listener profiles | Non-default 384 and mismatched 383/over-model 513 in `test_non_default_budget_and_route_listener_identity_mismatch`; 384 propagates in `test_flux_backend_and_process_settings_are_complete_and_project_bound` | configurable |
| Backend `max_sequence_length` and listener refusal | Derived from listener `flux_prompt_contract.max_tokens` | `Flux2BackendConfig.prompt_max_tokens` required and <=512; tokenizer counts without truncation before compute | FLUX listener profiles | 384 propagation test above; `test_flux2_editor` prompt refusal tests | configurable |
| Approved tokenizer repository, revision, manifest, seven file hashes and chat-template revision | Both `flux_prompt_contract` blocks | Exact `FluxPromptContract` identity; counter verifies project-local files against approved manifest size/hash | All FLUX route/listener profiles | `test_declared_tokenizer_files_equal_the_approved_component_manifest`, changed template hash and route/listener mismatch tests, existing real-tokenizer parity tests | artifact-bound |
| Project-local tokenizer directory | `editor.openai_images_routes.<route>.prompt_tokenizer_path` or `editor.openai_images.prompt_tokenizer_path` | Required for every FLUX binding; path resolves under `models/`; loader rejects absent, extra or changed files | Every FLUX route example/profile | `test_prompt_tokenizer_path_is_refused_where_it_does_not_fit`, `test_an_external_flux_binding_without_its_tokenizer_is_a_setup_error` | configurable |
| Listener capability and FLUX evidence revision | Listener `flux_prompt_contract` / `flux_prompt_projections`; route `capability_evidence_path` and SHA-256 | Qualification checks exact advertised contract; config rejects absent/mismatched or v4 FLUX evidence | FLUX served profiles | `test_native_mask_route_sends_ordered_references_with_its_mask`, `test_flux_listener_capability_identity_mismatch_is_rejected` | protocol-bound |
| Compiled correction text and coverage | Selected `prompt_projection` | Deterministic template, exact SHA-256/UTF-8/image manifest; every mandatory text must occur; parser byte cap | FLUX correction routes | Job-f exact-plan/hash/coverage test, missing-preservation-marker failure test and copied-source preservation mutant | safety-bound |
| Check A before review bundle | Selected FLUX correction route and `flux_prompt_contract.max_tokens` | Real approved counter; errors/overflow return redacted `needs_review` with no bundle | FLUX correction profiles | `test_flux_prompt_budget_refuses_before_a_review_bundle_exists`, copied-source check-A mutant | safety-bound |
| Check B before network dispatch | Same route budget and approved counter | Route checks immediately before adapter call; adapter repeats over the projected transport text | FLUX correction profiles | `test_compact_flux_check_b_stops_before_route_network_call`, `test_compact_flux_check_b_refuses_before_network_dispatch` | safety-bound |
| Retained literal `512` | `FLUX_QUALIFIED_PROJECT_CEILING_TOKENS` and `FLUX2_QUALIFIED_PROMPT_CEILING_TOKENS` | Currently qualified project ceiling matching the pinned Diffusers Klein default; profiles can lower it; raising needs separate GPU qualification | FLUX contract and listener code | 513 rejection and 384 override/propagation tests | safety-bound |
| Retained projection/schema IDs, chat flags and 262,144-byte compiler bound | `flux_correction_prompt.py`, `edit_compiler.py`, `flux_prompt_tokens.py` | Named protocol revisions and bounded parser allocation; chat flags match listener call | Prompt contract documented in N046 | Exact hash, real-tokenizer and parity tests | protocol-bound |

## Handoff

- **Current status:** Reviewing; implementation and CPU/static validation complete. GPU/served and visual qualification are `not_run`.
- **What was already done:** Diagnosis; Configuration impact before runtime edits; compact projection, checks A/B, route/listener evidence binding, all 76 FLUX-bearing profiles, documentation and research note; the Configuration audit and stale inventory above; full CPU suite and static gates; copied-source mutation proofs.
- **What the next agent must do:** Review this change set and requalify the stale FLUX, Qwen and served evidence with authorized hardware; review visual output before any adoption claim. Keep the separate Qwen-Image pre-authorization gap visible.
- **What must not be repeated:** Do not reuse job-f authorization, reinterpret the 19-token probe as a full correction test, alter immutable run evidence or the protected working-tree files.

## Attempt 2 — QA1 correction

### Configuration impact

The existing validated `editor.openai_images_routes.<route>.prompt_projection`, `flux_prompt_contract`, `prompt_tokenizer_path`, and matching listener settings remain the source of truth. This attempt changes no profile value or schema field. It applies check A to both configured FLUX projections, counts each candidate's own final text, and rechecks the selected route at trusted registration/import. Check B now also covers the reference route. The retained literal 512 is classified as the currently qualified project ceiling, matching the pinned Diffusers Klein pipeline default, rather than an architectural model maximum. Raising it requires a separate GPU qualification. No device, resource, concurrency, size, quality, timeout, directory or lifecycle setting changes.

### Reproduced findings and result

- The original production gate collected only `flux_correction_compact_v1` counters; the compact compiler refused references, and trusted registration/import did not count. Attempt 2 compiles reference plans with their existing exact reference projection and frozen destination transfer scope. Route selection accepts an eligible candidate that fits and registration/import refuses an unfit selected FLUX route before any authorization is stored. A validated synthetic reference plan measured 687 tokens and was refused against 512.
- The original compact final compiler first ran V06, which rejected literal `{{...}}` text although the plan validator admitted it. Attempt 2 removes that V06 dependency and uses single-pass template substitution. Check A invokes the same final text compiler as dispatch. The reference route still uses V06 in its pipeline, so A also runs that V06 compiler and refuses its failures before review. For unchanged plan, configuration and frozen reference binding, a passing A implies final text compilation succeeds; B still recounts before transport.
- The original separate repair/change lists lost edit-to-requirement binding. Each compact change now includes its linked requirement text and area. Swapping the red-apple/blue-pear links changes compiled text deterministically.
- The original compact template omitted V06's curvature, occlusion, lighting, geometry and requested size/aspect guidance. These are now one compact fixed guidance clause. The exact job-f plan measures 146 chat-templated tokens against 512 with all reviewed text retained.
- The pinned Diffusers Klein inpaint pipeline defaults `max_sequence_length` to 512 and accepts a supplied value; no architectural 512 check was found. N046 separates this installed-source inspection from the open GPU memory and quality questions.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| Compact versus reference FLUX projection | `editor.openai_images_routes.<route>.prompt_projection` | Existing variant/reference validator and listener capability match; selected compiler is called at A and B | All FLUX route examples and local profiles from Attempt 1 | Validated reference plan with compact and reference routes, reference A/B refusal tests | configurable |
| Candidate route budget choice | Each route's `flux_prompt_contract.max_tokens` and tokenizer identity | Each eligible FLUX candidate counts its own final text; one fit permits review; chosen route rechecked at registration/import | Existing FLUX route/listener profiles | Mixed-route success and 687-token reference-only refusal; trusted register/import failure test | safety-bound |
| Exact final compilation at A | Selected route `prompt_projection`; frozen destination reference projection | Both check A and dispatch call `compile_flux_correction_instruction` or `compile_flux_reference_instruction`; reference A also runs the route's V06 pipeline compiler; errors refuse before a bundle | Existing FLUX correction/reference profiles | Literal `{{REPAIRS}}` A/B parity, reference V06 refusal, job-f parity, placement parity and reference parity tests | safety-bound |
| Check B for reference route | Selected route `flux_prompt_contract.max_tokens` | Recompiles and counts exact reference text immediately before network call | Existing FLUX reference profiles | `test_reference_flux_check_b_stops_before_route_network_call` | safety-bound |
| Per-edit requirement and target text | Selected `flux_correction_compact_v1` | Validated plan bindings become linked requirement text and area in each change; exact mandatory coverage guard remains | Existing compact FLUX profiles | Red-apple/blue-pear binding-swap test; placement/region test | protocol-bound |
| Fixed curvature, occlusion, lighting, geometry, size/aspect guidance | Selected `flux_correction_compact_v1` template | Fixed safety guidance in deterministic template; job-f count checked with exact tokenizer | Existing compact FLUX profiles | Guidance-presence and 146-token job-f tests | safety-bound |
| Qualified ceiling `512` | Both route/listener `flux_prompt_contract.max_tokens`; backend `prompt_max_tokens` | Strict integer 1–512; 512 matches pinned Diffusers Klein default, with separate qualification required to raise it | Existing FLUX profiles | Non-default 384 propagation and 513 rejection tests from Attempt 1; renamed constant equality test | safety-bound |
| Retained compiler byte bound and fixed text | `flux_correction_compact_v1` / `flux_reference_compact_v1` | 262,144 UTF-8-byte protocol bound; no truncation; compiled text hashed | Existing projection revisions | Oversize/coverage tests and copied-source preservation mutation | protocol-bound |

### Exact stale inventory under decision-89 scopes

The changed implementation bytes and new `flux_prompt_preflight.py` enter the exact import closures. No historical report was edited or rebound. The stale latest bound artifacts remain:

| Scope | Exact report paths |
|---|---|
| FLUX base/service | `runs/r2-wp12b2/flux-base-dev/flux2-qualification.json`; `runs/r2-wp12b2/flux-service-dev/flux2-service-concurrency.json`; `runs/r2-wp12b2/flux-base-reference/flux2-qualification.json`; `runs/r2-wp12b2b/flux-service-reference/flux2-service-concurrency.json` |
| SDXL service prerequisite | `runs/r2-wp12b1/sdxl-service-4/sdxl-editor-service-concurrency.json` |
| Qwen base/service prerequisites | `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-1536x1024/qwen21-qualification.json`; `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-base-2048/qwen21-qualification.json`; `runs/r2-wp12b2f/g1-sol3-20260927-2359/qwen-service-1536x1024/qwen21-service-concurrency.json` |
| Latest HTTP | `runs/r2-d76-g1/20260928-093818/flux-http-reference/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-http-dev/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-http-native-mask/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-http-c06/flux2-http-qualification.json`; `runs/r2-d76-g1/20260928-093818/qwen-http-dev/qwen21-http-qualification.json` |
| Latest served capability | `runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-capability.json`; `runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-capability.json` |
| Latest served qualification companions | `runs/r2-d76-g1/20260928-093818/sdxl-images-edit/images-edit-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-images-edit-dev/images-edit-qualification.json`; `runs/r2-d76-g1/20260928-093818/qwen-images-edit-dev/images-edit-qualification.json`; `runs/r2-d76-g1/20260928-093818/flux-images-edit-reference/images-edit-qualification.json`; `runs/r2-d76-g1/20260928-093818/qwen-2048-images-edit/images-edit-qualification.json` |
| WP10 | `runs/wp13-vlm-requalification/evidence-manifest.json` |

GPU/served qualification, end-to-end correction image quality and human visual review remain `not_run`. The separate Qwen-Image Images Edit pre-authorization prompt gap remains open and outside decision 100.

### Attempt 2 verification

- Full CPU suite, fresh `--basetemp=.tmp/flux-budget-a2-final-6`, project-local `TMP`/`TEMP`, `.venv` only: **5039 passed, 28 skipped, 1 warning in 429.59s (0:07:09)**. The skips are Windows symlink/permission, Linux-only and absent-profile cases; no GPU or cloud test was run.
- Ruff check (`src tests scripts`): passed. Ruff format check: 355 files already formatted. Configured mypy: no issues in 148 source files. Scoped `git diff --check`: passed.
- Real project-local tokenizer: job-f compact instruction **146/512** chat-templated tokens; validated overlong reference probe **687/512** and refused before authorization. These are CPU text measurements, not image-quality evidence.
- Six copied-source mutations under `.tmp/flux-budget-a2-mutations-final2/` each verified its import origin and made its targeted test fail: `reference_a`, `compact_a_b`, `reference_a_b`, `binding`, `preservation`, `gate_a`. Original source and tests pass.

### Handoff

- **Current status:** Attempt 2 implementation and CPU/static validation complete; independent QA and GPU/served and visual qualification remain `not_run`.
- **What was already done:** Reproduced QA1 code paths, repaired reference A/B and trusted authorization guards, aligned A with final compilers, restored edit bindings and fixed guidance, relabeled the ceiling, updated N046 and the contract/prompt/editor documents, passed the full suite and static gates, and ran six copied-source mutation proofs.
- **What the next agent must do:** Independently review the changed code and test evidence; run authorized GPU/served requalification for the exact stale inventory and human visual review before release.
- **What must not be repeated:** Do not reuse job-f authorization, treat the 19-token probe or CPU token counts as visual success, rebind historical reports, or touch protected files and `runs/`.
