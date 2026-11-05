# Graphify evaluation (agent tooling, not runtime)

Status: desk research, then a PM trial and a worker trial on 2026-10-31 (decision 552; results below). Verdict: not adopted as a default. Source: <https://github.com/Graphify-Labs/graphify> (Apache-2.0; PyPI package `graphifyy`, double y; releases several per week, v0.9.99 on 2026-10-30).

## What it is

A CLI plus assistant skill that turns a repository into a knowledge graph (`graph.json`, `GRAPH_REPORT.md`, `graph.html`). Agents then run `graphify query "<question>"`, `graphify path A B` or `graphify explain X` instead of grepping and reading files. Code is parsed locally with tree-sitter (deterministic, no LLM). Docs, PDFs and images need an LLM "semantic pass". Edges are tagged `EXTRACTED` or `INFERRED`.

## Fit for this repository

| Point | Finding | Effect here |
|---|---|---|
| Value | Answers "who calls / imports / inherits X" and gives a subsystem map without reading files | Could shorten worker Step 0 exploration (T-SCHEMA-DIAG Step 0 used about 96K context) |
| Blind spot | AST edges only: no string-based links | Our riskiest couplings are strings: FLUX/evidence source lists (`IMPLEMENTATION_FILES`), digest pins, YAML profile keys, prompt pins. Grep stays required for them |
| Install | Docs use `uv tool install` / `pipx` (user-global) and `graphify install` writes the user profile and hooks | Conflicts with CLAUDE.md s4 and s6. Only a pinned `python -m pip install` into a project-local venv, no `graphify install`, no `hook install` |
| LLM backend | Auto-detects any API key (Gemini, Claude, OpenAI...) for the docs pass | Paid-call and data risk (decision 365). Force `GRAPHIFY_BACKEND=none` and `--code-only` |
| Query log | Writes `~/.cache/graphify-queries.log` | Outside the root (s6): set `GRAPHIFY_QUERY_LOG_DISABLE=1` |
| Hooks | Optional PreToolUse hook steers Read/Grep to the graph | Would overlap `read_router`; not adopted |
| Cloud | Graphify Cloud uploads the graph | Not allowed (code leaves the machine) |
| Supply chain | Very fast release cadence | Pin one version at least 2 weeks old |

## Recommended trial (needs the user's go: a download)

1. Project-local tools venv (for example `.venv-tools/`, Git-ignored), `python -m pip install graphifyy==<pinned>`; never the runtime `.venv` (it would add tree-sitter and may move `networkx` 3.6.1).
2. `GRAPHIFY_BACKEND=none`, `GRAPHIFY_QUERY_LOG_DISABLE=1`, code-only extract of `src/`, `scripts/`, `tools/`; output under `.cache/graphify/`.
3. Measure on 5 past questions (callers of a changed function, modules a change touches, etc.): answer correct vs grep, tokens and minutes. Adopt only if it is correct and clearly cheaper; then a brief line tells workers they may use it, grep still mandatory for string couplings.

## PM trial result (v0.9.92, `.venv-tools/`, graph in `.tmp/graphify-trial/`)

- Build: `extract . --code-only --max-workers 2`, 207 s, 2027 files, 72,903 nodes, 281,422 edges. Nothing was written to the user profile (no `~/.graphify`, no query log). A change needs `graphify update` before the graph is current again, and each worktree needs its own graph.
- `explain "classify_planner_validation_error()"`: correct and complete, about 1.5K characters. It names the calling functions (`.complete()` at claude_client L942, `_validate_plan()` at merged_vlm_contract L653), which grep (about 0.7K characters) shows only as bare lines.
- `explain "planner_schema_diagnostics.py"`: it found the 8 AST importers but **missed 5 of the 13 files** grep finds: the FLUX and evidence source lists (`flux2_private_http`, `gemini_reference_smoke`, `images_edit_served_evidence`, `qwen21_qualification`) and `test_evidence_hash_scopes`. Those 5 are exactly the files that trigger a FLUX requal.
- `path ClaudeStageClient RequirementPlannerPayload`: a 3-hop path through an INFERRED edge; not useful.
- `query` in plain language: keyword noise (unrelated tests, config modules). The FLUX-list question returned 976 nodes, truncated, with no answer.
- Verdict so far: `explain` on a known symbol is a small gain (call structure in one call). It is not cheaper overall, and it misses this repository's riskiest couplings, so it can replace no grep. Not adopted as a default. It may be offered as an optional aid only if the worker trial shows a clear win.

## Worker trial (T-SCHEMA-DIAG worker, same graph)

- Callers of `classify_planner_validation_error()`: correct, with the enclosing functions. The worker would use it for this.
- Importers of `merged_vlm_contract`: partial. It named 3 importers and summarised the rest as "and 12 more files"; one grep listed all 10 source files.
- `path` from `_accept` to the classifier: misleading. It needed exact node ids (13 matches) and returned a type, contains and import chain, not the real `parse_merged_reply` -> `_validate_plan` -> classify chain.
- Free-text `query`: 597 nodes, none relevant.
- The graph cannot see worktree changes until it is rebuilt.
- Conclusion (both trials): `explain "<function>()"` is a small aid for "who calls X", always cross-checked with grep. There is no clear win, so it is not added to briefs or rules and the caption project is not asked to adopt it. `.venv-tools/` and the trial graph stay for optional PM use, until the user says to remove them.
