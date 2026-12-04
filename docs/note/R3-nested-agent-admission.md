# Nested-agent shell admission (R-267, decision 772)

The guard inspects both shell dialects for Claude and Codex and the PowerShell path
for agy. A launch profile can exempt configured names in the data positions of a
standalone literal command. The parser still inspects the command and its executable arguments.

| Profile grammar | Data positions |
|---|---|
| `rg_paths`, `grep_paths` | Search patterns and positional paths. Approved short flag groups and attached pattern values are accepted. |
| `select_string_paths` | Literal search patterns and paths, including named `-Pattern`, `-Path` and `-LiteralPath` values. |
| `get_content_paths` | Positional paths and named `-Path` and `-LiteralPath` values. |
| `ruff_check_paths`, `mypy_paths` | Positional inspection inputs to `ruff check` and `mypy`. Explicit configuration options stay visible. |
| `ruff_format_paths` | Paths to `ruff format` when an effective `--check` or `--diff` appears before the end-of-options marker. |
| `python_lint_paths`, `venv_python_lint_paths` | Module invocations reuse the selected Ruff or mypy grammar. The former selects the exact bare `python` spelling. The latter selects the absolute executable of the venv running the host hook. |
| `sed_print_paths` | Path operands after `sed -n` and a literal print-only expression. |
| `git_read` | Positional revisions and paths for approved read subcommands. Literal ancestry such as `HEAD~1` and numeric spellings such as `-U5`, `-n 5` and `--max-count=5` are accepted. |

The existing `search_pattern`, `pytest_selection`, `git_message` and `output`
grammars remain available. The required setting is `worker_runtime.nested_agent_exemptions`
in Claude's `guard_config.json`, and `runtime.nested_agent_exemptions` in
`codex_profiles.json` and `agy_profiles.json`. The committed agy profile uses launch
scope with the same 15 grammar IDs as Codex. Unknown options, unrecognized wrappers,
compound commands and expansions keep the full scan. The lexical boundary covers
submitted command text and decoded children. Files and values constructed at execution
time are outside it.

Denial class (agydeny, verified offline by Sonnet and Opus reviews and 1880 focused tests):
the refused set is unchanged, but a refusal whose every agent-name hit is proven data
(a literal argument of a non-launching command, no call operator, no expansion, no
unproven line ending) raises `DataMentionDenial` and is an ordinary denial that counts
against `max_denied_calls` without stopping the turn. Any launch-capable construct keeps
the protected `nested_agent` denial. The data proof fails closed on a lone CR, on
U+2028/U+2029 outside quotes, inside `${...}` and around here-string markers; LF and
CRLF keep their grammar.

Module inspection accepts an optional `-B` before `-m ruff` or `-m mypy`.
The venv form accepts the PowerShell call operator with a literal interpreter path.
On Windows the path can use forward slashes or single-quoted native separators.
The agy guard recognizes literal pytest selections after the canonical root
`test_slot.py -- <host venv Python> -m pytest` prefix when the outer interpreter is
also the host venv and the script is a configured launcher. It keeps pytest plugin
names and all launcher arguments before the selection visible. The guard digest binds
the policy and parser source. Existing local agy profiles need the updated policy
values and a corresponding qualification record before use.
Ruff and mypy syntax was checked against the installed Ruff 0.16.7 and mypy 2.3.1
module help under CPython 3.12.10.

PowerShell uses quote families U+0027 and U+2018–U+201B, and U+0022 and U+201C–U+201E.
The lexer and name scan share them. Data masking retains the whole command when it
contains smart quotes because the two shell readings may disagree. The executable
option reader recognizes `-`, `/`, U+2013, U+2014 and U+2015. An encoded-command
option is decoded as UTF-16LE or refused. Braces and glob operators use forward-only
matching over candidate names within the existing command size and nesting limits.

Windows PowerShell 5.1 marker evidence comes from the d772 Opus review. The versioned
PowerShell 7.4 source and Git manuals are protocol references. The fix verification
uses synthetic offline hook events. Live worker dispatch requires separate qualification.
[PowerShell 5.1 quoting](https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_quoting_rules?view=powershell-5.1)
· [PowerShell 5.1 executable](https://learn.microsoft.com/powershell/module/microsoft.powershell.core/about/about_powershell_exe?view=powershell-5.1)
· [PowerShell 7.4 character traits](https://github.com/PowerShell/PowerShell/blob/v7.4.6/src/System.Management.Automation/engine/parser/CharTraits.cs)
· [PowerShell 7.4 tokenizer](https://github.com/PowerShell/PowerShell/blob/v7.4.6/src/System.Management.Automation/engine/parser/tokenizer.cs)
· [PowerShell 7.4 executable parser](https://github.com/PowerShell/PowerShell/blob/v7.4.6/src/Microsoft.PowerShell.ConsoleHost/host/msh/CommandLineParameterParser.cs)
· [Git diff](https://git-scm.com/docs/git-diff)
· [Git log](https://git-scm.com/docs/git-log)
· [Git revisions](https://git-scm.com/docs/gitrevisions).
