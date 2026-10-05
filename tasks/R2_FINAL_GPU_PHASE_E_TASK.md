# R2 final GPU batch, phase E: WP8 rerun from prepare after the codec fix

## Assignment

- **Host and agent:** Claude Code, `sonnet-implementer-medium` (`claude-sonnet-5-5`, effort medium). Skills: `config-audit`, `gpu-live-run` and `handoff-report`.
- **Difficulty:** medium. Use the same documented operator sequence as phase D (`tasks/R2_FINAL_GPU_PHASE_D_TASK.md`, sections Inputs, Scope, Rules, Acceptance criteria and Configuration impact). Those sections apply here unchanged, except where this file differs.
- **Authorization:** decisions 141, 142 and 146. One heavy job at a time, about 5 minutes of cool-down, and at least about 17.5 GB of free RAM.
- **Start only after** the PM confirms that the post-codec requalification (`tasks/R2_CODEC_REQUAL_TASK.md`) is bound and that both evidence checkers exit 0 on `main`.

## What differs from phase D

- **Run id `wp8-final-e`.**
  - `wp8-final-d` is a superseded smoke run. It executed 12 rows before the codec merge and its freeze is stale.
  - Do not reuse `wp8-final`, `-b`, `-c` or `-d`.
  - Write `runs/r2-editor-comparison/wp8-final-d/SUPERSEDED.txt` in the same style as phase C's. Its text: "superseded by wp8-final-e after the codec merge bb68894; executed smoke only, candidates not filed."
- **Plural rows are no longer blocked.** The codec fix is merged (`bb68894`): v3 decisions with `plural_candidates` now parse.
  - Expect review requests for json-lake, vi-mug, tags-mug and xml-umbrella in addition to phase D's rows.
- **Qwen-Image** runs after `seal-families`, through `admit-qwen` and the Qwen phases.
  - The Qwen WP8 route uses the refs-0 report named in `.tmp/wp8-operator/qwen_wp8_evidence.json` (decision 145 D1). The requalification may have refreshed that report.
- **Peak telemetry.** Sample board VRAM and python RSS every 5 s for **every** execute family, including SDXL, using `.tmp/wp8-operator/sample_resources.ps1`. Record each family's peaks; phase D left the SDXL peaks `not_run`.
- **Handoff file:** `.tmp/final-gpu-e-final.md`.

## Review gates

These are unchanged from phase D: the PM reviews every gate under decision 141.

- Stop and hand back with each pending request: its path, its deadline and the exact consuming command.
- Never author, confirm or approve a review decision yourself.

## Required handoff

Append "Attempt 1" (and later rounds) to this file, using the same per-round content as phase D.
