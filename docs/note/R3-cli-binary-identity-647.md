# Worker CLI binary identity and homes (decisions 614, 647, 648)

Status: implemented and tested on CPU with fake CLIs; no live Codex, Claude or agy launch (`not_run`). Source of the rules: the Gemini pre-mortem folded by the PM (accepted 2.1, 2.2, 2.3, 2.5, 2.6, 3.1 to 3.3, 4.2, 4.3, 5.2, 5.3, 6.1, 6.2, 7.1 to 7.3; changed 5.1; rejected 2.4 DACL, 4.1 version envelope, a 7.2 timeout constant). User wording: use the latest version of Codex, Claude Code and Antigravity (647); agy keeps the `agy-runner` account and the latest version (648).

## Trust model

Write boundary plus hash (decision 614). A CLI runs only when every check passes on the exact file about to start; the SHA-256 is the identity. There is no DACL (2.4 rejected), so a swap between the last re-hash and the exec stays an open, narrow window. Code: `tools/agent-workflow/cli_binary.py` (Python: Codex, Claude), `scripts/agy-runner/agy-binary.ps1` (agy). Tests: `tests/test_cli_binary_checks.py` (about 130), `tests/test_agy_binary_parity.py` (the same refusal cases through Python and PowerShell, plus the real wrapper refusing before it writes the profile).

## Checks and the class each closes

| Check | Closes |
|---|---|
| Path inside `install_dirs` (realpath, 8.3 expansion, case-folded, component-wise) | PATH-order planting, sibling-prefix folders (`install-evil`), case and short-name aliases |
| Native only: shim suffixes and `#!` refused | A `.cmd` wrapper that re-resolves another program |
| Every component lstat'ed, no reparse point | Junction or symlink retargeted between check and launch |
| Disjoint from worker-writable paths, both directions | Worker replaces the binary, or its folder contains a writable area |
| Size and mtime equal before and after hashing | Hash of a file that was mid-update |
| One `--version` line, grammar, configured timeout, stdin `DEVNULL`, ANSI stripped | Hangs, banner injection, multi-line spoofing |
| `binary_change` `refuse` or `reverify` (`record` removed) | A change accepted without re-checking |
| Home: `default` strips ambient `CODEX_HOME` / `CLAUDE_CONFIG_DIR`; `USERPROFILE`/`HOME` must equal `Path.home()` | The child reading another profile |
| Codex whole-home deny; a home that holds a needed path refused | Sandboxed tools reaching sessions or auth |
| Stale rows (no `cli`/`binary`, no `install_dirs`) refused | A row from before the checks running unchecked |

## Verification status

Tests pass for every row above; five mutants on the new checks were killed (install_dirs, link component, `refuse` policy ignored, ambient `CLAUDE_CONFIG_DIR` kept, agy hash comparison). Not run: any live launch, `codex_hook_probe.py` for the current binary (the committed profile has no probe record), `agy --version` (agy is never launched for it), 8.3 and file-symlink cases on this host (skipped, volume cannot create them).

## Residuals

1. TOCTOU between the last re-hash and the exec.
2. Whether each CLI honours `HOME`/`USERPROFILE` rather than a native profile API is unknown without a launch.
3. A Codex role that must read its own home (for example `codex-image` and `generated_images`) reaches it through the host hook, not sandboxed tools; verify live.
4. `usage.antigravity_command` (null committed, read-only usage query) is not routed through `identify`.
5. No PE/ELF magic check beyond the shim suffix and `#!`.
6. The Claude version suffix ` (Claude Code)` is assumed from its documentation; the committed Codex `install_dirs` is the host-measured npm folder (PM to confirm, a local profile overrides it).
