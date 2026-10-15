# DECISIONS_INDEX story notes, archived verbatim 2026-10-16

Older story details that no longer need to sit in the always-loaded rules:

- C2 (missing-object placement) took nine attempts because every review reported, and every fix closed, one more spelling of the same bug class; this produced decision 130.
- The 2026-10-03 `agy` safety trial (agy 1.2.16): default policy reads inside the working directory and auto-denies reads outside it, writes and commands; `--sandbox --dangerously-skip-permissions` wrote outside the workspace and printed an outside file; a trial process lingered and could not be stopped without elevation. A 2026-10-03 PM probe confirmed `agy-runner` cannot list `.secrets/` or the user's tool folders and cannot write outside its workspace.
- Claude-scarce mode (decision 135, 2026-10-03): the then-running WP8 Opus implementation continued to completion, with reviews by Sol plus Gemini.
- On 2026-10-01 drive D free space fell from about 325 GB to about 190 GB because mutant copies, pytest basetemps and integrated worktrees grew `.tmp` to about 74 GB; this produced decision 109.
- Section map from release 0.21 to 0.22: sections 1-13 keep their numbers; the 0.21 section 13 subsections 'Models and the implementation ladder', 'Third family: Gemini', 'Claude-scarce mode', the review table and 'Advisory consultation' moved to PM_POLICY.md; the 'Effort and skills' paragraph moved with the ladder.
