> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3-A1: reference-aware editor prompt compiler for the current pipeline

## Task brief

- **Name and role:** R3-A1, Developer and AI Engineer.
- **Host, model, agent definition:** Claude Code, Opus 5.5, `.claude/agents/opus-implementer-xhigh.md` (edits evidence-hashed editor modules). Tier 3, attempt 1, Claude-only mode (Codex is unavailable until 2026-10-10).
- **Difficulty and effort:** hard, high-effort. It changes the text sent to every reference-capable editor route and touches hash-scoped modules. It is not in the high-risk classes (no authorization or evidence-binding change), so there is no pre-mortem and one fresh Claude reviewer at least as strong as the implementer.
- **Skills:** `config-audit`, `handoff-report`.
- **Branch and worktree:** `r3-auto-retrieval-20261006`, at `.tmp/worktrees/r3-auto-retrieval`, base `3c82ebe`.
- **User decisions:** 155, 156 and 157 (2026-10-06). The design is in [R3_AUTO_RETRIEVAL_DESIGN.md](R3_AUTO_RETRIEVAL_DESIGN.md), sections 1, 3.6 and 8. The research is in [N058](../docs/note/N058-editor-reference-prompting.md). The code map is in [R3_AUTO_RETRIEVAL_CODEMAP.md](R3_AUTO_RETRIEVAL_CODEMAP.md).

## Objective

Every editor call that carries references names each input image by its sent position, using the editor's documented convention. Each editor also has a defined no-reference form. This applies to the current correction pipeline now (curator bundles and explicit references). Automatic retrieval (A2/A3) will reuse the same compiler later.

## Current status

REVIEWING. Attempt 1 is implemented and CPU-verified (see Attempt 1 below); it waits for one fresh Claude reviewer.

## What was already done

- Research N058: the per-editor conventions, templates and limits, with evidence classes.
- The code map: today's Qwen V06 and Gemini text uses opaque `REFERENCE:<asset_id>` ids with no ordinal (`edit_compiler.py:179-186`, `:206-226`; `gemini_editor.py:516-529`). The FLUX reference prompt already uses "image N" but with negative "Never take" lines (`flux_reference_prompt.py:34-108`). The only reference description is "Approved {role}." (`support_assembly.py:1002`).

## Required behaviour

1. **One deterministic compiler module.** Its input is the final ordered list actually sent to the route: the source first, then the references. Per reference it takes:
   - the index (its sent position; the source is 1);
   - the category noun;
   - at most one discriminator, used only when two sent references share a noun;
   - the role (object, identity, landmark, style, as the existing role taxonomy allows);
   - the fit text from the plan (placement, scale, orientation, lighting), where the plan has it.

   The output is the route-specific prompt text. Byte-identical input gives byte-identical output.
2. **Source of the category noun.** Use a truthful existing source: the entity text of the ledger requirement(s) that the reference is bound to (destination binding → requirement ids), or a curated display label if the bundle carries one. Never invent a noun, and never infer one from a filename. If no truthful noun exists, refuse with a precise reason rather than emit a vague prompt.
3. **Rules** (N058, design §3.6):
   - indexes equal the sent order;
   - never emit an index for an unsent or dropped reference;
   - objects without a reference get text only;
   - a reference's appearance is never restated;
   - one positive preservation clause;
   - no plan ids or asset ids in editor text;
   - when references change, recompile — never patch the text.
4. **Per-editor adapters:**
   - **Qwen-Image-2.1 (Images Edit):** `<image1>` is the canvas and `<imageN>` names each reference. With 0 references, no tags; write "the image". The per-endpoint setting `reference_tag_style` is `qwen_angle` (`<imageN>`) or `picture_n` ("Picture N"). The A/B that picks the default is a later GPU run (A5), so set the dev profile explicitly to `qwen_angle` and record it as provisional.
   - **FLUX.2 Klein:**
     - Rewrite the existing reference projection wording to positive phrasing: "Edit image 1 …", "the {noun} from image N {fit}", "Keep … unchanged". Keep the "do not copy reference background" intent, phrased positively.
     - The no-reference compact form stays unchanged unless it violates a rule.
   - **Gemini:** use ordinal or "image N" wording consistently in the interleaved labels and the final text ("IMAGE 2 OF 3: …"), with no ids. The no-reference form is Google's inpainting template shape. The Gemini qualified reference count stays 0; this changes only wording.
   - **SDXL:** no references (cap 0). Add an optional `negative_prompt`, configured per route, off by default in every profile, validated (length within the CLIP token guard). Do not change the existing final-state caption logic.
5. **Integration and evidence.**
   - Route the existing `prompt_projection` registry (`openai_images_editor.py`) and the Gemini `_input_blocks` through the compiler.
   - Every place that hashes or records the prompt text keeps recording the exact text sent. Evidence must show the compiled text, the tag style, and the ordered list of image hashes with their indexes.
   - Bump prompt-projection identifiers or versions where the wording changes, so that old evidence is not silently reinterpreted. List every evidence hash scope touched.
6. **Prompt contracts and docs.** Update `prompts/editor/` (a per-editor appendix) and `prompts/README.md` at acceptance (docs once, decision 113). In intermediate attempts, record wording only in this task file.

## Configuration impact

| Setting | Schema and source | Profiles |
|---|---|---|
| per-route `reference_tag_style` (`qwen_angle` / `picture_n`) for Qwen Images Edit routes; FLUX and Gemini have fixed documented conventions (protocol-bound, justify) | route config model in `config.py` | dev and every Qwen route example; explicit, no hidden default for a material setting |
| optional SDXL `negative_prompt` (absent or empty = none) | SDXL route config | dev, linux-h200, SDXL examples: explicit empty/absent with a comment |
| prompt projection version identifiers | protocol-bound constants | evidence; listed in the audit |

Every new value needs validation, a profile entry and a non-default override or failure test.

## Acceptance criteria

1. A tracked CPU test table covers, per editor:
   - 0, 1, 2 and N references;
   - partial (some objects have no reference);
   - a dropped reference never indexed;
   - a duplicate noun gets a discriminator;
   - deterministic output;
   - no ids in the editor text;
   - refusal when no truthful noun exists;
   - the tag-style override.
2. Hypothesis property: for any ordered sent list, the set of indexes in the text equals {1..N}, with no gaps and none beyond N.
3. Existing route, evidence and qualification tests are updated with a stated reason wherever the prompt text legitimately changes. No test is weakened.
4. ruff, ruff format, flake8 and mypy pass on the CI scope. The delta tests run at `-n 2` at most. 3-10 targeted mutants run with `-o pythonpath=<tree>` and an import-origin assertion.
5. The Configuration audit table and the literal classification are complete. The list of touched evidence hash scopes is given for the PM's requalification at the R3 merge.

## Constraints and security cautions

