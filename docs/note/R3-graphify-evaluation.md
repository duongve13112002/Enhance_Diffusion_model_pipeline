# Graphify evaluation (agent tooling, not runtime)

Status: desk research 2026-10-31 (README and release list read; nothing installed, nothing run). Source: <https://github.com/Graphify-Labs/graphify> (Apache-2.0; PyPI package `graphifyy`, double y; releases several per week, v0.9.99 on 2026-10-30).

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
