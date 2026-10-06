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

PLANNING. Nothing implemented.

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
