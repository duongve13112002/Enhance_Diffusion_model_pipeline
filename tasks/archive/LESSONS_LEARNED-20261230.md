# Lessons through Dec 30 | R-151, R-261

- **1041** The PM mistook green CI for project completion. Check [the queue](IMPLEMENTATION_PLAN.md), update owner and deadline, and continue independent work across blockers.
- **1049** A new bound executor method and a new failure exit broke 68 tests late. After adding either, search the tests for doubles of that class (also tests skipped locally) and the audit tables.

[C25, role checks, cancelled-run proof](archive/LESSONS_LEARNED-before-1041.md). Use local spies. Scan merged tests and helpers. Check ordered media, permissions and labels at handoff.

[Previous incidents](archive/LESSONS_LEARNED-1038.md).

[Earlier entries and archive links](archive/LESSONS_LEARNED-links-20261219.md).

## Dec 30

- CI timeouts on unchanged assertions. CPU coverage and cold process startup were close to the hang bounds. Check both coordinator work time net of cleanup and the outer harness bound. Preserve the explicit timeout tests and product deadlines. Evidence in 52594978957 and 52609484742.
- X03 control used the earlier in-app generator instruction. Check the newest decision on the provider, scope and ledger before each experiment. The auxiliary control is excluded from decision 1158 evidence.
- A nominally successful edit panel can refer to the image before correction. Match candidate and delivered hashes before attributing an unmet requirement. See [r18](../../docs/note/R3-r18-observations.md).
