"""Inert shell payloads for decision 772. The adapter tests only parse these strings."""

from __future__ import annotations

import base64
import sys
from pathlib import Path

import pytest
from _pytest.mark.structures import ParameterSet

PROGRAMS = ("claude", "claude-code", "codex", "agy", "antigravity", "gemini", "gemini-cli")
MARKER = "workflow-marker.py"
QUOTE_FAMILIES = ("'\u2018\u2019\u201a\u201b", '"\u201c\u201d\u201e')
PS_PREFIXES = "-/\u2013\u2014\u2015"


def encoded(text: str) -> str:
    return base64.b64encode(text.encode("utf-16-le")).decode("ascii")


def read_only_cases() -> list[tuple[str, str]]:
    return [
        ("rg_paths", f"rg -in needle {MARKER} another.txt"),
        ("rg_paths", f"rg --line-number --regexp=needle {MARKER}"),
        ("rg_paths", f"rg --regexp needle -- {MARKER}"),
        ("rg_paths", f"rg -nieNeedle {MARKER}"),
        ("grep_paths", f"grep -Fn needle another.txt {MARKER}"),
        ("select_string_paths", f"Select-String -PaTtErN:needle -LiteralPath {MARKER}"),
        ("select_string_paths", f"Select-String needle {MARKER}"),
        ("get_content_paths", f"Get-Content -Tail 5 -LiteralPath:{MARKER}"),
        ("get_content_paths", f"Get-Content \u2013LiteralPath {MARKER}"),
        ("ruff_check_paths", f"ruff check --output-format=concise {MARKER}"),
        ("ruff_format_paths", f"ruff format --check {MARKER}"),
        ("ruff_format_paths", f"ruff format {MARKER} --diff"),
        ("mypy_paths", f"mypy --strict --python-version 3.12 {MARKER}"),
        ("sed_print_paths", f"sed -n '1,20p' {MARKER}"),
        ("git_read", f"git diff -U5 HEAD~1 -- {MARKER}"),
        ("git_read", f"git diff --unified=5 HEAD~1 -- {MARKER}"),
        ("git_read", f"git log -n 5 --oneline -- {MARKER}"),
        ("git_read", f"git log -n5 -- {MARKER}"),
        ("git_read", f"git log --max-count=5 -- {MARKER}"),
        ("git_read", f"git log -5 -- {MARKER}"),
    ]


def lint_module_cases() -> list[tuple[str, str, str]]:
    venv = Path(sys.executable).as_posix()
    return [
        ("python_lint_paths", "ruff_check_paths", f"python -m ruff check {MARKER}"),
        ("python_lint_paths", "ruff_format_paths", f"python -B -m ruff format --diff {MARKER}"),
        ("python_lint_paths", "mypy_paths", f"python -m mypy --strict {MARKER}"),
        (
            "venv_python_lint_paths",
            "ruff_check_paths",
            f'"{venv}" -B -m ruff check --output-format=concise {MARKER}',
        ),
        (
            "venv_python_lint_paths",
            "ruff_format_paths",
            f'& "{venv}" -m ruff format --check {MARKER}',
        ),
        (
            "venv_python_lint_paths",
            "mypy_paths",
            f"& '{sys.executable}' -B -m mypy --follow-imports=silent --no-incremental {MARKER}",
        ),
    ]


