# Agy command-output headers (R-261)

Use the probe runner’s `EXIT_HEADER` grammar when reading the exit header of a completed `run_command` step. The exit line starts the output or follows one metadata prefix. Builds through `02707ffb` emitted the paired `Created At` and `Completed At` lines. Build `1f9bb9c4` emitted bare headers and, in A4 stream `agyprobe-a4-a5848b/001.jsonl` lines 14 and 17, `Duration: 11s` and `Duration: 12s` before the exit line. The measured duration format is an ASCII whole-second count followed by `s` and LF.

The probe runner shares this grammar between exit-code extraction and receipt-bound A4 connect pairing. Pairing also requires exit code zero and an exact `open` or `refused` output. The turn check, review guard and CLI worker use event or process status for their own checks.

Offline regressions replay the captured timed output and exercise malformed variants. The live A4 report `20261204T110753-a5848b-A4.json` predates the fix. A new live A4 result is pending.
