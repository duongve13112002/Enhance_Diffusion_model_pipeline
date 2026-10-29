# Decisions index rows archived verbatim 2026-10-29

| # | Date | Decision | Applied | Where |
|---|---|---|---|---|
| 518 | 2026-10-29 | User "Ok theo bạn đề nghị nha" (option A, load pact with the peer project): `pytest -n 2`, at most 2 test runs (`test_slot.py`) and 2 busy CLI workers per project, no cross-project waiting for tests, GPU start/free still announced; shared text `docs/shared/AGENT_PEER_RULES.md`. | applied: docs/shared/AGENT_PEER_RULES.md | root a919e4d8 |
| 519 | 2026-10-29 | User "tui nghĩ làm cả 4 nha và áp dụng ngay sau đó nha": T-MEM, all four items applied at once: `tasks/USER_STANDING_RULES.md` injected whole by a second SessionStart hook; brief linter in `cli_worker start/send` with logged waiver; `run_approval_gate.py`; shared peer rules v2 with hash pin. | applied: tools/agent-workflow/hooks/standing_rules.py | root 5698efb2 |