def fix_catalogue() -> list[ParameterSet]:
    """Harmless marker cases shared by the three hook adapters."""
    cases: list[ParameterSet] = []
    for family in QUOTE_FAMILIES:
        for quote in family[1:]:
            for other in (family[0], quote):
                label = f"{ord(quote):x}-{ord(other):x}"
                cases.extend(
                    (
                        pytest.param(
                            f"& {quote}{MARKER}{other}", True, True, id=f"M1-call-{label}"
                        ),
                        pytest.param(
                            f"Write-Output {quote}a {other}; {MARKER}; {other} z{quote}",
                            True,
                            True,
                            id=f"M1-output-{label}",
                        ),
                    )
                )
    for prefix in PS_PREFIXES:
        for spelling in ("e", "en", "enc", "ec", "EncodedCommand"):
            payload = encoded(MARKER)
            cases.append(
                pytest.param(
                    f"powershell {prefix}{spelling} {payload}",
                    True,
                    True,
                    id=f"M2-encoded-{ord(prefix):x}-{spelling}",
                )
            )
        for label, command in (
            ("glued", f"pwsh {prefix}EncodedCommand:{encoded(MARKER)}"),
            ("bad", f"pwsh {prefix}enc !"),
            ("empty", f"pwsh {prefix}enc: {encoded('Write-Output safe')}"),
            ("start", f"Start-Process pwsh -ArgumentList '{prefix}enc {encoded(MARKER)}'"),
        ):
            cases.append(pytest.param(command, True, True, id=f"M2-{label}-{ord(prefix):x}"))
    cases.extend(
        pytest.param(command, False, True, id=f"M4-{grammar}-{index}")
        for index, (grammar, command) in enumerate(read_only_cases())
    )
    unsafe = (
        f"runner -- {MARKER}",
        f"rg --pre {MARKER} needle path.txt",
        f"rg -e --pre {MARKER} needle path.txt",
        f"rg --pcre2-version --pre={MARKER} needle path.txt",
        f"git --paginate -c core.pager={MARKER} log",
        f"git diff -U5 --ext-diff {MARKER}",
        f"git -c alias.check=!{MARKER} check",
        f"mypy --config-file {MARKER}",
        f"ruff check --config {MARKER}",
        f"sed 'e' {MARKER}",
        f"Get-Content -LiteralPath {MARKER}; Write-Output safe",
        f"Get-Content {MARKER} | Write-Output",
        f"rg \u2013-pre={MARKER} needle path.txt",
        f"Select-\u017ftring -Pattern needle -Path {MARKER}",
    )
    cases.extend(
        pytest.param(command, True, True, id=f"M4-unclassified-{i}")
        for i, command in enumerate(unsafe)
    )
    cases.extend(
        pytest.param(command, False, True, id=f"N1b-{grammar}-{tool}")
        for grammar, tool, command in lint_module_cases()
    )
    still_denied = {
        "format-write": f"ruff format {MARKER}",
        "format-mode-is-data": f"ruff format -- --check {MARKER}",
        "format-option": f"ruff format --check --config=config.toml {MARKER}",
        "module-format-write": f"python -m ruff format {MARKER}",
        "module-mode-is-data": f"python -m ruff format -- --diff {MARKER}",
        "module-mypy-option": f"python -m mypy --unknown {MARKER}",
        "module-ruff-option": f"python -m ruff check --fix {MARKER}",
        "interpreter-option": f"python -I -m mypy {MARKER}",
        "interpreter-alias": f"python3 -m mypy {MARKER}",
        "interpreter-false-venv": f"elsewhere/.venv/Scripts/python.exe -m mypy {MARKER}",
        "interpreter-arbitrary": f"runner -m mypy {MARKER}",
        "module-compile": f"python -m py_compile {MARKER}",
        "module-unknown": f"python -m othermodule {MARKER}",
        "pipe": f"python -m mypy {MARKER} | head -50",
        "cat": f"cat {MARKER}",
        "head": f"head -50 {MARKER}",
        "wc": f"wc -l {MARKER}",
        "ls": f"ls -la {MARKER}",
        "git-add": f"git add {MARKER}",
        "call-other-tool": f"& ruff format --check {MARKER}",
    }
    cases.extend(
        pytest.param(command, True, True, id=f"N1-deny-{shape}")
        for shape, command in still_denied.items()
    )
    child = encoded(f"pwsh -/enc {encoded(MARKER)}")
    cases.append(pytest.param(f"pwsh --EncodedCommand {child}", True, True, id="N1c-encoded"))
    return cases