- **Worktree only.** The main checkout is read-only (GPU requalification and R3-P are running elsewhere).
- **Environment.** Use the canonical `.venv`, read-only. Set `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. Run pytest with `-o pythonpath=<worktree>/src`, `--no-cov -p no:cacheprovider` and `--basetemp`. TEMP and TMP go under `<worktree>/.tmp/`.
- **No live calls.** No installs, network, GPU or provider calls. `.secrets/` is never touched. No commits. Never run the full suite.
- **No adjacent work.** Do not implement retrieval, allocation or trigger logic (that is A2/A3). Do not change reference caps or qualification evidence.
- **Overlap with R3-P.** R3-P (branch `r3-bounded-drift-20261006`) edits the verifier, gate and preservation code. Avoid editing those modules. If you must touch `support_assembly.py`, keep the change minimal and list it for merge.

## Handoff

Append "Attempt 1" here. Include:
- the result;
- the checks table;
- the test table;
- the Configuration audit with literal classes;
- the hash-scope impact;
- the exact prompt wording per editor, with and without references;
- the not_run items, for example the live tag A/B;
- the four labels: Current status, What was already done, What the next agent must do, What must not be repeated.

## What must not be repeated

The N058 research and the code mapping.

## Research required before code

Added by the attempt-1 implementer: the brief predates the 2026-10-06 research rule (main `cdecd3c`). N058 answers the per-editor conventions; these questions were still open:

1. How our served Images Edit runtimes pass the prompt and the ordered images, and whether the installed `QwenImage21Pipeline` injects `<imageN>` tags that a prompt tag would duplicate or contradict.
2. Whether `<imageN>` or "Picture N" collides with a reserved token of the pinned Qwen tokenizer (our admission guard refuses added tokens).
3. The SDXL CLIP token limits for the negative-prompt guard, and how the installed SDXL inpaint pipeline treats an absent, empty or over-long negative prompt.
4. Whether the OpenAI Images Edit protocol (SDK 3.13.0) has a negative-prompt field.
5. The google-genai request shape for interleaved text and image parts at the installed version.
6. Which truthful noun source the current contracts carry for a reference.

## Attempt 1

### Research evidence

Recorded before the first code change. N058 rows are cited, not repeated.

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Qwen-Image-2.1 index convention | N058 §2 (ComfyUI Qwen-Image-2.1 doc; `Qwen-Image-2.1-PE-I2I/system_prompt.txt` lines 57-61) | raw (N058) | `<image1>` is the canvas, `<imageN>` names each reference; with one image use no tag and say "the image"; state each image's role; one blanket preservation clause; do not describe a referenced identity in words. | documented |
| Alternative Qwen wording | N058 §2 (SGLang cookbook `Qwen-Image-2.1.md`) | raw (N058) | The SGLang demo uses "Picture 1", "Picture 2" in upload order. Which wording an endpoint expects is unresolved (N058 R-1), so `reference_tag_style` stays per endpoint and provisional until A5. | documented |
| Does the installed pipeline inject image tags? | `.venv` diffusers `0.41.0.dev0`, commit `e0118ade2f60234c41bacf40330a7e2f61108849`, `pipelines/qwenimage21/pipeline_qwenimage21.py` lines 216-219 and 252-258 | raw | The image-conditioned template begins `<image1><|vision_start|><|image_pad|><|vision_end|>` and appends ` <imageN><|vision_start|>...` for N = 2..len(image). The tags are literal text before each vision block; the prompt is inserted unparsed after them. A prompt `<imageN>` therefore repeats the label the model sees beside image N (alignment, not a second image). The line-209 comment mentions "Picture 1" but the code injects `<imageN>`. | source-verified |
| Our managed Qwen runtime order and prompt | repo `b442c24`: `qwen21_editor.py` lines 96, 421, 461, 1008-1060 | raw | WeeLLM streams the components; the pipeline class is the diffusers `QwenImage21Pipeline` (checked by name). Conditions are `[source, *references]`; the prompt is the served transport prompt verbatim. | source-verified |
| Served Images Edit order and prompt | repo `b442c24`: `images_edit_endpoint.py` lines 360-361, 391, 447; `openai_images_editor.py` lines 1143-1144 | raw | The client uploads the source then each reference in request order; the endpoint maps `image[0]` to the source and `image[1:]` to references in upload order, and passes the prompt verbatim (`transport_prompt`). Sent index N therefore equals request position N. | source-verified |
| External SGLang / vLLM-Omni Qwen templates | not inspected (external runtimes) | n/a | Unknown whether they inject `<imageN>` or "Picture N". The SGLang example profile is set to `picture_n` because its cookbook uses that wording; this is provisional, settled only by A5. | assumption |
| Is `<imageN>` a reserved Qwen token? | project-local `models/editors/qwen-image-2.1/official/processor/tokenizer.json` (sha256 `aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4`, 11,422,654 bytes), `tokenizers` 0.23.2; probe `.tmp/r3a1/research_qwen_tokens.py` (deleted after use) | experiment | 26 added tokens; the only image-like one is `<|image_pad|>`. `<image2>` encodes as `<`, `image`, `2`, `>`; "Picture 2" as three ordinary tokens. Neither is refused by the added-token admission guard. | experiment |
| FLUX.2 Klein reference wording | N058 §3 (BFL multi-reference and prompting guides) | raw (N058) | "image N" by position, base image first, say what each image supplies, "FLUX.2 does not support negative prompts", write "keep X" instead of "no X". The pipelines carry order positionally (per-image time offset), with no text index. | documented, source-verified |
| Gemini wording | N058 §4 (`ai.google.dev/gemini-api/docs/image-generation.md.txt`) | raw (N058) | Ordinal or "image N" wording; inpainting template "Using the provided image, change only the [element] to [description]. Keep everything else in the image exactly the same, preserving the original style, lighting, and composition." Qualified reference count stays 0 (N051). | documented |
| google-genai interleaved request shape | `.venv` google-genai `2.23.0` (`google/genai/version.py`): `_gaos/types/interactions/interactionsinput.py` lines 27-31, `content.py` lines 35-42, `textcontent.py` line 31, `imagecontent.py` line 53 | raw | `input` accepts `List[ContentParam]`; `ContentParam` is a union including `TextContentParam {type: "text", text}` and `ImageContentParam {type: "image", data (base64), mime_type, resolution?, uri?}`. An ordered list mixing text and image blocks is the typed shape `_input_blocks` already sends; only the text values change. | source-verified |
| SDXL CLIP token limits | project-local `models/editors/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e/tokenizer/tokenizer_config.json` and `tokenizer_2/tokenizer_config.json`; N058 §5 | raw | `model_max_length` is 77 for both tokenizers. The existing guard (`local_editor._require_prompt_within_encoder_limits`) reads that attribute from the loaded pipeline and refuses instead of truncating. | source-verified |
| SDXL inpaint negative-prompt behaviour | diffusers `e0118ade...`, `pipelines/stable_diffusion_xl/pipeline_stable_diffusion_xl_inpaint.py` lines 546-552, 555-570, 576-587, 1099; snapshot `model_index.json` | raw | `negative_prompt=None` with `force_zeros_for_empty_prompt` (true in our snapshot) gives zero negative embeddings; an empty string is encoded as text (a different result). A negative prompt must match the prompt type and batch size. It is tokenized with `truncation=True` to the prompt length (77) with no warning. So: absent or empty must pass no argument (today's outputs unchanged); a set value must be counted and refused when too long, and passed as a list of batch length. | source-verified |
| Does Images Edit carry a negative prompt? | `.venv` openai `3.13.0`, `openai/resources/images.py` lines 129-154 | raw | `images.edit` has no negative-prompt parameter; our served endpoint allowlists only `seed` and `strength` extensions (`images_edit_endpoint.py` line 74). A client-side field would be a private protocol extension; the SDXL inference settings (steps, guidance, strength) already live on the serving listener. | source-verified |
| Truthful noun source in current contracts | repo `b442c24`: `audit_plan.py` lines 41-49, 166-174; `references.py` lines 372-387; `support_assembly.py` lines 910-1012; ledger excerpts in `tests/unit/test_planner_binding.py` lines 33-40 | raw | ENTITY requirements carry verbatim excerpt text ("cup", "a fox"). A reference binding records only requirement ids; no curated display label reaches correction (`ReferenceBinding` has none). The bound ENTITY text (or the ENTITY a bound requirement depends on) is therefore the only truthful noun today; a curated label is for A2/A3. | source-verified |
| Unverified claims | N058 "Validation still required" 1-5 | n/a | Not run here: the A5 live A/B of `qwen_angle` versus `picture_n`; whether index naming improves binding on any editor; positive FLUX phrasing versus the old lines; Gemini ordinal wording (count stays 0); any SDXL negative-prompt quality effect. | not_run |

### Result

Implemented, CPU-verified, not live-verified. One deterministic compiler (`src/image_correction/reference_prompt_compiler.py`) renders every reference-capable editor prompt from the final ordered sent list (source = image 1, then the references in request order, then a Gemini region guide). All Images Edit routes and the Gemini adapter now send exactly the compiled text; the bound instruction hash is the hash of the sent text.

- **Noun source.** `EditorReferenceBinding.subject` (new, optional, omitted from dumps while unset). Support assembly binds it from the plan's ENTITY requirement text, or from the one ENTITY a bound requirement depends on (`reference_subject`). No ENTITY gives `reference_subject_missing` at compilation; the noun is never invented and never taken from an asset name.
- **Rules enforced.**
  - Indexes equal the sent order. A dropped reference is never indexed, because the compiler sees only the sent list.
  - A collision-only ordinal discriminator ("first hat", "second Hat"), with words up to 69. Above 69, or when a discriminated name equals another subject, the result is `reference_discriminator_unavailable`.
  - Objects without a reference are text only.
  - The role phrase never restates appearance: `role_description` stays out of the text.
  - One positive preservation clause; no ids.
  - Recompile, never patch: routes recompile and require equality; otherwise `openai_images_instruction_invalid` or `gemini_instruction_binding_invalid`.
- **Fail-closed invariant.** The compiler is the only source of index tokens.
  - Plan text that names an index in any recognised convention is refused (`prompt_index_token_in_plan_text`). The recognised conventions are `<imageN>`, image/img/picture/reference N, with NFKC, removal of format characters and casefolding.
  - The compiled index set must equal the sent positions (`prompt_index_set_invalid`), scanned line by line (self-review fix below).
- **Adapters.**
  - Qwen `qwen_image_indexed_v1`, with a per-route `reference_tag_style`: `qwen_angle` or `picture_n`.
  - FLUX `flux_reference_compact_v2`, in positive wording.
  - Gemini `GEMINI_INDEXED_V1`, with "IMAGE n OF T" captions; the single-image form uses the shape of Google's inpainting template.
  - SDXL: an optional listener `negative_prompt`, off in every profile. It is server-side only, because Images Edit SDK 3.13.0 has no such field.
- **Evidence.**
  - Qwen evidence is now `openai_images_edit_probe_v7`: it records the projection and the tag style. v6 is limited to the V06 contract.
  - FLUX reference evidence (v5) names `flux_reference_compact_v2`.
  - The candidate summary records `editor_prompt`: the exact text, the tag style, and the ordered image hashes with their 1-based indexes and captions. Indexed prompts and `SDXL_CLIP_V1` are recorded; V06 and `FLUX_CORRECTION_COMPACT_V1` keep their earlier summary shape. The new SDXL template also changes `compiled_instruction_sha256`.
  - The qualification reference case records the sent text.

**Self-review fix (this session).**
- **Bug class:** line-break adjacency between plan text and template text.
  - **Root cause:** the whole-text index scan joined a plan text that ends in an index word ("... of the picture") to the next numbered change line ("2. Add ..."). It read "picture 2" and refused a valid plan with `prompt_index_set_invalid`. The probe reproduced this for all four editors at 0 references with a text-only second edit.
  - **Fix:** `compiled_image_indexes` scans each line, because no compiler token spans a line. Plan texts keep the whole-text guard, so "image\n2" inside one plan text is still refused.
  - **Sibling sweep:** mid-line plan-text boundaries are " For:", " Area:", " Use the", "." and " shows the". None starts with a digit. Line starts are "- " and "N. ", and roster names follow "the ". No other adjacency forms a token.
  - **Tests:** a parametrized test (4 editors × 4 endings), a unit test of the scanner, and a property dimension that varies the region-text ending.
- **Second class:** an ambiguous discriminated name (subjects "hat", "hat", "first hat").
  - **Fix:** it is refused as `reference_discriminator_unavailable`.
  - **Test:** the name-uniqueness check in the property.

### Changed files

- **New:**
  - `src/image_correction/reference_prompt_compiler.py`
  - `tests/unit/test_reference_prompt_compiler.py`
  - `tests/unit/test_r3a1_prompt_settings.py`
- **Source:**
  - `candidate_coordinator.py`, `config.py`, `correction_pipeline.py`, `correction_production.py`
  - `edit_compiler.py`, `editor_contracts.py`, `editor_service.py`, `editor_smoke.py`
  - `external_openai_services.py`, `flux2_private_http.py`, `flux_prompt_preflight.py`, `flux_reference_prompt.py`
  - `gemini_correction_route.py`, `gemini_editor.py`, `gemini_reference_smoke.py`, `gemini_smoke.py`
  - `images_edit_capacity_one_qualification.py`, `images_edit_qualification.py`, `images_edit_served_evidence.py`
  - `local_editor.py`, `openai_images_correction_route.py`, `openai_images_editor.py`
  - `qwen21_qualification.py`, `support_assembly.py`
- **support_assembly.py:** the change is minimal. It binds `subject=reference_subject(...)` and moves the existing `requirement_ids` tuple into a local. List it for the R3-P merge.
- **Profiles:**
  - `configs/dev.yaml`, `configs/linux-h200.yaml`
  - `configs/external-sglang-qwen-image-2-1.example.yaml`
  - `configs/external-vllm-omni-flux2-klein.example.yaml`, `configs/external-vllm-omni-flux2-klein-9b.example.yaml`
  - `configs/r1-c06-three-route-evaluation.example.yaml`, `configs/r1-gemini-planner-e2e.example.yaml`, `configs/r1-private-flux-evaluation.example.yaml`, `configs/r1-white-mug-e2e.example.yaml`
  - `configs/services/editor-sdxl.example.yaml`, `configs/services/editor-sdxl-b3.example.yaml`, `configs/services/editor-sdxl-b3-single-gpu.example.yaml`
- **Existing tests updated:** see the table below.
- **Not touched:**
  - `docs/note/README.md` and `docs/note/N059-*`, which belong to another agent;
  - the verifier, gate and preservation modules (R3-P);
  - `prompts/`, `README.md` and `docs/` (docs once, at acceptance).

### Checks

| Check | Command (canonical `.venv`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, TEMP/TMP in `<worktree>/.tmp/os`) | Result |
|---|---|---|
| ruff | `python -m ruff check src tests scripts` | pass |
| ruff format | `python -m ruff format --check src tests scripts` | pass (448 files) |
| flake8 | `python -m flake8 src tests` | pass |
| mypy | bare `python -m mypy` (cache in `.tmp/r3a1/mypy-cache`) | pass, 173 source files |
| Compiler table and properties | `pytest -o pythonpath=<wt>/src --no-cov -p no:cacheprovider tests/unit/test_reference_prompt_compiler.py` | 172 passed |
| Hypothesis explore | the same file, `-k property --hypothesis-profile=explore` | 2 passed (2,000 examples each) |
| Delta batch A (97 files that import changed modules), final bytes | `pytest ... -n 2 @listA` | 17 failed (environment, identical at HEAD), 8,109 passed, 8 skipped in 927.90 s |
| Delta batch B (31 config-loading files) | `pytest ... -n 2 @listB` | 1,377 passed, 18 skipped (Linux-only or symlink skips) |
| Late additions | `test_r3a1_prompt_settings.py`, `test_images_edit_mock_contracts.py` after the two appended tests | 48 passed (`-n 2`). The Qwen v7 test derives a supported WeeLLM Qwen route from the FLUX one, because `route_config("sglang_diffusion")` is refused by design (the SGLang Qwen prompt mapping is unsupported). Lint and mypy were rerun on the final bytes. |
| Baseline of the environment failures | the same 17 tests against the exported HEAD (`b442c24`) tree | 17 failed with the identical `ProjectPathError` (pre-existing: the worktree has no `.venv`) |
| Targeted mutants | `.tmp/r3a1/run_mutants.py` (scratch, deleted after use): a copied `src` tree per mutant, `-o pythonpath=<copy>`, origin plugin, focused tests, `-n 0` | 10 of 10 killed, 0 survived, 0 invalid (each run asserted the copied-tree import origin) |

### Targeted mutants

Each mutant ran in its own copied `src` tree with `-o pythonpath=<copy>`, a scratch origin plugin that stops the run unless `image_correction` imports from the copy, focused tests only, `-n 0` and `-x`.

| Mutant | Mutation | Focused tests | Verdict |
|---|---|---|---|
| M1-ordinal-bound | `reference_prompt_compiler._ordinal`: the 69 upper bound widened by one | compiler `-k ordinal` | killed (1 failed, 14 passed, 156 deselected in 16.41s) |
| M2-final-name-collision | `_named_references`: the final-name uniqueness check removed | compiler `-k "collid or discriminat or property_compiled"` | killed (1 failed, 1 passed, 168 deselected in 19.44s) |
| M3-line-scan | `compiled_image_indexes`: per-line scan replaced by a whole-text scan | compiler `-k "numbered_change_line or compiled_image_indexes or property"` | killed (1 failed, 153 deselected in 37.74s) |
| M4-subject-guard | plan-text guard: the bound subject no longer scanned | compiler `-k "guarded or plan_text"` | killed (1 failed, 55 passed, 109 deselected in 11.87s) |
| M5-route-tag-style-validator | `config.py`: the Qwen-only tag-style rule removed | `test_r3a1_prompt_settings.py -k tag_style` | killed (1 failed, 1 passed, 18 deselected in 31.20s) |
| M6-adapter-instruction-equality | `openai_images_editor`: the recompile-and-compare check removed | `test_openai_images_editor.py::test_invalid_instruction_and_input_bytes_fail_before_transport` | killed (1 failed in 113.34s (0:01:53)) |
| M7-negative-prompt-kwarg | `local_editor`: the negative-prompt kwarg always omitted | `test_r3a1_prompt_settings.py -k negative` | killed (1 failed, 13 passed, 9 deselected in 29.00s) |
| M8-negative-prompt-fits | `local_editor`: the CLIP-length fit check always true | `test_r3a1_prompt_settings.py -k "negative or load"` | killed (1 failed, 14 passed, 9 deselected in 30.41s) |
| M9-omit-unset-negative-prompt | `config.py`: the omit-when-null serializer removed | `test_r3a1_prompt_settings.py` | killed (1 failed, 1 passed in 23.59s) |
| M10-v7-evidence-tag-style | `openai_images_editor`: the v7-iff-tag-style evidence rule removed | `test_images_edit_mock_contracts.py -k v7` | killed (1 failed, 22 deselected in 68.09s (0:01:08)) |

### Test table (acceptance 1 and 2)

| Criterion | Tests (`tests/unit/test_reference_prompt_compiler.py` unless named) |
|---|---|
| 0, 1, 2 and 5 references per editor (Qwen `qwen_angle`, Qwen `picture_n`, FLUX, Gemini): indexes, no ids, no appearance text, one preservation clause, determinism after a dump/validate round trip with an equal sha256 | `test_each_editor_names_exactly_the_sent_positions` (parametrized over editors and counts) |
| Exact text, with and without references | `test_qwen_tag_styles_name_the_canvas_and_each_reference`, `test_qwen_without_references_has_no_tag_and_says_the_image`, `test_flux_reference_text_is_positive_and_names_the_native_mask`, `test_gemini_single_image_uses_the_inpainting_template_shape_without_captions`, `test_gemini_captions_and_text_name_references_and_the_guide_by_position`, `test_gemini_guide_without_references_indexes_the_source_and_guide` |
| N = 64 references | `test_sixty_four_references_with_one_noun_are_all_discriminated` ("sixty-fourth hat") |
| Partial (an object without a reference) | `test_partial_reference_use_keeps_a_text_only_edit_without_indexes` (placement region, text-only edit) |
| Dropped reference never indexed | `test_a_dropped_reference_is_never_indexed` |
| Duplicate noun gets a discriminator | `test_colliding_subject_nouns_get_ordinal_discriminators_only_on_collision`, `test_a_discriminated_name_that_equals_another_subject_is_refused`, `test_ordinal_words`, `test_ordinal_refuses_out_of_range` |
| Refusal when no truthful noun | `test_a_reference_without_a_truthful_subject_is_refused`; `test_reference_subject_comes_only_from_one_entity_text` (ENTITY, dependency, ambiguous, missing, too long, control character); `test_reference_subject_accepts_a_plain_string_kind` |
| Roles and bindings | `test_each_sendable_role_has_a_usage_phrase`, `test_a_reference_role_without_an_editor_phrase_is_refused`, `test_an_edit_naming_an_unsent_binding_is_refused` |
| Tag-style override | `test_qwen_tag_styles_name_the_canvas_and_each_reference` (`picture_n`), `test_qwen_refuses_an_unsupported_tag_style`, `test_images_edit_route_dispatch_applies_the_configured_tag_style`; `test_r3a1_prompt_settings.py::test_qwen_route_accepts_the_picture_n_override` and the refusals |
| Plan text naming an index | `test_plan_text_that_already_names_an_image_index_is_refused` (13 shapes × 4 editors), `test_every_plan_text_field_is_guarded`, `test_plan_text_without_an_index_token_is_accepted` |
| Line-break adjacency (self-review) | `test_an_index_word_before_a_numbered_change_line_is_not_a_token`, `test_compiled_image_indexes_still_reads_every_line` |
| Hypothesis: the index set equals {1..N} | `test_property_compiled_text_names_exactly_the_sent_positions` (editors, 0-6 nouns with collisions, guide or mask, text-only edit, region endings); `test_property_plan_text_is_refused_exactly_when_it_names_an_index` |
| Transports and bounds | `test_projection_specific_transports_are_refused`, `test_compiled_instruction_for_text_refuses_unknown_ids_and_bad_sizes` |
| Evidence record | `test_editor_prompt_record_binds_text_style_and_ordered_image_hashes`, `test_earlier_prompts_keep_their_summary_shape` |
| Route dispatch and SDXL | `test_images_edit_route_dispatch_applies_the_configured_tag_style`, `test_sdxl_clip_projection_binds_its_text_and_refuses_references` |
| SDXL negative prompt | `test_r3a1_prompt_settings.py`: `test_tracked_profiles_declare_the_tag_style_and_keep_the_negative_prompt_off`, `test_unset_optional_keys_leave_the_settings_dump_unchanged`, `test_sdxl_negative_prompt_override_and_its_bounds`, `test_negative_prompt_differing_between_listener_mirrors_is_refused`, `test_negative_prompt_applies_only_to_a_managed_sdxl_listener`, `test_managed_service_passes_the_negative_prompt_to_the_worker_launch`, `test_live_smoke_backend_and_digest_follow_the_negative_prompt`, `test_sdxl_backend_config_refuses_an_invalid_negative_prompt`, `test_sdxl_sends_the_negative_prompt_only_when_configured`, `test_sdxl_refuses_and_unloads_a_negative_prompt_the_encoder_would_truncate`, `test_worker_launch_reconstructs_the_negative_prompt` |
| v7 evidence | `test_images_edit_mock_contracts.py::test_qwen_evidence_binds_its_tag_style_only_in_v7`, `::test_a_reference_route_config_requires_a_position_indexed_projection`; `test_r3a1_prompt_settings.py::test_a_reference_route_requires_a_position_indexed_projection` |

### Existing tests updated (each with its reason; none weakened)

| File | Change and reason |
|---|---|
| `test_flux_reference_prompt.py`, `test_flux_correction_prompt_budget.py`, `test_flux2_private_http.py`, `test_openai_images_production_and_geometry.py`, `test_images_edit_qualification.py` | Wording: "Use images 2, 3." and "Image 2 (role)" became "Use the {noun} from image 2 …" and "Image 2 shows the {noun}." (v2). The assertions are now exact substrings of the new text. Fixtures with no truthful noun now pass one. |
| `test_flux_correction_prompt_budget.py` | The V06 `{{VAR}}` check-A test became the v2 refusal its check A now mirrors: an index token in plan text. v2 carries `{{VAR}}` verbatim (residual R6). |
| `test_openai_images_editor.py`, `test_openai_images_route_fields.py`, `test_images_edit_mock_contracts.py`, `test_external_openai_services.py`, `test_wp12_b2b_settings.py` | Qwen routes require `qwen_image_indexed_v1` plus a tag style. FLUX reference routes require v2. The V06 instruction is now refused by an Images Edit adapter instead of being re-projected. Reference routes without an indexed projection are refused. |
| `test_images_edit_qualification.py`, `test_images_edit_capacity_one_qualification.py`, `test_b3_tls_qualifier.py` | Qwen evidence is v7 with `reference_tag_style`. The Qwen reference case exercises `qwen_image_indexed_v1` (V06 has no indexed form). `_load_with_binding` passes the tag style. The reference-case projection test now compares FLUX v2 against Qwen indexed and adds V06 to the projections not exercised. |
| `test_images_edit_endpoint.py` | The loopback client tests pass the route-compiled instruction (`compile_images_edit_instruction` with the config's projection and tag style), the only text an adapter now accepts. |
| `test_gemini_editor.py`, `test_gemini_reference_smoke.py` | Gemini sends the compiled captions and text. Preflight and the held-text comparisons use `compile_gemini_instruction`. |
| `test_openai_images_production_and_geometry.py`, `test_support_assembly.py` | `_reviewed_plan`/`_request` gained an optional `reference_subject` (default unchanged). The production reference fixture binds the ENTITY "target item", since a plan without one is now refused before transport. The route-compiler identity check became a behavioural equality. |
| `test_wp8_evaluation.py` | The reference profile selects v2 and widens its listener's `flux_prompt_projections` to include v2 (dev's listener keeps the v1 list its evidence binds). |
| `test_qwen_prompt_preflight.py`, `test_correction_production.py` | The Qwen budget route carries its tag style. Production subjects come from the plan. The lint-only change shares one test double. |
| `test_evidence_hash_scopes.py` | `correction_production` no longer imports the thin `flux_reference_prompt` wrapper; the expectation records that. |

### Configuration audit

| Value | Configuration path and schema | Validation | Example or profile | Override or failure test | Literal class |
|---|---|---|---|---|---|
| Qwen image tag style | `editor.openai_images_routes.<id>.reference_tag_style` / `editor.openai_images.reference_tag_style`, `Literal["qwen_angle","picture_n"]` (`config.py`) | Key required on every Qwen route (no default); refused on any other variant; omitted from dumps when null | dev: 3 Qwen routes `qwen_angle` (provisional, A5); SGLang example `picture_n` | `test_r3a1_prompt_settings.py`: tracked profiles, `picture_n` override, 5 refusals, missing key; mutant M5 | configurable |
| Route tag style (runtime) | `OpenAIImagesEditConfig.reference_tag_style` from `openai_images_config_from_settings` | Same rule; must equal the v7 evidence's | derived from the route | `test_qwen_evidence_binds_its_tag_style_only_in_v7`; `_load_with_binding` | configurable |
| Prompt projections | `prompt_projection` values `qwen_image_indexed_v1`, `flux_reference_compact_v2` (`config.py`, `openai_images_editor.PromptProjection`) | Qwen requires indexed; FLUX reference requires v2; any reference route requires an indexed projection; v1 FLUX reference retired for routes and evidence | dev Qwen routes; FLUX examples; r1-private-flux | `test_wp12_b2b_settings.py`, `test_openai_images_route_fields.py`, both reference-route tests | protocol-bound |
| Listener projections | `local_services.<flux>.flux_prompt_projections` accepts `flux_reference_compact_v2` (keeps v1 for bound listener evidence) | A route's projection must be in its managed listener's list | r1-private-flux `[v1 compact, v2]`; dev unchanged `[v1, v1]` | `test_wp8_evaluation.py` fixture; existing binding tests | protocol-bound |
| SDXL negative prompt | `editor.local.negative_prompt` and its `local_services` mirror (`LocalEditorSettings`) | ≤1,024 characters, non-blank, printable, single line; "" means null; only on a managed SDXL listener; mirrors must agree; omitted from dumps when null (settings hash unchanged) | null with a comment in dev, linux-h200, 4 r1 examples, 3 `services/editor-sdxl*` examples | override and bounds, mirror refusal, FLUX refusal, dump omission; mutants M7, M8, M9 | configurable |
| SDXL negative prompt (backend) | `SdxlBackendConfig.negative_prompt`, editor-service factory, worker launch JSON, `editor_smoke._backend_config` | Re-validated; load refuses (`setup_required`) when it exceeds either CLIP tokenizer's `model_max_length`; kwarg absent when null, else a list of batch length | from the listener | backend refusals, pipeline fake, load refusal, worker wire, smoke digest | configurable |
| `SDXL_NEGATIVE_PROMPT_MAX_CHARACTERS = 1024` | `config.py` | Parser bound; the 77-token CLIP guard is the real limit | n/a | 1,025-character refusal | protocol-bound |
| `MAX_REFERENCE_SUBJECT = 256` | `editor_contracts.py` | Subject length bound, as for a transfer entry | n/a | "too long" row of the `reference_subject` table | protocol-bound |
| Evidence revision v7 | `QWEN_IMAGES_EDIT_EVIDENCE_REVISION` (`openai_images_editor.py`) | v7 iff a tag style is present; v7 only for Qwen with the indexed projection and contract | evidence files (requalify) | v7 test; mutant M10 | protocol-bound |
| Prompt ids | `FLUX_REFERENCE_COMPACT_V2`, `QWEN_IMAGE_INDEXED_V1`, `GEMINI_INDEXED_V1`, `SDXL_CLIP_V1` | `ROUTE_PROMPT_IDS` allowlist | n/a | unknown id refused | protocol-bound |
| Wording templates, role phrases, Gemini "IMAGE n OF T" captions | `reference_prompt_compiler.py` | Fixed documented conventions (N058); FLUX and Gemini have one documented convention, so they are not configurable | n/a | exact-text tests | protocol-bound |
| Ordinal words 1-69 | `reference_prompt_compiler.py` | Above 69 refused | n/a | ordinal table and refusal; mutant M1 | protocol-bound |
| `_MAX_PROMPT_UTF8_BYTES = 262,144` | `reference_prompt_compiler.py` | Same bound as V06 | n/a | `prompt_too_large` test | safety-bound |
| Index-token digit run `\d{1,9}` | `_INDEX_TOKEN` | Bounded so that `int()` cannot overflow; a longer run still matches and is refused | n/a | "IMAGE 12345678901" refused | safety-bound |
| English article stripping | `_ARTICLES` (`reference_prompt_compiler.py`) | Fixed English noun parsing; no translated inference | n/a | `test_reference_subject_comes_only_from_one_entity_text` | protocol-bound |
| SDXL CLIP template | `SDXL_CLIP_TEMPLATE_V1` (`local_editor.py`) | Fixed text template bound by `template_sha256` | SDXL routes | `test_sdxl_clip_projection_binds_its_text_and_refuses_references` | protocol-bound |
| Qwen tag-style vocabulary | `REFERENCE_TAG_STYLES` (`reference_prompt_compiler.py`) | Closed supported wire conventions; selected style is the configurable row above | Qwen profiles above | `test_qwen_refuses_an_unsupported_tag_style`, `test_qwen_tag_styles_name_the_canvas_and_each_reference` | protocol-bound |
| Route prompt-id membership | `ROUTE_PROMPT_IDS` (`reference_prompt_compiler.py`) | Closed compiler/provenance allowlist | n/a | `test_compiled_instruction_for_text_refuses_unknown_ids_and_bad_sizes` | protocol-bound |
| Recorded prompt-id membership | `RECORDED_PROMPT_IDS` (`reference_prompt_compiler.py`) | Indexed and SDXL text recorded; V06 and FLUX compact excluded | n/a | `test_editor_prompt_record_binds_text_style_and_ordered_image_hashes`, `test_earlier_prompts_keep_their_summary_shape` | protocol-bound |
| Model, device, workers, geometry, steps, seeds, timeouts, directories, lifecycle | unchanged | — | — | — | configurable |

No unclassified literal remains in the changed path. Test literals (placeholder nouns, colours, sizes) are `test-only`.

### Hash-scope impact (for the PM's requalification at the R3 merge)

- **Changed implementation bytes stale these scopes:** gemini-reference, flux-http, qwen-http, served (micro-batch), capacity-one, qwen-base, qwen-service, flux-service, sdxl-base, sdxl-service and the gemini_smoke implementation hash.
- **Scope lists:** `reference_prompt_compiler.py` was added to the flux-http, gemini-reference, gemini_smoke, served and qwen-http lists. flux-base is unchanged.
- **Evidence:**
  - Every Qwen Images Edit evidence file must be requalified as v7: v6 Qwen evidence no longer satisfies a Qwen route.
  - Every FLUX reference evidence file must be requalified with `flux_reference_compact_v2`, because v1 evidence no longer parses.
  - The dev Qwen and FLUX reference evidence must be requalified before any live use.
  - The PM's ignored `configs/evaluation/wp8-flux2-reference.local.yaml` in the main checkout (derived from dev) must widen its listener's `flux_prompt_projections` to include v2. It must then requalify (PM decision pending, P10).

### Exact prompt wording per editor

`{REPAIR}`, `{PROTECT}`, `{PRESERVE}`, `{CHANGE}` and `{REGION}` stand for the reviewed plan texts, inserted verbatim. "Use it for the component it shows" is the `component_evidence` role phrase; each role has one phrase that never describes appearance. FLUX reference-free correction (`flux_correction_compact_v1`) and the SDXL CLIP caption are unchanged.

**Qwen-Image-2.1, `qwen_angle`, 0 references:**

```text
Edit the image and change only what is listed.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION}
Keep these unchanged in the image:
- {PROTECT}
- {PRESERVE}
- the camera view, the composition and all other content.
Return one edited image showing the full scene.
```

**Qwen-Image-2.1, `qwen_angle`, 2 references:**

```text
Edit <image1>. It is the canvas; change only what is listed.
<image2> shows the hat. Use it for the component it shows; take only its crown shape.
<image3> shows the scarf. Use it for the component it shows; take only its stripe pattern.
Render each taken feature in <image1>'s viewpoint, lighting and occlusion. All other content, including the background, faces, pose and camera angle, comes from <image1>.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION} Use the hat from <image2> and the scarf from <image3>.
Keep these unchanged in <image1>:
- {PROTECT}
- {PRESERVE}
- the camera view, the composition and all other content.
Return one edited image showing the full scene of <image1>.
```

**Qwen-Image-2.1, `picture_n`, 0 references:**

```text
Edit the image and change only what is listed.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION}
Keep these unchanged in the image:
- {PROTECT}
- {PRESERVE}
- the camera view, the composition and all other content.
Return one edited image showing the full scene.
```

**Qwen-Image-2.1, `picture_n`, 2 references:**

```text
Edit Picture 1. It is the canvas; change only what is listed.
Picture 2 shows the hat. Use it for the component it shows; take only its crown shape.
Picture 3 shows the scarf. Use it for the component it shows; take only its stripe pattern.
Render each taken feature in Picture 1's viewpoint, lighting and occlusion. All other content, including the background, faces, pose and camera angle, comes from Picture 1.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION} Use the hat from Picture 2 and the scarf from Picture 3.
Keep these unchanged in Picture 1:
- {PROTECT}
- {PRESERVE}
- the camera view, the composition and all other content.
Return one edited image showing the full scene of Picture 1.
```

**FLUX.2 Klein reference projection v2, 0 references, no mask:**

```text
Edit image 1. It is the canvas; change only what is listed.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION}
Keep these unchanged in image 1:
- {PROTECT}
- {PRESERVE}
- the camera view, the composition and all other content.
Return one edited image showing the full scene of image 1.
```

**FLUX.2 Klein reference projection v2, 2 references, native mask:**

```text
Edit image 1. It is the canvas; change only what is listed.
The native mask marks the only area that may change.
Image 2 shows the hat. Use it for the component it shows; take only its crown shape.
Image 3 shows the scarf. Use it for the component it shows; take only its stripe pattern.
Render each taken feature in image 1's viewpoint, lighting and occlusion. All other content, including the background, faces, pose and camera angle, comes from image 1.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION} Use the hat from image 2 and the scarf from image 3.
Keep these unchanged in image 1:
- {PROTECT}
- {PRESERVE}
- the camera view, the composition and all other content.
Return one edited image showing the full scene of image 1.
```

**Gemini, 0 references, no guide:**

```text
Using the provided image, change only what is listed below.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION}
Keep these exactly the same:
- {PROTECT}
- {PRESERVE}
- everything else in the image, preserving the original style, lighting, and composition.
Return one edited image showing the full scene.
```

**Gemini, 2 references, region guide:**

```text
[caption before image 1] IMAGE 1 OF 4: the image to edit.
[caption before image 2] IMAGE 2 OF 4: reference for the hat.
[caption before image 3] IMAGE 3 OF 4: reference for the scarf.
[caption before image 4] IMAGE 4 OF 4: spatial guide for the areas to change.
[final text]
Using the provided images, edit image 1 and change only what is listed below.
Image 2 shows the hat. Use it for the component it shows; take only its crown shape.
Image 3 shows the scarf. Use it for the component it shows; take only its stripe pattern.
Render each taken feature in image 1's viewpoint, lighting and occlusion. All other content, including the background, faces, pose and camera angle, comes from image 1.
Image 4 is a spatial guide in image 1's coordinates: its light areas mark where the changes go and its dark areas mark content to keep. Use it only to locate the changes; the result keeps image 1's own colors and shows no guide markings.
Required outcomes:
- {REPAIR}
Changes:
1. {CHANGE} For: {REPAIR} Area: {REGION} Use the hat from image 2 and the scarf from image 3.
Keep these exactly the same in image 1:
- {PROTECT}
- {PRESERVE}
- everything else, preserving the original style, lighting, and composition.
Return one edited version of image 1 showing the full scene.
```

### not_run

- The A5 live A/B of `qwen_angle` versus `picture_n`, and every live, GPU or cloud run: out of scope. No GPU or provider calls were authorized.
- Whether index naming improves binding on any editor, positive FLUX phrasing against the old lines, and the quality effect of an SDXL negative prompt: all need live runs.
- The 17 environment-bound tests (15 in `test_editor_process.py`, 1 in `test_qwen21_capacity_one.py` and 1 in `test_flux2_private_http.py`): they need `<worktree>/.venv`. They fail identically at HEAD, so they are `not_run` here; CI covers them.
- The full suite (the brief forbids it).
- Linux-only and symlink tests: skipped on this Windows host.

### PM decisions pending (conservative choices made; user review)

- **P1.** The SDXL negative prompt is a listener setting, not an Images Edit request field. SDK 3.13.0 has no field, and a private field would be a protocol extension.
- **P2.** V06, SDXL and operator-declared routes with references are refused: they have no indexed form.
- **P3.** The SGLang example uses `picture_n` (its cookbook wording). dev uses `qwen_angle`. Both are provisional until A5. The SGLang Qwen prompt mapping is still refused by `require_supported_qwen_prompt_mapping` (unchanged by R3-A1), so the example's tag style takes effect only once that mapping is qualified.
- **P4.** The plan-text guard covers `<imageN>`, image, img, picture and reference N, so a plan that writes "reference 2" is refused.
- **P5.** Omit-when-None serializers keep the existing settings and request hashes for `reference_tag_style`, `negative_prompt` and `subject`.
- **P6.** The gemini_smoke fixture texts changed and its `FIXTURE_REVISION` was kept. The implementation hash still changes.
- **P7.** Ordinal discriminators cover 1-69, which spans the 64-reference contract maximum.
- **P8.** The v1 listener lists stay in dev and in the FLUX/r1-c06 examples; only r1-private-flux lists v2.
- **P9.** A discriminated name that equals another subject is refused, not renamed.
- **P10.** Any reference profile derived from dev must list v2 on its FLUX listener and requalify.

### Residuals

- **R1.** The FLUX correction compact projection's negative closing line is unchanged (out of scope: the reference-free form).
- **R2.** The private V06 path still names references by id. It is not a route projection now; it is refused when references are sent.
- **R3.** Compiler/budget reason conflation is superseded by [the integration fixes](#integration-fixes-2026-10-07).
- **R4.** There are no curated display labels yet (A2/A3).
- **R5.** `do_not_transfer` items are not rendered one by one; the positive "take only" plus one preservation clause carries the intent.
- **R6.** v2 carries `{{VAR}}` literals verbatim, where V06 refused them.
- **R7.** Legacy sentence-style ENTITY texts read awkwardly ("shows the person is present").
- **R8.** A part that lacks terminal punctuation runs into the next part ("Area: upper half of the picture Use the hat …"). This affects readability only.
- **R9.** The `negative_prompt` external-deployment branch is untested; only the backend branch is tested.
- **R10.** Pre-existing tests in `test_editor_process.py` call `backend_config(project_root)`, which creates an empty `models/editors/fixture` under the project root. Batch A created it in this worktree; it was removed at cleanup. The same batches left 25 empty worker logs under `runs/editor-worker-logs/` and an empty `runs/test-gemini-live/` in the worktree; they stay in place because agents never delete `runs/`. The test pollution itself predates R3-A1 and is outside its scope.

### Lessons learned (for the PM to append to `tasks/LESSONS_LEARNED.md`)

- **A new test built on a fixture runtime that its validators refuse.**
  - **Symptom:** the late v7 evidence test failed twice before it passed. The first failure was "base_url path must be exactly /v1". The second was "Qwen prompt algorithm mapping is unsupported".
  - **Root cause:** the test reused `route_config("sglang_diffusion", ...)`, which an existing test asserts is refused, and passed a bare host URL.
  - **Prevention:** before writing a fixture call for a new test, grep the file for an existing passing call with the same runtime and URL shape. Check the identity validators (`require_supported_qwen_prompt_mapping`, the WeeLLM listener-budget rule) for the combination.
- **Whole-text token scans across template line joins.**
  - **Symptom:** a valid plan ending in "picture" was refused because the next line began "2.".
  - **Root cause:** template lines were joined and then scanned as one string.
  - **Prevention:** scan compiled output per line when no token can span a line, and keep plan-text guards whole-text. A property test should vary the plan-text endings.

### Labels

- **Current status:** REVIEWING. Attempt 1 is implemented and CPU-verified, waiting for one fresh Claude reviewer (Claude-only mode). No commits.
- **What was already done:**
  - the research table above;
  - the compiler, the adapters, the evidence v7 and v2 bumps, the SDXL negative prompt and the profile entries;
  - the test table, the updated tests, lint and mypy, the delta batches A and B, and 10 targeted mutants;
  - the self-review line-break fix.
- **What the next agent must do:**
  - Review the diff in a single pass.
  - Then the PM: requalify the hash scopes and evidence listed above at the R3 merge; settle P1-P10; run A5 (tag-style A/B) on GPU; update `prompts/editor/`, `prompts/README.md`, the docs and the notes once at acceptance.
- **What must not be repeated:**
  - the N058 research and the research table;
  - batches A and B: batch A ran on the final source bytes; batch B ran before the compiler line-scan fix, which batch A and the compiler file cover; afterwards only the two late tests changed, and the late-additions row ran them;
  - the baseline confirmation of the 17 environment failures.

## PM triage of the attempt 1 review (2026-10-07)

The review is in `tasks/R3_A1_REVIEW.md`. Its verdict was ACCEPT WITH RESIDUALS, with no P0-P2 findings. Attempt 1 is accepted for the R3 batch; the docs are updated once at integration.

| ID | Sev | Disposition |
|---|---|---|
| F1 | P3 | Residual. The plan-text index guard is a denylist: 20 of 23 forms that name image 2 pass. The failure lowers prompt quality and does not grant authorization, because plan text is reviewed. Raise it if plan text can arrive unreviewed in automatic mode. Revisit together with A3. |
| F1b | P3 | Residual. ENTITY subject text can carry a role sentence. Same class as F1. |
| F2 | P3 | Fixed at integration. Add a coordinator test that kills the mutant removing `summary["editor_prompt"]`. One fresh reviewer checks it. |
| F3 | P3 | Fixed by the PM at integration (wording): `configs/README.md` lines 261-265 (v2 projection, default prompt id), the coordinator comment, and the claim about indexed-only recording (`sdxl_clip_v1` is recorded too). |
| F4 | P3 | Fixed at integration. Report compiler refusals with their own reason code instead of "prompt budget unsupported" (confirms residual R3). Checked by the same reviewer as F2. |
| F5 | P3 | Operator action, recorded in STATUS. Twelve ignored local Qwen profiles under `configs/evaluation/*.local.yaml` still use `edit_instruction_v06` and will refuse to load after the merge. The user or the PM updates them at the R3 merge. P10 is extended to cover them. |
| F6 | P3 | Fixed by the PM at integration. Add literal class rows (protocol-bound) for `_ARTICLES`, `SDXL_CLIP_TEMPLATE_V1`, `REFERENCE_TAG_STYLES` and the prompt-id sets. |

## Integration fixes (2026-10-07)

### Task brief (AGENT_TASK_TEMPLATE.md)

- **Task name / responsible role:** R3-A1 integration-fix implementer.
- **Task difficulty and assigned model / effort:** Codex, GPT-6.1 Sol, high (user assignment); small P3 fixes with failure-path and evidence regression coverage. No Claude definition or additional skill is available in this session.
- **Objective / scope:** F2 sent-request evidence regression, F4 precise compiler refusal codes, F3 listed wording corrections, F6 literal rows. F1/F1b and F5 remain outside scope.
- **Initial status:** IMPLEMENTING; clean branch `r3-auto-retrieval-20261006`, base `6be0760`.
- **What was already done:** Read rules (worktree 0.20 and canonical parent 0.22), onboarding docs, lessons, review, compiler/budget callers and matching tests.
- **Expected output / acceptance criteria:** Tracked regression kills R1; compiler codes survive review/registration/import without changing genuine budget refusals; affected tests, 3-10 targeted mutants and changed-file static checks pass; one-page completion report below.
- **Constraints and security cautions / what must not be repeated:** Canonical read-only `.venv`, isolated source/temp, CPU only, no secrets, installs, live calls, full suite or Git publication. Do not replay unchanged A1 research or mutants.

### Configuration impact

None: only existing `ReferencePromptError.code` protocol literals change failure reporting in `correction_production.py`; no settings schema, profile, model, provider, resource, geometry, timeout, directory or lifecycle value changes. F2 adds labelled test doubles; F3/F6 correct documentation. The existing budget checks and codes remain intact.

### Plan

1. Preserve the boolean budget helpers and propagate `ReferencePromptError` separately from budget failures; map its code through the existing pre-review and authorization failure paths. Test both families, all relevant compiler reasons, mixed-route budget precedence and a later fitting route.
2. Exercise coordinator persistence using a recording editor callback and the real route compiler, including sent reference bytes/order and V06 absence.
3. Correct F3 wording and add F6 rows to the existing audit. Run affected tests, static checks and focused copied-source mutants with asserted import origins; remove owned scratch and record results once here (decision 165).

### Check invocation details

- Interpreter: `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe` (Python 3.12.10, pip 25.0.1), read-only. `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<wt>/src`; TEMP/TMP/TMPDIR and Hypothesis storage were under `.tmp/r3a1-integration/`.
- Pytest used a scratch wrapper asserting `image_correction` origin before `pytest.main`, with `-n 0 -o pythonpath=<selected-src> --no-cov -p no:cacheprovider --basetemp=<wt>/.tmp/r3a1-integration/<run>`. Mutants used their copied source for both path settings.
- Affected files (all `tests/unit/test_*.py`): `candidate_coordinator`, `correction_production`, `flux_correction_prompt_budget`, `reference_prompt_compiler`, `qwen_prompt_preflight`, `correction_gate`, `openai_images_production_and_geometry`. An initial negative `-k` expression matched no node; none was excluded.
- Late checks: `test_flux_correction_prompt_budget.py -k candidate_budget_helper`; `test_correction_gate.py -k review_bundle_exists` (final four cases). Early fixture setup failures were superseded; the prevention rule is in `LESSONS_LEARNED.md`.
- Static commands: `python -m ruff check --no-cache <changed-python>`, `python -m ruff format --check <changed-python>`, `python -m flake8 <changed-python>`; six-file batch, then gate delta. `python -m mypy --cache-dir .tmp/r3a1-integration/mypy` with explicit `src/image_correction/candidate_coordinator.py`, `correction_production.py`, `reference_prompt_compiler.py` arguments. Exact mutant replacements/selections are preserved in the report below; scratch runners were deleted.

### Completion handoff

**Result:** F2/F3/F4/F6 implemented. The tracked coordinator regression binds persisted prompt text/SHA-256 and ordered image hashes to captured dispatch bytes (Qwen, FLUX, SDXL; V06 key absent). Compiler refusals retain their precise codes through pre-review, registration and import; actual budget refusals and fitting alternatives keep their existing behavior. F3 wording and all five missing F6 rows are corrected in the original audit above.

#### Checks

| Check | Result / evidence |
|---|---|
| Affected CPU pytest batch | 508 passed, 16 artifact-absent skips; [affected.log](../.tmp/r3a1-integration-reports/affected.log) |
| Late candidate-helper / gate deltas | 4 / 4 passed; [late.log](../.tmp/r3a1-integration-reports/late.log), [gate.log](../.tmp/r3a1-integration-reports/gate.log) |
| Ruff lint/format; flake8 | All 7 changed Python files pass |
| Strict mypy (configured runtime scope) | All 3 changed source files pass; [mypy.log](../.tmp/r3a1-integration-reports/mypy.log) |
| Targeted copied-source mutants | 8 killed, 0 survived/invalid, origins asserted; R1 summary deletion, FLUX/Qwen code swallowing, review budget precedence, registration/import code erasure, candidate-helper code/precedence; [exact inventory](../.tmp/r3a1-integration-reports/mutants.json) and adjacent per-mutant logs |
| Self-review; `git diff --check` | Pass: scope, binding, failure paths, audit, secrets boundary, lifecycle, tests and docs |

#### Research evidence

Code inspection at base `6be0760`; no external API or upstream assumption added.

| Sources read | Evidence / disposition |
|---|---|
| `correction_production.py`: both budget helpers; pre-review/register/import; `_candidate_flux_budget_fits` | `ReferencePromptError` is a `ValueError` subclass swallowed by budget catches. All callers now distinguish it; real budget refusal retains precedence. |
| `correction_gate.py`, `correction_pipeline.py`, `openai_images_correction_route.py` | Gate already forwards a string code; false retains the FLUX budget code. Pipeline already reports compiler codes. Check B counts compiled text/geometry, so its budget codes remain unchanged. |
| Every budget-string match in tests: `correction_production`, `correction_gate`, `qwen_prompt_preflight`, `openai_images_correction_route`, `openai_images_production_and_geometry`; helper/authorization tests in `flux_correction_prompt_budget`; anchors in `qwen_prompt_mutations` | Read matching branches/assertions. Genuine overflow, character/geometry and input-error expectations preserved; compiler-refusal assertion updated; mutation anchors unchanged. |
| `config.py` validators; `RECORDED_PROMPT_IDS` / `editor_prompt_record` | Confirmed FLUX compact/reference projection requirements, Qwen indexed/style requirements and SDXL recording for F3/F6. |

#### Configuration audit

Impact: **none** (evidence in the brief); F6's five literal rows are in the existing A1 audit, all `protocol-bound`.

| Changed value / configuration path | Validation | Example/profile | Failure/override test | Literal class |
|---|---|---|---|---|
| Existing compiler codes / no setting | Forward `error.code`, never exception text | n/a: protocol | Real index refusal for both families; three-code review/register/import table; gate tests; IF2/3/5/6 | protocol-bound |
| Aggregation `None`/`False`/`True` / no setting | Fitting alternative succeeds; actual budget keeps existing outcome | n/a: control flow | Compiler/budget/fitting-route table; candidate helper; IF4/7/8 | safety-bound |
| Fixture prompts/images/ids/sizes/counters / tests only | Labelled doubles; validated context/plan/request; independent sent-byte hashes | n/a | Coordinator regression; R1 killed | test-only |

**not_run:** full suite/CI, Linux, GPU/cloud, live requalification, quality/performance, installs, independent review, commit/push; outside scope. The 16 skips require approved local tokenizer/processor artifacts. Strict test-file mypy is outside the configured runtime scope. F1/F1b and F5 remain unchanged.

- **Current status:** Code ready for one fresh P3 delta review; cleanup gate has the residual below. Branch `r3-auto-retrieval-20261006`, HEAD `6be0760`, 10 tracked files modified, uncommitted.
- **What was already done:** Scoped fixes/checks above; 255,574,024 bytes reclaimed from 203 owned roots; only small cited reports retained under `.tmp/r3a1-integration-reports/`. No owned process remains; protected paths untouched. [Cleanup inventory](../.tmp/r3a1-integration-reports/cleanup.json).
- **What the next agent must do:** Review this delta, remove the blocked cache, integrate working-tree changes, update PM-owned snapshots and perform the existing A1 hash-scope requalification at the R3 merge (including changed comment/docstring bytes).
- **What must not be repeated:** Unchanged A1 research/review, broad batches or old mutants; reuse cited reports. No F1/F1b fix, F5 migration, stale-evidence rebinding or live/visual claim in this lane.

Automatic approval review rejected `.ruff_cache` deletion twice with `blocked by policy`, including an explicit-path command after no-link/containment verification. Four files (870 bytes) remain; no permission escalation or bypass was attempted.
