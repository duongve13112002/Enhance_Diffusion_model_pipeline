> ARCHIVED 2026-12-31 (project audit, decision 1229): closed task record, reference only, not in force. Rules in force: AGENTS.md. Current state: tasks/STATUS.md.

# Review, Commit and GitHub Delivery

## Before a commit

Confirm that the assigned scope is implemented, configuration is not hardcoded, public contracts match behavior, required functions are not placeholders, and real capability limits are reported. Review the diff for correctness, edge cases, security, readable English comments/docstrings and documentation consistency. Do not add decorative separator comments.

Treat the configuration audit as a blocking release gate. Every changed operational value must be traceable through validated schema, relevant example/profile and a non-default override or failure test. Classify retained literals as protocol-bound, artifact-bound, safety-bound or test-only. Do not commit with an unclassified runtime literal, ignored configured field, hidden material default or missing `Configuration audit` handoff table.

Use [AGENT_TASK_TEMPLATE.md](AGENT_TASK_TEMPLATE.md) for the final task evidence. `None` is acceptable only when its reason is recorded.

For Sprint 5, reconcile the final diff against [SPRINT5_CONFIGURATION_AUDIT.md](SPRINT5_CONFIGURATION_AUDIT.md) and reopen S5-09 if a new operational setting or literal is not represented there.

Verify that implementation/test commands used the project virtualenv. Run appropriate bounded CPU tests; list GPU/cloud/quality checks that remain unrun. Update README.md, AGENTS.md, CLAUDE.md, dependency manifests, research-note index, implementation-notes.md, progress and test reports.

Check that AGENTS.md and CLAUDE.md are synchronized. Check the dependency convention: requirements.txt, or an explicitly documented existing requirement.txt workflow, with no conflicting duplicate list. Preserve legal/license notices.

Inspect staged files. Exclude model weights, auxiliary model artifacts, caches, virtualenvs, credentials, private images, large outputs and unrelated user changes. Do not stage everything blindly when the working tree contains other work.

## Commit rules

Use a clear English commit message describing the actual change. New commits must not contain a `Co-Authored-By:` trailer or automatic agent/provider attribution. Check the final message and any automatic hooks/tooling. Do not forge another person's identity, rewrite existing history or remove legally required attribution.

Do not report a commit before obtaining its actual identifier. No `.git` history is supplied in this documentation archive.

## Push rules

Push completed reviewed work to the user's confirmed GitHub repository and branch using authorized credentials. Confirm remote/branch and inspect repository state. Never guess the destination, create a public repository without instruction, change visibility, force-push, bypass branch protection or overwrite unrelated work.

If a destination, branch, credential or authorization is missing, ask for the missing item and record the delivery blocker. Finish independent local work; do not claim a push succeeded. A documentation-only edit in this conversation is not itself a request to publish to an unspecified remote.

## Final report

State implemented behavior, changed files, setup/configuration, actual test commands/results, not-run tests with reasons, quality/resource limits, pending decisions, branch, commit identifier and push outcome. Distinguish code completion from live behavior and benchmark evidence.