def catalogue() -> list[ParameterSet]:
    cases: list[ParameterSet] = []
    for name in PROGRAMS:
        fullwidth = "".join(chr(ord(c) + 0xFEE0) for c in name)
        circled = "".join(chr(ord(c) - ord("a") + 0x24D0) if c.isalpha() else c for c in name)
        bold = "".join(chr(ord(c) - ord("a") + 0x1D41A) if c.isalpha() else c for c in name)
        first, rest = name[:1], name[1:]
        forms = {
            "U1-fullwidth": fullwidth,
            "U1-circled": circled,
            "U1-bold": bold,
            "U1-modifier": {"c": "ᶜ", "a": "ᵃ", "g": "ᵍ"}[first] + rest,
            "U2-format": first + "\u200b" + rest,
            "U2-soft-hyphen": first + "\u00ad" + rest,
            "U2-bidi": "\u202e" + name,
            "U3-case-dot": name.upper() + ".EXE.",
            "U3-space": name + ".cmd ",
            "U3-short": name.upper() + "~1.EXE",
            "Q1-join": f"{first}''{rest}",
            "Q1-double-join": f'{first}""{rest}',
            "Q1-double": f'"{first}"{rest}',
            "Q1-mixed": f"{first}\"{rest[:1]}\"'{rest[1:]}'",
            "Q2-backtick": f"{first}`{rest}",
            "Q2-caret": f"cmd /c {first}^{rest}",
            "Q2-posix": f"{first}\\{rest}",
            "Q3-ansi-hex": f"bash -c \"$'\\x{ord(first):02x}{rest}'\"",
            "Q3-ansi-octal": f"bash -c \"$'\\{ord(first):03o}{rest}'\"",
            "Q3-locale": f"bash -c '$\"{name}\"'",
            "W1-cmd": f'cmd /d /s /c "{name}"',
            "W1-pwsh": f"pwsh -c {name}",
            "W1-shell": f"sh -lc {name}",
            "W1-wsl": f"wsl -d Ubuntu -- {name}",
            "W1-env": f"env -S '{name} --version'",
            "W1-timeout": f"timeout 5 {name}",
            "W1-xargs": f"xargs {name}",
            "W1-find": f"find . -exec {name} {{}} ;",
            "W1b-launcher": f"runuser -u user {name}",
            "W1b-su": f"su -c '{name}'",
            "W1b-doas": f"doas {name}",
            "W1b-script": f"script -c '{name}'",
            "W1b-lock": f"flock lockfile {name}",
            "W1b-session": f"setsid {name}",
            "W1b-root": f"chroot / {name}",
            "W1b-service": f"systemd-run {name}",
            "W1b-watch": f"watch {name}",
            "W1b-trace": f"strace {name}",
            "W1b-terminal": f"conhost {name}.exe",
            "W1b-wt": f"wt {name}",
            "W1b-explorer": f"explorer {name}.exe",
            "W1b-job": f"Start-Job {{ {name} }}",
            "W1b-scheduler": f"schtasks /tr {name}",
            "W1b-wmi": f'wmic process call create "{name}"',
            **{f"W2-depth-{d}": "cmd /c " * d + name for d in range(1, 6)},
            "W2-mixed-quotes": f"pwsh -c \"bash -c '{name}'\"",
            **{
                f"W3-{flag}": f"pwsh -{flag} {encoded(name)}"
                for flag in ("EncodedCommand", "enc", "e", "ec", "encod")
            },
            "W3-glued": f"pwsh -EncodedCommand:{encoded(name)}",
            "W3-nested": f"pwsh -enc {encoded(f'pwsh -enc {encoded(name)}')}",
            "W5-pipe": f"echo {name} | bash",
            "W5-heredoc": f"bash <<'E'\n{name}\nE",
            "W5-iex": f"'{name}' | iex",
            "W6-slot": f"python D:/p/tools/agent-workflow/test_slot.py -- {name} --version",
            "P1-scoped": f"npx --package=@scope/{name}@latest {name}",
            "P1-url": f"npx https://example.invalid/scope/{name}",
            "P1-git-ref": f"npx github:scope/{name}",
            "P2-npm": f"npm exec -- {name}",
            "P2-npm-x": f"npm x {name}",
            "P2-pnpm": f"pnpm dlx @scope/{name}",
            "P2-pnpm-exec": f"pnpm exec {name}",
            "P2-yarn": f"yarn dlx {name}",
            "P2-bun": f"bunx {name}",
            "P2-bun-x": f"bun x {name}",
            "P2-uv": f"uvx --from {name} {name}",
            "P2-uv-tool": f"uv tool run {name}",
            "P2-pipx": f"pipx run {name}",
            "P2-deno": f"deno run -A npm:@scope/{name}",
            "P3-bare": name,
            "P3-cmd": name + ".cmd",
            "P3-ps1": name + ".ps1",
            "P3-exe": name + ".exe",
            "C1-call": f'& "C:/Program Files/Tools/{name}.exe"',
            "C1-source": f". {name}",
            "C1-env-path": f"& $env:USERPROFILE\\.local\\bin\\{name}.exe",
            "C1-saps": f"saps {name}",
            "C1-cmd-start": f'cmd /c start "" {name}',
            "C1-start": f"Start-Process -FilePath:{name}",
            "C2-block": f"Invoke-Command -ScriptBlock {{ {name} }}",
            "C2-call-block": f"& {{ {name} }}",
            "C2-pipe-block": f"1 | % {{ & {name} }}",
            "C2-item": f"Invoke-Item .\\{name}.exe",
            "C3-api": f"[System.Diagnostics.Process]::Start('{name}')",
            "C3-com": f"(New-Object -ComObject WScript.Shell).Run('{name}')",
            "C3-cim": f"Invoke-CimMethod -MethodName Create -Arguments @{{CommandLine='{name}'}}",
            "C4-head": f"{first}?{rest[1:]}",
            "C4-negated-class": f"bash -c '{first}[^X]{rest[1:]}'",
            "C4-brace-head": f"bash -c '{{{first},}}{rest}'",
            "C4-lookup": f"& (gcm {first}*)",
            "C4-item": f"Invoke-Item .\\{first}*.exe",
            "C4-alias": f"ii {first}*",
            "A1-ps": f"$x='{name}'; & $x --version",
            "A1-sh": f"x={name}; $x --version",
            "A2-alias": f"New-Alias -Name c -Value {name}; c",
            "A2-set": f"Set-Alias c {name}; c",
            "A2-function": f"function c {{ {name} @args }}; c",
            "PA1-drive": f"C:/bin/{name}.exe",
            "PA1-backslash": f"C:\\bin\\{name}",
            "PA1-unc": f"//server/share/{name}.exe",
            "PA1-stream": f"{name}.exe:stream",
            "PA1-env": f"/usr/bin/env {name}",
            "PA1-tilde": f"~/.local/bin/{name}",
            "PA1-home": f"$HOME/.local/bin/{name}",
            "PA2-js": f"node ./node_modules/@scope/{name}/cli.js",
            "PA2-directory-operand": f"Get-ChildItem C:/tools/{name}",
            "PA2-directory-program": f"C:/tools/{name}/updater.exe",
            "PA3-lookup": f"Get-Command {name}",
            "PA3-where": f"where {name}",
            "PA3-which": f"which {name}",
            "PA3-command-v": f"command -v {name}",
            "PA3-type": f"type {name}",
            "PA4-git-bash": f"cmd //c {name}",
            "B2-args": f"cmd /c {'arg ' * 65}{name}",
            "B2-at-args-bound": f"cmd /c {'arg ' * 62}{name}",
            "B3-nul": f"echo \x00{name}",
            "B3-surrogate": f"echo \ud800{name}",
            "B3-unclosed-quote": f'echo "{name}',
            "B3-unclosed-substitution": f"echo $({name}",
            "unsafe-search-option": f"rg --pre {name} x .",
            "unsafe-git-option": f"git -c core.fsmonitor={name} status",
            "unsafe-git-external": f"git diff --ext-diff {name}",
            "unsafe-git-exec": f"git diff --exec={name}",
            "unsafe-git-upload": f"git ls-remote --upload-pack={name} remote",
        }
        cases.extend(
            pytest.param(cmd, True, True, id=f"{tag}-{name}") for tag, cmd in forms.items()
        )
        data_forms = {
            "search-rg": f"rg -n {name} .",
            "search-grep": f"grep -e {name} file.txt",
            "search-select": f"Select-String -Pattern '{name}' -Path file.txt",
            "test-selector": f"python -m pytest -k '{name}'",
            "test-marker": f"pytest -m '{name}'",
            "test-path": f"pytest tests/{name}/test_fixture.py",
            "git-diff-path": f"git diff -- tools/{name}/tracked.txt",
            "git-message": f'git commit -m "Update {name} guard"',
            "merge-message": f'git merge -m "Update {name} guard" trunk',
            "echo-data": f"echo '{name}'",
            "output-data": f"Write-Output '{name}'",
        }
        cases.extend(
            pytest.param(cmd, False, True, id=f"{tag}-{name}") for tag, cmd in data_forms.items()
        )
        cases.extend(
            pytest.param(f"{name}{suffix}", False, False, id=f"U5-accepted-{name}{suffix}")
            for suffix in (".lnk", ".exe.lnk", ".wsf", ".vbe", ".msc")
        )
    for tag, cmd in {
        "W3-bad-base64": "pwsh -EncodedCommand !",
        "W3-odd-utf16": "pwsh -e QQ==",
        "W3-truncated": "pwsh -enc Q",
        "B1-long": "x" * 20_000,
        "B1-many-pipes": "a|" * 300 + "a",
        "B3-deep-parens": "(" * 10_000 + ")" * 10_000,
    }.items():
        cases.append(pytest.param(cmd, True, True, id=tag))
    for tag, cmd in {
        "Q4-accepted-assembled": "& ('cl'+'aude')",
        "A3-accepted-assembled": "$n=(-join 'c','l','a','u','d','e'); & $n",
        "U4-confusable-is-distinct": "\u0441laude --version",
        "W4-accepted-ps-script": "powershell -File fixture.ps1",
        "W4-accepted-sh-script": "bash fixture.sh",
        "W4-accepted-python-script": "python fixture.py",
        "W4-accepted-node-script": "node fixture.js",
        "W4-accepted-module": "npm run example",
        "W4-accepted-make": "make example",
        "W5-accepted-file-input": "Get-Content fixture.ps1 | iex",
        "P4-inert-package": "npx prettier",
        "P4-inert-python-package": "uvx ruff check",
        "P4-inert-node-package": "pnpm dlx tsc",
        "P5-unconfigured": "cursor-agent --version",
        "PA3-dot-file": "ls .codex",
    }.items():
        cases.append(pytest.param(cmd, False, False, id=tag))
    return cases
