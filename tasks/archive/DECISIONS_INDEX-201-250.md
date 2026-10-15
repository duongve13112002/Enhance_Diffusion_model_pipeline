# Decisions Index, rows 201-250 (archived verbatim 2026-10-12, R3-DOCS-LEAN3)

Moved unchanged from [../DECISIONS_INDEX.md](../DECISIONS_INDEX.md). Full wording of clipped rows: [DECISIONS_INDEX-full-to-20261011.md](DECISIONS_INDEX-full-to-20261011.md). Column links in the rows are relative to `tasks/`.

| Id | Date | Rule (one line) | Where it lives now |
|---|---|---|---|
| 201 | 2026-10-09 | User answers on multi-pass reference editing (199b) ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 202 | 2026-10-09 | User answers to the requirements gap audit: (a) automatic mode ON by default in committed ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 203 | 2026-10-09 | User: (a) switch Qwen-Image-2.1 and FLUX.2 Klein routes to `native_only` now (153a/154 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 204 | 2026-10-09 | User: on H200 the VLM is not fixed to any one model ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 205 | 2026-10-09 | User (usage economy): Haiku validates only about 50 reference images, not 300 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 206 | 2026-10-09 | User accepts the Qwen-Image-2.1 licence (Qwen Research License ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 207 | 2026-10-09 | (a) Use the newest WeeLLM (`f9330d1` = upstream HEAD) ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 208 | 2026-10-09 | `preservation_mode`: the profile value is the default for requests that omit it ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 209 | 2026-10-09 | Codex ends after the running jobs (subscription over) ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [PM_POLICY](PM_POLICY.md) |
| 210 | 2026-10-09 | Four PM decisions approved: (a) the 202j authorization re-pin includes the five ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 211 | 2026-10-09 | Prompt enhancement may spend one extra VLM call that re-extracts the requirement ledger ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 212 | 2026-10-09 | Prompt enhancement has three configured modes: off ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 213 | 2026-10-09 | Sonnet-first mode: Sonnet implements everything (at most 2 attempts, then Opus) ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [PM_POLICY](PM_POLICY.md) |
| 214 | 2026-10-09 | Automatic mode issues its own per-job route authorization ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 215 | 2026-10-09 | Automatic profiles declare `automatic_protected_evidence ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 216 | 2026-10-09 | R3-AUTO-ADD covers both open-background (un-hosted) ADD and counted ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 217 | 2026-10-09 | The user rents a fresh Vast.ai Linux GPU host (RTX 5090 or L40S, about 4 hours, SSH) ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 218 | 2026-10-09 | On the Vast host the configured VLM is Qwen3.8-27B GGUF 2-bit from ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 219 | 2026-10-09 | Reference collection re-runs with scaled renditions (long side 1536 px) replacing the 55 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 220 | 2026-10-09 | Collector licence scope: GFDL plus CC dual licences use the CC branch ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 221 | 2026-10-09 | The Vast session is about 6 hours, includes an SDXL inpainting smoke, and excludes FLUX.2 Klein 9B. | [REQUIREMENTS](REQUIREMENTS.md) |
| 222 | 2026-10-09 | Vast host model formats match the dev machine (GGUF for Qwen-Image-2.1, FLUX.2, Qwen3.8 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 223 | 2026-10-09 | Rent Vast only after editing, generation (retrieval-guided ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 224 | 2026-10-09 | After the pipeline audit: the 2026-10-01 generation answers become requirements ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md), [audit](PIPELINE_REQUIREMENTS_AUDIT_2026-10-09.md) |
| 225 | 2026-10-09 | Generation with the retrieval service unavailable ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) R-229 |
| 226 | 2026-10-09 | Collector accepts CC BY and CC BY-SA 2.0, 2.5, 3.0 and 4.0 plus CC0-1.0 (config said 4.0 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) R-230 |
| 227 | 2026-10-09 | N078 questions: (a) add enhancement mode `caller_or_vlm` ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [N078](../docs/note/N078-generation-pipeline-design.md), R-231..R-233 |
| 228 | 2026-10-09 | Collector: 234 admitted references (9/12 concepts full, e2e-042/044/047 with 2-4) are enough; no further yield round, provided every concept has references. | [REQUIREMENTS](REQUIREMENTS.md) R-234 |
| 229 | 2026-10-09 | FLUX.2 Klein reference-image limit: keep 4 for now ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) R-235 |
| 230 | 2026-10-10 | Collector byte cap stays 600 MB (no raise to ~650 MB): the 216 stored renditions (every concept covered) are the reference set; collector a5 only makes room for the report. | [STATUS](archive/STATUS-to-20261011.md) |
| 231 | 2026-10-10 | Reference-generation total pixel budget (`max_total_pixels`) approved as committed by ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 232 | 2026-10-10 | Every Claude worker runs as a persistent Claude Code CLI conversation driven by the PM ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [PM_POLICY](PM_POLICY.md) |
| 233 | 2026-10-10 | Workers by difficulty: easy/medium Haiku, moderately hard Sonnet, hard Opus ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [PM_POLICY](PM_POLICY.md) |
| 234 | 2026-10-10 | Prompt enhancement additive rule: when the original prompt has any negation or count ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 235 | 2026-10-10 | VOCAB-WIDEN uses Option 3 of the Gemini pre-mortem ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 236 | 2026-10-10 | Claude Haiku 5.5 becomes an explicit, configured ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) R-236, R-237 |
| 237 | 2026-10-10 | User answers before going away: (a) PM may run the FLUX.2 Klein generator-only GPU smoke ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 238 | 2026-10-10 | User answers on the agent reference review and the away run ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 239 | 2026-10-10 | User 'Ok' to the PM proposal: after the 8 GB run with the FLUX.2 Klein WeeLLM RAM budget ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 240 | 2026-10-10 | User answers on return: (a) reference rights approved ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 241 | 2026-10-10 | User answers on the CLAUDE-ESCALATION a1 Opus review: (a) "Ok" ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [STATUS](archive/STATUS-to-20261011.md) |
| 242 | 2026-10-10 | User answers: (a) a verification disagreement (local FAIL ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 243 | 2026-10-10 | User rule: when Gemini (or Codex) is out of quota, one Claude reviewer suffices ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [PM_POLICY](PM_POLICY.md) |
| 244 | 2026-10-10 | User: keep the PM autocompact at 400K; PM messages to the user must be short and use less ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [AGENT_BRIEF_FOOTER](AGENT_BRIEF_FOOTER.md) |
| 245 | 2026-10-10 | User answers on GEN-PIPELINE PM decisions: (a) interrupted jobs ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [R3_GEN_PIPELINE_PREMORTEM](../tasks/R3_GEN_PIPELINE_PREMORTEM.md) |
| 246 | 2026-10-10 | User answers on GEN-RESUME (resume option of R-241 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS R-241](REQUIREMENTS.md) |
| 247 | 2026-10-10 | User answers on the 16 pending PM decisions: kept as decided ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS](REQUIREMENTS.md) |
| 248 | 2026-10-10 | User approved ("Tui thấy ok nha") the GEN-VERIFY-ESC answers (R-243 ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [REQUIREMENTS R-243](REQUIREMENTS.md) |
| 249 | 2026-10-10 | User: keep following the R3 plan; use the ECC-inspired workflow improvements (process ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [PM_POLICY](PM_POLICY.md) |
| 250 | 2026-10-10 | User answers: (a) wire the Gemini generator into the generation pipeline now ("Nối ... [full](archive/DECISIONS_INDEX-full-to-20261011.md) | [R3_GEN_PIPELINE_TASK](R3_GEN_PIPELINE_TASK.md) |

## Index header paragraph before this change (verbatim)

Provenance of rules in `CLAUDE.md`, `AGENTS.md`, [PM_POLICY.md](PM_POLICY.md) and the task files (documentation release 0.26, 2026-10-11). One row per numbered user decision; a rule in CLAUDE.md carries a short "(decision N)" tag and the story behind it lives here and in the archives. Rows 1-104 are extracted from the numbered list of [archive/STATUS_THROUGH_R2.md](archive/STATUS_THROUGH_R2.md) (section '2026-09-25 User decisions on open R2 questions' and its continuation; text clipped, full wording there). Rows 105-163 summarize the decision entries in the same archive, [archive/STATUS_R3_EARLY.md](archive/STATUS_R3_EARLY.md) and the live [STATUS.md](STATUS.md). Decisions marked superseded keep their row; the superseding row names them. Dates are those recorded in the source; an extracted row whose text carries no date shows the date of its section or a date range. New decisions are appended at the bottom. Rule cells are one-line summaries; where shortened, `[full]` links the verbatim row in [archive/DECISIONS_INDEX-full-to-20261011.md](archive/DECISIONS_INDEX-full-to-20261011.md) (decision 263; budget in characters in `tools/agent-workflow/doc_budgets.json`).
