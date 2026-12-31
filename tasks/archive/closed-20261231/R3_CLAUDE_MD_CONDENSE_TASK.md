> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R3 CLAUDE/AGENTS Condense Handoff

## Result

Condensed the normative instructions without changing section numbers 1–13, headings, decision references or links. The original source is preserved verbatim in [the archive](archive/CLAUDE_MD_CONDENSE_2026-10-08.md). PM dispatch details remain linked to [PM_POLICY.md](PM_POLICY.md). No code or tests were changed or run.

## Counts and identity

Measured character count command (PowerShell): `$([IO.File]::ReadAllText((Resolve-Path 'FILE')).Length)`.

| File | Before | After |
|---|---:|---:|
| CLAUDE.md | 32,504 | 29,439 |
| AGENTS.md | 32,504 | 29,439 |

The before count was measured from the original bytes archived above; after count from both final files. Byte identity command: `cmd /c "fc /b CLAUDE.md AGENTS.md"`. Output: `Comparing files CLAUDE.md and AGENTS.MD` / `FC: no differences encountered`. SHA-256 command: `Get-FileHash CLAUDE.md,AGENTS.md -Algorithm SHA256`; both `459745DBD1B212D600E13757E7A6E456BF69DE5FE434768E7ECDD78C56C8D093`.

## Equivalence table

Each identifier is one original top-level bullet/paragraph, numbered in source order within its section (the opening gates/header are included under `P`). New location is the corresponding numbered section unless shown otherwise. The exact original text is preserved in the archive.

| Original | New location | Status |
|---|---|---|
| P.1 | Header | shortened |
| P.2 | Non-negotiable gates | kept |
| 1.1 | §1.1 | shortened |
| 1.2 | §1.2 | shortened |
| 2.1 | §2.1 | shortened |
| 2.2 | §2.2 | kept |
| 2.3 | §2.3 | kept |
| 2.4 | §2.4 | shortened |
| 3.1 | §3.1 | shortened |
| 3.2 | §3.2 | kept |
| 3.3 | §3.3 | kept |
| 3.4 | §3.4 | kept |
| 4.1 | §4.1 | shortened |
| 4.2 | §4.2 | shortened |
| 4.3 | §4.3 | shortened |
| 4.4 | §4.4 | kept |
| 4.5 | §4.5 | shortened |
| 4.6 | §4.6 | shortened |
| 5.1 | §5.1 | shortened |
| 5.2 | §5.2 | shortened |
| 5.3 | §5.3 | shortened |
| 5.4 | §5.4 | kept |
| 5.5 | §5.5 | shortened |
| 5.6 | §5.6 | kept |
| 5.7 | §5.7 | kept |
| 5.8 | §5.8 | kept |
| 6.1 | §6.1 | kept |
| 6.2 | §6.2 | kept |
| 6.3 | §6.3 | shortened |
| 6.4 | §6.4 | kept |
| 6.5 | §6.5 | shortened |
| 7.1 | §7.1 | kept |
| 7.2 | §7.2 | shortened |
| 7.3 | §7.3 | shortened |
| 7.4 | §7.4 | kept |
| 7.5 | §7.5 | shortened |
| 8.1 | §8.1 | kept |
| 8.2 | §8.2 | kept |
| 8.3 | §8.3 | kept |
| 8.4 | §8.4 | kept |
| 8.5 | §8.5 | kept |
| 8.6 | §8.6 | kept |
| 8.7 | §8.7 | kept |
| 8.8 | §8.8 | kept |
| 9.1 | §9.1 | kept |
| 9.2 | §9.2 | kept |
| 9.3 | §9.3 | kept |
| 9.4 | §9.4 | kept |
| 9.5 | §9.5 | kept |
| 9.6 | §9.6 | kept |
| 9.7 | §9.7 | kept |
| 9.8 | §9.8 | kept |
| 9.9 | §9.9 | kept |
| 9.10 | §9.10 | kept |
| 9.11 | §9.11 | kept |
| 10.1 | §10.1 | kept |
| 10.2 | §10.2 | shortened |
| 10.3 | §10.3 | kept |
| 10.4 | §10.4 | kept |
| 10.5 | §10.5 | kept |
| 10.6 | §10.6 | shortened |
| 10.7 | §10.7 | shortened |
| 10.8 | §10.8 | kept |
| 10.9 | §10.9 | kept |
| 10.10 | §10.10 | shortened |
| 10.11 | §10.11 | kept |
| 11.1 | §11.1 | kept |
| 11.2 | §11.2 | kept |
| 11.3 | §11.3 | kept |
| 11.4 | §11.4 | kept |
| 12.1 | §12.1 | kept |
| 12.2 | §12.2 | kept |
| 13.1 | §13 opening + PM_POLICY.md | merged/linked |
| 13.2 | §13.2 | shortened |
| 13.3 | §13.3 | shortened |
| 13.4 | §13.4 | shortened |
| 13.5 | §13.5 | shortened |
| 13.6 | §13.6 | shortened |
| 13.7 | §13.7 | shortened |
| 13.8 | §13.8 | shortened |
| 13.9 | §13.9 | shortened |
| 13.10 | §13.10 | shortened |
| 13.11 | §13.11 | shortened |
| 13.12 | §13.12 | shortened |
| 13.13 | §13.13 | shortened |
| 13.14 | §13.14 | shortened |
| 13.15 | §13.15 | shortened |
| 13.16 | §13.16 | shortened |
| 13.17 | §13.17 | shortened |
| 13.18 | §13.18 | shortened |
| 13.19 | §13.19 | shortened |
| 13.20 | §13.20 | shortened |
| 13.21 | §13.21 | shortened |
| 13.22 | §13.22 | shortened |
| 13.23 | §13.23 | shortened |
| 13.24 | §13.24 | shortened |
| 13.25 | §13.25 | kept |
