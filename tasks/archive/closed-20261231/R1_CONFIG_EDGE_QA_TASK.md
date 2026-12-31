> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# R1 Configuration Boundary and Coverage QA

## Task brief

- **Task name:** R1-09 configuration validation and override edge-case QA
- **Responsible role:** Independent QA/Developer
- **Task difficulty and assigned model:** Medium; GPT-6 Luna (`gpt-6-luna`)
- **Reasoning effort and reason:** `medium`, because source/test schemas are explicit and the task is bounded to deterministic configuration edge cases; escalate effort only if a concrete ambiguity or defect requires deeper analysis.
- **Objective:** Add meaningful hostile/non-default configuration tests for under-covered R1 service, provider, knowledge and resource controls without changing runtime or weakening the 85% aggregate branch gate.
- **Current status:** R1 `TESTING`; latest aggregate is 2,060 passed, 12 skipped, 84.35% branch-aware coverage. Full Python static checks pass.
- **What was already done:** `src/image_correction/config.py` is 83.05% covered with 188 missing lines and 190 missing branch outcomes in the isolated aggregate JSON under `.tmp/r1-integrated-coverage.json`. Existing `tests/unit/test_config.py` and config factories cover most normal profiles; the knowledge build deadline has new validated config and explicit examples.
- **Scope and affected files:** Tests only: `tests/unit/test_config.py` or a new `tests/unit/test_config_r1_edges.py`. Read `config.py`, profiles and existing tests; do not edit runtime, YAML profiles, frontend, other tests, shared plan/status/context or audit files. Use the project `.venv` and a unique project-local coverage file.
- **Expected output:** Parameterized, contract-based failure/override tests for selected uncovered branches across managed/external topology, service limits, knowledge build deadline, route/candidate policy, external endpoint/security and RAM/VRAM bounds. Report exact cases, focused tests/static checks and aggregate impact only if measured on a stable shared tree.
- **Acceptance criteria:** Each test asserts an actual intended validation or propagation behavior, not merely a line hit. Cover valid non-default values as well as invalid boundary values where useful. Do not change coverage configuration, omit modules, bypass security checks, use real secrets or start services/models. If a real schema defect appears, report it for a separate configuration-impact runtime task; do not fix production source here.
- **Constraints and security cautions:** Project-local temp/cache only, no dependency install, GPU, cloud, network or credential reads. Coordinate with PM before writing `test_config.py` if another agent is modifying it.
- **What must not be repeated:** Do not rerun managed embedding v9, full C06 or completed frontend tests. Do not manufacture assertions solely to manipulate coverage.

### Configuration impact

`None`: test-only QA against existing validated configuration. This task does not change an operational setting. Any discovered source defect requires a separate amended runtime brief with schema/profile and override/failure audit before a fix.

## Completion report

- **Work completed:** Added 12 contract-based configuration cases in `tests/unit/test_config_r1_edges.py` without runtime/profile edits.
- **Result and evidence:** Focused pytest 12/12, Ruff, Flake8 and `git diff --check` pass. The next shared aggregate after this file reports 2,075 passed, 13 platform skips and 84.41% branch-aware coverage; the 85% gate remains open.
- **Important changes and reasons:** Covers knowledge build deadline and weights, managed embedding admission/deadline coordination, knowledge API size/capability coupling, external embedding security/overrides and candidate-route identity/order.
- **Problems, risks and remaining work:** One initial expected error message was corrected before the passing focused run. No runtime defect demonstrated; continue meaningful edge QA and rerun the stable aggregate.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override or failure test | Retained-literal class |
|---|---|---|---|---|---|
| No runtime value changed by test-only QA | N/A | N/A | N/A | New tests exercise existing overrides/failures | Test-only |

## Handoff

- **Current status:** Test-only configuration QA complete; R1 aggregate coverage remains below 85%.
- **What was already done:** Twelve meaningful cases pass focused and are included in the 2,075-pass integrated run.
- **What the next agent must do:** Integrate remaining independent edge QA, then rerun aggregate coverage and final static checks.
- **What must not be repeated:** Do not present isolated 70% config-module coverage as aggregate proof or alter the coverage threshold; do not rerun managed embedding v9 or C06.
