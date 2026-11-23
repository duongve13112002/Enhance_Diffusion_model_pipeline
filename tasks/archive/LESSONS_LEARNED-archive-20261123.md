# Lessons Learned archive (moved 2026-11-23)

Moved verbatim from [tasks/LESSONS_LEARNED.md](../LESSONS_LEARNED.md) under decision 263 (live-size budget). Entries are unchanged.

- **2026-11-08 AST migration:** a trailing comment hid a comma and broke caller edits. Inspect AST/token boundaries and parse every replacement before applying it; never infer separators from `rstrip()`. Evidence: T-LMF-HARDCODE-GATES scratch repair.

- **2026-11-08 Detached child in the Codex sandbox**:
  - **Symptom:** two `python.exe` 0xc0000142 popups on the user's screen; the probe read "child killed".
  - **Root cause:** the sandbox's first process was a Python parent that started a `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` child and exited at once; the child failed DLL init. Caption PM, 8 runs: 2 of 2 in this shape; none when the parent lingered, used no flags, or ran through PowerShell.
  - **Prevention:** sandboxed work never uses detached flags, `Start-Process` or `start`; a parent waits for its children; a server stays in one exec session. Before concluding from a failed probe, match its time to the event log.
