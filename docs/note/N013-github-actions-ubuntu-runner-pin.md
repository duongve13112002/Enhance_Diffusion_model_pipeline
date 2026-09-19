# N013: GitHub Actions Ubuntu Runner Pin

Status: decision implemented; matrix validation pending. Owner: project PM. Created and updated: 2026-09-19.

## Question and purpose

Should the CPU release workflow retain `ubuntu-latest` after GitHub announced that the alias will migrate from Ubuntu 24.04 to Ubuntu 26.04? The project needs reproducible Windows/Linux evidence and must not change its Linux base image implicitly during Sprint 5 stabilization.

## Sources and evidence

- GitHub `actions/runner-images` issue [#14748](https://github.com/actions/runner-images/issues/14748), accessed 2026-09-19. This official announcement says the `ubuntu-latest` migration begins on 2026-10-19, identifies Ubuntu 24.04-specific dependency risk and names `ubuntu-24.04` as the rollback label.
- GitHub documentation, [Choosing the runner for a job](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job), accessed 2026-09-19. The hosted-runner table lists `ubuntu-24.04` as a supported x64 label and explains that `runs-on` selects the runner image.
- `.github/workflows/cpu-ci.yml`, inspected 2026-09-19. The matrix used `ubuntu-latest` and therefore emitted the migration annotation in runs `35444662362` and `35444996563`.

## Findings

The alias currently provides Ubuntu 24.04 but GitHub plans to retarget it to Ubuntu 26.04. The two images differ in the operating system, kernel and system packages, so keeping the alias would allow the release environment to change without a repository diff. The explicit `ubuntu-24.04` label is supported and preserves the currently exercised Linux generation.

This pin does not certify Ubuntu 26.04 compatibility. That upgrade should be a deliberate matrix change with its own dependency and test evidence.

## Decision impact and tradeoffs

Pin the Linux CPU job to `ubuntu-24.04`; retain the existing Windows label because the reported annotation concerns only Ubuntu. This removes the announced alias-migration warning and preserves reproducibility, at the cost of requiring a future explicit Ubuntu upgrade. No application runtime configuration, dependency, model or provider behavior changes.

Affected file: `.github/workflows/cpu-ci.yml`. The decision and resulting matrix evidence are recorded in `implementation-notes.md`, `tasks/STATUS.md` and the Sprint 5 test report.

## Validation still required

The next pushed matrix must show a job named `ubuntu-24.04 / Python 3.12`, pass install/static/type/CPU/coverage/compile/rule checks and omit the `ubuntu-latest` migration annotation. Windows must also pass the stabilized managed-deadline regression. No GPU, model, external provider or credential test is involved.

## Index update

The active note register links this note as N013 and records the pending matrix validation status.
